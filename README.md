<div align="center">

<img src="docs/assets/pa2s-hero.svg" alt="PA²S — Persistent Agents Across Sessions: Your agent forgot. We didn't." width="100%" />

<p>
  <a href="#install"><img src="https://img.shields.io/badge/install-curl_%7C_sh-ed3426?style=for-the-badge" alt="Install with curl | sh" /></a>
  <a href="docs/platforms.md"><img src="https://img.shields.io/badge/Claude_Code-ready-153dee?style=for-the-badge" alt="Claude Code" /></a>
  <a href="docs/platforms.md"><img src="https://img.shields.io/badge/Codex-ready-131313?style=for-the-badge" alt="Codex" /></a>
  <a href="docs/platforms.md"><img src="https://img.shields.io/badge/Antigravity_agy-ready-1e9b6c?style=for-the-badge" alt="Antigravity (agy)" /></a>
  <a href="docs/platforms.md"><img src="https://img.shields.io/badge/OpenCode-ready-ffe142?style=for-the-badge" alt="OpenCode" /></a>
  <a href="docs/platforms.md"><img src="https://img.shields.io/badge/Muse_Code-skills-131313?style=for-the-badge" alt="Muse Code (skills)" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-131313?style=for-the-badge" alt="MIT License" /></a>
</p>

