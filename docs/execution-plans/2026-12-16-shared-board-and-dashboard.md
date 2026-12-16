---
status: planned
---

# Execution Plan — Shared Multi-Client Board, Cross-Runtime Supervision, and Local Dashboard

Brief: [`docs/briefs/2026-12-16-shared-board-and-dashboard.md`](../briefs/2026-12-16-shared-board-and-dashboard.md)

## Design decisions fixed at plan

1. **Launcher live-session verification & executable resolution**: `POST /api/supervision/launch` checks every participant session through its runtime's `NativeTransport.metadata(session_id)` before binding or activating, requiring `id == session_id`, `canAcceptDirectInput is True`, and `not parentThreadId`. It never spawns client binaries or daemons. To avoid requiring `websockets` inside system Python, the dashboard invokes `$KIT_GLOBAL/supervision/runtime.py run` (or repo `shared/supervision/cli.py` in isolated tests), resolving `--codex-path` / `--claude-path` via `shutil.which` (or validated absolute paths) and failing cleanly when `supervision` is not installed or a client binary is missing.
2. **Board `VETO` gate boundary, import path, and failure mode**: Active `veto` markers on a task's linked `board_project` (defaulting to `harness.repo` when set; canonicalized via `Path.resolve()` / `project_root()`) are checked inside `shared/supervision/control.py:admit()` before a new intervention records `intervention-intent` or a ledger entry (an already-recorded intent skips `admit()` on reconcile; `notice` and supervisor `wake` are unaffected). `control.py` imports `BoardStore` from sibling `shared/board/store.py` (in repo) or `$KIT_GLOBAL/board_store/store.py` (installed), opening it strictly with `read_only=True`: if the board DB does not exist (including when `--features board` is not installed), no veto applies; if the board DB exists (or `board_dir` is unreadable/corrupt/locked), `admit()` fails closed and refuses `intervene` with an explicit diagnostic naming the cause.
3. **Schema-3 `binding_participants` and schema-2 backward compatibility**:
   - `shared/supervision/store.py` bumps `SCHEMA_VERSION = 3` and stores `self.schema_version = version`, changing the legacy threshold at line 147 to `elif version < 2: self.legacy = True`. Schema-1 roots stay `legacy = True`; schema-2 roots stay non-legacy (`status()['schema_version'] == 2`) and are never migrated; queries touching `binding_participants` guard on `self.schema_version >= 3`.
   - `binding_participants(binding_id, session_id, runtime, role)` is created only inside `Store._schema()` for newly initialized schema-3 roots.
   - `_task_payload()` permits `operator_session_id = None` when `operator_channel == {'kind': 'dashboard'}`, and `update_task()` adds `'operator_channel'` and `'board_project'` to `allowed` (re-validating schema-3 and mixed-runtime rules).
4. **Ledger `board` kind**: `shared/supervision/ledger.py` adds `'board'` to `KINDS` now without altering the `ledger.sqlite3` SQL schema (which has no `CHECK` constraint), keeping full compatibility with schema-2 readers while reserving provenance classification (`observe.classify()`) for any board-initiated native wake.
5. **`--features all` and tutorial proof resolution**: `install.sh`'s `--features all` includes `board` and `dashboard` (and `install.sh --help` documents both, keeping `tests/test_help_is_complete.sh` green); `get.sh` keeps its explicit `FEATURES="doc-harness,memory"` default unchanged. `shared/scripts/ai-tutorial.sh` and `tests/test_tutorial_covers_features.sh` are updated so `skills/board/SKILL.md` resolves against `shared/board/skill/SKILL.md` and `kit:dashboard` resolves against `$KIT_GLOBAL/dashboard` / `shared/scripts/dashboard_cli.py`.

## M1 — Layer 1: Shared local board, CLI, skill, and installer integration

