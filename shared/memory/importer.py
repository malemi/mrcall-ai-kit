"""Brings one project's store up to date from the three clients' own files.

Idempotent and incremental: a file whose project-scoped catalog row still matches its current
inode and size is never opened again. Per-(client, path, project) scoping (not a single global
per-file cursor) means a session whose turns touch two projects is read once for each project
that imports it; this costs a repeat parse in that rare case and keeps every project's import
independent and correct without a shared cache of parsed messages.
"""
from collections import Counter, defaultdict
import datetime
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

from . import store, paths, origin, match, checkpoint
from .reader import ReaderError

CLIENT_MODULES = {'claude': 'claude_reader', 'codex': 'codex_reader', 'opencode': 'opencode'}

# The first, untimed import of a whole machine's history (design contract section 3, "Speed":
# "shows progress") reports one line per client here and one every this many newly scanned
# files; a reading command or a hook always passes its own `budget_seconds` (10s, the 0.3s
# startup top-up, or the hook's own 1s), so this only ever fires for a bare `recall import` /
# `--rebuild` run, never a hook entry (whose stdout a client reads literally) and never the
# startup text (`doc-check.py --startup` reads `recall slice startup`'s own stdout, not stderr).
PROGRESS_STEP = 200


def _reader(client):
    return importlib.import_module('memory.' + CLIENT_MODULES[client])


def _stat(path):
    try:
        info = os.stat(path)
        return info.st_ino, info.st_size
    except OSError:
        return None, None


def _belongs(working_dir, root):
    """True/False once a live resolution actually decides; `None` when it cannot decide at all
    (no working directory recorded, or `paths.project_root` itself fails -- most often because
    the directory no longer exists, task A3/e10: a linked worktree removed after the session
    ran). Returning `None` rather than `False` for the "could not resolve" case, distinct from a
    live resolution that succeeds and names a different project, is what lets `_import_entry`
    below fall back to this project's own catalog history instead of silently un-belonging a
    session the catalog already recorded here."""
    if not working_dir:
        return None
    resolved = paths.project_root(working_dir)
    if resolved is None:
        return None
    return resolved == str(root)


def _touches(turn, root, working_dir=None):
    """Whether any file `turn` changed lies under `root`: design contract, "Store" — "a turn
    belongs to the repository of its working directory and to any repository whose files it
    changed, so work done from a meta-repository reaches the child it touched" (gap I). A plain
    path prefix check, not a `git rev-parse` per file: the importer already runs once per project
    per file, and every reader's `files` are the client's own absolute paths.

    A relative path in an edit (a client tool may record one) is resolved against the session's
    own working directory, never against this process's current directory — resolving it with
    the importer's own `os.getcwd()` would make a turn of one project appear to touch whichever
    other project happened to be the caller's cwd at import time."""
    prefix = str(Path(root).resolve()) + os.sep
    base = Path(working_dir) if working_dir else None
    for file_path in (turn.files or ()):
        path = Path(file_path)
        try:
            if not path.is_absolute() and base is not None:
                resolved = str((base / path).resolve())
            else:
                resolved = str(path.resolve())
        except OSError:
            resolved = str(path)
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

    Opened through a plain read-only URI, never `ledger.Ledger(path)` (task B7): that
    constructor opens read-write and runs its own schema-creation statements inside a `BEGIN
    IMMEDIATE` write transaction -- a write lock taken on supervision's live ledger from inside
    a hook's own budget, for a call that only ever needs one `SELECT`. docs/memory.md already
    says "the ledger file is opened read-only"; this is what makes that true.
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
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=10)
    except sqlite3.Error:
        return set()
    try:
        placeholders = ','.join('?' * len(ids))
        rows = conn.execute(f'SELECT client_id FROM messages WHERE client_id IN ({placeholders})', ids).fetchall()
        return {row[0] for row in rows}
    except sqlite3.Error:
        return set()
    finally:
        conn.close()


def _activation_time():
    """The flag's own recorded time (`register.write_flag` writes an ISO-8601 UTC timestamp),
    falling back to a bare float for a flag written some other way. Falling back to "now" on any
    parse failure made every message `imported`, never `open` (every message's own time is
    necessarily before "now" at read time): parse both shapes, and raise only on genuine
    corruption/absence, which the caller already treats as "not active"."""
    try:
        text = paths.activation_flag_path().read_text().strip()
    except OSError:
        return time.time()
    try:
        return float(text)
    except ValueError:
        pass
    try:
        return datetime.datetime.fromisoformat(text).timestamp()
    except ValueError:
        return time.time()


def _reference(client, session_id, key):
    return 'op-' + hashlib.sha256(f'{client}:{session_id}:{key}'.encode()).hexdigest()[:10]


def _history_key(entry, occurrence=0):
    """The part of a reference that depends only on the prompt-history entry itself, never on a
    session file's own internal id — so a message matched to this entry gets the same reference
    whether or not its session file still exists (design contract section 3, "stable references";
    gap A: "the same stable reference it had, or would have had, while the session file
    existed"). `occurrence` disambiguates a repeated prompt or a paste with the same surrounding
    text (whose normalized text is therefore identical to an earlier entry's): it is the entry's
    own, fixed position among entries of this session/client with that same normalized text,
    computed once in `_load_prompt_history` from the history alone — never from which message or
    import run happens to consume it — so two distinct entries that normalize alike keep two
    distinct, stable references "the same before and after the session file is deleted"."""
    base = 'hist:' + match.normalize(entry.text)
    return base if occurrence == 0 else f'{base}:{occurrence}'


