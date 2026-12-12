# Retain a Codex hand-off across assistant messages

A Codex session can send a complete `ai-new` hand-off as assistant commentary,
then use its final answer for the command to resume. Recall checks the turn's
last assistant text and loses that hand-off.

Preserve a valid, delimited assistant hand-off separately from the closing
answer. A valid block in the final answer keeps precedence. Existing terminal
checkpoint handling and the closing exchange keep their behavior. The Codex
reader must retain the candidate across log boundaries. User messages and tool
outputs cannot supply a commentary checkpoint.

A normal resume must also repair the chosen Codex session when a prior importer
cached its file without the hand-off. Limit repair to the selected session's
known rollout files and keep incremental cursors, original message identities,
and store state. Avoid a catalog-wide rebuild or any changes to the Antigravity
worktree.

Verify the actual two-message record layout, an incremental scan between the
messages, explicit and automatic resume, and recovery after an older importer
has cached an unchanged rollout. Use isolated data during development and
verify the reported session through the repaired CLI without exposing its
private hand-off in tracked artifacts.
