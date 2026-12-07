"""Brings one project's store up to date from the three clients' own files.

Idempotent and incremental: a file whose project-scoped catalog row still matches its current
inode and size is never opened again. Per-(client, path, project) scoping (not a single global
per-file cursor) means a session whose turns touch two projects is read once for each project
that imports it; this costs a repeat parse in that rare case and keeps every project's import
independent and correct without a shared cache of parsed messages.
"""
from collections import defaultdict
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path
import time

from . import store, paths, origin, match
from .reader import ReaderError

CLIENT_MODULES = {'claude': 'claude_reader', 'codex': 'codex_reader', 'opencode': 'opencode'}


def _reader(client):
    return importlib.import_module('memory.' + CLIENT_MODULES[client])


def _stat(path):
    try:
        info = os.stat(path)
        return info.st_ino, info.st_size
    except OSError:
        return None, None


def _belongs(working_dir, root):
    if not working_dir:
        return None
    resolved = paths.project_root(working_dir)
    return resolved == str(root) if resolved else False


def _touches(turn, root):
    """Whether any file `turn` changed lies under `root`: design contract, "Store" — "a turn
    belongs to the repository of its working directory and to any repository whose files it
    changed, so work done from a meta-repository reaches the child it touched" (gap I). A plain
    path prefix check, not a `git rev-parse` per file: the importer already runs once per project
    per file, and every reader's `files` are the client's own absolute paths."""
    prefix = str(Path(root).resolve()) + os.sep
    for file_path in (turn.files or ()):
        try:
            resolved = str(Path(file_path).resolve())
        except OSError:
            resolved = str(file_path)
        if resolved == prefix[:-1] or resolved.startswith(prefix):
            return True
    return False


def _load_ledger_module():
    """`shared/supervision/ledger.py`, loaded standalone (it imports only the standard library):
    a sibling of `shared/memory/` in both the source tree and the installed layout. `None` when
    it cannot be found there — a stated limit (gap E), never an import-time failure."""
    candidate = Path(__file__).resolve().parents[1] / 'supervision' / 'ledger.py'
    if not candidate.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location('ai_kit_supervision_ledger_ro', candidate)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:
        return None


_LEDGER_MODULE = '_unresolved'


def _ledger_known(client_ids):
    """Best-effort membership in supervision's own ledger (design contract origin rule 1; gap
    E). Consulted only for a message that carries a `client_id` the ledger could know (a Claude
    peer message's `origin.msg_id`, a Codex rollout item's own `client_id`) — most messages carry
    none, and rule 1's envelope/marker check already catches the kit's own text independent of
    this. The ledger file is opened only if it already exists, so a project whose maintainer has
    never used supervision gets no ledger file created as a side effect of `recall import`.
    """
    global _LEDGER_MODULE
    ids = sorted({value for value in client_ids if value})
    if not ids:
        return set()
    if _LEDGER_MODULE == '_unresolved':
        _LEDGER_MODULE = _load_ledger_module()
    if _LEDGER_MODULE is None:
        return set()
    path = _LEDGER_MODULE.default_path()
    if not path.exists():
        return set()
    try:
        account = _LEDGER_MODULE.Ledger(path)
    except Exception:
        return set()
    try:
        return account.known(ids)
    except Exception:
        return set()
    finally:
        account.close()


def _activation_time():
    try:
        return float(paths.activation_flag_path().read_text().strip())
    except (OSError, ValueError):
        return time.time()


def _reference(client, session_id, key):
    return 'op-' + hashlib.sha256(f'{client}:{session_id}:{key}'.encode()).hexdigest()[:10]


def _history_key(entry):
    """The part of a reference that depends only on the prompt-history entry itself, never on a
    session file's own internal id — so a message matched to this entry gets the same reference
    whether or not its session file still exists (design contract section 3, "stable references";
    gap A: "the same stable reference it had, or would have had, while the session file
    existed")."""
    return 'hist:' + match.normalize(entry.text)


def _load_prompt_history(reader, env):
    """Every prompt-history entry, indexed for the origin rule's rule 3.

    `by_session[session_id]` holds entries with a session id (Claude Code, Codex); `loose` holds
    every entry's text for a client whose history carries none (OpenCode), matched by text alone.
    Drafts and image placeholders are kept out of the match pools (never silently dropped from
    the source iteration itself) because neither can ever be the text of a real message.
    """
    by_session = defaultdict(list)
    loose = []
    if not hasattr(reader, 'read_prompt_history'):
        return by_session, loose
    for entry in reader.read_prompt_history(env):
        if entry.is_draft or entry.is_placeholder or not entry.text:
            continue
        if entry.session_id:
            by_session[entry.session_id].append(entry)
        else:
            loose.append(entry)
    return by_session, loose


