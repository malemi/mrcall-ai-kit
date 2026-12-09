#!/usr/bin/env python3
"""Plan verification check 1: a short native session below the checkpoint threshold ends with
no request and no added turn. Reuses tests/memory_checkpoint_claude_native.py's own loopback
fixture harness for Claude Code (no real model, no real spend), with the fixture's own usage
left well under the lowered threshold instead of past it.

Run: python3 tests/memory_checkpoint_below_threshold_native.py
"""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
from memory import store  # noqa: E402

spec = importlib.util.spec_from_file_location('claude_checkpoint_fixture', ROOT / 'tests/memory_checkpoint_claude_native.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

EVIDENCE_ROOT = Path(os.environ.get(
    'MEMORY_CHECKPOINT_CLAUDE_NATIVE_EVIDENCE_ROOT',
    str(Path.home() / '.local/state/mrcall-ai-kit/memory-probes-20261207/claude-m3')))


def check(label, condition):
    status = 'ok' if condition else 'FAIL'
    print(f'{status}: {label}')
    if not condition:
        raise SystemExit(f'failed: {label}')


def main():
    claude_bin = shutil.which('claude')
    if not claude_bin:
        print('SKIP: no installed `claude` binary on PATH')
        return
    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_below_threshold-', dir=EVIDENCE_ROOT))
    home = work / 'home'
    workspace = work / 'workspace'
    workspace.mkdir(parents=True)
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
    (workspace / 'docs').mkdir()
    (workspace / 'docs' / '.doc-profile').write_text('v9\n')

    claude_config = home / '.claude'
    claude_config.mkdir(parents=True)
    recall_entry = ROOT / 'shared/scripts/session_recall.py'
    (claude_config / 'settings.json').write_text(json.dumps({
        'hooks': {'Stop': [{'hooks': [
            {'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client claude'}]}]}}))

    memory_home = work / 'memory-store'
    # 300 tokens of fixture usage, threshold 1000: well below the crossing this same harness
    # drives on in tests/memory_checkpoint_claude_native.py (5000 tokens, threshold 1000).
    server, state = fixture.claude_server(work, input_tokens=300)
    env = dict(os.environ, HOME=str(home), CLAUDE_CONFIG_DIR=str(claude_config),
               MRCALL_KIT_MEMORY_HOME=str(memory_home),
               MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS='1000',
               # This fixture drives `claude --print`, a non-interactive run the session-close
               # headless gate (checkpoint.CLAUDE_HEADLESS_OPT_IN_ENV) would otherwise skip; this
               # script is deliberately exercising the checkpoint path, so it opts in.
               MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT='on',
               ANTHROPIC_API_KEY='fake-loopback-only',
               ANTHROPIC_BASE_URL=f'http://127.0.0.1:{server.server_port}',
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', CLAUDE_CODE_DISABLE_1M_CONTEXT='1')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    for key in ('ANTHROPIC_AUTH_TOKEN', 'CLAUDECODE'):
        env.pop(key, None)

    argv = [claude_bin, '--print', '--model', 'claude-sonnet-4-6', '--tools', '',
            '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}', '--',
            'FIXTURE-TASK: reply briefly.']
    started = time.monotonic()
    reason = None
    with (work / 'stdout.log').open('wb') as stdout, (work / 'stderr.log').open('wb') as stderr:
        process = subprocess.Popen(argv, env=env, cwd=workspace, stdout=stdout, stderr=stderr,
                                   start_new_session=True)
        while process.poll() is None:
            if time.monotonic() - started > 60:
                reason = '60-second deadline'
            if stdout.tell() + stderr.tell() > 2_000_000:
                reason = '2MB output cap'
            if reason:
                os.killpg(process.pid, signal.SIGKILL)
                break
            time.sleep(.05)
        code = process.wait(timeout=5)
    server.shutdown()

    try:
        check('the native process exits 0', code == 0 and reason is None)
        check('exactly one model request: no continuation turn was added', state['count'] == 1)
        conn = store.open_project_db(str(workspace), env)
        try:
            checkpoints = conn.execute("SELECT count(*) AS n FROM checkpoints WHERE client='claude'").fetchone()['n']
            pending = conn.execute(
                "SELECT count(*) AS n FROM checkpoint_requests WHERE client='claude'").fetchone()['n']
        finally:
            conn.close()
        check('no checkpoint request was recorded', pending == 0)
        check('no checkpoint was recorded', checkpoints == 0)
        print('Below-threshold native check passed: no request, no added turn.')
    finally:
        print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
