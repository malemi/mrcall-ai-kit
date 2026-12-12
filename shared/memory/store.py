"""The per-project SQLite store and the store-root catalog of client files."""
from contextlib import closing
import json
import os
import sqlite3
import time

from . import paths


PROJECT_SCHEMA = """
PRAGMA journal_mode=WAL;
-- M3: `last_context_tokens` is this session's own live occupancy, as of the most recent read --
-- a reader's own cursor carries it opportunistically (Codex and OpenCode already tracked it for
-- their own compaction records; Claude's `session_scan.py` now does too), never recomputed from
-- the client file again just to answer a threshold question.
-- `name` (M4, "First deliverable": `recall resume NAME`) is the operator's OWN name for the
-- session, never a title the client generates on its own -- Claude Code's `custom-title` record
-- only (`claude_reader.session_name`); Codex's session index carries a generated name that a
-- rename also writes over, with nothing in its own file distinguishing the two (native probes,
-- "Is the thread name in session_index.jsonl set only by the operator's rename: OBSERVED, no"),
-- so Codex sessions are never named here at all, and OpenCode has no name concept established
-- either. NULL by default; filled in only when a reader's own `session_name` finds one.
CREATE TABLE IF NOT EXISTS sessions(
    client TEXT NOT NULL, session_id TEXT NOT NULL, working_dir TEXT, front_end TEXT, model TEXT,
    first_at REAL, last_at REAL, last_context_tokens INTEGER, last_context_window INTEGER,
    name TEXT,
    PRIMARY KEY(client, session_id));
CREATE TABLE IF NOT EXISTS turns(
    client TEXT NOT NULL, session_id TEXT NOT NULL, turn_id TEXT NOT NULL,
    started_at REAL, ended_at REAL, final_answer TEXT, files_json TEXT, commands_json TEXT,
    PRIMARY KEY(client, session_id, turn_id));
CREATE TABLE IF NOT EXISTS messages(
    client TEXT NOT NULL, session_id TEXT NOT NULL, msg_id TEXT NOT NULL, turn_id TEXT,
    at REAL, text TEXT NOT NULL, origin TEXT NOT NULL, origin_rule TEXT NOT NULL,
    reference TEXT, state TEXT, reconciled_to TEXT, incomplete INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(client, session_id, msg_id));
CREATE UNIQUE INDEX IF NOT EXISTS messages_reference_idx ON messages(reference) WHERE reference IS NOT NULL;
CREATE TABLE IF NOT EXISTS compactions(
    client TEXT NOT NULL, session_id TEXT NOT NULL, at REAL, trigger_kind TEXT,
    pre_tokens INTEGER, post_tokens INTEGER, model TEXT, window_size INTEGER);
-- A reader that re-reads a whole file on every call (Codex) re-emits every compaction record
-- it still holds; the index below makes a second sighting of the same recorded compaction a
-- no-op instead of a duplicate row. Keyed on (client, session_id, at) only, never on pre/post
-- tokens: SQL treats NULL as distinct from NULL, so a compaction first seen with its post size
-- still unknown (NULL) would otherwise insert a fresh row every time the file grows and that
-- size becomes known, instead of filling the one row in (store.insert_compaction's upsert).
CREATE UNIQUE INDEX IF NOT EXISTS compactions_idx ON compactions(client, session_id, at);
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(
    text, locator UNINDEXED, client UNINDEXED, session_id UNINDEXED, at UNINDEXED,
    origin UNINDEXED, is_operator UNINDEXED, reference UNINDEXED);
-- M3: one row per VALID hand-off `shared/memory/checkpoint.py` extracted from a turn's own
-- final answer. `turn_id` is the dedup key (a reader that re-emits an already-seen turn, or a
-- turn whose final answer this call only now completed, must not duplicate the one checkpoint
-- that turn's own answer carries); `context_tokens` is this session's own live occupancy at
-- request time, carried through so a LATER session's re-arming arithmetic
-- (`checkpoint._latest_mark`) never has to re-read a client file to find it again.
-- `turn_id` defaults to '' rather than staying NULL for a checkpoint this module itself always
-- supplies one for (`importer.py`'s own call never omits it): SQLite's UPSERT target must name a
-- real UNIQUE/PRIMARY KEY constraint, and a UNIQUE index still lets any number of NULLs through
-- unconflicted, which would have silently let a second checkpoint for the same turn duplicate.
CREATE TABLE IF NOT EXISTS checkpoints(
    client TEXT NOT NULL, session_id TEXT NOT NULL, at REAL, text TEXT, state TEXT,
    turn_id TEXT NOT NULL, context_tokens INTEGER, missing_fields_json TEXT,
    UNIQUE(client, session_id, turn_id));
-- M3: one row per time the checkpoint request was actually issued (the Stop-block reason text,
-- or the OpenCode system part); `answered_at` is set once a later VALID checkpoint lands for
-- this session, so `recall status` can show "any request left unanswered" (design contract) and
-- so the re-arming arithmetic treats a still-pending request's own `context_tokens` as the
-- current baseline (never re-requesting on bare repetition, only on further growth).
CREATE TABLE IF NOT EXISTS checkpoint_requests(
    client TEXT NOT NULL, session_id TEXT NOT NULL, at REAL, context_tokens INTEGER,
    threshold INTEGER, window_size INTEGER, source TEXT, answered_at REAL);
-- D13 (native, round 2): one row per delivery of the after-compaction text. On a client with no
-- hook after a compaction at all (none of the three, today) and on OpenCode specifically -- the
-- client itself stores the `context` hook's own text nowhere -- this row and the plugin's own
-- log are the only evidence the text was ever produced.
CREATE TABLE IF NOT EXISTS after_compaction_deliveries(
    client TEXT NOT NULL, session_id TEXT NOT NULL, at REAL, bytes INTEGER, compaction_at REAL);
-- Task item 7: present for a session whose most recent read of its own file stopped at a
-- reader's own `deadline` before reaching the end of what was newly available (a hook's
-- one-second budget on a large first import); removed once a later read finishes it. The
-- after-compaction text consults this to say the import behind it may still be incomplete.
CREATE TABLE IF NOT EXISTS incomplete_imports(
    client TEXT NOT NULL, session_id TEXT NOT NULL, at REAL, PRIMARY KEY(client, session_id));
"""

# Bumped whenever PROJECT_SCHEMA changes an existing table's own shape in a way an OLDER
# installed copy of this module could not simply keep working against unaware -- a column
# removed or retyped, or one a query of that older code could not tolerate being there.
# `CREATE TABLE IF NOT EXISTS` never alters a table that is already there, so opening an older
# store with a newer version of this module left it silently on its old shape until a query
# against the gained column failed with a raw database error (task item 4: a store built by an
# earlier commit hit "table search has no column named reference" on every `import`/`search`).
# `PRAGMA user_version` records which shape a given project database was last written in.
#
# Milestone review 1, finding 4: `sessions.name` (M4, "First deliverable") does NOT bump this.
# A plain, nullable column an older reader never selects by name costs that reader nothing --
# every one of its own fixed-column `INSERT`/`SELECT` lists simply ignores it -- so there is no
# reason to make an installed OLDER copy of this module refuse a store this version has already
# touched, which a version bump would (the older code's own `mismatch = version !=
# LAYOUT_VERSION` check has no way to know an additive, backward-compatible column from a
# genuinely incompatible shape change; it refuses both alike, and the plan's own rollback for
# this deliverable -- "the stored names are additive" -- depends on NOT needing a rebuild to
# revert). `_ensure_sessions_name_column` below adds it in place, under the same lock technique
# this function already uses for the v2->v3 migration, independent of `LAYOUT_VERSION` entirely.
LAYOUT_VERSION = 3

_PROJECT_TABLES = ('sessions', 'turns', 'messages', 'compactions', 'search', 'checkpoints',
                   'after_compaction_deliveries', 'checkpoint_requests')


class LayoutMismatch(ValueError):
    """Raised by `open_project_db` for a store from a layout version this module has no additive
    migration for, and the caller did not ask for a rebuild; a `ValueError` so the CLI's existing
    top-level catch already turns it into the one-line refusal the design contract asks for."""


def _execute_schema(conn, schema):
    """Runs `schema`'s own statements one at a time via `execute`, never `executescript`:
    `executescript` issues an implicit COMMIT the instant the connection is already mid-
    transaction, regardless of `isolation_level` (verified: a connection opened with
    `isolation_level=None`, after its own explicit `BEGIN IMMEDIATE`, still has `executescript`
    commit that transaction before running), which would silently release a caller's own write
    lock partway through `open_project_db`'s rebuild branch below. Comment lines (`-- ...`) are
    stripped first; every remaining statement is its own `;`-terminated line and none of
    `PROJECT_SCHEMA`'s statements contain a semicolon of their own."""
    body = '\n'.join(line for line in schema.splitlines() if not line.strip().startswith('--'))
    for statement in body.split(';'):
        statement = statement.strip()
        if statement:
            conn.execute(statement)


