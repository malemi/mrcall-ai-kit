# Project memory (`recall`)

The `memory` feature keeps a private, per-machine record of every Claude Code, Codex and
OpenCode session a maintainer runs against a project: what the operator typed, what the session
answered, what files and commands each turn touched. One command, `recall`, searches and manages
that record the same way in every client. The record lives outside every repository and is never
committed; a public repository's own tracked files cite a reference and a generic paraphrase, never
record text.

A project is a Git repository root. A linked worktree belongs to the repository of its main
worktree. Each project gets its own SQLite database; a turn belongs to the project of its own
working directory and to every project a file it changed lies in, so a turn run from a parent
(meta-repository) directory still reaches a child repository it touched.

The record carries a model-written checkpoint, requested at roughly half the client's own
compaction window ("The checkpoint" below); it does not yet carry an automatic closure run.
`recall` covers full-text search and management of what is already stored.

## Install and activate

```sh
./install.sh --environment all --features memory --mode copy --on-exist backup --yes
```

Installation places the `recall` entry point, the store/reader package, a `recall` skill for
Claude Code and Codex, and the OpenCode plugin and command. It creates no flag, no hook, no store.
The Codex reader needs the `zstd` program to read a rollout the client has compressed.

```sh
python3 "${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/recall" on claude opencode
```

Name one or more of `claude`, `codex`, `opencode`. With no name, `recall on` activates Claude
Code and OpenCode and leaves Codex as it is: Codex is activated only by name, for the reason given
under "Measured support". `recall on` registers each client's hooks (Claude Code, Codex) or plugin (OpenCode) in
that client's own configuration, the way scope guard and verification warnings do: a foreign hook
in the same event and a foreign plugin are left untouched. The kit owns the groups it wrote:
`recall on` run again replaces them and `recall off` removes them, so a hook someone added by hand
inside one of those groups goes with it. It also writes the kit's own activation flag, `memory.on` under the kit home.
The flag holds the time of the first activation and keeps it while any client stays registered.
`recall off [CLIENT...]` reverses the registration for the named clients, every client when none
is named, and removes the flag once no client remains registered. `uninstall.sh` removes what it
installed and leaves the store; the store itself is removed only by `recall forget`.

The kit never writes Codex's own hook-trust state (`~/.codex/config.toml`). On Codex the operator
still trusts the kit's hook definitions once, in the client itself: the TUI's "Trust all and
continue" at startup, or `/hooks` to review and trust them individually. Codex records that trust
readably, in `~/.codex/config.toml` under `[hooks.state."<hooks file path>:<event>:<group>:
<index>"]` — confirmed against a real `config.toml`/`hooks.json` pair on this machine: the kit's
registered `Stop`, `SessionEnd` and `SessionStart` hooks key as `stop`, `session_end` and
`session_start` — with a `trusted_hash` and an optional `enabled`. The kit's own hook is never
assumed to sit at group `0`, index `0`: it registers alongside other Codex hooks the kit itself
also places in the same file (the scope guard's own `SessionEnd`, `auto_av`'s own `Stop`),
appended after whichever groups already exist for that event, so its own position is located by
matching its own command, never read from a fixed index (`register._owned_hook_location`): a
foreign group preceding the kit's own would otherwise have its own trust entry read and
reported as the kit's.
`recall status` (`register.codex_trust`) reads this table, read-only, for every event it
currently registers for Codex: it clears the "trust the kit's hook definitions" reminder once
every one of those events has a trust entry at all, replacing it with "trust present, current
definition match not verified" — how Codex itself derives `trusted_hash` from a hook's own
definition is not established here, so a present entry is never reported as a confirmed match,
only as not missing — and separately names any event whose own entry sets `enabled = false`.

## What it stores

For every root session of the three clients that belongs to the project:

| Record | Fields |
|---|---|
| Session | client, identifier, working directory, front end, model, first and last time |
| Message | text verbatim, origin, the rule that decided it, time; an operator message also gets a stable reference and a state |
| Turn | id, start and end time, final answer, files changed, commands run |
| Compaction | time, trigger, context size before and after where recorded, model, window |
| After-compaction delivery | one row each time the after-compaction text is handed to a session |
| Finding | an unreadable file, an unparsable line, an unfamiliar record type, or any other per-file exception a reader or the import's own write raised |

A message's **origin** is one of `operator`, `kit`, `client`, `inter-agent` or `unknown`; only an
operator message gets a **state**: `open`, `reconciled` (with a destination), `nothing-durable` or
`imported`. A message that predates the feature's activation on this machine starts `imported`, so
turning the feature on creates no backlog; a later message starts `open`.