def _match_prompt(by_session, loose, session_id, text):
    """(matched, entry): `matched` is True/False once a prompt history exists for this
    client/session, or `None` when there is none at all to match against. `entry` is the
    `PromptEntry` that matched, when one did, so the caller can derive a reference from the
    history entry itself rather than from the session file's own message id."""
    if not by_session and not loose:
        return None, None
    for candidate in by_session.get(session_id, ()):
        if match.matches(candidate.text, text):
            return True, candidate
    for candidate in loose:
        if match.matches(candidate.text, text):
            return True, candidate
    return False, None


def _insert_operator_message(project_db, client, session_id, msg_id, turn_id, at, text, rule, key, state,
                             incomplete=False):
    """`insert_message` with origin='operator', retrying once under a message-id-qualified
    reference if the history-derived one already names a different message of this project (a
    rare normalized-text collision within one session)."""
    reference = _reference(client, session_id, key)
    if store.reference_taken(project_db, reference, client, session_id, msg_id):
        reference = _reference(client, session_id, 'msg:' + str(msg_id))
    return store.insert_message(project_db, client, session_id, msg_id, turn_id, at, text, 'operator', rule,
                                reference, state, incomplete)


def _import_entry(reader, client, project_db, catalog, root, entry, history_by_session, history_loose, rebuild):
    """Read and store one session file's own gain. Returns a stats-increment dict, or `None` for
    an unreadable/vanished path (already recorded as a finding) or a file this run skips because
    it has not changed."""
    inode, size = _stat(entry.path)
    if inode is None:
        store.record_finding(catalog, client, entry.path, 'unreadable', 'vanished before read', time.time())
        return {'files_unreadable': 1}
    previous = None if rebuild else store.get_file_state(catalog, client, entry.path, entry.session_id, root)
    if previous and previous.get('inode') == inode and previous.get('size') == size and previous.get('status') in ('complete', 'unrelated'):
        return {'files_skipped': 1}
    cursor = previous.get('cursor') if previous else None
    cursor = json.loads(cursor) if isinstance(cursor, str) else None
    try:
        result = reader.read_session(entry, cursor)
    except ReaderError as error:
        store.record_finding(catalog, client, entry.path, 'unreadable', str(error), time.time())
        return {'files_unreadable': 1}
    stats = {'files_scanned': 1, 'messages_added': 0, 'turns_added': 0, 'compactions_added': 0}
    working_dir = model = front_end = None
    if hasattr(reader, 'session_meta'):
        working_dir, model, front_end = reader.session_meta(result.cursor)
    working_dir = working_dir or entry.working_dir
    front_end = front_end or entry.front_end
    model = model or entry.model
    session_id = (result.cursor or {}).get('session_id') if isinstance(result.cursor, dict) else None
    session_id = session_id or entry.session_id
    own_belongs = _belongs(working_dir, root)
    # A turn whose working directory is elsewhere still belongs to `root` when it changed one of
    # this project's own files (gap I: "a session started in a parent directory" — a turn run
    # from a meta-repository that edited a file inside this child repository).
    turns = result.turns if own_belongs else [turn for turn in result.turns if _touches(turn, root)]
    belongs = bool(own_belongs or turns)
    for finding in result.findings:
        detail = finding.get('detail') if isinstance(finding, dict) else finding.detail
        kind = finding.get('kind') if isinstance(finding, dict) else finding.kind
        store.record_finding(catalog, client, entry.path, kind, detail, time.time())
    if belongs:
        turn_ids = {turn.id for turn in turns}
        messages = result.messages if own_belongs else [message for message in result.messages if message.turn_id in turn_ids]
        ats = [message.at for message in messages if message.at is not None]
        ats += [turn.started_at for turn in turns if turn.started_at is not None]
        first_at = min(ats) if ats else None
        last_at = max(ats) if ats else None
        store.upsert_session(project_db, client, session_id, working_dir, front_end, model, first_at, last_at)
        # A client's history can be complete only for one front end (OpenCode's TUI): a session
        # from another front end on that client gets rule 4, not rule 5, even though the client
        # as a whole has no complete history.
        complete_history = (getattr(reader, 'COMPLETE_HISTORY', False)
                            or (client == 'opencode' and front_end != 'tui'))
        activated = paths.is_active()
        started_after = activated and (first_at or 0) >= _activation_time()
        ledger_ids = [message.client_id for message in messages if getattr(message, 'client_id', None)]
        known_ids = _ledger_known(ledger_ids)
        for message in messages:
            if store.message_exists(project_db, client, session_id, message.id):
                continue
            prompt_match, matched_entry = _match_prompt(history_by_session, history_loose, session_id, message.text)
            decided, rule = origin.classify(
                message.text, message.at, message.client_marked_origin, prompt_match,
                complete_history, started_after, known_to_ledger=getattr(message, 'client_id', None) in known_ids)
            if decided == 'operator':
                key = _history_key(matched_entry) if matched_entry is not None else 'msg:' + str(message.id)
                incomplete = bool(matched_entry is not None and matched_entry.incomplete)
                state = 'imported' if not activated or (message.at or 0) < _activation_time() else 'open'
                added = _insert_operator_message(project_db, client, session_id, message.id, message.turn_id,
                                                 message.at, message.text, rule, key, state, incomplete)
            else:
                added = store.insert_message(project_db, client, session_id, message.id, message.turn_id,
                                             message.at, message.text, decided, rule, None, None)
            if added:
                stats['messages_added'] += 1
        for turn in turns:
            if store.upsert_turn(project_db, client, session_id, turn):
                stats['turns_added'] += 1
        if own_belongs:
            for compaction in result.compactions:
                if store.insert_compaction(project_db, client, session_id, compaction):
                    stats['compactions_added'] += 1
        project_db.commit()
    store.put_file_state(catalog, client, entry.path, root, 'session', session_id, inode, size,
                         result.cursor, 'complete' if belongs else 'unrelated', time.time(), working_dir)
    catalog.commit()
    return stats