def _migrate_v2_to_v3(conn):
    """In place, before the mismatch check, so opening a v2 store under the new code never
    raises and never needs `--rebuild` (milestone review of M3, finding B2: all four real
    project stores on this machine were still at v2 when M3 bumped `LAYOUT_VERSION` to 3, and
    the old refuse-unless-rebuilt path would have stopped every one of them, dropping their
    `after_compaction_deliveries` rows along the way since no client file can re-derive those).

    Additive only, never drops or rewrites an existing value:
    - `sessions` gains `last_context_tokens`/`last_context_window` (`ALTER TABLE ... ADD COLUMN`,
      which SQLite fills with NULL for every existing row -- exactly "not yet observed", the same
      meaning `session_live_occupancy` already gives a session this module has no reading for).
    - `checkpoints` gains `turn_id` (NOT NULL in the v3 shape, naming no column in v2 at all),
      `context_tokens` and `missing_fields_json`, plus the `UNIQUE(client, session_id, turn_id)`
      constraint the v3 shape adds. SQLite cannot add a NOT NULL column with no default to a
      table that may already hold rows, or add a UNIQUE constraint to an existing table, so the
      table is recreated under the v3 shape and every v2 row is copied across with a synthetic
      `'legacy-' || rowid` turn_id -- unique by construction, since `rowid` already is -- and
      `context_tokens`/`missing_fields_json` left NULL (truthfully: the v2 shape never recorded
      either). No v2 `checkpoints` row is dropped.
    - `checkpoint_requests` did not exist at v2 at all; created fresh, empty -- there is nothing
      to preserve for a table that recorded nothing before this version.
    """
    session_cols = {row[1] for row in conn.execute('PRAGMA table_info(sessions)')}
    if 'last_context_tokens' not in session_cols:
        conn.execute('ALTER TABLE sessions ADD COLUMN last_context_tokens INTEGER')
    if 'last_context_window' not in session_cols:
        conn.execute('ALTER TABLE sessions ADD COLUMN last_context_window INTEGER')
    checkpoint_cols = {row[1] for row in conn.execute('PRAGMA table_info(checkpoints)')}
    if 'turn_id' not in checkpoint_cols:
        conn.execute('ALTER TABLE checkpoints RENAME TO checkpoints_v2_migrate')
        conn.execute("""
            CREATE TABLE checkpoints(
                client TEXT NOT NULL, session_id TEXT NOT NULL, at REAL, text TEXT, state TEXT,
                turn_id TEXT NOT NULL, context_tokens INTEGER, missing_fields_json TEXT,
                UNIQUE(client, session_id, turn_id))
        """)
        conn.execute("""
            INSERT INTO checkpoints(client, session_id, at, text, state, turn_id, context_tokens, missing_fields_json)
            SELECT client, session_id, at, text, state, 'legacy-' || rowid, NULL, NULL
            FROM checkpoints_v2_migrate
        """)
        conn.execute('DROP TABLE checkpoints_v2_migrate')
    conn.execute("""
        CREATE TABLE IF NOT EXISTS checkpoint_requests(
            client TEXT NOT NULL, session_id TEXT NOT NULL, at REAL, context_tokens INTEGER,
            threshold INTEGER, window_size INTEGER, source TEXT, answered_at REAL)
    """)


def _ensure_sessions_name_column(conn):
    """Additive, idempotent, and deliberately NOT tied to `LAYOUT_VERSION` (milestone review 1,
    finding 4): `sessions` gains `name`, the operator's own name for a session (`recall resume
    NAME`). `ALTER TABLE ... ADD COLUMN` fills every existing row with `NULL` -- "not yet
    observed", the same meaning `last_context_tokens`/`last_context_window` already carry for a
    session no reader has filled in yet. No existing row's own data is dropped or rewritten.

    Called on every `open_project_db`, not only during a version-mismatch migration, since there
    is no version bump to gate it on any more. The cheap column-existence read happens TWICE --
    once here, uncontended, before any lock is taken (the common case: the column is already
    there, costing one extra `PRAGMA` per open and nothing else), and once again after
    `BEGIN IMMEDIATE` actually acquires the write lock, in case a concurrent opener's own call
    already added it while this one was waiting -- the same double-checked-locking shape
    `open_project_db`'s own v2->v3 migration already uses `BEGIN IMMEDIATE` for, so concurrent
    first opens of the same store never race the `ALTER TABLE` itself."""
    session_cols = {row[1] for row in conn.execute('PRAGMA table_info(sessions)')}
    if 'name' in session_cols:
        return
    conn.execute('BEGIN IMMEDIATE')
    try:
        session_cols = {row[1] for row in conn.execute('PRAGMA table_info(sessions)')}
        if 'name' not in session_cols:
            conn.execute('ALTER TABLE sessions ADD COLUMN name TEXT')
    except Exception:
        conn.execute('ROLLBACK')
        raise
    else:
        conn.execute('COMMIT')


CATALOG_SCHEMA = """
PRAGMA journal_mode=WAL;
-- `own_belongs` (review finding 1): the last time `importer._belongs` reached a DEFINITE
-- answer for this exact (client, path, session_id, project_root) row -- 1 when a live
-- resolution of the session's own working directory actually named this project, 0 when it
-- named a different one, NULL when it has never been decided either way (including every row
-- written before this column existed, by a plain `ALTER TABLE ... ADD COLUMN`, which SQLite
-- fills with NULL). Never set to 1 merely because `status` happened to be 'complete' or
-- 'partial': both of those are written just as readily for a session that only TOUCHED one of
-- this project's files from an unrelated working directory (`belongs = bool(own_belongs or
-- turns)`), or, since task A4, for a session that does not belong at all whose read was cut
-- short -- neither is evidence that the directory itself ever belonged here.
CREATE TABLE IF NOT EXISTS files(
    client TEXT NOT NULL, path TEXT NOT NULL, session_id TEXT NOT NULL, project_root TEXT NOT NULL,
    kind TEXT NOT NULL, inode INTEGER, size INTEGER, cursor TEXT, status TEXT, last_scanned_at REAL,
    working_dir TEXT, own_belongs INTEGER,
    PRIMARY KEY(client, path, session_id, project_root));
CREATE TABLE IF NOT EXISTS codex_checkpoint_replays(
    project_root TEXT NOT NULL, session_id TEXT NOT NULL, path TEXT NOT NULL,
    version INTEGER NOT NULL, inode INTEGER NOT NULL, size INTEGER NOT NULL,
    position INTEGER NOT NULL, cursor TEXT NOT NULL, complete INTEGER NOT NULL,
    PRIMARY KEY(project_root, session_id, path));
CREATE TABLE IF NOT EXISTS findings(
    client TEXT, path TEXT, kind TEXT, detail TEXT, at REAL);
CREATE TABLE IF NOT EXISTS prompt_history_seen(
    client TEXT NOT NULL, key TEXT NOT NULL, project_root TEXT NOT NULL,
    PRIMARY KEY(client, key, project_root));
CREATE TABLE IF NOT EXISTS projects(
    root TEXT PRIMARY KEY, db_path TEXT NOT NULL, activated_at REAL);
"""


def _sanitize_text(text):
    """Task A2: a lone UTF-16 surrogate escape (`\\ud83d`, what a client's own JSON encoder
    emits for a cut UTF-16 pair -- a real assistant message, reproduced by the review's e7)
    makes Python's `sqlite3` module raise `UnicodeEncodeError: 'utf-8' codec can't encode
    character ... surrogates not allowed` the moment this text is bound to a TEXT column, since a
    lone surrogate is a legal Python `str` character but not a well-formed Unicode scalar value
    and so has no UTF-8 encoding at all. Replacing just that one character with the official
    Unicode replacement character (U+FFFD) before the bind, rather than catching the write
    failure after the fact, keeps the row's own text valid, storable and FTS5-searchable AROUND
    the substitution (docs/memory.md documents this as the defined, deterministic way such text
    is stored) -- the general fix the review asks for, not a special case for this one escape:
    any lone surrogate, anywhere in the text, is replaced the same way. The common case (no
    surrogate at all) costs one cheap `encode` call that succeeds and changes nothing; only text
    that would otherwise fail to store pays for the slower, exact per-character rebuild."""
    if text is None:
        return text
    try:
        text.encode('utf-8')
        return text
    except UnicodeEncodeError:
        return ''.join('�' if 0xD800 <= ord(char) <= 0xDFFF else char for char in text)


def _busy_connect(path):
    paths.ensure_private_dir(path.parent)
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA busy_timeout=10000')
    paths.ensure_private_file_mode(path) if path.exists() else None
    return conn