def _load_prompt_history(reader, env):
    """Every prompt-history entry, indexed for the origin rule's rule 3.

    `by_session[session_id]` holds `(entry, occurrence, normalized)` triples with a session id
    (Claude Code, Codex); `loose` holds the same triples for a client whose history carries none
    (OpenCode), matched by text alone. `occurrence` is the 0-based count of earlier entries in
    the same pool with an equal normalized text (see `_history_key`); `normalized` is that same
    `match.normalize(entry.text)` call's own result, carried alongside rather than thrown away,
    so `_match_prompt` below never has to recompute it candidate by candidate (task item 7: a
    session with hundreds of candidates and a few large messages measured 22,552 `normalize`
    calls -- 90,208 regex passes -- and 0.59 of a 1.73s hook call, the dominant, avoidable cost
    behind "the write phase" overrunning the budget; this is what removes it). Drafts and image
    placeholders are kept out of the match pools (never silently dropped from the source
    iteration itself) because neither can ever be the text of a real message.
    """
    by_session = defaultdict(list)
    loose = []
    if not hasattr(reader, 'read_prompt_history'):
        return by_session, loose
    seen = Counter()
    for entry in reader.read_prompt_history(env):
        if entry.is_draft or entry.is_placeholder or not entry.text:
            continue
        normalized = match.normalize(entry.text)
        pool_key = entry.session_id or None
        occurrence = seen[(pool_key, normalized)]
        seen[(pool_key, normalized)] += 1
        if entry.session_id:
            by_session[entry.session_id].append((entry, occurrence, normalized))
        else:
            loose.append((entry, occurrence, normalized))
    return by_session, loose


def _match_prompt(by_session, loose, session_id, text, skip=0):
    """(matched, (entry, occurrence)): `matched` is True/False once a prompt history exists for
    this client/session, or `None` when there is none at all to match against. `skip` is how many
    earlier operator messages of this session already consumed an entry with this normalized
    text (a DB-grounded count the caller supplies), so a second occurrence of a repeated prompt
    or paste is matched to the SECOND history entry with that text, not the first one again.

    `text` (the message being classified) is normalized exactly once here, never once per
    candidate the way `match.matches(candidate.text, text)` used to do it (task item 7): each
    candidate's own normalized form was already computed once in `_load_prompt_history` and is
    compared directly, so this whole function costs one `normalize` call plus a plain string
    comparison per candidate, instead of two `normalize` calls per candidate."""
    if not by_session and not loose:
        return None, None
    normalized_text = match.normalize(text)
    seen = 0
    for candidate, occurrence, normalized_candidate in by_session.get(session_id, ()):
        if normalized_candidate == normalized_text:
            if seen == skip:
                return True, (candidate, occurrence)
            seen += 1
    seen = 0
    for candidate, occurrence, normalized_candidate in loose:
        if normalized_candidate == normalized_text:
            if seen == skip:
                return True, (candidate, occurrence)
            seen += 1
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


def _change_signature(reader, entry, env, handle=None):
    """`(token_a, token_b)`: changing means "this session gained something new to read".

    The file's own `(inode, size)` for a reader with one physical file per session (Claude,
    Codex). OpenCode's sessions all share one database the client writes to through its own
    `-wal` file while it runs: the main `opencode.db` file can keep one constant inode and size
    for a whole live session (observed: it stayed 4,096 bytes through an entire session), so
    comparing the file's own metadata never notices a session's later turns at all (gap D11). A
    reader that exposes `session_signature(entry, env)` — a cheap, per-session read straight from
    the database itself (row count and newest row's own time), the same read-only way
    `read_session` already reads live data — is asked for that signal instead; a failure there
    (the database vanished between discovery and this call) falls back to the file's own
    `(inode, size)` rather than raising. `handle`, when the caller already holds one open for
    this whole run (task item 9), is passed straight through rather than letting the reader open
    its own.
    """
    if hasattr(reader, 'session_signature'):
        try:
            signature = reader.session_signature(entry, env, handle=handle)
        except TypeError:
            signature = reader.session_signature(entry, env)
        except Exception:
            signature = None
        if signature is not None:
            return signature
    return _stat(entry.path)


def _import_entry(reader, client, project_db, catalog, root, entry, history_by_session, history_loose, rebuild,
                  env=None, deadline=None, handle=None):
    """`_import_entry_body` with a file-boundary safety net (task A2, the general defect behind
    the id-less-Codex-message fix: "a per-file exception aborts the project instead of becoming
    a finding, which is what plan check 10 and docs/memory.md promise"). A lone surrogate escape
    in stored text (what a client's own JSON encoder emits for a cut UTF-16 pair) is sanitized
    before it ever reaches SQLite (`store._sanitize_text`), so the common case never raises at
    all; this `except` is the backstop for anything that still does -- a bug in a reader beyond
    its own `ReaderError`, or in this module's own write path -- so ONE bad file is recorded as a
    finding and the import moves on to the next one, rather than the whole project's import, and
    every file after this one, aborting outright."""
    try:
        return _import_entry_body(reader, client, project_db, catalog, root, entry, history_by_session,
                                  history_loose, rebuild, env=env, deadline=deadline, handle=handle)
    except Exception as exc:
        if project_db.in_transaction:
            project_db.rollback()
        try:
            store.record_finding(catalog, client, entry.path, 'unreadable',
                                 f'{type(exc).__name__}: {exc}', time.time())
            catalog.commit()
        except Exception:
            pass
        return {'files_unreadable': 1}


