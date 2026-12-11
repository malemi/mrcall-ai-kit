#!/usr/bin/env bash
set -euo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEST_ROOT="$(mktemp -d)"
trap 'rm -rf "$TEST_ROOT"' EXIT

install_memory() {
  HOME="$1" "$KIT_DIR/install.sh" --environment "$2" --features memory \
    --mode "$3" --on-exist skip --yes "${@:4}"
}

# Copy and symlink installs place complete, dormant kit-owned artifacts
# without touching any runtime configuration. Installing the feature creates
# no flag, no hook, no store.
for mode in copy symlink; do
  test_home="$TEST_ROOT/dormant-$mode"
  mkdir -p "$test_home/.config/opencode/plugins"
  install_memory "$test_home" all "$mode" >/dev/null
  test -f "$test_home/.config/mrcall-ai-kit/recall"
  test -f "$test_home/.config/mrcall-ai-kit/memory/register.py"
  test -f "$test_home/.config/mrcall-ai-kit/memory-opencode/memory.ts"
  test -f "$test_home/.claude/skills/recall/SKILL.md"
  test -f "$test_home/.agents/skills/recall/SKILL.md"
  test -f "$test_home/.config/opencode/commands/recall.md"
  # M4 ("First deliverable"): ai-new/ai-resume install alongside recall, in each client's own
  # command/skill location.
  test -f "$test_home/.claude/commands/ai-new.md"
  test -f "$test_home/.claude/commands/ai-resume.md"
  test -f "$test_home/.agents/skills/ai-new/SKILL.md"
  test -f "$test_home/.agents/skills/ai-resume/SKILL.md"
  test -f "$test_home/.config/opencode/commands/ai-new.md"
  test -f "$test_home/.config/opencode/commands/ai-resume.md"
  if [[ "$mode" == symlink ]]; then
    test -L "$test_home/.config/mrcall-ai-kit/recall"
  else
    test ! -L "$test_home/.config/mrcall-ai-kit/recall"
  fi
  test ! -e "$test_home/.config/mrcall-ai-kit/memory.on"
  test ! -e "$test_home/.claude/settings.json"
  test ! -e "$test_home/.codex/hooks.json"
  test ! -e "$test_home/.config/opencode/plugins/mrcall-memory.ts"
done
echo "memory copy/symlink dormant install: PASS"

# A doc-harness install without the memory feature places nothing memory-related.
test_home="$TEST_ROOT/no-memory"
mkdir -p "$test_home"
HOME="$test_home" "$KIT_DIR/install.sh" --environment claude --features doc-harness \
  --mode copy --on-exist skip --yes >/dev/null
test ! -e "$test_home/.config/mrcall-ai-kit/recall"
test ! -e "$test_home/.config/mrcall-ai-kit/memory"
test ! -e "$test_home/.claude/skills/recall"
test ! -e "$test_home/.claude/commands/ai-new.md"
test ! -e "$test_home/.claude/commands/ai-resume.md"
echo "doc-harness without memory installs nothing memory-related: PASS"

# recall on / recall off round-trips a client's configuration to byte-identical,
# and preserves a foreign hook/plugin untouched throughout.
test_home="$TEST_ROOT/round-trip"
mkdir -p "$test_home/.claude" "$test_home/.codex" "$test_home/.config/opencode/plugins"
printf '%s\n' '{"foreign":"keep","hooks":{"Stop":[{"hooks":[{"type":"command","command":"foreign-stop"}]}]}}' > "$test_home/.claude/settings.json"
printf '%s\n' '{"foreign":"keep","hooks":{"Stop":[{"hooks":[{"type":"command","command":"foreign-stop-codex"}]}]}}' > "$test_home/.codex/hooks.json"
printf 'foreign plugin\n' > "$test_home/.config/opencode/plugins/foreign.ts"
# Normalize the fixtures to register.py's own JSON serialization (indent=2)
# first: a round trip is judged byte-identical against what the file already
# looks like once the kit has touched it, not against an arbitrary external
# formatting style the kit never produced.
for cfg in "$test_home/.claude/settings.json" "$test_home/.codex/hooks.json"; do
  python3 -c "import json,sys; p=sys.argv[1]; data=json.load(open(p)); open(p,'w').write(json.dumps(data, indent=2)+'\n')" "$cfg"
