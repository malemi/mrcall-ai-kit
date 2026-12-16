import http.client
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
DASH_DIR = ROOT / 'shared/dashboard'
BOARD_DIR = ROOT / 'shared/board'
SUP_DIR = ROOT / 'shared/supervision'

for p in (DASH_DIR,):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import data as dash_data  # noqa: E402
import server as dash_server  # noqa: E402
import ui as dash_ui  # noqa: E402

_board_spec = importlib.util.spec_from_file_location('dash_test_board_store', BOARD_DIR / 'store.py')
_board_mod = importlib.util.module_from_spec(_board_spec)
_board_spec.loader.exec_module(_board_mod)

SUP_SID = '11111111-1111-4111-8111-111111111111'
TGT_SID = '22222222-2222-4222-8222-222222222222'
NON_ROOT_SID = '33333333-3333-4333-8333-333333333333'

VALID_HANDOFF = (
    '## Hand-off\n'
    '- Goal: Ship verified M3 dashboard.\n'
    '- Constraints: Localhost only and strict mode=ro GETs.\n'
    '- Decided: Stdlib ThreadingHTTPServer with HttpOnly SameSite=Strict cookie.\n'
    '- Rejected: Storing tokens on disk or using innerHTML.\n'
    '- State: M3 regression fixes verified.\n'
    '- Next: Proceed to M4 installer and live trials.\n'
    '- Ask: none\n'
)
INVALID_HANDOFF = (
    '## Hand-off\n'
    '- Goal: ...\n'
    '- Constraints: TBD\n'
    '- Decided: -\n'
    '- Rejected: ...\n'
    '- State: \n'
    '- Next: ...\n'
    '- Ask: ...\n'
)


class FakeTransport:
    def __init__(self, runtime, sessions):
        self.runtime = runtime
        self.sessions = sessions
        self.timeout = 10

    def metadata(self, session_id):
        if session_id not in self.sessions:
            raise RuntimeError(f'{self.runtime}: missing {session_id}')
        return self.sessions[session_id]['meta']

    def observe(self, session_id, cursor=None, workers_since=None):
        return dict(self.sessions[session_id]['obs'])


def _raw_http(port, method, path, *, host=None, headers=None, body=None):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    hdrs = {}
    if headers:
        hdrs.update(headers)
    if body is not None and not isinstance(body, (bytes, bytearray)):
        body = body.encode('utf-8')
    conn.putrequest(method, path, skip_host=True)
    conn.putheader('Host', host if host is not None else f'127.0.0.1:{port}')
    if body is not None:
        hdrs.setdefault('Content-Length', str(len(body)))
    for k, v in hdrs.items():
        conn.putheader(k, v)
    conn.endheaders()
    if body is not None:
        conn.send(body)
    resp = conn.getresponse()
    raw = resp.read().decode('utf-8')
    resp_headers = resp.getheaders()
    status = resp.status
    conn.close()
    return status, resp_headers, raw


class DashboardSecurityAndServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / 'home'
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.xdg_state = self.home / '.local/state'
        self._old_env = os.environ.copy()
        os.environ['HOME'] = str(self.home)
        os.environ['XDG_STATE_HOME'] = str(self.xdg_state)
        for key in ('MRCALL_KIT_BOARD_HOME', 'MRCALL_KIT_MEMORY_HOME', 'MRCALL_KIT_DASHBOARD_HOME', 'MRCALL_SUPERVISION_LEDGER'):
            os.environ.pop(key, None)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def _start_threaded_server(self, *, board_home=None, supervision_state_dirs=None, transport_for=None):
        srv = dash_server.create_server(
            port=0,
            auth_token='test-secret-token-256bit-value',
            board_home=board_home,
            supervision_state_dirs=supervision_state_dirs,
            transport_for=transport_for,
            env=os.environ.copy(),
        )
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv

    def test_ui_has_strict_dom_apis_and_no_inline_scripts(self):
        lower_js = dash_ui.APP_JS.lower()
        for forbidden in ('innerhtml', 'outerhtml', 'insertadjacenthtml', 'document.write', 'eval(', 'new function'):
            self.assertNotIn(forbidden, lower_js)
        self.assertEqual(dash_ui.INDEX_HTML.lower().count('<script'), 1)
        self.assertIn('<script src="/app.js" defer></script>', dash_ui.INDEX_HTML)
        self.assertNotIn('innerhtml', dash_ui.INDEX_HTML.lower())
        self.assertIn('preview-btn', dash_ui.INDEX_HTML)
        self.assertIn('active_claims', dash_ui.APP_JS)

    def test_get_routes_and_status_are_strictly_read_only_on_empty_state(self):
        srv = self._start_threaded_server()
        port = srv.actual_port
        self.assertEqual(srv.server_address[0], '127.0.0.1')
        self.assertFalse((self.xdg_state / 'mrcall-ai-kit').exists())

        st = dash_server.status_dashboard(env=os.environ)
        self.assertFalse(st['running'])
        self.assertFalse((self.xdg_state / 'mrcall-ai-kit').exists())

        headers = {'Authorization': f'Bearer {srv.state.auth_token}'}
        for path in ('/', '/app.js', '/api/session', '/api/overview', '/api/recall', '/api/board', '/api/supervision'):
            status, _, body = _raw_http(port, 'GET', path, headers=headers)
            self.assertEqual(status, 200, (path, body))
        self.assertFalse((self.xdg_state / 'mrcall-ai-kit').exists())

    def test_security_headers_host_origin_query_token_csrf_and_auth(self):
        srv = self._start_threaded_server()
        port = srv.actual_port
        token = srv.state.auth_token

        # 400 on ?token= / ?TOKEN= / ?access_token= / ?auth_token= even before auth
        for bad_path in ('/?token=abc', '/api/overview?TOKEN=' + token, '/api/session?access_token=1', '/api/board?auth_token=1'):
            st, hdrs, body = _raw_http(port, 'GET', bad_path)
            self.assertEqual(st, 400, body)
            hdict = {k.lower(): v for k, v in hdrs}
            self.assertIn("script-src 'self'", hdict['content-security-policy'])
            self.assertEqual(hdict['x-content-type-options'], 'nosniff')
            self.assertEqual(hdict['referrer-policy'], 'no-referrer')
            self.assertEqual(hdict['cache-control'], 'no-store')

        # 403 on non-loopback or mismatched Host header
        for bad_host in ('evil.example:8080', f'0.0.0.0:{port}', f'127.0.0.1:{port + 1}', '127.0.0.1'):
            st, _, _ = _raw_http(port, 'GET', '/api/session', host=bad_host)
            self.assertEqual(st, 403, bad_host)

        # localhost:<port> host allowed
        st, _, _ = _raw_http(port, 'GET', '/api/session', host=f'localhost:{port}')
        self.assertEqual(st, 200)

        # 401 on unauthenticated protected endpoints & wrong Bearer (even with malformed JSON POST body!)
        st, _, _ = _raw_http(port, 'GET', '/api/overview')
        self.assertEqual(st, 401)
        st, _, _ = _raw_http(port, 'POST', '/api/board/post', headers={'Content-Type': 'application/json'}, body='{not valid json')
        self.assertEqual(st, 401)
        st, _, _ = _raw_http(port, 'GET', '/api/overview', headers={'Authorization': 'Bearer wrong'})
        self.assertEqual(st, 401)

        # 403 on cross-site Origin or Sec-Fetch-Site on POST
        st, _, _ = _raw_http(
            port, 'POST', '/login',
            headers={'Content-Type': 'application/json', 'Origin': 'http://evil.com'},
            body=json.dumps({'token': token}),
        )
        self.assertEqual(st, 403)
        st, _, _ = _raw_http(
            port, 'POST', '/login',
            headers={'Content-Type': 'application/json', 'Sec-Fetch-Site': 'cross-site'},
            body=json.dumps({'token': token}),
        )
        self.assertEqual(st, 403)

        # 401 on bad token at /login
        st, _, _ = _raw_http(
            port, 'POST', '/login',
            headers={'Content-Type': 'application/json', 'Origin': f'http://127.0.0.1:{port}', 'Sec-Fetch-Site': 'same-origin'},
            body=json.dumps({'token': 'wrong'}),
        )
        self.assertEqual(st, 401)

        # Valid login -> pa2s_dash HttpOnly; SameSite=Strict; Path=/ cookie + csrf_token
        st, hdrs, body = _raw_http(
            port, 'POST', '/login',
            headers={'Content-Type': 'application/json', 'Origin': f'http://127.0.0.1:{port}', 'Sec-Fetch-Site': 'same-origin'},
            body=json.dumps({'token': token}),
        )
        self.assertEqual(st, 200, body)
        csrf = json.loads(body)['csrf_token']
        set_cookies = [v for k, v in hdrs if k.lower() == 'set-cookie']
        self.assertEqual(len(set_cookies), 1)
        self.assertTrue(set_cookies[0].startswith('pa2s_dash='))
        self.assertIn('HttpOnly', set_cookies[0])
        self.assertIn('SameSite=Strict', set_cookies[0])
        self.assertIn('Path=/', set_cookies[0])
        cookie_pair = set_cookies[0].split(';', 1)[0]

        # Authenticated GET with cookie
        st, _, body = _raw_http(port, 'GET', '/api/overview', headers={'Cookie': cookie_pair})
        self.assertEqual(st, 200, body)
        ov = json.loads(body)['result']
        self.assertIn('agy and muse currently lack recall session readers on main', ov['client_coverage']['note'])
        self.assertIn('same-UID', ov['trust_boundary'])

        # Cookie POST without or wrong X-PA2S-CSRF -> 403
        st, _, _ = _raw_http(
            port, 'POST', '/api/board/post',
            headers={'Cookie': cookie_pair, 'Content-Type': 'application/json'},
            body=json.dumps({'project_root': self.tmp.name, 'kind': 'message', 'body': 'missing csrf'}),
        )
        self.assertEqual(st, 403)
        st, _, _ = _raw_http(
            port, 'POST', '/api/board/post',
            headers={'Cookie': cookie_pair, 'X-PA2S-CSRF': 'wrong', 'Content-Type': 'application/json'},
            body=json.dumps({'project_root': self.tmp.name, 'kind': 'message', 'body': 'wrong csrf'}),
        )
        self.assertEqual(st, 403)

        # Logout clears cookie session -> 401 afterwards
        st, _, _ = _raw_http(
            port, 'POST', '/logout',
            headers={'Cookie': cookie_pair, 'X-PA2S-CSRF': csrf, 'Content-Type': 'application/json'},
            body='{}',
        )
        self.assertEqual(st, 200)
        st, _, _ = _raw_http(port, 'GET', '/api/overview', headers={'Cookie': cookie_pair})
        self.assertEqual(st, 401)

    def test_daemon_cli_flags_symlinks_hardlinks_and_no_pycache(self):
        for cache_dir in (ROOT / 'shared/dashboard/__pycache__', ROOT / 'shared/scripts/__pycache__'):
            if cache_dir.exists():
                shutil.rmtree(cache_dir)

        entry = ROOT / 'shared/scripts/dashboard.py'
        env = os.environ.copy()
        env.pop('PYTHONDONTWRITEBYTECODE', None)
        dash_home = self.xdg_state / 'mrcall-ai-kit/dashboard'
        board_home = Path(self.tmp.name) / 'custom-board'

        # Non-127.0.0.1 --host strictly refused cleanly
        bad_host_run = subprocess.run(
            [str(entry), 'start', '--host', '0.0.0.0', '--dashboard-home', str(dash_home), '--json'],
            capture_output=True, text=True, env=env, timeout=10,
        )
        self.assertEqual(bad_host_run.returncode, 1)
        self.assertIn('127.0.0.1', bad_host_run.stdout)

        # Symlink --dashboard-home strictly refused
        real_target = Path(self.tmp.name) / 'real-dash'
        real_target.mkdir(mode=0o700)
        sym_dash = Path(self.tmp.name) / 'sym-dash'
        sym_dash.symlink_to(real_target)
        sym_status = subprocess.run(
            [str(entry), 'status', '--dashboard-home', str(sym_dash), '--json'],
            capture_output=True, text=True, env=env, timeout=10,
        )
        self.assertEqual(sym_status.returncode, 1)
        self.assertIn('symlink', sym_status.stdout.lower())

        # Symlink MRCALL_KIT_BOARD_HOME refused without dereferencing
        sym_board = Path(self.tmp.name) / 'sym-board'
        sym_board.symlink_to(real_target)
        with self.assertRaisesRegex(dash_data.DashboardError, 'symlink'):
            dash_data.read_board(board_home=sym_board, env=env)

        # Subcommand-ordered flags --host 127.0.0.1 --port 0 --board-home --daemonize --json work and emit zero __pycache__
        start_run = subprocess.run(
            [str(entry), 'start', '--host', '127.0.0.1', '--port', '0', '--dashboard-home', str(dash_home),
             '--board-home', str(board_home), '--daemonize', '--json'],
            capture_output=True, text=True, env=env, timeout=15,
        )
        self.assertEqual(start_run.returncode, 0, start_run.stdout + start_run.stderr)
        info = json.loads(start_run.stdout)
        pid, port, token = info['pid'], info['port'], info['token']
        self.addCleanup(lambda: subprocess.run([str(entry), '--dashboard-home', str(dash_home), 'stop'], env=env))

        self.assertFalse((ROOT / 'shared/dashboard/__pycache__').exists())
        self.assertFalse((ROOT / 'shared/scripts/__pycache__').exists())

        srv_json = dash_home / 'server.json'
        self.assertEqual(stat.S_IMODE(dash_home.lstat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(srv_json.lstat().st_mode), 0o600)
        self.assertNotIn(token, srv_json.read_text())
        self.assertNotIn(token, Path(f'/proc/{pid}/cmdline').read_bytes().decode('utf-8', errors='replace'))
        self.assertNotIn(token, Path(f'/proc/{pid}/environ').read_bytes().decode('utf-8', errors='replace'))

        # Posting via server uses forwarded --board-home
        st, _, bresp = _raw_http(
            port, 'POST', '/api/board/post',
            headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
            body=json.dumps({'project_root': self.tmp.name, 'kind': 'message', 'body': 'forwarded board home works'}),
        )
        self.assertEqual(st, 200, bresp)
        self.assertTrue((board_home / 'board.sqlite3').is_file())

        # Hardlinked server.json (nlink > 1) rejected on status
        hl = dash_home / 'hardlink.json'
        os.link(srv_json, hl)
        hl_status = subprocess.run([str(entry), '--dashboard-home', str(dash_home), '--json', 'status'], capture_output=True, text=True, env=env)
        self.assertEqual(hl_status.returncode, 1)
        self.assertIn('links', hl_status.stdout.lower())
        hl.unlink()

        stop_run = subprocess.run([str(entry), '--dashboard-home', str(dash_home), '--json', 'stop'], capture_output=True, text=True, env=env)
        self.assertEqual(stop_run.returncode, 0, stop_run.stdout + stop_run.stderr)
        self.assertTrue(json.loads(stop_run.stdout)['stopped'])
        self.assertFalse(srv_json.exists())

        # Stale server.json with wrong start_ticks cleaned safely
        srv_json.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        srv_json.write_text(json.dumps({'pid': os.getpid(), 'start_ticks': 999999999, 'host': '127.0.0.1', 'port': 12345}))
        srv_json.chmod(0o600)
        stale_stop = subprocess.run([str(entry), '--dashboard-home', str(dash_home), '--json', 'stop'], capture_output=True, text=True, env=env)
        self.assertEqual(stale_stop.returncode, 0)
        self.assertTrue(json.loads(stale_stop.stdout)['stale_cleaned'])
        self.assertFalse(srv_json.exists())

    def test_recall_checkpoint_validity_worktree_filter_and_currency_worker_spend(self):
        # Create real git repo + linked worktree to test project canonicalization across recall, board, supervision
        main_repo = Path(self.tmp.name) / 'repo-main'
        wt_repo = Path(self.tmp.name) / 'repo-wt'
        main_repo.mkdir()
        subprocess.run(['git', '-C', str(main_repo), 'init'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(main_repo), 'config', 'user.email', 'test@example.com'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(main_repo), 'config', 'user.name', 'Test'], check=True, capture_output=True)
        (main_repo / 'README.md').write_text('hi\n')
        subprocess.run(['git', '-C', str(main_repo), 'add', 'README.md'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(main_repo), 'commit', '-m', 'init'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(main_repo), 'worktree', 'add', '-b', 'wt-branch', str(wt_repo)], check=True, capture_output=True)

        # Populate recall with BOTH an older valid checkpoint (t=10) and a newer invalid/placeholder checkpoint (t=20)
        mem_proj_dir = self.xdg_state / 'mrcall-ai-kit/memory/projects'
        mem_proj_dir.mkdir(parents=True, exist_ok=True)
        mem_db_path = mem_proj_dir / 'proj-abc.sqlite'
        with sqlite3.connect(mem_db_path) as mconn:
            mconn.executescript(
                f"""
                CREATE TABLE sessions(client TEXT NOT NULL, session_id TEXT NOT NULL, working_dir TEXT, front_end TEXT, model TEXT, first_at REAL, last_at REAL, name TEXT, PRIMARY KEY(client, session_id));
                CREATE TABLE checkpoints(client TEXT NOT NULL, session_id TEXT NOT NULL, at REAL, text TEXT, state TEXT, turn_id TEXT NOT NULL, UNIQUE(client, session_id, turn_id));
                INSERT INTO sessions VALUES('claude', '{SUP_SID}', '{main_repo}', 'cli', 'opus', 10.0, 20.0, 'lead-session');
                """
            )
            mconn.execute("INSERT INTO checkpoints VALUES(?,?,?,?,?,?)", ('claude', SUP_SID, 10.0, VALID_HANDOFF, 'received', 't1'))
            mconn.execute("INSERT INTO checkpoints VALUES(?,?,?,?,?,?)", ('claude', SUP_SID, 20.0, INVALID_HANDOFF, 'received', 't2'))
        with sqlite3.connect(self.xdg_state / 'mrcall-ai-kit/memory/catalog.sqlite') as cconn:
            cconn.executescript(f"CREATE TABLE projects(root TEXT PRIMARY KEY, db_path TEXT NOT NULL, activated_at REAL); INSERT INTO projects VALUES('{main_repo}', '{mem_db_path}', 10.0);")

        # Verify shared StoreError identity inside _load_supervision_package
        mods = dash_data._load_supervision_package(os.environ)
        self.assertIs(mods['store'].StoreError, mods['cron'].StoreError)
        self.assertIs(mods['store'].StoreError, mods['observe'].StoreError)
        self.assertIs(mods['store'].StoreError, mods['scheduler'].StoreError)

        # Fake transports & launcher tests
        zero_obs = {
            'status': 'idle', 'flags': [], 'can_accept_input': True, 'queue': [],
            'turns': [], 'messages': [], 'usage': {'total': 100, 'input': 80, 'cached_input': 0, 'output': 20},
            'workers': [], 'cursor': {'n': 1}, 'unknown': [],
        }
        tr_claude = FakeTransport('claude', {
            SUP_SID: {'meta': {'id': SUP_SID, 'canAcceptDirectInput': True, 'parentThreadId': None}, 'obs': zero_obs},
            NON_ROOT_SID: {'meta': {'id': NON_ROOT_SID, 'canAcceptDirectInput': True, 'parentThreadId': SUP_SID}, 'obs': zero_obs},
        })
        tr_codex = FakeTransport('codex', {
            TGT_SID: {'meta': {'id': TGT_SID, 'canAcceptDirectInput': True, 'parentThreadId': None}, 'obs': zero_obs},
        })
        sup_dir = self.xdg_state / 'mrcall-ai-kit/custom-sup'
        srv = self._start_threaded_server(
            supervision_state_dirs=[str(sup_dir)],
            transport_for=lambda rt: {'claude': tr_claude, 'codex': tr_codex}[rt],
        )
        port = srv.actual_port
        headers = {'Authorization': f'Bearer {srv.state.auth_token}', 'Content-Type': 'application/json'}

        # Verify non-root refusal, preview, cron rollback, live launch, park-reply, board post/reply/lift, and unreadable DB resilience
        with mock.patch('subprocess.Popen', side_effect=AssertionError('must never spawn client binaries')):
            st, _, bad_resp = _raw_http(port, 'POST', '/api/supervision/launch', headers=headers, body=json.dumps({
                'state_dir': str(sup_dir),
                'mandate_text': 'Finish feature X within 50000 tokens.',
                'binding': {'id': 'b1', 'supervisor': {'runtime': 'claude', 'session_id': NON_ROOT_SID}, 'targets': [{'runtime': 'codex', 'session_id': TGT_SID}]},
                'task': {'id': 't-bad', 'mode': 'completion', 'target_ids': [TGT_SID], 'instruction': 'Finish', 'scope': 'Repo', 'acceptance': [{'text': 'Done', 'owner': TGT_SID}], 'limits': {'spend': {'unit': 'tokens', 'target': 40000, 'ceiling': 50000}}},
            }))
            self.assertEqual(st, 400, bad_resp)

            # Preview (dry_run) succeeds and creates ZERO supervision state files
            st, _, prev_resp = _raw_http(port, 'POST', '/api/supervision/preview', headers=headers, body=json.dumps({
                'state_dir': str(sup_dir),
                'mandate_text': 'Finish feature X within 50000 tokens.',
                'binding': {'id': 'b1', 'supervisor': {'runtime': 'claude', 'session_id': SUP_SID}, 'targets': [{'runtime': 'codex', 'session_id': TGT_SID}]},
                'task': {'id': 't-live', 'mode': 'completion', 'target_ids': [TGT_SID], 'instruction': 'Finish feature X.', 'scope': 'Repo', 'board_project': str(wt_repo), 'acceptance': [{'text': 'Done', 'owner': TGT_SID}], 'limits': {'spend': {'unit': 'tokens', 'target': 40000, 'ceiling': 50000}}},
            }))
            self.assertEqual(st, 200, prev_resp)
            prev_res = json.loads(prev_resp)['result']
            self.assertTrue(prev_res['dry_run'])
            self.assertIn('THE SUPERVISOR', prev_res['authority'])
            self.assertFalse((sup_dir / 'state.sqlite3').exists())

            # Failed cron activation refuses cleanly with 400 and leaves NO partial binding/mandate or state DB
            with mock.patch('shutil.which', return_value=None):
                st, _, cron_err = _raw_http(port, 'POST', '/api/supervision/launch', headers=headers, body=json.dumps({
                    'state_dir': str(sup_dir),
                    'activate_cron': True,
                    'mandate_text': 'Finish feature X within 50000 tokens.',
                    'binding': {'id': 'b1', 'supervisor': {'runtime': 'claude', 'session_id': SUP_SID}, 'targets': [{'runtime': 'codex', 'session_id': TGT_SID}]},
                    'task': {'id': 't-live', 'mode': 'completion', 'target_ids': [TGT_SID], 'instruction': 'Finish feature X.', 'scope': 'Repo', 'board_project': str(wt_repo), 'acceptance': [{'text': 'Done', 'owner': TGT_SID}], 'limits': {'spend': {'unit': 'tokens', 'target': 40000, 'ceiling': 50000}}},
                }))
            self.assertEqual(st, 400, cron_err)
            self.assertIn('Claude executable unavailable', cron_err)
            self.assertFalse((sup_dir / 'state.sqlite3').exists())

            # Launch live cross-runtime supervision
            st, _, ok_resp = _raw_http(port, 'POST', '/api/supervision/launch', headers=headers, body=json.dumps({
                'state_dir': str(sup_dir),
                'mandate_text': 'Finish feature X within 50000 tokens.',
                'binding': {'id': 'b1', 'supervisor': {'runtime': 'claude', 'session_id': SUP_SID}, 'targets': [{'runtime': 'codex', 'session_id': TGT_SID}]},
                'task': {'id': 't-live', 'mode': 'completion', 'target_ids': [TGT_SID], 'instruction': 'Finish feature X.', 'scope': 'Repo', 'board_project': str(wt_repo), 'acceptance': [{'text': 'Done', 'owner': TGT_SID}], 'limits': {'spend': {'unit': 'tokens', 'target': 40000, 'ceiling': 50000}}},
            }))
            self.assertEqual(st, 200, ok_resp)

        # Park the task and verify GET /api/overview + park-reply + board question/veto/reply/lift
        sup_store = mods['store'].Store(sup_dir)
        try:
            task = sup_store.task('t-live')
            with sup_store.transaction():
                park_id = sup_store._park_insert(task, {
                    'reason': 'operator-input',
                    'request': {'questions': [{'matter': 'Proceed?', 'options': ['Yes', 'Stop'], 'recommendation': 'Yes'}], 'completed': 'Paused', 'cites': []},
                }, None, 'supervisor')
                sup_store.conn.execute("UPDATE parks SET status='parked',question_id=? WHERE id=?", ('dashboard:' + park_id, park_id))
        finally:
            sup_store.close()

        # Verify read_recall skips INVALID_HANDOFF (t=20) and returns VALID_HANDOFF (t=10), AND ?project=<wt_repo> matches across recall/board/supervision!
        st, _, qresp = _raw_http(port, 'POST', '/api/board/post', headers=headers, body=json.dumps({'project_root': str(wt_repo), 'kind': 'question', 'body': 'Need choice'}))
        self.assertEqual(st, 200, qresp)
        qid = json.loads(qresp)['result']['id']
        st, _, vresp = _raw_http(port, 'POST', '/api/board/post', headers=headers, body=json.dumps({'project_root': str(wt_repo), 'kind': 'veto', 'scope_key': 'deploy', 'body': 'Hold deploy'}))
        self.assertEqual(st, 200, vresp)
        vid = json.loads(vresp)['result']['id']

        st, _, hresp = _raw_http(port, 'POST', '/api/board/post', headers=headers, body=json.dumps({
            'project_root': str(wt_repo), 'kind': 'handoff', 'scope_key': 'auth',
            'ref_id': 'op-handoff-1', 'target_runtime': 'codex', 'body': 'Handoff to Codex reviewer',
        }))
        self.assertEqual(st, 200, hresp)
        hres = json.loads(hresp)['result']
        self.assertEqual(hres['kind'], 'handoff')
        self.assertEqual(hres['ref_id'], 'op-handoff-1')
        self.assertEqual(hres['attribution_source'], 'dashboard')

        st, _, ov_wt_raw = _raw_http(port, 'GET', f'/api/overview?project={wt_repo}', headers={'Authorization': f'Bearer {srv.state.auth_token}'})
        self.assertEqual(st, 200, ov_wt_raw)
        ov_wt = json.loads(ov_wt_raw)['result']
        self.assertEqual(len(ov_wt['recall']['projects']), 1)
        self.assertEqual(ov_wt['recall']['projects'][0]['sessions'][0]['latest_handoff']['text'], VALID_HANDOFF)
        self.assertEqual(len(ov_wt['board']['open_questions']), 1)
        self.assertEqual(len(ov_wt['board']['active_vetoes']), 1)
        self.assertEqual(len(ov_wt['supervision']['open_parks']), 1)

        board_total_before = ov_wt['board']['total_entries']
        st, _, preply = _raw_http(port, 'POST', '/api/supervision/park-reply', headers=headers, body=json.dumps({
            'state_dir': str(sup_dir), 'task_id': 't-live', 'park_id': park_id, 'body': 'Yes, continue now.',
        }))
        self.assertEqual(st, 200, preply)
        self.assertEqual(json.loads(preply)['result']['status'], 'active')

        st, _, _ = _raw_http(port, 'POST', '/api/board/reply', headers=headers, body=json.dumps({'ref_id': qid, 'body': 'Use staging'}))
        self.assertEqual(st, 200)
        st, _, _ = _raw_http(port, 'POST', '/api/board/lift', headers=headers, body=json.dumps({'ref_id': vid, 'reason': 'Tests green'}))
        self.assertEqual(st, 200)

        st, _, ov2_raw = _raw_http(port, 'GET', f'/api/overview?project={wt_repo}', headers={'Authorization': f'Bearer {srv.state.auth_token}'})
        ov2 = json.loads(ov2_raw)['result']
        self.assertEqual(ov2['board']['total_entries'], board_total_before + 2)
        self.assertEqual(len(ov2['board']['active_vetoes']), 0)
        self.assertEqual(len(ov2['board']['open_questions']), 0)
        self.assertEqual(len(ov2['supervision']['open_parks']), 0)

        # Verify _ro_task_spend matches Store.spend() for workers + currency pricing
        cur_sup_sid = '44444444-4444-4444-8444-444444444444'
        cur_tgt_sid = '55555555-5555-4555-8555-555555555555'
        cur_dir = Path(self.tmp.name) / 'cur-sup'
        cur_store = mods['store'].Store(cur_dir)
        try:
            cur_store.bind({'id': 'cx', 'runtime': 'codex', 'session_id': cur_sup_sid, 'target_ids': [cur_tgt_sid]})
            op = cur_store.record_dashboard_mandate_message('Budget 10 dollars.')
            w_id = 'worker-1'
            cur_task = cur_store.create_task({
                'id': 'cur-1', 'supervisor_id': 'cx', 'mode': 'completion', 'target_ids': [cur_tgt_sid],
                'operator_channel': {'kind': 'dashboard'}, 'operator_session_id': 'dashboard',
                'instruction': 'Compute cur', 'scope': 'Repo',
                'acceptance': [{'text': 'Done', 'owner': cur_tgt_sid}],
                'statements': [op['ref']],
                'limits': {'spend': {'unit': 'currency', 'target': 5.0, 'ceiling': 10.0, 'cites': [op['ref']],
                                     'prices': {'input': 2.0, 'cached_input': 0.5, 'output': 6.0}}},
            }, baseline={
                cur_sup_sid: {'total': 0, 'input': 0, 'cached_input': 0, 'output': 0},
                cur_tgt_sid: {'total': 0, 'input': 0, 'cached_input': 0, 'output': 0},
                w_id: {'total': 0, 'input': 0, 'cached_input': 0, 'output': 0},
            })
            with cur_store.transaction():
                cur_store.conn.execute('INSERT OR REPLACE INTO sessions VALUES(?,?,?,?,?,?)', (
                    cur_sup_sid, 'codex', json.dumps({'usage': {'total': 1000000, 'input': 800000, 'cached_input': 200000, 'output': 200000}, 'unknown': []}), None, 10.0, None
                ))
                cur_store.conn.execute('INSERT OR REPLACE INTO sessions VALUES(?,?,?,?,?,?)', (
                    cur_tgt_sid, 'codex', json.dumps({'usage': {'total': 500000, 'input': 400000, 'cached_input': 0, 'output': 100000},
                                                      'workers': {w_id: {'usage': {'total': 500000, 'input': 500000, 'cached_input': 0, 'output': 0}}},
                                                      'unknown': []}), None, 10.0, None
                ))
            expected_spend = cur_store.spend(cur_task)
        finally:
            cur_store.close()
        ro_sup = dash_data._read_supervision_root(cur_dir)
        ro_spend = ro_sup['tasks'][0]['spend']
        self.assertEqual(ro_spend['unit'], 'currency')
        self.assertAlmostEqual(ro_spend['lower_bound'], expected_spend['lower_bound'], places=6)
        self.assertEqual(ro_spend['tokens'], expected_spend['tokens'])

        # Unreadable/corrupt catalog or supervision DB degrades gracefully without crashing GET
        bad_sup = Path(self.tmp.name) / 'bad-sup'
        bad_sup.mkdir(mode=0o700)
        (bad_sup / 'state.sqlite3').write_text('not sqlite')
        bad_res = dash_data._read_supervision_root(bad_sup)
        self.assertIn('error', bad_res)

    def test_v9161_hardening_ro_wal_standalone_preview_launch_lock_and_ui(self):
        # 1. Closed WAL recall + board DBs (with # in path) produce zero -wal/-shm side files on GET
        special_board = Path(self.tmp.name) / 'board#ro?test'
        with _board_mod.BoardStore(special_board) as bstore:
            bstore.veto(str(self.tmp.name), 'codex', TGT_SID, 'Check WAL ro')
        for s in ('-wal', '-shm'):
            self.assertFalse((special_board / f'board.sqlite3{s}').exists())

        mem_proj_dir = self.xdg_state / 'mrcall-ai-kit/memory/projects'
        mem_proj_dir.mkdir(parents=True, exist_ok=True)
        wal_mem_db = mem_proj_dir / 'wal-proj.sqlite'
        with sqlite3.connect(wal_mem_db) as mconn:
            mconn.execute('PRAGMA journal_mode=WAL')
            mconn.executescript(
                f"CREATE TABLE sessions(client TEXT, session_id TEXT, working_dir TEXT, front_end TEXT, model TEXT, first_at REAL, last_at REAL, name TEXT); "
                f"INSERT INTO sessions VALUES('claude', '{SUP_SID}', '/tmp/p', 'cli', 'opus', 1.0, 2.0, 's');"
            )
            mconn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        for s in ('-wal', '-shm'):
            Path(str(wal_mem_db) + s).unlink(missing_ok=True)

        # Also test standalone dashboard (no board_app) still serves overview HTTP 200
        srv = self._start_threaded_server(board_home=special_board)
        port = srv.actual_port
        headers = {'Authorization': f'Bearer {srv.state.auth_token}', 'Content-Type': 'application/json'}
        with mock.patch.object(dash_data, '_load_board_store', return_value=None):
            st, _, ov_raw = _raw_http(port, 'GET', '/api/overview', headers={'Authorization': f'Bearer {srv.state.auth_token}'})
            self.assertEqual(st, 200, ov_raw)
            ov = json.loads(ov_raw)['result']
            self.assertEqual(len(ov['board']['active_vetoes']), 1)
        for s in ('-wal', '-shm'):
            self.assertFalse((special_board / f'board.sqlite3{s}').exists())
            self.assertFalse(Path(str(wal_mem_db) + s).exists())

        # Corrupt board DB degrades overview cleanly (still HTTP 200 with board.error)
        bad_board = Path(self.tmp.name) / 'bad-board'
        bad_board.mkdir(mode=0o700)
        (bad_board / 'board.sqlite3').write_text('not-sqlite')
        (bad_board / 'board.sqlite3').chmod(0o600)
        srv_bad = self._start_threaded_server(board_home=bad_board)
        st, _, bad_ov_raw = _raw_http(srv_bad.actual_port, 'GET', '/api/overview', headers={'Authorization': f'Bearer {srv_bad.state.auth_token}'})
        self.assertEqual(st, 200, bad_ov_raw)
        self.assertIn('error', json.loads(bad_ov_raw)['result']['board'])

        # 2. Non-ASCII auth token returns clean 401 (no TypeError / RemoteDisconnected)
        st, _, na_login = _raw_http(port, 'POST', '/login', headers={'Content-Type': 'application/json'}, body=json.dumps({'token': 'tok-é-α'}))
        self.assertEqual(st, 401, na_login)
        st, _, na_bearer = _raw_http(port, 'GET', '/api/overview', headers={'Authorization': 'Bearer tok-é'})
        self.assertEqual(st, 401, na_bearer)

        # 3. POST /api/board/post with kind='veto' and scope_key=None defaults to 'project'
        st, _, vpost = _raw_http(port, 'POST', '/api/board/post', headers=headers, body=json.dumps({
            'project_root': str(self.tmp.name), 'kind': 'veto', 'scope_key': None, 'body': 'Default scope veto',
        }))
        self.assertEqual(st, 200, vpost)
        self.assertEqual(json.loads(vpost)['result']['scope_key'], 'project')

        # 4. Preview creates ZERO ledger/supervision files, rejects interval_seconds=0, and launch returns persisted mandate ref
        zero_obs = {
            'status': 'idle', 'flags': [], 'can_accept_input': True, 'queue': [],
            'turns': [], 'messages': [], 'usage': {'total': 50, 'input': 40, 'cached_input': 0, 'output': 10},
            'workers': [], 'cursor': {'n': 1}, 'unknown': [],
        }
        tr_claude = FakeTransport('claude', {SUP_SID: {'meta': {'id': SUP_SID, 'canAcceptDirectInput': True, 'parentThreadId': None}, 'obs': zero_obs}})
        tr_codex = FakeTransport('codex', {TGT_SID: {'meta': {'id': TGT_SID, 'canAcceptDirectInput': True, 'parentThreadId': None}, 'obs': zero_obs}})
        sup_dir = self.xdg_state / 'mrcall-ai-kit/sup-clean'
        srv2 = self._start_threaded_server(
            board_home=special_board,
            supervision_state_dirs=[str(sup_dir)],
            transport_for=lambda rt: {'claude': tr_claude, 'codex': tr_codex}[rt],
        )
        h2 = {'Authorization': f'Bearer {srv2.state.auth_token}', 'Content-Type': 'application/json'}
        base_req = {
            'state_dir': str(sup_dir),
            'mandate_text': 'Ship cleanly within 50000 tokens.',
            'binding': {'id': 'b-clean', 'supervisor': {'runtime': 'claude', 'session_id': SUP_SID}, 'targets': [{'runtime': 'codex', 'session_id': TGT_SID}]},
            'task': {'id': 't-clean', 'mode': 'completion', 'target_ids': [TGT_SID], 'instruction': 'Ship', 'scope': 'Repo',
                     'acceptance': [{'text': 'Done', 'owner': TGT_SID}],
                     'limits': {'spend': {'unit': 'tokens', 'target': 40000, 'ceiling': 50000}}},
        }
        st, _, p_ok = _raw_http(srv2.actual_port, 'POST', '/api/supervision/preview', headers=h2, body=json.dumps(base_req))
        self.assertEqual(st, 200, p_ok)
        self.assertFalse((self.xdg_state / 'mrcall-ai-kit/ledger/ledger.sqlite3').exists())
        self.assertFalse((sup_dir / 'state.sqlite3').exists())

        # interval_seconds=0 rejected in preview
        bad_iv = json.loads(json.dumps(base_req))
        bad_iv['task']['interval_seconds'] = 0
        st, _, p_bad_iv = _raw_http(srv2.actual_port, 'POST', '/api/supervision/preview', headers=h2, body=json.dumps(bad_iv))
        self.assertEqual(st, 400, p_bad_iv)

        # activate_cron: "false" string rejected with 400; codex_path in HTTP body rejected with 400
        bad_bool = dict(base_req, activate_cron='false')
        st, _, p_str_false = _raw_http(srv2.actual_port, 'POST', '/api/supervision/launch', headers=h2, body=json.dumps(bad_bool))
        self.assertEqual(st, 400, p_str_false)
        bad_path = dict(base_req, codex_path='/tmp/evil')
        st, _, p_evil_path = _raw_http(srv2.actual_port, 'POST', '/api/supervision/launch', headers=h2, body=json.dumps(bad_path))
        self.assertEqual(st, 400, p_evil_path)

        # Real launch returns persisted mandate['ref'] inside authority text
        st, _, l_ok = _raw_http(srv2.actual_port, 'POST', '/api/supervision/launch', headers=h2, body=json.dumps(base_req))
        self.assertEqual(st, 200, l_ok)
        l_res = json.loads(l_ok)['result']
        self.assertIn(l_res['mandate']['ref'], l_res['authority'])

        # 5. UI renders full park request & options safely via textContent and gates reply on 'parked'
        self.assertIn('park.request', dash_ui.APP_JS)
        self.assertIn("park.status === 'parked'", dash_ui.APP_JS)
        self.assertIn('q.recommendation', dash_ui.APP_JS)
        self.assertIn('launch-binding-id', dash_ui.INDEX_HTML)

        # 6. stop_dashboard never unlinks a replaced server.json
        dash_home = Path(self.tmp.name) / 'dash-race'
        dash_home.mkdir(mode=0o700)
        srv_json = dash_home / 'server.json'
        srv_json.write_text(json.dumps({'pid': 99999999, 'start_ticks': 1, 'host': '127.0.0.1', 'port': 12345}))
        srv_json.chmod(0o600)
        res_stop = dash_server.stop_dashboard(dash_home=dash_home)
        self.assertTrue(res_stop['stale_cleaned'])
        self.assertFalse(srv_json.exists())

        # 7. Missing top-level websockets raises ModuleNotFoundError in find_spec; launch_supervision still checks runtime venv cleanly
        sup_missing_ws = Path(self.tmp.name) / 'sup-missing-ws'
        sup_missing_ws.mkdir(mode=0o700)
        with mock.patch('importlib.util.find_spec', side_effect=ModuleNotFoundError("No module named 'websockets'")):
            with self.assertRaisesRegex(dash_data.DashboardError, 'websockets==16.1 missing'):
                dash_data.launch_supervision(
                    {
                        'state_dir': str(sup_missing_ws),
                        'binding': base_req['binding'],
                        'task': base_req['task'],
                        'mandate_text': 'Ship cleanly within 50000 tokens.',
                        'dry_run': True,
                    },
                    env={'XDG_STATE_HOME': str(self.xdg_state)},
                )


if __name__ == '__main__':
    unittest.main()
