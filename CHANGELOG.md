# Changelog

Versions are `MAJOR.MINOR.PATCH` with the major equal to the harness protocol
(`HARNESS_VERSION` in `shared/scripts/doc-check.py`); the rule and the release
command are in [`docs/documentation-harness.md`](docs/documentation-harness.md),
section "Releasing". Each released section below is the body of its GitHub
Release, after an optional first line naming the commit.

## Unreleased

- The `memory` feature's startup orientation gains a health advisory: a recent hook-log failure,
  a client whose own per-client activation record says it is on while its current registration
  is not fully present, or a session file the readers lost most or all of, each becomes one
  plain sentence naming `recall status` in `doc-check.py --startup`'s own `advisories.memory`,
  silent when none applies and detailed, with its exact rules and limits, in `docs/memory.md`.
  `recall status` also reports the hook log's own recent-failure count alongside its existing
  fields.
- Fix defects eight independent reviews of the `memory` feature found that could stop a session
  or lose data, or misattribute one project's record to another. A registered hook's own
  command now ends with `; exit 0`, so the client always sees a clean exit even when the script
  it names is missing, unreadable, or an older revision — the one failure no code inside that
  script could ever catch — while a due checkpoint's own blocking JSON still reaches the client
  unchanged; every hook also gets an explicit timeout. `recall status` now reports a registered
  hook as not enabled when its own command or timeout is an older form than this version would
  write, naming the exact fix. An install or an update of the kit refreshes an already-registered
  client's hook command/timeout in place, in the execute phase, only after the operator has
  confirmed — a declined install changes nothing. The refresh always runs the checkout's own
  current `register.py`, never whatever copy is or is not already installed, so it behaves the
  same on every `--on-exist` path: `skip` (the interactive default) leaves the installed files
  alone but still refreshes the hook commands they already have; `overwrite` and `backup` refresh
  after replacing the files. It touches only the events that client already has, never the set, so
  an unrelated install never silently drops an operator's own opted-in `PostToolUse` hook; on
  Codex, either this or the operator's own manual `recall on` changes the hashed definition, which
  then needs the operator's trust again. The refresh never aborts the install: a failure is one
  warning line naming `recall on <client>` as the manual fallback, and every later step, including
  scope-guard and verification-warnings registration, still runs. `uninstall.sh` no longer lets a
  `recall` run's own
  `__pycache__` make it skip unregistering the hooks before removing the entry point they point
  at, and its own digest excludes `__pycache__` outright. A broken or incompatible installed copy
  of the `memory` package can no longer make a hook process raise uncaught. One unreadable or
  malformed session file is now a finding rather than an abort: a lone surrogate escape in stored
  text (a cut UTF-16 pair) is replaced with the Unicode replacement character before the write,
  text around it stays searchable, and any other per-file exception is caught at that file's own
  boundary so the import continues with the next file. A session's own catalog row now separately
  records whether its working directory itself was ever confirmed to belong to a project
  (`files.own_belongs`), backfilled for a row an earlier version of the kit already wrote, so a
  worktree's later removal can still be recognized — without that evidence ever being confused
  with a session that merely touched one of the project's files, or one whose read was cut short
  — on a machine that already has a catalog, not only a freshly created one. `import --rebuild`
  now trusts its own fresh pass completely for a session every known file of which it actually
  read this round (not merely one, since a Codex session can span several rollout files under
  one id): a message, turn, compaction or checkpoint the current reader would not have written
  (a retired id scheme, a record a later reader fix now correctly excludes) no longer survives by
  being restored from before, matching the "drops and re-derives every record" promise this had
  already held for turns, compactions and checkpoints since round 2 but not, until now, for
  messages. The moment even one known file of a session could NOT be read this round — its file
  is gone, or a linked worktree keeps it from resolving, including a session run from a parent or
  meta-repository that only ever belongs by touching a project's own files, whose working
  directory permanently resolves elsewhere — the store's previous copy still matters: it keeps a
  message's own
  stable reference and reconciliation record when the fresh pass still reproduces that message
  itself (even under a different id, or with its matched prompt-history entry since rotated out),
  and restores the full message row and its own search entry, any origin, when the fresh pass does
  not reproduce it at all — the same guarantee a turn's own final answer, files and commands,
  every compaction and checkpoint already had. Neither a turn nor a message records which of a
  multi-segment Codex session's own files produced it, so while even one segment's file stays
  unreadable the WHOLE session's snapshot keeps being restored on every rebuild, segments still
  readable included — a stale row from a readable segment the fresh pass does not currently
  reproduce (a retired id scheme, a now-excluded record) is restored right along with the gone
  segment's own rows, suspending the stale-row cleanup for the whole session until every segment
  is readable again; a path that is simply gone, never replaced, keeps its session in this state
  forever, short of `recall forget`. A rollout Codex compresses rather than deletes (`X.jsonl`
  renamed to `X.jsonl.zst`, still read normally) is the one case this does not apply to: the old,
  now-unreachable `X.jsonl` catalog row is retired the moment its `.zst` successor is read, so a
  compressed session returns to being fully re-derived and trusted completely, same as one whose
  file never moved — carrying the predecessor's own `own_belongs`/`working_dir`/`status` into the
  successor's own row first, never overwriting a value the successor's own resolution already
  set, so a session whose linked worktree was removed before Codex later compressed its rollout
  (the usual order) keeps the one recorded evidence its own fallback above rests on, instead of a
  plain delete losing it and a rebuild dropping the session outright. An after-compaction
  delivery and a checkpoint request keep their own
  guarantee unconditionally either way, since the import never writes either at all. None of this
  applies to a session this SAME rebuild's own fresh pass read and
  found has genuinely moved to a different, still-existing project. A `--rebuild` of the same
  project started from two processes at once now takes an exclusive lock around dropping and
  recreating the tables, so a second one blocks cleanly instead of racing a second drop into the
  middle of the first's own fresh import. A session started in a parent repository whose first read is cut
  by the time budget is now marked resumable rather than permanently unrelated
  to a child project it later touches.

