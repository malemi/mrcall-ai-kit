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

    def test_import_stats_count_only_records_new_to_the_store(self):
        # Gap F: a re-scan of a file that grew must report only what actually arrived, not the
        # whole file's content again (Codex's reader re-reads a changed file in full; a message,
        # turn or compaction already in the store must not inflate the second run's counters).
        self.write_session(self.base_records())
        stats1 = importer.import_project(self.repo, env=self.env, clients=['claude'])
        messages_after_first = stats1['claude']['messages_added']
        turns_after_first = stats1['claude']['turns_added']
        self.assertGreater(messages_after_first, 0)
        self.assertGreater(turns_after_first, 0)

        cwd = str(self.repo)
        with open(self.session_path, 'a') as handle:
            handle.write(json.dumps({
                'type': 'system', 'subtype': 'compact_boundary', 'sessionId': 'fixture-session-0001',
                'timestamp': '2026-01-01T00:05:00Z',
                'compactMetadata': {'trigger': 'auto', 'preTokens': 1000, 'postTokens': 200},
            }) + '\n')
            handle.write(json.dumps({
                'type': 'user', 'uuid': 'op-2', 'sessionId': 'fixture-session-0001', 'timestamp': '2026-01-01T00:06:00Z',
                'cwd': cwd, 'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
                'turnOrigin': True, 'turnPosition': {'turnIndex': 4},
                'message': {'role': 'user', 'content': 'FIXTURE-OPERATOR-MESSAGE-NEW please check again'},
            }) + '\n')
            handle.write(json.dumps({
                'type': 'assistant', 'uuid': 'asst-2', 'sessionId': 'fixture-session-0001', 'timestamp': '2026-01-01T00:06:05Z',
                'message': {'role': 'assistant', 'model': 'fixture-model', 'stop_reason': 'end_turn',
                            'content': [{'type': 'text', 'text': 'FIXTURE-ANSWER-NEW ok'}]},
            }) + '\n')
        stats2 = importer.import_project(self.repo, env=self.env, clients=['claude'])
        self.assertEqual(stats2['claude']['messages_added'], 1)
        self.assertEqual(stats2['claude']['turns_added'], 1)
        self.assertEqual(stats2['claude']['compactions_added'], 1)

        # A third import, nothing new since the second, adds nothing at all.
        stats3 = importer.import_project(self.repo, env=self.env, clients=['claude'])
        self.assertEqual(stats3['claude']['messages_added'], 0)
        self.assertEqual(stats3['claude']['turns_added'], 0)
        self.assertEqual(stats3['claude']['compactions_added'], 0)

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


