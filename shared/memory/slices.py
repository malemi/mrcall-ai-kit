"""The two bounded texts memory hands to a session without it asking (design contract, section 6).

Both bounds are hard limits on UTF-8 bytes, envelope included (task: "Bounds are bytes of
UTF-8, hard: 4,096 for the startup member and 8,192 for the after-compaction text, envelope
included"); a message that does not fit in what is left is cut with a visible mark, never
silently dropped, and what is left out is counted both in the returned member and in the text
itself.
"""
import time

from . import store, paths

STARTUP_BOUND = 4096
AFTER_COMPACTION_BOUND = 8192

_CUT_MARK = '…[cut at the bound]'
_MIN_CUT_BYTES = 32  # below this, a fragment is not worth showing; it is counted as left out whole.


def _envelope(kind, body):
    return f'<mrcall-kit-memory kind="{kind}">\n{body}\n</mrcall-kit-memory>'


def _envelope_overhead(kind):
    return len(_envelope(kind, '').encode('utf-8'))


def _fit(lines, bound, header_bytes=0, marks=None):
    """Keep `lines` (newest first), in UTF-8 bytes, until `bound` (minus `header_bytes` for the
    envelope around them) is exhausted. The first line that does not fit in what remains is cut
    in place — with `marks[i]` (default a generic mark) appended, so the cut carries a visible
    mark and, where the caller supplied one, that message's own reference — rather than dropped
    outright for being long; every line after that is left out whole. Returns `(kept_lines,
    shown, omitted_lines, omitted_bytes)`.
    """
    kept, used, shown = [], header_bytes, 0
    omitted_lines, omitted_bytes = 0, 0
    exhausted = False
    for index, line in enumerate(lines):
        line_bytes = line.encode('utf-8')
        if exhausted:
            omitted_lines += 1
            omitted_bytes += len(line_bytes)
            continue
        separator = 1 if kept else 0
        remaining = bound - used - separator
        if len(line_bytes) <= remaining:
            kept.append(line)
            used += len(line_bytes) + separator
            shown += 1
            continue
        mark = marks[index] if marks is not None else _CUT_MARK
        mark_bytes = mark.encode('utf-8')
        room = remaining - len(mark_bytes)
        if room >= _MIN_CUT_BYTES:
            cut_text = line_bytes[:room].decode('utf-8', 'ignore')
            kept.append(cut_text + mark)
            used = bound
            shown += 1
            omitted_bytes += len(line_bytes) - len(cut_text.encode('utf-8'))
        else:
            omitted_lines += 1
            omitted_bytes += len(line_bytes)
        exhausted = True
    return kept, shown, omitted_lines, omitted_bytes


def _with_omission_notice(lines, bound, header_bytes, kind, label, marks=None):
    """`_fit`, then — only if anything was left out — a second pass that reserves room for a
    notice stating the bound and what remains, appended last (oldest position) so the newest
    material stays first. Two passes because the notice's own size is not known until the first
    pass reports what was omitted."""
    kept, shown, omitted_lines, omitted_bytes = _fit(lines, bound, header_bytes, marks)
    if not omitted_lines and not omitted_bytes:
        return kept, shown, 0, 0
    reserve = 256
    kept, shown, omitted_lines, omitted_bytes = _fit(lines, bound, header_bytes + reserve, marks)
    notice = (f'({omitted_lines} earlier {label} ({omitted_bytes} bytes) left out, remaining '
              f'past the {bound}-byte bound for this {kind}; use recall for the rest.)')
    notice_bytes = notice.encode('utf-8')
    if len(notice_bytes) > reserve:
        notice = notice_bytes[:reserve].decode('utf-8', 'ignore')
    kept.append(notice)
    return kept, shown, omitted_lines, omitted_bytes


