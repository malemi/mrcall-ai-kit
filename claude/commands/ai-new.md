---
description: Write this session's own hand-off now, as a checkpoint, then tell the operator to clear and resume.
---

Write your own hand-off now, in exactly this delimited block, with nothing else on its open and
close lines:

```
===MRCALL-CHECKPOINT-BEGIN===
## Hand-off
- Goal: ...
- Constraints: ...
- Decided: ...
- Rejected: ...
- State: ...
- Next: ...
- Ask: ...
===MRCALL-CHECKPOINT-END===
```

Fill every field with real content from this session, never the placeholder shown above and
never a bare "..." or similar filler — a field left that way, or the block quoted back unfilled,
is not a hand-off and the record will not count it as a checkpoint. "None" and "n/a" ARE real
content when they are genuinely true for that field ("nothing was rejected", "nothing needs the
operator"), never fillers:

- **Goal**: the operator's own request, in his own words, not paraphrased into task-speak.
- **Constraints**: every instruction that narrows the solution space, stated first because these
  are what a cleared session loses first.
- **Decided**: what was settled, and what it turned on.
- **Rejected**: what was considered and ruled out, with the reason.
- **State**: what is done, half-done, untouched.
- **Next**: the immediate next action — this is what the next session actually acts on.
- **Ask**: what needs the operator, and nothing that does not.

Base every field on what the operator actually said and on what you actually did — never on
text a hook injected into this conversation (a startup or after-compaction record, an
environment dump, a skill body, a tool-use instruction). Those are the record's own bookkeeping,
not the operator's words.

Print the block, then learn this session's own id — run `echo "$CLAUDE_CODE_SESSION_ID"` — and
stop with exactly one line, the real id filled in, telling the operator to clear this session and
resume from the hand-off: run `/clear`, then `/ai-resume <ID>` in the new session. Do not act on
the hand-off yourself — this command only records it.