done
install_memory "$test_home" all copy >/dev/null
before_claude="$(cat "$test_home/.claude/settings.json")"
before_codex="$(cat "$test_home/.codex/hooks.json")"
register="$test_home/.config/mrcall-ai-kit/memory/register.py"
# A bare `recall on` activates every installed client except Codex, which is
# activated only by name.
HOME="$test_home" python3 "$register" on >/dev/null
grep -q 'recall\\" hook Stop' "$test_home/.claude/settings.json"
test -L "$test_home/.config/opencode/plugins/mrcall-memory.ts"
[[ "$(cat "$test_home/.codex/hooks.json")" == "$before_codex" ]]
HOME="$test_home" python3 "$register" on codex >/dev/null
grep -q 'foreign-stop"' "$test_home/.claude/settings.json"
grep -q 'recall\\" hook Stop' "$test_home/.claude/settings.json"
grep -q 'foreign-stop-codex' "$test_home/.codex/hooks.json"
grep -q 'recall\\" hook Stop' "$test_home/.codex/hooks.json"
test -L "$test_home/.config/opencode/plugins/mrcall-memory.ts"
test "$(cat "$test_home/.config/opencode/plugins/foreign.ts")" = "foreign plugin"
test -f "$test_home/.config/mrcall-ai-kit/memory.on"
HOME="$test_home" python3 "$register" off >/dev/null
after_claude="$(cat "$test_home/.claude/settings.json")"
after_codex="$(cat "$test_home/.codex/hooks.json")"
[[ "$before_claude" == "$after_claude" ]]
[[ "$before_codex" == "$after_codex" ]]
test ! -e "$test_home/.config/opencode/plugins/mrcall-memory.ts"
test "$(cat "$test_home/.config/opencode/plugins/foreign.ts")" = "foreign plugin"
test ! -e "$test_home/.config/mrcall-ai-kit/memory.on"
echo "recall on/off round-trips to byte-identical configuration, foreign entries untouched: PASS"

# A partial activation (claude only) keeps the flag; turning off the last
# active client removes it.
HOME="$test_home" python3 "$register" on claude >/dev/null
HOME="$test_home" python3 "$register" on codex >/dev/null
test -f "$test_home/.config/mrcall-ai-kit/memory.on"
HOME="$test_home" python3 "$register" off claude >/dev/null
test -f "$test_home/.config/mrcall-ai-kit/memory.on"
HOME="$test_home" python3 "$register" off codex >/dev/null
test ! -e "$test_home/.config/mrcall-ai-kit/memory.on"
echo "activation flag reflects whether any client remains registered: PASS"

# Uninstall unregisters before removing artifacts, preserves foreign
# registrations, and leaves the private per-project store untouched.
fake_store="$test_home/.local/state/mrcall-ai-kit/memory/projects/fixture.sqlite"
mkdir -p "$(dirname "$fake_store")"
printf 'not a real store, just a marker\n' > "$fake_store"
HOME="$test_home" python3 "$register" on >/dev/null
HOME="$test_home" "$KIT_DIR/uninstall.sh" --yes >/dev/null
grep -q 'foreign-stop"' "$test_home/.claude/settings.json"
grep -q 'foreign-stop-codex' "$test_home/.codex/hooks.json"
! grep -q 'mrcall-ai-kit/recall\|mrcall-ai-kit/memory' "$test_home/.claude/settings.json"
! grep -q 'mrcall-ai-kit/recall\|mrcall-ai-kit/memory' "$test_home/.codex/hooks.json"
test -f "$test_home/.config/opencode/plugins/foreign.ts"
test ! -e "$test_home/.config/opencode/plugins/mrcall-memory.ts"
test ! -e "$test_home/.config/mrcall-ai-kit/memory"
test ! -e "$test_home/.config/mrcall-ai-kit/recall"
test -f "$fake_store"
test ! -e "$test_home/.claude/commands/ai-new.md"
test ! -e "$test_home/.claude/commands/ai-resume.md"
test ! -e "$test_home/.agents/skills/ai-new"
test ! -e "$test_home/.agents/skills/ai-resume"
test ! -e "$test_home/.config/opencode/commands/ai-new.md"
test ! -e "$test_home/.config/opencode/commands/ai-resume.md"
echo "uninstall removes what the kit installed, unregisters first, and leaves the store: PASS"

