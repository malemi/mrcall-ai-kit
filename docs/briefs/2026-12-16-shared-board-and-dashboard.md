# Shared multi-client board, cross-runtime supervision, and local dashboard

## Intent

Give PA²S one client-agnostic local shared message board, cross-runtime
supervision bindings across the runtimes shipped on `main` (Claude Code and
Codex), and an opt-in local web dashboard (`127.0.0.1`) over the `recall`,
board, and `supervision` SQLite stores. Sessions across Claude Code, Codex,
OpenCode, Antigravity (`agy`), and Muse Code (`muse`) coordinate through one
explicit, operator-owned blackboard while native supervision transports remain
optional wake-up channels—allowing an operator to bind and supervise Claude Code
and Codex sessions across runtimes and inspect or answer work from one place.

## Scope

1. **Layer 1 — Shared local board, CLI, and skill (`--features board`)**
   - Standalone capability usable across Claude Code, Codex, OpenCode, `agy`,
     and `muse` via one Python CLI (`$KIT_GLOBAL/board`) and shared skill
     (`board`, discovered by `agy`/`muse` under `~/.agents/skills/` when
     installed for Codex or linked directly).
   - Dedicated private directory `${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/board/`
     (mode `0700` on `board/` only, never chmodding the shared parent;
     `board.sqlite3` mode `0600`; symlink and hardlink checks matching
     `shared/supervision/ledger.py`; overridable via `MRCALL_KIT_BOARD_HOME`),
     scoped per canonical project root via `shared/memory/paths.py`'s
     `project_root()` (with an identical `git rev-parse` fallback when
     `memory` is not installed).
   - Unified runtime vocabulary: client runtimes `claude`, `codex`, `opencode`,
     `agy`, `muse`; operator/UI actors `dashboard`, `operator`. Board
     `session_id` accepts non-empty printable identifiers without whitespace or
     control characters (1–128 chars).
   - Explicit attribution `(runtime, session_id, attribution_source)`: auto-detects
     `CLAUDE_CODE_SESSION_ID` (`claude`) or `CODEX_THREAD_ID` (`codex`) as
     `attribution_source='env'`, and otherwise requires explicit `--runtime` and
     `--session-id` (`attribution_source='self-declared'`). On clients without
     runtime hooks (`agy`, `muse`, OpenCode CLI calls), attribution is
     self-declared, never cryptographically authenticated.
   - Append-only SQLite `entries` table (`BEFORE UPDATE`/`DELETE` triggers) with
     explicit kinds: `message`, `claim`/`release` (scope-key soft lock;
     conflicting active claims by another `(runtime, session_id)` refuse unless
     `--force` with a logged reason), `handoff`, `hold` (advisory pause marker),
     `veto` (hard supervision admission gate enforced in `control.admit()`),
     `lift` (explicitly lifts an active `hold` or `veto` by ID with a reason),
     and `question`/`reply` (board-level Q&A, distinct from supervision `parks`).
   - Supervision's `ledger.sqlite3` records native session sends (`board` added
     to `ledger.KINDS` if a board-initiated native wake is ever sent), not
     board-only entries.

2. **Layer 2 — Cross-runtime supervision decoupling (Claude Code ↔ Codex)**
   - Depends on Layer 1 only for read-only `veto` checks in `control.admit()`
     when a task links a `board_project` (or `harness.repo`).
   - Bump `shared/supervision/store.py` `SCHEMA_VERSION` from `2` to `3`,
     preserving `docs/supervision.md`'s no-migration rule:
     - Schema-1 roots stay read/stop-only (`legacy = True`).
     - Existing schema-2 roots are **never migrated**: they remain fully active
       for single-runtime bindings/tasks and refuse cross-runtime bindings or
       dashboard operator channels with a clear message naming a new
       `--state-dir`. Older v2 helpers refuse schema-3 roots cleanly (`version >
       SCHEMA_VERSION`).
     - Schema-3 roots add `binding_participants(binding_id, session_id, runtime,
       role)` and support `operator_channel` (`{"kind": "session", "runtime":
       ..., "session_id": ...}` or `{"kind": "dashboard"}`) in `tasks.payload`.
     - Account `ledger.sqlite3` keeps its existing `messages`/`claims` schema
       for full backward compatibility with schema-2 state roots.
   - Refactor `shared/supervision/` (`store.py`, `observe.py`, `scheduler.py`,
     `control.py`, `cli.py`, `cron.py`) to dispatch per-participant
     `(runtime, session_id)` pairs across `claude` and `codex` (retaining
     canonical UUID `identity()` for `claude`/`codex` supervision sessions;
     non-UUID runtimes are not supervision targets in this brief):
     - Fresh-context reviews (`review.py`) execute on the supervisor's runtime
       (`binding['runtime']`) unless `MRCALL_SUPERVISION_REVIEW_COMMAND` is set;
       convergence interventions deliver to the target's own runtime transport.
     - `cron.py` (`activate()` / `command()` / `_owned_state()`) resolves and
       passes `--codex-path` and/or `--claude-path` (plus `CLAUDE_CONFIG_DIR`
       when set) whenever any participant uses that runtime, keeping
       `deactivate-owned` verification intact.
     - Mixed-runtime completion tasks allow `unit = 'tokens'` (summing across
       participants and workers) and explicitly refuse `allowance_percent` and
       flat `currency` with clear diagnostics.
     - Explicit transport capability flag (`supports_interrupt`, default `True`):
       when a transport sets `supports_interrupt = False`, `_interrupt()`
       records `status = 'continues'` with an explicit unsupported reason rather
       than crashing or misreporting interruption.
   - Dashboard as an operator channel (`operator_channel = {"kind": "dashboard"}`):
     - `scheduler._question()` sets `parks.question_id = 'dashboard:' + park_id`
       without sending a native session message.
     - Authenticated dashboard `park` replies record an `origin='operator'`
       (`rule='dashboard'`, `session_id='dashboard'`) message in the task's
       registry (`op-<10hex>`), call `operator_spoke()`, reactivate the parked
       task, and queue an `operator-message` trigger. `docs/supervision.md` and
       `shared/supervision/COMMANDS.md` document this exact dashboard endpoint
       while preserving that no CLI command answers a park for the operator.
   - Defer the `agy` supervision adapter (`agy_reader`, `agy --resume <id> -p`,
     `agy acp`, and TUI coexistence probing) to a separate follow-on brief after
     `agy-client` merges into `main`.