def _table_exists(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name=?", (name,)).fetchone() is not None


def _read_reconciliation_states(conn):
    """Best-effort snapshot, keyed by the message's own identity `(client, session_id, msg_id)`
    -- never by `reference` alone -- of everything a rebuild must restore for a message that was
    `operator` before it (task item 4: a rebuild "keeps the reconciliation states it can read";
    non-blocking finding of the milestone review: a client with a bounded, rotating prompt
    history -- OpenCode keeps at most 50 entries -- can have evicted the one entry that matched
    this message long before a `--rebuild` re-derives everything from the client files alone,
    with no durable record of that entry left anywhere; re-deriving from scratch could then
    reclassify the message as something other than `operator` and never even attempt to reuse
    its own stable reference). Keying by identity rather than by reference is what lets this be
    restored even when the fresh re-derive's own reference for this same message differs or is
    altogether absent (`NULL`, for a message no longer classified `operator` at all) -- a
    reference-keyed join could never find the row to fix in that case. `{}` when the table is
    missing or too different in shape even for this one query."""
    try:
        rows = conn.execute(
            "SELECT client, session_id, msg_id, reference, state, reconciled_to, origin, origin_rule "
            "FROM messages WHERE reference IS NOT NULL").fetchall()
    except sqlite3.Error:
        return {}
    return {(row[0], row[1], row[2]): (row[3], row[4], row[5], row[6], row[7]) for row in rows}


# Review finding 3: `turns`, `compactions` and `checkpoints` hold data no client file can ever
# reproduce once that session's own file is gone (a turn's final answer, files and commands; a
# compaction's own sizes; a checkpoint's own hand-off text) -- a rebuild dropping and re-
# deriving these tables the same way it does `messages` loses them outright, since nothing in
# `_history_only_sessions` (messages only) or any reader recreates a turn, a compaction or a
# checkpoint from a file that no longer exists. `after_compaction_deliveries` and
# `checkpoint_requests` are strictly WORSE: the importer never writes either table at all (only
# `shared/scripts/session_recall.py`'s own hook entries do, outside any import), so EVERY
# rebuild empties them, session file present or not. All four tables are snapshotted here and
# restored by `apply_preserved_store_only_records` after the fresh pass -- the exact same
# preserve/restore shape `_read_reconciliation_states`/`apply_preserved_reconciliation` already
# use for `messages`, kept as a separate pair originally because those four tables have no
# reconciliation state of their own to merge: either a fresh row already exists for its own
# identity (trusted fully, the row is left alone) or it does not (the preserved row is
# reinserted verbatim).
#
# Milestone review 4, finding 1 (review's own `rev/f12.py`): `_read_reconciliation_states`/
# `apply_preserved_reconciliation` only ever UPDATE a `messages` row the fresh pass (or the
# history-only path) already reproduced, by identity or by a still-resolving reference -- never
# INSERT one for a message neither reproduces at all, which is exactly what happens for a
# touch-only session's own message once its file is gone (its history-only entries resolve to
# the OTHER project, never this one). That dropped the message row, its `search` row, its
# reference and any reconciliation -- the same A3 data loss `turns`/`compactions`/`checkpoints`
# were fixed against, just one table later. `messages` now joins this tuple too: a row neither
# the fresh pass nor `apply_preserved_reconciliation` (which always runs first; see
# `importer.import_project`) reproduced, under its own identity OR its own reference, is
# reinserted verbatim here, together with its own `search` row, for ANY origin -- not only an
# operator message -- removing the exception this used to need.
_STORE_ONLY_TABLES = ('turns', 'compactions', 'checkpoints', 'after_compaction_deliveries', 'checkpoint_requests',
                      'messages')


def _read_store_only_records(conn):
    """`{table_name: [row_dict, ...]}` for every row of `_STORE_ONLY_TABLES`, read before a
    rebuild drops them. `{}` for a table missing or too different in shape even for `SELECT *`."""
    preserved = {}
    for table in _STORE_ONLY_TABLES:
        try:
            rows = conn.execute(f'SELECT * FROM {table}').fetchall()
        except sqlite3.Error:
            continue
        if rows:
            preserved[table] = [dict(row) for row in rows]
    return preserved


def _session_moved_away(catalog_conn, client, session_id, project_root, since):
    """Milestone review 3, finding 1 (a regression in milestone review 2's own finding-4 fix,
    reproduced by the review's own `rev/f9.py`): `own_belongs=0` ALONE is not evidence that a
    session moved away -- it is also the normal, PERMANENT value for a session run from a
    parent or meta-repository that only ever belongs here by TOUCHING one of this project's
    files (`belongs = bool(effective_own_belongs or turns)`, `turns` already filtered to the
    ones that touch, in `importer._import_entry_body`), which the round-2 fix wrongly treated the
    same as review round 2's own finding-4 scenario (a subdirectory that became its own git
    repository, so a session that once belonged here now belongs nowhere here at all). The two
    are told apart by `status`, already computed by the exact same rule: a touch-only session
    is `belongs=True` (via touches) and so reads `status='complete'` even with `own_belongs=0`;
    a genuinely moved session is `belongs=False` (own_belongs False AND no touches at all) and
    so reads `status='unrelated'`. Requiring `status='unrelated'` is what keeps a touch-only
    meta-repository session's own record intact once its file is gone (the catalog row for it
    then simply stops being updated at all, own_belongs and status both frozen at their last
    genuine 'complete' reading, and this check never matches it).

    `since` (`import_project`'s own wall-clock time, read at ITS start, before this rebuild's
    fresh pass ran) additionally requires `last_scanned_at` to be from THIS SAME rebuild, not a
    stale reading from an earlier one: "whether THIS rebuild's own fresh pass actually read the
    file and found it neither belongs to this project nor touches it" (review's own wording),
    never a catalog row this run never touched at all because the file is simply gone -- the
    exact case this whole function must NOT treat as a move."""
    row = catalog_conn.execute(
        'SELECT 1 FROM files WHERE client=? AND session_id=? AND project_root=? AND own_belongs=0 '
        "AND status='unrelated' AND last_scanned_at>=?",
        (client, session_id, str(project_root), since)).fetchone()
    return row is not None


# Milestone review 5, finding 1 (review's own `rev/f13.py`): the restore used to apply to EVERY
# session not excluded by `_session_moved_away`, including one whose file this rebuild's own
# fresh pass just read -- so a stale row an older reader wrote (a message under a retired id
# scheme, a record a reader fix now correctly excludes) never went away, surviving every later
# `--rebuild` forever, short of `recall forget`. These four tables are the ones the importer
# itself ever writes (`after_compaction_deliveries`/`checkpoint_requests` are not: only a hook or
# the OpenCode plugin writes either, so nothing fresh ever competes with their own preserved
# row, read or not -- that pair stays unconditional, exactly as review finding 3 first set it up).
# When the file WAS read this round, the fresh pass had a full, current opportunity to re-derive
# every record of this session's own; `--rebuild`'s own contract ("drops and re-derives every
# record", docs/memory.md) means trusting that pass completely, not patching its gaps from a
# stale copy. Only when the file is genuinely unreachable this round -- gone, or a linked
# worktree keeping it from resolving -- is the preserved row still the only copy, and restored.
_READER_WRITABLE_STORE_ONLY_TABLES = ('turns', 'compactions', 'checkpoints', 'messages')


def _session_fully_read_this_rebuild(catalog_conn, client, session_id, project_root, since):
    """Milestone review 6, finding 1 (review's own `rev/f14.py`): a Codex session can span
    several rollout files under one session id (a resumed thread, chained by the client's own
    `history_base` -- 55 of 4,499 live threads on the review's own machine). The round-5 gate
    ("was the session's file read this round") checked ANY one `files` row for this session and
    trusted the fresh pass completely the moment a SINGLE segment was found -- so when one
    segment's file went missing while another was still read, the fresh pass (which never even
    attempts the gone segment, no matter how many OTHER segments it did read) silently dropped
    that segment's own turns and messages, the same A3 loss finding 1 of review 5 was fixed
    against. Trusting the fresh pass completely therefore requires EVERY known file of the
    session to have been read this round, not merely one: this counts this project's own `files`
    rows for the session two ways, those scanned this rebuild (`last_scanned_at>=since`) against
    the total recorded for it, and only returns True when they are equal and at least one row
    exists at all. When any known file was NOT read this round, the preserved snapshot is
    restored for the whole session: the existing identity/reference checks already in
    `apply_preserved_store_only_records` skip any row the fresh pass DID reproduce for the
    segment(s) it could read, so only the missing segment's own, otherwise unrecoverable rows
    actually get reinserted -- there is no way to tell a turn or a message apart by which
    segment's file produced it (neither table records one), so a session with a missing segment
    keeps that segment's own rows exactly as they last stood, while a segment still read keeps
    getting re-derived fresh every time, same as a single-file session always has."""
    total, read = catalog_conn.execute(
        'SELECT COUNT(*), SUM(CASE WHEN last_scanned_at>=? THEN 1 ELSE 0 END) '
        'FROM files WHERE client=? AND session_id=? AND project_root=?',
        (since, client, session_id, str(project_root))).fetchone()
    return bool(total) and total == read


def apply_preserved_store_only_records(conn, catalog_conn, project_root, since):
    """Reinserts, from the side table `_read_store_only_records` populated before the rebuild's
    own `DROP TABLE`, a row of `turns`/`compactions`/`checkpoints`/`messages` ONLY for a session
    not EVERY one of whose known files this rebuild's own fresh pass read
    (`_session_fully_read_this_rebuild` false -- any known file is gone, or a linked worktree
    keeps it from resolving; milestone review 6, finding 1, a multi-segment Codex session): when
    it read EVERY known file, the fresh pass had a full, current chance to re-derive that
    session's own record of every one of those four kinds, and is trusted completely, never
    patched from a preserved row a reader fix might have made stale (milestone review 5, finding
    1). The existing identity/reference checks below still apply row by row, so when only SOME
    of a session's segments were read, a row either table already reproduced for a read segment
    is left alone and only a row neither reproduces -- a now-unreadable segment's own -- is
    reinserted verbatim. Every row of `after_compaction_deliveries`/`checkpoint_requests` is still
    restored unconditionally, whether or not any file was read (the importer never writes either,
    rebuild or not, so nothing fresh ever competes with the preserved one) -- UNLESS
    `_session_moved_away` says this rebuild's own fresh pass actually read this exact session's
    file and found it belongs to a different, still-existing project now, in which case nothing of
    its is restored into this one at all, for any of the six kinds. Must run AFTER
    `apply_preserved_reconciliation` (see `importer.import_project`), whose own identity/reference
    lookups this function's own `messages` branch relies on to decide whether a row was already
    handled by it. `since` is threaded straight through to `_session_moved_away` and
    `_session_fully_read_this_rebuild`. A no-op unless this project's database was just rebuilt.
    Returns the number of rows actually reinserted."""
    if not _table_exists(conn, '_layout_migration_preserved_extra'):
        return 0
    restored = 0
    moved_cache = {}
    read_cache = {}
    rows = conn.execute('SELECT table_name, row_json FROM _layout_migration_preserved_extra').fetchall()
    for table_name, row_json in rows:
        row = json.loads(row_json)
        session_key = (row['client'], row['session_id'])
        if session_key not in moved_cache:
            moved_cache[session_key] = _session_moved_away(catalog_conn, row['client'], row['session_id'],
                                                            project_root, since)
        if moved_cache[session_key]:
            continue
        if table_name in _READER_WRITABLE_STORE_ONLY_TABLES:
            if session_key not in read_cache:
                read_cache[session_key] = _session_fully_read_this_rebuild(
                    catalog_conn, row['client'], row['session_id'], project_root, since)
            if read_cache[session_key]:
                continue
        if table_name == 'turns':
            exists = conn.execute(
                'SELECT 1 FROM turns WHERE client=? AND session_id=? AND turn_id=?',
                (row['client'], row['session_id'], row['turn_id'])).fetchone()
            if exists:
                continue
            conn.execute(
                'INSERT INTO turns(client, session_id, turn_id, started_at, ended_at, final_answer, '
                'files_json, commands_json) VALUES(?,?,?,?,?,?,?,?)',
                (row['client'], row['session_id'], row['turn_id'], row['started_at'], row['ended_at'],
                 row['final_answer'], row['files_json'], row['commands_json']))
            locator = f"{row['client']}:{row['session_id']}:turn:{row['turn_id']}"
            if row['final_answer'] and not conn.execute(
                    'SELECT 1 FROM search WHERE locator=?', (locator,)).fetchone():
                conn.execute(
                    'INSERT INTO search(text, locator, client, session_id, at, origin, is_operator, reference) '
                    'VALUES(?,?,?,?,?,?,0,NULL)',
                    (row['final_answer'], locator, row['client'], row['session_id'], row['ended_at'], 'assistant'))
            restored += 1
        elif table_name == 'compactions':
            exists = conn.execute(
                'SELECT 1 FROM compactions WHERE client=? AND session_id=? AND at=?',
                (row['client'], row['session_id'], row['at'])).fetchone()
            if exists:
                continue
            conn.execute(
                'INSERT INTO compactions(client, session_id, at, trigger_kind, pre_tokens, post_tokens, '
                'model, window_size) VALUES(?,?,?,?,?,?,?,?)',
                (row['client'], row['session_id'], row['at'], row['trigger_kind'], row['pre_tokens'],
                 row['post_tokens'], row['model'], row['window_size']))
            restored += 1
        elif table_name == 'checkpoints':
            exists = conn.execute(
                'SELECT 1 FROM checkpoints WHERE client=? AND session_id=? AND turn_id=?',
                (row['client'], row['session_id'], row['turn_id'])).fetchone()
            if exists:
                continue
            conn.execute(
                'INSERT INTO checkpoints(client, session_id, at, text, state, turn_id, context_tokens, '
                'missing_fields_json) VALUES(?,?,?,?,?,?,?,?)',
                (row['client'], row['session_id'], row['at'], row['text'], row['state'], row['turn_id'],
                 row['context_tokens'], row['missing_fields_json']))
            restored += 1
        elif table_name == 'after_compaction_deliveries':
            conn.execute(
                'INSERT INTO after_compaction_deliveries(client, session_id, at, bytes, compaction_at) '
                'VALUES(?,?,?,?,?)',
                (row['client'], row['session_id'], row['at'], row['bytes'], row['compaction_at']))
            restored += 1
        elif table_name == 'checkpoint_requests':
            conn.execute(
                'INSERT INTO checkpoint_requests(client, session_id, at, context_tokens, threshold, '
                'window_size, source, answered_at) VALUES(?,?,?,?,?,?,?,?)',
                (row['client'], row['session_id'], row['at'], row['context_tokens'], row['threshold'],
                 row['window_size'], row['source'], row['answered_at']))
            restored += 1
        elif table_name == 'messages':
            # Milestone review 4, finding 1: a row by IDENTITY means the fresh pass reproduced
            # this exact message itself (and `apply_preserved_reconciliation`, which always runs
            # first, already patched its reconciliation state back in) -- never reinsert over
            # it. A row by REFERENCE alone (identity gone, reference still unique in the table)
            # means the history-only path recreated it under a different `msg_id` (e8), which
            # `apply_preserved_reconciliation` already found and fixed up too -- reinserting here
            # would duplicate it and, worse, collide with `messages`'s own UNIQUE reference
            # index. Only when NEITHER lookup finds a row at all -- nothing reproduced this
            # message under any identity or reference -- is the preserved row genuinely missing,
            # exactly the gap `rev/f12.py` found for a touch-only session's own message once its
            # file is gone (its history-only entries resolve to the OTHER project, never this
            # one, so nothing ever re-derives it here at all).
            exists = conn.execute(
                'SELECT 1 FROM messages WHERE client=? AND session_id=? AND msg_id=?',
                (row['client'], row['session_id'], row['msg_id'])).fetchone()
            if not exists and row['reference'] is not None:
                exists = conn.execute('SELECT 1 FROM messages WHERE reference=?', (row['reference'],)).fetchone()
            if exists:
                continue
            conn.execute(
                'INSERT INTO messages(client, session_id, msg_id, turn_id, at, text, origin, origin_rule, '
                'reference, state, reconciled_to, incomplete) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (row['client'], row['session_id'], row['msg_id'], row['turn_id'], row['at'], row['text'],
                 row['origin'], row['origin_rule'], row['reference'], row['state'], row['reconciled_to'],
                 row['incomplete']))
            locator = f"{row['client']}:{row['session_id']}:msg:{row['msg_id']}"
            if not conn.execute('SELECT 1 FROM search WHERE locator=?', (locator,)).fetchone():
                conn.execute(
                    'INSERT INTO search(text, locator, client, session_id, at, origin, is_operator, reference) '
                    'VALUES(?,?,?,?,?,?,?,?)',
                    (row['text'], locator, row['client'], row['session_id'], row['at'], row['origin'],
                     1 if row['origin'] == 'operator' else 0, row['reference']))
            restored += 1
    conn.execute('DROP TABLE _layout_migration_preserved_extra')
    return restored