class HistoryOnlySessionTests(unittest.TestCase):
    """Gap A: a Claude Code session whose own file is gone, known only through the prompt
    history that survives it; reference stability across the file-exists/file-gone transition;
    a paste placeholder whose body the history lost, marked incomplete."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.other_repo = base / 'other'
        self.other_repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.other_repo)], check=True)
        subprocess.run(['git', '-C', str(self.other_repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.claude_home = base / 'claude-home'
        (self.claude_home / 'projects').mkdir(parents=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(base / 'codex-home-unused'),
                        MRCALL_KIT_MEMORY_HOME=str(base / 'memory-store'))

    def write_history(self, entries):
        path = self.claude_home / 'history.jsonl'
        with open(path, 'a') as handle:
            for entry in entries:
                handle.write(json.dumps(entry) + '\n')

    def test_session_known_only_through_history_is_imported(self):
        self.write_history([
            {'sessionId': 'gone-1', 'project': str(self.repo), 'display': 'FIXTURE-GONE-ONE please check',
             'timestamp': 1700000000000},
            {'sessionId': 'gone-1', 'project': str(self.repo), 'display': 'FIXTURE-GONE-TWO thanks',
             'timestamp': 1700000010000},
            # Belongs to a different project: must not appear in this project's store.
            {'sessionId': 'gone-other-project', 'project': str(self.other_repo), 'display': 'FIXTURE-ELSEWHERE',
             'timestamp': 1700000020000},
        ])
        stats = importer.import_project(self.repo, env=self.env, clients=['claude'])
        self.assertEqual(stats['claude']['sessions_added'], 1)
        self.assertEqual(stats['claude']['messages_added'], 2)
        conn = store.open_project_db(self.repo, self.env)
        rows = {row['text']: dict(row) for row in conn.execute(
            "SELECT * FROM messages WHERE client='claude' AND session_id='gone-1'")}
        self.assertEqual(len(rows), 2)
        for row in rows.values():
            self.assertEqual(row['origin'], 'operator')
            self.assertEqual(row['origin_rule'], 'history-only-session')
            self.assertIsNotNone(row['reference'])
        elsewhere = conn.execute("SELECT 1 FROM messages WHERE session_id='gone-other-project'").fetchone()
        self.assertIsNone(elsewhere)
        conn.close()

        # Re-importing with nothing new creates no duplicate rows.
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        count = conn.execute(
            "SELECT count(*) AS n FROM messages WHERE client='claude' AND session_id='gone-1'").fetchone()['n']
        conn.close()
        self.assertEqual(count, 2)

    def test_reference_survives_the_session_file_disappearing(self):
        # First: the session file exists and a prompt-history entry matches it. Store the
        # reference the file-backed path computes.
        session_path = self.claude_home / 'projects/-fixture-one/vanishing-0001.jsonl'
        session_path.parent.mkdir(parents=True)
        cwd = str(self.repo)
        with open(session_path, 'w') as handle:
            handle.write(json.dumps({
                'type': 'user', 'uuid': 'file-msg-1', 'sessionId': 'vanishing-0001',
                'timestamp': '2026-01-01T00:00:00Z', 'cwd': cwd, 'entrypoint': 'cli',
                'origin': {'kind': 'human'}, 'promptSource': 'typed',
                'message': {'role': 'user', 'content': 'FIXTURE-WILL-VANISH please remember this'},
            }) + '\n')
        self.write_history([
            {'sessionId': 'vanishing-0001', 'project': cwd, 'display': 'FIXTURE-WILL-VANISH please remember this',
             'timestamp': 1700000000000},
        ])
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        before = conn.execute(
            "SELECT reference FROM messages WHERE client='claude' AND session_id='vanishing-0001'").fetchone()['reference']
        conn.close()
        self.assertIsNotNone(before)

        # Now: the session file is gone, only the prompt history survives it, and a second,
        # independent store is built from scratch (it never saw the file at all).
        env2 = dict(self.env, MRCALL_KIT_MEMORY_HOME=str(Path(self.tmp.name) / 'memory-store-2'))
        importer.import_project(self.repo, env=env2, clients=['claude'])
        conn2 = store.open_project_db(self.repo, env2)
        after = conn2.execute(
            "SELECT reference, origin, origin_rule FROM messages WHERE client='claude' AND session_id='vanishing-0001'").fetchone()
        conn2.close()
        self.assertEqual(after['origin'], 'operator')
        self.assertEqual(after['reference'], before)

    def test_lost_paste_body_is_kept_with_the_placeholder_and_marked_incomplete(self):
        self.write_history([
            {'sessionId': 'gone-paste', 'project': str(self.repo),
             'display': 'See this:\n[Pasted text #1 +3 lines]\nthanks', 'timestamp': 1700000000000,
             'pastedContents': {'1': {'id': 1, 'type': 'text', 'content': None}}},
        ])
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        row = conn.execute("SELECT * FROM messages WHERE client='claude' AND session_id='gone-paste'").fetchone()
        conn.close()
        self.assertIn('[Pasted text #1', row['text'])
        self.assertEqual(row['incomplete'], 1)

    def test_a_session_whose_file_still_exists_is_not_touched_by_history_synthesis(self):
        # A discovered session file, even one with a single message, must suppress the
        # history-only path for its own session id ("nothing is stored twice when both sources
        # exist").
        session_path = self.claude_home / 'projects/-fixture-two/present-0001.jsonl'
        session_path.parent.mkdir(parents=True)
        cwd = str(self.repo)
        with open(session_path, 'w') as handle:
            handle.write(json.dumps({
                'type': 'user', 'uuid': 'present-msg-1', 'sessionId': 'present-0001',
                'timestamp': '2026-01-01T00:00:00Z', 'cwd': cwd, 'entrypoint': 'cli',
                'origin': {'kind': 'human'}, 'promptSource': 'typed',
                'message': {'role': 'user', 'content': 'FIXTURE-PRESENT one'},
            }) + '\n')
        self.write_history([
            {'sessionId': 'present-0001', 'project': cwd, 'display': 'FIXTURE-PRESENT one', 'timestamp': 1700000000000},
        ])
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        rows = conn.execute(
            "SELECT msg_id FROM messages WHERE client='claude' AND session_id='present-0001'").fetchall()
        conn.close()
        self.assertEqual([row['msg_id'] for row in rows], ['present-msg-1'])

    def test_session_once_stored_from_its_file_is_not_duplicated_once_the_file_is_gone(self):
        # The realistic transition this gap targets: the file existed, was imported, and has
        # since disappeared (Claude Code's 30-day retention) — on the SAME store, nothing is
        # stored twice for the message the file-backed import already recorded.
        session_path = self.claude_home / 'projects/-fixture-three/fading-0001.jsonl'
        session_path.parent.mkdir(parents=True)
        cwd = str(self.repo)
        with open(session_path, 'w') as handle:
            handle.write(json.dumps({
                'type': 'user', 'uuid': 'fading-msg-1', 'sessionId': 'fading-0001',
                'timestamp': '2026-01-01T00:00:00Z', 'cwd': cwd, 'entrypoint': 'cli',
                'origin': {'kind': 'human'}, 'promptSource': 'typed',
                'message': {'role': 'user', 'content': 'FIXTURE-FADING please remember'},
            }) + '\n')
        self.write_history([
            {'sessionId': 'fading-0001', 'project': cwd, 'display': 'FIXTURE-FADING please remember',
             'timestamp': 1700000000000},
        ])
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        session_path.unlink()
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        rows = conn.execute(
            "SELECT msg_id FROM messages WHERE client='claude' AND session_id='fading-0001'").fetchall()
        conn.close()
        self.assertEqual([row['msg_id'] for row in rows], ['fading-msg-1'])


class ScopeTests(unittest.TestCase):
    """Gap I: `--all-projects`, and project scope across two repositories, a linked worktree and
    a session started in a parent directory."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.claude_home = self.base / 'claude-home'
        (self.claude_home / 'projects').mkdir(parents=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(self.base / 'codex-home-unused'),
                        MRCALL_KIT_MEMORY_HOME=str(self.base / 'memory-store'))

    def make_repo(self, name):
        repo = self.base / name
        repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        return repo

    def write_session(self, project_dir_name, session_id, records):
        directory = self.claude_home / 'projects' / project_dir_name
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f'{session_id}.jsonl'
        with open(path, 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')
        return path

    def typed_message(self, session_id, cwd, uuid, text, at='2026-01-01T00:00:00Z'):
        return {'type': 'user', 'uuid': uuid, 'sessionId': session_id, 'timestamp': at, 'cwd': cwd,
                'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
                'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
                'message': {'role': 'user', 'content': text}}

    def test_two_repositories_stay_separate_and_all_projects_sees_both(self):
        repo_a = self.make_repo('repo-a')
        repo_b = self.make_repo('repo-b')
        self.write_session('repo-a-dir', 'ses-a', [self.typed_message('ses-a', str(repo_a), 'a-1', 'FIXTURE-REPO-A-TOKEN')])
        self.write_session('repo-b-dir', 'ses-b', [self.typed_message('ses-b', str(repo_b), 'b-1', 'FIXTURE-REPO-B-TOKEN')])

        importer.import_project(repo_a, env=self.env, clients=['claude'])
        importer.import_project(repo_b, env=self.env, clients=['claude'])

        conn_a = store.open_project_db(repo_a, self.env)
        self.assertIsNone(conn_a.execute("SELECT 1 FROM messages WHERE text LIKE '%REPO-B%'").fetchone())
        self.assertIsNotNone(conn_a.execute("SELECT 1 FROM messages WHERE text LIKE '%REPO-A%'").fetchone())
        conn_a.close()

        env_all = dict(self.env)
        result = subprocess.run([sys.executable, str(CLI), '--all-projects', 'FIXTURE-REPO'],
                                cwd=str(repo_a), text=True, capture_output=True, env=env_all)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('FIXTURE-REPO-A-TOKEN', result.stdout)
        self.assertIn('FIXTURE-REPO-B-TOKEN', result.stdout)

    def test_linked_worktree_belongs_to_the_main_worktree(self):
        main = self.make_repo('main-repo')
        worktree = self.base / 'main-repo-wt'
        subprocess.run(['git', '-C', str(main), 'worktree', 'add', '-q', '-b', 'wt-branch', str(worktree)], check=True)
        self.write_session('worktree-dir', 'ses-wt', [
            self.typed_message('ses-wt', str(worktree), 'wt-1', 'FIXTURE-WORKTREE-TOKEN')])

        stats = importer.import_project(main, env=self.env, clients=['claude'])
        self.assertEqual(stats['claude']['messages_added'], 1)
        conn = store.open_project_db(main, self.env)
        row = conn.execute("SELECT 1 FROM messages WHERE text LIKE '%WORKTREE-TOKEN%'").fetchone()
        conn.close()
        self.assertIsNotNone(row)

    def test_session_started_in_a_parent_directory_still_reaches_the_child_it_touched(self):
        repo = self.make_repo('child-repo')
        parent = self.base  # not a Git repository itself: a meta-repository-shaped container
        session_id = 'ses-parent'
        touched_file = str(repo / 'touched.py')
        records = [
            self.typed_message(session_id, str(parent), 'parent-1', 'FIXTURE-PARENT-DIR-TURN edit the child'),
            {'type': 'assistant', 'uuid': 'parent-answer-1', 'sessionId': session_id, 'timestamp': '2026-01-01T00:00:05Z',
             'message': {'role': 'assistant', 'model': 'fixture-model', 'stop_reason': 'end_turn',
                         'content': [{'type': 'text', 'text': 'FIXTURE-DONE'},
                                     {'type': 'tool_use', 'name': 'Edit', 'input': {'file_path': touched_file}}]}},
            # Closes the first turn (only a later turn starting does that): irrelevant content.
            {'type': 'user', 'uuid': 'parent-2', 'sessionId': session_id, 'timestamp': '2026-01-01T00:00:06Z',
             'cwd': str(parent), 'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 1},
             'message': {'role': 'user', 'content': 'FIXTURE-PARENT-DIR-FOLLOWUP unrelated'}},
        ]
        self.write_session('parent-dir', session_id, records)

        stats = importer.import_project(repo, env=self.env, clients=['claude'])
        self.assertEqual(stats['claude']['messages_added'], 1)
        conn = store.open_project_db(repo, self.env)
        row = conn.execute("SELECT 1 FROM messages WHERE text LIKE '%PARENT-DIR-TURN%'").fetchone()
        turn = conn.execute("SELECT files_json FROM turns").fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertIn(touched_file, turn['files_json'])


class LedgerConsultationTests(unittest.TestCase):
    """Gap E: a message that looks like a peer/inter-agent one by the client's own mark, but
    carries a `client_id` the supervision ledger already knows, is `kit`, not `inter-agent`
    (design contract origin rule 1)."""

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
        self.session_path = self.claude_home / 'projects/-fixture-project/fixture-session-0002.jsonl'
        self.ledger_path = base / 'ledger.sqlite3'
        self._previous_ledger_env = os.environ.get('MRCALL_SUPERVISION_LEDGER')
        os.environ['MRCALL_SUPERVISION_LEDGER'] = str(self.ledger_path)
        self.addCleanup(self._restore_ledger_env)

    def _restore_ledger_env(self):
        if self._previous_ledger_env is None:
            os.environ.pop('MRCALL_SUPERVISION_LEDGER', None)
        else:
            os.environ['MRCALL_SUPERVISION_LEDGER'] = self._previous_ledger_env

    def record_known_in_ledger(self, client_id, session_id):
        sys.path.insert(0, str(ROOT / 'shared/supervision'))
        import ledger as ledger_module  # noqa
        account = ledger_module.Ledger(self.ledger_path)
        account.record(client_id, session_id, 'notice', str(self.repo))
        account.close()

    def write_session(self, records):
        with open(self.session_path, 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')

    def test_peer_shaped_message_known_to_the_ledger_is_kit(self):
        cwd = str(self.repo)
        self.record_known_in_ledger('evt-fixture-known-1', 'fixture-session-0002')
        self.write_session([
            {'type': 'user', 'uuid': 'peer-known-1', 'sessionId': 'fixture-session-0002', 'timestamp': '2026-01-01T00:00:00Z',
             'cwd': cwd, 'origin': {'kind': 'peer', 'msg_id': 'evt-fixture-known-1', 'body': 'FIXTURE-SUPERVISOR-NOTICE'},
             'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
             'message': {'role': 'user', 'content': '<cross-session-message from-name="x">FIXTURE-SUPERVISOR-NOTICE</cross-session-message>'}},
        ])
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        row = conn.execute("SELECT origin FROM messages WHERE msg_id='peer-known-1'").fetchone()
        conn.close()
        self.assertEqual(row['origin'], 'kit')

    def test_peer_shaped_message_unknown_to_the_ledger_stays_inter_agent(self):
        cwd = str(self.repo)
        self.write_session([
            {'type': 'user', 'uuid': 'peer-unknown-1', 'sessionId': 'fixture-session-0002', 'timestamp': '2026-01-01T00:00:00Z',
             'cwd': cwd, 'origin': {'kind': 'peer', 'msg_id': 'evt-fixture-unknown-1', 'body': 'FIXTURE-PEER-NOTICE'},
             'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
             'message': {'role': 'user', 'content': '<cross-session-message from-name="x">FIXTURE-PEER-NOTICE</cross-session-message>'}},
        ])
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        row = conn.execute("SELECT origin FROM messages WHERE msg_id='peer-unknown-1'").fetchone()
        conn.close()
        self.assertEqual(row['origin'], 'inter-agent')


if __name__ == '__main__':
    unittest.main()
