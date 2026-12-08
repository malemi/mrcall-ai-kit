# Project memory (`recall`)

The `memory` feature keeps a private, per-machine record of every session a
maintainer ran against a project in Claude Code, Codex and OpenCode — what was
typed, what was decided, what was corrected — and makes it searchable with one
command, `recall`, the same in every client. The record lives outside every
repository and is never committed; closure still writes only a reference and a
generic paraphrase into tracked documents (`docs/documentation-harness.md`,
"Reconciliation, evidence, and baseline"). The checkpoint request, the
threshold resolver, and closure-from-the-record are later milestones of
[the plan](execution-plans/2026-12-06-session-recall.md); this document covers
what M2 delivers: the store, the importer, the `recall` command, startup, and
activation.

## Install and activate

```sh
./install.sh --environment all --features memory --mode copy --on-exist backup --yes
```

Installation is dormant: it places the entry point, the store/reader package,
a `recall` skill for Claude Code and Codex, and the OpenCode plugin/command,
and creates no flag, no hook, no store. Activate per client:

```sh
python3 "${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/recall" on claude codex opencode
```

Name one or more of `claude`, `codex`, `opencode`, or omit the list to
activate every installed client. `recall on` registers each client's hooks
(Claude Code, Codex) or plugin (OpenCode) in that client's own configuration —
merging into it the way scope guard and verification warnings do: a foreign
hook or plugin in the same event or group is left untouched, and only what the
kit itself registered is ever removed — and writes the kit's own activation
flag (`memory.on`, under the kit home). `recall off [CLIENT...]` reverses the
registration for the named clients (every client when none is named) and
removes the flag once no client remains registered. The kit never writes
Codex's own hook-trust state (`~/.codex/config.toml`): on Codex the operator
still has to trust the kit's hook definitions once, in the client itself (the
TUI's "Trust all and continue", or `/hooks` → review). `recall status` reports
that as an outstanding step whenever Codex's hooks are registered but trust is
unconfirmed. `uninstall.sh` removes what it installed and leaves the store;
the store itself is removed only by `recall forget`.

## The store

One SQLite database per project — a Git repository root, a linked worktree's
own main worktree, or any repository a turn's own changed files lie in even
when the turn ran from a parent (meta-repository) directory — under
`${MRCALL_KIT_MEMORY_HOME:-${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/memory}`,
readable by its owner only. It holds, for every root session of the three
clients that belongs to the project: the session's client, identifier,
working directory and times; every user message verbatim, with its origin
(`operator`, `kit`, `client`, `inter-agent`, `unknown`) and, for an operator
message, a stable reference, a reconciliation state (`open`, `reconciled`,
`nothing-durable`, `imported`), and whether it is `incomplete` (a paste
placeholder whose body only the now-gone session file held); each turn's
final answer, the files it changed and the commands it ran; and every
compaction the session files record. A message imported from before
activation starts `imported`, never `open`, so turning the feature on creates
no backlog. Every reading command re-imports what the client files gained
first, within a bounded time; a turn-end or session-end hook imports only its
own session (named by the hook's own `transcript_path`), so a later read
never has to catch up on a whole machine's history and a hook entry stays
at about one second — never a hard ceiling, since the deadline bounds only
the reader's own loop and the small, fixed per-call work around it (opening
the store, writing what was read) is not itself cut short — even on this
machine's largest live session files, including a session's very first,
largest read: a Claude Code or Codex reader given a deadline stops at the
next clean record boundary once it is spent, rather than finishing the
whole file regardless, and leaves the client catalog's own entry `'partial'`
(never `'complete'`) with the cursor needed to resume exactly there, at the
next hook firing or reading command's own top-up. The after-compaction text
says so in a short, fixed sentence when the session it answers for is still
in that state. A first import of a very large session costs one hook call
per roughly one second of work it still needs once decompression (below)
and the per-message classification both stay linear rather than quadratic;
measured on this machine's own largest files: a 52 MB, 18,186-line Claude
session and a 60 MB, 16,794-line Codex rollout each finish in the ONE call
that discovers them (0.9s), and the largest compressed Codex rollout found
(a 55 MB `.jsonl.zst`) needs 6 calls (0.9-1.2s each) before a 7th finds
nothing left to read.

