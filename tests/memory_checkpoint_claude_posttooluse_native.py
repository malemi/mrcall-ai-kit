#!/usr/bin/env python3
"""Plan verification check 4 (Claude Code half): a native run where the threshold is crossed
INSIDE a turn, after a tool call, and the `PostToolUse` path delivers the request as
`additionalContext` before the turn ends -- never waiting for the `Stop` boundary. Loopback
fixture provider (no real model, no real spend), the same technique the other native checks in
this file's own family use.

The fixture's first reply makes one tool call (a harmless `echo`); by the time `PostToolUse`
fires, the session's own occupancy (from that first request's `usage`) already crosses the
lowered threshold, so the hook's own `additionalContext` output must reach the SECOND request
(tool result + continuation) within the SAME turn. The fixture's second reply ends the turn
normally; this checks that the request reached the model mid-turn (`additionalContext`), not
that the model then produced a valid checkpoint (`memory_checkpoint_claude_native.py`'s own
Stop-based check already proves the mechanical round trip from request to recorded checkpoint).

Run: python3 tests/memory_checkpoint_claude_posttooluse_native.py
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
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
from memory import store  # noqa: E402

EVIDENCE_ROOT = Path(os.environ.get(
    'MEMORY_CHECKPOINT_CLAUDE_NATIVE_EVIDENCE_ROOT',
    str(Path.home() / '.local/state/mrcall-ai-kit/memory-probes-20261207/claude-m3')))
EVIDENCE_ROOT.mkdir(parents=True, exist_ok=True)


def check(label, condition):
    status = 'ok' if condition else 'FAIL'
    print(f'{status}: {label}')
    if not condition:
        raise SystemExit(f'failed: {label}')


def claude_server(directory, input_tokens):
    state = {'count': 0, 'requests': []}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
            if self.headers.get('Content-Encoding') == 'gzip':
                body = gzip.decompress(body)
            request = json.loads(body)
            state['count'] += 1
            state['requests'].append(request)
            with (directory / 'requests.jsonl').open('a') as handle:
                handle.write(json.dumps(request) + '\n')
            if state['count'] == 1:
                # First reply: one tool call, no text.
                content_blocks = [{'type': 'tool_use', 'id': 'toolu_fixture1', 'name': 'Bash',
                                   'input': {'command': 'echo fixture-tool-output'}}]
                stop_reason = 'tool_use'
                deltas = [('content_block_start', {'type': 'content_block_start', 'index': 0,
                                                   'content_block': {'type': 'tool_use', 'id': 'toolu_fixture1',
                                                                      'name': 'Bash', 'input': {}}}),
                          ('content_block_delta', {'type': 'content_block_delta', 'index': 0,
                                                   'delta': {'type': 'input_json_delta',
                                                             'partial_json': json.dumps({'command': 'echo fixture-tool-output'})}}),
                          ('content_block_stop', {'type': 'content_block_stop', 'index': 0})]
            else:
                content_blocks = [{'type': 'text', 'text': 'FIXTURE-DONE-AFTER-TOOL'}]
                stop_reason = 'end_turn'
                deltas = [('content_block_start', {'type': 'content_block_start', 'index': 0,
                                                   'content_block': {'type': 'text', 'text': ''}}),
                          ('content_block_delta', {'type': 'content_block_delta', 'index': 0,
                                                   'delta': {'type': 'text_delta', 'text': 'FIXTURE-DONE-AFTER-TOOL'}}),
                          ('content_block_stop', {'type': 'content_block_stop', 'index': 0})]
            message = {'id': f'msg_fixture{state["count"]}', 'type': 'message', 'role': 'assistant',
                       'model': request.get('model', 'fixture'), 'content': [],
                       'stop_reason': None, 'stop_sequence': None,
                       'usage': {'input_tokens': input_tokens, 'output_tokens': 5}}
            events = ([('message_start', {'type': 'message_start', 'message': message})] + deltas +
                      [('message_delta', {'type': 'message_delta',
                                          'delta': {'stop_reason': stop_reason, 'stop_sequence': None},
                                          'usage': {'output_tokens': 5}}),
                       ('message_stop', {'type': 'message_stop'})])
            if request.get('stream'):
                data = ''.join('event: ' + event + '\ndata: ' + json.dumps(payload) + '\n\n'
                               for event, payload in events).encode()
                content_type = 'text/event-stream'
            else:
                message.update(content=content_blocks, stop_reason=stop_reason)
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
    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_claude_posttooluse-', dir=EVIDENCE_ROOT))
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
        'hooks': {
            'Stop': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client claude'}]}],
            'PostToolUse': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook PostToolUse --client claude'}]}],
        }}))

    memory_home = work / 'memory-store'
    server, state = claude_server(work, input_tokens=5000)
    env = dict(os.environ, HOME=str(home), CLAUDE_CONFIG_DIR=str(claude_config),
               MRCALL_KIT_MEMORY_HOME=str(memory_home),
               MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS='1000',
               MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT='on',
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

    argv = [claude_bin, '--print', '--model', 'claude-sonnet-4-6',
            '--allowedTools', 'Bash', '--permission-mode', 'bypassPermissions',
            '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}', '--',
            'FIXTURE-TASK: run the echo command then stop.']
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
        check('two model requests: the tool call, then the continuation after its result',
              state['count'] == 2)
        second_request = state['requests'][1]
        texts = json.dumps(second_request)
        check('the SECOND request (same turn, after the tool result) carries the checkpoint request '
              '-- delivered by PostToolUse, before any Stop boundary',
              'checkpoint-request' in texts)
        conn = store.open_project_db(str(workspace), env)
        try:
            pending = conn.execute(
                "SELECT count(*) AS n FROM checkpoint_requests WHERE client='claude'").fetchone()['n']
        finally:
            conn.close()
        check('exactly one checkpoint request was recorded', pending == 1)
        print('Claude Code PostToolUse mid-turn native check passed.')
    finally:
        print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