A finding is the one record kept for the whole machine and not for a project: the import records
it for every client file it reads, whichever project that file belongs to, and `recall status`
lists them all, whichever project it is asked about. A per-file exception is always caught at
that file's own boundary and recorded as a finding; the import continues with the next file
rather than aborting the whole project. Text with a lone surrogate escape (`\ud83d`, what a
client's own JSON encoder emits for a cut UTF-16 pair) is stored with that one character replaced
by the Unicode replacement character (U+FFFD) before the write, since a lone surrogate has no
UTF-8 encoding of its own; the words around it are untouched and remain searchable, and `recall
status` never has to report it as a finding at all.

An operator message's reference is `op-` plus ten hexadecimal digits, derived from the client, the
session and the prompt-history entry it matches (or the message id when none matches). It survives
the deletion of the session's own file and a `--rebuild` of the store. `import --rebuild`
re-derives every record from the client files again; it keeps each message's reconciliation state.
Where a fresh pass cannot classify a message as the operator's, it keeps the reference and
origin the store already held: OpenCode's prompt history holds at most 50 entries, and the entry
that matched can have left it. A rebuild therefore cannot withdraw an origin the store once gave,
and, for the same reason, cannot move an already-stable reference either: a message whose fresh
pass still agrees it is the operator's, but whose own matched prompt-history entry has since
rotated out, keeps the reference it already had rather than the different one the fresh pass
would otherwise compute from no match at all. The same identity triple — client, session, message
id — does not always survive a rebuild either: a session whose own file has since been deleted is
recreated by the history-only path under its own, always-different numbering, never the original
file-sourced id; that recreated row is found by its stable reference and keeps its own
reconciliation record exactly as if the identity triple had matched directly.

**What `import --rebuild` re-derives, what it keeps, and when.** A rebuild drops and re-derives
every message, turn, compaction and checkpoint of a session whose every known file this rebuild's
own fresh pass actually read, trusting that fresh pass completely: a row the current reader would
not write -- a message kept under a retired id scheme, a record the current import excludes --
does not survive (`store._session_fully_read_this_rebuild`). A session whose own working directory
was a linked worktree later removed is re-derived this same way, not restored: its own file is
still there and still read in full; a live resolution of the now-gone worktree directory cannot
decide whether it belongs here, so the fresh pass falls back to the catalog's own recorded
`own_belongs=1` from an earlier, confident read (`importer._belongs`, the e10 fallback) to trust
it as belonging and re-derive it fresh, exactly as if the directory still existed. A session whose
catalog row never reached that confident `own_belongs=1` before its worktree disappeared has no
such fallback to trust, and is not kept by this rule either.

The moment a session's own known file is simply gone -- never replaced, nothing left on disk for
any client to read at all -- the store's previous copy of that session is restored instead: every
message (its full row -- text, origin, reference, state, `reconciled_to` -- plus its own search
entry), every turn's own final answer, files and commands, every compaction, and every
checkpoint's own hand-off text, verbatim (`store.apply_preserved_store_only_records`). A Codex
session can span several rollout files chained by the client's own `history_base`; since neither a
turn nor a message records which file produced it, this restores the WHOLE session once any one
of its files is gone this way, a stale row from a segment that is still readable included -- there
is no way to restore only the gone segment's own rows while re-deriving the readable one's.

A catalog row for a path that is simply gone, never replaced, keeps its session in this state on
every rebuild until `recall forget` derives it from nothing instead. A rollout Codex compresses
(`X.jsonl` renamed to `X.jsonl.zst`, still read the same way) counts as the same file as its plain
predecessor, never a vanished one: `store.retire_compressed_predecessor` carries the predecessor's
own `own_belongs`/`working_dir`/`status` into the successor's row -- never overwriting a value the
successor's own resolution already set -- before retiring the predecessor, so the session returns
to being fully read and trusted completely once the `.zst` file is read. `after_compaction_
deliveries` and `checkpoint_requests` keep their own records on every rebuild unconditionally,
session file present or gone, since nothing in the import ever writes either table -- only a hook
or the OpenCode plugin does, outside any import.

A session whose working directory the same fresh pass finds resolving to a different,
still-existing project, with no turn of it touching this project either, reads as a genuine move
and keeps none of the above -- the one case short of `recall forget` where a rebuild drops a
session's own prior records outright (`store._session_moved_away`). A session that only ever
belonged here by touching one of this project's own files from elsewhere, never by its own working
directory, is not a move: its own directory has always resolved elsewhere, which reads as
`status='complete'` via the touch, never `status='unrelated'`, so this never matches it. `recall
forget` followed by `recall import` derives everything from the client files alone, with no record
left to fall back to.

A Claude Code session whose own file the client has already deleted is still imported from
whatever its prompt history still holds, under the reference it would have carried had the file
still existed. Codex deletes a rollout only when asked to, so this path is Claude Code's alone. A resumed Codex session can span several physical rollout files, chained by the client's own
`history_base`; they are read as the separate files they are but stored as the one session they
represent.

A search, `session`, `open` and `status` first import what the client files gained, within a time
budget: ten seconds for these commands, 1.5 seconds for the startup text, about one second for a
hook. `show` reads what the store holds. A
first, untimed `recall import` of a whole machine's history reports progress on standard error.

**Cost.** A hook's import call stays near a second on the largest files of the maintainer's
machine: a
51 MB Claude Code session (151 messages) and a 58 MB uncompressed Codex rollout (47 messages) each
finish inside the one call that discovers them, in under a second; a 54 MB compressed Codex
rollout needs seven calls, 1.17–1.24 seconds each. A much larger live rollout costs more on its
first import: a 168 MB uncompressed one took about two seconds a call over three calls, and its
26 MB compressed form 1.2–2.5 seconds a call over nine calls. Every call makes progress, and a
later call or reading command finishes the import.

## Origin

In order, the first rule that applies decides:

| Order | Condition | Origin |
|---|---|---|
| 1 | Opens with the kit's own envelope or a supervision marker, or is already known to supervision's ledger | `kit` |
| 2 | The client marks it injected or inter-agent | `client` or `inter-agent` |
| 3 | The client marks it typed, or it matches an entry of the client's prompt history | `operator` |
| 4 | No match, in a client/front end whose prompt history is complete | `unknown` |
| 5 | No match, where no complete prompt history exists (OpenCode) and the session started after activation | `operator`, otherwise `unknown` |

A match against the prompt history is by session and by the typed text, compared after
normalising whitespace. Equal prompts in one session are told apart by their position among the
equal entries. Where the client stored a paste as a placeholder, the text around the placeholders must appear in the message in
the same order. OpenCode's history carries no session or time, so there the match is by text alone.

On OpenCode specifically: a command expansion is marked `client` by matching it against the body of
an installed command, with its `$ARGUMENTS` placeholder filled in; a `run` prompt reaches the
plugin with the same shape as a typed one, so the reader instead asks whether the session's own
`time_viewed` column shows the full terminal client has displayed it. A session it has not
displayed (a headless `run`, `mini`, ACP or `serve` session, or a very new interactive one) gets
neither the prompt-history match nor the start-time fallback: its user messages are `unknown`. An instruction dump, environment context and a skill body never reach a
candidate message on OpenCode at all — the client stores each as a `system`- or `skill`-typed row,
never a `user` one.

On Claude Code a command typed with arguments is an operator message, stored as it was typed; a
bare command and shell-mode input are not messages. On OpenCode a command's expansion is the
client's, and Codex writes no slash command to its prompt history. On Claude Code a built-in client
command typed with
arguments (a model switch, a rename, a goal and its text) is not written to the session file as a
typed prompt. It is taken from the client's prompt history and belongs to the project that entry
names. A command passed with arguments to a headless run is not typed and stays `unknown`. A
record the client flags as injected and gives no origin is not stored at all.

## Commands

Every form is invoked the same way in every client:

```sh
python3 "${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/recall" ...
```

| Form | Does |
|---|---|
| `recall [--operator] [--session ID] [--context N] TERM...` | Full-text search of the current project, newest first. `--operator` keeps operator messages only. `--context N` adds N surrounding turns with their final answers, files and commands. |
| `recall session [ID]` | One session's operator messages in order, with no query; the most recent session when ID is omitted. |
| `recall resume [ID-OR-NAME]` | The project's most recent OTHER session — on Claude Code, preferring one it can tell has stopped over one still running; by time alone on Codex and OpenCode — or, given an exact session id or an unambiguous prefix of it (at least 8 characters), that session directly, or, given a name (one or more words), the session the operator gave that name with the client's own rename command. Prints its latest valid checkpoint when it has one (otherwise says it has none), then its operator messages (after the checkpoint when it has one, every one of them when it does not) and its closing exchange with its own answer — the checkpoint never replaces these, only adds to them — followed by up to four further recent sessions (client, name, last activity, `Next`). Needs no session identifier: the asking session is excluded through whichever of `CLAUDE_CODE_SESSION_ID`/`CODEX_THREAD_ID` the running client sets in the command's own environment (not established on OpenCode either way). With no other session at all, no session by that id or name, or an ambiguous prefix (which lists the matches instead), says so and exits nonzero for the ambiguous case. |
| `recall show REF` | One operator message with its turn, by its `op-` reference. A hit that is not an operator message has no reference; `--context N` on the search shows its turn. |
| `recall open` | This project's open operator messages. |
| `recall reconcile REF... --to PATH` / `--nothing` | Records where a message went, or that it carried nothing durable; needs exactly one of `--to`/`--nothing`. Refuses a reference that is not an operator message of this project, and changes nothing at all when it does. |
| `recall status [--audit]` | Store path and size, counts by client/origin/state, the number of compactions recorded (with `--json`, each one's context size and model), after-compaction deliveries by client, each client's registration and retention of session files, time of the last import, findings, the hook log's own failure count with its most recent lines and the count still inside the startup health check's own 24-hour window, the resolved checkpoint threshold per client, the count of valid checkpoints, and any request still unanswered. `--audit` instead lists every compaction with no valid checkpoint since the previous one. |
| `recall import [--rebuild]` | Brings the store up to date; first use creates it. `--rebuild` drops and re-derives every record. |
| `recall forget` | Removes this project's store, after confirmation (`--yes`). A later `recall import` then starts genuinely from scratch. |
| `recall on [CLIENT...]` / `recall off [CLIENT...]` | Activation, described above. |

`--project PATH` names another project; `--all-projects` widens a search beyond the current one.
`--json` works on every reading command. A term that is also a subcommand name is searched with
`recall search WORD`; a leading flag of a bare search (`recall --operator TERM...`) is recognised
the same way. Exit status is 0 on success, including an empty result, 1 on a refusal or failure with one line
on standard error, and 2 on a usage error.

`recall hook EVENT --client claude|codex` (`EVENT` also `PostToolUse`; only Claude Code's
own hook is ever registered for it) and
`recall slice startup|after-compaction|compacted|checkpoint-request` are internal entry points a
hook or the OpenCode plugin calls; nobody types them by hand. A hook entry
always exits 0, whatever it is given, and writes its own failures to the store root's log instead,
which `recall status` shows: a nonzero exit from a turn-end hook reads as "the turn is not
finished" to Claude Code and Codex. That guarantee does not depend on `session_recall.py` running
at all: the registered command itself (`recall on`'s own `python3 "<entry>" hook EVENT --client
RUNTIME; exit 0`) forces the overall exit status to 0 regardless of what runs before the
semicolon — a missing or unreadable entry point, or one so old it predates the `hook` subcommand
— while still passing through whatever that command printed on its own exit, so a due checkpoint's
blocking JSON reaches the client unchanged. Every registered hook also carries an explicit
timeout (15 seconds, except `SessionEnd`'s own 1-second cap, dictated by the client rather than by
this), so a wedged call is killed rather than left to hang past what the shell trick alone could
ever cover. `session_recall.py`'s own internal exit-0 handling (`run_hook_entry`, and a dedicated
fallback when the `memory` package itself fails to import) is the defense-in-depth layer for when
the entry point is reachable but broken, not the only line of defense. **A hook registered by an
older `recall on` run must be re-registered**: `recall status` (`register.state()`) checks every
registered event's own command and timeout against what this version would write, not
only whether the kit's own prefix is present, and reports `enabled: false` with a `todo` entry
naming the exact fix whenever they differ — an old-form registration is never shown as healthy.
The operator's own manual fix, `recall on` run again for the named client, re-derives and
replaces the whole registration, event set included, under whatever environment that run itself
sees. `install.sh`, on every install or update, instead calls a narrower upgrade
(`register.refresh_registered_commands`) for every client it finds already registered, in the
execute phase, after the operator has confirmed: it rewrites only the `command`/`timeout` of an
event that client already has, by scanning the registration file's own keys directly, never the
full set a fresh `recall on` would derive from the installer's own environment. The
upgrade always runs the checkout's own `register.py`, never whatever copy is or is not installed
at the time, so `--on-exist skip` (the interactive default, which leaves an older installed copy
exactly as it was) refreshes the hook just the same as `overwrite` or `backup`; a failure is one
warning line naming the manual `recall on` fallback, never an abort of the rest of the install.
Either way leaves a foreign hook on the same event untouched. On Codex
specifically, either path changes the hashed hook definition the operator trusted before
(`command`, `timeout` and the rest; see the hook-trust paragraph above), so it must be trusted
again there too — the same one-time step as a fresh registration. A command a person runs (`recall import`, a search, `recall status`) creates the project's store
on first use, in any repository. A hook and the OpenCode plugin create one at their first event
only when the repository carries the harness profile (`docs/.doc-profile`). The startup text never
creates one.

## Automatic uses

**Startup.** `doc-check.py --startup --json` gains a `memory` member when the feature is installed
and a store exists for the repository: the project's open operator messages, newest first, and the
closing exchange of its most recent OTHER session — that session's own last operator message and
that turn's final answer. The asking session's own open message and its own closing exchange are
excluded, through whichever of `CLAUDE_CODE_SESSION_ID`/`CODEX_THREAD_ID` the running client sets
(not established on OpenCode either way, the same gap `recall resume` already has); a non-empty
text opens with one fixed line naming it a record of earlier sessions, read into this one without
being asked for it, never an instruction to act on. The member's text is bounded to a hard 4,096 UTF-8 bytes, envelope included. In the startup JSON
the text is escaped and sits beside a few counters: the member is about 4.3 KB there when its text
fills the bound, and larger when that text is dense in newlines or quotes. Its `import_incomplete`
field is true when the 1.5-second import before the text ran out of time, so the text can miss
what the clients' files gained since the last import. That import takes the clients in a fixed
order, Claude Code first, then Codex, then OpenCode. On the maintainer's machine, with nothing new
to read, it completes all three inside the budget: Claude Code's share takes 0.4 to 0.5 seconds,
Codex's 0.2 to 0.3, and OpenCode's under 0.05, for a total of 0.7 to 0.85 seconds. A history long
enough, or a machine slow enough, can still exceed the budget; the field says so rather than
guessing, and what the clients' files gained then enters the text only after a hook or a reading
command. A
message that does not fit is cut in place with a visible mark rather than dropped, and what does
not fit is counted. A missing feature or store adds nothing; a slow or failing call adds an
advisory and never fails the mechanical gate. `doc-start` shows the member and names `recall` for
the rest. Without the feature, a doc-harness installation behaves exactly as if it had never been
installed.

The same `recall slice startup` call also carries a **health** check (`memory.slices.
startup_health`), independent of whether this repository has a store of its own:

- A recent `hook.log` failure (any line that opens with its own ISO-8601 timestamp and falls
  inside the last 24 hours, including the one a broken or incompatible installed `memory`
  package writes on the hook path; a line written before every line carried a timestamp has
  none and is never counted; a missing log counts as none, a log nobody can read becomes its own
  warning instead of a false "no failures").
- A client whose own entry in the kit's per-client activation record (`recall on CLIENT`/`recall
  off CLIENT` write it; a bare `recall on` writes only the two it activates by default, Claude
  Code and OpenCode, while a bare `recall off` clears all three, Codex included, matching the
  asymmetry of registration itself described above) says `true` while its current registration
  is not fully present — total or partial, or present only in an older form (a stale command or
  timeout the operator has not yet refreshed reads `enabled: false` the exact same way as one
  genuinely missing), Claude/Codex/OpenCode alike. A client with NO entry
  yet is never reported, however this project's own store looks: a project's store is filled
  from every client's own session files on every import regardless of whether that client's
  hooks were ever registered, so it is never read as evidence of activation. Only a WRITE path
  fills in a missing entry, once, from that client's own CURRENT registration: a hook entry, an
  explicit `recall on`/`recall off` (which also fills in every OTHER client's entry, not only
  the one named), or `recall import`. Reading commands never do this — `doc-check --startup`,
  `recall status`, and every `recall slice`/`recall search`/`recall session`/`recall open` call
  read the record exactly as they found it and never write it. The two write paths that can
  reach the record without a client name — a hook's own first-ever seed and an explicit
  `recall on`/`recall off` — hold an exclusive file lock around their own read-modify-write
  cycle, so a seed racing a concurrent explicit call can never overwrite it with a stale copy;
  only the ORDER of two cycles that do not overlap decides the outcome, same as if they ran one
  after the other by hand. Before some write path has run at least once since the record last
  stopped existing, this condition reports nothing for any client it has not yet decided — and
  a client whose registration had ALREADY gone before that first write ran is seeded `false`
  then, exactly like one that was simply never activated; the two are indistinguishable from
  any evidence the check can read, and this cannot be closed with anything the code has to
  read, since no snapshot exists from before the loss — see "Limits" below.
- A session file the readers lost most or all of, recorded in the last 7 days: an unfamiliar record type or a whole file
  `recall status` already lists as a finding (minus its own benign `vanished before read`
  detail, a client's own retention deleting a file between its discovery and its read) count
  unconditionally; a file with unparsable lines counts once, never once per bad line, when it
  produced no message at all, or when at least two of its own bad lines sit on ADJACENT lines of
  the file. Each reader carries the line's own true, absolute position across however many separate reads
  reached it, never a number relative to just one read, so the count behind this rule does not
  depend on how a file was imported. OpenCode's own reader emits no finding at all except one: a
  user record whose own `text` field is ABSENT, or present but not a string (a schema change
  moving or renaming the field), is stored as an empty message, and this OpenCode finding is
  counted unconditionally too; a `text` field that is present and simply blank stays silent, a
  real and legitimate shape the real store holds examples of. A change to any OTHER OpenCode
  field (an assistant's own token or model field, a compaction record) stays invisible to this
  condition; it either keeps working or makes the whole `recall slice startup` call fail
  outright, which the existing, separate "`recall slice startup` failed" advisory already
  reports. The same narrowness applies to Claude Code and Codex: a
  change to an existing field inside an otherwise still-parseable record is silent too, on both
  clients, since neither reader validates a record's own shape beyond parsing it as JSON.

Each condition becomes one plain sentence naming `recall status` as the next step, moved into
`doc-check.py`'s own `advisories.memory` list — never left inside the `memory` member — and
silent, adding nothing at all, when none applies. An error computing one condition becomes one
more such sentence, never a raised exception, and never discards a warning a different
condition already found. `doc-start`
reproduces this advisory unchanged, the same as every other one.

**After a compaction.** The session is given its own operator messages back, verbatim, with its
latest checkpoint when one exists, bounded to a hard 8,192 UTF-8 bytes, with the same cut-and-count
rule. Claude Code and Codex deliver it through the `SessionStart`/`compact` hook, once per
compaction and right after it: inside the turn when the compaction happened there, at the next
turn after a compaction by command. On Claude Code the kit's `PreCompact` hook also prints a short
instruction for the compaction summary. OpenCode has no hook after a compaction; the plugin instead carries
the text through its `context` hook, which runs before every request of the session — computing the
text once per compaction and handing back the same bytes on every later request until the next
compaction arms a fresh one, so a provider can cache the unchanging part of the request. The cost is the text's size, at most
8,192 bytes, on every request of that session from its first compaction on. After the
host's background service restarts, the plugin asks the store once per session, through `recall
slice compacted`, whether a compaction already exists there, and arms a recompute from a positive
answer.

**Turn end and session end.** The hook imports only its own session's file. It adds no turn and
prints nothing to the model, except the after-compaction, `PreCompact` and checkpoint-request text.

## The checkpoint

When a live root session's context passes half of the point at which its client compacts
automatically, the `Stop` hook (Claude Code, Codex) or the OpenCode plugin's `context` hook asks
the session, once, for its own hand-off in the router's fixed format
([`docs/model-router.md`](model-router.md), "The hand-off"), inside an exact delimited block:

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

The request opens with the kit's own `checkpoint-request` envelope, so a client that stores it as
a `user`-role record (Claude Code's and Codex's own Stop-continuation) is never read as the
operator's message (origin rule 1). `shared/memory/checkpoint.py` holds the request text, the
delimited-block reader, and the threshold arithmetic; `shared/memory/importer.py` runs that
reader over every turn's own final answer, on every client alike, and records EVERY delimited
block it finds in the `checkpoints` table, keyed by its own turn so a re-read of the same turn
never duplicates it — a block missing one or more fields is still stored, with the missing ones
named (`checkpoints.missing_fields_json`), never discarded, and no stored row is ever deleted.

**Validity.** A stored row is read back as a real checkpoint only when it passes one further,
shared rule (`checkpoint.is_valid_checkpoint`): every one of the seven fields is present AND
carries text of its own — not empty, not a bare generic filler ("...", ".", "-", "tbd"), and not
the request's own field description (above) repeated back, whitespace and case aside. "None" and
"n/a" are real answers, never fillers — "nothing was rejected" and "nothing needs the operator"
are genuine content for `Rejected`/`Ask` — in any case and with or without a trailing period. A
field's own value is the rest of its `- Field:` line plus any lines directly below it that are
themselves indented — a real hand-off can write `- Constraints:` with nothing on that line and
the actual content as indented sub-bullets underneath, rather than crammed onto one line — up to
the first line with no leading whitespace at all, which is always either the next field or the
end of the block. The match otherwise never crosses a line break at all
(`checkpoint.py`'s own `_FIELD_LINE_RE` joins the dash, the field name and the same-line value
with `[ \t]*`, never `\s*`, which also matches a newline): an EMPTY field with no indented
continuation reads as empty, never as the text of the field that happens to follow it. A session
that quotes the request's own template verbatim leaves a row with every field's own line present
(so `missing_fields_json` alone reads `[]`) but nothing real in any of them; this rule is what
keeps that from counting as a hand-off. It is applied at READ time, against the row's own stored
`text`, not at write time, so a rebuild that re-derives the same text yields the same verdict: the
one shared function (`checkpoint.latest_valid_checkpoint`/`is_valid_checkpoint`) backs the
re-arming baseline below, the after-compaction text, `recall resume`, and `recall status`'s own
count of valid checkpoints and `--audit`. Read read-only against copies of the real stores this
machine holds (deleted after counting): 42 checkpoint rows, 39 valid, 3 rejected — all three are
81-byte rows from one session, every one of the seven fields genuinely empty; the rule rejects 0
real hand-offs.

**Threshold.** Half of "the context size at which the client compacts automatically: the model's
window, or the client's own automatic-compaction point when that is lower" (brief). Resolved per
client:

- **Claude Code**: `CLAUDE_CODE_AUTO_COMPACT_WINDOW` (environment) or `autoCompactWindow`
  (`settings.json`), bounded 100,000–1,000,000 tokens (confirmed against the installed 2.1.323
  CLI's own `--autocompact` help text); otherwise a default of 200,000 tokens (threshold
  100,000). No reader records a per-compaction window size, so there is no client-reported
  figure to prefer; this default is derived read-only (sqlite3 `mode=ro`) from the automatic
  Claude Code compactions this machine's own stores hold as of 2026-12-09 -- 63 across 12
  sessions -- the smallest of which is 202,575 tokens. 200,000 is the largest round number
  still below that smallest real reading, giving a threshold (100,000) with a 102,575-token
  margin to the smallest compaction itself — comfortably below half of even that smallest
  reading (101,287), covering the one-response lag between the hand-off firing and the model's
  own next turn landing.
- **Codex**: `model_auto_compact_token_limit` (`config.toml`) as an absolute override; otherwise
  `model_post_turn_compact_threshold_percent` (`config.toml`, default 90%) of the model's own
  context window, read live from the session's last `token_count` record (the same reading
  `codex_reader.py` already uses for a compaction's own `pre_tokens`). Both key names are
  confirmed present in the installed 0.175.0 binary's own strings. A real default-configuration
  session compacted at 516,015 tokens against a 475,000-token `model_context_window` — above the
  window itself, so this default's own 90% (427,500) is not exact, but it is still safely below
  every real trigger observed, which is the property that matters.
- **OpenCode**: the model's own configured `limit.context` minus a 10% buffer, read live by the
  plugin and passed to `recall slice checkpoint-request --opencode-model-limit N`; unresolved,
  and so never due, when the plugin cannot read it. The `context` hook's own `input.model`
  carries `{id, providerID}` directly, and the top-level `ctx.model.list()` returns every
  configured model with its own `limit.context`; matching `input.model` against that list is
  the source (an earlier method, `ctx.session.get()`'s `model` field matched against
  `ctx.client.config.providers()`, does not work on the installed 2.5.0 at all: no `model` field
  on `GET /api/session/:id`, and `ctx.client` itself does not exist on this version's plugin
  `ctx`). Proven natively WITHOUT the threshold override
  (`tests/memory_checkpoint_opencode_default_native.py`): a fixture model configured with
  `limit.context: 200000` resolves threshold 90,000 and fires for real. This machine's own real
  default OpenCode model (`opencode/big-pickle`, the real, built-in `opencode` provider) is
  present in `ctx.model.list()`'s own real catalogue with `limit.context: 200000`, so a real
  OpenCode session under default configuration resolves a real threshold (90,000) instead of
  staying unresolved; a full real-spend round trip (an actual OpenCode session reaching that
  threshold) has not been separately run for OpenCode, unlike the real-model trials run for
  Claude Code and Codex below.
- `MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS` (any client) overrides the resolution outright with
  an explicit token value.

**Re-arming.** A checkpoint is due again once the session's own live occupancy has grown by a full
threshold past whichever of these is most recent: the last recorded compaction's own post-size,
the last VALID checkpoint's own occupancy, or — immediately, with no need to wait for an answer —
the last still-unanswered request's own occupancy. That last rule is what keeps a crossing to
exactly one request: the ordinary one-response lag this design accepts everywhere (Claude Code's
own session file does not yet hold the response that just ended when `Stop` fires) would otherwise
let the very next `Stop` see the same old baseline and ask again before the first answer has had a
chance to land. The valid checkpoint's own occupancy is read with `require_tokens=True`
(`checkpoint.latest_valid_checkpoint`): the NEWEST valid checkpoint can have no recorded
`context_tokens` at all, and the baseline then keeps looking further back for an EARLIER valid
one that does, rather than falling back to raw occupancy as if no checkpoint existed for this
session at all. `shared/memory/checkpoint.py`'s own `decide`/`_latest_mark` hold this arithmetic,
driven only by plain counters and a SQLite read — no process, no socket, no model call.

**Frequency.** The re-arming step is fixed, never geometric (growth at a further multiple of
the threshold, rather than a further fixed amount, would re-arm more slowly the longer a session
runs). The brief ("The checkpoint") requires a checkpoint due again "whenever the context has
grown by THE threshold since the last checkpoint or compaction" — a fixed quantity, used
identically every time; the plan's own check 5 ("a session that grows by TWICE the lowered
threshold ... yields TWO checkpoints") assumes the same fixed step, which a geometric one would
not satisfy on its second crossing. M5, which "decides which automatic behaviours stay on by
default", is where a change to the threshold VALUE itself (not the re-arming formula) belongs;
no such change is made here.

Replayed read-only (`sqlite3 mode=ro`; `replay_checkpoint_frequency.py`) over the
automatic Claude Code compactions this machine's own stores hold as of 2026-12-09 — 63 across
12 sessions, the same figures "Threshold" above cites — the fixed-step rule shipped today gives
202 requests total, about 3.2 per growth cycle (a cycle runs from one compaction's own
post-size, or session start, to the next compaction). The heaviest session: 41 requests against
90 stored turns and 67 operator messages, roughly one extra continuation turn for every 2
operator turns; three others: 37 requests against 64 turns, 34 against 156, 26 against 94. Each
extra turn re-sends the whole context, mostly a cache read. For comparison only (not
implemented, since it would violate the brief and plan check 5 above): the same real cycles
under a geometric rule (next request due at growth 2X since the one before, not a further fixed
X) give 102 requests total, the heaviest session 19.

**Inside a turn.** Claude Code's own `PostToolUse` hook can additionally check the same
threshold after every tool call and, when due and opted in, add the request as
`additionalContext` (Claude's documented mid-turn channel) rather than waiting for the turn to
end; confirmed native, with a real tool call, loopback fixture
(`tests/memory_checkpoint_claude_posttooluse_native.py`). The hook itself is registered only
when the mid-turn opt-in is already on ("Claude's own mid-turn request is opt-in" below); a
default installation registers nothing for `PostToolUse` and pays nothing per tool call. Codex's own
installed binary contains the strings `PreToolUse`/`PostToolUse`/`Notification`/`SubagentStop`/
`UserPromptSubmit` alongside `Stop`, but a native attempt to exercise one found no genuine way in:
Codex's real tool calls go through a `custom_tool_call` named `exec` (a sandboxed JavaScript
orchestrator, observed in a real rollout: `tools.exec_command({cmd:"cat big1.txt | tail -n 1"})`),
not the generic `function_call` shape a fixture provider can produce without reconstructing that
protocol; a `PostToolUse` hook registered alongside `Stop` and fired at a fixture `function_call`
never received an event at all, but that call itself was never executed as a real tool either, so
the attempt is inconclusive rather than a confirmed absence. OpenCode's `context` hook runs before
every request of a turn, including a mid-turn one, so it already covers this case the same way it
covers the turn boundary.

**Claude's own mid-turn request is opt-in, off by default.** Whether a real model's mid-turn
hand-off actually lands where extraction looks turns out to carry a more serious risk than a
missing data point. Two real trials (`tests/memory_checkpoint_claude_real_posttooluse.py`), same
prompt, same lowered threshold, driving a real `claude-opus-5-5` session through one tool call
with the checkpoint request delivered through `PostToolUse` right after the tool result, both
got the real API refusing the turn outright: `"Opus 5.5's safeguards flagged this message ...
Details: [reasoning_extraction]"` -- no reply was ever produced to classify as compliant or not.
The Stop-based delivery has no such finding anywhere in this record: the four real crossings
below triggered no safety refusal, and two further real trials with the same prompt and request
text, delivered at `Stop` instead of `PostToolUse` (the mid-turn opt-in off), both complied with
no refusal, one valid checkpoint each. Mirroring the Codex opt-in precedent: the mechanism
stays, but the mid-turn request is never emitted unless
`MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT=on` is set; Stop's own delivery,
including inside the same session, is unaffected. `recall on claude` registers the
`PostToolUse` hook itself only when that same variable is already on at the moment it runs
("Cost per tool call" below) -- a default installation, which never sets it, registers nothing
for `PostToolUse` at all, so the client never calls the hook command for a tool call in the
first place.

**Cost per tool call.** `PostToolUse`'s own branch in `_do_hook` checks the off-switches first (a
plain env read, no file opened at all when the checkpoint cannot fire anyway), then calls
`importer.peek_live_occupancy`: a dedicated, cheap path that reads the session file alone,
through the same incremental cursor the full import already uses, never the prompt history and
never messages/turns/compactions -- `PostToolUse`'s own arithmetic needs only this session's
live token occupancy, never message classification. Measured as a real subprocess, the way
Claude Code actually runs the hook (a fresh `python3` process, same real 2.7 MB
`~/.claude/history.jsonl`, six calls each): a bare `python3 -c pass`, about 0.03s; the hook
command with the mid-turn opt-in off, about 0.09-0.11s; the hook command with the opt-in on and
genuinely deciding, about 0.12-0.22s. The gap between a bare interpreter and this script even
when it does nothing (about 0.06-0.08s) is this script's own module imports, which run
unconditionally before the off-switch check.

`register.py`'s own `claude_events()` registers `PostToolUse` only when
`MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT` is already `on` at the moment `recall
on claude` runs, so a default installation -- which never sets it -- never registers the hook at
all, and Claude Code never calls it for a tool call: the real per-tool-call cost of a default
installation is zero. Turning the opt-in on and re-running `recall on claude` registers it, at
the real ~0.09-0.22s per tool call measured above; turning it back off and re-running removes the
stale registration again.

**Off switch.** `MRCALL_KIT_SESSION_MEMORY_CHECKPOINT=off` in the process's own environment
(inherited by a hook or the plugin from the client that started it) skips every checkpoint
request unconditionally; a headless or scheduled run sets it to opt out. This is the
checkpoint's own, dedicated variable, read by nothing else in this repository -- distinct from
the opt-in model router's own, unrelated off-switch of its own shared-memory file
([`docs/model-router.md`](model-router.md), `MRCALL_KIT_SESSION_MEMORY`), which the operator's
real `~/.claude/settings.json` sets to `off` for the router's own reason: setting one has no
effect on the other. Either way, the checkpoint's own switch affects the checkpoint only —
import, search, startup and after-compaction delivery stay active under it.

**Codex's own checkpoint request is opt-in, off by default.** Of the real trials run against
Codex ("Real-model compliance" below), two still have their evidence retained on disk (one
single-exchange trial, one real-compaction run with two requests) and both recorded zero
compliance (three requests total, none answered); the other trials' own evidence is not
retained, so they are unverifiable rather than confirmed either way. The two retained trials are
enough on their own: asking anyway would cost the operator one real extra turn per crossing and
record nothing. `checkpoint.decide_from_store` is never even called for Codex unless
`MRCALL_KIT_SESSION_MEMORY_CODEX_CHECKPOINT=on` is set; the arithmetic, the request text and the
extraction stay exactly as built, so turning this on needs no other change and `recall status`
still shows Codex's own resolved threshold either way (with `enabled: false` alongside it when
the opt-in is not set).

**What a real session on this machine actually gets, per client, today.** `recall`'s own entry
point (`~/.config/mrcall-ai-kit/recall`) and the OpenCode plugin are symlinks into the primary
checkout, and Claude Code's and OpenCode's hooks are registered and activated there (`memory.on`
since 2026-12-08); Codex's are registered too, pending the operator's own hook-trust step in the
client. None of that registration is specific to the checkpoint: it is the whole `memory`
feature's own activation, done once for M2.

- **Claude Code**: an interactive session gets a real checkpoint request, at the turn boundary,
  once its context passes the resolved threshold. The default threshold is 100,000 tokens (half
  of 200,000). Unless the operator sets `MRCALL_KIT_SESSION_MEMORY_CHECKPOINT=off`, the
  checkpoint fires on a real interactive Claude Code session; the router's own
  `MRCALL_KIT_SESSION_MEMORY=off` has no effect on it ("Off switch" above). A non-interactive run
  (`claude -p`/`--print`, including every kit-launched headless script) gets no checkpoint
  request either, regardless of the threshold, unless
  `MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT=on` is set ("Headless runs" below). The
  mid-turn path (`PostToolUse`) is NOT registered by default (its own real per-tool-call cost,
  measured 0.09-0.22s the way Claude Code actually calls it, "Cost per tool call" above) and its
  own request stays off by default regardless (the safety-refusal finding above).
  `MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT=on` is read in two different places,
  at two different times, and both need it set for the mid-turn path to actually turn on: once
  by `register.py`'s own `claude_events()`, in the shell that runs `recall on claude`, to
  register the hook at all; and again by `_do_hook` itself, inside the real Claude Code
  process's own environment, every time the hook fires, to decide whether to emit the request.
  Setting it only in one of the two leaves the other half dark -- set it only for the `recall on
  claude` shell and the hook registers but never fires; set it only in Claude Code's own
  environment (for example its `settings.json` `env` block) without ever re-running `recall on
  claude` under it too and the hook is never registered to fire at all. `recall status` reports
  `enabled` by comparing the real registration against what `claude_events()` expects under ITS
  OWN environment at the moment `recall status` itself runs, the same way `recall on claude`
  does -- so this reads correctly only when the checking shell's own environment matches the one
  `recall on claude` actually ran under: registering with the opt-in set, then checking status
  from a shell that does NOT have it, gives `enabled: true` (the check only ever looks at the
  events it itself currently expects, so a leftover `PostToolUse` entry from an earlier,
  opted-in registration stays invisible to it); registering withOUT the opt-in, then checking
  status from a shell that DOES have the variable set, gives `enabled: false`, with
  `PostToolUse` missing from `registered_events` against `expected_events` -- correctly flagging
  that the hook was never wired in, even though the variable is set in the checking shell. Stop's own
  delivery needs no such switch, in any shell.
- **OpenCode**: a real session on the operator's own default model (`opencode/big-pickle`,
  `limit.context` 200,000) resolves a real threshold (90,000) and should fire for real; this is
  proven native and zero-spend against a fixture model of the same shape, not yet against a real
  OpenCode session reaching that threshold for real.