A Claude Code session whose own file has already been deleted (the client's
30-day default) is still imported, under the same session id and the same
stable reference its messages would carry had the file still existed, from
whatever its prompt history still holds — the history's own `project` field
decides which project it belongs to; nothing is stored twice whether the file
and the history both exist, the file disappears later, or the import simply
runs again. Codex never deletes a rollout (only compresses it), so this path
is Claude Code's alone; a Codex prompt-history entry with no matching message
in its own, still-present rollout is a draft the client's own UI cleared
before it was sent, not a missing message. A resumed Codex session can span
several physical rollout files, chained by the client's own `history_base`;
they are read as the separate files they are but stored as the one session
they represent.

A repeated prompt, and two pastes whose surrounding text happens to be
identical, each keep their own distinct, stable reference: the reference is
derived from the prompt-history entry's own fixed position among entries
with that same normalized text, never from processing order or from which
of the file-backed and history-only paths happened to store it, so the same
message gets the same reference whether its session file exists, has been
deleted on the same store, or is read fresh into a store that never saw it
at all. `import --rebuild` keeps this guarantee even where the client's own
prompt history can no longer reproduce the match that first established it
— OpenCode's history holds at most 50 entries, so the one that matched a
given message can since have rotated away entirely: a rebuild still
restores that message's own `operator` origin and its exact previous
reference from what this store itself had recorded before, falling back to
it only where a fresh re-derive could not classify the message as
`operator` at all; a fresh re-derive that still can is trusted fully,
origin rule included, never held to a stale value from before.

