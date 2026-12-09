# Verification warnings

Verification warnings report required command evidence for one explicitly
selected completion task. They reuse the existing mechanical and focused check
receipts. Missing, failed, content-changing or stale execution evidence produces
an advisory; current passing receipts and finalized historical tasks are quiet.
The advisory never executes a check or changes its completion record.

## Direct use

```sh
python3 "${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/verification-warnings/verification_warnings.py" check --repo "$repo_root" --task "$task_id"
```

The command returns zero even when it reports a warning or diagnostic. Required
completion checks remain separate and retain their existing refusal semantics.
Warnings do not grant permission, block a session or establish successful tests.

## Optional runtime notifications

The feature installs dormant. Claude Code and OpenCode expose
`/verification-warnings`; Codex exposes the `verification-warnings` skill.
The management commands are `on`, `off` and `status`. Direct registration is:

```sh
python3 "${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/verification-warnings/register.py" codex on
```

Use `claude` or `opencode` for those clients. `status` reports what the kit
registered — its own link or hook entry, as its printed output says —
not whether the client's last launch actually ran the plugin; no static check
from outside the client can tell a registered plugin from a loaded one
without starting that client, and `status` does not start one. Two native
trials in this kit start the real client and read its own log instead:
`tests/opencode_plugins_native.py`, which checks that the plugin's path is at
least attempted and that no `failed to load plugin` line appears for it, and
`tests/memory_opencode_native.py`, which also reads the log for a `loading
plugin` line. Codex registration still requires its native hook trust review;
registration alone does not establish activation.
On the installed OpenCode 2 client (2.5.0) the plugin loads and evaluates the
same advisory on every tool call
([known issue](known-issues-and-solutions.md#opencode-2-refuses-a-plugin-that-has-no-default-definition)),
but registering `opencode` there still delivers no visible notification. An
isolated probe of the actual `ctx` object a `setup` plugin receives found no
`ui`, `tui`, or `client` key at all — the client's own toast channel
(`client.tui.showToast`, the OpenCode 1 delivery path) has no equivalent
there — and found that its `event` key exposes only `subscribe`, never
`publish`, so this plugin kind has no way to raise the client's own
`tui.toast.show` notice either. The context's other keys (`session`, `rpc`,
`shell`, `experimental.terminal`) are unexplored as a way to show text to the
operator. The direct check does not depend on
the client.

Each native session needs an explicit binding to its actual runtime identifier,
canonical repository, worktree Git directory and existing task:

```sh
python3 "${MRCALL_KIT_HOME:-$HOME/.config/mrcall-ai-kit}/verification-warnings/verification_warnings.py" bind --runtime codex --session "$actual_session_id" --repo "$repo_root" --task "$task_id"
```

Never substitute a lead context token for the native session ID or guess a task
from the newest record. When that ID is unavailable, use the direct check;
runtime callbacks stay silent. `unbind --runtime ... --session ...` removes the
selected binding. Repeated identical runtime warnings are suppressed; changed
diagnostics or recurrence after a quiet interval can produce another warning.

The optional installer activation flag is
`--activate-verification-warnings claude|codex|opencode|all`. Selecting the
feature or using `--yes` alone does not activate it. Registration and uninstall
preserve unrelated hook handlers and plugin configuration. Scope guard and
reread remain independent features.

## Coverage and verification

The [supervisor](supervision.md) uses these advisory diagnostics alongside the
existing completion checker. Its read-only adapter also checks content freshness
after finalization and leaves lead-context availability unverified. It neither
creates a second completion certificate nor activates these notification hooks.

Detection covers required mechanical/focused execution receipts in the selected
task. It does not parse final-answer prose, detect arbitrary undeclared tests,
authenticate an agent's honesty, force lifecycle invocation or make a missing
native binding look verified. It does not replace the explicit completion gate.

Native notification visibility and trust behavior require client-specific
evidence. Adapter fixtures and CLI acceptance establish their deterministic
behavior only; native model launches and a broad matrix remain deferred.