- **Codex**: stays dormant by default (two retained real trials, zero compliance): nothing
  changes for Codex unless the operator separately sets
  `MRCALL_KIT_SESSION_MEMORY_CODEX_CHECKPOINT=on`. Import, search and the after-compaction
  delivery are unaffected by any of this and keep working (confirmed native, "Real-model
  compliance" below).

**Headless runs.** A non-interactive Claude Code run (`claude -p`/`--print`) gets the same
`Stop` hook as an interactive terminal session, and, when the checkpoint fires on one, it blocks
the run the same way: confirmed native, under the headless opt-in below (every zero-spend
fixture script under `tests/memory_checkpoint_claude*native.py` drives `claude --print` and
sets that opt-in to exercise the checkpoint) -- the session's own file records
`"entrypoint":"sdk-cli"`, and the text the process prints changes from the model's ordinary
answer to the continuation's own delimited hand-off, a real effect on whatever reads that
process's stdout. By default, a non-interactive Claude Code session gets no checkpoint request
at all, regardless of the threshold: `_emit_checkpoint_request_if_due` reads the session's own
record (`sessions.front_end`, `store.session_front_end`, refreshed by the import this hook
already ran) to tell a non-interactive session apart from an interactive one -- the hook's own
input payload carries no such field directly -- and skips the request unless
`MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT=on` is set
(`checkpoint.claude_session_is_headless`/`claude_headless_checkpoint_enabled`); an interactive
terminal session is unaffected either way. Codex's and OpenCode's own checkpoints have no
equivalent gate: Codex's is already off by default entirely (above), and OpenCode's `context`
hook runs before every request of a turn regardless of which front end started the session,
with no native front-end signal established for it yet.

Once a request does fire (Claude Code: a Stop-block continuation, or, if opted in, mid-turn
`additionalContext`; OpenCode: a system part added to the next request, answered in the model's
own ordinary reply), the operator sees exactly one extra turn asking for the hand-off, then the
session continues exactly where it left off, with the original answer unaffected. Re-arming
means this repeats roughly every half-window of further growth, not on every turn (confirmed
across a real compaction on Claude Code, below). For Claude Code and OpenCode, the only way to
keep the checkpoint dormant is the off switch above, set before the client starts, or `recall
off` to remove the registration entirely.

**`recall status`** reports the threshold the resolver would use for each client (the
most recently observed window for Codex), the count of valid checkpoints, and any request still
waiting for an answer. `recall status --audit` lists every compaction with no valid checkpoint
recorded since the previous one (or since the session began, for the first).

**`/ai-new` and `recall resume` — a checkpoint on request, and continuing from it with no session
id.** Shipped as their own small slice ahead of the automatic continuity text the plan's M4 "First
deliverable" also describes (every other session the client surfaces at an ordinary start):
these two commands need no session identifier and no automatic delivery at all.

`/ai-new` (a command on Claude Code and OpenCode; `$ai-new`, a skill, on Codex) tells the running
session to write the delimited block above right now, with real content in every field — the
operator's own goal, every constraint, what is decided/rejected/done, the immediate next step,
and what needs the operator — explicitly never text a hook injected into the conversation (a
startup or after-compaction record, an environment dump, a skill body). It then tells the
operator, in one line, to start a new session (`/clear` on Claude Code, `/new` on Codex) and run
`/ai-resume <ID>`/`$ai-resume <ID>` there, with this session's own id filled in — read from
`CLAUDE_CODE_SESSION_ID`/`CODEX_THREAD_ID` by running a command, the same variable `recall
resume` itself reads to exclude the asking session (below). OpenCode exposes neither to a
command a session runs, so there the line names no id and says to run `/ai-resume` bare; the new
session still finds this one by recency alone. The command only asks for the hand-off; the
normal import at the next turn end or read still has to record it as a checkpoint — `recall
resume`'s own `_refresh` call (the same bounded top-up import every reading command already
runs) is what makes that happen before the new session asks for it, so a hand-off recorded only
after the writing session has actually ended is still found.

