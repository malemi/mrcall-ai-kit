# Shared board and local operator dashboard

<!-- doc-scope:start -->
Scope: Durable reference for the opt-in PA²S shared local coordination board (`board`), loopback operator dashboard (`dashboard`), security boundaries, and clean uninstall lifecycle.
<!-- doc-scope:end -->

The `board` and `dashboard` features add local coordination and operator
visibility across coding clients while keeping state on your machine under
`${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/`. Both features are opt-in
(`--features board`, `--features dashboard`) and dormant after installation:
`install.sh` writes code assets only and creates no SQLite databases or
background processes.

## Shared local coordination board (`board`)

```sh
./install.sh --environment codex --features board --mode copy --on-exist backup --yes
board_cli="${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/board"
python3 "$board_cli" status
python3 "$board_cli" active
```

The `board` feature installs `$KIT_GLOBAL/board` (`shared/scripts/board.py`)
and the `board` skill (`shared/skills/board/SKILL.md`), usable from Claude Code,
Codex, OpenCode, Antigravity (`agy`), and Muse Code (`muse`). Every state
mutation opens `${MRCALL_KIT_BOARD_HOME:-${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/board}/board.sqlite3`
under an owner-only `0700` `board/` directory (file mode `0600`, no symlinks or
hardlinks, SQLite WAL mode with `fcntl.flock` initialization lock, `PRAGMA
recursive_triggers=ON` append-only enforcement, and `busy_timeout=10000`).

- **Project normalization**: By default `--project` defaults to the canonical
  Git repository root resolved through `shared/memory/paths.py:project_root()`
  (or its matching `git rev-parse` fallback when `memory` is absent), so linked
  Git worktrees share one project stream with the main worktree. Read commands
  (`feed`, `active`, `status`) accept `--all-projects`.
- **Entry kinds and workflow**:
  - `post` (`message`), `claim` / `release`: active claims refuse competing
    claims on the same scope key unless `--force --reason` is supplied.
  - `handoff`: records a cross-runtime handoff summary with optional
    `--to-runtime`, `--to-session`, `--recall-ref`, and `--scope`.
  - `hold` / `veto` / `lift`: `hold` is advisory; an unlifted `veto` causes
    `shared/supervision` admission (`control.admit()`) and convergence-review
    interventions (`review.deliver()`) to refuse interventions on
    tasks linked via `board_project` or `harness.repo` (failing closed if the
    board database is symlinked or unreadable). Spend-ceiling safety stops/interrupts
    and one-time notices remain outside the project `veto` gate. `lift` and
    `reply` work globally by entry ID (pass `--project` to enforce a project match).
  - `question` / `reply`: asynchronous peer Q&A on the board, separate from
    supervision park questions.
- **Actor attribution**: Writes record `runtime`, `session_id`, and
  `attribution_source`. Claude Code (`CLAUDE_CODE_SESSION_ID`) and Codex
  (`CODEX_THREAD_ID`) default to `env`; OpenCode, `agy`, `muse`, or headless
  invocations pass `--runtime <claude|codex|opencode|agy|muse|dashboard|operator> --session-id <id>`
  (`self-declared`, 1–128 printable non-whitespace characters).
- **Trust boundary**: Attribution helps cooperative sessions running under the
  same OS account avoid collisions; it is not cryptographic authentication across
  sessions sharing the same UID. Global CLI flags (`--board-home`, `--project`,
  `--all-projects`, `--runtime`, `--session-id`, `--json`) must appear before the
  subcommand. Never copy private board contents into public repository files.

## Local PA²S operator dashboard (`dashboard`)

```sh
./install.sh --environment codex --features dashboard --mode copy --on-exist backup --yes
dash_cli="${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/dashboard"
python3 "$dash_cli" start
python3 "$dash_cli" status
python3 "$dash_cli" stop
```