## v9.10.0 — 2026-12-09

- The Codex reader gives a message that carries no id, as rollouts of older
  clients do, a stable derived id; before, the first such message stopped the
  project's import.
- Add the checkpoint to the `memory` feature: when a live session's context passes half of its
  client's own compaction point, Claude Code and Codex ask it once, at a turn boundary or (Claude
  Code, opt-in) inside a turn after a tool call, for its own hand-off in the router's fixed
  format; the OpenCode plugin asks through its existing `context` hook, reading the model's real
  configured context limit. The hand-off is extracted from the turn's own answer and recorded,
  never into a tracked file; it is never requested twice for the same crossing. `recall status`
  reports the resolved threshold per client and any request still unanswered; `recall status
  --audit` lists a compaction with no checkpoint since the previous one.
  `MRCALL_KIT_SESSION_MEMORY_CHECKPOINT=off` (its own dedicated variable, never the model
  router's own `MRCALL_KIT_SESSION_MEMORY`) or `MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS`
  override the default per machine. Claude Code's own default window (200,000 tokens) is derived
  read-only from the real automatic compactions this machine's own stores hold; real sessions
  confirm Claude Code complies with the request, including re-arming correctly across two real
  automatic compactions in one session. Codex's own checkpoint request is opt-in and off by
  default (`MRCALL_KIT_SESSION_MEMORY_CODEX_CHECKPOINT=on`): the retained real trials recorded
  zero compliance, a recorded client limitation rather than a missed activation; Codex's own
  import, search and after-compaction delivery are unaffected and confirmed working, including
  on 0.175.0. Claude Code's mid-turn (`PostToolUse`) request is also opt-in and off by default
  (`MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT=on`): two real trials found the real
  API refusing the turn outright instead of answering; `recall on claude` registers the hook
  itself only when that same opt-in is already on, so a default installation pays nothing per
  tool call. A non-interactive Claude Code run (`claude -p`/`--print`) gets no checkpoint request
  either, regardless of the threshold, unless
  `MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT=on` is set, so a headless script's
  printed output no longer changes from the model's ordinary answer to the hand-off block; an
  interactive terminal session is unaffected. OpenCode's own `context` hook, which already waits
  on a `python3` subprocess before every model request, is now bounded at 5 seconds
  (`opencode/plugins/memory.ts`'s own `RUN_TIMEOUT_MS`) so a stuck process cannot hang a turn.
  Claude Code's and OpenCode's hooks are already active on the maintainer's machine, so this is
  not dormant by default once installed. See [`docs/memory.md`](docs/memory.md), "The
  checkpoint".

## v9.9.0 — 2026-12-09

- The import that precedes the startup text has 1.5 seconds instead of 0.3,
  so it completes for all three clients on a long history instead of stopping
  inside the first one.
- `recall session` and `recall open` print a readable time instead of a raw
  number of seconds.
- `recall on`, `off` and `status` find Codex's hooks file under `CODEX_HOME`
  when that variable is set, as the client does.
- `check_dead_links` now reports a link whose target is outside every Git
  repository, or whose repository both ignores it and does not track it —
  existing on disk is no longer enough for either case, so a stray gitignored
  file no longer passes in the one checkout that happens to hold it. An
  ordinary untracked-but-not-ignored target, such as a new brief or plan a
  session links before its first `git add`, keeps passing. The owning
  repository is found by walking upward from the target's own path, so a
  target inside a nested gitignored sub-repo is judged against that
  sub-repo's own ignore rules, in one batched `git check-ignore` call per
  repository; a checked repository with no `.git` at all keeps the original
  existence-only check. `docs/briefs/2026-11-13-supervision-completion-
  failure.md`'s fourteen links into the maintainer's home directory are now
  plain paths instead of Markdown links the gate would otherwise have to
  follow. The target's parent directory is resolved (`..` collapsed,
  symlinks followed) before that upward walk and before `git check-ignore`
  runs, but the target's own final component never is, and a `check-ignore`
  call that itself fails (for example on a pathspec outside the repository)
  is now reported, not read as "nothing ignored" — a relative link that
  climbed out of its own repository through `..` used to walk the wrong
  lexical parent chain and pass silently even though the identical absolute
  link to the same file was already reported. Leaving the final component
  unresolved means a link to a tracked symlink is judged by that symlink
  entry's own tracked status, not by fully following it to wherever it
  happens to resolve on this machine today; a fresh clone gets the same
  tracked symlink entry regardless.
- Codex supervision's `_scan_workers` now lists a worker's rollout under both
  its live `rollout-*.jsonl` name and its compressed, rotated `rollout-*.jsonl.zst`
  one, and reads either through the local `zstd` decompress `shared/memory/
  codex_reader.py` already uses, so a worker first looked for after its
  rollout was compressed is still found and still contributes its usage to the
  task's spend.
- OpenCode scope guard and verification-warnings now load on OpenCode 2
  (confirmed against the installed 2.5.0 client): both plugins export the
  default `{id, setup}` definition the engine requires, instead of the named
  export it refused
  ([known issue](docs/known-issues-and-solutions.md#opencode-2-refuses-a-plugin-that-has-no-default-definition)).
  A native probe found that OpenCode 2 gives a `setup` plugin a point before a
  file mutation through `ctx.tool.hook("execute.before", handler)`, and that
  throwing from it blocks the mutation; the ported scope guard uses it, and
  the same probe found the real `write` and `edit` tools name their target
  `path`, not `filePath` as the bridge previously assumed (confirmed for each
  tool separately). `status` for both features now says plainly, in its own
  printed output, that it reports what the kit registered, not what the
  client loaded, since no check outside the client can tell the two apart.
  `tests/opencode_plugins_native.py` is a new native trial that loads all
  three standalone OpenCode plugins in the installed client and fails on a
  `failed to load plugin` log line, and drives a real denied write through the
  ported scope guard. Verification-warnings loads too but still delivers no
  visible notification there: an isolated probe of the real `ctx` a `setup`
  plugin receives found no `ui`, `tui`, or `client` key at all, and an
  `event` key whose only method is `subscribe`, never `publish` — so this
  plugin kind has no way to raise the client's `tui.toast.show` notice and no
  other channel reaches the interactive session either. The migrate-from-cc
  skill and `/migrate-check` now check the installed OpenCode version before
  reporting Claude Code hooks as handled: on OpenCode 2, a plugin shaped like
  the third-party `opencode-claude-hooks` is refused the same way (reconfirmed
  against 2.5.0; the package itself is not installed locally) and hooks are
  reported as not portable instead.

## v9.8.0 — 2026-12-08

- Add the dormant `memory` feature: a private, per-machine record of every
  session a maintainer runs against a project in Claude Code, Codex and
  OpenCode, searched with one `recall` command across clients. `recall on`
  registers the hooks of Claude Code and the plugin of OpenCode, and Codex's
  hooks only when Codex is named, without touching a foreign registration or a
  client's own trust state; `recall off` reverses it, and uninstall leaves the
  store until `recall forget`. `doc-check.py --startup
  --json` gains a bounded `memory` member when a store exists; a slow or
  failing `recall` becomes an advisory and never fails the gate. See
  [`docs/memory.md`](docs/memory.md).

## v9.7.0 — 2026-11-25

- `doc-end` releases at every passing closure whose `Unreleased` section is not empty;
  a release no longer needs separate authorization. An operator who withholds the
  release in the current task skips it.
- Instructions: agents ask the operator only for what only the operator holds — a
  credential, a payment, or a choice the operator explicitly reserved. The managed
  `AGENTS.md` block, the reviewer and OpenCode roles, the Codex global block and the
  docs use this one rule, so `BLOCKED` now means the same thing. The OpenCode build
  role commits finished work.
- `av`: a bare invocation resumes the session's open work instead of stopping. Only
  what only the CTO holds, or damage that cannot be undone, goes back to the CTO, and
  the stance survives a context compaction. The completion block that Codex loads says
  the same about a request to finish.
- Supervision: Python now observes the sessions and keeps the clock. An assessment is
  dispatched only when an observation calls for judgment. For each target that owns
  an open acceptance item and is not working, it ends with an intervention, a wait,
  a park or a conclusion.
- Supervision: a task carries the operator's limits as cited data, a required spend
  limit measured from the sessions' own token counters, acceptance items with owners
  and an operator session. A limit reached parks an active task; a spend ceiling
  also interrupts the targets' running turns. A parked task is not checked against
  its limits, so its lead meets no ceiling.
- Supervision: every kit message is recorded in one account ledger and rendered in
  labeled parts that quote the operator verbatim. A park for an ask-first action, an
  operator restriction, an operator input or the closure bounds is read a second time
  in a fresh context; a park then waits as one question in the operator session. The
  token reminder is a labeled part of every message to an entrusted session; the
  question for the operator carries none.
- Supervision: state roots created by earlier versions stay readable and stoppable and
  are not migrated; new supervision uses a new state root.
- Supervision: Claude Code sessions are observed like Codex ones, so a Claude binding
  runs completion tasks. The live state comes from the session registry; queue, turns,
  messages and token counters come from the session's own history. The adapter is gated
  on the client's peer protocol instead of one client version. At a spend ceiling a
  Claude lead receives a stop message that ends its turn at the next tool boundary. A
  spend limit as a share of the allowance window is refused where no session reports one.
  `session-read` returns a Claude session's history in bounded pages, and the cron entry
  sets `CLAUDE_CONFIG_DIR` only when the account does.
- Supervision: the targets of an observation task receive nothing at a limit, and the
  configured default spend limit applies to completion tasks only.
- `doc-compat.py` reads instruction and configuration files through symlinks, as the
  clients do, and records each location with a digest of the bytes read there. One `AGENTS.md`
  linked into every client no longer makes a compatibility report refuse.

## v9.6.0 — 2026-10-27

- Add dormant persistent supervision for Codex and Claude Code: minute cron,
  scoped tasks and memory, root-session interventions and read-only harness inspection.
  Installation and removal preserve foreign jobs, task history and operator settings.
- Leave check counts uncapped unless explicitly limited. Health checkpoints do not
  terminate work; preserve failures and reconcile uncertain delivery without duplicates.
  Concurrent late observations cannot overwrite a completed assessment.
- Verify native Claude transport on Linux Claude Code 2.1.296 using a local model
  fixture. Other Claude versions, interactive approval holds and reliable supervisory
  judgment remain unverified; Codex's measured limits remain documented separately.
- Add the shared test-prune skill for Claude, Codex and OpenCode, retaining pruning
  decisions and functional-risk coverage in repository memory.
- Make cached automatic-av command hooks return an empty result immediately,
  without reading stdin, invoking selectors, writing state or reporting errors.

## v9.5.2 — 2026-10-25

- Stop activating automatic av during doc-harness installation. Remove owned
  registrations on selected runtimes, preserve manual av and unrelated hooks,
  and stop installing the automatic-av OpenCode bundle and npm dependencies.

## v9.5.1 — 2026-10-24

- Exempt answers of at most 300 Unicode code points from automatic av and its
  classifier on Codex, Claude Code and OpenCode 2. Preserve manual av and semantic
  selection above the boundary; cancel obsolete pending selection on short drafts.

## v9.5.0 — 2026-10-23

- Automatically select analysis/result reports semantically and apply canonical
  av in the original Codex, Claude Code or OpenCode 2 session. Retire the runtime
  completion self-certificate while preserving repository evidence checks.
- Codex/Claude real-model positive and negative cases pass. OpenCode native
  fixtures pass, but its configured verification provider refuses real selection;
  the operator accepts this limitation for release. Selection costs, native
  trust/reload and visible-draft continuation limits remain documented.
- Add terminal unsuccessful `failed` execution-plan status to validation,
  startup reporting and all documentation workflows.

## v9.4.1 — 2026-10-21

### Fixed

- Completion hooks admit unarmed Stop callbacks before validating the final
  answer, preventing `missing final answer` failures on answerless turns.
  Explicit delivery and checked-exec validation remain strict.

## v9.4.0 — 2026-10-20

- Restrict mandatory Codex completion review to explicit current-turn task
  delivery (`bind --delivery`) or checked exec. Ordinary questions, clarifications
  and status answers no longer trigger review or a second response. Tracking an
  open task does not declare delivery; undeclared work remains instruction-only.

- Register Codex native completion hooks with doc-harness. Declared delivery and checked exec require
  a fresh session/turn/answer-bound model review, refuses repeated omission and
  reports a bounded failure. Explicit harness binding runs the existing gate.
- Add strict exec status from a matching terminal audit; missing or untrusted
  hooks cannot silently count as accepted completion. Preserve foreign hooks and
  native trust ownership. Seven zero-inference real-client cases cover accepted
  and refused paths; semantic truth and operator trust remain separate limits.

## v9.3.1 — 2026-10-18

- Resolve filesystem skills from their declared catalog paths; repository-local
  harness overrides require an individual present entry. An unrelated CS-workflow
  symlink no longer implies a local documentation skill.
- Install read-only `skill-path.py` with every managed-template delivery route.
  Missing or unreadable sources produce a nonzero diagnostic without partial
  content. Nine deterministic CLI/install cases cover fallback, local precedence,
  source refusal, ownership and uninstall; model compliance remains unverified.

## v9.3.0 — 2026-10-18

- Fresh Codex leads and generated kit agents check whether the whole authorized
  assignment is complete before yielding. Useful feasible work continues within
  scope and resource limits; questions, briefs, reviews, pauses and genuine
  authorization or external blockers keep their explicit stopping boundaries.
- The lead instruction is composed into Codex's global kit block; generated
  OpenCode leads and kit workers receive the same bounded decision. Ordinary
  Claude leads remain outside this route. Codex requires installer refresh and
  fresh sessions; source-linked assets reflect checkout changes.
- Installer help describes all nine offered features consistently; its coverage
  check derives feature names from the actual option list rather than a fixed
  whitelist.
- Migration workflow states the dated brief/plan naming explicitly. Regression
  checks match current refusal paths while preserving target-byte and transaction
  nonmutation checks.
- Verification: isolated install/generation checks and nine native Codex CLI cases
  pass, including repair after a failed real check and legitimate stops. These
  samples do not establish a causal improvement rate, long-session reliability,
  interactive behavior, real compaction or native other-runtime adherence.


- Optional verification warnings reuse required command receipts and explicit
  session/task bindings; they report missing or stale evidence without denying
  a tool or blocking a session. Scope guard is accepted with its measured limits;
  mandatory migration prerequisites are superseded by the shipped upgrade UX.

## v9.2.0 — 2026-10-08

- Customized CLAUDE upgrades request concrete preservation/adoption consent
  instead of ending as refused. Explicit hash-bound adoption retains original
  instruction bytes/mode in the transaction and rejects stale authorization.

- Documentation upgrades no longer require native compatibility reports or an
  escape flag. Supplied reports remain strictly validated; ordinary upgrades
  record compatibility as not evaluated. The workflow resolves routine local
  documentation defects within upgrade scope. Staging references application
  and child-repository trees instead of copying their contents.

- Verification: seven focused CLI scenarios passed on the installed helper
  and release checkout, including exact rollback and consent boundaries. Native
  client compatibility and broad regression suites are explicitly deferred.

## v9.1.0 — 2026-10-07

- Migration supports explicit operator deferral through `--allow-unverified`,
  retaining ownership checks, staged mechanical validation and exact rollback.
  Codex 0.160.1 and OpenCode 1.18.34 version identities are accepted; fresh
  native compatibility verification remains pending.
- Added the bounded OpenCode compatibility collector/report CLI and explicit
  stop instructions for downstream agents encountering missing prerequisites.
- Release accepts explicit `--skip-tests` for operator-authorized test deferral;
  other release checks remain enforced. This release defers regression and
  native testing at the operator's request.

- The kit repository now mechanically enforces the protocol/release
  invariant: the gate refuses `main` — and every branch of the checkout the
  installed `doc-check.py` resolves into — when `HARNESS_VERSION` differs
  from the newest release tag's major, downgrading to an advisory while a
  release is in flight (a `## vN.x.y` changelog section with no tag yet).
  `doc-end` Phase 5 gains the matching lifecycle: a fast-forward-only merge
  entry for protocol releases, a retry exit for a retained untagged version
  section, and a major-release recovery that keeps the section as the
  pending-release marker.
- The `plan` (architect) and `reviewer` role prompts now treat truncation as
  evidence loss: read artifacts whole, scan tool results for truncation
  markers (`truncat`, `[:int]`, `[... N more lines]`, capped-output notices)
  and fetch the remainder, and use partial content only with the operator's
  explicit approval. Regenerated the Claude Code, Codex, and OpenCode agents.

## v9.0.0 — 2026-10-06

- Harness v9 consolidates repository delivery instructions into one managed
  AGENTS.md block. Explicit migration preserves project content, verifies
  compatibility evidence, recognizes exact legacy templates, and supports
  rollback; customized CLAUDE files stop migration.
- Ordinary requests now select documentation entry and closure by task scope.
  Compact startup output preserves findings without loading unrelated histories;
  read-only and artifact-only requests stay limited.
- Completion checks bind real commands and review references to task/worktree
  content, reject stale evidence, recover pending obligations, and finalize only
  reviewed baseline/status metadata. Task locks prevent concurrent lost updates.
  These checks do not force a host to invoke them or authenticate model judgment.
- Installed workflows, generated roles, and copy/symlink ownership checks use
  the v9 contract. Release requires explicit task authorization. Runtime support,
  measured startup costs, and bypasses are recorded separately from source tests.

## v8.2.0 — 2026-10-01

- `shared/scripts/release.sh`: the one way to cut a release. It runs every
  precondition (version shape and major, tag absence, changelog section,
  clean tracked tree, `main` at the remote, gate, shell and Python suites),
  reports each as `PASS` or `FAIL`, and only then tags, pushes and publishes.
  `--dry-run` prints the commands instead of running them.
- `tests/test_codex_roles_install.sh` passes `all` to `ai-help.sh`, so it
  asserts the Codex rows from whichever runtime runs the suite.
- `doc-end` Phase 5: the session that ends the work cuts the release when the
  profile names a `release` command and `Unreleased` is not empty. The gate
  accepts the optional `release` profile key.

## v8.1.0 — 2026-09-29

Commit de232a0. Formerly tagged `v0.2.0`.

## Added

- Native Codex custom `reviewer`, `verify`, `execute`, and `plan` agents, generated from the shared role definitions and installed as loadable TOML profiles.
- A Codex global instruction block that routes reviewed delivery through those agents in repositories using the documentation harness.
- The shipped six-rule `sc` re-read checklist in every generated Claude Code, OpenCode, and Codex agent profile. Existing report formats and reviewer verdict placement remain authoritative.

## Improved

- Codex installation protects operator-owned profiles and edits across `skip`, `backup`, repeat install, and uninstall flows.
- `/ai-help` lists installed Codex agents; `/ai-budget` explains that Codex agents inherit the session model.
- Model resolution excludes Codex's inherited-model profiles from Claude Code and OpenCode budget selection.
- Documentation and delivery checks reflect the measured runtime behavior.

## Verification

The shell and Python test suites, generator check, documentation gate, and real Codex/OpenCode agent probes passed. Claude Code agent runtime behavior remains unverified because the client hit its weekly HTTP 429 usage limit; its generated and installed instructions were checked.


## v8.0.0 — 2026-09-28

Commit 657d506. Formerly tagged `v0.1.0`.

First tagged release of MrCall AI-Kit, a reusable configuration for Claude Code, Codex, and OpenCode.

## Included

- Documentation workflows (`doc-create`, `doc-start`, `doc-end`) with a mechanical repository gate and reviewed delivery roles.
- Shared agent roles with budget-based model selection, plus Claude Code routing and OpenCode orchestration.
- An opt-in re-read feature: `/sc` on Claude Code and OpenCode, `$sc` on Codex. Claude Code uses a Stop hook for eligible answers. OpenCode and Codex ask the answering model to apply the installed checklist in the current turn.
- Installer, uninstaller, help, tutorial, and documentation-check repairs for the shipped workflows.

## Verification and limits

The release commit passed 15 shell test scripts, 47 repository Python tests, 87 shared-script Python tests, the generated-agent check, and the documentation gate. OpenCode and Codex re-read entry points were exercised in isolated real clients; the operator also reported that `$sc` works in their installed Codex session. Claude Code's existing Stop hook passed its local checks, but this port did not receive a repeat live Claude Code test.

OpenCode and Codex have no pre-delivery interception or always-on re-read mode. Claude Code skips the re-read pass for answers shorter than 500 characters by default. See `docs/reread-guard.md` for the runtime evidence and boundaries.
