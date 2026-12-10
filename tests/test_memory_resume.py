"""M4 ("First deliverable: continuity into a new session"), shipped ahead of the automatic
continuity text: `/ai-new`/`$ai-new` writes a checkpoint on request; `recall resume [NAME]` (and
the matching `/ai-resume`/`$ai-resume`) finds another session's own hand-off with no session id.
This file covers the session-naming reader path, `store`'s own name/resume accessors, the
`recall resume` CLI, and `register.py`'s read-only Codex hook-trust reading.

Fixtures below are invented (text, identifiers, paths); none come from a real session.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))

from memory import checkpoint, claude_reader, importer, paths, register, store  # noqa: E402
import session_scan  # noqa: E402

CLI = ROOT / 'shared/scripts/session_recall.py'


def _block(goal='fixture goal', constraints='fixture constraint', decided='fixture decision',
          rejected='fixture rejection', state='fixture state', next_='fixture next', ask='fixture ask'):
    return (
        '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
        f'- Goal: {goal}\n- Constraints: {constraints}\n- Decided: {decided}\n'
        f'- Rejected: {rejected}\n- State: {state}\n- Next: {next_}\n- Ask: {ask}\n'
        '===MRCALL-CHECKPOINT-END==='
    )


class SessionScanCustomTitleTests(unittest.TestCase):
    """`session_scan.scan_claude_session`'s own `custom_title` state, and
    `claude_reader.session_name` reading it back -- the reader side of `recall resume NAME`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'fixture-named.jsonl'

    def write(self, records):
        with open(self.path, 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')

    def test_custom_title_record_is_captured(self):
        self.write([
            {'type': 'custom-title', 'customTitle': 'FIXTURE-RENAMED-SESSION', 'sessionId': 'sx'},
            {'type': 'user', 'uuid': 'u1', 'sessionId': 'sx', 'timestamp': '2026-01-01T00:00:00Z',
             'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'message': {'role': 'user', 'content': 'hello'}},
        ])
        _state, _ended, _messages = session_scan.scan_claude_session(self.path, None, memory=True)
        cursor = session_scan.scan_claude_session(self.path, None, memory=True)[0]
        self.assertEqual(cursor['custom_title'], 'FIXTURE-RENAMED-SESSION')
        self.assertEqual(claude_reader.session_name(cursor), 'FIXTURE-RENAMED-SESSION')

    def test_no_rename_leaves_the_name_none(self):
        self.write([
            {'type': 'user', 'uuid': 'u1', 'sessionId': 'sx', 'timestamp': '2026-01-01T00:00:00Z',
             'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'message': {'role': 'user', 'content': 'hello'}},
        ])
        cursor = session_scan.scan_claude_session(self.path, None, memory=True)[0]
        self.assertIsNone(cursor.get('custom_title'))
        self.assertIsNone(claude_reader.session_name(cursor))

    def test_a_later_rename_wins_over_an_earlier_one(self):
        self.write([
            {'type': 'custom-title', 'customTitle': 'FIRST-NAME', 'sessionId': 'sx'},
            {'type': 'custom-title', 'customTitle': 'SECOND-NAME', 'sessionId': 'sx'},
        ])
        cursor = session_scan.scan_claude_session(self.path, None, memory=True)[0]
        self.assertEqual(cursor['custom_title'], 'SECOND-NAME')

    def test_session_name_on_a_non_dict_cursor_is_none(self):
        self.assertIsNone(claude_reader.session_name(None))
        self.assertIsNone(claude_reader.session_name('not-a-dict'))


class ImporterRecordsSessionNameTests(unittest.TestCase):
    """End to end through the real importer: a renamed Claude Code session's own `custom-title`
    reaches `sessions.name`, and `store.find_session_by_name` finds it back."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.claude_home = base / 'claude-home'
        (self.claude_home / 'projects/-fixture-named').mkdir(parents=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(base / 'codex-home-unused'),
                        MRCALL_KIT_MEMORY_HOME=str(base / 'memory-store'))
        self.session_path = self.claude_home / 'projects/-fixture-named/fixture-named-0001.jsonl'

    def write_session(self, records):
        with open(self.session_path, 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')

    def test_renamed_session_is_findable_by_name(self):
        cwd = str(self.repo)
        self.write_session([
            {'type': 'custom-title', 'customTitle': 'FIXTURE-PROJECT-PLAN', 'sessionId': 'fixture-named-0001'},
            {'type': 'agent-name', 'agentName': 'FIXTURE-PROJECT-PLAN', 'sessionId': 'fixture-named-0001'},
            {'type': 'user', 'uuid': 'op-named-1', 'sessionId': 'fixture-named-0001',
             'timestamp': '2026-01-01T00:00:00Z', 'cwd': cwd, 'entrypoint': 'cli',
             'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
             'message': {'role': 'user', 'content': 'FIXTURE-NAMED-REQUEST please proceed'}},
        ])
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        try:
            row = store.find_session_by_name(conn, 'FIXTURE-PROJECT-PLAN')
            self.assertIsNotNone(row)
            self.assertEqual((row['client'], row['session_id']), ('claude', 'fixture-named-0001'))
        finally:
            conn.close()

    def test_an_unknown_name_finds_nothing(self):
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        try:
            self.assertIsNone(store.find_session_by_name(conn, 'NO-SUCH-FIXTURE-NAME'))
        finally:
            conn.close()

    def test_rename_survives_a_rebuild(self):
        cwd = str(self.repo)
        self.write_session([
            {'type': 'custom-title', 'customTitle': 'FIXTURE-REBUILD-NAME', 'sessionId': 'fixture-named-0001'},
            {'type': 'user', 'uuid': 'op-named-2', 'sessionId': 'fixture-named-0001',
             'timestamp': '2026-01-01T00:00:00Z', 'cwd': cwd, 'entrypoint': 'cli',
             'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'message': {'role': 'user', 'content': 'FIXTURE-REBUILD-REQUEST'}},
        ])
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        importer.import_project(self.repo, env=self.env, clients=['claude'], rebuild=True)
        conn = store.open_project_db(self.repo, self.env)
        try:
            row = store.find_session_by_name(conn, 'FIXTURE-REBUILD-NAME')
            self.assertIsNotNone(row)
        finally:
            conn.close()


class SessionsWithCheckpointRowsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = str(Path(self.tmp.name) / 'repo')
        Path(self.root).mkdir()
        self.env = {'MRCALL_KIT_MEMORY_HOME': str(Path(self.tmp.name) / 'memory-store')}
        self.conn = store.open_project_db(self.root, self.env)
        self.addCleanup(self.conn.close)

    def test_newest_first_and_exclusion(self):
        store.upsert_session(self.conn, 'claude', 'older', None, None, None, 1.0, 1.0)
        store.upsert_session(self.conn, 'claude', 'newer', None, None, None, 2.0, 2.0)
        store.upsert_session(self.conn, 'codex', 'excluded-me', None, None, None, 3.0, 3.0)
        store.insert_checkpoint(self.conn, 'claude', 'older', 't1', 1.0, _block(), 100, [])
        store.insert_checkpoint(self.conn, 'claude', 'newer', 't1', 2.0, _block(), 100, [])
        store.insert_checkpoint(self.conn, 'codex', 'excluded-me', 't1', 3.0, _block(), 100, [])
        self.conn.commit()
        result = store.sessions_with_checkpoint_rows(self.conn, {('codex', 'excluded-me')})
        self.assertEqual(result, [('claude', 'newer'), ('claude', 'older')])

    def test_a_session_with_no_checkpoint_row_is_not_a_candidate(self):
        store.upsert_session(self.conn, 'claude', 'no-checkpoint', None, None, None, 1.0, 1.0)
        self.conn.commit()
        self.assertEqual(store.sessions_with_checkpoint_rows(self.conn, set()), [])


class CmdResumeCLITests(unittest.TestCase):
    """`recall resume [NAME]`, end to end through the real CLI entry point -- the second of M4's
    two commands, needing no session id."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.claude_home = base / 'claude-home'
        (self.claude_home / 'projects/-fixture-resume').mkdir(parents=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(base / 'codex-home-unused'),
                        MRCALL_KIT_MEMORY_HOME=str(base / 'memory-store'))
        self.base = base

    def session_path(self, session_id):
        return self.claude_home / f'projects/-fixture-resume/{session_id}.jsonl'

    def write_session(self, session_id, records):
        with open(self.session_path(session_id), 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')

    def run_cli(self, *args, env=None):
        return subprocess.run([sys.executable, str(CLI), *args], cwd=str(self.repo),
                              text=True, capture_output=True, env=env or self.env)

    def _session_with_checkpoint(self, session_id, day, checkpoint_body, trailing_text='after the checkpoint'):
        cwd = str(self.repo)
        self.write_session(session_id, [
            {'type': 'user', 'uuid': f'{session_id}-op-1', 'sessionId': session_id,
             'timestamp': f'{day}T00:00:00Z', 'cwd': cwd, 'entrypoint': 'cli',
             'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
             'message': {'role': 'user', 'content': f'FXRESUME-GOAL-{session_id} start the thing'}},
            {'type': 'assistant', 'uuid': f'{session_id}-asst-1', 'sessionId': session_id,
             'timestamp': f'{day}T00:00:01Z',
             'message': {'role': 'assistant', 'model': 'fixture-model', 'stop_reason': 'end_turn',
                         'content': [{'type': 'text',
                                      'text': 'Before the block.\n\n' + checkpoint_body + '\n\nafter'}]}},
            {'type': 'user', 'uuid': f'{session_id}-op-2', 'sessionId': session_id,
             'timestamp': f'{day}T00:00:02Z', 'cwd': cwd, 'entrypoint': 'cli',
             'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 1},
             'message': {'role': 'user', 'content': f'FXRESUME-AFTER-{session_id} {trailing_text}'}},
            {'type': 'assistant', 'uuid': f'{session_id}-asst-2', 'sessionId': session_id,
             'timestamp': f'{day}T00:00:03Z',
             'message': {'role': 'assistant', 'model': 'fixture-model', 'stop_reason': 'end_turn',
                         'content': [{'type': 'text', 'text': f'FXRESUME-ANSWER-{session_id} closing answer'}]}},
        ])

    def test_no_other_session_says_so_in_one_line(self):
        out = self.run_cli('resume', env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('No other session', out.stdout)

    def test_finds_the_most_recent_other_session_with_a_valid_checkpoint(self):
        self._session_with_checkpoint('fxr-older', '2026-01-01', _block(next_='FXRESUME-OLDER-NEXT'))
        self._session_with_checkpoint('fxr-newer', '2026-01-02', _block(next_='FXRESUME-NEWER-NEXT'))
        out = self.run_cli('resume', env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('fxr-newer', out.stdout)
        self.assertIn('FXRESUME-NEWER-NEXT', out.stdout)
        self.assertIn('FXRESUME-AFTER-fxr-newer', out.stdout)
        self.assertIn('FXRESUME-ANSWER-fxr-newer', out.stdout)
        self.assertNotIn('fxr-older', out.stdout)

    def test_excludes_the_asking_session_by_claude_session_id(self):
        self._session_with_checkpoint('fxr-older', '2026-01-01', _block(next_='FXRESUME-OLDER-NEXT'))
        self._session_with_checkpoint('fxr-newer', '2026-01-02', _block(next_='FXRESUME-NEWER-NEXT'))
        asking_env = dict(self.env, CLAUDE_CODE_SESSION_ID='fxr-newer')
        out = self.run_cli('resume', env=asking_env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('fxr-older', out.stdout)
        self.assertIn('FXRESUME-OLDER-NEXT', out.stdout)

    def test_a_placeholder_only_session_leaves_no_checkpoint_to_resume(self):
        placeholder = ('===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n- Goal: ...\n- Constraints: ...\n'
                       '- Decided: ...\n- Rejected: ...\n- State: ...\n- Next: ...\n- Ask: ...\n'
                       '===MRCALL-CHECKPOINT-END===')
        self._session_with_checkpoint('fxr-quoted', '2026-01-01', placeholder)
        out = self.run_cli('resume', env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('No other session', out.stdout)

    def test_resume_by_name(self):
        self._session_with_checkpoint('fxr-named', '2026-01-01', _block(next_='FXRESUME-NAMED-NEXT'))
        with open(self.session_path('fxr-named'), 'a') as handle:
            handle.write(json.dumps({'type': 'custom-title', 'customTitle': 'FIXTURE-CALL-IT-THIS',
                                     'sessionId': 'fxr-named'}) + '\n')
        out = self.run_cli('resume', 'FIXTURE-CALL-IT-THIS', env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('fxr-named', out.stdout)
        self.assertIn('FXRESUME-NAMED-NEXT', out.stdout)

    def test_resume_by_an_unknown_name_says_so(self):
        self._session_with_checkpoint('fxr-named2', '2026-01-01', _block())
        out = self.run_cli('resume', 'NO-SUCH-NAME', env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('No other session', out.stdout)
        self.assertIn('NO-SUCH-NAME', out.stdout)

    def test_json_output_shape(self):
        self._session_with_checkpoint('fxr-json', '2026-01-01', _block(next_='FXRESUME-JSON-NEXT'))
        out = self.run_cli('--json', 'resume', env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        payload = json.loads(out.stdout)
        self.assertTrue(payload['found'])
        self.assertEqual(payload['client'], 'claude')
        self.assertEqual(payload['session_id'], 'fxr-json')
        self.assertIn('FXRESUME-JSON-NEXT', payload['checkpoint']['text'])
        self.assertTrue(payload['messages_after'])
        self.assertIsNotNone(payload['closing']['operator'])

    def test_a_term_that_is_also_the_resume_subcommand_name_is_a_search_not_a_crash(self):
        # The existing collision rule (docs/memory.md, "Commands"): a bare search term equal to
        # a subcommand name is searched with `recall search WORD`, never misread as that
        # subcommand -- `resume` must behave the same way every other subcommand name already does.
        out = self.run_cli('search', 'resume', env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)


class CodexHookTrustReadingTests(unittest.TestCase):
    """M4 (task item 4, "Fix while there"): `register.py` now reads Codex's own hook-trust
    state from `~/.codex/config.toml`'s `[hooks.state."<hooks file>:<event>:<group>:<index>"]`,
    read-only, never writing it. Composite key format confirmed against a real `config.toml`/
    `hooks.json` pair (not reproduced here; this fixture builds its own invented pair)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.fake_home = self.base / 'fake-home'
        self.fake_home.mkdir()
        self.fake_codex_home = self.base / 'fake-codex-home'
        self.fake_codex_home.mkdir()
        self.fake_kit_home = self.base / 'fake-kit-home'
        self.fake_kit_home.mkdir()
        self._previous_env = {name: os.environ.get(name) for name in ('HOME', 'CODEX_HOME', 'MRCALL_KIT_HOME')}
        os.environ['HOME'] = str(self.fake_home)
        os.environ['CODEX_HOME'] = str(self.fake_codex_home)
        os.environ['MRCALL_KIT_HOME'] = str(self.fake_kit_home)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        for name, value in self._previous_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def _write_config_toml(self, body):
        (self.fake_codex_home / 'config.toml').write_text(body, encoding='utf-8')

    def test_no_config_toml_at_all_reports_every_event_missing(self):
        trust = register.codex_trust(('Stop', 'SessionEnd', 'SessionStart'))
        self.assertEqual(sorted(trust['missing']), ['SessionEnd', 'SessionStart', 'Stop'])
        self.assertEqual(trust['disabled'], [])
        self.assertEqual(trust['entries'], {})

    def test_every_event_trusted_and_enabled_clears_missing(self):
        hooks_path = str(register.codex_hooks_path())
        self._write_config_toml(
            '[hooks.state]\n\n'
            f'[hooks.state."{hooks_path}:stop:0:0"]\n'
            'trusted_hash = "sha256:aaa"\n\n'
            f'[hooks.state."{hooks_path}:session_end:0:0"]\n'
            'trusted_hash = "sha256:bbb"\n\n'
            f'[hooks.state."{hooks_path}:session_start:0:0"]\n'
            'trusted_hash = "sha256:ccc"\n'
        )
        trust = register.codex_trust(('Stop', 'SessionEnd', 'SessionStart'))
        self.assertEqual(trust['missing'], [])
        self.assertEqual(trust['disabled'], [])
        self.assertEqual(trust['entries']['Stop']['trusted_hash'], 'sha256:aaa')
        self.assertTrue(trust['entries']['Stop']['enabled'])

    def test_a_disabled_entry_is_named(self):
        hooks_path = str(register.codex_hooks_path())
        self._write_config_toml(
            f'[hooks.state."{hooks_path}:stop:0:0"]\n'
            'trusted_hash = "sha256:aaa"\n'
            'enabled = false\n'
        )
        trust = register.codex_trust(('Stop',))
        self.assertEqual(trust['disabled'], ['Stop'])
        self.assertFalse(trust['entries']['Stop']['enabled'])

    def test_one_missing_one_present_is_partial(self):
        hooks_path = str(register.codex_hooks_path())
        self._write_config_toml(
            f'[hooks.state."{hooks_path}:stop:0:0"]\n'
            'trusted_hash = "sha256:aaa"\n'
        )
        trust = register.codex_trust(('Stop', 'SessionEnd'))
        self.assertEqual(trust['missing'], ['SessionEnd'])
        self.assertIn('Stop', trust['entries'])

    def test_unreadable_config_toml_is_silent_not_raised(self):
        (self.fake_codex_home / 'config.toml').write_text('not = [valid toml', encoding='utf-8')
        trust = register.codex_trust(('Stop',))
        self.assertEqual(trust['missing'], ['Stop'])

    def test_foreign_table_with_no_hooks_state_is_silent(self):
        self._write_config_toml('[some_other_table]\nkey = "value"\n')
        trust = register.codex_trust(('Stop',))
        self.assertEqual(trust['missing'], ['Stop'])

    def test_state_reports_trust_present_once_every_registered_event_has_an_entry(self):
        (self.fake_kit_home / 'recall').write_text('#!/usr/bin/env python3\n', encoding='utf-8')
        self.assertEqual(register.main(['on', 'codex']), 0)
        hooks_path = str(register.codex_hooks_path())
        body = ''.join(
            f'[hooks.state."{hooks_path}:{snake}:0:0"]\ntrusted_hash = "sha256:x"\n\n'
            for snake in ('stop', 'session_end', 'session_start'))
        self._write_config_toml(body)
        status = register.state()
        self.assertTrue(any('trust present' in item for item in status['codex']['todo']), status['codex']['todo'])
        self.assertFalse(any('trust the kit' in item for item in status['codex']['todo']), status['codex']['todo'])

    def test_state_still_asks_for_trust_when_config_toml_has_no_entries_at_all(self):
        (self.fake_kit_home / 'recall').write_text('#!/usr/bin/env python3\n', encoding='utf-8')
        self.assertEqual(register.main(['on', 'codex']), 0)
        status = register.state()
        self.assertTrue(any('trust the kit' in item for item in status['codex']['todo']), status['codex']['todo'])

    def test_state_names_a_disabled_event(self):
        (self.fake_kit_home / 'recall').write_text('#!/usr/bin/env python3\n', encoding='utf-8')
        self.assertEqual(register.main(['on', 'codex']), 0)
        hooks_path = str(register.codex_hooks_path())
        body = (
            f'[hooks.state."{hooks_path}:stop:0:0"]\ntrusted_hash = "sha256:x"\nenabled = false\n\n'
            f'[hooks.state."{hooks_path}:session_end:0:0"]\ntrusted_hash = "sha256:x"\n\n'
            f'[hooks.state."{hooks_path}:session_start:0:0"]\ntrusted_hash = "sha256:x"\n'
        )
        self._write_config_toml(body)
        status = register.state()
        self.assertTrue(any('Stop' in item and 'disabled' in item for item in status['codex']['todo']),
                        status['codex']['todo'])


if __name__ == '__main__':
    unittest.main()