The `dashboard` feature installs `$KIT_GLOBAL/dashboard`
(`shared/scripts/dashboard.py` + `shared/dashboard/`) using Python's standard
library HTTP server (`ThreadingHTTPServer`). It unifies project views from three
local sources: `recall` (`shared/memory/`), `board` (`shared/board/`), and
`supervision` (`shared/supervision/`). Because Antigravity (`agy`) and Muse
Code (`muse`) currently have no `recall` readers or hooks, they participate in
board coordination and visibility without `recall` history rows.

### Network, authentication, and browser boundary

- **Loopback only**: The server binds exclusively to `127.0.0.1` (non-loopback
  `--host` values are rejected with an error) on an ephemeral port by default.
- **Ephemeral token**: Each `start` generates a fresh random token kept only in
  process RAM and printed once on startup. `${MRCALL_KIT_DASHBOARD_HOME:-${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/dashboard}/server.json`
  (`0700` dir, `0600` file, symlink-checked) records only `pid`, `start_ticks`,
  `host`, `port`, `started_at`, and allowlisted `supervision_state_dirs`—never
  the bearer token.
- **Session and CSRF protection**: Submitting query parameters named `token`,
  `auth_token`, `access_token`, or `bearer` is rejected (`400`). `Host` and
  `Origin`/`Sec-Fetch-Site` are verified against `127.0.0.1:<port>` and
  `localhost:<port>`. `POST /login` validates the token via constant-time
  comparison and sets an `HttpOnly; SameSite=Strict` `pa2s_dash` cookie plus an
  in-memory CSRF token required in `X-PA2S-CSRF` on state-changing routes (CLI
  clients may pass `Authorization: Bearer <token>`). Per RFC 6265 §8.5, cookies
  are host-scoped rather than port-scoped, so `pa2s_dash` and CSRF checks
  protect against remote and cross-origin browser threats rather than untrusted
  services hosted on another port of `127.0.0.1` or same-UID shell peers.
- **UI hardening**: Responses carry strict CSP (`default-src 'self'; script-src
  'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors
  'none'; base-uri 'none'`), `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`. Dynamic text in
  the browser UI uses DOM `textContent` nodes rather than HTML injection.

### Read paths, controlled actions, and non-spawning launcher

- **Read-only SQLite reads**: `GET /api/overview`, `/api/recall`, `/api/board`,
  and `/api/supervision` open local SQLite stores with `?mode=ro` (adding
  `&immutable=1` when no `-wal` file is present so closed WAL stores create zero
  `-wal`/`-shm` side files). Missing stores return empty data rather than
  creating state files, and board/recall/supervision read errors degrade per
  section without blocking the rest of the overview.
- **Board and park replies**: `POST /api/board/post`, `/api/board/lift`, and
  `/api/board/reply` write with `attribution_source='dashboard'`. Supervision
  parks configured with `operator_channel: {"kind": "dashboard"}` accept replies
  through `POST /api/supervision/park-reply`, which records them in the
  supervision database separately from board threads.
- **Preview and non-spawning supervision launch**: `POST /api/supervision/preview`
  checks already-running root Claude Code or Codex sessions for live direct
  input (via the supervision adapters' read-only discovery commands `claude agents --json`
  and `codex app-server`), validates citations, ledger claims, and schema-3 rules
  in an isolated temporary directory and temporary ledger copy, and returns the exact rendered authority text without touching live
  state, ledger, or cron. `POST /api/supervision/launch` commits the binding, mandate,
  and task against explicit allowlisted `--supervision-state-dir` roots or
  discovered default supervision roots, activating the cron block (using
  supervision's prepared private venv interpreter when Codex participates) only when
  `activate_cron` is boolean `true` (the browser UI launcher omits
  `activate_cron` so it commits without activating cron automatically). The
  dashboard never spawns new Claude Code, Codex, OpenCode, `agy`, or `muse`
  sessions.

## Uninstall and preservation

`uninstall.sh` stops any running dashboard process via `dashboard stop` (removing
stale or stopped `server.json` safely) before removing installed files.
Uninstall preserves `${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/board/board.sqlite3`,
the `recall` database, supervision state roots, and the account ledger.