Codex's own rollout re-reads only what a growing file gained since the last
import (a byte offset, not the whole file) once it has been read at least
once; a compressed `.jsonl.zst` rollout has no such byte offset to resume
from (nothing lets a decompression seek into the middle of its own output),
so it is decompressed whole on every call, but a call bounded by a hook's own
budget still makes real progress: it remembers how many of the decompressed
rollout's own records it has already turned into a message or a turn, and a
later call walks straight past that many again — no `json.loads`, no object
built from any of them — before parsing anything new. The actual bottleneck
behind a slow first import, found by measuring where the time really went
rather than assumed, was neither reading nor parsing at all: a Codex
`exec`/`custom_tool_call`/`function_call` item's own command text used to be
read out of its `input` string by a regular expression whose capturing group
was a textbook catastrophic-backtracking shape, and one real record (5,440
characters, no adversarial intent — just many quote characters inside it)
cost it 26 of a real 28-second read on this machine; a linear scan replaces
it, with no backtracking risk at all regardless of input shape. A second,
later bottleneck — past the one-second budget once this one was fixed —
was the write phase every import makes right after reading, for every
client alike: classifying a message against this session's own
prompt-history candidates (origin rule 3) renormalized the MESSAGE's own
text once per candidate it was compared against, even though that text
never changes across candidates within one classification; on a 151-message,
52 MB real session with about 45 candidates per message this call alone
cost 0.59 of a 1.73-second hook call (22,552 `normalize` calls, 90,208 regex
passes) — quadratic in messages times candidates, and the dominant cost
once reading itself was bounded. Both sides of the comparison are now
normalized exactly once (the message's own text at the top of the
classification, each candidate's own text once when the prompt history is
first loaded), so the cost is linear in messages plus candidates, not their
product. A Claude Code or Codex file the operator cannot read, a line that
fails to parse (other than a live file's still-growing last line), and a
record of a type this import does not recognise at all are each a finding
`recall status` shows, and the rest of that file, and every other file,
still import.

OpenCode keeps every session in one shared database rather than one file
each; the importer opens that one database once for its whole run — not once
per session for discovery, then again for each session's own change check
and read — and reuses the same connection throughout. The limit this leaves:
reading that database when it already carries a write-ahead (`-wal`) file —
the ordinary case while the client itself is running — still goes through
SQLite's own shared index (`-shm`), which SQLite opens for locking and
creates if it is missing, even on a connection this importer opens read-only;
neither the database nor its write-ahead file is ever written. Without a
`-wal` file at all (the client not currently running), nothing beside the
database itself is opened for writing or created.

## Compaction sizes

`recall status` lists the context size recorded at every compaction, per
client and model. "Size" is a context size, read at the point the client
itself recorded it, never a cumulative counter: on Codex, the input tokens
of the last request before the compaction and the model window in force,
from that request's own `token_count` record — never the thread's
cumulative `token_usage_record` counter, which only ever grows and is not a
context size at all. The "model" column, likewise, is the model *in force at
that compaction*, read from Codex's own `thread_settings_applied` record as
of that point in the rollout, not the session's own last/current model: a
session that later switches models must not have that change retroactively
relabel an earlier compaction it had nothing to do with. On OpenCode, the
compaction's own row carries no size;
the size is the last assistant message's own token fields (input, both
cache directions, output, reasoning) summed, the one source a compaction
row sits right after. Claude Code's own `compactMetadata` already carries
pre/post token counts directly. A compaction recorded more than once across
separate imports (Codex re-reports every compaction its rollout still
holds; OpenCode's token sizes may only become knowable on a later read) is
one row, filled in as its size becomes known, never duplicated.

## Commands

Every form is invoked the same way in every client:

```sh
python3 "${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/recall" ...
```

| Form | Does |
|---|---|
| `recall [--operator] [--session ID] [--context N] TERM...` | Full-text search of the current project, newest first. `--operator` keeps operator messages only. `--context N` adds N surrounding turns with their final answers, files and commands. |
| `recall session [ID]` | One session's operator messages in order, with no query; the most recent session when ID is omitted. |
| `recall show REF` | One message with its turn, by a reference a search result gave. |
| `recall open` | This project's open operator messages — not yet reflected in a document. |
| `recall reconcile REF... --to PATH` / `--nothing` | Records where a message went, or that it carried nothing durable; needs exactly one of `--to`/`--nothing`. Refuses a reference that is not an operator message of this project, and changes nothing at all when it does, even among the other references of the same call. |
| `recall status` | Store path and size, counts by client/origin/state, time of the last import, findings, after-compaction deliveries by client, each client's registration state, each client's own retention of session files (read from the client's settings, never changed), and the hook log's own failure count with its most recent lines (`store_root/hook.log`, where every hook failure goes). |
| `recall import [--rebuild]` | Brings the store up to date; first use creates it. The first, untimed run against a whole machine's history reports progress on standard error, one line per client it has anything to do for and one every 200 newly scanned files; a client with nothing new to scan stays silent, and no other command (a hook, the bounded top-up every reading command runs, or the startup text) ever prints this. `--rebuild` drops and re-derives every record from the client files again, whatever the store's own layout version — a store from an earlier one is otherwise refused, on every command, with one line naming this form — keeping the reconciliation state (`reconciled`/`nothing-durable`/their destination), and (where a fresh re-derive cannot reclassify a message as `operator` at all) the origin and reference, of every message that already had one before. |
| `recall forget` | Removes this project's store, after confirmation (`--yes`): the project database (with any `-wal`/`-shm`/`-journal` beside it) and the store root's own catalog rows for it (the per-file cursor/status cache and the prompt-history dedup keys), so a later `recall import` starts genuinely from scratch, the same as a first import, rather than finding every client file still marked seen and importing nothing into the now-empty database. |
| `recall on [CLIENT...]` / `recall off [CLIENT...]` | Activation, described above. |

`--project PATH` names another project; `--all-projects` widens a search
beyond the current one. `--json` works on every reading command. A term that
is also a subcommand name is searched with `recall search WORD`; a leading
flag of a bare search (`recall --operator TERM...`, as the plan's own
verification 1 writes it) is recognised the same way. Exit status is 0 on
success, including an empty result, and 1 on a refusal or failure with one
line on standard error. A search result cites the operator message's own
stable `op-` reference (never a bare internal locator) so a reader in
another client can paste it into `recall show`, and a readable time rather
than raw epoch seconds.

A hook entry (what the client itself runs, never typed by hand) always exits
0, whatever it is given — a missing or unrecognised `--client`, an unreadable
or malformed payload on standard input, an exception doing the import — and
prints only what the client is meant to receive; every failure instead goes
to the store root's own log, which `recall status` shows. A nonzero exit
from a turn-end hook reads as "the turn is not finished" to Claude Code and
Codex, so this holds regardless of what `recall on` happens to have
registered. A hook creates a project's store at its first event only when
the repository already carries the harness profile (`docs/.doc-profile`);
elsewhere — and for every reading command or the startup text when no store
exists yet — the store is created only by a `recall import` run there by
hand, never implicitly. OpenCode has no hook of its own: the plugin's own
`recall import --client opencode ...` and `recall slice after-compaction
--client opencode ...` calls are its only entry points, so this same gate
applies to them, never only to the Claude/Codex hook entry's own `recall
hook` form. The gate applies the same way to `recall slice after-compaction
--client claude|codex ...` run directly, by hand or by a test, rather than
through the hook: Claude's and Codex's own hook (`recall hook ... --client
claude|codex`, the `SessionStart`/`compact` branch) never reaches this CLI
form at all — it answers the after-compaction text itself, straight from
the store, already past this same gate at that session's first turn — so
this form has no case left where skipping the gate is actually needed, and
refuses exactly like the plugin's own call where neither a store nor the
profile exists yet.

## Origin

A message's origin decides whether it can ever be `open`: only `operator` can.
In order: text opening with the kit's fixed memory envelope, or already known
to the supervision ledger, is `kit`; what the client itself marks as injected
or inter-agent keeps that origin; a user message matching an entry of the
client's own prompt history is `operator`; in a client whose front end writes
a complete prompt history, anything else is `unknown` — this covers headless
and scripted runs; where no complete prompt history exists (OpenCode), a
remaining message of a root session is `operator` only if the session started
after activation. The measured support for each rule, per client, is below.

On OpenCode specifically: a project command's installed `.md` body is found
whether the session's own working directory is the project root or one of
its subdirectories (the command lives at the project root; the search walks
up from the session's own directory to it). OpenCode's prompt history
carries no session at all, so a textual match against it is sound evidence
only for a session the client's full terminal (TUI) could actually have
produced it in: a `run`/headless session's message that happens to equal an
unsent TUI draft elsewhere in the history is coincidence, never promoted to
`operator`, and stays `unknown`. Which session counts as "the TUI could have
produced it" is read per session, not merely from whether it lives in the
current (v2) tables: a session stored only in the legacy (v1-table) tables,
or one already in `session_v2` but under a release-1.x version string (real
data on this machine: every `session_v2` row it has, release `1.17.18`,
carries `time_viewed` NULL regardless of whether the TUI displayed it,
because that tracking postdates the release line), each predate
`time_viewed` entirely and were always written by the one front end that
existed then, so each is treated the same as a release-2-or-later `session_v2`
session the TUI has since displayed; only that last kind, before its own
`time_viewed` is reached (a `run`/headless session, or a brand-new
interactive one before the view event catches up), gets the text match
withheld.

An instruction/environment dump and a skill body never reach OpenCode's own
origin check at all: the client keeps each as a `system`- or `skill`-typed
`session_message` row, never a `user` one, and the reader's own loop
(`shared/memory/opencode.py`) builds a candidate message only from a `user`
row — three of the plan's six injected classes cannot threaten origin there
in the first place, a stated difference from Claude and Codex, not an
invented shape. A task notification is equally moot there: a subagent's own
task lives only in its own, non-root session, which `discover_session_files`
never yields at all.

The ledger check only ever has something to consult for a message that
carries the identifier supervision's own ledger would have recorded it
under: a Claude peer message's `origin.msg_id`, or a Codex rollout item's own
`client_id`. Most messages carry neither, and the envelope/marker check
already catches the kit's own text independently of it; the ledger matters
for the narrower case of a message the client itself marks peer/inter-agent
that the supervision scheduler actually sent (its text unwrapped to the
sender's own words, carrying no marker). The ledger file is opened read-only
and only if it already exists, so a project that has never used supervision
never gets one created as a side effect of `recall import`. OpenCode has no
supervision transport reading its sessions at all, so this check never has
anything to consult there — a stated limit, not a silent gap.

On Claude Code, a typed custom slash command or skill invocation is stored
as the operator's own text the way it was actually typed (command name and
its arguments, e.g. `/probe alpha beta`), never the raw `<command-name>`/
`<command-args>` envelope the client's own record carries it in, and this is
true whether its session file still exists or only its prompt-history entry
does — but only when it was typed *with* arguments: a bare command (and, on
any client, `!`-prefixed shell-mode input) is never stored as a message at
all, in a file-backed session or a history-only one alike, matching what the
client itself does (a bare command the model never sees is not sent to it as
one). `recall accounting` puts a bare command or shell-mode history entry in
its own class, separate from a real, unsent draft or a genuine matching
failure.

A *built-in* client command typed with arguments — a model switch, a
rename, a goal and its text — is the operator's own message too, in a
file-backed session exactly as in a history-only one, even though Claude
Code writes it to the session file in no form at all: not as a typed
record, not as an envelope, nothing. Where the client's own prompt-history
entry still holds it and the session file has none, that entry becomes the
message, with the same stable reference a file-backed import would have
given it, and no duplicate on a later import whether the file is later
discovered to hold something else for that same text or not. A bare
built-in command and shell-mode input stay out, exactly as they already do.
Codex's own prompt history is written by its TUI only and holds no record
of a built-in command at all (neither typed nor as an envelope), so this
recovery has nothing to find there.

Every path that can turn a prompt-history entry into a message — a
history-only session's own and a built-in command recovered from a
file-backed one alike — applies the same project check first: the entry's
own `project` field (Claude's prompt history carries one) must resolve to
*this* project's root before any of its entries are even considered,
whether or not the session's file still exists. Discovery itself walks
every project directory a client's files hold, on every project's own
import run, so a session being "file-backed" never by itself meant "backed
by a file of *this* project" — only the per-turn belonging check
(`_belongs`/`_touches`) the main import loop already runs ever meant that,
and a built-in command has no turn of its own to run that check against.
Skipping the project check for a file-backed session let a built-in
command typed in one project's session reach every other project's store
that happened to import the same client's files afterward — measured on
this machine, 14 of 19 such rows in one store and 23 in another, all from
sessions of other projects entirely; the project check now runs
unconditionally, closing that gap.

An injected record the client itself flags as meta (`isMeta`) and gives no
origin at all — an instruction/environment dump, a skill body, a task
notification, any record the client marks this way without also marking who
it is from — is not a message of any origin and is not stored at all, on
any client; it is absent from the store, never present under `client` or
any other origin. By design, a prompt-history entry never becomes a message
in any of these shapes either, file-backed or history-only alike: a bare
command or shell-mode input (above); a draft the client's own UI cleared
before it reached a session file (Codex only — its history keeps one, the
other two clients' do not); and an image or paste placeholder with no
reusable text of its own.

## Automatic uses

`doc-check.py --startup --json` gains a `memory` member when the feature is
installed and a store exists for the repository: the project's open operator
messages, newest first, and the closing exchange of its most recent session
— that session's own *last operator message* and that turn's final answer,
never a message of another origin shown as the operator's, even when a
later, non-operator message (an injected skill body, a cross-session
notice) is the newest thing in the store — inside the kit's memory envelope,
bounded to a hard 4,096 UTF-8 bytes for the member, envelope included. A
message too long for what is left is cut in place with a visible mark (and,
after a compaction, its own reference) rather than dropped outright; what
does not fit — count and bytes — is both in the returned member's own
fields and stated in the text itself, never silently lost. `doc-start`
reports it like any other startup fact and names `recall` for a full
search, another session or another project. A missing feature or store
(never created just to answer this) adds nothing; a slow or failing
`recall` adds an advisory and never fails the mechanical gate — this
includes a store from an earlier layout version, which `recall slice
startup` refuses (exit 1, one stderr line) exactly like every other reading
command, rather than answering a plain `null`: a `null` reads identically
to "no store exists for this repository" and would leave that refusal
reported nowhere at all, since `doc-check.py` only ever turns a *nonzero
exit* into the `memory` advisory. A doc-harness installation without the
feature behaves exactly as it did before this milestone.

After a compaction, the session is given its own operator messages back,
verbatim, with its latest checkpoint when one exists, bounded to a hard
8,192 UTF-8 bytes, envelope included, with the same cut-in-place-with-a-mark
and counted-omission rule as the startup member above. Claude Code and
Codex receive it through the `SessionStart`/`compact` hook each offers, once
per compaction, exactly at the next turn.

OpenCode has no hook after a compaction; the plugin instead carries the
text through its `context` hook, which runs before every primary request —
the one path, of the three the probe found, that satisfies both "no extra
turn is spent" and "never stored as a new operator message" at once
(measured-support table above). Unlike Claude Code and Codex, that hook
runs before EVERY request of a session, not only the one right after a
compaction, so the plugin itself (`opencode/plugins/memory.ts`, its own
state machine in `opencode/plugins/memory-delivery.js`) is what decides how
long the text stays in force: it computes the text once per compaction —
the `compaction` hook arms the next `context` call to recompute it — and
then hands back that exact same string, byte for byte, on every following
request of that session until the NEXT compaction arms a fresh one, so a
provider can cache the unchanging part of the request between two
compactions. Nothing beyond that cached string is ever added: the cost to
each request from a compaction on is the system part's own byte count (the
same hard 8,192-byte bound above), delivered with no extra model call and
no extra `recall` process once the text is cached. The `session.compaction.
ended` event is watched too, but only as a fallback for a session the
plugin's own in-memory state has never armed at all by either signal —
once the hook has armed or delivered for a given compaction, the event
(which can still arrive after the hook, from a separate, asynchronous
event loop) can no longer re-arm the very same one a second time.

The plugin's own in-memory state does not survive the host's background
service restarting; after one, the plugin asks the store once per session
— never once per request — whether a compaction already exists there
(`recall slice compacted --client opencode --session ID`, a plain read-only
lookup that never self-imports and never creates a store) the first time it
sees that session with no local record at all, and arms a recompute from a
positive answer exactly as the `compaction` hook would have. Because
OpenCode itself never stores this text anywhere, the client's own record
cannot show that it was delivered; the store's own `after_compaction_
deliveries` table — one row per COMPACTION (never one per request the
cached text is reused for), holding its time, byte count and, where a
compaction record for that session already exists by then, the compaction
it answers — and the plugin's own debug log (which records every actual
delivery to a request, cached reuse included) are the only evidence on this
client, shown by `recall status` — a stated limit, not something this
milestone works around. Claude Code's and Codex's own hook payloads give
their own client's record a second, independent confirmation this table
does not need to carry alone for them. The checkpoint itself — the hand-off
a session writes as its context grows — is M3; M2 delivers only the
transport that would carry it.

## Measured support

Observed natively on 2026-12-07 against the installed versions (probe
evidence under `~/.local/state/mrcall-ai-kit/memory-probes-20261207/`); "source"
means read in that version's source rather than exercised in a run.

| Capability | Claude Code 2.1.323 | Codex 0.174.0 | OpenCode 2.0.32 |
|---|---|---|---|
| Turn-end hook | Observed: `Stop` (success) or `StopFailure` (a failed turn) | Observed: `Stop`; the turn's final answer is already in the rollout when it fires | No turn-end hook; the plugin's prompt/context hooks substitute, and `session.execution.*` marks a turn ending |
| Session-end hook | Observed: fires on exit, SIGINT, SIGTERM, SIGHUP, never SIGKILL; about 1.4s to run | Observed, but not dependable: a background process sends it ~60s after the last client detaches, sometimes more than once, never after that process is killed | Not delivered for any session; killing the terminal client does not stop a turn, the background service finishes it |
| After-compaction delivery | Observed: a `SessionStart` hook with source `compact`, for a manual and an automatic compaction | Observed: the same `SessionStart`/`compact` mechanism, at the next turn after a manual compaction and inside the same turn after an automatic one | No hook after compaction; of the three paths the probe found (rewriting the next prompt, a synthetic message on `compaction.ended`, the `context` hook's system part), only the `context` hook reaches the model without polluting a stored message or spending an extra model call; it is what the plugin uses, now caching the text per compaction and reusing it on every later request of that session (`opencode/plugins/memory-delivery.js`, unit-tested without a client: `tests/test_memory_opencode_delivery.mjs`). A single-compaction, single-next-request round trip was native-proved (`tests/test_memory_opencode_native.py`, round 5); a native run across several requests and a second compaction, and across the host's background service restarting mid-session, is not yet re-proved against this cached design |
| Hook trust | None required | Observed: an untrusted hook definition is skipped silently; the operator trusts once per hooks-file path, event, group and handler, over a hash of the command string | Source: no trust step for a plugin |
| Prompt history completeness | Observed: written by the interactive terminal only, and drops a prompt identical to the one before it — not complete even for terminal use | Observed: written by the TUI only, not by `exec`, a resumed `exec`, or a raw app-server client | Observed: written by the full TUI only, holds at most 50 entries with no session/time/directory, cleared at the next TUI start if in the old (v1) record shape |
| Origin marking in the client's own record | Observed: a typed prompt is marked `origin.kind: human`; a headless prompt is marked `promptSource: sdk` | Observed: typed and API-submitted messages share one `content_item_kinds: ["user.text"]` marking with several injected classes (supervision envelopes, the model's question-tool replies, `exec` prompts) — origin there needs the prompt-history match, not the mark alone | Observed: a command expansion and a `run` prompt reach the plugin's own `prompt` hook with the identical shape as a typed one, so the plugin itself cannot tell them apart. Two reader-side facts the database itself carries can: an installed command's on-disk `$ARGUMENTS` template matched against the message text, and `session_v2.time_viewed` (set only once OpenCode's full terminal client has displayed the session, never for `run`/`mini`/ACP/`serve`) |
| Old session files | Observed: deleted after 30 days by default (9 of 11 of this project's old sessions already gone) | Observed: compressed to `.jsonl.zst` after 7 days when the feature is enabled; nothing deletes a rollout outright | No deletion observed |
| The plan's six injected classes reaching a candidate operator message (verification 4) | All six: an instruction/environment dump and a skill body carry `isMeta`; a task notification and a cross-session message carry an `origin.kind` other than `human`; a raw supervision marker is caught by rule 1's own text check regardless of any mark | All six reach a `response_item`, but a subagent's task notification is marked `user.text` the same as a typed message (stated limit: it falls to rule 4's `unknown`, never `operator`); the rest (instruction/environment dump, skill body) carry a distinguishing `content_item_kinds` entry; supervision delivers both a cross-session reply and a scheduler event as a plain marker-prefixed prompt, caught by rule 1 | Three (instruction dump, environment context, skill body) never reach a candidate message at all: the client keeps each as a `system`/`skill`-typed row, and the reader builds a message only from a `user`-typed one. The other three (task notification, cross-session message, supervision envelope) have no shape to fixture: no supervision transport reads an OpenCode session, and a subagent's own task lives only in its own, non-root session |

A capability a client cannot support is recorded as unsupported for that
client here; it is never replaced by an instruction and reported as
equivalent.

## Limits

- The record is private and per-machine; it is never synchronized and never
  committed. A public repository's tracked files cite a reference and a
  generic paraphrase, never record text.
- A search covers only sessions the importer has already read; a slow or
  partial import, or a disabled feature, can make an empty result look like
  silence that was never there.
- Codex's prompt history is written by its TUI only; `codex exec` and a raw
  app-server client contribute no typed-prompt evidence beyond the rollout
  itself, so their user messages are `unknown` rather than `operator`.
- Claude Code's own headless (`promptSource: "sdk"`) prompt carries no
  `origin` key at all and Claude's prompt history never has an entry for it
  either, so it is `unknown`, by the same complete-history rule any other
  unmatched message of this client gets — never dropped from the store
  outright the way it once was, and never treated as inter-agent/kit text
  for lacking a client-marked origin of its own. Codex's `exec` prompt and
  OpenCode's `run` prompt carry no comparable gap: both readers already
  build a message from every user record regardless of any origin mark, so
  each already reaches the same `unknown` result through its own client's
  rule above, with nothing to recover.
- OpenCode's prompt history is small, time-free and session-free by
  construction (at most 50 entries); its origin rule falls back to session
  start time for anything the history and the plugin's own submission record
  cannot settle, and that fallback is recorded in the table above, not hidden.
- A turn's files and commands are attributed to it through the client's own
  edit/shell tool records (Claude, OpenCode) or, on Codex, the structured
  `FileChange` item an `event_msg`/`item_completed` record carries (files)
  alongside the `exec` call's own command text (commands); a subagent's own
  actions are included only where the client's files attribute them to the
  parent turn deterministically.
- A turn run from a directory outside every project (a parent, meta-repository
  directory) reaches a child project only through the files it changed; a
  turn with no attributable file write from such a directory is recorded
  nowhere, in no project's store. A relative path in an edit (a client tool
  may record one instead of an absolute path) is resolved against *that
  turn's own* working directory, never against the importer process's own
  current directory, so a relative edit from one project's session never
  leaks into whichever project happens to be the importer's `cwd` at read
  time. A file reached through a symlink into the repository — the real
  path a client's own config directory may symlink into a checkout, as
  OpenCode's does for this repository — counts as the repository's own file
  once resolved, the same as any other path; it still has to be *changed*
  (not merely read) by the turn for that turn to belong here.
- Codex's own hook payload may name a session by a segment file that
  continues an earlier one the current import run has not yet (re-)discovered
  — the turn-end/session-end hook's own targeted, single-file import,
  unlike a full `recall import`, does not walk that chain; a later full
  import re-attributes it to the chain's first segment. This affects only a
  session resumed into a new segment, immediately on its first turn after the
  resume, before any full import has run since.
