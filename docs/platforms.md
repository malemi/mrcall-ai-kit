# Platform support register

<!-- doc-scope:start -->
Scope: Durable register of supported coding clients, installer targets, shared skill discovery, and verified capability boundaries.
<!-- doc-scope:end -->

PA²S ships from the `mrcall-ai-kit` repository. Different coding clients expose
different hooks, role formats, and session storage, so capabilities are tracked
per platform rather than assumed uniform.

## Client matrix

| Platform | How it installs | Session handoffs & `recall` | Project workflow & roles | Verified `ai-update-features` discovery |
|---|---|---|---|---|
| **Claude Code** | `get.sh --clients claude` (`~/.claude/{commands,skills,agents}`) | Commands `/ai-new`, `/ai-resume`; `recall` skill + hooks (`Stop`, `StopFailure`, `SessionStart`, `SessionEnd`, `PreCompact`). Real-model handoff verified. | Commands `/doc-create`, `/doc-start`, `/doc-end`; `doc-critic` skill; budget-rendered roles (`execute`, `verify`, `reviewer`, `debugger`); optional `/router`. | `2.1.323` lists the skill at initialization. |
| **Codex** | `get.sh --clients codex` (`~/.agents/skills`, `~/.codex/agents`) | Skills `$ai-new`, `$ai-resume`, `$recall`; hooks (`Stop`, `SessionStart`, `SessionEnd`) require one-time `/hooks` trust. Real-model handoff verified. | Skills `$doc-create`, `$doc-start`, `$doc-end`, `$doc-critic`; TOML roles inheriting session model (`execute`, `verify`, `plan`, `reviewer`, `debugger`). | `0.177.3` creates catalog and evidence file. |
| **OpenCode** | `get.sh --clients opencode` (`~/.config/opencode/{commands,skills,agents}`) | Commands `/ai-new`, `/ai-resume`, `/recall` and plugin (`mrcall-memory.ts`). Installed; **`/ai-new` and `/ai-resume` are unverified with a real model** (fixture-only). | Commands `/doc-create`, `/doc-start`, `/doc-end`; `doc-critic` skill; budget-rendered roles (`verify`, `debugger`; plus `orchestration` / `workers` features). | `2.5.0` lists the skill in session commands. |
| **Antigravity (`agy`)** | Discovers `~/.agents/skills` (shared skills via `get.sh --clients codex` or single-skill link) | No `recall` session reader or runtime hooks on `main`. | Shared skills in `~/.agents/skills` (`ai-update-features` verified; `doc-critic` and `test-prune` share the directory). | `1.5.30` lists the skill in session commands. |
| **Muse Code (`muse`)** | Discovers `~/.agents/skills` (shared skills via `get.sh --clients codex` or single-skill link) | No `recall` session reader or runtime hooks on `main`. | Shared skills in `~/.agents/skills` (`ai-update-features` verified; `doc-critic` and `test-prune` share the directory). | `1.4.28` reports user skill enabled via `muse skills inspect ai-update-features`. |

## Measured boundaries

- **No cross-client hook parity**: Claude Code supports pre-delivery stop
  hooks, mid-turn checkpoints (opt-in), and automatic growth checkpoints;
  Codex hooks are turn-boundary and require one-time `/hooks` trust; OpenCode
  uses a `setup` plugin (`mrcall-memory.ts`) and has no `PostToolUse` hook.
- **Persistent supervision**: experimental, Linux-only, and limited to
  **Claude Code** and **Codex** (`get.sh --features supervision` or
  `install.sh --features supervision`). Schema 3 supervision bindings support
  both **same-runtime** and **cross-runtime** combinations across Claude Code
  and Codex. See [supervision](supervision.md).
- **Shared local board and dashboard**: optional `--features board` installs
  the `$KIT_GLOBAL/board` CLI and shared `board` skill usable across **Claude
  Code**, **Codex**, **OpenCode**, **`agy`**, and **`muse`** (automatic env
  attribution for Claude Code and Codex; explicit `--runtime`/`--session-id`
  self-declared attribution for OpenCode, `agy`, and `muse`). Optional
  `--features dashboard` installs `$KIT_GLOBAL/dashboard` on `127.0.0.1` only.
  See [board and dashboard](board-and-dashboard.md).
- **Private machine record vs. shared repo**: `recall` indexes transcripts
  privately on your machine under `~/.local/state/mrcall-ai-kit/memory/`. A
  teammate who pulls your Git repository gets committed briefs, plans, and
  decisions under `docs/` and `AGENTS.md`, never your local session store.
- **Single-skill install for `agy` or Muse**: if you only want
  `ai-update-features` without configuring another client, symlink
  `shared/skills/ai-update-features` into `~/.agents/skills/ai-update-features`
  from a local checkout and start a fresh session (outside the installer's
  ownership manifest).

## Further details

- [Session memory and per-client measurements](memory.md)
- [Documentation harness contract](documentation-harness.md)
- [Measured runtime modes](harness-runtime-support.md)
- [Persistent supervision](supervision.md)
- [Shared board and local operator dashboard](board-and-dashboard.md)
