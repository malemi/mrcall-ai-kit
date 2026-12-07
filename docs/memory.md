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

One SQLite database per project — a Git repository root — under
`${MRCALL_KIT_MEMORY_HOME:-${XDG_STATE_HOME:-$HOME/.local/state}/mrcall-ai-kit/memory}`,
readable by its owner only. It holds, for every root session of the three
clients that belongs to the project: the session's client, identifier,
working directory and times; every user message verbatim, with its origin
(`operator`, `kit`, `client`, `inter-agent`, `unknown`) and, for an operator
message, a stable reference and a reconciliation state (`open`, `reconciled`,
`nothing-durable`, `imported`); each turn's final answer, the files it
changed and the commands it ran; and every compaction the session files
record. A message imported from before activation starts `imported`, never
`open`, so turning the feature on creates no backlog. Every reading command
re-imports what the client files gained first, within a bounded time; a
turn-end or session-end hook does the same for its own session only, so a
later read never has to catch up on a whole machine's history.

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
| `recall reconcile REF... --to PATH` / `--nothing` | Records where a message went, or that it carried nothing durable. Refuses a reference that is not an operator message of this project. |
| `recall status` | Store path and size, counts by client/origin/state, time of the last import, findings, each client's registration state, and each client's own retention of session files (read from the client's settings, never changed). |
| `recall import [--rebuild]` | Brings the store up to date; first use creates it. |
| `recall forget` | Removes this project's store, after confirmation (`--yes`). |
| `recall on [CLIENT...]` / `recall off [CLIENT...]` | Activation, described above. |

`--project PATH` names another project; `--all-projects` widens a search
beyond the current one. `--json` works on every reading command. A term that
is also a subcommand name is searched with `recall search WORD`. Exit status
is 0 on success, including an empty result, and 1 on a refusal or failure with
one line on standard error; a hook entry always exits 0 and logs its own
failure, which `recall status` shows.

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

## Automatic uses

`doc-check.py --startup --json` gains a `memory` member when the feature is
installed and a store exists for the repository: the project's open operator
messages, newest first, and the closing exchange of its most recent session,
inside the kit's memory envelope, bounded to 4,096 bytes for the member; what
does not fit is counted, not dropped silently. `doc-start` reports it like any
other startup fact and names `recall` for a full search, another session or
another project. A missing feature or store adds nothing; a slow or failing
`recall` adds an advisory and never fails the mechanical gate. A doc-harness
installation without the feature behaves exactly as it did before this
milestone.

After a compaction, the session is given its own operator messages back,
verbatim, with its latest checkpoint when one exists, through the event each
client offers (Claude Code and Codex); OpenCode, which has none, carries the
same text into the first prompt after the compaction record instead. The
checkpoint itself — the hand-off a session writes as its context grows — is
M3; M2 delivers only the transport that would carry it.

## Measured support

Observed natively on 2026-12-07 against the installed versions (probe
evidence under `~/.local/state/mrcall-ai-kit/memory-probes-20261207/`); "source"
means read in that version's source rather than exercised in a run.

| Capability | Claude Code 2.1.323 | Codex 0.174.0 | OpenCode 2.0.32 |
|---|---|---|---|
| Turn-end hook | Observed: `Stop` (success) or `StopFailure` (a failed turn) | Observed: `Stop`; the turn's final answer is already in the rollout when it fires | No turn-end hook; the plugin's prompt/context hooks substitute, and `session.execution.*` marks a turn ending |
| Session-end hook | Observed: fires on exit, SIGINT, SIGTERM, SIGHUP, never SIGKILL; about 1.4s to run | Observed, but not dependable: a background process sends it ~60s after the last client detaches, sometimes more than once, never after that process is killed | Not delivered for any session; killing the terminal client does not stop a turn, the background service finishes it |
| After-compaction delivery | Observed: a `SessionStart` hook with source `compact`, for a manual and an automatic compaction | Observed: the same `SessionStart`/`compact` mechanism, at the next turn after a manual compaction and inside the same turn after an automatic one | No hook after compaction; source: a synthetic message on `compaction.ended`, delivered one step late at the cost of an extra model call, is the mechanism this milestone uses |
| Hook trust | None required | Observed: an untrusted hook definition is skipped silently; the operator trusts once per hooks-file path, event, group and handler, over a hash of the command string | Source: no trust step for a plugin |
| Prompt history completeness | Observed: written by the interactive terminal only, and drops a prompt identical to the one before it — not complete even for terminal use | Observed: written by the TUI only, not by `exec`, a resumed `exec`, or a raw app-server client | Observed: written by the full TUI only, holds at most 50 entries with no session/time/directory, cleared at the next TUI start if in the old (v1) record shape |
| Origin marking in the client's own record | Observed: a typed prompt is marked `origin.kind: human`; a headless prompt is marked `promptSource: sdk` | Observed: typed and API-submitted messages share one `content_item_kinds: ["user.text"]` marking with several injected classes (supervision envelopes, the model's question-tool replies, `exec` prompts) — origin there needs the prompt-history match, not the mark alone | Observed: a command expansion and a `run` prompt are stored exactly like a typed message, with no distinguishing mark; the plugin itself, which sees prompts as submitted, is the only deterministic source for that distinction |
| Old session files | Observed: deleted after 30 days by default (9 of 11 of this project's old sessions already gone) | Observed: compressed to `.jsonl.zst` after 7 days when the feature is enabled; nothing deletes a rollout outright | No deletion observed |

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
- OpenCode's prompt history is small, time-free and session-free by
  construction (at most 50 entries); its origin rule falls back to session
  start time for anything the history and the plugin's own submission record
  cannot settle, and that fallback is recorded in the table above, not hidden.
- A turn's files and commands are attributed to it only through the client's
  own edit/shell tool records; a subagent's own actions are included only
  where the client's files attribute them to the parent turn deterministically.
