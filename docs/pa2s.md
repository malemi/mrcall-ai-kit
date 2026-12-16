# PA²S · Persistent Agents Across Sessions

**[Install in one line](../README.md#install) · [Quick Start](../README.md#quick-start--play-with-it-in-60-seconds) · [Command Reference](commands.md) · [User Guide](user-guide.md) · [Platforms](platforms.md)**

<div align="center">
  <img src="assets/pa2s-flow.svg" alt="Save with /ai-new or $ai-new, close or switch clients across Claude Code, Codex, agy, and OpenCode, resume from Next with /ai-resume or $ai-resume" width="100%" />
</div>

At 6:04 yesterday you finally reproduced the bug in **Codex**. At 9:02 this
morning you open **Antigravity (`agy`)** or **Claude Code** and a fresh session
asks what you are working on.

You can spend ten minutes re-explaining yesterday, or you can pick up straight
from the next step.

---

## 01 · MEMORY — *“What did we actually decide?”*

When a project has session memory, PA²S indexes your conversations privately on
your machine across **Claude Code**, **Codex**, **Antigravity (`agy`)**, and
**OpenCode**. Instead of hunting through scrollback, just ask your agent:

```text
What did we decide yesterday about duplicate checkout invoices, and what did I reject?
```

Your agent invokes `recall`, checks your own words alongside past answers, and
brings back the exact decision — even if a compact summary dropped the nuance
that mattered.

[What gets stored and where](memory.md)

---

## 02 · CONTINUITY — *“The test still fails. Good. We know where to start.”*

Imagine a checkout service that sends two receipts whenever a payment request
is retried. At the end of a debugging session in **Codex**, type `$ai-new`. The
agent writes a structured seven-field handoff:

- **Goal** — One payment produces one receipt, even on retry.
- **Constraints** — Keep the payment gateway idempotency key untouched.
- **Decided** — Reproduce via the retry integration test before changing workers.
- **Rejected** — Patching the payment service (it already charges the card once).
- **State** — Retry test reproduces two receipt emails reliably.
- **Next** — Check whether both requests enqueue a notification job.
- **Ask** — None.

Next morning, close Codex, open **Antigravity (`agy`)** or **Claude Code** in
the same repository, and type `/ai-resume`. No session ID to paste: PA²S reads
your local per-project store, loads yesterday’s Codex handoff, and starts
straight at checking the notification queue.

---

## 03 · FREEDOM — *Switch tools without losing the thread*

Lock-in happens when your workflow lives only inside one vendor’s proprietary
state. PA²S keeps durable project decisions in plain Markdown inside your Git
repository:

- A **brief** explains why the work exists and what is out of scope.
- An **execution plan** tracks milestones, owners, and real-world checks.
- A tiny **snapshot** (`docs/active-context.md`) holds what is true right now.

Start in **Codex**, review in **Antigravity (`agy`)** or **Claude Code**, run
an in-session lead in **OpenCode**, or inspect a feature catalog in **Muse Code
(`muse`)**: the files in Git belong to the project, while each client contributes
what its runtime supports.

[Check every platform’s capabilities](platforms.md)

---

## 04 · TEAMWORK — *What does a teammate get after `git pull`?*

Your local session transcripts, `recall` database, and local `board` stay
private on your machine — they never leak into Git when you push.

What your teammate gets on `git pull` is the signal you chose to commit:

- The brief and execution plan for the checkout fix
- The architectural decision to enforce idempotency on the notification queue
- The current state in `docs/active-context.md`

When their agent starts in the repo, `doc-start` loads that shared reality in
one step so nobody re-debates settled choices.

---

## 05 · DISCIPLINE — *“All tests passed.” Which ones?*

Before writing a line of code for a substantial change, an independent
**reviewer** checks the brief and plan for hidden gaps. During implementation,
**debugger**, **execute**, and **verify** keep diagnosis separate from fixes.

One canonical policy and one machine budget (`/ai-budget` or `$ai-budget`,
backed by a 24-hour OpenRouter cache) ensure high-stakes roles like `reviewer`,
`verify`, and `debugger` stay pinned to strong models instead of inheriting a
cheap session model. When work wraps up, `doc-end` checks every doc claim
against actual code (`doc-critic`) and insists on real-user proof — not just
unit mocks.

[Follow the full lifecycle](documentation-harness.md)

---

## 06 · COLLABORATION & SUPERVISION — *One board, one local control room*

Running multiple coding agents in parallel on your machine? Opt into `--features board` and `--features dashboard` for two concrete coordination tools ([contract & boundary details](board-and-dashboard.md)):

- **Shared local `board`:** an owner-only local blackboard where **Claude Code**,
  **Codex**, **`agy`**, **OpenCode**, and **Muse Code** sessions post attributed
  notes, claim tasks without double-claiming, link handoffs, and raise or clear
  `HOLD` / `VETO` markers.
- **Local `127.0.0.1` operator dashboard (dormant by default):** an ephemeral-token
  browser view showing `recall` handoffs, live `board` feed, `supervision` spend,
  non-spawning supervision activation over already-running **Claude Code ↔ Codex**
  sessions, and one-click replies to parked questions.

For autonomous execution, **OpenCode** ships its own in-session
`/orchestrator` lead, while **Claude Code** and **Codex** on Linux support
experimental external **`supervisor`** watchers (off by default, with unproven
autonomous supervisory judgment — the board and dashboard give concrete
visibility regardless).

[Explore every command](commands.md)

---

**Ready to play?**

```bash
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh
```

Then open any installed agent and type **`"I want to do a pa2s tutorial"`** — or run
`/ai-new` → `/ai-resume` (`$ai-new` → `$ai-resume` in Codex) right away.