- **Dependencies**: Approved brief (`2026-12-16-shared-board-and-dashboard.md`); `shared/memory/paths.py`, `install.sh`, `uninstall.sh`, `shared/tutorial.md`, `shared/scripts/ai-tutorial.sh`, `tests/test_tutorial_covers_features.sh`.
- **Ownership**:
  - Create `shared/board/__init__.py` and `shared/board/store.py`:
    - Private dir `${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/board/` (`0700` on `board/` only, never chmodding `mrcall-ai-kit/`), `board.sqlite3` (`0600`), symlink/hardlink checks, `MRCALL_KIT_BOARD_HOME` override.
    - `BoardStore(board_dir=None, read_only=False)`: when `read_only=True`, creates nothing and opens existing DBs with `mode=ro` URI.
    - Schema v1 (`entries` table with `BEFORE UPDATE`/`BEFORE DELETE` append-only triggers).
    - Unified runtimes `('claude', 'codex', 'opencode', 'agy', 'muse', 'dashboard', 'operator')`, printable 1–128 char `session_id` validation, `detect_actor()` (`CLAUDE_CODE_SESSION_ID` / `CODEX_THREAD_ID` → `env`; explicit flags → `self-declared`).
    - Operations: `post`, `claim` (conflict refusal unless `--force` with reason), `release`, `handoff`, `hold` (advisory), `veto` (hard supervision gate), `lift` (lifts active `hold`/`veto` by ID with reason), `question`, `reply`, plus deterministic read queries `feed`, `active_claims`, `active_markers`, `open_questions`, `status`.
  - Create `shared/scripts/board_cli.py` (executable CLI installed as `$KIT_GLOBAL/board`) reusing `shared/memory/paths.py`'s `project_root()` when present and matching `git rev-parse` worktree-root fallback when `memory` is absent.
  - Create `shared/board/skill/SKILL.md` (kept outside `shared/skills/` so `--features doc-harness` never sweeps it automatically).
  - Update `install.sh`, `uninstall.sh`, `shared/tutorial.md`, `shared/scripts/ai-tutorial.sh`, and `tests/test_tutorial_covers_features.sh` to add opt-in `--features board` (dormant, installs `$KIT_GLOBAL/board`, `$KIT_GLOBAL/board_store`, and `board` skill into `~/.claude/skills/board`, `~/.agents/skills/board` for Codex/`agy`/`muse`, `~/.config/opencode/skills/board`; `uninstall.sh` preserves `~/.local/state/mrcall-ai-kit/board/`).
  - Add `tests/test_board.py` and `tests/test_board_install.py`.
- **Verification**:
  - `python3 -m unittest tests/test_board.py tests/test_board_install.py`
  - `bash tests/test_help_is_complete.sh && bash tests/test_tutorial_covers_features.sh`
  - Real CLI smoke run in an isolated `HOME` (`copy` and `symlink` modes) exercising `CLAUDE_CODE_SESSION_ID`, `CODEX_THREAD_ID`, and explicit `--runtime opencode|agy|muse` posts, claim conflict + `--force`, handoff, `hold`, `veto`, `lift`, `question`/`reply`, `0700`/`0600` modes, append-only trigger rejection, read-only zero-file check, `ai-tutorial.sh board` shown when installed and omitted when absent, and `uninstall.sh` state preservation.
  - Fresh reviewer milestone review (`APPROVED`) before starting M2a.
- **Rollback**: Remove `shared/board/`, `shared/scripts/board_cli.py`, `tests/test_board*.py`; revert `install.sh`, `uninstall.sh`, `shared/tutorial.md`, `shared/scripts/ai-tutorial.sh`, and `tests/test_tutorial_covers_features.sh`.

## M2a — Layer 2a: Supervision schema-3 store, authority, and backward compatibility

