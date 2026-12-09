#!/usr/bin/env python3
"""Plan verification check 4 (Codex half): does any mid-turn hook point exist on Codex at all?
The installed 0.175.0 binary's own strings name `PreToolUse`/`PostToolUse`/`Notification`/
`SubagentStop`/`UserPromptSubmit` alongside `Stop` -- the same vocabulary Claude Code's hooks
use -- which `docs/memory.md` had not yet confirmed native for Codex. This registers a
`PostToolUse` hook (never wired into `_do_hook`'s own checkpoint logic; this is a probe, not an
activation) and checks only whether Codex ever invokes it around a real function call, with a
loopback fixture provider (no real model, no real spend).

Run: python3 tests/memory_checkpoint_codex_posttooluse_native.py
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
EVIDENCE_ROOT = Path(os.environ.get(
    'MEMORY_CHECKPOINT_CODEX_NATIVE_EVIDENCE_ROOT',
    str(Path.home() / '.local/state/mrcall-ai-kit/memory-probes-20261207/codex-m3')))
EVIDENCE_ROOT.mkdir(parents=True, exist_ok=True)

fixture_spec = importlib.util.spec_from_file_location('stop_fixture', ROOT / 'tests/completion_stop_native.py')
fixture = importlib.util.module_from_spec(fixture_spec)
fixture_spec.loader.exec_module(fixture)


def check(label, condition):
    status = 'ok' if condition else 'FAIL'
    print(f'{status}: {label}')
    if not condition:
        raise SystemExit(f'failed: {label}')


def main():
    codex_bin = shutil.which('codex')
    if not codex_bin:
        print('SKIP: no installed `codex` binary on PATH')
        return
    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_codex_posttooluse-', dir=EVIDENCE_ROOT))
    home = work / 'home'
    workspace = work / 'workspace'
    workspace.mkdir(parents=True)
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)

    codex_home = home / '.codex'
    codex_home.mkdir(parents=True)
    probe_marker = work / 'posttooluse-fired.jsonl'
    hook_script = work / 'probe_hook.py'
    hook_script.write_text(
        "import json,sys\n"
        "from pathlib import Path\n"
        "p=json.load(sys.stdin)\n"
        f"with open({str(probe_marker)!r}, 'a') as f:\n"
        "    f.write(json.dumps(p) + chr(10))\n"
    )
    (codex_home / 'hooks.json').write_text(json.dumps({'hooks': {
        'PostToolUse': [{'hooks': [{'type': 'command', 'command': f'{sys.executable} "{hook_script}"', 'timeout': 5}]}],
        'Stop': [{'hooks': [{'type': 'command', 'command': f'{sys.executable} "{hook_script}"', 'timeout': 5}]}],
    }}))

    def responder(request, count):
        if count == 1:
            return {'id': f'msg_{count}', 'type': 'function_call', 'call_id': 'call_fixture1',
                    'name': 'shell', 'arguments': json.dumps({'command': ['echo', 'fixture-probe']})}
        return {'id': f'msg_{count}', 'type': 'message', 'role': 'assistant', 'status': 'completed',
                'content': [{'type': 'output_text', 'text': 'FIXTURE-DONE-AFTER-TOOL', 'annotations': []}]}

    server = fixture.serve(work, responder)
    (codex_home / 'config.toml').write_text(
        'model = "offline-fixture"\nmodel_provider = "fixture"\napproval_policy = "never"\n'
        '[model_providers.fixture]\nname = "Offline fixture"\n'
        f'base_url = "http://127.0.0.1:{server.server_port}/v1"\nwire_api = "responses"\nrequires_openai_auth = false\n'
        '[features]\napps = false\nmulti_agent = false\nenable_request_compression = false\n')

    env = dict(os.environ, HOME=str(home), CODEX_HOME=str(codex_home))
    for key in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENROUTER_API_KEY'):
        env.pop(key, None)

    argv = [codex_bin, 'exec', '--json', '--skip-git-repo-check', '--sandbox', 'read-only',
            '--dangerously-bypass-hook-trust', '--cd', str(workspace),
            'Run the fixture tool then stop.']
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
        events = []
        if probe_marker.exists():
            events = [json.loads(line).get('hook_event_name') for line in probe_marker.read_text().splitlines()]
        print('hook events observed:', events)
        check('a PostToolUse event was delivered to the hook at least once', 'PostToolUse' in events)
    finally:
        print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
