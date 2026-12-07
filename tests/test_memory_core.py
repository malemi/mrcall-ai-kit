"""Core memory tests: origin rule, importer idempotency/rebuild, and the recall CLI.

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

from memory import origin, importer, store, match  # noqa: E402

CLI = ROOT / 'shared/scripts/session_recall.py'


class OriginRuleTests(unittest.TestCase):
    def test_envelope_and_markers_are_kit(self):
        origin_, rule = origin.classify('<mrcall-kit-memory kind="startup">\nx\n</mrcall-kit-memory>',
                                         1.0, None, None, True, False)
        self.assertEqual((origin_, rule), ('kit', 'envelope-or-marker'))
        origin_, _ = origin.classify('AI_KIT_SUPERVISION_EVENT abc\nbody', 1.0, None, None, True, False)
        self.assertEqual(origin_, 'kit')

    def test_client_marks_keep_their_origin(self):
        self.assertEqual(origin.classify('x', 1.0, 'inter_agent', None, True, False)[0], 'inter-agent')
        self.assertEqual(origin.classify('x', 1.0, 'injected', None, True, False)[0], 'client')

    def test_typed_mark_or_prompt_match_is_operator(self):
        self.assertEqual(origin.classify('x', 1.0, 'typed', None, True, False)[0], 'operator')
        self.assertEqual(origin.classify('x', 1.0, None, True, True, False)[0], 'operator')

    def test_complete_history_no_match_is_unknown_even_after_activation(self):
        # Verification 4: a headless prompt (no client mark, no prompt-history entry) is
        # `unknown` on a client with a complete history, regardless of activation.
        self.assertEqual(origin.classify('x', 1.0, None, False, True, True)[0], 'unknown')

    def test_no_complete_history_falls_back_on_activation_time(self):
        self.assertEqual(origin.classify('x', 1.0, None, False, False, True)[0], 'operator')
        self.assertEqual(origin.classify('x', 1.0, None, False, False, False)[0], 'unknown')


class PasteMatchTests(unittest.TestCase):
    def test_placeholder_and_expanded_paste_match(self):
        prompt = 'See this:\n[Pasted text #2 +3 lines]\nthanks'
        message = 'See this:\n\n\n<pasted_content id="abc">\nsome pasted body\nmore\n</pasted_content>\n\nthanks'
        self.assertTrue(match.matches(prompt, message))

    def test_unrelated_text_does_not_match(self):
        self.assertFalse(match.matches('hello there', 'completely different text'))


class ImporterFixtureTests(unittest.TestCase):
    """Fixtures shaped like real records of each class the plan's verification 4 names,
    with invented identifiers, paths and text."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.claude_home = base / 'claude-home'
        (self.claude_home / 'projects/-fixture-project').mkdir(parents=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(base / 'codex-home-unused'),
                        MRCALL_KIT_MEMORY_HOME=str(base / 'memory-store'))
        self.session_path = self.claude_home / 'projects/-fixture-project/fixture-session-0001.jsonl'

    def write_session(self, records):
        with open(self.session_path, 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')

    def base_records(self):
        cwd = str(self.repo)
        return [
            # (class: instruction/environment dump) isMeta record, origin.kind human but marked isMeta.
            {'type': 'user', 'uuid': 'inj-1', 'sessionId': 'fixture-session-0001', 'timestamp': '2026-01-01T00:00:00Z',
             'cwd': cwd, 'isMeta': True, 'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'message': {'role': 'user', 'content': 'FIXTURE-ENVIRONMENT-DUMP: tool definitions follow'}},
            # (class: a genuinely typed operator message)
            {'type': 'user', 'uuid': 'op-1', 'sessionId': 'fixture-session-0001', 'timestamp': '2026-01-01T00:01:00Z',
             'cwd': cwd, 'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
             'message': {'role': 'user', 'content': 'FIXTURE-OPERATOR-MESSAGE-GAMMA-7 please check the widget'}},
            {'type': 'assistant', 'uuid': 'asst-1', 'sessionId': 'fixture-session-0001', 'timestamp': '2026-01-01T00:01:05Z',
             'message': {'role': 'assistant', 'model': 'fixture-model', 'stop_reason': 'end_turn',
                         'content': [{'type': 'text', 'text': 'FIXTURE-ANSWER-DELTA-9 checked, all good'}]}},
            # (class: cross-session message, inter-agent)
            {'type': 'user', 'uuid': 'peer-1', 'sessionId': 'fixture-session-0001', 'timestamp': '2026-01-01T00:02:00Z',
             'cwd': cwd, 'origin': {'kind': 'peer', 'msg_id': 'evt-fixture-1', 'body': 'FIXTURE-PEER-TEXT'},
             'turnOrigin': True, 'turnPosition': {'turnIndex': 1},
             'message': {'role': 'user', 'content': '<cross-session-message from-name="x">FIXTURE-PEER-TEXT</cross-session-message>'}},
            # (class: the kit's own checkpoint-request envelope)
            {'type': 'user', 'uuid': 'kit-1', 'sessionId': 'fixture-session-0001', 'timestamp': '2026-01-01T00:03:00Z',
             'cwd': cwd, 'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 2},
             'message': {'role': 'user', 'content': '<mrcall-kit-memory kind="checkpoint-request">\nreport your hand-off\n</mrcall-kit-memory>'}},
            # (class: headless/sdk prompt -> unknown)
            {'type': 'user', 'uuid': 'sdk-1', 'sessionId': 'fixture-session-0001', 'timestamp': '2026-01-01T00:04:00Z',
             'cwd': cwd, 'entrypoint': 'sdk-cli', 'origin': {'kind': 'human'}, 'promptSource': 'sdk',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 3},
             'message': {'role': 'user', 'content': 'FIXTURE-HEADLESS-PROMPT-ZZ'}},
        ]

    def test_origin_classes_and_search_and_open(self):
        self.write_session(self.base_records())
        stats = importer.import_project(self.repo, env=self.env, clients=['claude'])
        self.assertEqual(stats['claude']['files_scanned'], 1)
        conn = store.open_project_db(self.repo, self.env)
        rows = {row['msg_id']: dict(row) for row in conn.execute('SELECT * FROM messages')}
        self.assertEqual(rows['inj-1']['origin'], 'client')
        self.assertEqual(rows['op-1']['origin'], 'operator')
        self.assertIsNotNone(rows['op-1']['reference'])
        self.assertEqual(rows['peer-1']['origin'], 'inter-agent')
        self.assertEqual(rows['kit-1']['origin'], 'kit')
        self.assertEqual(rows['sdk-1']['origin'], 'unknown')
        self.assertEqual(conn.execute(
            "SELECT final_answer FROM turns WHERE turn_id='op-1'").fetchone()['final_answer'],
            'FIXTURE-ANSWER-DELTA-9 checked, all good')
        conn.close()

        # Re-importing with nothing new opens no session file.
        stats2 = importer.import_project(self.repo, env=self.env, clients=['claude'])
        self.assertEqual(stats2['claude']['files_scanned'], 0)
        self.assertEqual(stats2['claude']['files_skipped'], 1)

    def test_rebuild_after_removing_the_store_matches_digests(self):
        self.write_session(self.base_records())
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        db_path = Path(self.env['MRCALL_KIT_MEMORY_HOME'])
        first = sorted(db_path.rglob('*.sqlite'))
        import shutil
        shutil.rmtree(db_path)
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        second_conn = store.open_project_db(self.repo, self.env)
        rows_after = [dict(row) for row in second_conn.execute(
            'SELECT client, session_id, msg_id, origin, reference FROM messages ORDER BY msg_id')]
        second_conn.close()
        self.assertTrue(len(rows_after) >= 5)
        self.assertEqual(next(r for r in rows_after if r['msg_id'] == 'op-1')['origin'], 'operator')

    def run_cli(self, *args, env):
        result = subprocess.run([sys.executable, str(CLI), *args], cwd=str(self.repo),
                                text=True, capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_cli_search_session_and_empty_open(self):
        self.write_session(self.base_records())
        out = self.run_cli('GAMMA-7', env=self.env)
        self.assertIn('FIXTURE-OPERATOR-MESSAGE-GAMMA-7', out)
        out = self.run_cli('session', env=self.env)
        self.assertIn('FIXTURE-OPERATOR-MESSAGE-GAMMA-7', out)
        out = self.run_cli('open', env=self.env)
        self.assertIn('No open operator messages.', out)


if __name__ == '__main__':
    unittest.main()
