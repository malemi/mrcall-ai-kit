#!/usr/bin/env python3
"""One real-model check, milestone review of M3's unverified item: does a REAL Claude model,
asked mid-turn through `PostToolUse`'s own `additionalContext` (never the Stop-block), actually
write the delimited hand-off inside that SAME turn's final answer -- the exact place
`checkpoint.extract_checkpoint` looks (`turn.final_answer`, `importer._import_entry`)? The
Stop-based real-model check (`memory_checkpoint_claude_real_model.py`) already confirms
compliance through the Stop-block continuation; this is the separate, PostToolUse-specific
delivery point the fixture-only check (`memory_checkpoint_claude_posttooluse_native.py`) could
not answer, since a fixture provider's own reply is scripted, never a real model's choice.

Real spend: one short turn with one trivial tool call (`echo`), the model's own continuation
after the tool result. Uses the maintainer's own real Claude Code credentials against a
disposable repository, the memory store isolated (`MRCALL_KIT_MEMORY_HOME`), the threshold
lowered so the first reply (which already includes the tool-call request) crosses it.

Run: python3 tests/memory_checkpoint_claude_real_posttooluse.py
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
    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_claude_real_posttooluse-'))
    workspace = work / 'workspace'
    workspace.mkdir()
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
    (workspace / 'docs').mkdir()
    (workspace / 'docs' / '.doc-profile').write_text('v9\n')

    recall_entry = ROOT / 'shared/scripts/session_recall.py'
    settings = {'hooks': {
        'Stop': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client claude'}]}],
        'PostToolUse': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook PostToolUse --client claude'}]}],
    }}

    memory_home = work / 'memory-store'
    # This script drives a real `claude --print` run, a non-interactive invocation the
    # session-close headless gate (checkpoint.CLAUDE_HEADLESS_OPT_IN_ENV) would otherwise skip;
    # it is deliberately exercising the checkpoint path, so it opts in.
    env = dict(os.environ, MRCALL_KIT_MEMORY_HOME=str(memory_home),
               MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS='500',
               MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT='on',
               MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT='on')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)  # the router's own off-switch, unrelated to the checkpoint (B3a)

    # Same `--setting-sources local` reasoning as the Stop-based real-model check: without it,
    # this real HOME's own already-registered recall hook (the primary checkout) races this
    # worktree's isolated one for the same store.
    argv = [claude_bin, '--print', '--setting-sources', 'local', '--settings', json.dumps(settings),
            '--allowedTools', 'Bash', '--permission-mode', 'bypassPermissions',
            '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}', '--',
            'Run `echo fixture-real-posttooluse` with the Bash tool, then tell me its output in one sentence.']
    print('Running one short real Claude Code turn with a tool call (real spend)...', file=sys.stderr)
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
