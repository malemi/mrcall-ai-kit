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
import json
import os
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
            added_messages = added_turns = added_compactions = files_scanned = files_skipped = files_unreadable = 0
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
                if entry.unreadable:
                    store.record_finding(catalog, client, entry.path, 'unreadable', entry.unreadable, time.time())
                    files_unreadable += 1
                    continue
                inode, size = _stat(entry.path)
                if inode is None:
                    store.record_finding(catalog, client, entry.path, 'unreadable', 'vanished before read', time.time())
                    files_unreadable += 1
                    continue
                previous = None if rebuild else store.get_file_state(catalog, client, entry.path, entry.session_id, root)
                if previous and previous.get('inode') == inode and previous.get('size') == size and previous.get('status') in ('complete', 'unrelated'):
                    files_skipped += 1
                    continue
                cursor = previous.get('cursor') if previous else None
                cursor = json.loads(cursor) if isinstance(cursor, str) else None
                try:
                    result = reader.read_session(entry, cursor)
                except ReaderError as error:
                    store.record_finding(catalog, client, entry.path, 'unreadable', str(error), time.time())
                    files_unreadable += 1
                    continue
                files_scanned += 1
                working_dir = model = front_end = None
                if hasattr(reader, 'session_meta'):
                    working_dir, model, front_end = reader.session_meta(result.cursor)
                working_dir = working_dir or entry.working_dir
                front_end = front_end or entry.front_end
                model = model or entry.model
                session_id = (result.cursor or {}).get('session_id') if isinstance(result.cursor, dict) else None
                session_id = session_id or entry.session_id
                belongs = _belongs(working_dir, root)
                for finding in result.findings:
                    detail = finding.get('detail') if isinstance(finding, dict) else finding.detail
                    kind = finding.get('kind') if isinstance(finding, dict) else finding.kind
                    store.record_finding(catalog, client, entry.path, kind, detail, time.time())
                if belongs:
                    ats = [message.at for message in result.messages if message.at is not None]
                    ats += [turn.started_at for turn in result.turns if turn.started_at is not None]
                    first_at = min(ats) if ats else None
                    last_at = max(ats) if ats else None
                    store.upsert_session(project_db, client, session_id, working_dir, front_end, model, first_at, last_at)
                    # A client's history can be complete only for one front end (OpenCode's TUI):
                    # a session from another front end on that client gets rule 4, not rule 5,
                    # even though the client as a whole has no complete history.
                    complete_history = (getattr(reader, 'COMPLETE_HISTORY', False)
                                        or (client == 'opencode' and front_end != 'tui'))
                    activated = paths.is_active()
                    started_after = activated and (first_at or 0) >= _activation_time()
                    for message in result.messages:
                        if store.message_exists(project_db, client, session_id, message.id):
                            continue
                        prompt_match = _match_prompt(history_by_session, history_loose, session_id, message.text)
                        decided, rule = origin.classify(
                            message.text, message.at, message.client_marked_origin, prompt_match,
                            complete_history, started_after)
                        reference = None
                        if decided == 'operator':
                            reference = _reference(session_id, message.id)
                        state = 'imported' if not activated or (message.at or 0) < _activation_time() else 'open'
                        if decided != 'operator':
                            state = None
                        store.insert_message(project_db, client, session_id, message.id, message.turn_id,
                                             message.at, message.text, decided, rule, reference, state)
                        added_messages += 1
                    for turn in result.turns:
                        store.upsert_turn(project_db, client, session_id, turn)
                        added_turns += 1
                    for compaction in result.compactions:
                        store.insert_compaction(project_db, client, session_id, compaction)
                        added_compactions += 1
                    project_db.commit()
                store.put_file_state(catalog, client, entry.path, root, 'session', session_id, inode, size,
                                     result.cursor, 'complete' if belongs else 'unrelated', time.time(), working_dir)
                catalog.commit()
            if timed_out:
                break
            # A session whose own file is gone but whose prompts a complete history still holds
            # is not yet synthesized as a session here (a stated limit; see the report).
            stats[client] = {'messages_added': added_messages, 'turns_added': added_turns,
                             'compactions_added': added_compactions, 'files_scanned': files_scanned,
                             'files_skipped': files_skipped, 'files_unreadable': files_unreadable}
    finally:
        project_db.close()
        catalog.close()
    stats['timed_out'] = timed_out
    stats['elapsed_seconds'] = time.monotonic() - start
    return stats


def _activation_time():
    try:
        return float(paths.activation_flag_path().read_text().strip())
    except (OSError, ValueError):
        return time.time()


def _reference(session_id, message_id):
    return 'op-' + hashlib.sha256((session_id + ':' + str(message_id)).encode()).hexdigest()[:10]


def _load_prompt_history(reader, env):
    """Every prompt-history entry, indexed for the origin rule's rule 3.

    `by_session[session_id]` holds entries with a session id (Claude Code, Codex); `loose` holds
    every entry's text for a client whose history carries none (OpenCode), matched by text alone.
    """
    by_session = defaultdict(list)
    loose = []
    if not hasattr(reader, 'read_prompt_history'):
        return by_session, loose
    for entry in reader.read_prompt_history(env):
        if entry.is_draft or entry.is_placeholder or not entry.text:
            continue
        if entry.session_id:
            by_session[entry.session_id].append(entry.text)
        else:
            loose.append(entry.text)
    return by_session, loose


def _match_prompt(by_session, loose, session_id, text):
    """True/False once a prompt history exists for this client; None when there is none at all."""
    if not by_session and not loose:
        return None
    for candidate in by_session.get(session_id, ()):
        if match.matches(candidate, text):
            return True
    for candidate in loose:
        if match.matches(candidate, text):
            return True
    return False