- **Dependencies**: M1 complete and milestone-reviewed (`APPROVED`). All testing MUST use disposable `--state-dir` roots so reverting M2a leaves no incompatible schema-3 production roots behind.
- **Ownership**:
  - `shared/supervision/store.py`:
    - Bump `SCHEMA_VERSION = 3`, record `self.schema_version = version`, change legacy check to `elif version < 2: self.legacy = True`, and return `self.schema_version` in `status()['schema_version']`.
    - Create `binding_participants` in `_schema()` (schema 3 only); guard all `binding_participants` reads/writes on `self.schema_version >= 3`.
    - Add `binding_runtime_for(binding, session_id)` falling back to `binding['runtime']` on schema-2 roots.
    - Extend `bind()` to accept `target_runtimes` / `targets` across `claude` and `codex`, refusing cross-runtime bindings on schema-2 roots with a new `--state-dir` diagnostic.
    - Extend `_task_payload()` with `operator_channel` (`{"kind": "session", "runtime": ..., "session_id": ...}` or `{"kind": "dashboard"}`, permitting `operator_session_id = None` for `dashboard`, refusing cross-runtime/dashboard on schema-2), optional `board_project`, and mixed-runtime spend enforcement (`tokens` allowed; `allowance_percent` and flat `currency` refused).
    - Update `update_task()` `allowed` set to include `'operator_channel'` and `'board_project'`.
    - Add `record_dashboard_message(task_id, body, park_id=None, actor='dashboard')` supporting `task_id=None` (mandate recording before `task-create`) and parked `task_id` reactivation (`origin='operator'`, `rule='dashboard'`, `session_id='dashboard'`).
    - Update `measured()` for `operator_session_id is None`.
  - `shared/supervision/ledger.py`: add `'board'` to `KINDS`.
  - Add `tests/test_supervision_schema3.py` (tests-only verification of schema-1 `legacy=True`, schema-2 `schema_version==2` active single-runtime + cross-runtime/dashboard refusal, schema-3 `binding_participants`, mixed-runtime spend refusal/allowance, `update_task`, `record_dashboard_message` with `task_id=None` and parked `task_id`).
- **Verification**:
  - `python3 -m unittest discover -s tests -p 'test_supervision_*.py'` (including `test_supervision_schema3.py`, `test_supervision_contract.py`, `test_supervision_store.py`).
  - Fresh reviewer milestone review (`APPROVED`) before starting M2b.
- **Rollback**: Revert `shared/supervision/store.py` and `shared/supervision/ledger.py`; remove `tests/test_supervision_schema3.py`. (Note: any schema-3 roots created during testing in disposable `--state-dir` paths are refused by v2 helpers under `version > SCHEMA_VERSION` and discarded.)

## M2b — Layer 2b: Cross-runtime dispatch, board veto gate, and Claude↔Codex trial

- **Dependencies**: M2a complete and milestone-reviewed (`APPROVED`). Existing `shared/supervision/` module set preserved (`uninstall.sh:134`).
- **Ownership**:
  - `shared/supervision/observe.py`: add `task_participants()`, filter `None` in `task_sessions()`, dispatch per-session runtime transport while remaining backward-compatible with existing 1-arg `transport_for(binding)` test lambdas.
  - `shared/supervision/scheduler.py`: dispatch `_observe()`, `_interrupt()`, `_question()` (`dashboard:` park marker vs cross-runtime operator send), and `review.deliver()` per participant runtime; check `getattr(transport, 'supports_interrupt', True)` in `_interrupt()`.
  - `shared/supervision/control.py`: enforce active board `veto` check in `admit()` (using read-only `BoardStore` from `shared/board/store.py` or `$KIT_GLOBAL/board_store/store.py`; absent DB → no veto; existing unreadable/locked DB → fail-closed `StoreError`), and dispatch `intervene`, `session_read`, and `notice` via target/participant runtime transport.
  - `shared/supervision/cron.py`: resolve and include `--codex-path` and/or `--claude-path` (plus `CLAUDE_CONFIG_DIR`) across all participant runtimes in `activate()` (preserving 1-arg `transport` callers) while preserving `_owned_state()` and `deactivate-owned`.
  - `shared/supervision/cli.py`: runtime-aware `transport_for(binding, runtime=None)` across `create_task`, `registry_scan`, `activate`, `intervene`, `session_read`, `notice`, skipping `transport.metadata()` when `operator_channel` is `dashboard`.
  - Add `tests/test_supervision_cross_runtime.py`.
