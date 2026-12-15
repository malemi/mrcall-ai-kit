# PA²S · Persistent Agents Across Sessions

**[Install PA²S](../README.md#install)　/　[Check your coding tool](../README.md#coding-platforms)　/　[Read the docs](README.md)**

# YOUR AGENT FORGOT. 🔴
# WE DIDN’T.

At 6:04 yesterday you finally found the failing test. At 9:02 this morning
your new coding session asks what you’re working on.

You can spend the next ten minutes explaining yesterday. Or you can give
the next session a handoff.

---

## 01　MEMORY.　● REC

**What did we actually decide?**

In a project with session memory enabled, the kit records exchanges on your
machine. Search your own words when a summary leaves out the one exception
that mattered.

```bash
python3 ~/.config/mrcall-ai-kit/recall "duplicate invoice"
```

[What gets stored and where](memory.md)

## 02　CONTINUITY.　▶ PLAY

**The test still fails. Good. We know where to start.**

Imagine a checkout that sends two receipts when a request is retried.
A useful handoff might read like this.

- **Reproduced**　Retrying a successful payment sends a second receipt.
- **Ruled out**　The payment service charges the card once.
- **Next**　Check whether both requests enqueue a notification.
- **Done when**　One payment produces one receipt, even on retry.

Ask the current session to save a handoff. Open another in the same project
and resume. The new session can check the diagnosis against the code.

[Try the two-session example](../README.md#try-a-handoff)

## 03　FREEDOM.　⇄ SWITCH

**Keep the decision when you change tools.**

A Markdown brief opens in any editor. A plan records what counts as finished.
The project carries both across a change of model, client or teammate.
Each client has its own support for hooks, roles and commands.

[Find your platform](../README.md#coding-platforms)

## 04　TEAMWORK.　↗ SHARE

**What does a teammate get after a pull?**

The brief you committed. The plan. The decision to test delivery as well as
billing. The open question about the queue, if you recorded it in the project.

Your local session history stays on your machine. Put the facts your team
needs in the repository and review them before you push.

[How project memory works](../README.md#work-with-project-memory)

## 05　DISCIPLINE.　✓ REVIEW

**“All tests passed.” Which ones?**

For substantial changes, a reviewer checks the brief and plan before
implementation. An independent final review asks for evidence through
the path a user actually takes. In our example, a payment record proves
one charge. You still need to count the receipts.

[Follow a change from brief to final review](documentation-harness.md)

## 06　SUPERVISION.　◉ EXPERIMENTAL

**Who checks on the session that says it’s done?**

A supervisor can follow connected sessions, check progress against a goal
and ask for missing evidence. Each supervisor works within its own runtime.
The native trial has yet to show better error detection or lower cost.

[See what supervision can enforce](supervision.md)

---

**Tomorrow, start with the next step.**

`$ai-resume` in Codex　·　`/ai-resume` in Claude Code

[Install PA²S](../README.md#install)
