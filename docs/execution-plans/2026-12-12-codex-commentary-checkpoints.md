---
status: completed
created: 2026-12-12
brief: ../briefs/2026-12-12-codex-commentary-checkpoints.md
---

# Retain a Codex hand-off across assistant messages

## M1 — Capture and recover the checkpoint

The Codex reader keeps the latest valid delimited assistant commentary
checkpoint with the current turn. It tracks complete coverage from the
beginning of each physical rollout in its incremental cursor. The importer
keeps the existing final-answer checkpoint path and uses the commentary
candidate when the final answer has no valid checkpoint.

After selecting a Codex session, the normal resume command refreshes any old
checkpoint cursors for that session's own catalogued rollout files. It reuses
the importer's checkpoint writes and resumes partial checkpoint replay with
the existing reader's cooperative parsing deadline. File reads and decompression
precede parsing and can outlast that deadline. Keep the replay separate from
the catalog-wide import and preserve the indexed closing answer, occupancy and
reconciliation state.

Ownership covers the Codex reader, the shared turn and importer contracts, the
resume command, and focused regression coverage. Exercise a fresh import, an
import split between commentary and final answer, and an unchanged rollover
already imported by the older reader. Test bare resume with the current session
excluded as well as an explicit ID. Replay the reported rollout in an isolated
store and check the returned checkpoint without printing its content. Review
this milestone before closure.

## Closure and rollback

Reconcile the memory contract and live-context shape. Run the required
documentation and final review gates. Keep the independent Antigravity worktree
and installed settings isolated. Roll back by reverting the reader and importer
changes. A checkpoint already recovered is ordinary stored session data.
