<div align="center">

# PA²S

**PERSISTENT AGENTS ACROSS SESSIONS**

## YOUR AGENT FORGOT. 🔴 WE DIDN’T.

Pick up work in a fresh coding session. Keep decisions in the repository
and searchable session history on your machine.

[**Install**](#install)　·　[Try a handoff](#try-a-handoff)　·　[Platforms](#coding-platforms)　·　[Explore PA²S](docs/pa2s.md)　·　[Documentation](docs/README.md)

</div>

<a id="get-started"></a>

## Install

### 1. Download and run

For **Claude Code, Codex or OpenCode**, open a Linux terminal with Bash,
Git, Python 3, curl and tar. Run this from a directory where you want a
new `pa2s` folder. Use your own account, without sudo. The command downloads
[release v9.14.0](https://github.com/malemi/mrcall-ai-kit/releases/tag/v9.14.0)
and starts its [installer](https://github.com/malemi/mrcall-ai-kit/blob/v9.14.0/install.sh).

```bash
mkdir pa2s && \
  curl -fsSL https://github.com/malemi/mrcall-ai-kit/archive/refs/tags/v9.14.0.tar.gz | \
  tar -xz -C pa2s --strip-components=1 && \
  cd pa2s && \
  ./install.sh --features doc-harness,memory --mode copy --on-exist backup
```

Choose your coding clients and review the plan before answering **yes** to
`Proceed?`. This copies the project workflows and memory tools into your
user configuration and backs up files it replaces. Session recording stays
off on a fresh install until step 2.

PA²S ships as `mrcall-ai-kit`. The repository and configuration paths use
that name. **Only using agy or Muse?** [Install a shared skill instead](#coding-platforms).

<details>
<summary><strong>Prefer Git or a noninteractive install?</strong></summary>

Use this alternative to step 1 if you want to inspect the installer,
keep a Git checkout for updates or select a client without prompts.

```bash
git clone https://github.com/malemi/mrcall-ai-kit.git
cd mrcall-ai-kit
./install.sh --help
```

Set `client` to `codex`, `claude`, `opencode` or `all`. Remove `--dry-run`
after checking the preview. With `--yes` the real install skips confirmation.

```bash
client=codex
./install.sh --environment "$client" --features doc-harness,memory \
  --mode copy --on-exist backup --yes --dry-run
```

Use `--features doc-harness` alone if you only want project documentation
and review workflows. Skip memory activation and go to [project setup](#project-setup).

</details>

### 2. Turn on session memory

Skip this step if you only want the documentation workflow. Enabling memory
registers hooks or a plugin for the selected client. Sessions can include
sensitive text. [Review what gets stored](docs/memory.md) before enabling it.

Run **one** activation command for the clients you installed.

| Client | Terminal command |
|---|---|
| Codex | `python3 ~/.config/mrcall-ai-kit/recall on codex` |
| Claude Code | `python3 ~/.config/mrcall-ai-kit/recall on claude` |
| OpenCode | `python3 ~/.config/mrcall-ai-kit/recall on opencode` |
| All three | `python3 ~/.config/mrcall-ai-kit/recall on claude codex opencode` |

**Codex users** should start a new Codex session, open `/hooks`, review the
kit’s hooks and trust them before the first handoff.

### 3. Check your installation

In a terminal, switch to **your own Git repository** and run the following command.

```bash
python3 ~/.config/mrcall-ai-kit/recall status
```

Under `Activation`, look for `'enabled': True` for your client and follow any
`todo` instructions. Empty counts are normal before your first session.

### Project setup

Start a fresh client session in your project. To add project documentation and review
workflows, invoke `$doc-create` in Codex or `/doc-create` in Claude Code or
OpenCode. This separate step writes project files. Review any migration
proposal for existing documentation.

## Try a handoff

In a disposable project, ask your agent to remember a small decision.

```text
We chose CSV for the first export. Our next task is to test commas in names.
Summarize the decision without editing any files.
```

Then use the following commands **inside your coding client**. Wait for
the handoff to finish before starting a fresh session in the same project.

| Client | Save | Fresh context | Resume |
|---|---|---|---|
| Codex | `$ai-new` | `/new` | `$ai-resume` |
| Claude Code | `/ai-new` | `/clear` | `/ai-resume` |

The new session should recover the CSV choice and the test for commas.
To select a specific session in Codex, use `$ai-resume SESSION_ID`.
Codex can recover a checkpoint even when the closing instruction appears
in a separate assistant message.
If a command is missing, restart the client and check that you installed
`memory` for that client. [Troubleshooting and measured support](docs/memory.md)

---

## Coding platforms

This register distinguishes installer targets from clients that discover the
same shared skill. Check each capability separately before relying on hooks,
agent roles or session memory. Update this register when adding a client.

| Platform | Installation and skill discovery | Verified for `ai-update-features` |
|---|---|---|
| Claude Code | `--environment claude` → `~/.claude/skills` | 2.1.323 lists the skill at initialization |
| Codex | `--environment codex` → `~/.agents/skills` | 0.177.3 creates a catalog and evidence file |
| OpenCode | `--environment opencode` → `~/.config/opencode/skills` | 2.5.0 lists the skill in its session commands |
| Antigravity (`agy`) | Discovers `~/.agents/skills` | 1.5.30 lists the skill in its session commands |
| Muse Code (`muse`) | Discovers `~/.agents/skills` | 1.4.28 reports the user skill enabled via `muse skills inspect ai-update-features` |

For agy and Muse, a shared installation of this skill suffices. To install just
this skill without configuring another client, run from the [Git checkout](#install)
with an unused destination, then start a fresh session.

```bash
mkdir -p ~/.agents/skills
ln -sT "$PWD/shared/skills/ai-update-features" ~/.agents/skills/ai-update-features
```

This manual link is outside the installer's ownership manifest.

## What you get

**Two kinds of memory** keep a project moving.

| On your machine | In your repository |
|---|---|
| Session history, searches and handoffs | Briefs, decisions, plans and review evidence |
| Resume your own work with `ai-resume` | Share reviewed project context by committing it |
| Stays local when a teammate pulls | Travels with the project across clients and contributors |


| Capability | What it does | Available in |
|---|---|---|
| **Project memory** | Start from current repository context; reconcile documentation when work ends. | Claude Code, Codex, OpenCode |
| **Reviewed delivery** | Use briefs, plans, independent reviews and recorded verification for substantial changes. | Claude Code, Codex, OpenCode (its `reviewer` role comes with `orchestration`) |
| **Specialized agents** | Delegate execution, causal debugging, verification, planning and review to roles with explicit responsibilities. | Runtime-specific roles on the three installer targets |
| **Test pruning** | Remove redundant tests while preserving distinct functional risks and recording the reasons in repository memory. | Claude Code, Codex, OpenCode |
| **Model budgets** | Select a budget for the kit's Claude/OpenCode roles and inspect their configured models. | Claude Code, OpenCode |
| **Orchestration** | Run OpenCode's engineering-lead workflow for substantial implementation. | OpenCode |
| **Session router** | Opt into model routing and a shared session-memory file. | Claude Code |
| **Session memory** (`recall`, `ai-new`, `ai-resume`) | Keep a private, per-machine record of sessions from enabled clients; search what the operator said, decided and corrected; hand a full session over to a fresh one without a session id. | Claude Code, Codex, OpenCode² |
| **Persistent supervision** (experimental) | Observe connected sessions on a real clock, record decisions and spend, and send next actions to their leads. | Codex, Claude Code¹ |

¹ The Claude supervisor adapter runs on **Linux** with the client's peer
protocol 1; it is measured on Claude Code 2.1.296 for sends and 2.1.323 for the
rest. Codex evidence covers CLI and app-server 0.169.0 on Linux.
See [supervision setup and measured support](docs/supervision.md).

² `ai-new` and `ai-resume` are verified with a real model on Claude Code and
Codex; on OpenCode they are installed and not yet verified with a real model.

## Work with project memory

The documentation harness gives each repository a small current context, durable
documentation and a trace of substantial work. Its v9 instruction entry is
`AGENTS.md`; it does not require a repository `CLAUDE.md`.

- **Start:** `doc-start` reads the project context and checks documentation integrity,
  baseline drift, working-tree state and open plans.
- **Deliver:** substantial work proceeds through a brief, plan, reviewed milestones
  and a separate final review. Simple questions and small changes keep a smaller scope.
- **Close:** `doc-end` reconciles current knowledge, checks affected claims with
  `doc-critic`, verifies evidence and updates the documentation baseline.

Reviews are internal gates, not approval prompts. The managed instructions tell
the lead to decide from evidence and to ask the operator only for what only the
operator holds: a credential, a payment, or a choice the operator explicitly
reserved. A review returns `BLOCKED` only for such an item.

Completion records track which checks and reviews apply to which content.
They can reject missing or stale evidence when invoked; instructions cannot
force a client to run a workflow it skips. See the
[harness contract](docs/documentation-harness.md) and
[measured client behavior](docs/harness-runtime-support.md).

## Remember across sessions

The `memory` feature keeps a private record for each project outside the
repository. It includes your messages, the final answers, files changed
and commands run. Enabled hooks update the record at the end of a turn,
independently of `doc-end`.

[Install and activate memory](#install) · [Try a handoff](#try-a-handoff)

- **Search the past.** Ask the session what you decided about something, or run
  `python3 ~/.config/mrcall-ai-kit/recall TERMS` yourself; `--operator` keeps
  your own messages only, `--all-projects` widens the search.
- **After a compaction.** The session is given its own operator messages back,
  verbatim, with its latest hand-off.
- **Checkpoint.** On Claude Code, at each threshold of context growth (100,000
  tokens by default, `MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS` to change it,
  `MRCALL_KIT_SESSION_MEMORY_CHECKPOINT=off` to stop it), the session writes a
  hand-off at the end of a turn.
- **Health.** `doc-start` reports a memory advisory when a hook failed in the
  last day, a client's registration is gone, or a session file can no longer
  be read; `recall status` shows the details.

The [memory contract](docs/memory.md) states what is stored, every command,
the limits and the measured support per client.

## Supervise sessions

Supervision is experimental. In the kit's own native trial on a Claude Code
lead, the supervision used about a tenth of the measured tokens. It recorded
decisions and summarized state, but it neither reduced the lead's spend nor
found the lead's errors on its own, and the trial was stopped. Deterministic suites test
what Python enforces; whether the supervisor model judges well is not
established.

Install supervision for the client that will host the supervisor:

```bash
./install.sh --environment claude --features supervision \
  --mode copy --on-exist backup --yes
```

Use `--environment codex` for Codex, or `all` to install both supported entries.
OpenCode's orchestrator is a separate feature.

In a **dedicated session**, invoke `supervisor` and name the sessions and the
result you want. A short request is enough:

```text
Use supervisor to follow the session api-fix until its task is completed and verified.
```

The skill builds the task from your own messages. Before it creates the task, it
shows the authority text exactly as Python renders it, the operator session and
the session identities. A completion task needs a spend limit; an
operator-written `supervision.json` in the kit home can hold a default. Each
binding connects sessions of the same runtime, and workers remain under their
lead's control.

User cron runs a tick every minute, and Python reads the sessions without a
model call. It keeps the clock, measures spend from the sessions' own token
counters and records every message the kit sends in one ledger. It calls the
supervisor model only when an observation needs judgment, such as a turn
ending, a session starting to wait, an operator message or a spend threshold.
For each target that owns an open acceptance item and is not working, an
assessment ends in an intervention, a wait, a park whose question reaches your
session once, or the task's conclusion. The task interval is the minimum
spacing between assessments, and there is no default cap on their number. A
deadline, an assessment count or a spend ceiling parks an active task; at a
completion task's spend ceiling Python also interrupts the targets' running
turns. A parked task has no ceiling: the park stops the assessments, not the
lead. An observation task never receives an intervention. Tasks, memory, the
ledger and delivery history persist across restarts.

Installation is **dormant**: it starts no sessions, enables no cron entry and
makes no model calls. Activation is separate, and assessments consume model
credit. A delivered message proves receipt, not compliance or completion.

For Python-owned continuation, Codex on Linux supports
[persistent goals](docs/supervision.md#persistent-goals). The controller runs under
your existing account, wakes unfinished idle sessions and closes only after a bound
executable check passes, an operator stop or an explicit limit. Setup requires no
sudo or session migration; installation remains dormant until activation.

[Setup, permissions, recovery and limits →](docs/supervision.md)

## Update a customer feature catalog

In Codex, start in the project that owns the catalog. For example, choose
one of these first runs.

```text
$ai-update-features Review the last three months.
$ai-update-features Use ../portal and ../desktop since 2026-01-01. Write in Italian.
```

The first run covers current capabilities. The date limits the search for
news. Later, run `$ai-update-features` alone to review changes since each
saved revision. The skill uses local committed snapshots. It separates
customer copy in `docs/features.md` from internal evidence in
`docs/.features-state.json`. Keep that evidence private. Review both before
sharing anything. The skill sends nothing.

For recurring choices, put sources, product mappings, audience, language
and catalog path in the optional `docs/ai-update-features.md`.
See the [settings example and workflow](shared/skills/ai-update-features/SKILL.md).

## Keep tests useful

Invoke `test-prune` for a test-cleanup task, for example in Codex:

```text
$test-prune tests/
```

The skill audits what each test protects before removing or consolidating it.
It preserves distinct functional risks, records deliberately lost checks and
retains failure evidence and temporary artifacts. With a documentation harness,
its decisions belong under `docs/test-audits/` so the next session can reuse them.
It is not a shortcut for making a failing suite green.

[Workflow](shared/skills/test-prune/SKILL.md) ·
[Repository memory contract](docs/documentation-harness.md#test-pruning-memory)

## Commands and skills

Use `/name` for installed commands in Claude Code and OpenCode. In Codex, invoke
skills with `$name` or ask for them by name. Availability depends on the features
you selected; `/ai-help` and `/ai-tutorial` list installed capabilities in
Claude Code and OpenCode.

| Name | Use it for |
|---|---|
| `doc-create` | Create or explicitly migrate a repository's documentation harness. |
| `doc-start` / `doc-end` | Load current context / reconcile and verify it. |
| `doc-critic` | Check documentation claims against actual code and evidence. |
| `ai-update-features` | [Refresh a customer feature catalog](#update-a-customer-feature-catalog) from local repositories. |
| `test-prune` | Audit and consolidate tests with retained rationale. |
| `nr` | Answer one question immediately, without the repository workflow for that turn. |
| `av` | Restate the engineering-lead stance and resume the session's open work; only what the operator alone holds, or damage that cannot be undone, goes back to the operator. |
| `sc` | Re-read an answer against the installed checklist. |
| `verification-warnings` | Inspect missing or stale check receipts; optionally enable runtime notifications. |
| `scope-guard` | Manage optional protection for marked Markdown documents. |
| `recall` | Search this project's record of earlier sessions, across enabled clients, for what the operator said, decided or corrected. The command works once installed; the hooks and the plugin that keep the record current are dormant until `recall on`. |
| `ai-new` | Make the running session write its hand-off now, then tell you how to resume it in a new session. |
| `ai-resume` | Continue in a new session from an earlier one's hand-off: by id, id prefix, name, or the most recent other session. |
| `supervisor` | Supervise connected Codex or Claude sessions (experimental); manage tasks, memory and detachment. |
| `/ai-budget` | Inspect or change Claude/OpenCode role budgets: `low`, `medium`, `high`. |
| `/router` | Manage Claude's opt-in model router and session memory. |
| `/orchestrator` | Use OpenCode's reviewed engineering-lead workflow. |
| `/migrate-check` | Assess a move from Claude Code to OpenCode. |

`nr` and `av` come with the `shortcuts` feature and run only on an explicit
request; they are not always-on modes. Automatic av is disabled. Doc-harness
installation retires its owned automatic registrations while preserving manual
invocation and unrelated hooks.

A process that keeps no session memory, such as a scheduled headless run, sets
`MRCALL_KIT_SESSION_MEMORY=off` in its environment; the router hook then adds
nothing to its turns.

Claude and OpenCode role models follow `/ai-budget`; **Codex roles inherit the
session model**. Agent names describe their jobs, not a model choice. See the
[role definitions and model-selection rules](shared/roles/README.md).

Ask the lead to use `debugger` when a failure's cause is uncertain. Supply the
actual failing input, entry command, expected behavior and evidence paths.
The role follows the data function by function to the first demonstrated
divergence, separates observations from hypotheses and hands a diagnosis to
`execute`. It does not apply the correction. Every client receives it with
`doc-harness`; Claude Code also receives it with `router`, and OpenCode with
`workers`. Runtime shell access is not a guarantee of side-effect-free diagnosis.

## Update or uninstall

For a Git checkout, run `git pull --ff-only` in the kit directory. For an
archive install, download the new release into a fresh directory. Rerun the
installer for the same clients and features with `--on-exist backup`.
Copy installations need an explicit refresh. Symlinks expose source
changes immediately but do not install newly added files. Start fresh sessions
to load newly installed instructions and skills.

To remove the kit, preview the changes from the kit directory. Run the
second command only when you are ready to uninstall.

```bash
./uninstall.sh --dry-run
./uninstall.sh --yes
```

The uninstaller uses its ownership manifest and preserves foreign or modified
files. For supervision, it removes its own cron entries before the helpers and
keeps foreign cron entries, state roots, the message ledger and the dependency
environment. [Removal details](docs/supervision.md#stop-and-remove).

## Further reading

- [Documentation index](docs/README.md) — durable contracts and current context.
- [Runtime support](docs/harness-runtime-support.md) — measured client behavior.
- [Persistent supervision](docs/supervision.md) — what Python enforces, what a model judges, and measured support.
- [Project recall](docs/memory.md) — the `recall` command, the per-project session store, activation and measured per-client support.
- [Model router](docs/model-router.md) — session memory, rotation and worker reports.
- [Scope guard](docs/scope-guard.md) and [verification warnings](docs/verification-warnings.md) — optional protections and their limits.
- [Re-read behavior](docs/reread-guard.md) and [automatic-av retirement](docs/runtime-completion.md).
- [Repository layout and operating rules](AGENTS.md) — the project-owned index.
- [Changelog](CHANGELOG.md) — releases and verification boundaries.

## License

MIT — use it, fork it, improve it.
