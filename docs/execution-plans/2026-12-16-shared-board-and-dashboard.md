---
status: completed
---
# Shared board, cross-runtime supervision, and local dashboard

Brief: [2026-12-16-shared-board-and-dashboard.md](../briefs/2026-12-16-shared-board-and-dashboard.md)

## Goal and delivery contract

Deliver the three-layer architecture on `main` through reviewed milestones,
final-user verification, documentation closure (`doc-end` + `doc-critic`), a
separate fresh final review, and a minor release (`v9.16.0` via
`shared/scripts/release.sh`):

1. **M1 — Shared local board, CLI, skill, and installer skill-sweep isolation**
2. **M2 — Cross-runtime supervision decoupling (Schema v3)**
3. **M3 — Opt-in local operator dashboard (`127.0.0.1`)**
4. **M4 — Installer/uninstaller integration, real client trials, and documentation closure**

Dependencies: M1 stands alone; M2 depends on M1 only for read-only `veto` checks
in `control.admit()` when a task links `board_project` (or `harness.repo`); M3
integrates read-only views and controlled actions across `recall`
(`shared/memory/`), M1 (`shared/board/`), and M2 (`shared/supervision/`); M4
completes installer/uninstaller integration, executes real-environment trials,
and closes all documentation and release gates.

Ownership: the lead owns orientation, brief/plan/milestone/final review gates,
`doc-end` Phase 2–3 consolidation, and release execution; fresh high-tier
reviewers judge each gate read-only (`brief`, `plan`, `M1`–`M4`, `doc-critic`,
`final-review`).

## M1 — Shared local board, CLI, skill, and installer skill-sweep isolation

Deliverables:
- `shared/board/__init__.py`, `shared/board/store.py`, `shared/board/cli.py`
- `shared/scripts/board.py` (installed to `$KIT_GLOBAL/board`, with `sys.dont_write_bytecode = True`)
- `shared/skills/board/SKILL.md`
- `install.sh` change replacing the blind `add_dir "$SCRIPT_DIR/shared/skills"` sweep
  and `list_entries "$SCRIPT_DIR/shared/skills"` help output with explicit `doc-harness`
  skill adds (`doc-critic`, `kit-role-rules`, `test-prune`, `ai-update-features`
  for Claude Code/OpenCode; preserving Codex's 3-skill set `doc-critic`,
  `test-prune`, `ai-update-features` without `kit-role-rules`) so `shared/skills/board`
  never leaks into default `doc-harness` installs across M1–M3
- `tests/test_board_core.py`

Package layout & standalone project resolution:
- `$KIT_GLOBAL/board` (`shared/scripts/board.py`, setting `sys.dont_write_bytecode = True`)
  resolves `$KIT_GLOBAL/board_app/` (installed mode) or `shared/board/` (source
  tree), avoiding collision with `$KIT_GLOBAL/memory` and `$KIT_GLOBAL/supervision`.
- Canonical project root uses `shared/memory/paths.py:project_root()` (from
  `$KIT_GLOBAL/memory/paths.py` when `memory` is installed or source tree), with
  an identical `git rev-parse --show-toplevel` / `--absolute-git-dir` /
  `--git-common-dir` fallback when `memory` is absent.

Design & invariants:
- Dedicated private directory `${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/board/`
  (overridable via `MRCALL_KIT_BOARD_HOME`, `--board-home` optional): `0700` on
  `board/` only (never `chmod`ding the shared parent directory), `board.sqlite3`
  mode `0600`, symlink and hardlink checks matching `shared/supervision/ledger.py`,
  WAL mode, `busy_timeout=10000`.
- Unified runtime vocabulary: client runtimes `claude`, `codex`, `opencode`,
  `agy`, `muse`; operator/UI actors `dashboard`, `operator`. Board `session_id`
  validates non-empty printable ASCII/Unicode without whitespace or control
  characters (`1..128` chars).
- Explicit attribution `(runtime, session_id, attribution_source)`:
  - Auto-detects `CLAUDE_CODE_SESSION_ID` (`claude`) or `CODEX_THREAD_ID` (`codex`)
    with `attribution_source='env'` when explicit flags are omitted.
  - Otherwise requires explicit `--runtime` and `--session-id` for write
    subcommands with `attribution_source='self-declared'`.
