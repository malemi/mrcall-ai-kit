<div align="center">

<img src="docs/assets/pa2s-hero.svg" alt="PA²S — Persistent Agents Across Sessions: Your agent forgot. We didn't." width="100%" />

<p>
  <a href="#install"><img src="https://img.shields.io/badge/install-curl_%7C_sh-ed3426?style=for-the-badge" alt="Install with curl | sh" /></a>
  <a href="docs/platforms.md"><img src="https://img.shields.io/badge/Claude_Code-ready-153dee?style=for-the-badge" alt="Claude Code" /></a>
  <a href="docs/platforms.md"><img src="https://img.shields.io/badge/Codex-ready-131313?style=for-the-badge" alt="Codex" /></a>
  <a href="docs/platforms.md"><img src="https://img.shields.io/badge/OpenCode-ready-ffe142?style=for-the-badge" alt="OpenCode" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-131313?style=for-the-badge" alt="MIT License" /></a>
</p>

**[Install](#install)** · **[Try in 60s](#try-it-in-60-seconds)** · **[User Guide](docs/user-guide.md)** · **[Visual Tour](docs/pa2s.md)** · **[Platforms](docs/platforms.md)** · **[Docs](docs/README.md)**

</div>

---

## Install

Run one command in your terminal (no `sudo`, automatic backups of any replaced files):

```bash
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh
```

The installer detects **Claude Code**, **Codex**, and **OpenCode** on your machine,
copies workflows and session-memory commands/skills into your user config, and asks
if you also want automatic turn-end hooks.

- **Works out of the box:** `/ai-new` & `/ai-resume` (Claude Code, OpenCode¹), `$ai-new` & `$ai-resume` (Codex), and on-demand `recall` already work with zero background hooks.
- **Optional hooks (`recall on`):** records turns automatically, restores context after compaction, and triggers growth checkpoints in Claude Code. *(Codex users trust the hooks once in `/hooks`.)*

> PA²S ships from the `mrcall-ai-kit` repository; configuration files live under `~/.config/mrcall-ai-kit/`.

<details>
<summary><strong>Flags, non-interactive CI, Git checkout, and uninstall</strong></summary>

Pass flags after `sh -s --`:

```bash
# Non-interactive install for Claude Code and Codex with automatic hooks enabled
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | \
  sh -s -- --clients claude,codex --activate-memory --yes

# Preview without writing anything
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | \
  sh -s -- --dry-run
```

Useful flags: `--clients claude|codex|opencode|all`, `--features LIST`, `--activate-memory`, `--no-activate-memory`, `--ref TAG`, `--yes`, `--dry-run`. Passing `--yes` alone installs skills and keeps hooks dormant.

**From a local Git checkout:** run `./install.sh --help` (supports `--mode symlink` for development).

**Uninstall anytime:**

```bash
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/uninstall.sh | bash -s -- --yes
```

Pass `--dry-run` instead of `--yes` to preview what would be removed without deleting anything.

</details>

---

## Try it in 60 seconds

<div align="center">
  <img src="docs/assets/pa2s-flow.svg" alt="01 Save handoff with /ai-new or $ai-new, 02 Clear or switch context, 03 Resume from Next with /ai-resume or $ai-resume" width="100%" />
</div>

Open your coding agent inside any Git repository and give it one small decision:

```text
We chose CSV for the first export. Next, test commas in customer names.
Summarize the decision without editing files.
```

Now run a real handoff **inside the agent** — no session IDs to copy:

| Step | Claude Code | Codex | OpenCode¹ |
|---|---|---|---|
| **1. Save handoff** | `/ai-new` | `$ai-new` | `/ai-new` |
| **2. Fresh session** | `/clear` | `/new` | Start new session |
| **3. Resume from `Next`** | `/ai-resume` | `$ai-resume` | `/ai-resume` |

Your new session immediately recovers the CSV choice and picks up at testing commas.

**Switching clients?** Save with `$ai-new` in **Codex**, close Codex, open **Claude Code** in the same repository, and run `/ai-resume` (or the reverse). Both clients read from the same local per-project store on your machine, so work continues without copying session IDs.

Later, ask your agent in plain English — *"What did we decide about CSV exports?"* — and it searches your local history with `recall`. Ready to keep project briefs, plans, and reviews inside a repo? Run `/doc-create` (Claude Code / OpenCode) or `$doc-create` (Codex).

---

## Why PA²S

Two layers of memory keep work moving without mixing private chatter into Git:

| Private on your machine | Shared in your repository |
|---|---|
| Local session history, searches, and handoffs | Briefs, execution plans, and current snapshot |
| Resume yesterday’s session with `ai-resume` | Teammates get reviewed context on `git pull` |
| Indexed locally per project; never pushed | Same Markdown files work across tools and models |

What else ships with the kit:

- **Reviewed delivery (`doc-start` / `doc-end`)** — loads repository context at the start of work, gates substantial changes through a brief, independent review, execution plan, and final verification (`doc-critic`), and updates the docs baseline only after checks pass.
- **Dedicated roles (`execute`, `debugger`, `verify`, `reviewer`, `plan`)** — separate investigation, causal root-cause debugging, implementation, and adversarial review.
- **Extra workflows** — `ai-update-features` (customer feature catalogs from local Git history), `test-prune` (consolidate redundant tests safely), `/ai-budget` (Claude/OpenCode model budgets), `/router` (Claude Code opt-in router), `/orchestrator` (OpenCode's in-session engineering lead driving `execute`, `verify`, `debugger`, and `reviewer`), opt-in `board` and `dashboard` (shared local coordination board across all supported clients plus a loopback `127.0.0.1` operator dashboard), and experimental `supervisor` (an external cron watcher for running same-runtime or cross-runtime Claude Code and Codex sessions — not OpenCode).

---

## Platforms

| Platform | Install method | Handoffs & local recall | Project workflow & roles |
|---|---|---|---|
| **Claude Code** | `get.sh --clients claude` | `/ai-new`, `/ai-resume`, `recall`, hooks (real-model verified) | `/doc-create`, `/doc-start`, `/doc-end`, `doc-critic`, budget roles, `/router` |
| **Codex** | `get.sh --clients codex` | `$ai-new`, `$ai-resume`, `$recall`, hooks via `/hooks` trust (real-model handoff verified; auto-checkpoint opt-in) | `$doc-create`, `$doc-start`, `$doc-end`, `$doc-critic`, session-model TOML roles |
| **OpenCode** | `get.sh --clients opencode` | `/ai-new`, `/ai-resume`, `/recall`, plugin (`ai-new`/`ai-resume` unverified¹) | `/doc-create`, `/doc-start`, `/doc-end`, `doc-critic`, roles, `/orchestrator` |
| **Antigravity (`agy`)** | Discovers `~/.agents/skills` | — | Shared skills (`ai-update-features` verified; `doc-critic`, `test-prune` in `~/.agents/skills`) |
| **Muse Code (`muse`)** | Discovers `~/.agents/skills` | — | Shared skills (`ai-update-features` verified; `doc-critic`, `test-prune` in `~/.agents/skills`) |

See [`docs/platforms.md`](docs/platforms.md) for verified versions, exact directories, and capability boundaries.

¹ *OpenCode `/ai-new` and `/ai-resume` install and pass fixture tests, and are not yet verified with a real model.*

---

## Inside your agent

| Workflow | Invoke as | What it does |
|---|---|---|
| **Handoff & resume** | `/ai-new`, `/ai-resume` (`$...` in Codex) | Save structured state now and pick up in a fresh session without an ID. |
| **Recall past context** | Ask naturally or `recall` | Search your local project sessions across enabled clients for past decisions. |
| **Repo workflow** | `doc-create`, `doc-start`, `doc-end`, `doc-critic` | Bootstrap repo docs, orient cleanly, verify claims against code, and close work. |
| **Catalog & tests** | `ai-update-features`, `test-prune` | Update customer feature catalogs from Git; prune redundant tests safely. |
| **On-demand overrides** | `nr`, `av`, `sc` (`shortcuts`, `reread`) | Fast one-turn answer (`nr`), resume open work (`av`), or checklist re-read (`sc`). |
| **Orchestrator** | `/orchestrator` (OpenCode only) | In-session OpenCode lead driving `execute`, `verify`, `debugger`, and `reviewer` through review gates. |
| **Shared board & UI** | `board`, `dashboard` (`--features`) | Cross-client local coordination board (`claude`, `codex`, `opencode`, `agy`, `muse`) and `127.0.0.1` operator dashboard. |
| **Supervision** | `supervisor` (Claude Code, Codex — experimental) | External Linux watcher for running same-runtime or cross-runtime sessions (tracks spend, wakes supervisor on stalls). |
| **Extras** | `/ai-budget`, `/router`, `nr`, `av`, `sc` | Role budgets, Claude router, and on-demand instruction overrides (`shortcuts`, `reread`). |

---

## Deep dives

- [**User Guide**](docs/user-guide.md) — complete walkthrough from `curl | sh` install and switching clients to roles, commands, and uninstall.
- [**PA²S Visual Tour**](docs/pa2s.md) — follow a real multi-session bug fix from discovery to verified ship.
- [**Platform Support Register**](docs/platforms.md) — exact client matrix, discovery paths, and limits.
- [**Session Memory Contract**](docs/memory.md) — storage schema, hook lifecycle, privacy, and diagnostics (`recall status`).
- [**Documentation Harness**](docs/documentation-harness.md) & [**Runtime Support**](docs/harness-runtime-support.md) — review gates and measured client behavior.
- [**Persistent Supervision**](docs/supervision.md) — experimental Linux scheduler for Claude Code and Codex.
- [**Shared Board & Dashboard**](docs/board-and-dashboard.md) — opt-in cross-client local coordination board and loopback `127.0.0.1` operator dashboard.
- [**Documentation Index**](docs/README.md) · [**Repository Layout**](AGENTS.md) · [**Changelog**](CHANGELOG.md)

## License

MIT — use it, fork it, improve it.
