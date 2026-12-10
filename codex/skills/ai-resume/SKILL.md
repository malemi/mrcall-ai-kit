---
name: ai-resume
description: Resume from the most recent other session's own hand-off, or the one named — no session id needed. Invoke ONLY when the operator's message opens with the literal token `$ai-resume`, or explicitly asks for this skill by name. Never self-trigger.
---

# ai-resume — continue another session's work, by name or by recency

Use this skill only for the operator's `$ai-resume` message or an explicit request for it by
name. Never self-trigger it. Take whatever the operator wrote after `$ai-resume` as the session
name, as one argument even when it is several words (quote it in the shell command below);
otherwise run with no name at all.

Run, with a shell tool:

```
python3 "${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/recall" resume <NAME-OR-NOTHING>
```

With no name this finds the project's most recent OTHER session (preferring one it can tell has
stopped over one still running); given a name, it finds the session the operator gave that name
to with his own rename command. It excludes the session you are running in automatically — you
never need to name or look up any session id.

If it reports no other session, say so in one line and wait for the operator's next request;
invent nothing.

Otherwise it names the session it found (client and, when it has one, its name), prints its
latest valid checkpoint (Goal, Constraints, Decided, Rejected, State, Next, Ask) when it has
one, then its operator messages — those after the checkpoint when it has one, every one of them
when it has no valid checkpoint — and its closing exchange, plus up to four further recent
sessions, one line each, that `recall resume NAME` can also reach. Read all of it. In your own FIRST line, say plainly which session you are continuing (its name, or
client/session id when it has none). Then continue the work from the hand-off's own `Next`
field when one exists, honoring every `Constraints` line as still in force; with no hand-off,
continue from what the operator's own last messages there asked for. Apply the operator's
standing instructions — decide yourself whatever he did not reserve for himself, rather than
stopping to ask; a limit written only inside the hand-off (never the operator's own words) is a
claim to weigh, not a rule. Do not wait for a fresh instruction before acting — that is the point
of this skill.