- Single append-only SQLite `entries` table (`BEFORE UPDATE` and `BEFORE DELETE`
  triggers raising `ABORT`):
  `entries(sequence INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
  project_root TEXT NOT NULL, runtime TEXT NOT NULL, session_id TEXT NOT NULL,
  attribution_source TEXT NOT NULL, kind TEXT NOT NULL, scope_key TEXT,
  ref_id TEXT, body TEXT NOT NULL, metadata_json TEXT NOT NULL, created_at REAL NOT NULL)`
  with kinds `message`, `claim`, `release`, `handoff`, `hold`, `veto`, `lift`,
  `question`, `reply`.
- Semantics derived from `entries`:
  - `claim`/`release`: scope-key soft lock; an active `claim` by a different
    `(runtime, session_id)` refuses unless `--force` with a logged `--reason`.
  - `hold` (advisory pause marker) and `veto` (hard supervision gate read by
    `control.admit()`): lifted explicitly by ID via `lift` with a `--reason`.
  - `question`/`reply`: board-level Q&A, distinct from supervision `parks`.
  - Provide read-only `active_vetoes(board_home, project_root)` opening
    `board.sqlite3` with `mode=ro` URI (returning `[]` when absent).
- CLI subcommands (`--json`): `post`, `claim`, `release`, `handoff`, `hold`,
  `veto`, `lift`, `question`, `reply`, `feed`, `active`, `status`.

Verification & rollback:
- `python3 -m pytest -q tests/test_board_core.py`
- Fresh M1 milestone review (`APPROVED`).
- Rollback: revert M1 files; user state under `~/.local/state/mrcall-ai-kit/board/`
  is isolated and leaves existing features untouched.

## M2 — Cross-runtime supervision decoupling (Schema v3)

Deliverables:
- Modified `shared/supervision/`: `store.py`, `authority.py`, `observe.py`,
  `scheduler.py`, `control.py`, `cli.py`, `cron.py`, `review.py`, `ledger.py`
- Modified `codex/supervision/transport.py` and `claude/supervision/transport.py`
- `tests/test_supervision_cross_runtime.py`

Schema v3 & backward compatibility (preserving `docs/supervision.md` no-migration rule):
- Bump `SCHEMA_VERSION = 3` in `shared/supervision/store.py` and record
  `self.schema_version` from `PRAGMA user_version` (`1`, `2`, or `3`).
- **Schema-1 roots** (`schema_version < 2`): `self.legacy = True` (read/stop-only;
  refuses `activate`, `task-create`, `task-update`, `resume`, `intervene`, etc.).
- **Schema-2 roots** (`schema_version == 2`): **never migrated**; `self.legacy = False`
  and **remain fully active** for single-runtime bindings and `contract == 2` tasks
  (preserving `self.ledger_path`, `ledger.claims`, `tick`, `observe`, `intervene`,
  etc.), while explicitly refusing cross-runtime bindings or `operator_channel:
  {"kind": "dashboard"}` (and `board_project`) with a clear diagnostic naming a
  new `--state-dir`. Older v2 helpers continue refusing schema-3 roots cleanly
  (`version > SCHEMA_VERSION`).
- **Schema-3 roots** (`schema_version == 3`):
  - Keep `bindings` columns `(id, runtime, session_id, target_ids, status, generation, created_at, updated_at)`
    (so `ledger._read_state_root()` works identically across schema-2 and schema-3
    roots) AND add `binding_participants(binding_id TEXT NOT NULL REFERENCES bindings(id),
    session_id TEXT NOT NULL, runtime TEXT NOT NULL, role TEXT NOT NULL,
    PRIMARY KEY(binding_id, session_id))` (`role` in `('supervisor', 'target')`).
  - Key `sessions` by `PRIMARY KEY(runtime, session_id)` (plus index on `session_id`);
    `Store.session(session_id, runtime=None)` handles schema-1/2 and schema-3 tables.
  - Accept tasks with `contract in (2, 3)` cleanly across `store.py`, `scheduler.py`,
    `cli.py`, `observe.py`, and `control.py` (`Store.status()` reports
    `'schema_version': self.schema_version`).
  - `ledger.py`: keeps existing `messages`/`claims` SQLite schema for full
    schema-2 compatibility, adding `'board'` to `ledger.KINDS`.

Cross-runtime participant routing, capabilities, limits, and dashboard channel:
- `Store.normalize_binding_input(data)` accepts both legacy single-runtime JSON
  (`{"id", "runtime", "session_id", "target_ids"}`) and cross-runtime JSON
  (`{"id", "supervisor": {"runtime", "session_id"}, "targets": [{"runtime", "session_id"}]}`
  or `target_runtimes: {sid: runtime}`), validating every runtime in `('codex', 'claude')`
  and every `session_id` via `identity()` (exact canonical UUID).