- **Verification**:
  - `python3 -m unittest discover -s tests -p 'test_supervision_*.py'` (all existing + schema3 + cross-runtime tests).
  - `tests/test_supervision_cross_runtime.py` covers: Claude↔Codex dual-fixture lifecycle (both directions), dual-runtime cron `activate`/`deactivate-owned`, `supports_interrupt = False` fixture, board `VETO` cases (absent board DB passes, active veto refuses `intervene`, lifted veto passes, corrupt/unreadable board DB refuses fail-closed), and dashboard `operator_channel` park/reply/reactivate.
  - Bounded real-client Claude Code ↔ Codex observation/wake probe on this machine in a disposable temp state directory (without touching user cron or unrelated sessions).
  - Fresh reviewer milestone review (`APPROVED`) before starting M3a.
- **Rollback**: Revert M2b edits in `observe.py`, `scheduler.py`, `control.py`, `cron.py`, `cli.py`; remove `tests/test_supervision_cross_runtime.py`.

## M3a — Layer 3a: Dashboard read-only readers, HTTP security shell, board UI/API, and installer

- **Dependencies**: M1 and M2b complete and milestone-reviewed (`APPROVED`).
- **Ownership**:
  - Create `shared/dashboard/__init__.py`, `shared/dashboard/readers.py` (strictly `mode=ro` SQLite URI readers across `recall` projects, `board.sqlite3`, and discovered supervision roots via default dir, sibling `*/state.sqlite3`, `ledger.sqlite3`, and `--supervision-state-dir`, creating zero files/dirs), `shared/dashboard/server.py` (stdlib `ThreadingHTTPServer` bound strictly to `127.0.0.1`, ephemeral 256-bit RAM-only token printed once to stdout, `Host` / `Origin` / `Sec-Fetch-Site` / `HttpOnly; SameSite=Strict` cookie + `X-PA2S-CSRF` or `Bearer` auth, rejecting `?token=` query strings, CSP + `nosniff` + `no-referrer` + `no-store`, `/api/overview`, `/api/projects`, `/api/board`, `/api/board/entries`, `/api/supervision`), and `shared/dashboard/static/{index.html,app.js,style.css}` (zero `innerHTML`, strict `textContent` DOM construction, truthful `agy`/`muse` no-`recall`-reader labeling).
  - Create `shared/scripts/dashboard_cli.py` (`start`, `status`, `stop`, single-instance PID + `/proc/<pid>/stat` lock in `~/.local/state/mrcall-ai-kit/dashboard/server.json` without token).
  - Update `install.sh`, `uninstall.sh` (runs `dashboard stop --if-running` on owned helper before removal, preserves user state), `shared/tutorial.md` (`proof: kit:dashboard`), `shared/scripts/ai-tutorial.sh`, and `tests/test_tutorial_covers_features.sh`.
  - Add `tests/test_dashboard.py` and `tests/test_dashboard_install.py`.
- **Verification**:
  - `python3 -m unittest tests/test_dashboard.py tests/test_dashboard_install.py` (zero-file creation on `GET`, `403`/`401`/`400` negative security checks, XSS escaping + zero `innerHTML` static check, single-instance `start`/`status`/`stop`, `server.json` token-free check, `uninstall.sh` stops running server cleanly).
  - `bash tests/test_help_is_complete.sh && bash tests/test_tutorial_covers_features.sh && bash tests/test_get_install.sh`.
  - Fresh reviewer milestone review (`APPROVED`) before starting M3b.
- **Rollback**: Remove `shared/dashboard/`, `shared/scripts/dashboard_cli.py`, `tests/test_dashboard*.py`; revert M3a installer/tutorial/uninstaller edits.