def _merge(totals, increment):
    for key, value in increment.items():
        totals[key] = totals.get(key, 0) + value


def _history_only_sessions(reader, client, project_db, catalog, root, history_by_session, discovered_ids):
    """Sessions a client's prompt history still holds whose own file is gone (gap A): every
    message such a session has is the prompt history's own, in order, each stored exactly as a
    file-sourced operator message would be, under the same stable reference (`_history_key`).
    Only a reader that can tell which project a history-only session belongs to
    (`history_project`, Claude's own `project` field) participates; without it the entries stay
    unclassified rather than guessed into a project they may not belong to.
    """
    if not hasattr(reader, 'history_project'):
        return {'messages_added': 0, 'sessions_added': 0}
    added_messages = added_sessions = 0
    for session_id, entries in history_by_session.items():
        if session_id in discovered_ids:
            continue
        ordered = sorted(entries, key=lambda entry: entry.at if entry.at is not None else 0)
        project = None
        for entry in ordered:
            project = reader.history_project(entry)
            if project:
                break
        if project != str(root):
            continue
        session_existed = store.session_exists(project_db, client, session_id)
        if not session_existed:
            first_at = next((entry.at for entry in ordered if entry.at is not None), None)
            last_at = next((entry.at for entry in reversed(ordered) if entry.at is not None), None)
            store.upsert_session(project_db, client, session_id, None, None, None, first_at, last_at)
            added_sessions += 1
        # A session this project's store already held messages for (its file existed at an
        # earlier import and has since been deleted — the realistic case, Claude's 30-day
        # retention) must not have those same messages re-added from the history now that the
        # file is gone: matched by normalized text, the same equality `match.matches` already
        # used to store them the first time, since the file's own internal message id — unlike a
        # reference derived from this entry — has no counterpart here to key `message_exists` on.
        existing_texts = {match.normalize(row['text']) for row in project_db.execute(
            'SELECT text FROM messages WHERE client=? AND session_id=?', (client, session_id)).fetchall()} \
            if session_existed else set()
        activated = paths.is_active()
        for index, entry in enumerate(ordered):
            msg_id = 'hist-' + str(index)
            if store.message_exists(project_db, client, session_id, msg_id):
                continue
            normalized = match.normalize(entry.text)
            if normalized in existing_texts:
                continue
            existing_texts.add(normalized)
            state = 'imported' if not activated or (entry.at or 0) < _activation_time() else 'open'
            key = _history_key(entry)
            if _insert_operator_message(project_db, client, session_id, msg_id, None, entry.at, entry.text,
                                        'history-only-session', key, state, entry.incomplete):
                added_messages += 1
        project_db.commit()
    return {'messages_added': added_messages, 'sessions_added': added_sessions}