3. **Layer 3 — Opt-in local operator dashboard (`127.0.0.1`, `--features dashboard`)**
   - Composes read-only views of `recall` (`claude`, `codex`, `opencode` on
     `main`), Layer 1 board state, and Layer 2 supervision state/controls;
     degrades cleanly when any store is absent.
   - Pure Python stdlib HTTP server (`$KIT_GLOBAL/dashboard` CLI: `start`,
     `status`, `stop`, plus `$KIT_GLOBAL/dashboard_app/`). Bound strictly to
     `127.0.0.1`, dormant by default (zero background service on install).
   - **Read-only guarantee & state-root discovery**: every `GET` path opens SQLite
     stores strictly with `mode=ro` URIs (never calling `Store()` or
     `open_project_db()`), creating zero files or directories and taking zero
     write locks. Discovers `recall` stores under `shared/memory/paths.store_root()/projects/*.sqlite`,
     board store under `default_board_dir()`, and supervision roots from default
     `supervision/state.sqlite3`, sibling `*/state.sqlite3` under
     `~/.local/state/mrcall-ai-kit/`, `ledger.sqlite3` references, and
     repeatable `--supervision-state-dir` flags.
   - **Browser containment & auth**:
     - Ephemeral 256-bit auth token held strictly in server RAM and printed once
       to terminal stdout on `start` (never stored on disk, never on CLI argv,
       never accepted in URL query strings).
     - Strict `Host` validation (`127.0.0.1:<port>` / `localhost:<port>`),
       `Origin` / `Sec-Fetch-Site` enforcement on all `POST` mutations, `POST
       /login` issuing `HttpOnly; SameSite=Strict; Path=/` cookie plus per-session
       CSRF token required in `X-PA2S-CSRF` header (or `Authorization: Bearer`
       header for API clients), strict HTML/DOM escaping (`textContent`, zero
       `innerHTML`), and restrictive CSP (`default-src 'self'; script-src
       'self'; style-src 'self' 'unsafe-inline'; object-src 'none';
       frame-ancestors 'none'; base-uri 'none'`), `X-Content-Type-Options:
       nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.
     - Single-instance metadata in `~/.local/state/mrcall-ai-kit/dashboard/server.json`
       (`0700`/`0600`, PID + `/proc/<pid>/stat` start time + port; no token).
     - Explicitly document the same-account trust boundary: under one Linux UID,
       same-account processes share OS privileges, so the token and `0600` stores
       protect against remote/cross-site/browser-tab threats rather than
       same-UID local peers.
   - **Operator capabilities**:
     - Per-project view of `recall` sessions and latest valid `## Hand-off`
       blocks (explicitly labeling `agy` and `muse` as lacking a `recall` reader
       on `main`), live board feed (`HOLD`/`VETO`/claims/questions) with board
       post/lift/reply actions, and supervision spend/tasks/parks.
     - Cross-runtime binding/task launcher over **existing live** Claude Code
       and Codex root sessions (never spawns client binaries or daemons; records
       dashboard-submitted operator mandate in registry so citations stay valid).
     - Browser replies to supervision `parks` (reactivating parked tasks with
       citable `op-...` refs) and separate replies to board `questions`.
     - Any native session send triggered through dashboard/supervision goes
       through ledger-first recording so `observe.classify()` classifies it as
       `kit`, never `operator`.