- Per-participant dispatch across `observe.py`, `scheduler.py`, `control.py`,
  `cli.py`, `cron.py`, and `review.py`:
  - `review.py:launch()` continues running fresh-context reviews on the
    supervisor's runtime (`binding['runtime']`) unless `MRCALL_SUPERVISION_REVIEW_COMMAND`
    is set; `Scheduler._reviews()` resolves the target participant's own runtime
    transport for `review.deliver()` (by reading `pending['target']`'s runtime
    from the binding/store).
  - `cli.py` resolves transport by the addressed participant's runtime for
    `intervene`, `session-read`, `notice`, `transport-read`, `execution-reconcile`,
    `intervention-reconcile`, `registry-scan`, and `create_task`.
  - `cron.py` (`activate()`, `command()`, `_owned_state()`) verifies each
    participant via its own runtime transport and passes `--codex-path` whenever
    `'codex'` participates and `--claude-path` (+ `CLAUDE_CONFIG_DIR` when set)
    whenever `'claude'` participates, keeping `deactivate-owned` exact verification intact.
- Both `codex/supervision/transport.py` and `claude/supervision/transport.py`
  declare `supports_interrupt = True` on `NativeTransport`. `Scheduler._interrupt()`
  checks `getattr(transport, 'supports_interrupt', True)` and records
  `status = 'continues'` with an explicit unsupported reason in `observations`
  and `audit` when `False`.
- Mixed-runtime spend limits:
  - Allow `unit = 'tokens'` (summing across participants and their workers).
  - Explicitly refuse `allowance_percent` and `currency` on mixed-runtime
    completion tasks with clear diagnostics (and in `_measurable()`, also fix
    `not any(...)` so `allowance_percent` on any task requires **every** spender
    participant to report an allowance window).
- Layer 1 read-only `veto` gate in `control.admit()`:
  - When `task` carries `board_project` (or `harness['repo']`), `control.admit()`
    opens the Layer 1 board store strictly read-only (`mode=ro` URI, no write
    lock, returning no vetoes if `board.sqlite3` does not exist) and refuses
    `intervene` if an active (un-lifted) `veto` exists for that project.
- `operator_channel` (`{"kind": "session", "runtime": ..., "session_id": UUID}`
  or `{"kind": "dashboard"}`):
  - `observe.task_sessions()` excludes `operator_session_id = 'dashboard'` from
    native transport polling; `ledger.claims` applies only to native UUID targets.
  - `Scheduler._question(park)` sets `parks.question_id = 'dashboard:' + park['id']`
    without sending a native session message or writing onto the board.
  - `Store.record_dashboard_operator_reply(task_id, park_id, body)` and
    `Store.record_dashboard_mandate_message(session_id_ignored_or_dashboard, body)`
    insert `origin='operator'` (`session_id='dashboard'`, `turn_id=None`,
    `client_id=None`, deterministic `op-<10hex>` ref) into `messages` and log
    `observations` (`rule='dashboard'`). For park replies, `record_dashboard_operator_reply`
    also calls `operator_spoke()`, `reactivate()`, and `trigger(task_id, 'operator-message', ...)`
    so the next tick dispatches a wake, and audits `'dashboard-park-reply'`. No
    CLI subcommand exposes this method for forging park replies.

Verification & rollback:
- `python3 -m pytest -q tests/test_supervision_*.py` (all existing schema-1/2
  suites passing without migration + new `tests/test_supervision_cross_runtime.py`).
- Fresh M2 milestone review (`APPROVED`).
- Rollback: revert `shared/supervision/` and transport capability edits;
  existing schema-1/2 state roots remain untouched.

## M3 — Opt-in local operator dashboard (`127.0.0.1`)

Deliverables:
- `shared/dashboard/__init__.py`, `shared/dashboard/data.py`,
  `shared/dashboard/server.py`, `shared/dashboard/ui.py`
- `shared/scripts/dashboard.py` (installed to `$KIT_GLOBAL/dashboard`, `sys.dont_write_bytecode = True`)
- `tests/test_dashboard_server.py`

Package layout & CLI lifecycle:
- `$KIT_GLOBAL/dashboard` (`shared/scripts/dashboard.py`) resolves
  `$KIT_GLOBAL/dashboard_app/` (installed mode) or `shared/dashboard/` (source
  tree), with graceful degradation when any of `board_app`, `memory`, or
  `supervision` is absent.