def import_project(root, env=None, budget_seconds=None, clients=None, rebuild=False):
    """Import every client file relevant to `root`. Returns a stats dict per client."""
    start = time.monotonic()
    root = str(root)
    catalog = store.open_catalog_db(env)
    project_db = store.open_project_db(root, env)
    store.register_project(catalog, root, env)
    stats = {}
    timed_out = False
    deadline = (start + budget_seconds) if budget_seconds is not None else None
    try:
        for client in (clients or CLIENT_MODULES):
            if deadline is not None and time.monotonic() > deadline:
                timed_out = True
                break
            reader = _reader(client)
            history_by_session, history_loose = _load_prompt_history(reader, env)
            totals = {'messages_added': 0, 'turns_added': 0, 'compactions_added': 0,
                     'files_scanned': 0, 'files_skipped': 0, 'files_unreadable': 0}
            discovered_ids = set()
            try:
                file_iter = reader.discover_session_files(env, deadline=deadline)
            except TypeError:
                # A reader (e.g. OpenCode's) that does not accept a deadline is only ever called
                # with none from the bounded startup path, so this fallback is never unbounded there.
                file_iter = reader.discover_session_files(env)
            for entry in file_iter:
                if budget_seconds is not None and time.monotonic() - start > budget_seconds:
                    timed_out = True
                    break
                discovered_ids.add(entry.session_id)
                if entry.unreadable:
                    store.record_finding(catalog, client, entry.path, 'unreadable', entry.unreadable, time.time())
                    totals['files_unreadable'] += 1
                    continue
                increment = _import_entry(reader, client, project_db, catalog, root, entry,
                                          history_by_session, history_loose, rebuild)
                if increment:
                    _merge(totals, increment)
            if not timed_out:
                _merge(totals, _history_only_sessions(reader, client, project_db, catalog, root,
                                                       history_by_session, discovered_ids))
            if timed_out:
                break
            stats[client] = totals
    finally:
        project_db.close()
        catalog.close()
    stats['timed_out'] = timed_out
    stats['elapsed_seconds'] = time.monotonic() - start
    return stats


def import_session(root, client, session_id, path=None, env=None, budget=None):
    """Import exactly one session, bypassing the whole-catalog scan: what a turn-end/session-end
    hook calls (design contract section 5a, "Imports the session's own file"; gap G), and what
    `recall import --client CLIENT --session ID [--budget SECONDS]` runs (section 5a's own form,
    which the OpenCode plugin calls at turn end).

    Without `path` (Claude/Codex's hook gives its own `transcript_path`; OpenCode has one shared
    database and never needs to) this resolves the client's own single store file through
    `reader._db_path` when the reader exposes one (OpenCode), or else degrades to a tightly
    budgeted `import_project` scoped to this client only (`budget`, default 1 second), so a hook
    payload missing the field still returns promptly rather than scanning the whole machine's
    history for this client under the usual multi-second budget.

    Stated limit (Codex): `path` names one physical file, which `discover_session_files`'s own
    chain resolution (gap C) would otherwise fold under an earlier segment's id. A hook firing on
    a session's very first segment-continuation file, before any whole-project import has walked
    the chain, stores that file's own id until the next full import re-attributes it; a hook on
    an unsegmented session (the overwhelming majority) is unaffected.
    """
    root = str(root)
    reader = _reader(client)
    if not path and hasattr(reader, '_db_path'):
        path = str(reader._db_path(env))
    if not path:
        return import_project(root, env=env, budget_seconds=budget if budget is not None else 1.0, clients=[client])
    catalog = store.open_catalog_db(env)
    project_db = store.open_project_db(root, env)
    store.register_project(catalog, root, env)
    try:
        history_by_session, history_loose = _load_prompt_history(reader, env)
        info = _stat(path)
        if info[0] is None:
            return {client: {'files_unreadable': 1}}
        from .reader import session_file
        entry = session_file(path, client, session_id)
        increment = _import_entry(reader, client, project_db, catalog, root, entry,
                                  history_by_session, history_loose, rebuild=False) or {}
        return {client: increment}
    finally:
        project_db.close()
        catalog.close()
