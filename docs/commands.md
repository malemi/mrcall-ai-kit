# PA²S Command & Skill Reference

<!-- doc-scope:start -->
Scope: Complete user-facing reference of every PA²S command, skill, role, and opt-in workflow across supported coding clients.
<!-- doc-scope:end -->

Use this page as a quick lookup for everything installed by PA²S across **Claude
Code**, **Codex**, **Antigravity (`agy`)**, **OpenCode**, and **Muse Code (`muse`)**.
Commands use `/` on Claude Code, `agy`, and OpenCode, and `$` skills on Codex.
Muse Code discovers shared skills from `~/.agents/skills/`.

> Prefer learning by doing? Open your coding agent and type **`"I want to do a tutorial"`**
> (or `"voglio fare un tutorial"`). It launches [`pa2s-tutorial`](../shared/skills/pa2s-tutorial/SKILL.md)
> and walks you through PA²S one lesson at a time.

---

## 1. Session continuity & local recall

| Command / Skill | Claude Code | Codex | Antigravity (`agy`) | OpenCode | What it does | Feature |
|---|---|---|---|---|---|---|
| **`ai-new`** | `/ai-new` | `$ai-new` | `/ai-new` | `/ai-new` | Writes a 7-field handoff (`Goal`, `Constraints`, `Decided`, `Rejected`, `State`, `Next`, `Ask`) so the next session picks up cleanly. | `memory` *(default)* |
| **`ai-resume`** | `/ai-resume [ID\|NAME]` | `$ai-resume [ID\|NAME]` | `/ai-resume [ID\|NAME]` | `/ai-resume [ID\|NAME]` | Finds the project's latest other session automatically (no ID needed) across enabled clients, or targets a specific ID prefix / name, and continues from `Next`. | `memory` *(default)* |
| **`recall`** | Ask naturally or `recall` skill | Ask naturally or `$recall` | Ask naturally or `/recall` | Ask naturally or `/recall` | Searches your private local project history (prompts, answers, handoffs) across enabled clients. Never pushes transcripts to Git. | `memory` *(default)* |

When automatic memory hooks are enabled (`recall on` during or after install),
turns are captured continuously, context is restored after compaction, and growth
checkpoints trigger automatically in supported clients (Claude Code and `agy`;
Codex auto-checkpoint is opt-in, manual `$ai-new` is always reliable).

---

## 2. Interactive tutorial & discovery

| Command / Skill | Claude Code | Codex | Antigravity (`agy`) | OpenCode | Muse Code | What it does | Feature |
|---|---|---|---|---|---|---|---|
| **`pa2s-tutorial`** | Ask *"I want to do a tutorial"* | Ask *"I want to do a tutorial"* or `$pa2s-tutorial` | Ask *"I want to do a tutorial"* or `/pa2s-tutorial` | Ask *"I want to do a tutorial"* | Ask *"I want to do a tutorial"* | Interactive, one-lesson-at-a-time walkthrough from first handoff to multi-client board and budgets. | `doc-harness` *(default)* |
| **`ai-help`** | `/ai-help [all]` | — | `/ai-help [all]` | `/ai-help [all]` | — | Reads disk to list what commands, skills, and role agents are actually installed right now. | `doc-harness` *(default)* |
| **`ai-tutorial`** | `/ai-tutorial [CAPABILITY\|all]` | — | `/ai-tutorial [CAPABILITY\|all]` | `/ai-tutorial [CAPABILITY\|all]` | — | Prints concise reference notes for the capabilities installed on your machine. | `doc-harness` *(default)* |

---

## 3. Repository workflow (`doc-harness`)

| Command / Skill | Claude Code | Codex | Antigravity (`agy`) | OpenCode | Muse Code | What it does | Feature |
|---|---|---|---|---|---|---|---|
| **`doc-create`** | `/doc-create` | `$doc-create` | `/doc-create` | `/doc-create` | — | Bootstraps `AGENTS.md`, `docs/README.md`, `docs/active-context.md`, `docs/briefs/`, and `docs/execution-plans/` in a Git repo. | `doc-harness` *(default)* |
| **`doc-start`** | `/doc-start` | `$doc-start` | `/doc-start` | `/doc-start` | — | Loads repo reality at session start, checks mechanical doc drift, and surfaces open plans and open session requests. | `doc-harness` *(default)* |
| **`doc-end`** | `/doc-end` | `$doc-end` | `/doc-end` | `/doc-end` | — | Reconciles living docs with code, triggers `doc-critic`, runs final checks, advances the doc baseline, and cuts a release when configured. | `doc-harness` *(default)* |
| **`doc-critic`** | `doc-critic` skill | `$doc-critic` | `doc-critic` skill | `doc-critic` skill | `doc-critic` skill | Independently audits affected docs against actual code and verifies `docs/active-context.md` shape. | `doc-harness` *(default)* |

---

## 4. Dedicated role agents & dynamic `/ai-budget`

PA²S separates implementation, debugging, verification, planning, and adversarial
review into dedicated role agents driven by one canonical policy
(`shared/roles/requirements.json`) and one machine budget (`low`, `medium`
default, `high`) backed by OpenRouter with a 24-hour local cache and offline
fallback.