**[Install](#install)** · **[Quick Start](#quick-start--play-with-it-in-60-seconds)** · **[Harness Docs](#harness-style-docs--why-your-agent-needs-them)** · **[Supervision & Board](#cross-runtime-supervision--one-pm-any-harness)** · **[Interactive Tutorial](#play-2-just-ask-for-the-guided-tutorial)** · **[Command Reference](docs/commands.md)** · **[User Guide](docs/user-guide.md)** · **[Platforms](docs/platforms.md)**

</div>

**PA²S (Persistent Agents Across Sessions)** is built on **three pillars** that turn standalone coding assistants into one continuous engineering system: **cross-session continuity** across tools (zero lost context across `compact`, `/clear`, `/new`, or switching clients), **harness-style living documentation** (briefs, reviewed execution plans, and code-verified docs), and **cross-runtime supervision, shared board & local dashboard** (coordinate specialist agents across your favorite harnesses under one project manager). Pin top-tier reviewer and debugger models under one budget, or ask your agent `"I want to do a pa2s tutorial"` to learn everything step by step.

---

## Install

Run one command in your terminal (no `sudo`, automatic backups of any replaced files):

```bash
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh
```

The installer detects **Claude Code**, **Codex**, **Antigravity (`agy`)**, and **OpenCode** on your machine (and populates `~/.agents/skills/` for **Muse Code**), installs handoffs, workflows, and pinned role definitions, and asks if you also want automatic turn-end hooks.

- **Works immediately:** `/ai-new`, `/ai-resume`, `/recall`, `/doc-*`, `/ai-budget`, and `"I want to do a pa2s tutorial"` (`$` prefix in Codex) work out of the box with zero background daemons.
- **Optional automatic hooks:** keep your local project store updated on every turn, restore context after compaction, and request growth checkpoints automatically. *(Codex users trust registered hooks once in `/hooks`.)*

> PA²S ships from the `mrcall-ai-kit` repository; kit files live under `~/.config/mrcall-ai-kit/`.

<details>
<summary><strong>Flags, shared board &amp; dashboard, Git checkout, and uninstall</strong></summary>

Pass flags after `sh -s --`:

```bash
# Non-interactive install across all detected clients with automatic hooks enabled
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | \
  sh -s -- --clients all --activate-memory --yes

# Include the opt-in shared local board and 127.0.0.1 operator dashboard
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | \
  sh -s -- --features doc-harness,memory,board,dashboard --yes

# Preview without writing anything
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | \
  sh -s -- --dry-run
```

Useful flags: `--clients claude|codex|agy|opencode|all`, `--features LIST` (default `doc-harness,memory`; add `board`, `dashboard`, `supervision`, `orchestration`, `router`, etc.), `--activate-memory`, `--no-activate-memory`, `--ref TAG`, `--yes`, `--dry-run`. Passing `--yes` alone installs skills and keeps hooks dormant.

**From a local Git checkout:** run `./install.sh --help` (supports `--mode symlink` for development).

**Uninstall anytime:**

```bash
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/uninstall.sh | bash -s -- --yes
```

Pass `--dry-run` instead of `--yes` to preview what would be removed without deleting anything.

</details>

---

## Quick Start — Play with it in 60 seconds

<div align="center">
  <img src="docs/assets/pa2s-flow.svg" alt="01 Save handoff with /ai-new or $ai-new, 02 Close one agent and open another, 03 Pick up at Next with /ai-resume or $ai-resume" width="100%" />
</div>

### Play 1: Fresh context before `compact` — or switch clients

Picture this: you got carried away discussing a feature with your agent for an hour — refining requirements, ruling out dead ends, locking down constraints — and the context window is nearly full. Now the agent finally understands what to build, **but you know the next auto-`compact` is about to hit and silently flatten an hour of decisions.**

Instead of gambling on compaction — or re-explaining everything — hand off to a clean session (same client or a different one) with **zero session IDs to copy**:

1. **Save the handoff:** run `/ai-new` (or `$ai-new` in Codex). The agent analyzes what you wanted into a 7-field handoff (`Goal`, `Constraints`, `Decided`, `Rejected`, `State`, `Next`, `Ask`), while PA²S keeps all your verbatim questions and answers indexed locally as reference.
2. **Reset — or switch tools:** open a fresh session (`/clear` / `/new`), or close **Codex** and open **Antigravity (`agy`)** or **Claude Code** in the **same Git repository**.
3. **Start building with a clean window:** run `/ai-resume` (or `$ai-resume`). The brand-new session loads the handoff and your recorded decisions from the shared local store and picks up straight from `Next`.

| Step | Claude Code | Codex | Antigravity (`agy`) | OpenCode |
|---|---|---|---|---|
| **1. Save handoff** | `/ai-new` | `$ai-new` | `/ai-new` | `/ai-new` |
| **2. Fresh context / switch** | `/clear` or close | `/new` or close | New session or close | New session or close |
| **3. Resume from `Next`** | `/ai-resume` | `$ai-resume` | `/ai-resume` | `/ai-resume` |

### Play 2: Just ask for the guided tutorial

Prefer an interactive walkthrough inside your agent? Open **Claude Code**, **Codex**, **Antigravity (`agy`)**, **OpenCode**, or **Muse Code** and say:

```text
I want to do a pa2s tutorial
```

That triggers the [`pa2s-tutorial`](shared/skills/pa2s-tutorial/SKILL.md) skill and guides you one short lesson at a time through handoffs, client switching, `recall`, repo docs, `/ai-budget`, and the shared board.

---

## Harness-Style Docs — Why Your Agent Needs Them

Coding agents break down when they rely on stale Markdown or jump straight into editing without alignment. Harness-style docs turn `docs/` into a **living, checked operating system for agents**, not a graveyard of outdated prose:

```text
/doc-create   →   /doc-start          →   brief → review → plan → build   →   /doc-end + doc-critic
(bootstrap)       (load live state         (fast path for small fixes;         (audit docs vs real code,
                   & spot doc drift)        fresh reviewer for big work)        advance baseline, release)
```

*(Use `$doc-create`, `$doc-start`, `$doc-end` in Codex.)*

- **High-signal context without bloat:** a thin root `AGENTS.md` index plus a living snapshot (`docs/active-context.md`) give every fresh session — and every teammate on `git pull` — current truth instead of flooding the context window with stale history.
- **Catch bad framing before writing code:** substantial work goes through a written brief and milestone plan checked by an independent `reviewer` (pinned to a top model), while small reversible fixes stay on a lightweight fast path.
- **Docs verified against real code:** at closure, `doc-check.py` enforces mechanical integrity and a fresh `doc-critic` audits doc claims against actual source files — catching dead code documented as live and insisting on real-user checks before advancing the baseline.
- **Tool-agnostic team memory:** plain Markdown in Git works identically across Claude Code, Codex, Antigravity (`agy`), and OpenCode.

[Read the full Documentation Harness contract](docs/documentation-harness.md).

---

## Cross-Runtime Supervision — One PM, Any Harness

Working in **Antigravity (`agy`)** or **Codex**, and want an **Anthropic Claude** session for an independent review — or want to orchestrate many parallel specialist agents, each running in whichever harness and model you prefer, all supervised by **one project manager**?

PA²S connects heterogeneous agents through three decoupled layers on your machine:

```text
                     ┌──────────────────────────────────────┐
                     │   One PM Supervisor + 127.0.0.1 UI   │
                     │  (spend caps · acceptance · replies) │
                     └──────────────────┬───────────────────┘
                                        │
                     ┌──────────────────▼───────────────────┐
                     │      Shared Local Board (SQLite)     │
                     │  claims · handoffs · HOLD / VETO     │
                     └───────┬──────────┬──────────┬────────┘
                             ▼          ▼          ▼
                       Claude Code    Codex    agy / OpenCode / Muse
```

- **Shared local `board` (`--features board`):** an owner-only SQLite blackboard where **Claude Code**, **Codex**, **`agy`**, **OpenCode**, and **Muse Code** post attributed updates, claim scopes without colliding, link handoffs, and raise or lift `HOLD` / `VETO` gates.
- **Cross-runtime `supervisor` (`--features supervision`, experimental Linux-only):** one PM lead watching specialist sessions with token/currency spend limits, acceptance checks, and hard board `VETO` admission gates. **Live today:** cross-runtime **Claude Code ↔ Codex** supervision over already-running sessions; **active roadmap:** native `agy` supervision adapters and automated multi-runtime session spawning *(autonomous supervisory judgment remains experimental)*.
- **Local `127.0.0.1` control room (`--features dashboard`):** an opt-in, ephemeral-token browser dashboard unifying `recall` handoffs, live `board` feed, `supervision` spend/tasks, binding previews, and one-click replies to parked questions. *(Need an in-session lead inside one workspace instead? OpenCode ships **`/orchestrator`**.)*

See [`docs/board-and-dashboard.md`](docs/board-and-dashboard.md) and [`docs/supervision.md`](docs/supervision.md).

---

## What’s inside PA²S

1. **Private Memory + Shared Git** — Session transcripts, `recall`, and the local `board` stay private on your machine (indexed per project; never pushed). Briefs, execution plans, and `docs/active-context.md` live in Git so teammates pull reviewed project reality on `git pull`.
2. **Pinned Role Agents & Dynamic `/ai-budget`** — Specialized roles (`execute`, `debugger`, `verify`, `plan`, `reviewer`) follow one canonical policy (`shared/roles/requirements.json`) and one machine budget (`low`, `medium`, `high`) backed by OpenRouter with a 24-hour local cache. High-stakes roles like `reviewer` and `debugger` pin their strongest qualifying model instead of inheriting a lightweight session model.
3. **In-Session OpenCode `/orchestrator` & Extra Workflows** — Drive `build`, `plan`, `execute`, `verify`, `debugger`, and `reviewer` directly inside OpenCode via `/orchestrator`, or reach for `ai-update-features`, `test-prune`, `nr`, `av`, `sc`, and `/router` across supported clients.
4. **Zero Lock-In & Clean Uninstall** — Plain Markdown in Git, local-only state under `~/.local/state/mrcall-ai-kit/`, and manifest-tracked uninstallation that removes kit files without touching your foreign configs or local history.

---

## Command Reference (at a glance)

| Category | Commands & Skills | Purpose |
|---|---|---|
| **Continuity & memory** | `/ai-new`, `/ai-resume`, `recall` (`$...` in Codex) | Save 7-field handoffs, resume latest session with no ID, search local history naturally. |
| **Tutorial & discovery** | `pa2s-tutorial`, `/ai-help`, `/ai-tutorial` | Interactive `"I want to do a pa2s tutorial"` walkthrough, live disk inventory, capability notes. |
| **Repo workflow** | `doc-create`, `doc-start`, `doc-end`, `doc-critic` | Bootstrap `docs/`, load reality at startup, audit claims against code, advance baseline. |
| **Roles & budgets** | `execute`, `debugger`, `verify`, `plan`, `reviewer`, `/ai-budget` (`$ai-budget`) | Specialized agents + switch `low\|medium\|high` or `refresh` dynamic OpenRouter cache. |
| **Collaboration** | `board`, local `127.0.0.1` dashboard, `/orchestrator` *(OpenCode)*, `supervisor` *(experimental)* | Shared local claims & `HOLD`/`VETO` (`--features board`), browser control room (`--features dashboard`), in-session lead vs. external watcher. |
| **Catalogs & extras** | `ai-update-features`, `test-prune`, `nr`, `av`, `sc`, `/router`, `scope-guard`, `verification-warnings`, `/migrate-check` | Feature catalogs from Git, test pruning, fast overrides, Claude router, edit/receipt guards. |

See the [**Complete Command & Skill Reference**](docs/commands.md) for exact per-client syntax and feature flags.

---

## Platforms

| Platform | Install target | Continuity & recall | Roles, board & orchestration |
|---|---|---|---|
| **Claude Code** | `get.sh --clients claude` | `/ai-new`, `/ai-resume`, `recall` skill, lifecycle hooks | `/doc-*`, `doc-critic`, `/ai-budget` pinned roles, `board`, `supervisor`, `/router` |
| **Codex** | `get.sh --clients codex` | `$ai-new`, `$ai-resume`, `$recall`, hooks via `/hooks` trust | `$doc-*`, `$doc-critic`, `$ai-budget` pinned TOML roles, `board`, `supervisor` |
| **Antigravity (`agy`)** | `get.sh --clients agy` | `/ai-new`, `/ai-resume`, `/recall`, flat `PreInvocation`/`Stop` hooks | `/doc-*`, `doc-critic`, `/ai-budget` pinned roles, `board`, `pa2s-tutorial` |
| **OpenCode** | `get.sh --clients opencode` | `/ai-new`, `/ai-resume`, `/recall`, `mrcall-memory.ts` plugin | `/doc-*`, `doc-critic`, `/ai-budget` roles, `board`, `/orchestrator`, `/migrate-check` |
| **Muse Code (`muse`)** | Discovers `~/.agents/skills` | — | Shared skills (`pa2s-tutorial`, `board`, `doc-critic`, `test-prune`, `ai-update-features`) |

Hooks and runtime capabilities differ by client; see [`docs/platforms.md`](docs/platforms.md) for measured boundaries.

---

## Deep dives

- [**Complete Command Reference**](docs/commands.md) · [**Interactive Tutorial Skill**](shared/skills/pa2s-tutorial/SKILL.md)
- [**User Guide**](docs/user-guide.md) — installation, switching clients, roles, budgets, board, dashboard, and uninstall.
- [**Shared Board & Dashboard**](docs/board-and-dashboard.md) — opt-in cross-client local coordination board (`--features board`) and loopback `127.0.0.1` operator dashboard (`--features dashboard`).
- [**PA²S Visual Tour**](docs/pa2s.md) — follow a multi-session bug fix across clients from discovery to ship.
- [**Platform Support Register**](docs/platforms.md) · [**Session Memory**](docs/memory.md) · [**Persistent Supervision**](docs/supervision.md) · [**Documentation Harness**](docs/documentation-harness.md)
- [**Documentation Index**](docs/README.md) · [**Repository Layout**](AGENTS.md) · [**Changelog**](CHANGELOG.md)

## License

MIT — use it, fork it, improve it.
