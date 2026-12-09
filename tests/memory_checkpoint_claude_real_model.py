#!/usr/bin/env python3
"""One real-model check of the M3 checkpoint request, left out of the ordinary suite because it
spends real tokens: does an actual model, asked through the Stop-block continuation, produce a
well-formed delimited hand-off?

Uses the maintainer's own real Claude Code credentials (`--settings` adds the hook without ever
writing `~/.claude/settings.json`; `HOME`/`CLAUDE_CONFIG_DIR` are never overridden) against a
disposable repository, never a real project, with the memory store isolated
(`MRCALL_KIT_MEMORY_HOME`) and the threshold lowered so one short real exchange crosses it.

Run: python3 tests/memory_checkpoint_claude_real_model.py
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
    claude_bin = shutil.which('claude')
    if not claude_bin:
        print('SKIP: no installed `claude` binary on PATH')
        return
    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_claude_real_model-'))
    workspace = work / 'workspace'
    workspace.mkdir()
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
    (workspace / 'docs').mkdir()
    (workspace / 'docs' / '.doc-profile').write_text('v9\n')

    recall_entry = ROOT / 'shared/scripts/session_recall.py'
    settings = {'hooks': {'Stop': [{'hooks': [
        {'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client claude'}]}]}}

    memory_home = work / 'memory-store'
    # This script drives a real `claude --print` run, a non-interactive invocation the
    # session-close headless gate (checkpoint.CLAUDE_HEADLESS_OPT_IN_ENV) would otherwise skip;
    # it is deliberately exercising the checkpoint path, so it opts in.
    env = dict(os.environ, MRCALL_KIT_MEMORY_HOME=str(memory_home),
               MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS='500',
               MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT='on')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)  # the router's own off-switch, unrelated to the checkpoint (B3a); harmless to clear

    # `--settings` only ADDS to the settings Claude would load otherwise ("load additional
    # settings from"), so without `--setting-sources` excluding "user" here, this real HOME's
    # own already-registered M2 recall hook (pointing at the PRIMARY checkout's installed copy,
    # not this worktree) fires alongside it -- observed: it won the race to create the isolated
    # store first, at its own pre-M3 layout, and this worktree's own hook then refused with
    # `LayoutMismatch`. Excluding "user" leaves only this invocation's own `--settings` hook.
    argv = [claude_bin, '--print', '--setting-sources', 'local', '--settings', json.dumps(settings),
            '--tools', '', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}', '--',
            'In one short sentence, what is 2+2? No tools needed.']
    print('Running one short real Claude Code turn (real spend)...', file=sys.stderr)
    result = subprocess.run(argv, env=env, cwd=workspace, capture_output=True, text=True, timeout=120)
    print('exit:', result.returncode)
    print('stdout:', result.stdout[:2000])
    if result.returncode != 0:
        print('stderr:', result.stderr[:2000])

    conn = store.open_project_db(str(workspace), env)
    try:
        checkpoints = [dict(r) for r in conn.execute("SELECT * FROM checkpoints WHERE client='claude'")]
        pending = [dict(r) for r in conn.execute("SELECT * FROM checkpoint_requests WHERE client='claude'")]
        sessions = [dict(r) for r in conn.execute("SELECT * FROM sessions WHERE client='claude'")]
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