## M3b — Layer 3b: Dashboard supervision park-reply, live-session launcher, and real HTTP smoke check

- **Dependencies**: M3a complete and milestone-reviewed (`APPROVED`).
- **Ownership**:
  - Extend `shared/dashboard/server.py` and `shared/dashboard/static/{index.html,app.js}` with:
    - `POST /api/supervision/parks/<park_id>/reply` (calls `Store(state_dir).record_dashboard_message(...)` to record `op-...` registry entry and reactivate parked task).
    - `POST /api/supervision/launch` (invokes `$KIT_GLOBAL/supervision/runtime.py run` or repo `cli.py`, verifies live Claude/Codex root sessions via `metadata`, records dashboard operator mandate in registry first, binds/activates sessions and creates schema-3 task with `operator_channel={'kind': 'dashboard'}` or session channel; never spawns client binaries or daemons).
    - UI panels for Supervision Parks (distinct from Board Questions) and Cross-Runtime Launcher.
  - Extend `tests/test_dashboard.py` with end-to-end tests for park reply + reactivation, live-session launcher (including refusal of non-live/subagent IDs and missing supervision feature), and unauthenticated/CSRF rejection on these mutating routes.
- **Verification**:
  - `python3 -m unittest tests/test_dashboard.py tests/test_dashboard_install.py`
  - Real HTTP smoke test (`start` → login → `GET /api/overview` → `POST /api/board/entries` → `stop`) against the installed `dashboard` CLI in an isolated `HOME` via `curl` / Python HTTP client.
  - Fresh reviewer milestone review (`APPROVED`) before starting M4.
- **Rollback**: Revert M3b edits to `shared/dashboard/`, `tests/test_dashboard.py`.

## M4 — Documentation closure, `doc-critic`, final review, and baseline advancement

- **Dependencies**: M1–M3b implemented, verified, and milestone-reviewed (`APPROVED`).
- **Ownership**:
  - Create `docs/board-and-dashboard.md` (durable contract for Layer 1 board and Layer 3 dashboard, security containment, CLI usage, installer features, measured support and limits).
  - Update `docs/supervision.md`, `shared/supervision/COMMANDS.md`, `docs/platforms.md`, `docs/README.md`, `AGENTS.md` (keeping `AGENTS.md` <= 200 lines), `docs/active-context.md` (archiving displaced prose verbatim to `docs/active-context-archive.md` if needed), and `CHANGELOG.md` (`## Unreleased`).
  - Run full verification suites and `python3 shared/scripts/doc-check.py --repo .`.
  - Execute `doc-end` workflow: lead reconciliation, mechanical gate, explicit `doc-critic` invocation (resolve via `skill-path.py`) over all affected docs and `docs/active-context.md` shape, separate fresh final review (`APPROVED`) through the final-user path, `doc-check.py --completion check` and `--completion finalize`, commit reconciled docs/code by explicit path (never touching `2026-12-16-unified-role-model-selection.md`), and cut release if `CHANGELOG.md` `## Unreleased` is non-empty and release prerequisites pass.
- **Verification**:
  - `python3 -m unittest tests/test_board.py tests/test_board_install.py tests/test_dashboard.py tests/test_dashboard_install.py tests/test_supervision_schema3.py tests/test_supervision_cross_runtime.py`
  - `python3 -m unittest discover -s tests -p 'test_supervision_*.py'`
  - `python3 -m unittest discover -s tests -p 'test_memory_*.py'`
  - `bash tests/test_help_is_complete.sh && bash tests/test_tutorial_covers_features.sh && bash tests/test_get_install.sh`
  - `python3 shared/scripts/doc-check.py --repo .`
  - Explicit `doc-critic` clean (zero `STALE`), separate fresh final review `APPROVED`, `doc-check.py --completion finalize` pass.
- **Rollback**: Revert documentation/code commits on `main` prior to release push.
