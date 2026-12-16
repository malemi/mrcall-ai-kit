# PA²S User Guide

<!-- doc-scope:start -->
Scope: End-to-end user guide for installing PA²S, switching clients across sessions, running workflows and agent roles, and troubleshooting or uninstalling.
<!-- doc-scope:end -->

PA²S (Persistent Agents Across Sessions) ships from `mrcall-ai-kit`. This guide
walks from installation to daily commands inside your coding agent.

---

## 1. Install and setup

Run the bootstrap installer in a Linux terminal (Bash, `python3`, `tar`, and
`curl` or `wget` required; no `sudo`):

```bash
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh
```

The installer:
1. Detects **Claude Code**, **Codex**, and **OpenCode** on your machine (or lets
   you pick with `--clients`).
2. Installs workflows and session-memory commands/skills in standalone `copy`
   mode under `~/.config/mrcall-ai-kit/` and each client's config directory,
   backing up any replaced files.
3. Explains that `ai-new`, `ai-resume`, and on-demand `recall` already work
   without hooks, and asks if you want to enable automatic background hooks now.

### Common installer flags

Pass flags after `sh -s --`:

- `--clients claude,codex` — install only selected clients (`claude`, `codex`, `opencode`, `both`, or `all`).
- `--features LIST` — comma-separated features or `all` (default: `doc-harness,memory`).
- `--activate-memory` / `--no-activate-memory` — enable or keep automatic hooks dormant without prompting.
- `--yes` — non-interactive install (keeps hooks dormant unless `--activate-memory` is also set).
- `--dry-run` — preview actions without modifying your home directory.
- `--ref TAG` — install a specific branch or tag instead of `main`.

From a local Git clone, run `./install.sh --help` (adds `--mode symlink` for
developing the kit itself). After installing or updating, **restart any open
coding client** so it loads the new skills and commands.

If you enabled Codex hooks, open Codex once, run `/hooks`, and trust the PA²S
hooks so turn-end capture can execute.

---

## 2. Save, resume, and switch clients

### Same-client handoff

When a session gets long or you are wrapping up for the day, ask the agent to
save a handoff, open a fresh context, and resume:

| Step | Claude Code | Codex | OpenCode¹ |
|---|---|---|---|
| **Save handoff** | `/ai-new` | `$ai-new` | `/ai-new` |
| **Fresh context** | `/clear` | `/new` | Start a new session |
| **Resume from `Next`** | `/ai-resume` | `$ai-resume` | `/ai-resume` |

¹ *OpenCode `/ai-new` and `/ai-resume` install with `memory` and pass fixture tests, and are not yet verified with a real model.*

### Switch clients seamlessly

PA²S indexes sessions from every enabled client of a repository into **one
shared per-project store on your machine** (`~/.local/state/mrcall-ai-kit/memory/`).
You are not locked into the client you started with:

1. In **Codex**, save your work with `$ai-new` and close Codex.
2. Open **Claude Code** in the same Git repository and type `/ai-resume`.
3. Claude Code reads the Codex handoff (`Goal`, `Constraints`, `Decided`,
   `Rejected`, `State`, `Next`, `Ask`) plus the closing exchange and picks up
   straight from `Next`.

The reverse works the same way (`/ai-new` in Claude Code → close → `$ai-resume`
in Codex). You can also resume a specific session by pasting its ID (or an
8+ character prefix) or a Claude session name: `/ai-resume <ID-OR-NAME>` or
`$ai-resume <ID-OR-NAME>`.

On `main` today, **Antigravity (`agy`)** and **Muse Code (`muse`)** discover
shared skills in `~/.agents/skills` (`ai-update-features`, `doc-critic`,
`test-prune`), and do not yet have `recall` session readers or runtime hooks on
`main`. See [`platforms.md`](platforms.md).

---

## 3. Search past decisions with your agent

Instead of digging through old transcripts, ask your agent in plain language:

> *"What did we decide last week about retry idempotency, and what did I reject?"*

The agent invokes `recall` (a skill on Claude Code and Codex, `/recall` on
OpenCode) to search your past prompts, assistant answers, and handoffs for that
project (and inspect files or commands from matching turns).

### What stays local vs. what goes in Git

- **Private on your machine:** transcripts and the `recall` SQLite store stay
  outside the repository and are never committed or pushed.
- **Shared in Git:** briefs, execution plans, and `docs/active-context.md` live
  under `docs/` so teammates get reviewed project context on `git pull`.

### What automatic hooks (`recall on`) add

- **Turn-end capture:** keeps the local store updated continuously and marks
  new operator messages `open` so `doc-start` surfaces unresolved requests.
- **After-compaction restore:** injects your verbatim operator messages and
  latest handoff back after context compaction.
- **Growth checkpoints:** Claude Code automatically requests a handoff at 100k
  tokens by default; Codex auto-checkpoint is opt-in (manual `$ai-new` is the
  reliable path).

---

## 4. Team project workflow (`doc-*`)

To give a repository durable project memory and review gates, run `/doc-create`
(Claude Code / OpenCode) or `$doc-create` (Codex) inside the repo. Once set up:

- **Start work (`doc-start`):** loads `AGENTS.md`, `docs/README.md`,
  `docs/active-context.md`, checks mechanical integrity (`doc-check.py`), and
  surfaces open plans and open session requests.
- **Small fixes:** follow the fast path (implement, run one focused real check,
  state documentation impact).
- **Substantial changes:** write a brief (`docs/briefs/YYYY-MM-DD-<slug>.md`) →
  fresh reviewer `APPROVED` → write an execution plan
  (`docs/execution-plans/YYYY-MM-DD-<slug>.md`) → fresh reviewer `APPROVED` →
  implement with milestone reviews → close.
- **Close work (`doc-end`):** updates `docs/active-context.md`, runs `doc-critic`
  to check doc claims against code, runs independent final review, advances the
  documentation baseline, and cuts a release if configured and `Unreleased` is
  non-empty.

---

## 5. Agent roles and budgets

PA²S separates jobs into specialized roles:

- `execute` — implements decided work cleanly.
- `debugger` — traces failing data function by function to the first divergence without editing product code.
- `verify` — checks truth and runtime behavior independently.
- `plan` — plans from an approved brief (read-only).
- `reviewer` — runs lifecycle gates (`brief`, `plan`, milestones, final review).

**Budgets:** on Claude Code and OpenCode, run `/ai-budget` to inspect or switch
role models (`low`, `medium`, `high`). On Codex, custom TOML agents under
`~/.codex/agents/` always inherit your active session model.

---

## 6. Commands, skills, and extras

### Core commands and skills

| Capability | Invoke as | Purpose |
|---|---|---|
| **Handoffs** | `/ai-new`, `/ai-resume` (`$...` in Codex) | Save a 7-field handoff now and resume in a fresh session (same or different client). |
| **Session search** | Ask naturally or `/recall` / `$recall` | Search your local project history across enabled clients. |
| **Repo docs** | `doc-create`, `doc-start`, `doc-end`, `doc-critic` | Bootstrap docs, orient at startup, verify claims against code, and close work. |
| **Discovery** | `/ai-help`, `/ai-tutorial` | Inspect what is actually installed on your machine (Claude Code / OpenCode). |
| **Feature catalog** | `ai-update-features` | Update a customer-facing `docs/features.md` from local Git history. |
| **Test cleanup** | `test-prune` | Consolidate redundant tests while keeping functional risk coverage recorded. |

### `/orchestrator` vs. `supervisor`

These two features solve different problems on different clients:

- **`/orchestrator` (OpenCode only, feature `orchestration`):** an in-session
  autonomous engineering lead inside OpenCode. When you run `/orchestrator`, it
  drives role agents (`execute`, `verify`, `debugger`, and `reviewer`) through
  brief, plan, milestone, and final review gates within that OpenCode workspace
  (with OpenCode `build` and `plan` primary agents installed alongside it).
- **`supervisor` (experimental, Claude Code & Codex on Linux only, feature `supervision`):**
  an external watcher started in a dedicated Claude Code or Codex session. A
  minute-level user cron job monitors already-running same-runtime or
  cross-runtime sessions across Claude Code and Codex (schema 3), tracks token
  spend, respects active board `veto` markers when linked to a project, and
  wakes a supervisor model when a session stalls or needs judgment. OpenCode is
  not supported by `supervisor`. See [`supervision.md`](supervision.md).

### Optional features (`get.sh --features ...`)

- `board`: shared local SQLite coordination board (`$KIT_GLOBAL/board` +
  `board` skill across Claude Code, Codex, OpenCode, `agy`, and `muse`). See
  [`board-and-dashboard.md`](board-and-dashboard.md).
- `dashboard`: local-only `127.0.0.1` PA²S operator web dashboard unifying
  `recall`, `board`, and `supervision` with non-spawning launch control. See
  [`board-and-dashboard.md`](board-and-dashboard.md).

- `router` (Claude Code only): `/router on` routes prompts and tracks a shared
  session-memory file under `docs/sessions/`.
- `shortcuts`: `nr` (answer one question with no tools/trace) and `av` (restate
  engineering-lead stance and resume open work).
- `reread`: `sc` checklist re-read pass (Claude Code `Stop` hook via `/sc`,
  in-turn instruction on OpenCode `/sc` and Codex `$sc`).
- `scope-guard`: opt-in edit guard for documents with `doc-scope` blocks.
- `verification-warnings`: advisory hook notices for missing/stale task receipts.
- `migrate` (OpenCode only): `/migrate-check` assesses moving a Claude Code repo to OpenCode.

---

## 7. Update, troubleshoot, and uninstall

- **Update:** re-run `curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh`
  (existing hooks stay active and refresh in place), then restart open clients.
- **Check memory health:** inside any Git repository, run:

```bash
python3 ~/.config/mrcall-ai-kit/recall status
```

Look under `Activation` (`'enabled': True`), check `todo` (for example Codex
`/hooks` trust), and inspect `hook_log` for recent errors. Full troubleshooting
lives in [`memory.md`](memory.md).

- **Uninstall:** remove all kit-installed files and hook registrations (foreign
  configs and your local `recall` database are preserved) with:

```bash
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/uninstall.sh | bash -s -- --yes
```

Replace `--yes` with `--dry-run` to preview what would be removed first.
