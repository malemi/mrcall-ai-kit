"""Per-entry accounting of a client's prompt history against what the store actually imported
(gap B of the M2 report): after a full `import_project` has run, classify every prompt-history
entry of the project that did not become an operator message.

A history entry's text, normalized the same way origin rule 3 matches it, either appears
somewhere among the session's own stored messages (it was captured, whatever its final origin)
or it does not; the catalog's own `files` row for that (client, session_id, project_root) then
tells whether the session was ever discovered at all, belongs to this project, or belongs to
another one. This needs nothing beyond what `import_project` already wrote.
"""
from . import store, match, importer


def history_accounting(root, env=None, clients=None):
    """`{client: {"classes": {...}, "examples": [(session_id, class), ...]}}`.

    Classes: `never_sent` (a draft or placeholder entry the reader itself already marks),
    `slash_or_shell` (a *bare* `/`-prefixed command/skill invocation, with no arguments, or any
    `!`-prefixed shell-mode input -- design contract item 5: neither is ever a chat message, with
    or without a file; a command or skill invocation typed *with* arguments is a real message and
    belongs in `matched` instead, never here), `matched` (its text is already among the session's
    stored messages, under
    whatever origin that earned), `outside_project` (the session's file belongs to a different
    project), `draft` (Codex only: the session's own rollout was read in full for this project
    and holds no message with this text at all — the client's own UI cleared it before it was
    sent, per the probe), `matching_failure` (every other client: the session belongs here, was
    read in full, and still holds no message with this text — a real gap to repair), `unresolved`
    (no file for this session was ever discovered on this machine at all).
    """
    root = str(root)
    catalog = store.open_catalog_db(env)
    project_db = store.open_project_db(root, env)
    result = {}
    try:
        for client in (clients or importer.CLIENT_MODULES):
            reader = importer._reader(client)
            if not hasattr(reader, 'read_prompt_history'):
                continue
            by_session = {}
            for entry in reader.read_prompt_history(env):
                by_session.setdefault(entry.session_id, []).append(entry)
            classes = {'never_sent': 0, 'slash_or_shell': 0, 'matched': 0, 'outside_project': 0,
                      'draft': 0, 'matching_failure': 0, 'unresolved': 0}
            examples = []
            for session_id, entries in by_session.items():
                if session_id is None:
                    continue  # OpenCode: kept as seen, used for matching only (design contract).
                rows = project_db.execute(
                    'SELECT text FROM messages WHERE client=? AND session_id=?', (client, session_id)).fetchall()
                stored = {match.normalize(row['text']) for row in rows}
                file_row = catalog.execute(
                    'SELECT status FROM files WHERE client=? AND session_id=? AND project_root=?',
                    (client, session_id, root)).fetchone()
                for entry in entries:
                    if entry.is_draft or entry.is_placeholder or not entry.text:
                        classes['never_sent'] += 1
                        continue
                    if match.normalize(entry.text) in stored:
                        classes['matched'] += 1
                        continue
                    if match.is_bare_command_or_shell(entry.text):
                        classes['slash_or_shell'] += 1
                        continue
                    if file_row is None:
                        # No physical file was ever discovered for this session (Claude's 30-day
                        # deletion: a "file is gone" session already resolved to another project
                        # by `history_project`, or to none at all, never gets a catalog row).
                        resolved = reader.history_project(entry) if hasattr(reader, 'history_project') else None
                        label = 'outside_project' if resolved and resolved != root else 'unresolved'
                        classes[label] += 1
                        if len(examples) < 20:
                            examples.append((session_id, label))
                        continue
                    if file_row['status'] == 'unrelated':
                        classes['outside_project'] += 1
                        continue
                    label = 'draft' if client == 'codex' else 'matching_failure'
                    classes[label] += 1
                    if len(examples) < 20:
                        examples.append((session_id, label))
            result[client] = {'classes': classes, 'examples': examples}
    finally:
        project_db.close()
        catalog.close()
    return result
