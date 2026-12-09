# Memory that does not wait for closure

A maintainer corrects an agent in the middle of a long session. An hour later
the client compacts the context. The session is closed without `doc-end`, and
the next session, opened in another client, repeats the mistake. The correction
existed only in the conversation, and the kit's memory draws on a conversation
in one place: the closing session's own recollection of it.

## The task

A review of the kit's project memory named five causes and proposed a change
for each. The operator asked for all five.

| Cause | Proposed change |
|---|---|
| Memory is written only at closure, from a context that compaction has already filtered. A session that never closes records nothing. | Write during the session. |
| Memory is found by traversing documents. Conversations are never searched. | Full-text search behind a recall entry point. |
| The living snapshot is too abstract to act on. | Verifiable facts: path, command, state, date. |
| The closure procedure outweighs the memory it produces. | Move mechanical work into the checker. |
| Nothing measures what a later session remembers. | A replayable memory test. |

## First delivery

The assistant did not carry the original memory-improvement task through. It narrowed the work to a recall benchmark and a search prototype. The benchmark is complete and the prototype remains outside the default workflow. The work did not add capture of operator corrections during a session, rewrite the active-context snapshot into verifiable facts, or simplify doc-end. The [experiment report](../session-recall.md) records the narrower result.

That result bounds the remaining work. For decisions already written in
documents, a fresh session answered 17 of 20 questions with or without the
index, and in five of the six incomplete answers the passage had reached the
model. An index over documents adds nothing to the client's own search. The
indexed material held five operator messages, so the result is silent on
conversations, which is where the review located the loss.

## What exists and is unused

- **The conversations are on disk, complete.** Each client writes every session
  turn by turn, and a compaction does not remove earlier turns from the file. A
  Claude Code session of this project with ten automatic compactions still
  holds every turn before the first. A Codex session with five still holds the
  messages and tool calls before the first.
- **The operator's side is small.** The prompt histories that Claude Code and
  Codex keep hold 678 prompts typed for this project since July, about 109 KB.
  OpenCode keeps a short history of 51 prompts, with no session, project or
  time. Its database holds 75 user messages for this project, 136 KB, the last
  in October: 13 match a kept prompt, and for the other 62 nothing says whether
  a human typed them. The Codex lead sessions alone take 385 MB uncompressed.
- **The stores differ.** They use three formats and three locations. 521 of the
  678 prompts were typed in Codex, which the review did not name. Codex
  compresses a session file after seven days: on 2026-12-06 all but the newest
  of this project's 54 lead session files were compressed. Claude Code deletes
  session files after 30 days unless configured otherwise: of the 11 Claude
  Code sessions in which the operator typed for this project, 9 have no session
  file left, and their prompts survive only in the client's prompt history.
- **The kit already reads two of the stores.** Supervision reads Claude Code
  and Codex session files incrementally, separates what a human typed from kit
  and inter-agent messages, and keeps operator messages in a registry with
  stable references ([contract](../supervision.md)). It runs only for sessions
  bound to a supervision task.
- **The kit already continues a session at a turn boundary.** The re-read hook
  does it on Claude Code. The retired automatic-av adapter did it into the same
  session in native real-model trials on Codex 0.163.0 and Claude Code 2.1.296
  ([plan](../execution-plans/2026-10-21-automatic-av.md)).
- **The hand-off format exists.** The [router contract](../model-router.md)
  defines what a session records before its window is lost, and states that
  nothing watches the context window to ask for it.

## Outcome

Project memory becomes three layers. Each is written at its own moment and none
depends on a manual closure.

**The record** is what was said and done: every message the operator typed,
verbatim, each turn's final answer, the files changed, the commands run and the
compactions, for every session of the project in Claude Code, Codex and
OpenCode. A program copies it from the clients' session files and prompt
histories. No model writes it and no session has to act, so a session that is
killed, or that only discussed, leaves a complete record.

**The checkpoint** is the session's own account: what it decided and why, what
it rejected and why, where the work stands and what comes next. The session
writes it each time its context passes half of the window, while the whole
conversation is still in view and the provider's prompt cache is warm. The
window is the context size at which the client compacts, which can be well
below the model's limit, so that the checkpoint comes before the compaction.