def startup_slice(root, env=None):
    """`{"text":..., "bytes":N, "bound":4096, "open_total":N, "open_shown":N, "remaining_bytes":N}`
    or `None` when the repository has no store yet — this never creates one (a reading command
    or the startup text with no store for the repository answers that there is none)."""
    db_path = paths.project_db_path(root, env, ensure=False)
    if not db_path.exists():
        return None
    try:
        conn = store.open_project_db(root, env)
    except Exception:
        return None
    try:
        open_rows = conn.execute(
            "SELECT reference, client, session_id, at, text FROM messages WHERE state='open' ORDER BY at DESC").fetchall()
        # The closing exchange is the LAST OPERATOR message of the project's most recent session
        # (the newest message of any origin decides which session is "most recent"), and that
        # turn's final answer — never a message of another origin shown as the operator's.
        latest = conn.execute("SELECT client, session_id FROM messages ORDER BY at DESC LIMIT 1").fetchone()
        closing = answer = None
        if latest:
            closing = conn.execute(
                "SELECT reference, client, session_id, at, text, turn_id FROM messages "
                "WHERE client=? AND session_id=? AND origin='operator' ORDER BY at DESC LIMIT 1",
                (latest['client'], latest['session_id'])).fetchone()
            if closing:
                answer = conn.execute(
                    "SELECT final_answer FROM turns WHERE client=? AND session_id=? AND turn_id=? "
                    "AND final_answer IS NOT NULL",
                    (closing['client'], closing['session_id'], closing['turn_id'])).fetchone()
        lines = [f"[{row['reference']}] {row['client']}/{row['session_id']}: {row['text']}" for row in open_rows]
        if closing:
            lines.append(f"[{closing['reference']}] Most recent session "
                         f"({closing['client']}/{closing['session_id']}) operator: {closing['text']}")
            if answer and answer['final_answer']:
                lines.append(f"Most recent session answer: {answer['final_answer']}")
        overhead = _envelope_overhead('startup')
        kept, shown, _omitted_lines, omitted_bytes = _with_omission_notice(
            lines, STARTUP_BOUND, overhead, 'startup message', 'message(s)')
        body = '\n'.join(kept)
        text = _envelope('startup', body) if body else None
        return {'text': text, 'bytes': len(text.encode('utf-8')) if text else 0, 'bound': STARTUP_BOUND,
                'open_total': len(open_rows), 'open_shown': min(shown, len(open_rows)),
                'remaining_bytes': omitted_bytes}
    finally:
        conn.close()


def after_compaction_slice(root, client, session_id, env=None):
    """The session's own operator messages, verbatim, with its latest checkpoint, inside the
    envelope; `''` when the repository has no store yet (creates none) or the session has
    nothing to say."""
    db_path = paths.project_db_path(root, env, ensure=False)
    if not db_path.exists():
        return ''
    try:
        conn = store.open_project_db(root, env)
    except Exception:
        return ''
    try:
        rows = conn.execute(
            "SELECT reference, at, text FROM messages WHERE client=? AND session_id=? AND origin='operator' "
            "ORDER BY at DESC", (client, session_id)).fetchall()
        checkpoint = conn.execute(
            "SELECT text FROM checkpoints WHERE client=? AND session_id=? ORDER BY at DESC LIMIT 1",
            (client, session_id)).fetchone()
        if not rows and not checkpoint:
            return ''
        lines = [row['text'] for row in rows]  # verbatim, newest-first for the bound
        marks = [f'{_CUT_MARK} [{row["reference"]}]' for row in rows]
        overhead = _envelope_overhead('after-compaction')
        checkpoint_cost = 0
        checkpoint_line = None
        if checkpoint and checkpoint['text']:
            checkpoint_line = 'Latest checkpoint:\n' + checkpoint['text']
            checkpoint_cost = len(checkpoint_line.encode('utf-8')) + 2  # the blank line joining it
        kept, _shown, _omitted_lines, omitted_bytes = _with_omission_notice(
            lines, AFTER_COMPACTION_BOUND, overhead + checkpoint_cost, 'after-compaction', 'operator message(s)',
            marks=marks)
        kept = list(reversed(kept))  # back to chronological order
        body_lines = list(kept)
        if checkpoint_line:
            body_lines.append(checkpoint_line)
        return _envelope('after-compaction', '\n\n'.join(body_lines))
    finally:
        conn.close()


def record_after_compaction_delivery(root, client, session_id, text, env=None):
    """D13 (native, round 2): one row per time `text` (the already-enveloped after-compaction
    text `after_compaction_slice` returned) was actually handed to a session -- on OpenCode,
    where the client itself stores the `context` hook's own text nowhere, this row and the
    plugin's own log are the only evidence it was ever delivered at all (docs/memory.md, "After
    a compaction"). A no-op when there is no text, or no store to record it in."""
    if not text:
        return
    db_path = paths.project_db_path(root, env, ensure=False)
    if not db_path.exists():
        return
    conn = store.open_project_db(root, env)
    try:
        compaction = conn.execute(
            'SELECT at FROM compactions WHERE client=? AND session_id=? ORDER BY at DESC LIMIT 1',
            (client, session_id)).fetchone()
        store.insert_after_compaction_delivery(conn, client, session_id, time.time(),
                                               len(text.encode('utf-8')),
                                               compaction['at'] if compaction else None)
        conn.commit()
    finally:
        conn.close()
