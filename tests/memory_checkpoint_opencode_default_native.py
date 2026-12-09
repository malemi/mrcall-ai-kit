"""Native proof, milestone review of M3 finding B3b, that the checkpoint fires on OpenCode at
DEFAULT configuration -- no `MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS` override at all -- once
`modelContextLimit` reads the model's own configured context limit from a source OpenCode 2.5.0
actually gives a plugin.

The original method (`info.model.providerID`/`info.modelID` from `ctx.session.get()`, matched
against `ctx.client.config.providers()`) never worked on the installed binary: neither field
exists on `GET /api/session/:id`, and `ctx.client` itself is undefined on this version's plugin
`ctx` at all. The real source, probed read-only against the fixture provider in an isolated home
(`/tmp/.../scratchpad/oc-model-probe/probe3.py`'s own debug log): the `context` hook's own
`input.model` carries `{id, providerID}` directly, and the top-level `ctx.model.list()` (a real,
present method) returns every configured model with its own `limit.context`.

This test's fixture model is configured with `limit.context: 200000` the same way the opencode
real-model native test already did (OPENCODE_DEFAULT_BUFFER=0.10 -> window 180,000, threshold
90,000); the fixture's own usage answer (95,000 prompt tokens) crosses that threshold with no
override of any kind set.

No text from a real session: every string here is invented for this test.

Run: python3 tests/memory_checkpoint_opencode_default_native.py
"""
import base64
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
from memory import store  # noqa: E402

EVIDENCE_ROOT = Path(os.environ.get(
    'MEMORY_CHECKPOINT_OPENCODE_NATIVE_EVIDENCE_ROOT',
    str(Path.home() / '.local/state/mrcall-ai-kit/memory-probes-20261207/opencode-m3')))
EVIDENCE_ROOT.mkdir(parents=True, exist_ok=True)
OPENCODE_BIN = Path.home() / '.opencode/bin/opencode'


def check(label, condition):
    status = 'ok' if condition else 'FAIL'
    print(f'{status}: {label}')
    if not condition:
        raise SystemExit(f'failed: {label}')


