#!/usr/bin/env bash
set -euo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEST_ROOT="$(mktemp -d)"
trap 'rm -rf "$TEST_ROOT"' EXIT

# 1. Strict POSIX syntax check under sh and dash (when available).
sh -n "$KIT_DIR/get.sh"
if command -v dash >/dev/null 2>&1; then
  dash -n "$KIT_DIR/get.sh"
fi
echo "POSIX syntax check: PASS"

# 2. Direct install.sh --environment comma-separated list.
h_multi="$TEST_ROOT/multi-env"
mkdir -p "$h_multi"
HOME="$h_multi" "$KIT_DIR/install.sh" --environment claude,codex --features memory --mode copy --on-exist skip --yes >/dev/null
test -f "$h_multi/.claude/commands/ai-new.md"
test -f "$h_multi/.agents/skills/ai-new/SKILL.md"
test ! -e "$h_multi/.config/opencode"
test ! -e "$h_multi/.config/mrcall-ai-kit/memory.on"
echo "install.sh comma-separated --environment: PASS"

# 3. Piped get.sh non-interactive (--yes) keeps hooks dormant while on-demand resume works.
h_dormant="$TEST_ROOT/dormant"
proj_dormant="$TEST_ROOT/proj-dormant"
mkdir -p "$h_dormant/.codex/sessions/2026/12/15" "$proj_dormant"
git -C "$proj_dormant" init -q
sid="019a0000-0000-7000-8000-000000000099"
handoff=$'===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n- Goal: Export CSV\n- Constraints: Keep simple\n- Decided: Use CSV\n- Rejected: JSON\n- State: Recorded\n- Next: Test commas in names\n- Ask: None\n===MRCALL-CHECKPOINT-END==='
python3 - "$h_dormant/.codex/sessions/2026/12/15/rollout-2026-12-15T10-00-00-${sid}.jsonl" "$h_dormant/.codex/history.jsonl" "$proj_dormant" "$sid" "$handoff" <<'PY'
import json, sys
rpath, hpath, proj, sid, handoff = sys.argv[1:]
rows = [
    {"timestamp": "2026-12-15T10:00:00Z", "type": "session_meta", "payload": {"id": sid, "cwd": proj, "originator": "codex_cli_rs"}},
    {"timestamp": "2026-12-15T10:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
    {"timestamp": "2026-12-15T10:00:01Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Use CSV for export."}]}},
    {"timestamp": "2026-12-15T10:00:02Z", "type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": handoff}]}},
    {"timestamp": "2026-12-15T10:00:02Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1", "last_agent_message": handoff}},
]
open(rpath, "w").write("\n".join(json.dumps(r) for r in rows) + "\n")
open(hpath, "w").write(json.dumps({"session_id": sid, "ts": 1797328801, "text": "Use CSV for export."}) + "\n")
PY

out_dormant="$(cd "$h_dormant" && cat "$KIT_DIR/get.sh" | env -u MRCALL_KIT_HOME -u CODEX_HOME -u CLAUDE_CONFIG_DIR HOME="$h_dormant" PA2S_SOURCE_DIR="$KIT_DIR" sh -s -- --yes)"
echo "$out_dormant" | grep -q "codex: hooks dormant"
test -f "$h_dormant/.agents/skills/ai-new/SKILL.md"
test -f "$h_dormant/.agents/skills/ai-resume/SKILL.md"
test -f "$h_dormant/.agents/skills/recall/SKILL.md"
test ! -e "$h_dormant/.config/mrcall-ai-kit/memory.on"
test ! -e "$h_dormant/.codex/hooks.json"
resume_out="$(cd "$proj_dormant" && env -u MRCALL_KIT_HOME -u CODEX_HOME -u CODEX_THREAD_ID HOME="$h_dormant" python3 "$h_dormant/.config/mrcall-ai-kit/recall" resume)"
echo "$resume_out" | grep -q "Test commas in names"
echo "piped get.sh dormant default + non-git summary + on-demand resume: PASS"