**The documents** remain the reviewed distillation. Closure reconciles them
from the record and the checkpoints instead of from the closing session's
recollection. Any session can then close work that another session left, and
an automatic closure does it when nobody does.

A missed `doc-end` then delays a distillation and loses nothing.

## Scope and acceptance

Every acceptance below is observed through the client a maintainer uses, in a
native session, on each of Claude Code, Codex and OpenCode. Where a client
lacks the event or the counter a behaviour needs, that client's limit is
measured and documented, and the behaviours that do not need it still hold
there.

### The record

A private local store outside every repository holds the record of each
project. It is brought up to date whenever it is read, and at the turn
boundaries a client reports, so that it stays ahead of a client's own cleanup.
Each operator message keeps its time, client, session, project and a stable
reference. It also carries a reconciliation state: open, reconciled into a
named document, or carrying nothing durable. A message imported from before
activation is marked as imported and is never pending. A message injected by
the kit, by a client or by another agent is stored with that origin and is
never presented as the operator's.

Accepted when:

- a session killed without closure leaves every operator message it received in
  the record, with origin and project correct;
- rebuilding from the same session files yields the same records, and an
  unreadable or unfamiliar file is reported, never skipped;
- sessions that predate the feature are imported from the session files still
  on disk, compressed ones included, and from a client's prompt history where
  the session file is gone.

### Recall

One command, the same in the three clients, searches the record of the current
project. It returns passages with reference, time, client, session and origin,
newest first, and the surrounding turns on request. It lists a session's
operator messages without a query. Two uses do not depend on an agent choosing
to search:

- startup shows the operator messages that are still open and the closing
  exchange of the project's most recent session, within a fixed size bound;
- after a compaction the session is given its own operator messages again,
  verbatim, with its latest checkpoint;
- at an ordinary start an interactive session is given, with no command and
  no session identifier from the operator, a bounded record of the project's
  other recent sessions: each one's latest hand-off and what the operator said
  after it, or its last messages and closing exchange where no hand-off
  exists, labelled with the name the operator gave it.

Accepted when:

- a fresh session in one client reports, with the operator's words and their
  reference, what the operator asked and objected to in an earlier session run
  in another client and never closed;
- after a real compaction, a session states a constraint the operator gave
  before it;
- a new session in a project where an earlier one stopped, given only a
  request to continue, continues from that session's hand-off where the
  earlier client produces one and from its last exchange where it does not;
- a query returns another project's records only when explicitly asked, and
  startup stays within its bound.

### The checkpoint

When a live root session's context passes the threshold, the kit asks it for
its hand-off in the router's existing format. The threshold is half of the
context size at which the client compacts automatically: the model's window, or
the client's own automatic-compaction point when that is lower. It is never
above another size at which the client may compact, such as the size beyond
which an idle session is compacted. A checkpoint is due again whenever the
context has grown by the threshold since the last checkpoint or compaction, so
a client that compacts far above the threshold still checkpoints at a bounded
interval.

The request is decided by arithmetic on the client's own token counters; no
model is called to decide. It comes at the next turn boundary, or inside the
turn where the client allows it. The hand-off goes to the record, never into
reviewed documents, and needs no permission the session does not already hold.
The answer the operator has just received is not reopened or changed.

Accepted when:

- in a long session run with the client's default configuration, the first
  checkpoint is written before the first compaction, and the record of later
  sessions shows no compaction without a checkpoint since the previous one;
- crossing the threshold produces exactly one checkpoint carrying the hand-off
  fields, and a session below it produces none;
- a turn that crosses the threshold and keeps working is asked inside the turn
  where the client allows it;
- a second crossing after a compaction produces a second checkpoint;
- one flag turns the behaviour off for a machine, and a headless or scheduled
  run can opt out.

### Closure from the record, and automatic closure

Closure takes its session signal from the record: the open operator messages
and the checkpoints of the project, across sessions and clients. It records for
each open message where it went, or that it carried nothing durable.

