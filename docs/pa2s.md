# PA²S · Persistent Agents Across Sessions

**[Install in one line](../README.md#install) · [Try in 60s](../README.md#try-it-in-60-seconds) · [User Guide](user-guide.md) · [Platforms](platforms.md) · [Docs](README.md)**

<div align="center">
  <img src="assets/pa2s-flow.svg" alt="Save with /ai-new or $ai-new, keep context across /clear or git push, resume from Next with /ai-resume or $ai-resume" width="100%" />
</div>

At 6:04 yesterday you finally reproduced the bug. At 9:02 this morning a fresh
coding session asks what you are working on.

You can spend ten minutes re-explaining yesterday, or you can pick up straight
from the next step.

---

## 01 · MEMORY — *“What did we actually decide?”*

When a project has session memory, PA²S indexes your conversations privately on
your machine across **Claude Code**, **Codex**, and **OpenCode**. Instead of
hunting through scrollback, just ask your agent:

```text
What did we decide yesterday about duplicate checkout invoices, and what did I reject?
```

Your agent invokes `recall` (a skill on Claude Code and Codex, `/recall` on
OpenCode), checks your own words alongside past answers, and brings back the
exact decision — even if a compact summary dropped the nuance that mattered.

[What gets stored and where](memory.md)

---

## 02 · CONTINUITY — *“The test still fails. Good. We know where to start.”*

Imagine a checkout service that sends two receipts whenever a payment request
is retried. At the end of a long debugging session, type `/ai-new` (Claude Code)
or `$ai-new` (Codex). The agent writes a structured seven-field handoff:

- **Goal** — One payment produces one receipt, even on retry.
- **Constraints** — Keep the payment gateway idempotency key untouched.
- **Decided** — Reproduce via the retry integration test before changing workers.
- **Rejected** — Patching the payment service (it already charges the card once).
- **State** — Retry test reproduces two receipt emails reliably.
- **Next** — Check whether both requests enqueue a notification job.
- **Ask** — None.

Next morning, open a fresh session in the same project and type `/ai-resume` or
`$ai-resume`. You do not even have to stay in the same tool: save with `$ai-new`
in **Codex**, close Codex, open **Claude Code** in the same repository, and run
`/ai-resume` (or go the other way). No session ID to paste: PA²S reads the
local project store on your machine, loads yesterday’s handoff, and starts
straight at checking the notification queue.

*(Claude Code and Codex handoffs are verified with a real model; OpenCode’s `/ai-new` and `/ai-resume` install the same way and are awaiting real-model verification.)*

---

## 03 · FREEDOM — *Switch tools without losing the thread*

Lock-in happens when your workflow lives only inside one vendor’s proprietary
state. PA²S keeps durable project decisions in plain Markdown inside your Git
repository:

- A **brief** explains why the work exists and what is out of scope.
- An **execution plan** tracks milestones, owners, and real-world checks.
- A tiny **snapshot** (`docs/active-context.md`) holds what is true right now.

Open the repo in **Claude Code**, continue in **Codex**, or inspect a feature
catalog with **Antigravity (`agy`)** or **Muse Code (`muse`)**: the files in
Git belong to the project, while each client contributes what its runtime
supports.

[Check every platform’s capabilities](platforms.md)

---

## 04 · TEAMWORK — *What does a teammate get after `git pull`?*

Your local session transcripts and `recall` database stay private on your
machine — they never leak into Git when you push.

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

When work wraps up, `doc-end` checks every documentation claim against actual
files (`doc-critic`) and asks for real-user verification — in our checkout
example, a payment record only proves one charge; final review insists on
proving one receipt was emitted too.

[Follow the full lifecycle](documentation-harness.md)

---

## 06 · SUPERVISION *(Experimental)* — *Checking in on long runs*

For long autonomous tasks on Linux, PA²S includes an optional, opt-in
**supervisor** for **Claude Code** and **Codex** (not OpenCode, which uses its
own in-session `/orchestrator` lead workflow instead). A lightweight Python
clock watches connected sessions within the **same runtime** or **across Claude Code and Codex** (schema 3), tracks token
spend, and wakes a supervisor model only when a session stalls or needs judgment
against acceptance items.

Supervision is off by default and experimental: deterministic harness rules are
tested, while real-model supervisory judgment has not yet demonstrated better
error detection or lower spend in native trials.

[See how supervision works](supervision.md)

---

**Ready to try it?**

```bash
curl -fsSL https://raw.githubusercontent.com/malemi/mrcall-ai-kit/main/get.sh | sh
```

Then inside your next session: `/ai-new` → `/ai-resume` (Claude Code) or `$ai-new` → `$ai-resume` (Codex).