def main():
    if not OPENCODE_BIN.exists():
        print('SKIP: no installed OpenCode binary at ' + str(OPENCODE_BIN))
        return
    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_opencode_default_native-', dir=EVIDENCE_ROOT))
    proj = work / 'proj'
    proj.mkdir()
    subprocess.run(['git', 'init', '-q', str(proj)], check=True)
    subprocess.run(['git', '-C', str(proj), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)

    kit_home = work / 'kit'
    kit_home.mkdir()
    (kit_home / 'recall').symlink_to(ROOT / 'shared/scripts/session_recall.py')

    plugin_dir = proj / '.opencode' / 'plugins'
    plugin_dir.mkdir(parents=True)
    shutil.copyfile(ROOT / 'opencode/plugins/memory.ts', plugin_dir / 'memory.ts')
    shutil.copyfile(ROOT / 'opencode/plugins/memory-delivery.js', plugin_dir / 'memory-delivery.js')
    (proj / 'docs').mkdir()
    (proj / 'docs' / '.doc-profile').write_text('v9\n')

    requests_log = work / 'requests.jsonl'
    reply_holder = {'text': 'ACK fixture reply, nothing delimited yet.'}

    class Provider(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data":[]}')

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            with open(requests_log, 'a') as f:
                f.write(json.dumps(data) + '\n')
            messages = data.get('messages', [])
            system_texts = ' '.join(
                (m.get('content') if isinstance(m.get('content'), str) else '')
                for m in messages if m.get('role') == 'system')
            reply = reply_holder['text']
            if 'checkpoint-request' in system_texts and 'MRCALL-CHECKPOINT' not in reply:
                reply = (
                    'Here is my answer.\n\n===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
                    '- Goal: FIXTURE-GOAL\n- Constraints: FIXTURE-CONSTRAINT\n'
                    '- Decided: FIXTURE-DECISION\n- Rejected: FIXTURE-REJECTION\n'
                    '- State: FIXTURE-STATE\n- Next: FIXTURE-NEXT\n- Ask: FIXTURE-ASK\n'
                    '===MRCALL-CHECKPOINT-END==='
                )
            # Above the 90,000-token default threshold (200,000-limit fixture model, minus the
            # default 10% buffer, halved) but below the 180,000-token window itself.
            usage = {'prompt_tokens': 95000, 'completion_tokens': 10, 'total_tokens': 95010}
            if data.get('stream'):
                chunks = [
                    {'id': 'fx', 'object': 'chat.completion.chunk', 'created': 1, 'model': 'fixture',
                     'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': reply}, 'finish_reason': None}]},
                    {'id': 'fx', 'object': 'chat.completion.chunk', 'created': 1, 'model': 'fixture',
                     'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}], 'usage': usage},
                ]
                body = ''.join('data: ' + json.dumps(c) + '\n\n' for c in chunks).encode() + b'data: [DONE]\n\n'
                ctype = 'text/event-stream'
            else:
                body = json.dumps({'id': 'fx', 'object': 'chat.completion', 'created': 1, 'model': 'fixture',
                                   'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': reply},
                                               'finish_reason': 'stop'}], 'usage': usage}).encode()
                ctype = 'application/json'
            self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    provider = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Provider)
    threading.Thread(target=provider.serve_forever, daemon=True).start()

    config = work / 'config' / 'opencode'
    config.mkdir(parents=True)
    (config / 'opencode.json').write_text(json.dumps({
        '$schema': 'https://opencode.ai/config.json', 'model': 'fixture/fixture', 'small_model': 'fixture/fixture',
        'permission': {'*': 'allow'},
        'provider': {'fixture': {'npm': '@ai-sdk/openai-compatible',
                                  'options': {'baseURL': f'http://127.0.0.1:{provider.server_port}/v1', 'apiKey': 'fixture'},
                                  'models': {'fixture': {'name': 'fixture', 'limit': {'context': 200000, 'output': 1000}}}}},
    }))

    debug_log = work / 'plugin-debug.log'
    env = dict(os.environ, HOME=str(work), XDG_CONFIG_HOME=str(work / 'config'), XDG_DATA_HOME=str(work / 'data'),
               XDG_CACHE_HOME=str(work / 'cache'), XDG_STATE_HOME=str(work / 'state'), MRCALL_KIT_HOME=str(kit_home),
               MRCALL_KIT_MEMORY_HOME=str(work / 'state' / 'mrcall-ai-kit' / 'memory'),
               OPENCODE_DISABLE_MODELS_FETCH='true', OPENCODE_SERVER_PASSWORD='fixture', MRCALL_MEMORY_DEBUG=str(debug_log),
               PWD=str(proj))
    # No `MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS` override anywhere in this env -- the whole
    # point of this test (B3b) is that the resolver must reach `due: True` on its own, from the
    # fixture model's own configured `limit.context`.
    #
    # `MRCALL_KIT_SESSION_MEMORY=off` in this real development shell is the opt-in model
    # router's OWN, unrelated off-switch (B3a); `dict(os.environ, ...)` above inherits it, so it
    # is popped here purely to keep the isolated server from carrying any real-home setting,
    # though `checkpoint.checkpoint_off` (post-B3a) would not have read it either way.
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    for key in list(env):
        if key.endswith('_API_KEY') or key.endswith('_TOKEN'):
            env.pop(key)

    sock = socket.socket(); sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]; sock.close()
    log = open(work / 'native.log', 'w')
    proc = subprocess.Popen([str(OPENCODE_BIN), 'serve', '--hostname', '127.0.0.1', '--port', str(port), '--print-logs'],
                             cwd=proj, env=env, stdout=log, stderr=log)

    def api(path, data=None):
        req = urllib.request.Request(f'http://127.0.0.1:{port}/api/' + path,
                                      data=None if data is None else json.dumps(data).encode(),
                                      headers={'Content-Type': 'application/json',
                                               'Authorization': 'Basic ' + base64.b64encode(b'opencode:fixture').decode()})
        return json.load(urllib.request.urlopen(req, timeout=20))

    def wait_for(predicate, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.2)
        return False

    def project_conn():
        return store.open_project_db(str(proj), env)

    try:
        for _ in range(50):
            try:
                session = api('session', {'location': {'directory': str(proj)}})
                break
            except Exception:
                if proc.poll() is not None:
                    raise RuntimeError('native server exited: ' + str(log.name))
                time.sleep(0.1)
        else:
            raise RuntimeError('native server did not become ready')
        sid = session['data']['id']

        api('session/' + sid + '/prompt', {'text': 'FIRST FIXTURE TURN'})
        time.sleep(2.0)
        api('session/' + sid + '/prompt', {'text': 'SECOND FIXTURE TURN'})

        def saw_checkpoint_request_in_requests_log():
            if not requests_log.exists():
                return False
            for line in requests_log.read_text().splitlines():
                data = json.loads(line)
                for m in data.get('messages', []):
                    text = m.get('content') if isinstance(m.get('content'), str) else ''
                    if m.get('role') == 'system' and 'checkpoint-request' in text:
                        return True
            return False

        check('at DEFAULT configuration (no threshold override) the second request carries '
              'the checkpoint-request system part', wait_for(saw_checkpoint_request_in_requests_log, 15))

        debug_text = debug_log.read_text() if debug_log.exists() else ''
        check('the model-limit error from the old ctx.client.config.providers() method never '
              'reappears', 'modelContextLimit-error' not in debug_text)

        time.sleep(2.0)
        conn = project_conn()
        try:
            rows = [dict(r) for r in conn.execute("SELECT * FROM checkpoints WHERE client='opencode'")]
            pending = [dict(r) for r in conn.execute(
                "SELECT * FROM checkpoint_requests WHERE client='opencode'")]
        finally:
            conn.close()
        check('exactly one checkpoint request was recorded, with the real resolved threshold '
              '(90000, half of the fixture model\'s 200000 limit minus the default 10% buffer)',
              len(pending) == 1 and pending[0]['threshold'] == 90000)
        check('a valid checkpoint, carrying the hand-off, was extracted and recorded', len(rows) == 1
              and 'FIXTURE-GOAL' in rows[0]['text'])

        print('All OpenCode default-configuration checkpoint-request native checks passed.')
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        provider.shutdown()
        log.close()
        print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
