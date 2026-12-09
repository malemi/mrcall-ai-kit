"""The two bounded texts memory hands to a session without it asking (design contract, section 6).

Both bounds are hard limits on UTF-8 bytes, envelope included (task: "Bounds are bytes of
UTF-8, hard: 4,096 for the startup member and 8,192 for the after-compaction text, envelope
included"); a message that does not fit in what is left is cut with a visible mark, never
silently dropped, and what is left out is counted both in the returned member and in the text
itself.
"""
import datetime
import sqlite3
import time

from . import store, paths, register

STARTUP_BOUND = 4096
AFTER_COMPACTION_BOUND = 8192

_CUT_MARK = '…[cut at the bound]'
_MIN_CUT_BYTES = 32  # below this, a fragment is not worth showing; it is counted as left out whole.
_NOTICE_RESERVE = 256  # upper bound on the omission notice `_with_omission_notice` appends.

# `startup_slice`'s own health check (doc-check.py's startup orientation): three conditions the
# code can already see, each turned into one plain sentence that names `recall status` as the
# next step. Silent when none applies -- the operator forgets this feature exists on purpose,
# and the whole point is to stay quiet until there is something worth one more command.

# A hook failure is appended to the store root's own `hook.log` forever (`session_recall.py`'s
# `_hook_log`); without a window, a single failure fixed months ago would warn on every startup
# from then on. One day is long enough to survive the gap between one session and the next, and
# short enough that an ongoing problem -- which keeps appending fresh lines inside this same
# window on every call that still fails -- never actually falls silent on its own.
HOOK_FAILURE_RECENT_SECONDS = 24 * 60 * 60

# A finding is recorded once per distinct (client, path, kind, detail) and never updated again
# (`store.record_finding`'s own de-duplication), so its own `at` is when the finding was first
# RECORDED, not when the session it describes was actually written. A once-off backfill (the
# first `recall import` of a client's whole history, or a later `--rebuild`) can therefore stamp
# a batch of genuinely old findings with a shared, recent-looking `at` -- real evidence on the
# maintainer's own machine (2026-12-09): the first-ever import of Codex's full history produced
# 24 `unparsable-line` findings on session files from September through November, all sharing
# one `at` from that one import. A week is long enough to span the gap between an occasional full
# `recall import` (the only thing that discovers a new file at all) and the next startup that
# reads what it found, short enough that an old backfill batch falls silent again; the finding
# KINDS below are chosen so that this residual backfill risk falls on a kind rare enough that
# accepting it is worth staying simple, rather than reading every candidate file's own `stat`
# (tried first, and reverted: a currently-growing session file's mtime reads as "now" regardless
# of how old the one bad line inside it actually is, and Codex's own retention rewrites an old
# rollout as a fresh, differently-named compressed file after seven days, so even a stat-based
# "was this file touched recently" answered "yes" for files from October).
FINDING_RECENT_SECONDS = 7 * 24 * 60 * 60