def apply_preserved_reconciliation(conn):
    """Copies back, by the message's own `(client, session_id, msg_id)` identity, what a layout
    rebuild preserved from the store's previous shape, then drops the side table holding it. A
    no-op when this project's database was not just rebuilt (the common case on every ordinary
    import). Two different things are being preserved here, kept deliberately separate so
    neither fix undoes the other:

    - `state`/`reconciled_to` (task item 4: "a rebuild ... keeps the states") are the operator's
      own reconciliation record and are copied back whenever the fresh re-derive still produced
      a reference for this message at all -- trusting that fresh pass's own `origin`/
      `origin_rule`/`reference` fully, including a legitimately different one (task B2: a
      `--rebuild` must genuinely re-derive, not just keep a stale value from before).
    - `reference`/`origin`/`origin_rule` themselves are restored only as a FALLBACK, when the
      fresh re-derive produced no reference at all for this message (non-blocking finding of the
      milestone review): a client with a bounded, rotating prompt history (OpenCode keeps at
      most 50 entries) can have evicted the one entry that matched this message long before a
      rebuild re-derives everything from the client files alone, with no durable record of that
      entry anywhere else, and the fresh pass would otherwise reclassify a once-`operator`
      message as something else and lose its stable reference entirely.

    Two further cases, both task A3 (the stable-reference promise in docs/memory.md: "it
    survives ... a `--rebuild` of the store" — unconditional, not "when the identity triple
    happens to match too"):

    - e8: the message's own `(client, session_id, msg_id)` triple itself does not survive a
      rebuild when its session file is gone and the history-only path (`_history_only_sessions`)
      recreates it under its own, always-different `hist-N`/`hist-cmd-N` numbering. Its stable
      reference is unaffected (`_history_key` depends on the matched text, never on `msg_id`), so
      a direct identity lookup finding nothing is retried once by `reference` alone before this
      row is given up on as truly gone.
    - e9: the fresh re-derive can still say `operator` for the SAME identity triple yet compute a
      DIFFERENT reference than before, purely because whether `_match_prompt` found a match this
      time flipped (an OpenCode prompt-history entry that matched before has since rotated out of
      its own fixed 50-entry window) -- `_reference`'s own key formula depends on that match, not
      on anything about the message itself. The preserved reference, not the fresh one, is kept
      whenever the two disagree: an `origin`/`origin_rule` the fresh pass disagrees with is still
      trusted (task B2's own "genuinely re-derive"), but the reference's own stability promise
      has no such exception.

    Either way the `search` row (its own `reference`/`origin`/`is_operator`) is kept in sync
    with whatever `messages` ends up holding.
    """
    if not _table_exists(conn, '_layout_migration_preserved'):
        return 0
    preserved = conn.execute(
        'SELECT client, session_id, msg_id, reference, state, reconciled_to, origin, origin_rule '
        'FROM _layout_migration_preserved').fetchall()
    fixed = 0
    for client, session_id, msg_id, reference, state, reconciled_to, origin, origin_rule in preserved:
        current = conn.execute(
            'SELECT reference FROM messages WHERE client=? AND session_id=? AND msg_id=?',
            (client, session_id, msg_id)).fetchone()
        if current is None and reference is not None:
            # e8: the exact identity triple is gone; the same stable reference may have landed
            # on a freshly-recreated row under a different msg_id (the history-only path's own
            # numbering). `messages.reference` is unique, so at most one row can match.
            by_reference = conn.execute(
                'SELECT client, session_id, msg_id, reference FROM messages WHERE reference=?',
                (reference,)).fetchone()
            if by_reference is not None:
                client, session_id, msg_id = by_reference[0], by_reference[1], by_reference[2]
                current = (by_reference[3],)
        if current is None:
            continue  # this message was not re-derived at all this time (its own file and history-only path both gone).
        locator = f'{client}:{session_id}:msg:{msg_id}'
        if current[0] is None:
            # The fresh re-derive could not reproduce an operator classification for this
            # message at all: fall back to everything this store once had for it.
            conn.execute(
                'UPDATE messages SET reference=?, state=?, reconciled_to=?, origin=?, origin_rule=? '
                'WHERE client=? AND session_id=? AND msg_id=?',
                (reference, state, reconciled_to, origin, origin_rule, client, session_id, msg_id))
            conn.execute('UPDATE search SET reference=?, origin=?, is_operator=1 WHERE locator=?',
                         (reference, origin, locator))
        else:
            # The fresh re-derive is still `operator`: its own origin/origin_rule are trusted
            # (both already agree `operator` here, by construction), but the reference itself
            # (e9) is pinned back to the preserved value whenever the fresh pass computed a
            # different one -- the one promise this function keeps unconditionally.
            if reference is not None and current[0] != reference:
                conn.execute('UPDATE messages SET reference=? WHERE client=? AND session_id=? AND msg_id=?',
                            (reference, client, session_id, msg_id))
                conn.execute('UPDATE search SET reference=? WHERE locator=?', (reference, locator))
            conn.execute(
                'UPDATE messages SET state=COALESCE(?, state), reconciled_to=COALESCE(?, reconciled_to) '
                'WHERE client=? AND session_id=? AND msg_id=?',
                (state, reconciled_to, client, session_id, msg_id))
        fixed += 1
    conn.execute('DROP TABLE _layout_migration_preserved')
    return fixed


