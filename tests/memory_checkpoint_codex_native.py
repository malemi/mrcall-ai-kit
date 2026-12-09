#!/usr/bin/env python3
"""Native proof of the M3 checkpoint request on Codex's own `Stop` hook, against the real
installed CLI, with a loopback fixture provider (no real model, no real spend) -- the same
technique tests/completion_stop_native.py already uses to drive Codex offline.

Verifies: with the threshold lowered by `MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS`, a turn
whose fixture usage already crosses it gets exactly one `Stop`-hook block; the continuation
turn's own delimited hand-off is recorded as a checkpoint, the request is marked answered, and
the whole exchange exits cleanly.

No text from a real session: every string here is invented for this test.

Run: python3 tests/memory_checkpoint_codex_native.py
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
    'MEMORY_CHECKPOINT_CODEX_NATIVE_EVIDENCE_ROOT',
    str(Path.home() / '.local/state/mrcall-ai-kit/memory-probes-20261207/codex-m3')))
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


def codex_server(directory, input_tokens):
    """Codex's own `token_count` rollout record -- what `codex_reader.py` reads for occupancy --
    IS derived from the Responses API's own `response.completed` event's `response.usage.
    input_tokens` (confirmed native: the session row below shows `last_context_tokens` equal to
    `input_tokens` exactly), but tests/completion_stop_native.py's own `serve()` hardcodes that
    field to zero regardless of what its caller's `responder` returns -- only the output `item`
    is parameterised there. This server is a local copy of the same SSE event cascade with the
    `usage` field actually wired to `input_tokens`, so the resolver has a real crossing to find."""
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
            count = state['count']
            with (directory / 'requests.jsonl').open('a') as handle:
                handle.write(json.dumps({'path': self.path, 'body': request}) + '\n')
            text = 'FIXTURE-FIRST-ACK' if count == 1 else CHECKPOINT_REPLY
            item = {'id': f'msg_{count}', 'type': 'message', 'role': 'assistant', 'status': 'completed',
                    'content': [{'type': 'output_text', 'text': text, 'annotations': []}]}
            response = {'id': f'resp_{count}', 'object': 'response', 'created_at': int(time.time()),
                        'status': 'completed', 'model': 'offline-fixture', 'output': [item],
                        'usage': {'input_tokens': input_tokens, 'output_tokens': 5,
                                  'total_tokens': input_tokens + 5}}
            events = [
                ('response.created', {'response': dict(response, status='in_progress', output=[])}),
                ('response.output_item.added', {'output_index': 0, 'item': dict(item, status='in_progress', content=[])}),
                ('response.content_part.added', {'item_id': item['id'], 'output_index': 0, 'content_index': 0,
                                                 'part': {'type': 'output_text', 'text': '', 'annotations': []}}),
                ('response.output_text.delta', {'item_id': item['id'], 'output_index': 0, 'content_index': 0,
                                               'delta': item['content'][0]['text']}),
                ('response.output_text.done', {'item_id': item['id'], 'output_index': 0, 'content_index': 0,
                                              'text': item['content'][0]['text']}),
                ('response.content_part.done', {'item_id': item['id'], 'output_index': 0, 'content_index': 0,
                                               'part': item['content'][0]}),
                ('response.output_item.done', {'output_index': 0, 'item': item}),
                ('response.completed', {'response': response}),
            ]
            data = ''.join('event: ' + name + '\ndata: ' + json.dumps(dict(type=name, **payload)) + '\n\n'
                           for name, payload in events).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


def main():
    codex_bin = shutil.which('codex')
    if not codex_bin:
        print('SKIP: no installed `codex` binary on PATH')
        return
    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_codex_native-', dir=EVIDENCE_ROOT))
    home = work / 'home'
    workspace = work / 'workspace'
    workspace.mkdir(parents=True)
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
    (workspace / 'docs').mkdir()
    (workspace / 'docs' / '.doc-profile').write_text('v9\n')

    codex_home = home / '.codex'
    codex_home.mkdir(parents=True)
    recall_entry = ROOT / 'shared/scripts/session_recall.py'
    (codex_home / 'hooks.json').write_text(json.dumps({'hooks': {'Stop': [{'hooks': [
        {'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client codex'}]}]}}))

    server, state = codex_server(work, input_tokens=5000)
    (codex_home / 'config.toml').write_text(
        'model = "offline-fixture"\nmodel_provider = "fixture"\napproval_policy = "never"\n'
        '[model_providers.fixture]\nname = "Offline fixture"\n'
        f'base_url = "http://127.0.0.1:{server.server_port}/v1"\nwire_api = "responses"\nrequires_openai_auth = false\n'
        '[features]\napps = false\nmulti_agent = false\nenable_request_compression = false\n')

    memory_home = work / 'memory-store'
    env = dict(os.environ, HOME=str(home), CODEX_HOME=str(codex_home), XDG_CONFIG_HOME=str(home / '.config'),
               MRCALL_KIT_MEMORY_HOME=str(memory_home), MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS='1000',
               # Codex's own checkpoint request is opt-in, off by default, since the lead decided
               # it after five real trials recorded zero compliance (docs/memory.md, "Real-model
               # compliance"); this test still exercises the mechanics deliberately, with the
               # opt-in set, exactly as `recall`'s own documented escape hatch intends.
               MRCALL_KIT_SESSION_MEMORY_CODEX_CHECKPOINT='on')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    for key in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENROUTER_API_KEY'):
        env.pop(key, None)

    # `--ephemeral` ("run without persisting session files to disk") is deliberately left off,
    # unlike tests/completion_stop_native.py's own invocation: this test needs the real rollout
    # on disk, the importer's only source of occupancy and final-answer text.
    argv = [codex_bin, 'exec', '--json', '--skip-git-repo-check', '--sandbox', 'read-only',
            '--dangerously-bypass-hook-trust', '--cd', str(workspace), 'FIXTURE-TASK: reply briefly.']
    started = time.monotonic()
    reason = None
    with (work / 'events.jsonl').open('wb') as stdout, (work / 'stderr.log').open('wb') as stderr:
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
        check('the native `codex exec` process exits 0 (the Stop-block continuation finished, never wedged)',
              code == 0 and reason is None)
        check('exactly two model requests: the first turn, then the one continuation turn the Stop-block asked for',
              state['count'] == 2)

        conn = store.open_project_db(str(workspace), env)
        try:
            checkpoints = [dict(r) for r in conn.execute("SELECT * FROM checkpoints WHERE client='codex'")]
            requests_pending = [dict(r) for r in conn.execute(
                "SELECT * FROM checkpoint_requests WHERE client='codex'")]
            sessions = [dict(r) for r in conn.execute("SELECT * FROM sessions WHERE client='codex'")]
        finally:
            conn.close()
        print('sessions:', sessions)
        check('exactly one checkpoint request was recorded for this crossing', len(requests_pending) == 1)
        check('a valid checkpoint, carrying the hand-off, was extracted and recorded',
              len(checkpoints) == 1 and 'FIXTURE-GOAL' in checkpoints[0]['text'])
        check('the recorded request was marked answered by that checkpoint',
              requests_pending and requests_pending[0]['answered_at'] is not None)
        print('All Codex checkpoint-request native checks passed.')
    finally:
        print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