# Finding kinds that mean a record was actually lost. `unfamiliar-record-type` -- a whole record
# type the reader does not even recognise, so whatever it carried is gone -- `unreadable` (minus
# its own benign detail below), and `empty-message` (OpenCode's own reader, `opencode.py`: a
# user record whose own text field has moved still becomes a stored message, empty, which this
# kind now reports) are unconditional: every real instance of any of the three on the
# maintainer's own machine is rare (`SELECT kind FROM findings`, 2026-12-09: zero) and
# unambiguous. `unparsable-line` -- one malformed line inside a file the reader otherwise reads
# fine -- is NOT unconditional on its own: milestone review 1 (2026-12-09) found every one of the
# real 24 instances on the maintainer's own machine traced to a long-closed historical file or a
# one-off write race in a file still being appended to, neither ongoing loss; but excluding the
# KIND outright, as a first version of this check did, hides exactly the case this advisory
# exists for -- the same review found a session file written with the wrong line framing (a
# client formatting each record as pretty-printed JSON instead of one compact object per line)
# produces ONLY `unparsable-line` findings, dozens of them, and stores no message at all; and
# milestone review 2 (2026-12-09), finding 2a found a NARROWER version of the same thing a
# zero-message rule alone cannot see: a file that stored ONE message before its own format
# changed mid-stream, losing everything after (reproduced: 1 message, 607 `unparsable-line`
# findings, silence). `_recent_lost_findings`'s own `unparsable-line` branch (through `_file_
# message_count`) therefore counts a file once, not per bad line, when its own unparsable-line
# count is STRICTLY MORE than the messages any project that fully scanned it actually stored for
# it -- zero messages included, since any positive bad-line count is already more than zero.
# Strictly more, not "at least as many", on real evidence: three of the real machine's own 13
# flagged files are themselves tiny sessions (1-3 messages) with an equally small, exactly EQUAL
# bad-line count (1-of-1, 1-of-1, 3-of-3) -- real noise indistinguishable in scale from the
# other 10 real files this rule must stay silent about (round 1's own "at most 5 in one file"),
# not the reviewer's own 607-against-1 shape. A reader getting a FEW things wrong in an
# otherwise-busy file (the real 24, each outnumbered by far more good messages, or tied with a
# small one) stays the accepted case; a reader getting MORE wrong than right is exactly "the
# readers can no longer read this session file".
# OpenCode's own reader emits no finding beyond `empty-message` above, so a change to any OTHER
# field (an assistant's own token/model field, a compaction record, anything beyond a user
# message's own text) still goes unseen by this check; it either keeps working (a renamed table/
# moved field `opencode.py`'s other queries still happen to satisfy) or makes the whole `recall
# slice startup` call itself fail, which `doc-check.py`'s existing, separate advisory ("`recall
# slice startup` failed: ...") already reports -- a pre-existing path this check does not touch.
_LOST_RECORDING_FINDING_KINDS = ('unreadable', 'unfamiliar-record-type', 'unparsable-line', 'empty-message')
# `importer.py`'s own 'vanished before read': the file existed at discovery but was gone by the
# time its own read was attempted -- the ordinary shape of a client's own retention deleting an
# old session between the two (Claude Code's default 30-day cleanup; docs/memory.md, "Old
# session files"), not evidence that anything new was lost.
_BENIGN_UNREADABLE_DETAIL = 'vanished before read'


def _envelope(kind, body):
    return f'<mrcall-kit-memory kind="{kind}">\n{body}\n</mrcall-kit-memory>'


def _envelope_overhead(kind):
    return len(_envelope(kind, '').encode('utf-8'))