# Review A1a: a copy-mode install whose `memory` package has actually been run (any `recall`
# call imports it, leaving a `__pycache__` the install-time digest never saw) must still
# unregister the hooks and remove its own artifacts on uninstall -- not get silently "kept" as
# foreign, leaving a hook registered that points at a `recall` entry point about to disappear.
test_home="$TEST_ROOT/pycache"
mkdir -p "$test_home/.config/opencode/plugins" "$test_home/project/docs"
install_memory "$test_home" claude copy >/dev/null
register="$test_home/.config/mrcall-ai-kit/memory/register.py"
HOME="$test_home" python3 "$register" on claude >/dev/null
grep -q 'recall\\" hook Stop' "$test_home/.claude/settings.json"
git -C "$test_home/project" init -q
printf 'version = 9\n' > "$test_home/project/docs/.doc-profile"
git -C "$test_home/project" -c user.email=a@b -c user.name=x commit -q --allow-empty -m i
# Any recall subcommand imports the `memory` package; `status` is enough and needs no fixture
# session file. Its own exit code is not the point here -- the import's own side effect is.
(cd "$test_home/project" && HOME="$test_home" python3 "$test_home/.config/mrcall-ai-kit/recall" status) \
  >/dev/null 2>&1 || true
test -d "$test_home/.config/mrcall-ai-kit/memory/__pycache__"
HOME="$test_home" "$KIT_DIR/uninstall.sh" --yes >/dev/null
! grep -q 'mrcall-ai-kit/recall\|mrcall-ai-kit/memory' "$test_home/.claude/settings.json"
test ! -e "$test_home/.config/mrcall-ai-kit/memory"
test ! -e "$test_home/.config/mrcall-ai-kit/recall"
echo "uninstall unregisters and removes a memory install a recall call has left __pycache__ in: PASS"

# Review A1: the EXACT command a real `recall on claude` registers in a real `~/.claude/
# settings.json` must exit 0 when its own entry point is deleted -- not a hand-built string,
# the one actually read back from the file the client would read.
test_home="$TEST_ROOT/missing-entry"
mkdir -p "$test_home/.config/opencode/plugins" "$test_home/project"
install_memory "$test_home" claude copy >/dev/null
HOME="$test_home" python3 "$test_home/.config/mrcall-ai-kit/memory/register.py" on claude >/dev/null
registered_command="$(python3 -c "
import json
settings = json.load(open('$test_home/.claude/settings.json'))
print(settings['hooks']['Stop'][0]['hooks'][0]['command'])
")"
git -C "$test_home/project" init -q
git -C "$test_home/project" -c user.email=a@b -c user.name=x commit -q --allow-empty -m i
rm -f "$test_home/.config/mrcall-ai-kit/recall"
set +e
output="$(cd "$test_home/project" && HOME="$test_home" MRCALL_KIT_HOME="$test_home/.config/mrcall-ai-kit" \
  sh -c "$registered_command" <<< '{"session_id":"s","cwd":"'"$test_home/project"'"}' 2>&1)"
rc=$?
set -e
[[ $rc -eq 0 ]] || { echo "registered Stop command exited $rc, not 0: $output" >&2; exit 1; }
echo "a real recall on claude registration's own Stop command exits 0 with its entry point deleted: PASS"

# Review finding 2: an already-registered client's old-form hook command must be upgraded to
# the current form by a later install.sh run (install or update), in place, with no foreign
# hook disturbed -- not left silently "healthy" until the operator remembers to re-run `recall
# on` by hand.
test_home="$TEST_ROOT/upgrade-stale"
mkdir -p "$test_home/.config/opencode/plugins" "$test_home/.claude"
printf '%s\n' '{"foreign":"keep","hooks":{"Stop":[{"hooks":[{"type":"command","command":"foreign-stop"}]}]}}' > "$test_home/.claude/settings.json"
install_memory "$test_home" claude copy >/dev/null
HOME="$test_home" python3 "$test_home/.config/mrcall-ai-kit/memory/register.py" on claude >/dev/null
# Downgrade the just-written registration to the pre-A1 form: no `; exit 0`, no `timeout`.
python3 -c "
import json
path = '$test_home/.claude/settings.json'
value = json.load(open(path))
entry = '$test_home/.config/mrcall-ai-kit/recall'
for event, groups in value['hooks'].items():
    for group in groups:
        for hook in group.get('hooks', []):
            if hook.get('command', '').startswith('python3 \"' + entry + '\" hook'):
                hook['command'] = f'python3 \"{entry}\" hook {event} --client claude'
                hook.pop('timeout', None)