# 4. Piped get.sh with --clients claude,codex --activate-memory --yes.
h_active="$TEST_ROOT/active"
mkdir -p "$h_active"
out_active="$(cat "$KIT_DIR/get.sh" | env -u MRCALL_KIT_HOME -u CODEX_HOME -u CLAUDE_CONFIG_DIR HOME="$h_active" PA2S_SOURCE_DIR="$KIT_DIR" sh -s -- --clients claude,codex --activate-memory --yes)"
test -f "$h_active/.config/mrcall-ai-kit/memory.on"
grep -q 'recall\\" hook Stop' "$h_active/.claude/settings.json"
grep -q 'recall\\" hook Stop' "$h_active/.codex/hooks.json"
test ! -e "$h_active/.config/opencode"
echo "$out_active" | grep -q "/hooks"
echo "piped get.sh --clients claude,codex --activate-memory --yes: PASS"

# 4b. --no-activate-memory keeps hooks dormant even if explicit.
h_noact="$TEST_ROOT/noact"
mkdir -p "$h_noact"
cat "$KIT_DIR/get.sh" | env -u MRCALL_KIT_HOME -u CODEX_HOME -u CLAUDE_CONFIG_DIR HOME="$h_noact" PA2S_SOURCE_DIR="$KIT_DIR" sh -s -- --clients claude --no-activate-memory --yes >/dev/null
test -f "$h_noact/.claude/commands/ai-new.md"
test ! -e "$h_noact/.config/mrcall-ai-kit/memory.on"
test ! -e "$h_noact/.claude/settings.json"
echo "piped get.sh --no-activate-memory --yes: PASS"

# 4c. --activate-memory without memory in --features fails cleanly.
if cat "$KIT_DIR/get.sh" | env -u MRCALL_KIT_HOME -u CODEX_HOME -u CLAUDE_CONFIG_DIR HOME="$h_noact" PA2S_SOURCE_DIR="$KIT_DIR" sh -s -- --clients claude --features doc-harness --activate-memory --yes >/dev/null 2>&1; then
  echo "Expected --activate-memory without memory to fail" >&2
  exit 1
fi
echo "piped get.sh rejects --activate-memory without memory: PASS"

# 5. Dry-run writes nothing.
h_dry="$TEST_ROOT/dry"
mkdir -p "$h_dry"
cat "$KIT_DIR/get.sh" | env -u MRCALL_KIT_HOME -u CODEX_HOME -u CLAUDE_CONFIG_DIR HOME="$h_dry" PA2S_SOURCE_DIR="$KIT_DIR" sh -s -- --clients all --dry-run --yes >/dev/null
test ! -e "$h_dry/.config"
test ! -e "$h_dry/.claude"
test ! -e "$h_dry/.agents"
echo "piped get.sh --dry-run: PASS"

# 6. Pre-configured home with foreign hook: rerun get.sh preserves foreign hook and updates safely.
h_pre="$TEST_ROOT/pre"
mkdir -p "$h_pre/.claude"
printf '%s\n' '{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"foreign-hook"}]}]}}' > "$h_pre/.claude/settings.json"
cat "$KIT_DIR/get.sh" | env -u MRCALL_KIT_HOME -u CODEX_HOME -u CLAUDE_CONFIG_DIR HOME="$h_pre" PA2S_SOURCE_DIR="$KIT_DIR" sh -s -- --clients claude --activate-memory --yes >/dev/null
cat "$KIT_DIR/get.sh" | env -u MRCALL_KIT_HOME -u CODEX_HOME -u CLAUDE_CONFIG_DIR HOME="$h_pre" PA2S_SOURCE_DIR="$KIT_DIR" sh -s -- --clients claude --yes >/dev/null
grep -q 'foreign-hook' "$h_pre/.claude/settings.json"
grep -q 'recall\\" hook Stop' "$h_pre/.claude/settings.json"
echo "piped get.sh rerun preserves foreign hooks: PASS"

# 7. Interactive piped get.sh reads prompts from /dev/tty via pty.
h_pty="$TEST_ROOT/pty"
mkdir -p "$h_pty/.claude"
python3 - "$KIT_DIR/get.sh" "$KIT_DIR" "$h_pty" <<'PY'
import os, pty, select, subprocess, sys

