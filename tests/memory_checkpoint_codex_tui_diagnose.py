#!/usr/bin/env python3
"""Diagnose the SessionStart/compact delivery on Codex's own interactive TUI (coordinator
follow-up, 2026-12-09): the earlier diagnosis (tests/memory_checkpoint_codex_sessionstart_
diagnose.py) found SessionStart fires correctly with source="compact" and the hook itself runs
clean, but every message in that run was `origin=unknown` (confirmed: `codex exec`'s own
prompts carry no typed-prompt evidence at all, docs/memory.md's own documented, pre-existing
limit) and no checkpoint existed either, so `after_compaction_slice`'s own `WHERE origin=
'operator'` query legitimately had nothing to return -- a confound of this milestone's own test
method (`exec` throughout), not a version regression. This drives the real interactive TUI
instead, the same way the M2 addendum's own check 7 did on 0.174.0, to settle whether 0.175.0
actually differs.

Real spend, small (the addendum's own method: a low `model_auto_compact_token_limit`). Isolated
CODEX_HOME (a copied auth.json only), its own tmux socket, disposable repository.

Run: python3 tests/memory_checkpoint_codex_tui_diagnose.py
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
from memory import store  # noqa: E402

TMUX_SOCKET = 'm3codexdiagnose'


def tmux(*args):
    return subprocess.run(['tmux', '-L', TMUX_SOCKET, *args], capture_output=True, text=True)


def screen(pane, lines=100):
    return tmux('capture-pane', '-p', '-t', pane, '-S', f'-{lines}').stdout


def typeline(pane, text):
    tmux('send-keys', '-t', pane, '-l', '--', text)
    time.sleep(0.5)
    tmux('send-keys', '-t', pane, 'Enter')


def wait_for(pane, pattern, timeout=120):
    import re
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if re.search(pattern, screen(pane, 300)):
            return True
        time.sleep(1)
    return False


def wait_idle(pane, timeout=120):
    """Waits until the TUI shows neither "esc to interrupt" (a turn, or a compaction, still
    running) nor a queued-message notice, so the NEXT typed line is a genuinely new turn rather
    than racing an in-progress one -- the bug the first run of this script hit: its own `wait_for`
    matched the typed line's own echoed text immediately, so three messages were sent back to
    back while the first compaction (triggered before any reply at all) was still running."""
    import re
    deadline = time.monotonic() + timeout
    stable_since = None
    while time.monotonic() < deadline:
        text = screen(pane, 300)
        busy = re.search(r'esc to interrupt|Messages to be submitted', text)
        if not busy:
            if stable_since is None:
                stable_since = time.monotonic()
            elif time.monotonic() - stable_since > 2:
                return True
        else:
            stable_since = None
        time.sleep(1)
    return False


def main():
    codex_bin = shutil.which('codex')
    if not codex_bin:
        print('SKIP: no installed `codex` binary on PATH')
        return
    real_auth = Path.home() / '.codex' / 'auth.json'
    if not real_auth.is_file():
        print('SKIP: no real Codex auth.json to copy')
        return

    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_codex_tui_diagnose-'))
    workspace = work / 'workspace'
    workspace.mkdir()
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
    (workspace / 'docs').mkdir()
    (workspace / 'docs' / '.doc-profile').write_text('v9\n')

    codex_home = work / 'codex-home'
    codex_home.mkdir()
    shutil.copy2(real_auth, codex_home / 'auth.json')
    os.chmod(codex_home / 'auth.json', 0o600)
    recall_entry = ROOT / 'shared/scripts/session_recall.py'
    sessionstart_log = work / 'sessionstart-hook-calls.jsonl'
    wrapper = work / 'sessionstart_wrapper.py'
    wrapper.write_text(
        "import json, sys, subprocess\n"
        "data = sys.stdin.read()\n"
        f"with open({str(sessionstart_log)!r}, 'a') as f:\n"
        "    f.write(data + chr(10))\n"
        f"proc = subprocess.run(['python3', {str(recall_entry)!r}, 'hook', 'SessionStart', '--client', 'codex'],\n"
        "                      input=data, capture_output=True, text=True)\n"
        f"with open({str(sessionstart_log)!r}, 'a') as f:\n"
        "    f.write(json.dumps({'exit': proc.returncode, 'stdout': proc.stdout, 'stderr': proc.stderr}) + chr(10))\n"
        "sys.stdout.write(proc.stdout)\n"
    )
    (codex_home / 'hooks.json').write_text(json.dumps({'hooks': {
        'Stop': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client codex'}]}],
        'SessionStart': [{'hooks': [{'type': 'command', 'command': f'python3 "{wrapper}"'}]}],
    }}))
    (codex_home / 'config.toml').write_text(
        'approval_policy = "never"\nmodel_auto_compact_token_limit = 1500\n'
        f'[projects."{workspace}"]\ntrust_level = "trusted"\n')

    memory_home = work / 'memory-store'
    env = dict(os.environ, CODEX_HOME=str(codex_home), MRCALL_KIT_MEMORY_HOME=str(memory_home),
               TERM='xterm-256color')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    for key in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENROUTER_API_KEY'):
        env.pop(key, None)

    tmux('kill-server')  # clean slate on this private socket
    tmux('new-session', '-d', '-s', 'main', '-x', '220', '-y', '50', '-c', str(workspace))
    for key, value in env.items():
        tmux('set-environment', '-t', 'main', key, value)
    tmux('send-keys', '-t', 'main', f'cd {workspace} && exec env CODEX_HOME={codex_home} '
         f'MRCALL_KIT_MEMORY_HOME={memory_home} TERM=xterm-256color {codex_bin} --dangerously-bypass-hook-trust',
         'Enter')

    try:
        if not wait_for('main', r'>_|Ask Codex|codex'):
            print('FAIL: TUI did not start'); print(screen('main', 200)); return
        time.sleep(2)
        typeline('main', 'Say only the word READY, nothing else.')
        wait_idle('main', timeout=90)
        typeline('main', 'Now say only the word STEADY, nothing else, to grow the context further.')
        wait_idle('main', timeout=90)
        typeline('main', 'Now say only the word GO, nothing else.')
        wait_idle('main', timeout=90)
        time.sleep(2)
        (work / 'final-screen.txt').write_text(screen('main', 300))
        typeline('main', '/quit')
        time.sleep(3)
    finally:
        tmux('kill-server')

    conn = store.open_project_db(str(workspace), env)
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT msg_id, origin, origin_rule, substr(text,1,50) AS t FROM messages ORDER BY at")]
        compactions = [dict(r) for r in conn.execute("SELECT * FROM compactions")]
        deliveries = [dict(r) for r in conn.execute("SELECT * FROM after_compaction_deliveries")]
    finally:
        conn.close()
    print('messages:', rows)
    print('compactions:', compactions)
    print('after_compaction_deliveries:', deliveries)
    print('SessionStart hook calls:',
          sessionstart_log.read_text() if sessionstart_log.exists() else '(never invoked)')
    print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