In Codex, the hand-off can appear in assistant commentary while the final
answer contains the resume instruction. The importer keeps a valid commentary
checkpoint across incremental reads and preserves the closing answer. When both
messages carry a valid hand-off, the final answer takes precedence. Both bare
`$ai-resume` and an explicit ID use this rule. When the selected session's
rollout was indexed by an older reader, resume replays its checkpoints and
leaves the rest of the index intact. File reads and decompression can take
the replay past its cooperative parsing deadline.

`recall resume [ID-OR-NAME]` (and the matching `/ai-resume` command on Claude Code and OpenCode,
`$ai-resume` skill on Codex) is the other half: with no argument, it takes the project's most
recent OTHER session, full stop — "the most recent other session of the project" (plan), never
only one that happens to hold a checkpoint, so a session that never ran `/ai-new` is still the
one resumed rather than skipped in favour of an older, stale hand-off. A single-token argument is
tried first as a session id (`store.find_session_by_id`) — an exact match at any length, or an
unambiguous prefix of at least 8 characters, matched within the project across every client —
before falling back to a name match, since a real session id never contains a space; a prefix
matching more than one session raises a refusal naming every match, the same single path every
other CLI error already uses, rather than guessing. On Claude Code, a session a
per-process `$CLAUDE_CONFIG_DIR/sessions/<pid>.json` file still names a pid for is preferred
LAST among the candidates — "prefer a session known to have stopped over one still running" —
falling back to the newest running one only when every candidate is confirmed running; on Codex
and OpenCode, where no such signal is read, selection is by time alone. A session counts as
running (`claude_reader.session_running`) only when that pid is alive AND its live
`/proc/<pid>/stat` start time matches the `procStart` the file itself recorded — liveness alone
cannot tell a session's own original process from a LATER, unrelated process the kernel has
since reused that exact pid for, which would otherwise hide the very session that stopped; when
either start time cannot be read, liveness alone decides. Given a name
(one or more words — `find_session_by_name`'s own query excludes the asking session itself, so a
newer session that merely copied an older one's name, Claude Code's own behaviour right after
`/clear`, never masks the real, older match), it finds the session the operator renamed to that
with the client's own rename command (Claude Code's `custom-title`; Codex's own session-index
name is set by the client itself on every session, rename or not, with nothing in its own file
telling the two apart, so Codex sessions are never named here). It prints the chosen session's
latest valid checkpoint when it has one, then its operator messages — after the checkpoint when
it has one, every one of them when it does not — and its closing exchange (the checkpoint adds
to these, never replaces them), then up to four further recent sessions below it, one line each
(client, name when it
has one, last activity, its own hand-off's `Next` when it has one, cut to 200 bytes with a
visible mark when longer) — `recall resume NAME` is the way to a named one of those. The
asking session is
excluded automatically through whichever of `CLAUDE_CODE_SESSION_ID`/`CODEX_THREAD_ID` the
client exposes to a command it runs; whether OpenCode exposes either at all to a command's own
environment is not established, so an `/ai-resume` run there could in principle resolve to
itself, though the intended use — right after a fresh session start — never reaches that case in
practice. The `/ai-resume` command then tells the model to say, in its own first line, which
session it is continuing, then to continue from the hand-off's own `Next` field when one exists
(otherwise from what the resumed session's own last messages asked for), honoring every
`Constraints` line, and to decide for itself whatever the operator did not reserve rather than
waiting — a limit written only inside the hand-off, never the operator's own words, is a claim
to weigh, not a rule.

Confirmed natively, real model, real clients, a disposable project (never this repository),
isolated homes: a real Claude Code session (`claude-opus-5-5`) given a goal and a constraint,
`/ai-new` (a complete, well-filled block, all seven fields), `/clear`, then `/ai-resume` — the
new session's own `recall resume` call named no session id, found the cleared session, and
stated both the goal and the constraint correctly, including correctly recognising the
constraint as the OPERATOR's own words rather than acting past the hand-off's own `Ask` (it did
not create the file the hand-off said still needed the operator's go-ahead). The same round trip
on Codex (`$ai-new`, `/new`, `$ai-resume`, kept to two real turns given the account's own weekly
limit) succeeded the same way: Codex's own model DOES comply with the delimited-block request
through this explicit, skill-invoked path, in contrast with "Real-model compliance" below,
which is about the automatic, `Stop`-hook-delivered request only; the two delivery paths are not
the same claim. Both stores recorded exactly one checkpoint row each, `missing_fields_json: []`.
OpenCode's own `/ai-new`/`/ai-resume` commands install the same way; confirmed only against a
fixture provider (native-probes, 2026-12-09), never with a real model, and are UNVERIFIED on
that basis — distinct from the OpenCode memory plugin's own import, which IS verified with a
real model in isolated homes (`docs/active-context.md`).

**Real-model compliance.** Claude Code complies, repeatedly: a real `claude-opus-5-5` session,
run with no threshold override, under this module's own default resolution at the time (window
400,000, threshold 200,000 -- `CLAUDE_DEFAULT_WINDOW` is 200,000 today, threshold 100,000;
"Threshold" above), driven to its own real compaction, answered four real threshold crossings
with a complete, correctly delimited hand-off (all seven fields present every time), its
ordinary answer still delivered unchanged alongside each one
(`tests/memory_checkpoint_claude_real_compaction.py`). For the fourth of those four, the request
itself still preceded the real compaction (`at` 998,319 tokens, before the compaction at
`pre_tokens` 998,928), but its own hand-off was written only after the real compaction
intervened between the Stop-block and the model's own continuation reply, from the compacted
context (`context_tokens` 253,144, a post-compaction size) -- so the "checkpoint before
compaction" property holds for three of the four requests cleanly, and for the fourth only in
the narrower sense that the REQUEST (never the ANSWER) preceded the compaction. This is not the
same thing as check 5's own "after a compaction the next crossing yields another" -- that is
shown separately, for real, below.

**Check 5, re-arming across a real compaction, shown for real.**
`tests/memory_checkpoint_claude_real_compaction_twice.py` drove a
real `claude-opus-5-5` session, `CLAUDE_CODE_AUTO_COMPACT_WINDOW=150000` (a real client setting,
not the kit's own override), through TWO real automatic compactions in 17 turns. A first,
coarser attempt (the real client minimum window, 100,000, with ~40,000-token turns) reached both
compactions inside the first three turns without ever showing re-arming: each turn's own growth
raced past both the checkpoint threshold and the real compaction point before any `Stop` call
landed in between to observe the crossing -- a real limit of a Stop-only checkpoint against fast,
coarse growth, worth recording on its own. Finer turns (~8,000 tokens each) gave the real
compaction time to land between two Stop calls: the first checkpoint request (`context_tokens`
81,224, threshold 75,000) was answered before the first real compaction (`pre_tokens` 116,769,
`post_tokens` 9,330); a SECOND checkpoint request (`context_tokens` 95,896) was then recorded
genuinely AFTER that first compaction, re-armed from its own 9,330-token post-compaction
baseline, and was itself answered (`context_tokens` 96,733) before the second real compaction
(`pre_tokens` 118,197, `post_tokens` 9,477). Both hand-offs were complete (`missing_fields_json:
[]`). Re-arming after a real compaction is confirmed, natively, for real, on Claude Code.

Codex does not comply, on the evidence actually retained, through the AUTOMATIC `Stop`-hook path
this subsection is about. A model-INVOKED skill asking for the same delimited block is a
different claim and does comply, confirmed natively: "`/ai-new` and `recall resume`" above. Three
request wordings were tried against the automatic path: the plain ask, which is the one SHIPPED
text itself (the "your response is not finished" completion framing); a "this is a direct
instruction, not background context" framing;
and the same with `model_reasoning_effort="high"`. Of the real trials, two still have their evidence
retained on disk: one single-exchange run against the shipped text
(`tests/memory_checkpoint_codex_real_model.py`, one request, not answered) and the real
default-configuration compaction session below (two requests, neither answered). The other
single-exchange wordings' own evidence is not retained, so they are UNVERIFIABLE, not
confirmed either way. Both retained runs recorded zero compliance (three requests total, none
answered) — enough on its own, with the real-compaction run's own non-compliance repeated inside
a genuine long session reaching an actual compaction, to support the opt-in decision above, even
with the other wordings' own evidence gone. Codex's own rollout shows why its own item type
differs from Claude's: a `Stop` hook's `reason` arrives as a distinct conversation item, `type:
"HookPrompt"`, delivered to the model wrapped in `<hook_prompt hook_run_id="...">` with its
content HTML-escaped; the reader already marks it `client`-origin, never the operator's, which
stays correct regardless. Whether the model treats a `HookPrompt` item as advisory rather than a
live instruction by its own design, or simply did not engage with this specific ask, the retained
trials do not distinguish; this is recorded as a client limitation of the installed Codex 0.175.0,
not chased with a further trial. The kit's own
completion-check feature delivers its own nagging text through this exact same `Stop`-block path
on Codex; its own native tests are fixture-only (`tests/completion_stop_native.py`,
`tests/mandate_completion_native.py`, `tests/runtime_completion_native.py`, each `paid: False`),
so whether a real Codex model acts on THAT text is a separate, open question this work did not
settle either way — named here because it shares the exact delivery path this finding is about,
not because this work touched that feature.

## Measured support

Observed against the versions named, on the maintainer's machine in December 2026. "Native"
means exercised in a run of the client, "source" means read in that version's source, "not
established" means neither.

| Capability | Claude Code 2.1.323 | Codex 0.175.0 | OpenCode 2.5.0 |
|---|---|---|---|
| Turn-end hook | Native: `Stop` on success, `StopFailure` on a failed turn; both registered | Native (generic hooks): `Stop` fires in `exec`, the TUI and an app-server client; the kit's own registered hook, re-observed by the addendum, has run only from the TUI; the final answer is already in the rollout when it fires | Native: no turn-end hook exists; the plugin imports on `session.execution.succeeded` and `interrupted` (observed) and on `failed` (read in the source) instead |
| Inside a turn (M3) | Native: `PostToolUse`'s own `additionalContext` output, confirmed against the installed CLI's documentation and against a real model's own API, which reached the request both real times it was tried; neither reply was produced to classify as compliant or not, so a real mid-turn hand-off landing where extraction looks is not established. The real request itself is opt-in, off by default, after both real trials reproduced the real API refusing the turn outright (`[reasoning_extraction]`) | Not yet confirmed native for a mid-turn output; the checkpoint request reaches it at the `Stop` boundary only | Native: the `context` hook already runs before every request of a turn, mid-turn included, so no separate mechanism is needed |
| Resolved checkpoint threshold (M3) | Env `CLAUDE_CODE_AUTO_COMPACT_WINDOW` or `settings.json`'s `autoCompactWindow` (both confirmed present in the installed binary's own strings, bounded 100k–1M by its own `--autocompact` help text); otherwise a default (200,000) derived read-only from the automatic compactions this machine's own stores hold (63, "The checkpoint", "Threshold") | `config.toml`'s `model_auto_compact_token_limit` or `model_post_turn_compact_threshold_percent` (both confirmed present in the installed binary's own strings), otherwise 90% of the session's own last observed context window | The model's own configured `limit.context` minus a 10% buffer, read live by the plugin through `ctx.model.list()`; confirmed native, without the threshold override, against a fixture model, and the real default model (`opencode/big-pickle`) is present in the same real catalogue with a resolvable limit |
| Session-end hook | Native: fires on exit, SIGINT, SIGTERM, SIGHUP, never SIGKILL; about 1.4s to run | Native (generic hooks), not dependable: a background process sends it ~60s after the last client detaches, sometimes more than once, never after that process is killed; the kit relies on `Stop` and on import at read time instead | Native: not delivered for any session; killing the terminal client does not stop a turn, the background service finishes it |
| After-compaction delivery | Native: a `SessionStart` hook with source `compact`, for a manual and an automatic compaction | Native: the same `SessionStart`/`compact` mechanism, at the next turn after a manual compaction (not re-observed by the addendum, no manual compaction ran there) and inside the same turn after an automatic one (re-observed by the addendum, through the kit's own corrected hook); re-confirmed on 0.175.0 by M3's own diagnostic, across two further real automatic compactions on the interactive TUI, no regression from 0.174.0 | Native: the `context` hook's own system part, computed once per compaction and resent on every later request, including across the background service restarting |
| Hook trust | Source: none required | Native (generic hooks): an untrusted definition is skipped silently; the operator trusts once per hooks-file path, event, group and handler, over a hash of the hook's definition: event, matcher, command, timeout and its other fields | Source: no trust step for a plugin |
| Prompt-history completeness | Native: written by the interactive terminal only; drops a prompt identical to the one before it | Native: written by the TUI only, not by `exec`, a resumed `exec`, or a raw app-server client | Native: written by the full terminal client only; holds at most 50 entries, with no session, time or working directory |
| Origin marking in the client's own record | Native: a typed prompt is marked `origin.kind: human`; a headless prompt is marked `promptSource: sdk` | Native and source: typed and API-submitted messages share one mark with several injected classes, so origin needs the prompt-history match, not the mark alone | Native: a command expansion and a `run` prompt reach the plugin's own hook with the same shape as a typed prompt; an installed command's own on-disk template and `session_v2.time_viewed` are what the reader uses to tell them apart |
| Injected text excluded before origin runs | Native: an instruction/environment dump and a skill body carry `isMeta`; a task notification and a cross-session message carry another `origin.kind` | Native and source: the same classes carry a distinguishing `content_item_kinds` entry, except a subagent's own task notification, marked the same as a typed message and left `unknown` | Native: three of six classes never reach a candidate message — stored as `system`/`skill`-typed rows, never `user` — and the other three have no shape to test: no supervision transport reads an OpenCode session, and a subagent's own task lives only in its own session |
| Old session files | Native: deleted after 30 days by default | Native and source: compressed to `.jsonl.zst` after 7 days when a feature is on or a request asks for it; deleted only by an explicit delete | Native: no deletion observed |

On Codex, the trust row above rests on a generic hook harness built for the probe, not the kit's own
registered hook. The Turn-end-hook and After-compaction-delivery rows above are also observed
with the kit's own corrected hook command, in an isolated `CODEX_HOME`, all on the installed 0.174.0
(confirmed by each rollout's own `cli_version`): a kill after a task and a correction returns both
through `recall --operator`, with origin `operator`; a session driven past a lowered compaction
point, after two automatic compactions (no manual one ran), is asked for an earlier constraint and
its token and answers both correctly, with nothing added to the store by the compaction's own
replay of the prompt it compacted away; and a fresh Codex session reads a correction another client
recorded, and a fresh session in another client (one of the two over the TUI, the other headless)
reads one Codex recorded, each citing the reference (the M2 plan's addendum, 2026-12-09). The
delivery itself is observed right where the design calls for it, a developer-role item sitting
right after each compaction record; what the run cannot show is that the correct answer came from
that delivery rather than from Codex's own compaction, which keeps the same message verbatim in the
history it hands back. The Session-end row's own timing (the ~60s daemon delay, never after a kill)
rests on the earlier generic-hook probe alone; the addendum did not re-time it. A background
self-update to 0.175.0 landed after these checks completed; two further turns resuming the killed
session ran on 0.175.0, where the kit's `Stop` hook ran (`hook/completed` at 11:02:55 and 11:04:31)
but no compaction fired, so the `SessionStart`/`compact` delivery stays unobserved on 0.175.0, the
version installed and the one activation runs on. Resuming the same session,
once while its rollout was still plain and once after compressing it by hand the way the client
does after seven days, kept the same file and session id both times, with the hook storing under
that one session on each turn; the multi-file chain the reader's own code anticipates, a
`_<segment>` filename suffix chained by a `history_base` reference, was not produced by either
resume, so a native run still has not shown it. The Codex rollout reader is a separate question,
verified against real rollout files independent of the hook question. A bare `recall on` still
leaves Codex out by design (`register.py`'s `NAMED_ONLY`); Codex is activated only by naming it,
`recall on codex`. On the maintainer's machine it is activated: `recall status` shows Codex
`enabled`, with only the operator's one-time trust of the kit's hook definitions inside the Codex
client still open. On a machine where only the bare form ran, the Codex record fills when a
command reads it, and a Codex session receives no text after a compaction.

The default-configuration compaction check above (`codex exec`/`exec resume` throughout, never
the interactive TUI) records nothing in `after_compaction_deliveries`: `exec`'s own prompts
carry no typed-prompt evidence at all (this document's own "Measured support" table,
"Prompt-history completeness"), so every message in that session is `origin=unknown`, never
`operator` — the one origin `after_compaction_slice`'s own query selects. This is a consequence
of that check's own test method, not of the client: a dedicated diagnostic (the same low
`model_auto_compact_token_limit` the M2 addendum used on 0.174.0) against the real interactive
TUI on 0.175.0 finds the feature working exactly as designed -- `SessionStart` fires with
`source="compact"`, the hook runs clean, and its own stdout is the full
`<mrcall-kit-memory kind="after-compaction">` text carrying the session's own real,
`operator`-origin messages — confirmed twice, across two real automatic compactions in the same
session.

A capability a client cannot support is recorded as unsupported for that client; it is never
replaced by an instruction and reported as equivalent.

Codex is at 0.175.0 and OpenCode at 2.5.0 (Claude Code stayed at 2.1.323). The OpenCode plugin's
own events (`session.execution.succeeded`/`.failed`/`.interrupted`, `session.compaction.ended`)
are absent from the version published for `@opencode-ai/plugin`'s own typed `Hooks`/`Event`
interfaces, which instead name `session.idle` and `session.compacted`; the installed 2.5.0
binary still accepts and fires the OLDER names through `ctx.session.hook`/`ctx.event.subscribe`
(confirmed native, `tests/memory_opencode_native.py`). The published type package is therefore
not a reliable source for what this plugin API still accepts; a native run against the actual
installed binary is.

## Limits

- The record is private and per-machine; it is never synchronised and never committed. A public
  repository's tracked files cite a reference and a generic paraphrase, never record text.
- A search covers only sessions the importer has already read; a slow or partial import, or a
  disabled feature, can make an empty result look like silence that was never there.
- Codex's prompt history is written by its TUI only; `codex exec` and a raw app-server client
  contribute no typed-prompt evidence beyond the rollout itself, so their user messages are
  `unknown` rather than `operator`.
- Claude Code's own headless (`promptSource: "sdk"`) prompt carries no `origin` key and no
  prompt-history entry either, so it is `unknown`, the same as any other unmatched message of a
  client with a complete history.
- A prompt that a program types into a client's terminal is classified exactly as a person's typed
  prompt, so it is stored as the operator's wherever a person's would be. The native checks of this
  feature typed theirs through a terminal multiplexer, and on all three clients the store holds the
  prompts of the check that kills a session as the operator's. Claude Code marks such a prompt typed
  and writes it to its prompt history exactly as it does for a person, so nothing in its files tells
  the two apart.
- OpenCode's prompt history is small, time-free and session-free by construction (at most 50
  entries); for a session the terminal client has displayed, a message that matches no entry is the
  operator's when the session started after activation, and nothing else tells a typed prompt from
  another one there.
- A turn's files and commands come from the client's own edit/shell tool records (Claude, OpenCode)
  or, on Codex, a structured `FileChange` item alongside the `exec` call's own command text; a
  subagent's own actions are included only where the client's files attribute them to the parent
  turn deterministically.
- A turn run from a directory outside every project reaches a child project only through the files
  it changed; one with no attributable file write from such a directory is recorded nowhere.
- On OpenCode, a delivery made after the client's background service restarts adds its own
  delivery row even for a compaction already delivered before the restart: the plugin's in-memory
  state does not survive the restart, so it recomputes and redelivers once per session rather than
  once per compaction in that case.
- Claude Code's own default auto-compact window (200,000 tokens, used only when neither the
  environment nor `settings.json` sets one) is derived read-only from the automatic compactions
  this machine's own stores hold (63, across 12 sessions, as of 2026-12-09; "The checkpoint",
  "Threshold"), not from a client-reported window (no reader records one); `recall status`
  marks its source `default-native-200k`.
- A checkpoint's own occupancy is read one response behind on Claude Code, the same lag the
  after-compaction text already tolerates: at the `Stop` that first crosses the threshold, the
  client's own session file does not yet hold the response that just ended, so the request can
  fire up to one extra turn late. The re-arming rule keeps this to exactly one request per
  crossing regardless.
- OpenCode's checkpoint threshold is unresolved, and so never due, whenever the plugin's own
  best-effort read of the model's configured context limit fails or the installed client's
  provider catalogue does not carry it for the session's own model.
- OpenCode's `context` hook waits on a `python3` subprocess (the import/slice call) before every
  model request, measured 0.15-0.19s against the fixture store, bounded at 5s (`opencode/
  plugins/memory.ts`'s own `RUN_TIMEOUT_MS`, matching `shared/scripts/doc-check.py`'s own
  `MEMORY_SLICE_TIMEOUT`), after which the process is killed and the call resolves as if it had
  failed outright (empty text, nothing injected) rather than hanging the turn.
- The startup health check warns only inside a harness repository: `doc-check.py --startup` is
  the one caller, and a repository without `docs/.doc-profile` never runs it at all, so a client
  or finding problem on the maintainer's machine gets no warning through a repository that lacks
  the profile, even though the three signals it reads are themselves machine-wide.
- Whether the operator has trusted the kit's own hook definitions inside Codex is not covered by
  the STARTUP HEALTH CHECK (`memory.slices.startup_health`, surfaced through `doc-check.py
  --startup` and `doc-start`): it never reads Codex's own trust table, so a Codex hook or plugin
  registration going missing is the one condition it can still see there -- an untrusted-but-
  registered Codex hook reads as healthy through THIS check. `recall status`, separately
  ("Install and activate" above, `register.codex_trust`), reads Codex's own `config.toml`
  read-only and clears its reminder once every registered event has a trust entry, though it
  still cannot confirm that entry's own `trusted_hash` actually matches the current hook
  definition -- how Codex computes that hash is not established here.
- The per-client activation record (`memory-activated-clients.json` in the kit home) answers
  nothing for a client it has no entry for -- not a false warning, but not a detected loss
  either -- until one of the three WRITE-capable paths next runs and fills it in from that
  client's own current registration: a hook entry, an explicit `recall on`/`recall off`, or
  `recall import`. Reading a slice, `recall status`, or `doc-check --startup` itself never fills
  it in, however many times they run. On any installation this check is new to, that first write
  has not happened yet for a client nothing has touched since.
- **A loss that races the very first write is permanently unrecoverable, not merely delayed.**
  If a client's registration is already gone by the moment the FIRST write-capable path ever
  seeds its entry, that entry is written `false` -- the same value a client that was simply
  never activated gets. From then on this check is silent for that client until the operator
  runs `recall on <client>` by hand, exactly as if nothing had ever been lost. There is no
  evidence inside this machine that tells the two cases apart: the kit's own `memory.on` flag
  only says the FEATURE was activated for at least one client at some point, never which one,
  and the hooks present for the OTHER clients say nothing about this one either. No snapshot
  exists from before the loss for any future version of this check to read.
- A session-file finding beyond `unparsable-line`, `unfamiliar-record-type`, `unreadable`, and
  OpenCode's own absent-or-non-string-`text` case is invisible to this check entirely: a Claude
  Code or Codex record that still parses as JSON but has a field renamed or moved inside it, and
  any OpenCode record change other than a user message's own `text` field going missing, are
  silent.
- A Claude Code session renamed before this feature's own `name` tracking existed gets its name
  only after `recall import --rebuild`: an ordinary, incremental import resumes each file from
  where its own cursor already stopped, and a `custom-title` line that cursor has already passed
  is never read again on its own. `recall resume NAME` cannot find such a session until a
  rebuild has run once.