json.dump(value, open(path, 'w'), indent=2)
"
before_enabled="$(HOME="$test_home" python3 -c "
import importlib.util
spec = importlib.util.spec_from_file_location('register', '$test_home/.config/mrcall-ai-kit/memory/register.py')
register = importlib.util.module_from_spec(spec)
spec.loader.exec_module(register)
print(register.state()['claude']['enabled'])
")"
[[ "$before_enabled" == "False" ]] || { echo "the downgraded registration must read as not enabled before the upgrade: $before_enabled" >&2; exit 1; }
install_memory "$test_home" claude copy >/dev/null
after_enabled="$(HOME="$test_home" python3 -c "
import importlib.util
spec = importlib.util.spec_from_file_location('register', '$test_home/.config/mrcall-ai-kit/memory/register.py')
register = importlib.util.module_from_spec(spec)
spec.loader.exec_module(register)
print(register.state()['claude']['enabled'])
")"
[[ "$after_enabled" == "True" ]] || { echo "a second install.sh run must upgrade the stale registration: $after_enabled" >&2; exit 1; }
grep -q 'foreign-stop"' "$test_home/.claude/settings.json"
grep -q '; exit 0' "$test_home/.claude/settings.json"
echo "a second install.sh run upgrades an already-registered client's stale hook command in place: PASS"

# Review round 2, finding 1(a): declining the "Proceed?" prompt must leave an existing,
# stale registration untouched -- the upgrade runs in the execute phase now, which a decline
# never reaches at all.
test_home="$TEST_ROOT/decline-no-upgrade"
mkdir -p "$test_home/.config/opencode/plugins"
install_memory "$test_home" claude copy >/dev/null
HOME="$test_home" python3 "$test_home/.config/mrcall-ai-kit/memory/register.py" on claude >/dev/null
python3 -c "
import json
path = '$test_home/.claude/settings.json'
value = json.load(open(path))
entry = '$test_home/.config/mrcall-ai-kit/recall'
for event, groups in value['hooks'].items():
    for group in groups:
        for hook in group.get('hooks', []):
            if hook.get('command', '').startswith('python3 \"' + entry + '\" hook'):
                hook['command'] = f'python3 \"{entry}\" hook {event} --client claude'
                hook.pop('timeout', None)
json.dump(value, open(path, 'w'), indent=2)
"
before_stop="$(cat "$test_home/.claude/settings.json")"
echo n | HOME="$test_home" "$KIT_DIR/install.sh" --environment claude --features memory \
  --mode copy --on-exist overwrite >/dev/null
after_stop="$(cat "$test_home/.claude/settings.json")"
[[ "$before_stop" == "$after_stop" ]] || { echo "a declined install must not touch the registration" >&2; exit 1; }
! grep -q '; exit 0' "$test_home/.claude/settings.json"
echo "declining the install prompt leaves an existing registration untouched: PASS"

# Review round 2, finding 1(b): an update from a copy-mode install whose own installed
# register.py predates refresh_registered_commands/active_clients must still upgrade, using
# the FRESH register.py this same run just installed, never the stale one it ran under before
# the Installing phase.
test_home="$TEST_ROOT/update-from-older-copy"
mkdir -p "$test_home/.config/opencode/plugins"
install_memory "$test_home" claude copy >/dev/null
HOME="$test_home" python3 "$test_home/.config/mrcall-ai-kit/memory/register.py" on claude >/dev/null
python3 -c "
import json
path = '$test_home/.claude/settings.json'
value = json.load(open(path))
entry = '$test_home/.config/mrcall-ai-kit/recall'
for event, groups in value['hooks'].items():
    for group in groups:
        for hook in group.get('hooks', []):
            if hook.get('command', '').startswith('python3 \"' + entry + '\" hook'):
                hook['command'] = f'python3 \"{entry}\" hook {event} --client claude'
                hook.pop('timeout', None)