def open_project_db(root, env=None, rebuild=False):
    """Opens (creating if absent) this project's own database. A store from an earlier layout
    version is left untouched and refused with `LayoutMismatch` unless `rebuild` is set.

    `rebuild=True` drops and recreates every project table fresh -- regardless of whether the
    store's own layout version already matches this one (task B2: "`--rebuild` on a
    current-layout store only ignores the catalog cursors; `message_exists` skips every stored
    message, so nothing is re-derived" -- the design contract says plainly "A rebuild re-derives
    every record", not only a layout migration's own). The caller (`import_project`'s own
    `rebuild=True` path) then re-derives every record from the client files again, and
    `apply_preserved_reconciliation` restores the `state`/`reconciled_to` `_read_reconciliation_
    states` could still read before dropping the old tables (design contract section 3, "A
    rebuild re-derives every record and keeps the states"; task item 4)."""
    path = paths.project_db_path(root, env)
    conn = _busy_connect(path)
    if _table_exists(conn, 'messages'):
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        if version == 2:
            # Milestone review of M3, round 3, non-blocking note 1: a plain `BEGIN` is DEFERRED
            # -- it takes no lock until the migration's own first write -- so when several
            # processes open the same real version-2 store at once, more than one can pass the
            # `version == 2` check and then race to upgrade to a write lock together; whichever
            # loses that race got `OperationalError: database is locked` even with the 10s
            # `busy_timeout` `_busy_connect` already sets (reproduced: 18 of 30 concurrent first
            # opens of 10 real stores failed this way). `BEGIN IMMEDIATE` takes the write lock up
            # front, before `_migrate_v2_to_v3` ever runs, so a second process blocks cleanly on
            # acquiring it -- honouring the existing busy_timeout instead of racing a lock
            # upgrade -- until the first one commits. `_migrate_v2_to_v3` is itself idempotent
            # (every step is already guarded by an existence check), so a process that blocked
            # here and only then sees the store already at version 3 just re-sets the same
            # version number rather than re-doing the migration.
            conn.execute('BEGIN IMMEDIATE')
            try:
                _migrate_v2_to_v3(conn)
                conn.execute(f'PRAGMA user_version={LAYOUT_VERSION}')
            except Exception:
                conn.execute('ROLLBACK')
                raise
            else:
                conn.execute('COMMIT')
            version = LAYOUT_VERSION
        mismatch = version != LAYOUT_VERSION
        if mismatch and not rebuild:
            conn.close()
            raise LayoutMismatch(
                f"store layout at {path} predates this version; run `recall import --rebuild`")
        if not rebuild:
            # Milestone review 1, finding 4: additive, NOT tied to `LAYOUT_VERSION` at all (see
            # that constant's own comment) -- runs on every open of an existing store, version 3
            # included, so an INSTALLED OLDER copy of this module (one that predates
            # `sessions.name`) still opens the exact same store this version just touched, with
            # no `LayoutMismatch` and no rebuild, which a version bump would have broken. Skipped
            # when about to rebuild: `PROJECT_SCHEMA` below already creates the column fresh, so
            # adding it here first would only be dropped a moment later.
            _ensure_sessions_name_column(conn)
        if rebuild:
            # Milestone review 5, finding 1's own repair exposed a pre-existing race this
            # project's own non-blocking "two rebuilds at once" case had always had, masked by
            # the old, broader restore (which silently re-inserted whatever a second rebuild's
            # own interleaved DROP had wiped mid-scan): a plain, unguarded `DROP`+recreate here
            # let a SECOND concurrent `--rebuild` of this SAME project drop and recreate the
            # tables again while the FIRST one's own `import_project` loop was still mid-way
            # through writing them, discarding whatever it had already written. `BEGIN IMMEDIATE`
            # takes the write lock up front, the same technique the version-2 migration above
            # already uses for the identical reason: a second process's own call blocks cleanly
            # on `_busy_connect`'s existing busy_timeout until the first commits, instead of
            # racing a second drop into the middle of the first's own fresh import.
            conn.execute('BEGIN IMMEDIATE')
            try:
                preserved = _read_reconciliation_states(conn)
                preserved_extra = _read_store_only_records(conn)
                for name in _PROJECT_TABLES:
                    conn.execute(f'DROP TABLE IF EXISTS {name}')
                _execute_schema(conn, PROJECT_SCHEMA)
                conn.execute(f'PRAGMA user_version={LAYOUT_VERSION}')
                if preserved:
                    conn.execute(
                        'CREATE TABLE _layout_migration_preserved(client TEXT, session_id TEXT, msg_id TEXT, '
                        'reference TEXT, state TEXT, reconciled_to TEXT, origin TEXT, origin_rule TEXT, '
                        'PRIMARY KEY(client, session_id, msg_id))')
                    conn.executemany('INSERT INTO _layout_migration_preserved VALUES(?,?,?,?,?,?,?,?)',
                                     [(client, session_id, msg_id, reference, state, reconciled_to, origin, origin_rule)
                                      for (client, session_id, msg_id), (reference, state, reconciled_to, origin, origin_rule)
                                      in preserved.items()])
                if preserved_extra:
                    # Review finding 3: `turns`/`compactions`/`checkpoints`/`messages`/
                    # `after_compaction_deliveries`/`checkpoint_requests` hold data no client
                    # file can ever reproduce once a session's own file is gone; see
                    # `_read_store_only_records`'s own docstring. One flat side table, tagged by
                    # its own source table name, rather than one side table per record shape --
                    # restored and dropped together by `apply_preserved_store_only_records`.
                    conn.execute('CREATE TABLE _layout_migration_preserved_extra(table_name TEXT, row_json TEXT)')
                    conn.executemany(
                        'INSERT INTO _layout_migration_preserved_extra VALUES(?,?)',
                        [(table_name, json.dumps(row)) for table_name, rows in preserved_extra.items() for row in rows])
            except Exception:
                conn.execute('ROLLBACK')
                raise
            else:
                conn.execute('COMMIT')
            paths.ensure_private_file_mode(path)
            return conn
    conn.executescript(PROJECT_SCHEMA)
    conn.execute(f'PRAGMA user_version={LAYOUT_VERSION}')
    paths.ensure_private_file_mode(path)
    return conn