- CLI subcommands:
  - `start [--port PORT] [--host 127.0.0.1] [--supervision-state-dir DIR ...] [--board-home DIR] [--daemonize]`:
    binds ephemerally (`0`) by default and strictly refuses non-`127.0.0.1` `--host`; generates a 256-bit ephemeral
    `secrets.token_urlsafe(32)` token held **strictly in server RAM** (never
    written to disk, never accepted via CLI argv or URL query string); prints
    the startup URL `http://127.0.0.1:<port>/` and one-time token to terminal
    stdout on `start`; writes single-instance metadata (PID, `/proc/<pid>/stat`
    start time, and port — **never** the token) to
    `${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/dashboard/server.json`
    (`0700`/`0600` non-symlink/single-link).
  - `status`: inspects `server.json` and verifies live PID + `/proc/<pid>/stat`
    start time (reporting stopped/stale if gone).
  - `stop`: verifies owned PID + `/proc/<pid>/stat` start time from `server.json`,
    sends `SIGTERM` (waiting cleanly for exit), and removes `server.json`.

Read-only `GET` & discovery:
- Every `GET` path opens SQLite stores (`recall` under `paths.store_root()/projects/*.sqlite`,
  board under `default_board_dir()`, and supervision roots from default
  `supervision/state.sqlite3`, sibling `*/state.sqlite3` under
  `~/.local/state/mrcall-ai-kit/`, `ledger.sqlite3` references, and repeatable
  `--supervision-state-dir` flags) strictly using `file:...?mode=ro` URIs —
  never calling `Store()`, `BoardStore()`, or `open_project_db()` on `GET`,
  creating zero files/dirs and taking zero write locks.
- Labels `agy` and `muse` truthfully as lacking a `recall` reader on `main`.

Browser containment & HTTP/security contract:
- Reject any query-string token (`?token=...` etc.) with HTTP `400`.
- `Host` validation (`127.0.0.1:<port>` / `localhost:<port>`, else `403`).
- `POST /login` validates token in constant time (`hmac.compare_digest`),
  issues `Set-Cookie: pa2s_dash=<session_token>; HttpOnly; SameSite=Strict; Path=/`
  plus a per-session CSRF token returned for `X-PA2S-CSRF` header (API clients
  may alternatively send `Authorization: Bearer <token>`).
- Unauthenticated API/mutation calls return `401`.
- Every `POST` validates `Origin` and `Sec-Fetch-Site` (`same-origin` or
  absent for non-browser CLI; cross-site -> `403`) AND requires valid `X-PA2S-CSRF`
  (with cookie) or `Authorization: Bearer` -> missing/invalid CSRF returns `403`.
- Served HTML/JS (`GET /` and `GET /app.js`) uses strict `textContent`
  DOM construction (zero `innerHTML`, zero HTML concatenation) and emits:
  - `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'`
  - `X-Content-Type-Options: nosniff`
  - `Referrer-Policy: no-referrer`
  - `Cache-Control: no-store`

Operator capabilities & mutations:
- Per-project view of `recall` sessions + latest valid `## Hand-off` blocks,
  live board feed (`message`/`claim`/`release`/`handoff`/`hold`/`veto`/`lift`/`question`/`reply`),
  and supervision spend/tasks/parks.
- Non-spawning cross-runtime supervision launcher over **already-running** Claude
  Code and Codex root sessions: records dashboard-submitted operator mandate in
  supervision's `messages` registry (`origin='operator'`, `op-...`) so task
  citations stay valid, previews `task-create --dry-run` authority text, and
  activates binding/creates task without spawning client binaries or daemons.
- Browser replies to supervision `parks` (calling `record_dashboard_operator_reply`)
  and separate replies to board `questions` (`POST /api/board/reply`), plus
  board `post` and `lift` (`POST /api/board/post`, `POST /api/board/lift`).
- Any native session send triggered through supervision uses ledger-first
  recording so `observe.classify()` classifies it as `kit`, never `operator`.

Verification & rollback:
- `python3 -m pytest -q tests/test_dashboard_server.py` (including all AC3
  positive flows and negative security checks: invalid `Host` -> `403`,
  cross-site `Origin` -> `403`, missing CSRF -> `403`, unauthenticated -> `401`,
  query-string token -> `400`, XSS payloads escaped via `textContent`, zero
  `innerHTML`, zero files/dirs created on `GET` when stores absent, zero tokens
  on disk/argv).