get_sh, kit_dir, home = sys.argv[1:]
master, slave = pty.openpty()
env = os.environ.copy()
for k in ("MRCALL_KIT_HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
    env.pop(k, None)
env["HOME"] = home
env["PA2S_SOURCE_DIR"] = kit_dir

proc = subprocess.Popen(
    ["sh", "-c", f'cat "{get_sh}" | sh'],
    stdin=subprocess.DEVNULL,
    stdout=slave,
    stderr=slave,
    env=env,
    preexec_fn=lambda: (os.setsid(), __import__("fcntl").ioctl(slave, __import__("termios").TIOCSCTTY, 0)),
    close_fds=True,
)
os.close(slave)
buf = b""
sent_clients = False
sent_memory = False
while True:
    r, _, _ = select.select([master], [], [], 20)
    if not r:
        raise TimeoutError(f"PTY timeout; output so far:\n{buf.decode('utf-8', 'replace')}")
    try:
        chunk = os.read(master, 4096)
    except OSError:
        break
    if not chunk:
        break
    buf += chunk
    text = buf.decode("utf-8", "replace")
    if not sent_clients and "Install for [" in text:
        os.write(master, b"\n")
        sent_clients = True
    if not sent_memory and "Enable automatic session memory now" in text:
        os.write(master, b"y\n")
        sent_memory = True
os.close(master)
rc = proc.wait(timeout=20)
out = buf.decode("utf-8", "replace")
assert rc == 0, f"PTY install exited {rc}:\n{out}"
assert sent_clients and sent_memory, f"Missing expected interactive prompts:\n{out}"
PY
test -f "$h_pty/.config/mrcall-ai-kit/memory.on"
grep -q 'recall\\" hook Stop' "$h_pty/.claude/settings.json"
echo "piped get.sh interactive /dev/tty pty: PASS"

# 8. Standalone piped uninstall.sh removes get.sh copy-mode install cleanly.
cat "$KIT_DIR/uninstall.sh" | env -u MRCALL_KIT_HOME HOME="$h_active" bash -s -- --yes >/dev/null
test ! -e "$h_active/.config/mrcall-ai-kit/recall"
test ! -e "$h_active/.claude/commands/ai-new.md"
test ! -e "$h_active/.agents/skills/ai-new"
! grep -q 'mrcall-ai-kit/recall' "$h_active/.claude/settings.json"
! grep -q 'mrcall-ai-kit/recall' "$h_active/.codex/hooks.json"
echo "piped uninstall.sh cleans get.sh install: PASS"

# 9. Tarball archive URL path via local HTTP server (PA2S_ARCHIVE_URL).
h_url="$TEST_ROOT/url"
mkdir -p "$h_url"
tarball="$TEST_ROOT/pa2s.tar.gz"
git -C "$KIT_DIR" archive --format=tar.gz --prefix=mrcall-ai-kit-test/ HEAD -o "$tarball"
# Inject uncommitted get.sh and updated install.sh into a synthetic tarball for offline test.
syn="$TEST_ROOT/syn/mrcall-ai-kit-test"
mkdir -p "$syn"
tar -xzf "$tarball" -C "$TEST_ROOT/syn"
cp "$KIT_DIR/install.sh" "$syn/install.sh"
cp "$KIT_DIR/get.sh" "$syn/get.sh"
tar -czf "$tarball" -C "$TEST_ROOT/syn" mrcall-ai-kit-test

python3 - "$KIT_DIR/get.sh" "$tarball" "$h_url" <<'PY'
import functools, http.server, os, subprocess, sys, threading

get_sh, tarball, home = sys.argv[1:]
directory = os.path.dirname(tarball)
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=directory)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
t = threading.Thread(target=srv.serve_forever, daemon=True)
t.start()
try:
    url = f"http://127.0.0.1:{srv.server_address[1]}/{os.path.basename(tarball)}"
    env = os.environ.copy()
    for k in ("MRCALL_KIT_HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
        env.pop(k, None)
    env["HOME"] = home
    env["PA2S_ARCHIVE_URL"] = url
    r = subprocess.run(
        ["sh", "-c", f'cat "{get_sh}" | sh -s -- --clients codex --yes'],
        env=env, text=True, capture_output=True, check=True,
    )
    assert "codex: hooks dormant" in r.stdout, r.stdout
finally:
    srv.shutdown()
PY
test -f "$h_url/.agents/skills/ai-new/SKILL.md"
echo "piped get.sh PA2S_ARCHIVE_URL tarball download: PASS"
