"""The two bounded texts memory hands to a session without it asking (design contract, section 6)."""
import json

from . import store, paths

STARTUP_BOUND = 4096
AFTER_COMPACTION_BOUND = 8192


def _envelope(kind, body):
    return f'<mrcall-kit-memory kind="{kind}">\n{body}\n</mrcall-kit-memory>'


def _fit(lines, bound, header=''):
    """Keep lines, newest first, until adding one more would cross `bound`; count what is left."""
    kept, used, shown = [], len(header), 0
    for line in lines:
        cost = len(line) + 1
        if kept and used + cost > bound:
            break
        kept.append(line)
        used += cost
        shown += 1
    return kept, shown


def startup_slice(root, env=None):
    """`{"text":..., "bytes":N, "bound":4096, "open_total":N, "open_shown":N, "remaining_bytes":N}` or None."""
    try:
        conn = store.open_project_db(root, env)
    except Exception:
        return None
    try:
        open_rows = conn.execute(
            "SELECT reference, client, session_id, at, text FROM messages WHERE state='open' ORDER BY at DESC").fetchall()
        closing = conn.execute(
            "SELECT client, session_id, msg_id, at, text, turn_id FROM messages ORDER BY at DESC LIMIT 1").fetchone()
        answer = None
        if closing:
            answer = conn.execute(
                "SELECT final_answer FROM turns WHERE client=? AND session_id=? AND turn_id=? AND final_answer IS NOT NULL",
                (closing['client'], closing['session_id'], closing['turn_id'])).fetchone()
        lines = [f"[{row['reference']}] {row['client']}/{row['session_id']}: {row['text']}" for row in open_rows]
        if closing:
            lines.append(f"Most recent session ({closing['client']}/{closing['session_id']}) operator: {closing['text']}")
            if answer and answer['final_answer']:
                lines.append(f"Most recent session answer: {answer['final_answer']}")
        kept, shown = _fit(lines, STARTUP_BOUND)
        body = '\n'.join(kept)
        text = _envelope('startup', body) if body else None
        return {'text': text, 'bytes': len(body), 'bound': STARTUP_BOUND,
                'open_total': len(open_rows), 'open_shown': min(shown, len(open_rows)),
                'remaining_bytes': max(0, sum(len(line) + 1 for line in lines) - len(body))}
    finally:
        conn.close()


def after_compaction_slice(root, client, session_id, env=None):
    """The session's own operator messages, verbatim, with its latest checkpoint, inside the envelope."""
    try:
        conn = store.open_project_db(root, env)
    except Exception:
        return ''
    try:
        rows = conn.execute(
            "SELECT at, text FROM messages WHERE client=? AND session_id=? AND origin='operator' ORDER BY at ASC",
            (client, session_id)).fetchall()
        checkpoint = conn.execute(
            "SELECT text FROM checkpoints WHERE client=? AND session_id=? ORDER BY at DESC LIMIT 1",
            (client, session_id)).fetchone()
        if not rows and not checkpoint:
            return ''
        lines = [row['text'] for row in reversed(rows)]  # newest-first for the bound, reversed back below
        kept, shown = _fit(lines, AFTER_COMPACTION_BOUND)
        kept = list(reversed(kept))
        body_lines = list(kept)
        if checkpoint and checkpoint['text']:
            body_lines.append('Latest checkpoint:\n' + checkpoint['text'])
        remaining = len(rows) - shown
        if remaining > 0:
            body_lines.insert(0, f'({remaining} earlier operator message(s) omitted; use recall session.)')
        return _envelope('after-compaction', '\n\n'.join(body_lines))
    finally:
        conn.close()