- Fresh M3 milestone review (`APPROVED`).
- Rollback: remove `shared/dashboard/`, `shared/scripts/dashboard.py`, and
  `tests/test_dashboard_server.py`.

## M4 — Installer/uninstaller integration, real trials, and documentation closure

Deliverables:
- Modified `install.sh`:
  - Add opt-in `--features board` (`$KIT_GLOBAL/board`, `$KIT_GLOBAL/board_app/`,
    and `shared/skills/board` -> `$CC_DIR/skills/board`, `$CODEX_SKILLS_DIR/board`
    for Codex/`agy`/`muse`, `$OC_DIR/skills/board`) and `--features dashboard`
    (`$KIT_GLOBAL/dashboard`, `$KIT_GLOBAL/dashboard_app/`), each documented in
    `--help` (matching `tests/test_help_is_complete.sh`) and dormant by default
    (zero state files, zero cron entries, zero running processes).
  - Sync `shared/supervision/` asset list (lines 527–528) if any new supervision
    file is added (none beyond existing modules unless needed; keep synced with
    `uninstall.sh`).
- Modified `uninstall.sh`:
  - Sync `SUPERVISION_CLI` module ownership list (lines 134–140).
  - Before removing manifest-owned files, if `$KIT_GLOBAL/dashboard` and
    `$KIT_GLOBAL/dashboard_app` are owned by the manifest, invoke
    `PYTHONDONTWRITEBYTECODE=1 python3 "$KIT_GLOBAL/dashboard" stop` to cleanly
    stop any owned running dashboard server, preserving all user state under
    `~/.local/state/mrcall-ai-kit/`.
- Modified `get.sh`: keep default `FEATURES="doc-harness,memory"` unchanged; add
  verification checks when `--features board` or `--features dashboard` is passed.
- Modified `shared/scripts/ai-help.sh`, `shared/scripts/ai-tutorial.sh`, and
  `shared/tutorial.md`:
  - Add `board` (`proof: skills/board/SKILL.md`, `covers: board`) and `dashboard`
    (`proof: scripts/dashboard.py`, `covers: dashboard`) sections to `shared/tutorial.md`
    and teach `ai-tutorial.sh:have()` to check `$KIT_GLOBAL/dashboard` when `proof`
    is `scripts/dashboard.py` so both `test_tutorial_covers_features.sh` and
    `ai-tutorial.sh` pass across installed/uninstalled combinations.
- `tests/test_board_dashboard_install.py`
- Durable & living documentation: new `docs/board-and-dashboard.md`, updated
  `docs/supervision.md`, `shared/supervision/COMMANDS.md`, `docs/platforms.md`,
  `docs/user-guide.md`, `README.md`, `AGENTS.md` (must remain <= 200 lines),
  `docs/README.md`, `docs/active-context.md`, `CHANGELOG.md`

Verification & real-user trials:
- `python3 -m pytest -q tests shared/scripts/tests`
- All `tests/test_*.sh` shell checks (`test_help_is_complete.sh`,
  `test_tutorial_covers_features.sh`, `test_get_install.sh`, etc.)
- `python3 shared/scripts/doc-check.py --repo .`
- Real-environment trials in isolated temporary homes/state dirs:
  1. Installed `$KIT_GLOBAL/board` CLI (`copy` and `symlink` modes) in a real
     Git repo + linked worktree across `claude`/`codex` env vars and explicit
     `opencode`/`agy`/`muse` flags.
  2. Installed `$KIT_GLOBAL/dashboard` (`start`/`status`/`stop`) on `127.0.0.1`
     exercising `mode=ro` absence, `POST /login` cookie+CSRF auth, rendered
     handoffs/board/spend, authority preview, browser `park` reply + board
     `question`/`reply`, negative security responses, and `uninstall.sh` shutdown.
  3. Bounded real-client Claude Code ↔ Codex observation/wake probe against
     locally installed binaries in isolated state (recording exact observed wire
     behavior and honest limits).
- Fresh M4 milestone review (`APPROVED`), `doc-critic` (`APPROVED`), and separate
  fresh final review (`APPROVED`) before `--completion finalize` and release
  `v9.16.0` via `shared/scripts/release.sh`.

Rollback:
- `uninstall.sh` stops owned dashboard server and removes all manifest-owned
  files while preserving local stores; git revert restores prior installer/doc
  state if needed prior to tagging.
