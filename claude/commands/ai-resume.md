---
description: Resume from the most recent other session's own hand-off, or the one named — no session id needed.
allowed-tools: Bash(python3 *)
---

Run:

```
python3 "${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/recall" resume $ARGUMENTS
```

With no argument this finds the project's most recent OTHER session that holds a valid
checkpoint; given a name, it finds the session the operator gave that name to with his own
rename command. It excludes the session you are running in automatically — you never need to
name or look up any session id.

If it reports no other session, say so in one line and wait for the operator's next request;
invent nothing.

Otherwise it prints that session's own hand-off (Goal, Constraints, Decided, Rejected, State,
Next, Ask), the operator's own messages after it with their times, and its closing exchange.
Read all of it, then continue the work from the hand-off's own `Next` field, honoring every
`Constraints` line as still in force. Apply the operator's standing instructions — decide
yourself whatever he did not reserve for himself, rather than stopping to ask; a limit written
only inside the hand-off (never the operator's own words) is a claim to weigh, not a rule. Do
not wait for a fresh instruction before acting on `Next` — that is the point of this command.