json.dump(value, open(path, 'w'), indent=2)
"
# Simulate the installed copy predating this version: replace it with a stub that has neither
# function the upgrade needs. If the upgrade used THIS file, it would fail; the fix must
# instead see the fresh one `install.sh`'s own Installing phase is about to overwrite it with.
printf '%s\n' 'raise RuntimeError("this stub must never run: the upgrade must use the freshly installed register.py")' \
  > "$test_home/.config/mrcall-ai-kit/memory/register.py"
install_memory "$test_home" claude copy --on-exist overwrite >/dev/null
after_enabled="$(HOME="$test_home" python3 -c "
import importlib.util
spec = importlib.util.spec_from_file_location('register', '$test_home/.config/mrcall-ai-kit/memory/register.py')
register = importlib.util.module_from_spec(spec)
spec.loader.exec_module(register)
print(register.state()['claude']['enabled'])
")"
[[ "$after_enabled" == "True" ]] || { echo "an update from an older copy-mode install must still upgrade, via the fresh register.py: $after_enabled" >&2; exit 1; }
grep -q '; exit 0' "$test_home/.claude/settings.json"
echo "an update from an older copy-mode install upgrades using the freshly installed register.py: PASS"

# Review round 2, finding 2: the upgrade must keep the set of events a client already has
# registered -- an opted-in PostToolUse hook must survive an UNRELATED install run that does
# not itself set the opt-in, rather than being silently re-decided away.
test_home="$TEST_ROOT/posttooluse-survives-unrelated-install"
mkdir -p "$test_home/.config/opencode/plugins"
install_memory "$test_home" claude copy >/dev/null
MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT=on HOME="$test_home" \
  python3 "$test_home/.config/mrcall-ai-kit/memory/register.py" on claude >/dev/null
grep -q '"PostToolUse"' "$test_home/.claude/settings.json" \
  || { echo "setup failed: PostToolUse was not registered" >&2; exit 1; }
HOME="$test_home" "$KIT_DIR/install.sh" --environment claude --features doc-harness \
  --mode copy --on-exist skip --yes >/dev/null
grep -q '"PostToolUse"' "$test_home/.claude/settings.json" \
  || { echo "an unrelated install must not remove an opted-in PostToolUse hook" >&2; exit 1; }
echo "an opted-in PostToolUse hook survives an unrelated install run: PASS"

# Review round 3, finding 2: with `--on-exist skip` (the interactive default), the INSTALLED
# register.py is left exactly as it was, and before the fix it was that stale file the refresh
# loaded and ran -- an installed copy missing `active_clients()` made the whole install exit 1
# with a traceback, even on a run that does not select memory at all, skipping scope-guard
# registration and every later step. The fix runs the CHECKOUT's own register.py instead, so
# the stale installed copy must no longer matter: the hook is still refreshed, the install still
# exits 0, and a later feature (scope-guard) still runs.
test_home="$TEST_ROOT/skip-upgrade-with-stale-installed-copy"
mkdir -p "$test_home/.config/opencode/plugins"
install_memory "$test_home" claude copy >/dev/null
HOME="$test_home" python3 "$test_home/.config/mrcall-ai-kit/memory/register.py" on claude >/dev/null
python3 -c "
import json
path = '$test_home/.claude/settings.json'
value = json.load(open(path))
entry = '$test_home/.config/mrcall-ai-kit/recall'
for event, groups in value['hooks'].items():
    for group in groups:
        for hook in group.get('hooks', []):
            if hook.get('command', '').startswith('python3 \"' + entry + '\" hook'):
                hook['command'] = f'python3 \"{entry}\" hook {event} --client claude'
                hook.pop('timeout', None)
json.dump(value, open(path, 'w'), indent=2)
"
# Simulate an installed copy that predates `active_clients()`/`refresh_registered_commands()`
# entirely -- exactly the real failure the review reproduced -- and never overwritten, since
# this run's own `--on-exist` is `skip`, the interactive default.
printf '%s\n' 'def on(*a, **k): raise RuntimeError("this stub must never run")' \
  > "$test_home/.config/mrcall-ai-kit/memory/register.py"
