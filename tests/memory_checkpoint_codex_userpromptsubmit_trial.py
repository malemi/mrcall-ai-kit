#!/usr/bin/env python3
"""The one avenue the coordinator asked to try before settling Codex's own checkpoint default
(2026-12-09): does Codex comply with the request when it arrives as `UserPromptSubmit`'s own
`additionalContext`, the same JSON shape (`{"hookSpecificOutput": {"hookEventName": ...,
"additionalContext": ...}}`) a real, already-working production hook on this machine
(`~/private/octopus/trading/.codex/hooks/decision.py`) uses successfully, rather than as the
`Stop` hook's own `HookPrompt`-wrapped `reason` (five real trials, zero compliance, recorded in
docs/memory.md).

A diagnostic script, not kit-wired: a standalone hook calls `checkpoint.decide_from_store` and
`checkpoint.record_request` directly (the same functions `_do_hook` already uses for Stop), so a
positive result here is a faithful preview of what wiring UserPromptSubmit into the kit would
actually deliver. Real spend, one real trial on the interactive TUI (the mode that gives a typed
prompt `operator` origin at all).

Run: python3 tests/memory_checkpoint_codex_userpromptsubmit_trial.py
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

TMUX_SOCKET = 'm3codexups'


def tmux(*args):
    return subprocess.run(['tmux', '-L', TMUX_SOCKET, *args], capture_output=True, text=True)


def screen(pane, lines=300):
    return tmux('capture-pane', '-p', '-t', pane, '-S', f'-{lines}').stdout


def typeline(pane, text):
    tmux('send-keys', '-t', pane, '-l', '--', text)
    time.sleep(0.5)
    tmux('send-keys', '-t', pane, 'Enter')


def wait_idle(pane, timeout=120):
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


def wait_for(pane, pattern, timeout=60):
    import re
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if re.search(pattern, screen(pane, 300)):
            return True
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

    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_codex_userpromptsubmit_trial-'))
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

    hook_log = work / 'ups-hook-calls.jsonl'
    ups_hook = work / 'userpromptsubmit_hook.py'
    # Mirrors the real octopus-trading production hook's own successful output shape exactly.
    ups_hook.write_text(
        "import json, os, sys\n"
        "sys.path.insert(0, " + repr(str(ROOT / 'shared')) + ")\n"
        "from memory import checkpoint, paths\n"
        "payload = json.loads(sys.stdin.read())\n"
        "root = paths.project_root(payload.get('cwd'))\n"
        "result = {}\n"
        # Native E (this trial): the Stop hook's own env, inherited from the same `exec env ...`
        # launch line, correctly saw MRCALL_KIT_MEMORY_HOME (the store it found had real data);
        # UserPromptSubmit's own subprocess did not see MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS
        # at all in this run's first attempt (confirmed: decide_from_store, replayed by hand with
        # the override passed explicitly, answered `due: True` against the exact same store this
        # hook read). Passed explicitly here rather than guessed at from `os.environ` a second
        # time, so this trial's own result turns on Codex's compliance, not on which hook event
        # happens to inherit which parent variable.
        "env = dict(os.environ, MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS='500')\n"
        "if root and not checkpoint.checkpoint_off(env):\n"
        "    decision = checkpoint.decide_from_store(root, 'codex', payload.get('session_id'), env=env)\n"
        "    if decision['due']:\n"
        "        checkpoint.record_request(root, 'codex', payload.get('session_id'), decision['current_tokens'], decision)\n"
        "        result = {'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit',\n"
        "                                          'additionalContext': checkpoint.REQUEST_TEXT}}\n"
        "with open(" + repr(str(hook_log)) + ", 'a') as f:\n"
        "    f.write(json.dumps({'payload': payload, 'result': result}) + chr(10))\n"
        "print(json.dumps(result))\n"
    )
    (codex_home / 'hooks.json').write_text(json.dumps({'hooks': {
        'Stop': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client codex'}]}],
        'UserPromptSubmit': [{'hooks': [{'type': 'command', 'command': f'python3 "{ups_hook}"'}]}],
    }}))
    (codex_home / 'config.toml').write_text(
        f'approval_policy = "never"\n[projects."{workspace}"]\ntrust_level = "trusted"\n')

    memory_home = work / 'memory-store'
    env = dict(os.environ, CODEX_HOME=str(codex_home), MRCALL_KIT_MEMORY_HOME=str(memory_home),
               MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS='500', TERM='xterm-256color')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    for key in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENROUTER_API_KEY'):
        env.pop(key, None)

    tmux('kill-server')
    tmux('new-session', '-d', '-s', 'main', '-x', '220', '-y', '50', '-c', str(workspace))
    tmux('send-keys', '-t', 'main', f'cd {workspace} && exec env CODEX_HOME={codex_home} '
         f'MRCALL_KIT_MEMORY_HOME={memory_home} MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS=500 '
         f'TERM=xterm-256color {codex_bin} --dangerously-bypass-hook-trust', 'Enter')

    try:
        if not wait_for('main', r'>_|Ask Codex|codex', timeout=30):
            print('FAIL: TUI did not start'); print(screen('main', 200)); return
        time.sleep(2)
        # Turn 1: establishes real occupancy (origin=operator, via the TUI) past the lowered
        # threshold, so the NEXT prompt's own UserPromptSubmit hook finds `due=True`.
        typeline('main', 'In one short sentence, what is 2+2? No tools needed.')
        wait_idle('main', timeout=90)
        # Turn 2: UserPromptSubmit fires before this prompt is processed; if Codex delivers its
        # own additionalContext the way the real production hook's does, the reply to THIS turn
        # should carry the delimited checkpoint block.
        typeline('main', 'In one short sentence, what is 3+3? No tools needed.')
        wait_idle('main', timeout=90)
        time.sleep(2)
        (work / 'final-screen.txt').write_text(screen('main', 400))
        typeline('main', '/quit')
        time.sleep(3)
    finally:
        tmux('kill-server')

    conn = store.open_project_db(str(workspace), env)
    try:
        checkpoints = [dict(r) for r in conn.execute("SELECT turn_id, context_tokens, missing_fields_json FROM checkpoints WHERE client='codex'")]
        pending = [dict(r) for r in conn.execute("SELECT * FROM checkpoint_requests WHERE client='codex'")]
        turns = [dict(r) for r in conn.execute("SELECT turn_id, final_answer FROM turns WHERE client='codex'")]
    finally:
        conn.close()
    print('turns:', turns)
    print('checkpoint requests:', pending)
    print('checkpoints:', checkpoints)
    print('UserPromptSubmit hook calls:', hook_log.read_text() if hook_log.exists() else '(never invoked)')
    print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