def _fit(lines, bound, header_bytes=0, marks=None, sep_bytes=1):
    """Keep `lines` (newest first), in UTF-8 bytes, until `bound` (minus `header_bytes` for the
    envelope around them) is exhausted. The first line that does not fit in what remains is cut
    in place — with `marks[i]` (default a generic mark) appended, so the cut carries a visible
    mark and, where the caller supplied one, that message's own reference — rather than dropped
    outright for being long; every line after that is left out whole. `sep_bytes` is the exact
    number of bytes the caller's own join will place between two kept lines (1 for `'\\n'.join`,
    2 for `'\\n\\n'.join`): it must match the caller's actual join or the bound stops being hard
    (task: "after-compaction NOT hard" — the join was `'\\n\\n'` while this counted 1 byte).
    Returns `(kept_lines, shown, omitted_lines, omitted_bytes)`.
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
        separator = sep_bytes if kept else 0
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


def _with_omission_notice(lines, bound, header_bytes, kind, label, marks=None, sep_bytes=1):
    """`_fit`, then — only if anything was left out — a second pass that reserves room for a
    notice stating the bound and what remains, appended last (oldest position) so the newest
    material stays first. Two passes because the notice's own size is not known until the first
    pass reports what was omitted."""
    kept, shown, omitted_lines, omitted_bytes = _fit(lines, bound, header_bytes, marks, sep_bytes)
    if not omitted_lines and not omitted_bytes:
        return kept, shown, 0, 0
    reserve = _NOTICE_RESERVE
    kept, shown, omitted_lines, omitted_bytes = _fit(lines, bound, header_bytes + reserve, marks, sep_bytes)
    notice = (f'({omitted_lines} earlier {label} ({omitted_bytes} bytes) left out, remaining '
              f'past the {bound}-byte bound for this {kind}; use recall for the rest.)')
    notice_bytes = notice.encode('utf-8')
    # The notice joins onto `kept` the same way every other line does (the caller's own
    # `sep_bytes`-wide separator); reserving only `reserve` for the notice text itself, with no
    # headroom for that join, is exactly the kind of one-join-too-many miscount this function
    # exists to avoid, so the truncation ceiling leaves `sep_bytes` out for it.
    max_notice = max(0, reserve - sep_bytes)
    if len(notice_bytes) > max_notice:
        notice = notice_bytes[:max_notice].decode('utf-8', 'ignore')
    kept.append(notice)
    return kept, shown, omitted_lines, omitted_bytes


def recent_hook_failures(env=None, now=None):
    """How many lines of the store root's own `hook.log` (`session_recall.py`'s `_hook_log`) fall
    inside `HOOK_FAILURE_RECENT_SECONDS` of `now` (real time by default). Each line now opens
    with an ISO-8601 UTC timestamp (`_hook_log`'s own write); an older line written before this
    change carries none and is skipped here -- never counted as recent, but still read back whole
    by `recall status` (`cmd_status`'s own `hook_log['recent']`), so it stays just as readable as
    before, only without a recency opinion attached. Reading alone: `hook.log` is never created by
    this call, matching every other slice ("the startup text never creates one").

    Milestone review 1 (2026-12-09), finding 4: a missing log genuinely means zero failures (the
    common case: the feature has never failed yet), so `FileNotFoundError` alone answers `0`.
    Any OTHER `OSError` (the file exists but cannot be read -- permissions, a directory in its
    place) means the real count is simply unknown, never zero, and is left to propagate: this
    function's own caller decides what that is worth (`startup_health`'s existing catch-all
    turns it into one advisory sentence; `cmd_status` reports it rather than a false `0`)."""
    try:
        lines = (paths.store_root(env) / 'hook.log').read_text(encoding='utf-8', errors='replace').splitlines()
    except FileNotFoundError:
        return 0
    cutoff = (now if now is not None else time.time()) - HOOK_FAILURE_RECENT_SECONDS
    count = 0
    for line in lines:
        token = line.split(' ', 1)[0]
        try:
            at = datetime.datetime.fromisoformat(token).timestamp()
        except ValueError:
            continue
        if at >= cutoff:
            count += 1
    return count


def _open_other_project_readonly(project_root, env):
    """Milestone review 2 (2026-12-09), N3: a startup read of ONE project must never open,
    migrate or fail on a DIFFERENT project's own store just because a flagged session file
    happens to have been scanned there too -- `store.open_project_db` auto-migrates a real
    version-2 layout to version 3 (a write) and raises `LayoutMismatch` for anything older still
    (neither belongs in a read-only cross-project lookup a startup health check performs on
    someone else's project). This instead opens a plain SQLite `mode=ro` connection, which
    cannot write under any circumstances, and simply declines (`None`) a layout this function
    does not already know how to read, rather than migrating or raising. `None` also when the
    file does not exist or cannot be opened this way."""
    db_path = paths.project_db_path(project_root, env, ensure=False)
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        conn.row_factory = sqlite3.Row
        version = conn.execute('PRAGMA user_version').fetchone()[0]
    except sqlite3.Error:
        return None
    if version != store.LAYOUT_VERSION:
        conn.close()
        return None
    return conn


def _file_message_count(catalog_conn, env, client, path, project_conns):
    """Milestone review 1 (2026-12-09), finding 1, and milestone review 2 (2026-12-09), finding
    2a: how many messages `client`'s own reader actually stored for `path`'s session, in
    whichever project fully scanned it and judged it its own -- or `None` when that cannot be
    confirmed at all (stay silent rather than guess), across every `files` row the catalog holds
    for this `(client, path)` (one physical session file can be scanned under more than one
    `project_root`). `_belongs`, the thing that decides a scanned file's own `status`, is itself
    computed from content the reader parsed OUT OF the file (its own `cwd`); a file so corrupted
    that NOTHING parses can therefore never reach `status='complete'` for its real project
    either -- exactly the shape a wholly pretty-printed-JSON file takes, confirmed by running
    it: every row for one carries `working_dir IS NULL` and `status='unrelated'`, structurally,
    not because it truly belongs elsewhere. A row that DID resolve `working_dir` (non-null)
    proves the reader read SOMETHING real out of the file, so `'unrelated'` there means
    genuinely "not this project", never corruption -- real evidence, 2026-12-09: a long Codex
    rollout whose own `cwd` the reader correctly read as the containing meta-repository was
    `'unrelated'` for a child repository it also happens to sit under, with no row at all yet
    for its real home project; treating that as "zero messages" would have been a false
    positive. So:

    - No `files` row at all (an import killed between recording the finding and writing this
      file's own state, or an `entry.unreadable` short-circuit that skips `_import_entry` --
      neither reached for `unparsable-line`/`unfamiliar-record-type` ordinarily) -> `None`.
    - No row with a resolved `working_dir` at all -> the reader learned nothing, ever -> `0`.
    - At least one resolved `working_dir` -> only a `status='complete'` row (a project that
      scanned the WHOLE file and judged it its own) counts as confirming evidence; the highest
      message count any such project's own store holds for this session, or `None` when none is
      `'complete'` yet (nothing confirmed) or every `'complete'` project's own store could not
      be opened this way.

    Opens only a store that already exists, read-only and never migrating or raising on a
    layout it does not already match (`_open_other_project_readonly`, N3 above) -- and only
    once per `project_root` for the whole call this participates in: `project_conns`, owned and
    closed by the caller (`_recent_lost_findings`), caches the connection across every distinct
    file this check runs on, since a machine with a handful of projects and a dozen flagged
    files would otherwise reopen the same few project stores repeatedly (measured against the
    maintainer's own real catalog, 2026-12-09, 13 distinct flagged files across 6 projects:
    ~190ms opening a fresh connection every time, ~40-60ms cached -- still the largest single
    share of this whole health check's own cost, but small next to the budget-bounded prompt-
    history import `recall slice startup` already pays beside it, and not a further reduction
    this task pursued)."""
    rows = catalog_conn.execute(
        "SELECT project_root, session_id, status, working_dir FROM files WHERE client=? AND path=? "
        "AND session_id IS NOT NULL", (client, path)).fetchall()
    if not rows:
        return None
    if not any(row['working_dir'] for row in rows):
        return 0
    complete_rows = [row for row in rows if row['status'] == 'complete']
    if not complete_rows:
        return None
    best = None
    for row in complete_rows:
        root = row['project_root']
        if root not in project_conns:
            project_conns[root] = _open_other_project_readonly(root, env)
        conn = project_conns[root]
        if conn is None:
            continue
        found = conn.execute('SELECT count(*) FROM messages WHERE client=? AND session_id=?',
                             (client, row['session_id'])).fetchone()[0]
        best = found if best is None else max(best, found)
    return best


def _recent_lost_findings(env=None, now=None):
    """How many session files, of a kind that means a record was actually lost
    (`_LOST_RECORDING_FINDING_KINDS`, excluding the one benign `unreadable` detail), were
    recorded inside `FINDING_RECENT_SECONDS` of `now`. `unreadable`/`unfamiliar-record-type`/
    `empty-message` count their own finding rows directly; `unparsable-line` is grouped by its
    own distinct `(client, path)` first and counts the FILE once -- never once per bad line --
    when its own bad-line count is STRICTLY MORE than `_file_message_count` for it (its own
    comment, and `_LOST_RECORDING_FINDING_KINDS`'s, explain why "strictly more", not "at
    least"; a `None` count, unconfirmed, never counts). Never opens, let alone creates, the
    catalog when it does not already exist."""
    catalog_path = paths.catalog_db_path(env, ensure=False)
    if not catalog_path.exists():
        return 0
    cutoff = (now if now is not None else time.time()) - FINDING_RECENT_SECONDS
    conn = store.open_catalog_db(env)
    project_conns = {}  # project_root -> open connection or None; see _file_message_count
    try:
        rows = conn.execute(
            'SELECT client, path, kind, detail FROM findings WHERE at IS NOT NULL AND at >= ?',
            (cutoff,)).fetchall()
        count = 0
        unparsable_counts = {}
        for row in rows:
            kind = row['kind']
            if kind not in _LOST_RECORDING_FINDING_KINDS:
                continue
            if kind == 'unreadable':
                if row['detail'] == _BENIGN_UNREADABLE_DETAIL:
                    continue
                count += 1
            elif kind in ('unfamiliar-record-type', 'empty-message'):
                count += 1
            elif kind == 'unparsable-line':
                key = (row['client'], row['path'])
                unparsable_counts[key] = unparsable_counts.get(key, 0) + 1
        for (client, path), bad_count in unparsable_counts.items():
            message_count = _file_message_count(conn, env, client, path, project_conns)
            if message_count is not None and bad_count > message_count:
                count += 1
        return count
    finally:
        for project_conn in project_conns.values():
            if project_conn is not None:
                project_conn.close()
        conn.close()


def _registration_losses(root, env=None):
    """Clients the kit's own per-client activation record (`register.read_activated_clients`)
    says are on whose current registration (`register.state()`) is not fully present. Returns
    `[(client, "hook"|"plugin"), ...]`.

    Milestone review 2 (2026-12-09), finding 1: a client with no entry in that record is NEVER
    reported here, however this project's own store looks -- every import fills the store from
    every client's own session files regardless of whether that client's hooks were ever
    registered (the default `recall on` deliberately leaves Codex out entirely), so "this
    project's store holds a session from it" is not evidence it was ever activated, and a first
    version of this check that read it that way warned, on every startup, about a client the
    operator had simply never turned on. This stays strictly read-only: it reports nothing for a
    client the record has no entry for yet, and never writes one itself. Filling that gap, once,
    from each client's own CURRENT registration, is a write-capable path's own job --
    `register.seed_activated_clients`, called from a hook entry, `recall on`/`recall off`, and
    `recall import`, documented in `docs/memory.md`'s own "Limits" for exactly what an
    installation that has not reached one of those yet can and cannot detect."""
    activation = register.state()
    recorded = register.read_activated_clients()
    losses = []
    for client in ('claude', 'codex', 'opencode'):
        info = activation.get(client) or {}
        if not info.get('installed'):
            continue
        if client not in recorded:
            continue
        if recorded[client] and not info.get('enabled'):
            losses.append((client, 'plugin' if client == 'opencode' else 'hook'))
    return losses


def startup_health(root, env=None):
    """The startup orientation's own health advisory: zero or more plain English sentences, each
    naming `recall status` as the next step, for a condition the code can see right now. All
    three conditions are machine-wide and read-only: the registration check
    (`_registration_losses`) never opens a store at all, and the findings check
    (`_recent_lost_findings`) only ever opens a store that already exists, read-only, never
    creating or migrating one (`_open_other_project_readonly`, milestone review 2's own N3).
    Never raises: an error computing one condition becomes one sentence naming it, and never
    discards a warning a DIFFERENT condition already found (milestone review 1's own non-
    blocking note, 2026-12-09: a shared catch-all around the whole function used to drop every
    already-collected warning the moment any one condition raised)."""
    warnings = []
    try:
        failures = recent_hook_failures(env)
        if failures:
            warnings.append(
                f"memory: {failures} hook failure(s) were logged in the last 24 hours; "
                "run `recall status` to see them.")
    except Exception:
        warnings.append("memory: the hook-failure check itself failed; run `recall status` to check by hand.")
    try:
        lost = _recent_lost_findings(env)
        if lost:
            warnings.append(
                f"memory: {lost} session file record(s) could not be fully read in the last 7 "
                "days; run `recall status` to see which.")
    except Exception:
        warnings.append("memory: the session-file check itself failed; run `recall status` to check by hand.")
    try:
        for client, registration_kind in _registration_losses(root, env):
            warnings.append(
                f"memory: the {client} {registration_kind} registration is missing even though "
                "the kit was activated; run `recall status` to see what changed.")
    except Exception:
        warnings.append("memory: the registration check itself failed; run `recall status` to check by hand.")
    return warnings


def startup_slice(root, env=None):
    """`{"text":..., "bytes":N, "bound":4096, "open_total":N, "open_shown":N, "remaining_bytes":N}`,
    plus a `"health"` list when there is anything worth a warning (see `startup_health`), or
    `None` when the repository has no store yet and health has nothing to say either — this
    never creates a store (a reading command or the startup text with no store for the repository
    answers that there is none)."""
    health = startup_health(root, env)
    db_path = paths.project_db_path(root, env, ensure=False)
    if not db_path.exists():
        return {'health': health} if health else None
    try:
        conn = store.open_project_db(root, env)
    except Exception:
        return {'health': health} if health else None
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
        result = {'text': text, 'bytes': len(text.encode('utf-8')) if text else 0, 'bound': STARTUP_BOUND,
                  'open_total': len(open_rows), 'open_shown': min(shown, len(open_rows)),
                  'remaining_bytes': omitted_bytes}
        if health:
            result['health'] = health
        return result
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
        sep_bytes = 2  # the body is joined with the blank line '\n\n' below; `_fit` must count
                       # the same separator width it is given, or the bound stops being hard
                       # (task: "after-compaction NOT hard: 10063 B with 2500 short messages").
        # Task item 7: a hook's own one-second budget can cut the import behind this text short
        # on a session's first, largest read; this text then says so, in a fixed, short sentence
        # (never dynamically sized, so it never itself competes for room the way the checkpoint
        # or an omitted message does) carved out of the bound up front, right beside the other
        # reservations below.
        incomplete_note = None
        incomplete_cost = 0
        try:
            if store.import_incomplete(conn, client, session_id):
                incomplete_note = ('(the import behind this text is incomplete: this session\'s own file '
                                   'was only partially read before the one-second budget ran out; the '
                                   'next read picks up the rest.)')
                incomplete_cost = len(incomplete_note.encode('utf-8')) + sep_bytes
        except Exception:
            incomplete_note, incomplete_cost = None, 0
        overhead = overhead + incomplete_cost
        checkpoint_cost = 0
        checkpoint_line = None
        if checkpoint and checkpoint['text']:
            full = ('Latest checkpoint:\n' + checkpoint['text']).encode('utf-8')
            # The checkpoint is "cut with a visible mark like any other part" (task item 2), never
            # included whole regardless of its own size: its own budget is what is left of the
            # bound after the envelope and its own join separator, exactly as a message's budget
            # is what is left after the envelope and the other kept messages. When there are
            # operator messages at all, the omission notice they may need (`_NOTICE_RESERVE`,
            # reserved again below) is carved out of the total bound first — never out of the
            # checkpoint's own share alone — so a checkpoint large enough to want the whole
            # budget cannot itself crowd out the notice that says messages were left out (the
            # defect this fixes: 12,230 B for a 12 KB checkpoint against an 8,192-byte bound).
            notice_headroom = _NOTICE_RESERVE if rows else 0
            available = max(0, AFTER_COMPACTION_BOUND - overhead - sep_bytes - notice_headroom)
            if len(full) <= available:
                checkpoint_line = full.decode('utf-8')
            else:
                mark_bytes = _CUT_MARK.encode('utf-8')
                room = available - len(mark_bytes)
                if room >= _MIN_CUT_BYTES:
                    checkpoint_line = full[:room].decode('utf-8', 'ignore') + _CUT_MARK
            if checkpoint_line:
                checkpoint_cost = len(checkpoint_line.encode('utf-8')) + sep_bytes
        kept, _shown, _omitted_lines, omitted_bytes = _with_omission_notice(
            lines, AFTER_COMPACTION_BOUND, overhead + checkpoint_cost, 'after-compaction', 'operator message(s)',
            marks=marks, sep_bytes=sep_bytes)
        kept = list(reversed(kept))  # back to chronological order
        body_lines = list(kept)
        if checkpoint_line:
            body_lines.append(checkpoint_line)
        if incomplete_note:
            body_lines.append(incomplete_note)
        return _envelope('after-compaction', '\n\n'.join(body_lines))
    finally:
        conn.close()


def has_compaction(root, client, session_id, env=None):
    """Whether `client`/`session_id` already has at least one compaction recorded for this
    project -- a plain, read-only lookup against the `compactions` table, never `_refresh`'s own
    bounded re-import first: the OpenCode plugin is the one caller (its own in-memory "pending
    compaction" state is lost whenever its host service restarts, item 2's own "the plugin learns
    again from the store" requirement), and it needs this answer on every session it has no
    in-memory record for yet, including an ordinary new session that has never compacted at all
    -- a heavier call here would tax exactly that common case. `False`, never an exception, when
    the repository has no store yet (creates none, like every other slice)."""
    db_path = paths.project_db_path(root, env, ensure=False)
    if not db_path.exists():
        return False
    conn = store.open_project_db(root, env)
    try:
        return conn.execute(
            'SELECT 1 FROM compactions WHERE client=? AND session_id=? LIMIT 1',
            (client, session_id)).fetchone() is not None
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