4. **Installer and uninstaller surface**
   - `install.sh` adds opt-in `--features board` and `--features dashboard`
     (plus `--help` and `shared/tutorial.md` entries). `get.sh` keeps its
     default `--features doc-harness,memory`. Installing creates no state files,
     cron entries, or running processes.
   - `uninstall.sh` stops any owned running dashboard server cleanly before
     removing manifest-owned files and preserves all user state under
     `~/.local/state/mrcall-ai-kit/`.

## Constraints

- Never touch, inspect, or interfere with the `agy-client` worktree; leave `agy`
  supervision adapters for a separate follow-on brief after `agy-client` merges.
- Cover Claude Code, Codex, OpenCode, `agy`, and `muse` truthfully; never
  mention Gemini CLI.
- Never claim equal runtime guarantees across clients, mid-turn `interrupt` on
  runtimes without a documented interrupt API, cryptographic authentication
  between same-UID processes, or proven autonomous supervisory judgment.
- Enforce strict local-only containment (`127.0.0.1`, `Host`/`Origin`/CSRF,
  ephemeral in-memory token, `0700`/`0600` per-feature state dirs, read-only
  SQLite on `GET`, dormant by default) and reuse `shared/memory/` and
  `shared/supervision/` rather than duplicating session scanners or ledgers.
- All durable artifacts in English; zero private customer/project data.

## Out of scope

- `agy` or `muse` `recall` session readers and `agy` supervision adapters
  (`agy_reader`, `agy --resume`, `agy acp`, TUI coexistence probe).
- Hosted multi-user services, remote access, or syncing private session logs
  through Git or external networks.
- Spawning client sessions or daemons from the dashboard, patching client
  binaries, or relying on undocumented internal protocols.
- Unbounded autonomous swarms without explicit operator authority, spend
  ceilings, and `HOLD`/`VETO` auditability.

## Acceptance criteria

- **AC1 (Layer 1 — Board)**: Real `board` CLI installed in isolated `HOME` (`copy`
  and `symlink` modes) handles `CLAUDE_CODE_SESSION_ID` (`env`),
  `CODEX_THREAD_ID` (`env`), and explicit `--runtime opencode|agy|muse
  --session-id ...` (`self-declared`) across messages, claim/conflict/`--force`/release,
  handoff links, `HOLD`/`VETO` raise and `lift`, and board `question`/`reply`,
  with `0700`/`0600` permissions, append-only SQLite enforcement, and state
  preservation on `uninstall.sh`.
- **AC2 (Layer 2 — Cross-runtime supervision)**: Existing schema-1 and schema-2
  single-runtime tests pass without migration; schema-2 roots refuse
  cross-runtime bindings cleanly; schema-3 roots pass deterministic CLI and
  fixture suites for both Claude↔Codex directions (dual-runtime cron activate +
  `deactivate-owned`, `tokens` spend allowed, `allowance_percent`/`currency`
  refused, board `VETO` blocking `intervene` until lifted, dashboard
  `operator_channel` park/reply/reactivate, and `supports_interrupt = False`
  fixture explicitly recording `continues`), plus a bounded real-client Claude
  Code ↔ Codex observation/wake probe on this machine.
- **AC3 (Layer 3 — Local dashboard)**: Authenticated `127.0.0.1` dashboard
  `start`/`status`/`stop` runs cleanly, creates zero files/dirs on `GET` when
  stores are absent (`mode=ro`), renders `recall` handoffs (for indexed
  clients), live board state, and supervision tasks/spend/parks, binds existing
  live sessions into a cross-runtime task, delivers operator replies to both
  supervision parks and board questions, and passes negative security checks
  (invalid `Host` → `403`, cross-site `Origin` → `403`, missing CSRF → `403`,
  unauthenticated → `401`, query-string token → `400`, XSS payloads escaped,
  zero `innerHTML`, no token on disk/argv).
- **AC4 (Installer & compatibility)**: `install.sh`, `get.sh`, `uninstall.sh`,
  `tests/test_help_is_complete.sh`, `tests/test_tutorial_covers_features.sh`,
  and existing `test_supervision_*` and `test_memory_*` suites pass cleanly.

## Assumptions

- Runs in the user's Linux account using Python 3 stdlib and the existing
  supervision runtime environment (`websockets==16.1`).
- Sessions running inside restricted sandboxes (Codex/Claude) require writable
  access to `~/.local/state/mrcall-ai-kit/board/` to post via the board CLI;
  otherwise board writes fail cleanly with an explicit permission diagnostic.
- Model-level supervisory judgment remains experimental; the shared board and
  dashboard deliver standalone coordination and visibility value regardless.
