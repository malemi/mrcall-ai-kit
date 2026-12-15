# PA²S one-line curl installer and showcase redesign

## Intent

Give developers one transparent `curl -fsSL ... | sh` bootstrapper (`get.sh`)
for PA²S (Persistent Agents Across Sessions) and redesign the repository front
door (`README.md`, `docs/pa2s.md`, `docs/platforms.md`, and SVG visuals) so a
first-time visitor understands the value in seconds and starts using handoffs
inside their agent without memorizing internal CLI commands.

## Scope and approach

- **Bootstrapper (`get.sh`)**: strict POSIX `sh` script that checks runtime
  prerequisites, detects installed clients, prompts over `/dev/tty` when piped
  interactively (unless `--yes` is given), downloads and extracts the selected
  release/ref archive, invokes `install.sh` with `--mode copy --on-exist backup
  --yes`, and verifies the installation without requiring the current directory
  to be a Git repository.
- **Multi-client `install.sh` and `uninstall.sh` continuity**: extend
  `install.sh --environment` to accept comma-separated combinations of
  `claude`, `codex`, `opencode` (keeping `both`, `all`, and `install.sh`'s
  dormant-by-default `memory` contract unchanged, and updating `install.sh
  --help` so `tests/test_help_is_complete.sh` passes). Keep standalone
  `uninstall.sh` working on copy-mode installs via its manifest.
- **Memory activation clarity**: state clearly what works immediately after
  install without hooks vs. what `recall on` adds:
  - `ai-new` / `ai-resume` (slash commands on Claude Code and OpenCode, skills
    on Codex; verified with a real model on Claude Code and Codex, installed and
    unverified with a real model on OpenCode) and on-demand `recall` (skill on
    Claude Code/Codex, command on OpenCode) import supported stores on demand
    without active hooks.
  - `recall on` adds turn-end recording (marking new messages `open`),
    after-compaction restoration, and automatic context-growth checkpoint
    requests (Claude Code 100k default; Codex opt-in).
  - When the operator enables memory in `get.sh` (interactive default `Y`, or
    explicit `--activate-memory`), `get.sh` passes the selected clients
    explicitly to `recall on` (including `codex` by name, respecting
    `NAMED_ONLY`) and surfaces Codex's mandatory one-time `/hooks` trust step.
    With `--yes` alone (neither `--activate-memory` nor `--no-activate-memory`),
    hooks remain dormant to match `install.sh`.
- **Showcase and docs**: create pop-editorial SVG visuals under `docs/assets/`,
  rewrite `README.md` (concise, visual-first, under 400 lines) and
  `docs/pa2s.md` (agent-native workflow tour without internal CLI command
  walls), create `docs/platforms.md` as the durable platform register, update
  `docs/README.md` routing (without duplicating `AGENTS.md` inventory), update
  `AGENTS.md` layout and `CHANGELOG.md`.

## Constraints

- Cover Claude Code, Codex, OpenCode, Antigravity (`agy`), and Muse Code (`muse`)
  truthfully (`agy` and `muse` limited to shared skill discovery; no `recall`
  session reader). Never mention Gemini CLI.
- Never touch or interfere with other worktrees (`agy-client`,
  `shared-skill-workflows`, etc.).
- Never claim client parity, automatic sharing of private local session memory
  across collaborators, or cross-runtime supervision. Keep supervision marked
  experimental and same-runtime per binding.
- All durable artifacts in English; chat responses in Italian.

## Acceptance criteria

- `sh -n get.sh` and `dash -n get.sh` pass; new `tests/test_get_install.sh`
  covers piped non-interactive defaults, explicit client/memory flags,
  `/dev/tty` interactive prompts, pre-configured homes with foreign hooks,
  `--dry-run`, `install.sh` multi-client `--environment`, and `uninstall.sh`.
- Full shell (`tests/test_*.sh`) and Python (`pytest`) suites plus
  `doc-check.py` and `doc-critic` pass cleanly.
- After pushing to `main`, live `curl -fsSL .../get.sh | sh` (against the
  pushed `main` ref) installs and passes verification in a clean temporary
  `HOME`, `curl -fsSI` returns 200 for the new SVGs, and `curl -fsSL
  .../uninstall.sh | bash` cleanly removes the install.

## Assumptions

- Target machines provide POSIX `sh`, `bash`, `python3`, `tar`, `git`, and
  `curl` (or `wget`).
- Because `get.sh` and comma-separated `--environment` do not exist in `v9.14.0`,
  `README.md` and `get.sh` default to `main` (overridable via `--ref` /
  `PA2S_REF`) and live `raw.githubusercontent.com` verification runs after
  pushing `main` (and before cutting `v9.15.0`).
