#!/usr/bin/env python3
"""Diagnose the SessionStart/compact delivery on the installed Codex (coordinator follow-up,
2026-12-09): a low `model_auto_compact_token_limit` (matching the M2 addendum's own 1500 on
0.174.0) forces a cheap real compaction; every raw JSON event from every turn is saved to disk,
not just a summary, so the exact hook payload/output around the compaction can be inspected.

Real spend, small (the addendum's own method). Isolated CODEX_HOME (a copied auth.json only;
the real ~/.codex/config.toml and hooks.json are never read or touched), disposable repository.

Run: python3 tests/memory_checkpoint_codex_sessionstart_diagnose.py
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
from memory import store  # noqa: E402


def main():
    codex_bin = shutil.which('codex')
    if not codex_bin:
        print('SKIP: no installed `codex` binary on PATH')
        return
    real_auth = Path.home() / '.codex' / 'auth.json'
    if not real_auth.is_file():
        print('SKIP: no real Codex auth.json to copy')
        return

    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_codex_sessionstart_diagnose-'))
    workspace = work / 'workspace'
    workspace.mkdir()
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
    (workspace / 'docs').mkdir()
    (workspace / 'docs' / '.doc-profile').write_text('v9\n')
    # The addendum's own "3000-line padding" shape, enough to force a compaction at a low limit
    # without needing a large stdin-fed file at all.
    (workspace / 'pad.txt').write_text('\n'.join(f'pad line {i}' for i in range(3000)) + '\n')

    codex_home = work / 'codex-home'
    codex_home.mkdir()
    shutil.copy2(real_auth, codex_home / 'auth.json')
    os.chmod(codex_home / 'auth.json', 0o600)
    recall_entry = ROOT / 'shared/scripts/session_recall.py'
    # Diagnostic wrapper: `codex exec --json`'s own event stream carries no hook-invocation item
    # at all (confirmed: nothing resembling "hook" appears in any of the five turns' own raw
    # stdout below), so whether SessionStart fires, and with what payload, can only be observed
    # by having the hook command itself record it, unconditionally, before doing anything else.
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
        'approval_policy = "never"\nmodel_auto_compact_token_limit = 1500\n')

    memory_home = work / 'memory-store'
    env = dict(os.environ, CODEX_HOME=str(codex_home), MRCALL_KIT_MEMORY_HOME=str(memory_home))
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    env.pop('MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS', None)
    for key in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENROUTER_API_KEY'):
        env.pop(key, None)

    def run_turn(n, argv):
        print(f'--- turn {n} ---', file=sys.stderr)
        result = subprocess.run(argv, env=env, cwd=workspace, capture_output=True, text=True, timeout=180)
        (work / f'turn{n}-stdout.jsonl').write_text(result.stdout)
        (work / f'turn{n}-stderr.log').write_text(result.stderr)
        print(f'exit={result.returncode}', file=sys.stderr)
        for line in result.stdout.splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get('type') == 'thread.started':
                print('thread_id:', rec.get('thread_id'), file=sys.stderr)
        return result

    argv1 = [codex_bin, 'exec', '--json', '--skip-git-repo-check', '--sandbox', 'read-only',
             '--dangerously-bypass-hook-trust', '--cd', str(workspace),
             'Read pad.txt with cat and reply with only its last line.']
    r1 = run_turn(1, argv1)
    session_id = None
    for line in r1.stdout.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get('type') == 'thread.started':
            session_id = rec.get('thread_id')
    if not session_id:
        print('FAIL: no session id from turn 1')
        print((work / 'turn1-stderr.log').read_text()[-2000:])
        return

    for n in range(2, 6):
        argv = [codex_bin, 'exec', 'resume', '--json', '--skip-git-repo-check',
                '--dangerously-bypass-hook-trust', session_id,
                'Read pad.txt with cat again and reply with only its last line.']
        run_turn(n, argv)

    conn = store.open_project_db(str(workspace), env)
    try:
        compactions = [dict(r) for r in conn.execute(
            "SELECT at, pre_tokens, post_tokens, model, window_size FROM compactions WHERE client='codex' AND session_id=?",
            (session_id,))]
        deliveries = [dict(r) for r in conn.execute(
            "SELECT * FROM after_compaction_deliveries WHERE client='codex' AND session_id=?", (session_id,))]
    finally:
        conn.close()
    print('compactions:', compactions)
    print('after_compaction_deliveries:', deliveries)
    print('SessionStart hook calls observed:', sessionstart_log.read_text() if sessionstart_log.exists() else '(file never created -- the hook was never invoked at all)')
    print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
