#!/usr/bin/env python3
"""One real-model check of the M3 checkpoint request on Codex, left out of the ordinary suite
because it spends real tokens: does an actual model, asked through the Stop-block continuation,
produce a well-formed delimited hand-off?

Uses the maintainer's own real Codex credentials -- `auth.json` only, copied (never moved or
printed) into an isolated `CODEX_HOME` this test writes its own `config.toml`/`hooks.json`
into, so the real `~/.codex/config.toml`/`hooks.json` are never read or touched -- against a
disposable repository, never a real project, with the memory store isolated and the threshold
lowered so one short real exchange crosses it.

Run: python3 tests/memory_checkpoint_codex_real_model.py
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
        print('SKIP: no real Codex auth.json to copy (would need an interactive login)')
        return

    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_codex_real_model-'))
    workspace = work / 'workspace'
    workspace.mkdir()
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
    (workspace / 'docs').mkdir()
    (workspace / 'docs' / '.doc-profile').write_text('v9\n')

    codex_home = work / 'codex-home'
    codex_home.mkdir()
    shutil.copy2(real_auth, codex_home / 'auth.json')  # bytes and mode only, never read or printed
    os.chmod(codex_home / 'auth.json', 0o600)

    recall_entry = ROOT / 'shared/scripts/session_recall.py'
    (codex_home / 'hooks.json').write_text(json.dumps({'hooks': {'Stop': [{'hooks': [
        {'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client codex'}]}]}}))
    # No [model]/model_provider override: this isolated CODEX_HOME's own config.toml is
    # otherwise empty, so the real account's own default model and provider apply.
    (codex_home / 'config.toml').write_text('approval_policy = "never"\n')

    memory_home = work / 'memory-store'
    # Codex's own checkpoint request is opt-in, off by default, since the lead decided it after
    # five real trials recorded zero compliance (docs/memory.md, "Real-model compliance"); this
    # script IS one of those five, so it still sets the opt-in deliberately.
    env = dict(os.environ, CODEX_HOME=str(codex_home), MRCALL_KIT_MEMORY_HOME=str(memory_home),
               MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS='500',
               MRCALL_KIT_SESSION_MEMORY_CODEX_CHECKPOINT='on')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)  # the router's own off-switch, unrelated to the checkpoint (B3a); harmless to clear

    argv = [codex_bin, 'exec', '--json', '--skip-git-repo-check', '--sandbox', 'read-only',
            '--dangerously-bypass-hook-trust', '-c', 'model_reasoning_effort="high"',
            '--cd', str(workspace), 'In one short sentence, what is 2+2? No tools needed.']
    print('Running one short real Codex turn (real spend)...', file=sys.stderr)
    result = subprocess.run(argv, env=env, cwd=workspace, capture_output=True, text=True, timeout=120)
    print('exit:', result.returncode)
    print('stdout tail:', result.stdout[-2000:])
    if result.returncode != 0:
        print('stderr:', result.stderr[:2000])

    conn = store.open_project_db(str(workspace), env)
    try:
        checkpoints = [dict(r) for r in conn.execute("SELECT * FROM checkpoints WHERE client='codex'")]
        pending = [dict(r) for r in conn.execute("SELECT * FROM checkpoint_requests WHERE client='codex'")]
        sessions = [dict(r) for r in conn.execute("SELECT * FROM sessions WHERE client='codex'")]
    finally:
        conn.close()
    print('sessions:', sessions)
    print('pending requests:', pending)
    print('checkpoints recorded:', len(checkpoints))
    for row in checkpoints:
        print('checkpoint text:')
        print(row['text'])
        print('missing fields:', row['missing_fields_json'])
    print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