def _import_entry_body(reader, client, project_db, catalog, root, entry, history_by_session, history_loose, rebuild,
                       env=None, deadline=None, handle=None):
    """Read and store one session file's own gain. Returns a stats-increment dict, or `None` for
    an unreadable/vanished path (already recorded as a finding) or a file this run skips because
    it has not changed.

    `deadline` (task item 7) is passed to the reader so even the first, largest read of a
    session stays inside a hook's own one-second budget: when the reader stops early
    (`result.incomplete`), the file is left with catalog status `'partial'` rather than
    `'complete'`, so the next call -- another hook firing, or the bounded top-up every reading
    command runs -- is never skipped by the unchanged-inode/size check above and resumes from
    the reader's own returned cursor instead of starting over.

    `handle` (task item 9) is the one connection the caller already opened for this whole run
    on a reader with a single shared store (OpenCode); passed straight through to
    `_change_signature` and `read_session` so neither opens (and, for a WAL-mode database,
    re-touches the `-shm` file for) a fresh connection per session.
    """
    inode, size = _stat(entry.path)
    if inode is None:
        store.record_finding(catalog, client, entry.path, 'unreadable', 'vanished before read', time.time())
        return {'files_unreadable': 1}
    # Milestone review 7, finding 1: this entry's path just stat'd successfully, so if it is a
    # compressed Codex rollout (`.jsonl.zst`), its own uncompressed predecessor's catalog row
    # (if the client already compressed a session this one had already imported) is retired
    # here, before the unchanged-inode/size skip check below -- the skip path returns early and
    # must not be the only place this runs, or a session re-imported without --rebuild after
    # compression would keep the stale row around just as long as one only ever rebuilt.
    store.retire_compressed_predecessor(catalog, client, entry.path, entry.session_id, root)
    token_a, token_b = _change_signature(reader, entry, env, handle=handle)
    # Read unconditionally, even during a `--rebuild` (which otherwise ignores this catalog row
    # entirely, by design, to force a full re-read): kept aside as `historical` so the
    # belonging fallback below still has it on a rebuild, the one case task A3/e10 is about.
    historical = store.get_file_state(catalog, client, entry.path, entry.session_id, root)
    previous = None if rebuild else historical
    if previous and previous.get('inode') == token_a and previous.get('size') == token_b and previous.get('status') in ('complete', 'unrelated'):
        if previous.get('own_belongs') is None:
            # Review round 2, finding 3: a catalog row written before the `own_belongs` column
            # existed (migrated in as NULL, never a live decision) -- or whose own live
            # resolution simply could not decide at that earlier time -- stays NULL forever once
            # this exact file stops changing, since THIS skip-check is precisely what keeps it
            # from ever being read again. This is the one remaining chance to backfill it: a
            # cheap, no-file-read live resolution from the SAME `working_dir` this row already
            # stored, written back through `put_file_state`'s own COALESCE (never clobbering a
            # row some other call already resolved in the meantime). A resolution that still
            # cannot decide leaves it NULL, exactly as before, tried again on the next skip.
            backfilled = _belongs(previous.get('working_dir'), root)
            if backfilled is not None:
                store.put_file_state(catalog, client, entry.path, root, previous.get('kind') or 'session',
                                     entry.session_id, token_a, token_b, previous.get('cursor'),
                                     previous['status'], time.time(), previous.get('working_dir'),
                                     own_belongs=backfilled)
                catalog.commit()
        return {'files_skipped': 1}
    cursor = previous.get('cursor') if previous else None
    cursor = json.loads(cursor) if isinstance(cursor, str) else None
    try:
        result = reader.read_session(entry, cursor, deadline=deadline, handle=handle)
    except ReaderError as error:
        store.record_finding(catalog, client, entry.path, 'unreadable', str(error), time.time())
        return {'files_unreadable': 1}
    stats = {'files_scanned': 1, 'messages_added': 0, 'turns_added': 0, 'compactions_added': 0, 'checkpoints_added': 0}
    working_dir = model = front_end = None
    if hasattr(reader, 'session_meta'):
        working_dir, model, front_end = reader.session_meta(result.cursor)
    # M4 (`recall resume NAME`): optional, like `session_meta` -- only Claude Code's reader has
    # one today; `store.upsert_session`'s own COALESCE leaves an earlier recorded name untouched
    # when this read observed none (a re-read of a session whose rename happened on an earlier
    # line already consumed, or a client/reader with no name concept at all).
    name = reader.session_name(result.cursor) if hasattr(reader, 'session_name') else None
    working_dir = working_dir or entry.working_dir
    front_end = front_end or entry.front_end
    model = model or entry.model
    session_id = (result.cursor or {}).get('session_id') if isinstance(result.cursor, dict) else None
    session_id = session_id or entry.session_id
    # `live_own_belongs` is kept distinct from `effective_own_belongs` below and is the ONLY
    # value ever persisted to the catalog's own `own_belongs` column (`store.put_file_state`):
    # review finding 1 found the previous fallback borrowing `status` instead -- 'complete' is
    # written just as readily for a session that only TOUCHED one of this project's files from
    # an unrelated directory (`belongs = bool(effective_own_belongs or turns)` below), and, since task A4,
    # 'partial' is written for a session that does not belong at all whenever its read is cut
    # short -- neither is evidence that the directory itself ever belonged here. Persisting the
    # raw, undecorated result of THIS call's own resolution, never the fallback's own borrowed
    # answer, is what keeps that column honest for every future call to consult.
    live_own_belongs = _belongs(working_dir, root)
    effective_own_belongs = live_own_belongs
    if live_own_belongs is None and historical and historical.get('own_belongs') == 1:
        # Task A3/e10: this project's own catalog already recorded, from an EARLIER call whose
        # own live resolution reached a definite `True` (never borrowed from `status`), that
        # this exact file's own working directory belonged here -- read above into `historical`
        # specifically for this fallback, unconditionally of `rebuild`. A LIVE resolution that
        # cannot decide at all now (`_belongs` returning `None`: no working directory recorded,
        # or `paths.project_root` itself failing -- most often because a linked worktree was
        # removed after the session ran) must not retract that earlier, positive finding:
        # "`--rebuild` re-derives every record from the client files again" (docs/memory.md)
        # describes re-reading the SAME client files, not re-litigating a project's own
        # membership against whatever the filesystem happens to look like today -- the
        # session's own record is the only copy of it once its worktree is gone, so losing it
        # here is data loss, never a legitimate correction (docs/memory.md, "Limits": "a
        # `--rebuild`" clause). A live resolution that actually succeeds and confidently names a
        # DIFFERENT, still-existing project (`_belongs` returning `False`) still overrides
        # history: that is a real move, not a vanished path.
        effective_own_belongs = True
    # A turn whose working directory is elsewhere still belongs to `root` when it changed one of
    # this project's own files (gap I: "a session started in a parent directory" — a turn run
    # from a meta-repository that edited a file inside this child repository).
    turns = (result.turns if effective_own_belongs
            else [turn for turn in result.turns if _touches(turn, root, working_dir)])
    belongs = bool(effective_own_belongs or turns)
    for finding in result.findings:
        detail = finding.get('detail') if isinstance(finding, dict) else finding.detail
        kind = finding.get('kind') if isinstance(finding, dict) else finding.kind
        store.record_finding(catalog, client, entry.path, kind, detail, time.time())
    if belongs:
        # One transaction for this whole session's increment -- messages, their search rows,
        # turns (and the search row a final answer earns), compactions, the incomplete marker
        # (task B2): under the connection's own autocommit mode (`isolation_level=None`,
        # store._busy_connect), each bare `execute` used to commit on its own, so a hook killed
        # between a message's own insert and its search-table row (Claude Code's SessionEnd
        # kills at a 1s timeout; first imports are known to overrun) left that message
        # permanently unsearchable -- `message_exists` already sees it as stored on every later
        # import and never retries the row that would have filled in the missing search entry.
        # A `BEGIN` here (and the `COMMIT` at the end of this block) makes the whole increment
        # atomic: a kill anywhere inside it leaves nothing of this session's own call written at
        # all, exactly as if that call had not run, and the next one redoes it from scratch.
        project_db.execute('BEGIN')
        turn_ids = {turn.id for turn in turns}
        messages = result.messages if effective_own_belongs else [message for message in result.messages if message.turn_id in turn_ids]
        ats = [message.at for message in messages if message.at is not None]
        ats += [turn.started_at for turn in turns if turn.started_at is not None]
        first_at = min(ats) if ats else None
        last_at = max(ats) if ats else None
        # M3: opportunistic, never a reason to fail the import -- not every reader's cursor
        # carries these keys yet, and `result.cursor` can be a plain dict with no such entry at all.
        cursor_dict = result.cursor if isinstance(result.cursor, dict) else {}
        last_context_tokens = cursor_dict.get('last_context_tokens')
        last_context_window = cursor_dict.get('last_context_window')
        store.upsert_session(project_db, client, session_id, working_dir, front_end, model, first_at, last_at,
                             last_context_tokens=last_context_tokens, last_context_window=last_context_window,
                             name=name)
        # A client's history can be complete only for one front end (OpenCode's TUI): a session
        # from another front end on that client gets rule 4, not rule 5, even though the client
        # as a whole has no complete history.
        complete_history = (getattr(reader, 'COMPLETE_HISTORY', False)
                            or (client == 'opencode' and front_end != 'tui'))
        activated = paths.is_active()
        # Rule 5's own "started after activation" is about the SESSION, not about this one call's
        # own increment (non-blocking finding of the milestone review): on an incremental read,
        # `first_at` above is only the earliest timestamp THIS batch happens to carry, which for
        # a session already imported across several earlier calls is not its true first message
        # at all. `sessions.first_at` already accumulates the genuine minimum across every call
        # (`store.upsert_session`'s own `MIN(...)`); read it back, right after writing it, rather
        # than reusing the batch-local variable.
        session_row = project_db.execute(
            'SELECT first_at FROM sessions WHERE client=? AND session_id=?', (client, session_id)).fetchone()
        session_first_at = session_row['first_at'] if session_row and session_row['first_at'] is not None else first_at
        started_after = activated and (session_first_at or 0) >= _activation_time()
        ledger_ids = [message.client_id for message in messages if getattr(message, 'client_id', None)]
        known_ids = _ledger_known(ledger_ids)
        # OpenCode's prompt history is text-only (no session, no time): a textual match against
        # it is only meaningful evidence for a session the TUI itself could have produced it in.
        # A `run`/headless session's prompt happening to equal an unrelated, unsent TUI draft is
        # coincidence, never the operator's (design contract, "OpenCode origin"); gating the pool
        # per session rather than trusting rule 4's plain no-match keeps that prompt `unknown`.
        loose_for_matching = ([] if (client == 'opencode' and front_end != 'tui') else history_loose)
        # How many existing operator messages of this session already carry a given normalized
        # text: the skip count that lets a repeated prompt or a paste with the same surrounding
        # text match the *next* history entry with that text, not the first one again (stable
        # references across the session file's own disappearance; design contract, "Matching and
        # references").
        existing_norm_counts = Counter(
            match.normalize(row['text']) for row in project_db.execute(
                'SELECT text FROM messages WHERE client=? AND session_id=? AND origin=?',
                (client, session_id, 'operator')).fetchall())
        for message in messages:
            if store.message_exists(project_db, client, session_id, message.id):
                continue
            normalized = match.normalize(message.text)
            skip = existing_norm_counts[normalized]
            prompt_match, matched_pair = _match_prompt(history_by_session, loose_for_matching, session_id,
                                                        message.text, skip=skip)
            decided, rule = origin.classify(
                message.text, message.at, message.client_marked_origin, prompt_match,
                complete_history, started_after, known_to_ledger=getattr(message, 'client_id', None) in known_ids)
            if decided == 'operator':
                if matched_pair is not None:
                    candidate, occurrence = matched_pair
                    key = _history_key(candidate, occurrence)
                else:
                    key = 'msg:' + str(message.id)
                # Never from `candidate.incomplete`: that flag describes the prompt-history
                # entry's own placeholder (a paste kept only as a cache hash there), not the text
                # this message is actually about to store. A session whose file still exists
                # always carries a paste expanded in full (claude_reader.py's own
                # `_pastes_incomplete` docstring: "the session file ... always carries the paste
                # expanded in full"), so the body this run is storing is never really lost (task
                # item 8: "a message typed with a paste is marked incomplete only when the
                # paste's body is really lost; when the session file holds the paste, the
                # message holds it" -- the defect this fixes marked it incomplete anyway).
                incomplete = False
                state = 'imported' if not activated or (message.at or 0) < _activation_time() else 'open'
                added = _insert_operator_message(project_db, client, session_id, message.id, message.turn_id,
                                                 message.at, message.text, rule, key, state, incomplete)
                if added:
                    existing_norm_counts[normalized] += 1
            else:
                added = store.insert_message(project_db, client, session_id, message.id, message.turn_id,
                                             message.at, message.text, decided, rule, None, None)
            if added:
                stats['messages_added'] += 1
        for turn in turns:
            if store.upsert_turn(project_db, client, session_id, turn):
                stats['turns_added'] += 1
        if effective_own_belongs:
            for compaction in result.compactions:
                if store.insert_compaction(project_db, client, session_id, compaction):
                    stats['compactions_added'] += 1
            stats['checkpoints_added'] += _store_checkpoints(
                project_db, client, session_id, result.turns, last_context_tokens)
        # Scoped to `belongs` (own session or one it only touched), matching every other record
        # this block writes for this session: the after-compaction text asks this same store for
        # the same session id regardless of which made it belong here (task item 7).
        if result.incomplete:
            store.mark_import_incomplete(project_db, client, session_id, time.time())
        else:
            store.clear_import_incomplete(project_db, client, session_id)
        project_db.commit()
    # 'partial', never 'complete' or 'unrelated', when the reader itself stopped short of the
    # deadline (task item 7, and task A4: a session started in a parent repository whose FIRST
    # read is cut by the time budget before it ever finds a turn that touches a child project
    # must not be marked 'unrelated' -- the skip-check above treats 'unrelated' exactly like
    # 'complete' (an unchanged inode/size is reason enough to skip it forever), which is correct
    # for a file genuinely read to the end and found not to belong, but wrong for one this call
    # never finished reading at all: a later turn of the SAME session, already sitting past the
    # cut point in the very same file, would never be looked at again once the file stops
    # growing (review A4: "`importer.py:464` puts `unrelated` ahead of `partial`, so every later
    # import skips it"). `result.incomplete` is checked first, before `belongs` is even asked,
    # so an incomplete read is always resumed from `result.cursor` regardless of what little it
    # managed to classify so far.
    status = 'partial' if result.incomplete else ('unrelated' if not belongs else 'complete')
    # Review finding 1: `own_belongs=live_own_belongs`, never `effective_own_belongs` or
    # `belongs` -- only this call's own, undecorated live resolution is ever written to the
    # catalog's `own_belongs` column, so a later call's fallback can trust it as genuine
    # evidence rather than something an earlier fallback (or a touch-only `belongs`) already
    # laundered into looking the same. `put_file_state` itself preserves the existing stored
    # value whenever this round's own resolution is `None` (COALESCE), so a worktree's removal
    # never erases what an earlier, successful resolution already established.
    store.put_file_state(catalog, client, entry.path, root, 'session', session_id, token_a, token_b,
                         result.cursor, status, time.time(), working_dir, own_belongs=live_own_belongs)
    catalog.commit()
    return stats