def open_catalog_db(env=None):
    path = paths.catalog_db_path(env)
    conn = _busy_connect(path)
    conn.executescript(CATALOG_SCHEMA)
    # Additive migration (review finding 1): `CREATE TABLE IF NOT EXISTS` above never alters an
    # existing `files` table, so a catalog from before this column existed needs its own
    # `ALTER TABLE`. Every existing row gets NULL -- "never decided" -- exactly the same meaning
    # `own_belongs` already gives a row this version writes fresh but whose live resolution
    # could not decide; nothing in `_import_entry`'s own fallback ever treats NULL as 1.
    columns = {row[1] for row in conn.execute('PRAGMA table_info(files)')}
    if 'own_belongs' not in columns:
        conn.execute('ALTER TABLE files ADD COLUMN own_belongs INTEGER')
    paths.ensure_private_file_mode(path)
    return conn


def register_project(catalog_conn, root, env=None):
    db_path = str(paths.project_db_path(root, env))
    catalog_conn.execute(
        'INSERT INTO projects(root, db_path, activated_at) VALUES(?,?,?) '
        'ON CONFLICT(root) DO UPDATE SET db_path=excluded.db_path',
        (str(root), db_path, time.time()))


def session_exists(conn, client, session_id):
    return conn.execute('SELECT 1 FROM sessions WHERE client=? AND session_id=?',
                        (client, session_id)).fetchone() is not None


def set_message_state(conn, client, session_id, msg_id, state):
    conn.execute('UPDATE messages SET state=? WHERE client=? AND session_id=? AND msg_id=?',
                (state, client, session_id, msg_id))


def upsert_session(conn, client, session_id, working_dir, front_end, model, first_at, last_at,
                   last_context_tokens=None, last_context_window=None, name=None):
    """`name` (M4): the operator's own name for the session, e.g. Claude Code's `custom-title`
    (`claude_reader.session_name`) -- `None` from a reader that never observed one, or has no
    such concept at all (Codex, OpenCode), which `COALESCE` below leaves whatever name an
    earlier read already recorded untouched, exactly like `model`/`front_end` above."""
    conn.execute("""
        INSERT INTO sessions(client, session_id, working_dir, front_end, model, first_at, last_at,
                             last_context_tokens, last_context_window, name)
        VALUES(?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(client, session_id) DO UPDATE SET
            working_dir=COALESCE(excluded.working_dir, working_dir),
            front_end=COALESCE(excluded.front_end, front_end),
            model=COALESCE(excluded.model, model),
            first_at=MIN(COALESCE(first_at, excluded.first_at), COALESCE(excluded.first_at, first_at)),
            last_at=MAX(COALESCE(last_at, excluded.last_at), COALESCE(excluded.last_at, last_at)),
            last_context_tokens=COALESCE(excluded.last_context_tokens, last_context_tokens),
            last_context_window=COALESCE(excluded.last_context_window, last_context_window),
            name=COALESCE(excluded.name, name)
    """, (client, session_id, working_dir, front_end, model, first_at, last_at,
          last_context_tokens, last_context_window, name))


def session_live_occupancy(conn, client, session_id):
    """`(last_context_tokens, last_context_window)` for `checkpoint.py`'s own threshold
    arithmetic; `(None, None)` for a session not yet recorded."""
    row = conn.execute('SELECT last_context_tokens, last_context_window FROM sessions WHERE client=? AND session_id=?',
                       (client, session_id)).fetchone()
    return (row['last_context_tokens'], row['last_context_window']) if row else (None, None)


def session_front_end(conn, client, session_id):
    """The front end `importer.py` last observed for this session (`session_meta`'s own third
    element): the client's own `entrypoint` string (`'cli'` for Claude Code's terminal
    client, `'sdk-cli'` for a headless `claude --print`/`claude -p` run, confirmed native --
    checkpoint.py's own `claude_session_is_headless` reads this for the headless opt-in gate).
    `None` when the session has no row yet."""
    row = conn.execute('SELECT front_end FROM sessions WHERE client=? AND session_id=?',
                       (client, session_id)).fetchone()
    return row['front_end'] if row else None


def find_session_by_name(conn, name, exclude=()):
    """M4 (`recall resume NAME`): the most recently active session whose own operator-given
    `name` matches `name` exactly, as `dict`, or `None`. Only Claude Code's `custom-title` ever
    fills `sessions.name` today (`claude_reader.session_name`); Codex and OpenCode sessions have
    no row here to match, by design (see `sessions.name`'s own schema comment).

    `exclude` (`{(client, session_id), ...}`, the asking session) is applied INSIDE this query,
    never by the caller filtering a single already-fetched row afterward (milestone review 1,
    finding 2): after `/clear`, Claude Code copies the cleared session's own `custom-title` into
    the NEW session's file (native probes, "Operator-given name" caveat), so the asking session
    can carry the very same name and, being newer, is exactly what a bare `ORDER BY last_at DESC
    LIMIT 1` with no exclusion would return -- which a caller that only checks the row it got
    back against `exclude` AFTER the fact can never recover from: there is no older match left
    to fall back to once the one row the query returned is thrown away. Excluding inside the
    query instead lets the real, older session with the same name still be found."""
    if not exclude:
        row = conn.execute(
            'SELECT client, session_id, name, last_at FROM sessions WHERE name=? '
            'ORDER BY last_at DESC LIMIT 1', (name,)).fetchone()
        return dict(row) if row else None
    exclusion = ' OR '.join(['(client=? AND session_id=?)'] * len(exclude))
    params = [name]
    for client, session_id in exclude:
        params.extend((client, session_id))
    row = conn.execute(
        f'SELECT client, session_id, name, last_at FROM sessions WHERE name=? AND NOT ({exclusion}) '
        'ORDER BY last_at DESC LIMIT 1', params).fetchone()
    return dict(row) if row else None


def find_session_by_id(conn, token, exclude=()):
    """Task item 10: `recall resume ID` resolves `ID` as an exact session id, or an unambiguous
    prefix of at least 8 characters, matched within this project across every client -- a name
    (`find_session_by_name`) still works, tried by the caller only when this returns no match.
    An exact match wins outright even shorter than 8 characters, since it can never be
    ambiguous; a real session id is a client-generated identifier (a UUID or similar), never an
    operator-chosen name, so an accidental exact collision with one is not a real risk. A prefix
    match naming more than one live candidate raises `ValueError` listing every one, so the
    ambiguous-prefix contract (list the candidates, exit nonzero) reaches the operator through
    the same single path every other CLI refusal already uses."""
    exact = [dict(row) for row in conn.execute(
        'SELECT client, session_id, name, last_at FROM sessions WHERE session_id=?', (token,)).fetchall()
        if (row['client'], row['session_id']) not in exclude]
    if exact:
        exact.sort(key=lambda row: row['last_at'] or 0, reverse=True)
        return exact[0]
    if len(token) < 8:
        return None
    escaped = token.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    rows = conn.execute(
        "SELECT client, session_id, name, last_at FROM sessions WHERE session_id LIKE ? ESCAPE '\\'",
        (escaped + '%',)).fetchall()
    candidates = [dict(row) for row in rows if (row['client'], row['session_id']) not in exclude]
    if not candidates:
        return None
    if len(candidates) > 1:
        labels = ', '.join(f"{row['client']}/{row['session_id']}" for row in candidates)
        raise ValueError(f"ambiguous session id prefix {token!r} matches {len(candidates)} sessions: {labels}")
    return candidates[0]


def recent_other_sessions(conn, exclude):
    """M4 (`recall resume` with no NAME): every session this project's store knows, newest
    `last_at` first, excluding `exclude` (`{(client, session_id), ...}`, the asking session) --
    "the most recent other session of the project" (plan), regardless of whether it happens to
    hold a checkpoint at all (milestone review 1, finding 1: the earlier version filtered to
    sessions with a checkpoint row first, which skipped a genuinely more recent session that
    simply never ran `/ai-new` and resumed an older, stale one instead). The caller decides what
    to show for whichever session it picks -- its latest valid checkpoint when it has one,
    otherwise its own operator messages and closing exchange."""
    rows = conn.execute(
        'SELECT client, session_id, name, last_at FROM sessions ORDER BY last_at DESC').fetchall()
    return [dict(row) for row in rows if (row['client'], row['session_id']) not in exclude]