| Role / Command | How it is used | Model selection policy | Clients | Feature |
|---|---|---|---|---|
| **`execute`** | Implements decided changes cleanly. | `satisfice` (meets coding score floor under active budget ceiling). | Claude Code, Codex, `agy`, OpenCode | `doc-harness` / `workers` |
| **`debugger`** | Traces failing data function by function to the first divergence without editing product code. | `maximise` (pins strongest qualifying model under ceiling). | Claude Code, Codex, `agy`, OpenCode | `doc-harness` / `workers` |
| **`verify`** | Independently checks runtime behavior and truth claims. | `maximise` (never below `execute`). | Claude Code, Codex, `agy`, OpenCode | `doc-harness` / `workers` |
| **`plan`** | Produces milestone plans from an approved brief (read-only). | `maximise` (pins strongest qualifying model under ceiling). | Codex, `agy`, OpenCode (`orchestration`) | `doc-harness` / `orchestration` |
| **`reviewer`** | Judges briefs, plans, milestones, and final delivery (`APPROVED` / `REVISE`). | `maximise` (pins strongest qualifying model even from a lightweight lead session). | Claude Code, Codex, `agy`, OpenCode (`orchestration`) | `doc-harness` / `orchestration` |
| **`ai-budget`** | `/ai-budget [low\|medium\|high\|refresh]` (Codex: `$ai-budget`). | Shows active budget, 24h OpenRouter cache status, and each role's pinned model; switches budget or forces refresh. | Claude Code, Codex, `agy`, OpenCode | `doc-harness` *(default)* |

---

## 5. Multi-session collaboration & supervision

| Capability | Invoke as | Supported clients | What it does | Feature |
|---|---|---|---|---|
| **`board`** | `board` skill (or local `board` CLI) | Claude Code, Codex, `agy`, OpenCode, Muse Code | Owner-only local message board (`~/.local/state/mrcall-ai-kit/board/`, `0700`/`0600`) for attributed notes, task claims, handoff links, and `HOLD`/`VETO` markers across all 5 clients. | `board` *(opt-in)* |
| **Local Dashboard** | Local `127.0.0.1` web UI (`~/.config/mrcall-ai-kit/dashboard`) | Watches all `recall`, `board`, and `supervision` state | Opt-in, ephemeral-token local browser view showing per-project `recall` handoffs, live `board` feed, `supervision` token/currency spend, non-spawning supervision launcher over already-running sessions, and browser replies to parked questions ([dashboard details](board-and-dashboard.md)). | `dashboard` *(opt-in, dormant)* |
| **`supervisor`** | `supervisor` skill (Codex `$supervisor` / Claude Code) | Claude Code & Codex on Linux (same-runtime or cross-runtime Claude ↔ Codex) | Experimental external cron watcher over already-running sessions. Tracks spend, checks acceptance progress, and sends bounded wake-ups (`supervision.md`). | `supervision` *(opt-in, experimental)* |
| **`/orchestrator`** | `/orchestrator` | OpenCode only | In-session OpenCode engineering lead driving `build`, `plan`, `execute`, `verify`, `debugger`, and `reviewer` through review gates inside one workspace. | `orchestration` *(opt-in)* |

---

## 6. Catalogs, tests & on-demand overrides

| Command / Skill | Claude Code | Codex | Antigravity (`agy`) | OpenCode | Muse Code | What it does | Feature |
|---|---|---|---|---|---|---|---|
| **`ai-update-features`** | Skill | `$ai-update-features` | Skill | Skill | Skill | Creates or refreshes a customer-facing feature catalog from local Git history. | `doc-harness` *(default)* |
| **`test-prune`** | Skill | `$test-prune` | Skill | Skill | Skill | Audits and consolidates redundant tests while keeping functional risk coverage recorded. | `doc-harness` *(default)* |
| **`nr`** | `/nr <question>` | `$nr <question>` | — | `/nr <question>` | — | Answers one question immediately with no tools, subagents, trace, or review gates. | `shortcuts` *(opt-in)* |
| **`av`** | `/av <task>` | `$av <task>` | — | `/av <task>` | — | Restates the engineering-lead stance and resumes open work without unnecessary stops. | `shortcuts` *(opt-in)* |
| **`sc`** | `/sc <q>` / `on` / `off` | `$sc <q>` | — | `/sc <q>` | — | Runs a re-read check against `~/.config/mrcall-ai-kit/reread-checklist.md` (Stop hook on Claude Code; in-turn pass on Codex/OpenCode). | `reread` *(opt-in)* |
| **`/router`** | `/router on\|off\|status\|sweep` | — | — | — | — | Opt-in Claude Code prompt router with shared `docs/sessions/` memory tracking. | `router` *(opt-in)* |
| **`scope-guard`** | `/scope-guard` | `$scope-guard` | — | `/scope-guard` | — | Opt-in edit guard enforcing inline `doc-scope` boundaries on protected Markdown docs. | `scope-guard` *(opt-in)* |
| **`verification-warnings`** | `/verification-warnings` | `$verification-warnings` | — | `/verification-warnings` | — | Dormant advisory hook surfacing missing or stale task verification receipts. | `verification-warnings` *(opt-in)* |
| **`migrate-check`** / **`migrate-from-cc`** | — | — | — | `/migrate-check` + skill | — | Inspects and migrates a Claude Code repo configuration to OpenCode. | `migrate` *(opt-in)* |

---

## 7. Terminal install & maintenance

Most day-to-day work happens inside your agent with `/...` or `$...`. Keep these
handy for setup and troubleshooting in a Linux terminal:

- **Install or update defaults (`doc-harness,memory`):**
  `curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh`
- **Add shared board & local `127.0.0.1` dashboard:**
  `curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh -s -- --features doc-harness,memory,board,dashboard --yes`
- **Check memory & hook health inside any Git repo:**
  `python3 ~/.config/mrcall-ai-kit/recall status`
- **Enable or disable automatic memory hooks:**
  `python3 ~/.config/mrcall-ai-kit/recall on` / `python3 ~/.config/mrcall-ai-kit/recall off`
- **Uninstall cleanly (keeps foreign configs and your local store intact):**
  `curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/uninstall.sh | bash -s -- --yes`
