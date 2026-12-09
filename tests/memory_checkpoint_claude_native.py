#!/usr/bin/env python3
"""Native proof of the M3 checkpoint request on Claude Code's own `Stop` hook, against the real
installed CLI, with a loopback fixture provider (no real model, no real spend) -- the same
technique tests/auto_av_command_native.py already uses to drive Claude Code offline.

Verifies: with the threshold lowered by `MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS`, a single
turn whose fixture usage already crosses it gets exactly one `Stop`-hook block (the continuation
technique `claude/scripts/reread-hook.py` already proves, reused here for the new arithmetic);
the continuation turn's own delimited hand-off is recorded as a checkpoint, the request is marked
answered, and the whole exchange exits 0 with the turn genuinely finished (not wedged).

No text from a real session: every string here is invented for this test.

Run: python3 tests/memory_checkpoint_claude_native.py
"""
import gzip
import http.server
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
from memory import store  # noqa: E402

EVIDENCE_ROOT = Path(os.environ.get(
    'MEMORY_CHECKPOINT_CLAUDE_NATIVE_EVIDENCE_ROOT',
    str(Path.home() / '.local/state/mrcall-ai-kit/memory-probes-20261207/claude-m3')))
EVIDENCE_ROOT.mkdir(parents=True, exist_ok=True)

CHECKPOINT_REPLY = (
    'Here is my continued answer.\n\n===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
    '- Goal: FIXTURE-GOAL\n- Constraints: FIXTURE-CONSTRAINT\n'
    '- Decided: FIXTURE-DECISION\n- Rejected: FIXTURE-REJECTION\n'
    '- State: FIXTURE-STATE\n- Next: FIXTURE-NEXT\n- Ask: FIXTURE-ASK\n'
    '===MRCALL-CHECKPOINT-END==='
)


def check(label, condition):
    status = 'ok' if condition else 'FAIL'
    print(f'{status}: {label}')
    if not condition:
        raise SystemExit(f'failed: {label}')


def claude_server(directory, input_tokens):
    """Turn 1: a plain ack with `input_tokens` already past the lowered threshold. Any later
    turn (the Stop-hook's own continuation) carries the checkpoint block instead."""
    state = {'count': 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
            if self.headers.get('Content-Encoding') == 'gzip':
                body = gzip.decompress(body)
            request = json.loads(body)
            state['count'] += 1
            with (directory / 'requests.jsonl').open('a') as handle:
                handle.write(json.dumps(request) + '\n')
            text = 'FIXTURE-FIRST-ACK' if state['count'] == 1 else CHECKPOINT_REPLY
            message = {'id': 'msg_fixture', 'type': 'message', 'role': 'assistant',
                       'model': request.get('model', 'fixture'), 'content': [],
                       'stop_reason': None, 'stop_sequence': None,
                       'usage': {'input_tokens': input_tokens, 'output_tokens': 5}}
            events = [('message_start', {'type': 'message_start', 'message': message}),
                      ('content_block_start', {'type': 'content_block_start', 'index': 0,
                                               'content_block': {'type': 'text', 'text': ''}}),
                      ('content_block_delta', {'type': 'content_block_delta', 'index': 0,
                                               'delta': {'type': 'text_delta', 'text': text}}),
                      ('content_block_stop', {'type': 'content_block_stop', 'index': 0}),
                      ('message_delta', {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn',
                                         'stop_sequence': None}, 'usage': {'output_tokens': 5}}),
                      ('message_stop', {'type': 'message_stop'})]
            if request.get('stream'):
                data = ''.join('event: ' + event + '\ndata: ' + json.dumps(payload) + '\n\n'
                               for event, payload in events).encode()
                content_type = 'text/event-stream'
            else:
                message.update(content=[{'type': 'text', 'text': text}], stop_reason='end_turn')
                data = json.dumps(message).encode()
                content_type = 'application/json'
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


def main():
    claude_bin = shutil.which('claude')
    if not claude_bin:
        print('SKIP: no installed `claude` binary on PATH')
        return
    work = Path.home() / '.local/state/mrcall-ai-kit/memory-probes-20261207/claude-m3-tmp'
    import tempfile
    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_claude_native-', dir=EVIDENCE_ROOT))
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
    server, state = claude_server(work, input_tokens=5000)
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
    # This development shell runs with the checkpoint feature off by its own maintainer default;
    # the isolated process this test launches must not inherit that (memory_checkpoint_opencode_
    # native.py's own docstring explains why).
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    for key in ('ANTHROPIC_AUTH_TOKEN', 'CLAUDECODE'):
        env.pop(key, None)

    # Unlike tests/auto_av_command_native.py's own Claude invocation, this test needs the real
    # session transcript on disk -- the importer's own only source of occupancy and final-answer
    # text -- so `--no-session-persistence` (which that other fixture uses, since it only cares
    # about request content) is deliberately left off here.
    # `--mcp-config <configs...>` is variadic (`claude --help`) and would otherwise swallow the
    # positional prompt too, now that `--no-session-persistence` no longer sits between them as
    # the next-flag boundary that stopped it in tests/auto_av_command_native.py's own invocation.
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
        check('the native `claude --print` process exits 0 (the Stop-block continuation finished, never wedged)',
              code == 0 and reason is None)
        check('exactly two model requests: the first turn, then the one continuation turn the Stop-block asked for',
              state['count'] == 2)

        conn = store.open_project_db(str(workspace), env)
        try:
            checkpoints = [dict(r) for r in conn.execute("SELECT * FROM checkpoints WHERE client='claude'")]
            requests_pending = [dict(r) for r in conn.execute(
                "SELECT * FROM checkpoint_requests WHERE client='claude'")]
        finally:
            conn.close()
        check('exactly one checkpoint request was recorded for this crossing', len(requests_pending) == 1)
        check('a valid checkpoint, carrying the hand-off, was extracted and recorded',
              len(checkpoints) == 1 and 'FIXTURE-GOAL' in checkpoints[0]['text'])
        check('the recorded request was marked answered by that checkpoint',
              requests_pending and requests_pending[0]['answered_at'] is not None)
        print('All Claude Code checkpoint-request native checks passed.')
    finally:
        print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