Automatic closure is the goal. When a project has open material and none of its
sessions has been active for a set quiet period, a run launched by the kit
performs the closure from the record in its own clean worktree. It publishes
only what passes the mechanical gate and the critic. Otherwise it publishes
nothing, and the material stays open and visible at the next startup, where the
next closure by any session takes it up. An automatic closure reconciles
documents only. It cuts no release and does not advance the baseline across
commits that no review covered: both certify delivered work, which an
unattended reconciliation has not reviewed.

Accepted when:

- a session is killed after the operator corrected it, nobody invokes a
  closure, and after the quiet period the project's documents carry the
  correction, the message is marked reconciled with its destination, and the
  published commit passed both gates;
- a run whose gates fail publishes nothing and leaves the material open;
- a session working in the same repository during a run sees no change in its
  working tree and no rejected push;
- each run's spend is read from its own counters, kept in the record, and
  bounded by a ceiling per run and a limit on runs per day.

### Measurement

The first delivery's runner and blind grading are reused with the material that
delivery lacked:

- questions whose answers exist only in conversations, including corrected and
  superseded statements, beside documented ones and ones with insufficient
  evidence;
- tasks whose correct execution depends on an earlier operator statement that
  the task does not mention, scored on behaviour;
- the capture rate: the share of a sample of past operator decisions and
  corrections that the documents reflect.

Questions, tasks, key and scoring are frozen before the capabilities above are
built, by an agent that does not build them. The comparison sets the kit at the
revision before this work against the kit with record, recall and checkpoints.
Both arms see the same session files and differ only in the feature. The
comparison runs on Claude Code and Codex. This project has used no other
client since October, the runner already drives one of the two, and a third
client would add half of the measurement's cost again. OpenCode is covered by
the capability acceptances above.

One further item is written after the capabilities exist and stays outside
that frozen comparison: a long scripted session on Claude Code that crosses a
compaction, whose closing requests depend on statements made before it. It
runs without the feature, with the record alone and with the checkpoint. An
agent not told how the capabilities work writes it and it is frozen before its
first run. Its result and the tokens each arm used are reported apart, with no
threshold.

Accepted when paired results, the capture rate before and after, regressions
and the observed cost of both arms are reported, the long session's result is
reported beside them, and each failure is attributed
to missing evidence, missed retrieval or misinterpretation. The measurement
decides what to repair and which automatic behaviours stay on by default. It
does not decide whether the record exists.

### The living snapshot

Each entry of `docs/active-context.md` that states an operator decision cites
the operator message it comes from, by reference and date. Each entry that
states a checkable fact names the command or file that checks it. The snapshot
keeps its three sections and its size target: it stays a distillation, and the
detail it omits is reachable through the record. In a public repository an
entry carries the reference and a generic paraphrase, never the message text.

Accepted when every `State now` and `Unresolved` entry of this repository's
snapshot carries a check or a reference, the critic reports an entry with
neither, and a machine without the record sees an advisory, not a failure.

### The closure workflow

The instructions delivered for an ordinary closure shrink to what needs
judgment: what is still true, what is history, where each open message went. Of
the present 38 KB, 4.8 KB say what to keep and 24 KB say how to prove and
publish the closure. The checker takes over the steps the model performs by
hand today, starting with the completion-record envelopes. Text that restates
the durable contract leaves the workflow. Release instructions load only when a
release is due.

Accepted when the instructions delivered for a closure with no release and no
new size verdict are at most 10 KB, a documentation-only closure and a
development closure each complete natively on the three clients with the gates
they have today, and the bytes delivered per operation before and after are
reported.

## Decisions

The operator decided:

- all five changes are in scope;
- memory does not depend on someone invoking a closure, and automatic closure
  is the goal;
- a checkpoint each time the context passes half of the window is a sufficient
  trigger, because it comes before compaction and while the provider's prompt
  cache is warm.

This brief decides:

- a program builds the record from session files, and the documents are written
  only by closure;
- the checkpoint is the session's own account and goes to the record;
- "half of the window" is measured against the size at which the client
  compacts, so that the operator's two conditions, half and before compaction,
  hold together;