def get_turn(conn, client, session_id, turn_id):
    row = conn.execute('SELECT * FROM turns WHERE client=? AND session_id=? AND turn_id=?',
                       (client, session_id, turn_id)).fetchone()
    if row is None:
        return None
    result = dict(row)
    result['files'] = json.loads(result.pop('files_json') or '[]')
    result['commands'] = json.loads(result.pop('commands_json') or '[]')
    return result


def upsert_turn(conn, client, session_id, turn):
    """Returns True when `turn.id` was not yet in the table (gap F: a repeat scan that only
    refreshes an already-known turn's `ended_at`/answer/files/commands is not counted as new)."""
    is_new = not conn.execute('SELECT 1 FROM turns WHERE client=? AND session_id=? AND turn_id=?',
                              (client, session_id, turn.id)).fetchone()
    final_answer = _sanitize_text(turn.final_answer)
    conn.execute("""
        INSERT INTO turns(client, session_id, turn_id, started_at, ended_at, final_answer, files_json, commands_json)
        VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(client, session_id, turn_id) DO UPDATE SET
            ended_at=COALESCE(excluded.ended_at, ended_at),
            final_answer=COALESCE(excluded.final_answer, final_answer),
            files_json=CASE WHEN excluded.files_json != '[]' THEN excluded.files_json ELSE files_json END,
            commands_json=CASE WHEN excluded.commands_json != '[]' THEN excluded.commands_json ELSE commands_json END
    """, (client, session_id, turn.id, turn.started_at, turn.ended_at, final_answer,
          json.dumps(list(turn.files or [])), json.dumps(list(turn.commands or []))))
    locator = f'{client}:{session_id}:turn:{turn.id}'
    if final_answer and not conn.execute('SELECT 1 FROM search WHERE locator=?', (locator,)).fetchone():
        conn.execute('INSERT INTO search(text, locator, client, session_id, at, origin, is_operator, reference) '
                     'VALUES(?,?,?,?,?,?,0,NULL)',
                     (final_answer, locator, client, session_id, turn.ended_at, 'assistant'))
    return is_new


def message_exists(conn, client, session_id, msg_id):
    return conn.execute('SELECT 1 FROM messages WHERE client=? AND session_id=? AND msg_id=?',
                        (client, session_id, msg_id)).fetchone() is not None


def reference_taken(conn, reference, client, session_id, msg_id):
    """Whether `reference` already names a different message of this project (a collision:
    design contract section 3, "stable references" — two distinct prompt-history entries that
    happen to normalize to the same text). The caller falls back to a message-id-qualified
    reference instead of ever inserting a second row under the first one's reference."""
    if reference is None:
        return False
    row = conn.execute('SELECT 1 FROM messages WHERE reference=? AND NOT (client=? AND session_id=? AND msg_id=?)',
                       (reference, client, session_id, msg_id)).fetchone()
    return row is not None


def insert_message(conn, client, session_id, msg_id, turn_id, at, text, origin, origin_rule, reference, state,
                   incomplete=False):
    """Insert one message; returns True when a new row was written, False on an idempotent repeat."""
    text = _sanitize_text(text)
    cursor = conn.execute("""
        INSERT INTO messages(client, session_id, msg_id, turn_id, at, text, origin, origin_rule, reference, state, reconciled_to, incomplete)
        VALUES(?,?,?,?,?,?,?,?,?,?,NULL,?)
        ON CONFLICT(client, session_id, msg_id) DO NOTHING
    """, (client, session_id, msg_id, turn_id, at, text, origin, origin_rule, reference, state, int(bool(incomplete))))
    if cursor.rowcount == 0:
        return False
    locator = f'{client}:{session_id}:msg:{msg_id}'
    conn.execute('INSERT INTO search(text, locator, client, session_id, at, origin, is_operator, reference) '
                 'VALUES(?,?,?,?,?,?,?,?)',
                 (text, locator, client, session_id, at, origin, 1 if origin == 'operator' else 0, reference))
    return True


def insert_compaction(conn, client, session_id, compaction):
    """Insert or fill in one compaction, keyed on (client, session_id, at). Returns True only for
    a genuinely new row (gap F's counting rule); a growth that only fills in a previously-unknown
    size (pre/post tokens, model, window) updates the existing row in place instead of adding a
    second one — a reader that re-emits the same compaction on every call (Codex) must not
    duplicate it once its post size becomes known."""
    existing = conn.execute(
        'SELECT 1 FROM compactions WHERE client=? AND session_id=? AND at=?',
        (client, session_id, compaction.at)).fetchone()
    if existing is None:
        conn.execute("""
            INSERT INTO compactions(client, session_id, at, trigger_kind, pre_tokens, post_tokens, model, window_size)
            VALUES(?,?,?,?,?,?,?,?)
        """, (client, session_id, compaction.at, compaction.trigger, compaction.pre_tokens,
              compaction.post_tokens, compaction.model, compaction.window))
        return True
    conn.execute("""
        UPDATE compactions SET
            trigger_kind=COALESCE(trigger_kind, ?), pre_tokens=COALESCE(pre_tokens, ?),
            post_tokens=COALESCE(post_tokens, ?), model=COALESCE(model, ?), window_size=COALESCE(window_size, ?)
        WHERE client=? AND session_id=? AND at=?
    """, (compaction.trigger, compaction.pre_tokens, compaction.post_tokens, compaction.model, compaction.window,
          client, session_id, compaction.at))
    return False


def insert_checkpoint(conn, client, session_id, turn_id, at, text, context_tokens, missing_fields, *, refresh=False):
    """Store one checkpoint per turn. A reader may refresh an older projection with
    a valid authoritative block. Repeated reads of the same block are a no-op.
    A newly stored or corrected checkpoint answers the requests due by its time."""
    cursor = conn.execute("""
        INSERT INTO checkpoints(client, session_id, at, text, state, turn_id, context_tokens, missing_fields_json)
        VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(client, session_id, turn_id) DO UPDATE SET
            at=excluded.at, text=excluded.text, missing_fields_json=excluded.missing_fields_json,
            context_tokens=COALESCE(checkpoints.context_tokens, excluded.context_tokens)
        WHERE ? AND COALESCE(excluded.at, 0) >= COALESCE(checkpoints.at, 0)
          AND excluded.text != checkpoints.text
    """, (client, session_id, at, _sanitize_text(text), 'received', turn_id, context_tokens,
          json.dumps(list(missing_fields or [])), refresh))
    if cursor.rowcount == 0:
        return False
    conn.execute(
        'UPDATE checkpoint_requests SET answered_at=? WHERE client=? AND session_id=? AND answered_at IS NULL AND at<=?',
        (at, client, session_id, at))
    return True


def insert_checkpoint_request(conn, client, session_id, at, context_tokens, threshold, window_size, source):
    conn.execute(
        'INSERT INTO checkpoint_requests(client, session_id, at, context_tokens, threshold, window_size, source, '
        'answered_at) VALUES(?,?,?,?,?,?,?,NULL)',
        (client, session_id, at, context_tokens, threshold, window_size, source))


def insert_after_compaction_delivery(conn, client, session_id, at, num_bytes, compaction_at=None):
    """D13 (native, round 2): one row per time the after-compaction text was actually handed to
    a session, never deduplicated -- each delivery is its own event, not a state."""
    conn.execute(
        'INSERT INTO after_compaction_deliveries(client, session_id, at, bytes, compaction_at) VALUES(?,?,?,?,?)',
        (client, session_id, at, num_bytes, compaction_at))


def mark_import_incomplete(conn, client, session_id, at):
    """Task item 7: records that the most recent read of this session's own file stopped at the
    reader's own `deadline` before reaching everything newly available."""
    conn.execute("""
        INSERT INTO incomplete_imports(client, session_id, at) VALUES(?,?,?)
        ON CONFLICT(client, session_id) DO UPDATE SET at=excluded.at
    """, (client, session_id, at))


def clear_import_incomplete(conn, client, session_id):
    conn.execute('DELETE FROM incomplete_imports WHERE client=? AND session_id=?', (client, session_id))


def import_incomplete(conn, client, session_id):
    return conn.execute('SELECT 1 FROM incomplete_imports WHERE client=? AND session_id=?',
                        (client, session_id)).fetchone() is not None


def record_finding(catalog_conn, client, path, kind, detail, at):
    exists = catalog_conn.execute(
        'SELECT 1 FROM findings WHERE client=? AND path=? AND kind=? AND detail=?', (client, path, kind, detail)).fetchone()
    if not exists:
        catalog_conn.execute('INSERT INTO findings(client, path, kind, detail, at) VALUES(?,?,?,?,?)',
                             (client, path, kind, detail, at))