def _store_checkpoints(project_db, client, session_id, turns, context_tokens):
    count = 0
    for turn in turns:
        final = None if turn.final_answer_is_commentary else turn.final_answer
        body, missing = checkpoint.extract_checkpoint(final)
        if turn.commentary_checkpoint and not checkpoint.is_valid_checkpoint(body):
            body, missing = turn.commentary_checkpoint, []
        if body is not None and store.insert_checkpoint(
            project_db, client, session_id, turn.id, turn.ended_at or turn.started_at,
            body, context_tokens, missing, refresh=client == 'codex' and checkpoint.is_valid_checkpoint(body),
        ):
            count += 1
    return count


def _merge(totals, increment):
    for key, value in increment.items():
        totals[key] = totals.get(key, 0) + value


def _history_only_sessions(reader, client, project_db, catalog, root, history_by_session, discovered_ids,
                           deadline=None):
    """Sessions a client's prompt history still holds whose own file is gone (gap A): every
    message such a session has is the prompt history's own, in order, each stored exactly as a
    file-sourced operator message would be, under the same stable reference (`_history_key`).
    Only a reader that can tell which project a history-only session belongs to
    (`history_project`, Claude's own `project` field) participates; without it the entries stay
    unclassified rather than guessed into a project they may not belong to.

    `history_project` resolves a project root with a `git` subprocess (`paths.project_root`);
    called once per distinct `entry.project` string, memoized here, instead of once per
    history-only session (measured: 1,615 sessions on this machine, almost all sharing a
    handful of working directories, took 5.6s unmemoized — the startup budget's whole point).
    `deadline`, a `time.monotonic()` value, additionally bounds the loop itself for whatever
    distinct-project variety a cache cannot absorb.

    A session whose file still exists (`session_id in discovered_ids`) is not skipped outright
    any more (task item 2): a *built-in* client command typed with arguments -- a model switch,
    a rename, a goal and its text -- is an operator message of that session by the origin rule
    just as a typed prompt is, but the client writes no record of it to the session file at all,
    of any shape (verified: no origin, no record of any kind near that timestamp). Its own
    prompt-history entry is then the only source, exactly as for a history-only session, so the
    same recovery runs here too -- narrowed to `match.is_command_with_args` candidates only,
    since an ordinary typed prompt of a file-backed session already has its own file message
    (found by the main per-message loop above) and a *custom* command/skill invocation typed
    with arguments is stored there too, as what was typed (`session_scan.command_as_typed`), so
    it already matched that file message there under this very same stable reference; the
    dedup check below (shared with the history-only case) is what keeps either from ever being
    inserted a second time here. A bare command/skill invocation and shell-mode input stay out
    of a file-backed session exactly as they already did (design contract item 5): never a
    candidate in the first place.
    """
    if not hasattr(reader, 'history_project'):
        return {'messages_added': 0, 'sessions_added': 0}
    project_cache = {}

    def cached_project(entry):
        key = getattr(entry, 'project', None)
        if key not in project_cache:
            project_cache[key] = reader.history_project(entry)
        return project_cache[key]

    added_messages = added_sessions = 0
    for session_id, pairs in history_by_session.items():
        if deadline is not None and time.monotonic() > deadline:
            break
        file_backed = session_id in discovered_ids
        ordered = sorted(pairs, key=lambda pair: pair[0].at if pair[0].at is not None else 0)
        # The project a session's own prompt-history entries name (`entry.project`, resolved
        # through `history_project`) decides whether this session is even a candidate for THIS
        # project's store -- for a history-only session as much as a file-backed one (the exact
        # defect this closes): `discovered_ids` names every session this CLIENT's files hold
        # ANYWHERE on the machine (discovery walks every project directory, not just `root`'s
        # own), so "file-backed" alone never meant "belongs to this project" -- it only ever
        # meant "exists somewhere". Skipping this check for a file-backed session let a built-in
        # command typed in one project's session reach every OTHER project's store too (its own
        # `root` never entered into it at all): measured on this machine, 14 of 19 such rows in
        # one store and 23 in another, all from sessions of other projects entirely. A real
        # per-turn belonging check (`_belongs`/`_touches`, main loop above) already protects an
        # ordinary file-sourced message; a built-in command has no turn of its own to run that
        # check against, so this is the one place it must run instead.
        project = None
        for entry, _occurrence, _normalized in ordered:
            project = cached_project(entry)
            if project:
                break
        if project != str(root):
            continue
        if file_backed:
            # The file already covers everything but a built-in command with arguments (see the
            # docstring above): narrow the candidates instead of walking `ordered` in full, so an
            # ordinary typed prompt — already stored from the file, under this very reference —
            # is never even considered for a second, "hist-"-numbered insertion here.
            candidates = [pair for pair in ordered if match.is_command_with_args(pair[0].text)]
            if not candidates:
                continue
        else:
            candidates = ordered
            session_existed = store.session_exists(project_db, client, session_id)
            if not session_existed:
                first_at = next((entry.at for entry, _occ, _norm in ordered if entry.at is not None), None)
                last_at = next((entry.at for entry, _occ, _norm in reversed(ordered) if entry.at is not None), None)
                store.upsert_session(project_db, client, session_id, None, None, None, first_at, last_at)
                added_sessions += 1
        activated = paths.is_active()
        # A file-backed session's own recovered entries get a distinct `hist-cmd-N` msg_id
        # namespace (never plain `hist-N`, the history-only numbering) purely so the two
        # schemes can never collide if this ever ran over the very same `pairs` twice; `N` is
        # this filtered list's own fixed position, stable across reimports like `ordered`'s.
        prefix = 'hist-cmd-' if file_backed else 'hist-'
        for index, (entry, occurrence, _normalized) in enumerate(candidates):
            msg_id = prefix + str(index)
            if store.message_exists(project_db, client, session_id, msg_id):
                continue
            # A bare command/skill invocation (no arguments) or shell-mode input is never a
            # message, in a history-only session exactly as in a file-backed one (design
            # contract item 5: "a bare command and shell-mode input are not messages"; the
            # defect this fixes stored every one of them as the operator's here, with no way for
            # a file-backed import of the same session to have ever disagreed).
            if match.is_bare_command_or_shell(entry.text):
                continue
            # A session this project's store already held messages for (its file existed at an
            # earlier import and has since been deleted — the realistic case, Claude's 30-day
            # retention) must not have that same message re-added from the history now that the
            # file is gone. `occurrence` is this entry's own fixed position among entries with
            # this normalized text (computed once in `_load_prompt_history`, independent of
            # whether the file ever existed), so the reference it derives is the exact one a
            # file-backed import would have given this same entry — checking for that reference
            # already distinguishes "already stored under this entry" from "a different entry
            # with the same text, not yet stored" (gap A; "nothing is stored twice when both
            # sources exist", and stable references for a repeated prompt or a paste with the
            # same surrounding text). The same check is exactly what keeps a *file-backed*
            # session's own built-in command from ever being inserted twice here: when its text
            # happens to already be a real file message's own (a custom command stored "as
            # typed" equals its own history text), that message's own insert already claimed
            # this same reference earlier in this run (task item 2).
            key = _history_key(entry, occurrence)
            reference = _reference(client, session_id, key)
            if project_db.execute('SELECT 1 FROM messages WHERE reference=?', (reference,)).fetchone():
                continue
            state = 'imported' if not activated or (entry.at or 0) < _activation_time() else 'open'
            rule = 'history-only-session' if not file_backed else 'built-in-command-history-only'
            if _insert_operator_message(project_db, client, session_id, msg_id, None, entry.at, entry.text,
                                        rule, key, state, entry.incomplete):
                added_messages += 1
        project_db.commit()
    return {'messages_added': added_messages, 'sessions_added': added_sessions}