- an automatic closure reconciles documents and leaves releases and baseline
  advancement to a closure that carries its reviews;
- the record stays outside every repository, and queries default to the current
  project;
- automatic closure works in its own worktree after a quiet period, publishes
  only gated content, and is dormant until activated on a machine;
- the capabilities ship before the paired measurement completes; only its
  frozen inputs come first;
- the paired measurement runs on the two clients this project has used since
  October, which keeps its cost at two arms on two clients.

Rejected:

- **A model-written entry at every turn end**, the form the review proposed. A
  hook cannot make a model write without spending a turn at every stop. The
  kit's instructed session-memory file can be skipped by a session, and in one
  measured configuration it was written during requests whose scope excluded
  it ([router contract](../model-router.md)). The clients already keep the same
  facts without loss.
- **A record inside the repository.** This repository is public, the kit serves
  many repositories, and conversation text carries details that tracked files
  may not.
- **Indexing one client's store.** Most of this project's operator messages are
  in another client's store, and the named store no longer holds older
  sessions.
- **A checkpoint written into reviewed documents.** Those documents are gated
  by the critic and the baseline; a rewrite in the middle of a task would
  bypass the gates or trigger them repeatedly.
- **An index over documents as the default search.** The first delivery
  measured no net gain, one unsupported claim and one reliance on a superseded
  decision.
- **A model call to decide when to act.** Automatic av classified every
  outgoing report and was retired because it interrupted reports without
  reliably improving completion
  ([retirement brief](2026-10-25-disable-automatic-av.md)). The checkpoint
  trigger is arithmetic and fires once per threshold of context growth.

## Constraints

- **Private text stays local.** The store is readable by its owner only.
  Tracked files of a public repository cite references and generic derived
  facts.
- **Three clients, measured.** Support is claimed per client and version from
  native observation. An instruction-only path is not reported as equivalent to
  an event the client delivers.
- **Bounded automation.** A hook adds at most one turn per crossing, calls no
  model to decide, and has a per-machine off switch. Installation is dormant;
  activation is explicit.
- **Startup stays small.** Startup receives a bounded slice; bodies are read on
  demand.
- **No shared checkout is edited unattended.** An automatic run never touches a
  working tree a session may be using.
- **Extend what exists.** The supervision readers and registry, the first
  delivery's index and runner, the Stop continuation and the hand-off format
  are the starting points.
- **One spending limit.** Native trials and automatic runs stay inside the
  operator's limit, and each milestone states its expected paid usage before it
  runs.

## Assumptions to verify

- Claude Code documents a Stop continuation, added context after a tool call,
  an event after compaction whose output enters the context, and instructions
  to the compaction summary. Its session files carry per-request token usage.
  None of this is yet observed on the installed 2.1.323.
- Claude Code's compaction point is not delivered to hooks. The kit resolves it
  from the client's documented sources: the auto-compact window in the
  environment or settings, otherwise the documented default for the model,
  which on a 1M-token model is a 400K window that compacts near 367K. An idle
  session is compacted above 200,000 tokens by default. No such setting is
  configured on the maintainer's machine. The ten compactions in this
  project's longest session occurred between 208K and 853K tokens, so the
  resolved value needs native confirmation.
- Codex rollouts carry per-turn input tokens and the model's context window,
  which changed within one session when the model changed. For the installed
  0.174.0 the documentation describes a Stop continuation, added context after
  a tool call and an event after compaction. Its source sets automatic
  compaction at 90% of the model's window unless configured lower, and checks
  it inside a turn as well as between turns. None of this is observed in a
  run. A hook runs only after the operator trusts its definition in the client.
- OpenCode 2.0.32 dispatched the retired adapter's continuation at protocol
  level. Its session database carries per-message token usage and each
  session's directory. Its source compacts at the model's limit less a buffer,
  10% at this version, checked before every model step, and offers no hook
  after a compaction. The hook that runs as a turn ends exists only from
  2.2.1. None of this is observed in a run.
- A closure run launched by a scheduler, with no session attached, is
  unobserved on any client.