def get_file_state(catalog_conn, client, path, session_id, project_root):
    # Keyed by session, not only by path: OpenCode's one database holds every session, so an
    # unchanged inode/size must still let an unseen session_id through.
    row = catalog_conn.execute('SELECT * FROM files WHERE client=? AND path=? AND session_id=? AND project_root=?',
                               (client, str(path), session_id, str(project_root))).fetchone()
    return dict(row) if row else None


def put_file_state(catalog_conn, client, path, project_root, kind, session_id, inode, size, cursor, status, now,
                   working_dir=None, own_belongs=None):
    """`own_belongs` (review finding 1) is the ONE piece of evidence `_import_entry`'s own
    worktree-removal fallback may ever trust: `True`/`False` when this call's own live
    resolution of the session's working directory reached a definite answer this round (written
    through, overwriting whatever was there), or `None` when it could not decide at all (the
    existing stored value, including a genuine earlier `True`, is preserved rather than
    overwritten with "unknown") -- never conflated with `status`, which is written the same way
    regardless of whether the directory itself ever belonged here."""
    own_belongs_value = None if own_belongs is None else int(bool(own_belongs))
    catalog_conn.execute("""
        INSERT INTO files(client, path, session_id, project_root, kind, inode, size, cursor, status, last_scanned_at, working_dir, own_belongs)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(client, path, session_id, project_root) DO UPDATE SET
            inode=excluded.inode, size=excluded.size,
            cursor=excluded.cursor, status=excluded.status, last_scanned_at=excluded.last_scanned_at,
            working_dir=COALESCE(excluded.working_dir, working_dir),
            own_belongs=COALESCE(excluded.own_belongs, own_belongs)
    """, (client, str(path), session_id, str(project_root), kind, inode, size,
          json.dumps(cursor) if cursor is not None else None, status, now, working_dir, own_belongs_value))


def retire_compressed_predecessor(catalog_conn, client, path, session_id, project_root):
    """Milestone review 7, finding 1: Codex compresses a rollout by renaming `X.jsonl` to
    `X.jsonl.zst`, in place on disk -- the same session, the same content, read normally by
    `codex_reader.py`'s own `.zst` branch. The catalog keys a row by its own exact `path` string,
    though, so the moment discovery finds the new name it writes a BRAND NEW row for it; the old
    `X.jsonl` row is never found (nothing on disk still answers to that exact path) and so never
    updated again, frozen forever at whatever `last_scanned_at` it last had -- nothing deletes a
    catalog row for a vanished path except `recall forget` (`forget_project`, the only other
    `DELETE FROM files` in this module). Two rows then exist for what is really the one rollout:
    `_session_fully_read_this_rebuild`'s own count of "every known file of the session" never
    again equals "every one read this round", so a `--rebuild` restores this session's whole
    snapshot every time, forever -- the exact stale-row problem `_session_fully_read_this_
    rebuild` itself closed (milestone review 6, finding 1) for every OTHER session, reopened
    for a compressed one. Called whenever `path` ends in `.zst`, before the unchanged-inode/size
    skip check even runs (so a plain, non-rebuild import retires the old row too, not only a
    rebuild).

    Milestone review 8, finding 1 (review's own `rev/f16.py`): a plain `DELETE` alone throws away
    the predecessor row's own `own_belongs`/`working_dir`/`status` -- the only recorded evidence,
    for a Codex session whose own working directory was a linked worktree later removed, that
    `importer._belongs`'s live resolution once reached a confident `True` for THIS exact file
    (`_import_entry_body`'s own e10 fallback, task A3). A worktree is normally removed long before
    its rollout is ever compressed, so by the time the `.zst` successor is first read, its own
    live resolution can no longer decide at all (the worktree is gone) and has no history of its
    own to fall back on yet -- the predecessor's history was the only copy, and a plain delete lost
    it outright, re-dropping the same session a `--rebuild` was already fixed not to drop (review
    6). The predecessor's `kind`/`status`/`working_dir`/`own_belongs` are read first and copied
    into the successor's own row (created now if this is the `.zst` path's first appearance) with
    `COALESCE(<successor's existing value>, <predecessor's value>)` -- the successor's own,
    already-persisted finding always wins over whatever came from the file it replaced; the
    predecessor's value only ever fills a gap, never overwrites a value the successor's own
    resolution already set. This is what makes the e10 fallback's own `historical.get('own_belongs')
    == 1` check (read right after this call returns) see the predecessor's confident finding on the
    successor's first read, and what makes `put_file_state`'s own `COALESCE(excluded.own_belongs,
    own_belongs)` keep it from then on, across every later call this same row ever receives.

    Deletes the row for the matching uncompressed path (`path` with `.zst` stripped), for this
    exact client/session/project, if one still exists. A no-op once already retired, or for a
    session this client never had an uncompressed row for at all."""
    if not str(path).endswith('.zst'):
        return
    uncompressed = str(path)[:-len('.zst')]
    predecessor = catalog_conn.execute(
        'SELECT kind, status, working_dir, own_belongs FROM files '
        'WHERE client=? AND path=? AND session_id=? AND project_root=?',
        (client, uncompressed, session_id, str(project_root))).fetchone()
    if predecessor is not None and (predecessor['status'] is not None
                                     or predecessor['working_dir'] is not None
                                     or predecessor['own_belongs'] is not None):
        catalog_conn.execute("""
            INSERT INTO files(client, path, session_id, project_root, kind, status, working_dir, own_belongs)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(client, path, session_id, project_root) DO UPDATE SET
                status=COALESCE(status, excluded.status),
                working_dir=COALESCE(working_dir, excluded.working_dir),
                own_belongs=COALESCE(own_belongs, excluded.own_belongs)
        """, (client, str(path), session_id, str(project_root), predecessor['kind'] or 'session',
              predecessor['status'], predecessor['working_dir'], predecessor['own_belongs']))
    catalog_conn.execute(
        'DELETE FROM files WHERE client=? AND path=? AND session_id=? AND project_root=?',
        (client, uncompressed, session_id, str(project_root)))


def forget_project(catalog_conn, project_root):
    """Removes this project's own rows from the catalog -- the `files` cursor/status cache,
    its `prompt_history_seen` dedup keys, and its `projects` registration -- so that a later
    `recall import` re-scans every client file from scratch instead of finding every one of
    them still marked 'complete'/'unrelated' from before `recall forget` and skipping all of
    them (task item 3: "forget --yes followed by import gives the same store as a first
    import"; the defect this fixes left the catalog's own rows in place, so the freshly empty
    project database stayed empty until `--rebuild` forced a re-derive)."""
    project_root = str(project_root)
    catalog_conn.execute('DELETE FROM files WHERE project_root=?', (project_root,))
    catalog_conn.execute('DELETE FROM prompt_history_seen WHERE project_root=?', (project_root,))
    catalog_conn.execute('DELETE FROM codex_checkpoint_replays WHERE project_root=?', (project_root,))
    catalog_conn.execute('DELETE FROM projects WHERE root=?', (project_root,))


def get_codex_checkpoint_replay(conn, root, session_id, path):
    return conn.execute(
        'SELECT * FROM codex_checkpoint_replays WHERE project_root=? AND session_id=? AND path=?',
        (str(root), session_id, path),
    ).fetchone()


def put_codex_checkpoint_replay(conn, root, session_id, path, inode, size, version, cursor, complete):
    position = cursor['raw_offset'] if cursor['raw_offset'] is not None else cursor['zst_line_index']
    conn.execute(
        """
        INSERT INTO codex_checkpoint_replays(project_root, session_id, path, version, inode,
                                             size, position, cursor, complete)
        VALUES(?,?,?,?,?,?,?,?,?)
        ON CONFLICT(project_root, session_id, path) DO UPDATE SET
            version=excluded.version, inode=excluded.inode, size=excluded.size, position=excluded.position,
            cursor=excluded.cursor, complete=excluded.complete
        WHERE excluded.version != codex_checkpoint_replays.version
           OR excluded.inode != codex_checkpoint_replays.inode
           OR excluded.position >= codex_checkpoint_replays.position
        """,
        (str(root), session_id, path, version, inode, size, position, json.dumps(cursor), complete),
    )


def files_for_session(catalog_conn, project_root, client, session_id):
    return catalog_conn.execute(
        'SELECT * FROM files WHERE client=? AND session_id=? AND project_root=? ORDER BY path DESC',
        (client, session_id, str(project_root)),
    ).fetchall()


def files_for_project(catalog_conn, project_root):
    rows = catalog_conn.execute('SELECT * FROM files WHERE project_root=?', (str(project_root),)).fetchall()
    return [dict(row) for row in rows]


def prompt_seen(catalog_conn, client, key, project_root):
    return catalog_conn.execute('SELECT 1 FROM prompt_history_seen WHERE client=? AND key=? AND project_root=?',
                                (client, key, str(project_root))).fetchone() is not None


def mark_prompt_seen(catalog_conn, client, key, project_root):
    catalog_conn.execute('INSERT OR IGNORE INTO prompt_history_seen(client, key, project_root) VALUES(?,?,?)',
                         (client, key, str(project_root)))
