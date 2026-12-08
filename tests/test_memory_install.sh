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
echo "uninstall removes what the kit installed, unregisters first, and leaves the store: PASS"