def import_project(root, env=None, budget_seconds=None, clients=None, rebuild=False):
    """Import every client file relevant to `root`. Returns a stats dict per client."""
    start = time.monotonic()
    # Milestone review 3, finding 1: the wall-clock moment this run started, before its own
    # fresh pass wrote anything -- threaded through to `apply_preserved_store_only_records` so
    # it only trusts a `files` row's `own_belongs`/`status` as THIS run's own finding, never a
    # stale reading an earlier run left behind for a session whose file this run never reached.
    wall_start = time.time()
    root = str(root)
    catalog = store.open_catalog_db(env)
    project_db = store.open_project_db(root, env, rebuild=rebuild)
    store.register_project(catalog, root, env)
    stats = {}
    timed_out = False
    deadline = (start + budget_seconds) if budget_seconds is not None else None
    # See PROGRESS_STEP above: only the untimed path (a bare `recall import`, or `--rebuild`)
    # ever reports progress, and only for a client that actually has new files to scan — a
    # no-op re-import of an already-seen machine stays silent.
    show_progress = budget_seconds is None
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
            client_scanned = 0
            client_started = False
            # One shared connection for this whole client's share of the run, on a reader with a
            # single store all its sessions live in (OpenCode): opening and closing a fresh one
            # per session there (discovery, then `session_signature`, then `read_session`, for
            # every one of possibly hundreds of sessions on a no-op re-import) is what touched
            # the WAL's own `-shm` file 221 times for nothing new to read (task item 9).
            handle = reader.open_handle(env) if hasattr(reader, 'open_handle') else None
            try:
                file_iter = reader.discover_session_files(env, deadline=deadline, handle=handle)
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
                                              history_by_session, history_loose, rebuild, env=env,
                                              deadline=deadline, handle=handle)
                    if increment:
                        _merge(totals, increment)
                        if show_progress and increment.get('files_scanned'):
                            if not client_started:
                                sys.stderr.write(f'recall import: {client}: scanning...\n')
                                sys.stderr.flush()
                                client_started = True
                            client_scanned += increment['files_scanned']
                            if client_scanned % PROGRESS_STEP == 0:
                                sys.stderr.write(f'recall import: {client}: {client_scanned} files scanned\n')
                                sys.stderr.flush()
            finally:
                if handle is not None:
                    handle.close()
            if not timed_out:
                # One transaction for what the prompt history adds, as for a session's increment:
                # a kill leaves none of it, and the next import writes it again.
                project_db.execute('BEGIN')
                try:
                    increment = _history_only_sessions(reader, client, project_db, catalog, root,
                                                       history_by_session, discovered_ids, deadline=deadline)
                    project_db.commit()
                except BaseException:
                    project_db.rollback()
                    raise
                _merge(totals, increment)
                if deadline is not None and time.monotonic() > deadline:
                    timed_out = True
            if show_progress and client_started:
                sys.stderr.write(f'recall import: {client}: done, {client_scanned} file(s) scanned\n')
                sys.stderr.flush()
            if timed_out:
                break
            stats[client] = totals
        # A no-op unless `store.open_project_db` above just rebuilt this project's own database
        # from an earlier layout version; then it restores the `state`/`reconciled_to` that
        # function preserved before re-deriving every record (task item 4). MUST run before
        # `apply_preserved_store_only_records` below: that function's own `messages` branch
        # (milestone review 4, finding 1) trusts this call's identity/reference lookups to decide
        # whether a message was already handled.
        store.apply_preserved_reconciliation(project_db)
        # Review finding 3: restores any turn/compaction/checkpoint/message the fresh pass above
        # could not re-derive (most often because the session's own file is gone), and every
        # after-compaction delivery and checkpoint request regardless (the importer never writes
        # either) -- except review round 2 finding 4, narrowed by review round 3 finding 1:
        # never for a session THIS SAME fresh pass just confirmed, live, belongs nowhere here
        # at all any more (own_belongs=0 AND status='unrelated', not a touch-only session's
        # permanent own_belongs=0 with status='complete') -- `catalog` and `wall_start` are
        # passed through so that check can read `files.own_belongs`/`status`/`last_scanned_at`
        # for this project, scoped to this run. Milestone review 4, finding 1: `messages` now
        # joins this restore too, any origin, not only an operator message -- the gap the review
        # found for a touch-only session's own message once its file is gone. Also a no-op unless
        # `open_project_db` just rebuilt.
        store.apply_preserved_store_only_records(project_db, catalog, root, wall_start)
        project_db.commit()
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

    Codex: `path` names one physical file, and its records are stored under the session the
    caller names (`session_id`, from a hook's own payload). A whole-project import takes the
    session from the file instead, and every file of a resumed rollout carries the session's one
    constant id (`codex_reader._session_id_and_worker`). Whether a hook's payload names that same
    id after a resume has not been observed natively. If it named another, the hook's records
    and a later whole-project import's would sit under two sessions: no code merges them.
    """
    root = str(root)
    reader = _reader(client)
    if not path and hasattr(reader, '_db_path'):
        path = str(reader._db_path(env))
    if not path:
        return import_project(root, env=env, budget_seconds=budget if budget is not None else 1.0, clients=[client])
    # Task item 7: this one file's own read must stay inside the same budget, even on its
    # first, largest read (measured: 2.4s/22s/16s on this machine's biggest Claude/Codex
    # files) -- a hook's own ~1s to run (design contract 7a) depended on `read_session` always
    # finishing in one call, which a 39 MB/26 MB-compressed file does not guarantee.
    deadline = time.monotonic() + (budget if budget is not None else 1.0)
    catalog = store.open_catalog_db(env)
    project_db = store.open_project_db(root, env)
    store.register_project(catalog, root, env)
    # Task item 9: the one connection this single session's own `session_signature` and
    # `read_session` calls would otherwise each open for themselves.
    handle = reader.open_handle(env) if hasattr(reader, 'open_handle') else None
    try:
        history_by_session, history_loose = _load_prompt_history(reader, env)
        info = _stat(path)
        if info[0] is None:
            return {client: {'files_unreadable': 1}}
        from .reader import session_file
        entry = session_file(path, client, session_id)
        increment = _import_entry(reader, client, project_db, catalog, root, entry,
                                  history_by_session, history_loose, rebuild=False, env=env,
                                  deadline=deadline, handle=handle) or {}
        return {client: increment}
    finally:
        if handle is not None:
            handle.close()
        project_db.close()
        catalog.close()


def refresh_codex_checkpoints(root, session_id, env=None, budget=2.0):
    """Replay just checkpoints for a Codex session catalogued by an older reader."""
    from .reader import session_file

    reader = _reader('codex')
    version = reader.CHECKPOINT_CURSOR_VERSION
    catalog = store.open_catalog_db(env)
    project_db = None
    deadline = time.monotonic() + budget
    incomplete = False
    try:
        for record in store.files_for_session(catalog, root, 'codex', session_id):
            if record['own_belongs'] != 1 or record['status'] not in ('complete', 'partial'):
                continue
            indexed = json.loads(record['cursor']) if record['cursor'] else {}
            if (indexed or {}).get('checkpoint_version') == version:
                continue
            path = record['path']
            inode, size = _stat(path)
            if inode is None:
                continue
            progress = store.get_codex_checkpoint_replay(catalog, root, session_id, path)
            cursor = None
            if progress and progress['version'] == version and progress['inode'] == inode and progress['size'] <= size:
                if progress['complete'] and progress['size'] == size:
                    continue
                cursor = json.loads(progress['cursor'])
            if time.monotonic() >= deadline:
                return True

            try:
                result = reader.read_session(session_file(path, 'codex', session_id), cursor, deadline=deadline)
            except ReaderError as error:
                store.record_finding(catalog, 'codex', path, 'unreadable', str(error), time.time())
                continue
            if _belongs(result.cursor.get('cwd') or record['working_dir'], root) is not False:
                if project_db is None:
                    project_db = store.open_project_db(root, env)
                with project_db:
                    project_db.execute('BEGIN')
                    _store_checkpoints(project_db, 'codex', session_id, result.turns, None)
                store.put_codex_checkpoint_replay(catalog, root, session_id, path, inode, size,
                                                   version, result.cursor, not result.incomplete)
            incomplete |= result.incomplete
        return incomplete
    finally:
        if project_db is not None:
            project_db.close()
        catalog.close()


def peek_live_occupancy(root, client, session_id, path=None, env=None, budget=None):
    """Refreshes ONLY `sessions.last_context_tokens`/`last_context_window` for this session,
    never messages, turns, compactions or checkpoints, and never loads or matches prompt
    history at all.

    Milestone review of M3, finding B5: Claude's own `PostToolUse` registration (register.py's
    `claude_events()`; no other client registers it) called this module's own `import_session` on
    every tool call, which always loads and normalizes the WHOLE prompt-history file first
    (`_load_prompt_history`, unconditionally, before `_import_entry` even checks whether the
    session file changed) -- measured 0.28-0.81s per call against this machine's real
    ~8,800-line history, a cost PostToolUse's own arithmetic never needed: it asks only whether
    this session's current occupancy crossed a threshold, never which messages are the
    operator's own. This reads the session file alone, incrementally from the catalog's own
    LAST-STORED cursor (`_import_entry`'s own cursor, i.e. wherever the last full `import_session`
    -- always still run once per turn, at `Stop`, exactly as before M3 -- left off), the same
    cursor-based `reader.read_session` call `_import_entry` already makes. It deliberately never
    writes that cursor back to the catalog (`store.put_file_state` is never called here): the
    next full import, whether from another peek or from this turn's own `Stop`, must still start
    from the last FULL import's own position, never from a peek's, so nothing a peek reads is
    ever skipped by the full import that follows, and nothing is ever double-counted either --
    the full import classifies and stores every one of those same lines exactly once, on its own
    schedule, unaffected by how many times a peek re-read them in between.

    Any failure, or a reader with no live-occupancy cursor field at all, is a silent no-op: the
    checkpoint arithmetic then answers from whatever the store already has, exactly as it did
    before this function existed.
    """
    root = str(root)
    reader = _reader(client)
    if not path and hasattr(reader, '_db_path'):
        path = str(reader._db_path(env))
    if not path:
        return
    info = _stat(path)
    if info[0] is None:
        return
    deadline = time.monotonic() + (budget if budget is not None else 0.3)
    catalog = store.open_catalog_db(env)
    project_db = store.open_project_db(root, env)
    handle = reader.open_handle(env) if hasattr(reader, 'open_handle') else None
    try:
        from .reader import session_file
        entry = session_file(path, client, session_id)
        previous = store.get_file_state(catalog, client, entry.path, session_id, root)
        cursor = previous.get('cursor') if previous else None
        cursor = json.loads(cursor) if isinstance(cursor, str) else None
        try:
            result = reader.read_session(entry, cursor, deadline=deadline, handle=handle)
        except ReaderError:
            return
        cursor_dict = result.cursor if isinstance(result.cursor, dict) else {}
        last_context_tokens = cursor_dict.get('last_context_tokens')
        last_context_window = cursor_dict.get('last_context_window')
        if last_context_tokens is None and last_context_window is None:
            return
        working_dir = model = front_end = None
        if hasattr(reader, 'session_meta'):
            working_dir, model, front_end = reader.session_meta(result.cursor)
        working_dir = working_dir or entry.working_dir
        front_end = front_end or entry.front_end
        model = model or entry.model
        project_db.execute('BEGIN')
        store.upsert_session(project_db, client, session_id, working_dir, front_end, model, None, None,
                             last_context_tokens=last_context_tokens, last_context_window=last_context_window)
        project_db.commit()
    finally:
        if handle is not None:
            handle.close()
        project_db.close()
        catalog.close()