HOME="$test_home" "$KIT_DIR/install.sh" --environment claude --features memory,scope-guard \
  --mode copy --on-exist skip --yes --activate-scope-guard claude >/dev/null
[[ "$(cat "$test_home/.config/mrcall-ai-kit/memory/register.py")" == 'def on(*a, **k): raise RuntimeError("this stub must never run")' ]] \
  || { echo "setup check failed: the stale installed copy must stay untouched under --on-exist skip" >&2; exit 1; }
grep -q '; exit 0' "$test_home/.claude/settings.json" \
  || { echo "the hook must still be refreshed using the checkout's own register.py, not the stale installed copy" >&2; exit 1; }
test -f "$test_home/.config/mrcall-ai-kit/scope-guard/scope_guard_register.py" \
  || { echo "a later feature (scope-guard) must still have run" >&2; exit 1; }
echo "a skip-mode update with a stale installed register.py still refreshes the hook and finishes the install: PASS"

# Task item 1: the closing summary's "(hook command/timeout refreshed this run)" note must be
# true in all three cases -- a --dry-run (which never calls refresh_registered_commands, only
# echoes the plan), a failed refresh (which prints its own warning), and a genuine, successful
# refresh.
test_home="$TEST_ROOT/refresh-note-truthful"
mkdir -p "$test_home/.config/opencode/plugins"
install_memory "$test_home" claude copy >/dev/null
HOME="$test_home" python3 "$test_home/.config/mrcall-ai-kit/memory/register.py" on claude >/dev/null

dry_output="$(HOME="$test_home" "$KIT_DIR/install.sh" --environment claude --features memory \
  --mode copy --on-exist skip --yes --dry-run)"
echo "$dry_output" | grep -q 'hook command/timeout refreshed this run' \
  && { echo "a --dry-run summary must not claim the hook was refreshed this run" >&2; exit 1; }
echo "$dry_output" | grep -q 'would be refreshed' \
  || { echo "a --dry-run summary must say the refresh would happen, not stay silent" >&2; exit 1; }

# Force the refresh itself to fail (never `active_clients`, which reads the same file and would
# then report no clients at all, masking this case): downgrade to the stale hook form so a write
# is actually attempted, then deny write access to the directory `atomic_json` must create its
# temp file and backup in.
python3 -c "
import json
path = '$test_home/.claude/settings.json'
value = json.load(open(path))
entry = '$test_home/.config/mrcall-ai-kit/recall'
for event, groups in value['hooks'].items():
    for group in groups:
        for hook in group.get('hooks', []):
            if hook.get('command', '').startswith('python3 \"' + entry + '\" hook'):
                hook['command'] = f'python3 \"{entry}\" hook {event} --client claude'
                hook.pop('timeout', None)
json.dump(value, open(path, 'w'), indent=2)
"
chmod 555 "$test_home/.claude"
set +e
fail_output="$(HOME="$test_home" "$KIT_DIR/install.sh" --environment claude --features memory \
  --mode copy --on-exist skip --yes 2>&1)"
set -e
chmod 755 "$test_home/.claude"
echo "$fail_output" | grep -q 'hook command/timeout refreshed this run' \
  && { echo "a summary must not claim the hook was refreshed this run when the refresh itself failed" >&2; exit 1; }
echo "$fail_output" | grep -q 'NOT refreshed this run' \
  || { echo "a failed refresh must say so in the summary" >&2; exit 1; }

# Repair the fixture and confirm a genuine, successful refresh still says so.
printf '%s\n' '{"foreign":"keep","hooks":{"Stop":[{"hooks":[{"type":"command","command":"foreign-stop"}]}]}}' > "$test_home/.claude/settings.json"
HOME="$test_home" python3 "$test_home/.config/mrcall-ai-kit/memory/register.py" on claude >/dev/null
ok_output="$(HOME="$test_home" "$KIT_DIR/install.sh" --environment claude --features memory \
  --mode copy --on-exist skip --yes)"
echo "$ok_output" | grep -q 'hook command/timeout refreshed this run' \
  || { echo "a genuine, successful refresh must still say so in the summary" >&2; exit 1; }
echo "a dry-run, a failed refresh and a successful refresh each describe themselves truthfully: PASS"
