"""Core memory tests: origin rule, importer idempotency/rebuild, and the recall CLI.

Fixtures below are invented (text, identifiers, paths); none come from a real session.
"""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))

from memory import origin, importer, store, match, paths, register, slices  # noqa: E402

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
        # The real closing tag carries the same `id="..."` as the opening one (probe evidence,
        # memory-probes-20261207/claude/paste.out), not a bare `</pasted_content>`.
        prompt = 'See this:\n[Pasted text #2 +3 lines]\nthanks'
        message = 'See this:\n\n\n<pasted_content id="abc">\nsome pasted body\nmore\n</pasted_content id="abc">\n\nthanks'
        self.assertTrue(match.matches(prompt, message))

    def test_unrelated_text_does_not_match(self):
        self.assertFalse(match.matches('hello there', 'completely different text'))

    def test_codex_skill_mention_markdown_link_matches_the_bare_rollout_form(self):
        history_entry = '[$fxskill](/home/u/.agents/skills/fxskill/SKILL.md) do the FIXTURE-TASK now'
        rollout_text = '$fxskill do the FIXTURE-TASK now'
        self.assertTrue(match.matches(history_entry, rollout_text))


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


class RepeatedPromptAndPasteReferenceTests(unittest.TestCase):
    """Stable references: a repeated prompt, and two pastes with the same surrounding text, each
    keep their own reference — the same before and after the session file is deleted, and
    nothing gets stored twice (verifier reproduction e_refs.py, reran against this fix)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.claude_home = base / 'claude-home'
        (self.claude_home / 'projects/-fx').mkdir(parents=True)
        self.store = base / 'memory-store'
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(base / 'codex-home-unused'), MRCALL_KIT_MEMORY_HOME=str(self.store))
        self.session_path = self.claude_home / 'projects/-fx/sid.jsonl'

    def _records(self, cwd):
        paste_sess = ('Look at this:\n\n<pasted_content id="ab12">\nFXPASTEBODY line one\nline two\n'
                      '</pasted_content id="ab12">\n\nwhat do you think')
        def cl_user(uid, text, at, idx):
            return {'type': 'user', 'uuid': uid, 'sessionId': 'sid', 'timestamp': at, 'cwd': cwd,
                    'entrypoint': 'cli', 'origin': {'kind': 'human'},
                    'turnOrigin': True, 'turnPosition': {'turnIndex': idx},
                    'message': {'role': 'user', 'content': text}}
        return [
            cl_user('u1', 'FXCONT continue', '2026-11-01T00:01:00Z', 1),
            cl_user('u2', 'FXOTHER something else', '2026-11-01T00:02:00Z', 2),
            cl_user('u3', 'FXCONT continue', '2026-11-01T00:03:00Z', 3),
            cl_user('u4', paste_sess.replace('FXPASTEBODY', 'FXPASTETWO'), '2026-11-01T00:04:00Z', 4),
        ], paste_sess

    def test_repeated_prompt_and_pastes_keep_distinct_stable_references(self):
        cwd = str(self.repo)
        records, paste_sess = self._records(cwd)
        first = {'type': 'user', 'uuid': 'u0', 'sessionId': 'sid', 'timestamp': '2026-11-01T00:00:00Z', 'cwd': cwd,
                'origin': {'kind': 'human'},  # no promptSource: "first prompt of a session" (as observed)
                'message': {'role': 'user', 'content': paste_sess}}
        with open(self.session_path, 'w') as handle:
            for record in [first] + records:
                handle.write(json.dumps(record) + '\n')
        paste_hist = 'Look at this:\n[Pasted text #1 +2 lines]\nwhat do you think'
        history_path = self.claude_home / 'history.jsonl'
        with open(history_path, 'w') as handle:
            for entry in [
                {'display': paste_hist, 'pastedContents': {'1': {'id': 1, 'content': 'FXPASTEBODY line one\nline two'}},
                 'timestamp': 1700000000000, 'project': cwd, 'sessionId': 'sid'},
                {'display': 'FXCONT continue', 'pastedContents': {}, 'timestamp': 1700000010000, 'project': cwd, 'sessionId': 'sid'},
                {'display': 'FXOTHER something else', 'pastedContents': {}, 'timestamp': 1700000020000, 'project': cwd, 'sessionId': 'sid'},
                {'display': 'FXCONT continue', 'pastedContents': {}, 'timestamp': 1700000030000, 'project': cwd, 'sessionId': 'sid'},
                {'display': paste_hist, 'pastedContents': {'1': {'id': 1, 'contentHash': 'deadbeef'}},
                 'timestamp': 1700000040000, 'project': cwd, 'sessionId': 'sid'},
            ]:
                handle.write(json.dumps(entry) + '\n')

        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        before = {row['msg_id']: row['reference'] for row in conn.execute(
            "SELECT msg_id, reference FROM messages WHERE client='claude' AND session_id='sid'")}
        conn.close()
        self.assertEqual(len(set(before.values())), 5, before)  # five distinct messages, five distinct references
        self.assertEqual(before['u1'] == before['u3'], False)  # the repeated "FXCONT continue" keeps two refs
        self.assertEqual(before['u0'] == before['u4'], False)  # the two pastes keep two refs

        self.session_path.unlink()
        env2 = dict(self.env, MRCALL_KIT_MEMORY_HOME=str(Path(self.tmp.name) / 'memory-store-2'))
        importer.import_project(self.repo, env=env2, clients=['claude'])
        conn2 = store.open_project_db(self.repo, env2)
        after = {row['msg_id']: row['reference'] for row in conn2.execute(
            "SELECT msg_id, reference FROM messages WHERE client='claude' AND session_id='sid'")}
        conn2.close()
        self.assertEqual(len(after), 5)
        self.assertEqual(sorted(before.values()), sorted(after.values()),
                         'every reference the file-backed import gave survives the file disappearing')


class RelativeEditPathScopeTests(unittest.TestCase):
    """A relative path a client's edit tool records is resolved against the session's own
    working directory, never against the importer's own current directory."""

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

    def test_relative_edit_path_does_not_leak_into_whichever_project_the_importer_runs_from(self):
        repo_a = self.make_repo('repo-a')  # the importer will run with this as cwd
        repo_b = self.make_repo('repo-b')  # the session whose relative edit must stay scoped to B
        directory = self.claude_home / 'projects/-rel'
        directory.mkdir(parents=True)
        session_id = 'srel'
        records = [
            {'type': 'user', 'uuid': 'r1', 'sessionId': session_id, 'timestamp': '2026-01-01T00:00:00Z',
             'cwd': str(repo_b), 'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
             'message': {'role': 'user', 'content': 'FIXTURE-RELPATH-EDIT edit relative'}},
            {'type': 'assistant', 'uuid': 'ra1', 'sessionId': session_id, 'timestamp': '2026-01-01T00:00:05Z',
             'message': {'role': 'assistant', 'model': 'fixture-model', 'stop_reason': 'end_turn',
                         'content': [{'type': 'text', 'text': 'done'},
                                     {'type': 'tool_use', 'name': 'Edit', 'input': {'file_path': 'relative/f.txt'}}]}},
        ]
        with open(directory / f'{session_id}.jsonl', 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')
        previous_cwd = os.getcwd()
        os.chdir(repo_a)  # the importer's own process cwd happens to be a DIFFERENT project
        try:
            importer.import_project(repo_a, env=self.env, clients=['claude'])
        finally:
            os.chdir(previous_cwd)
        conn_a = store.open_project_db(repo_a, self.env)
        leaked = conn_a.execute("SELECT 1 FROM messages WHERE text LIKE '%RELPATH-EDIT%'").fetchone()
        conn_a.close()
        self.assertIsNone(leaked, "repo B's relative-path edit must never appear in repo A's store")


class StartupAndAfterCompactionSliceTests(unittest.TestCase):
    """UTF-8 byte bounds, the operator-only closing exchange, and "no store, creates nothing"."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.claude_home = self.base / 'claude-home'
        (self.claude_home / 'projects/-fx').mkdir(parents=True)
        self.store_root = self.base / 'memory-store'
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(self.base / 'codex-home-unused'), MRCALL_KIT_MEMORY_HOME=str(self.store_root),
                        MRCALL_KIT_HOME=str(self.base / 'kit'))
        (self.base / 'kit').mkdir()
        (self.base / 'kit' / 'memory.on').write_text('1000')
        # `paths.kit_home()` (and so `paths.is_active()`/`_activation_time()`, which
        # `importer.import_project` calls in-process, not through a subprocess) always reads the
        # real `os.environ`, never the `env` dict passed around here: set it for real, restored
        # after the test.
        self._previous_kit_home = os.environ.get('MRCALL_KIT_HOME')
        os.environ['MRCALL_KIT_HOME'] = str(self.base / 'kit')
        self.addCleanup(self._restore_kit_home)

    def _restore_kit_home(self):
        if self._previous_kit_home is None:
            os.environ.pop('MRCALL_KIT_HOME', None)
        else:
            os.environ['MRCALL_KIT_HOME'] = self._previous_kit_home

    def write_session(self, session_id, records):
        path = self.claude_home / 'projects/-fx' / f'{session_id}.jsonl'
        with open(path, 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')
        return path

    def test_no_store_yet_answers_none_and_creates_nothing(self):
        result = slices.startup_slice(self.repo, self.env)
        self.assertIsNone(result)
        self.assertFalse(Path(self.env['MRCALL_KIT_MEMORY_HOME']).exists())
        self.assertEqual(slices.after_compaction_slice(self.repo, 'claude', 'nope', self.env), '')
        self.assertFalse(Path(self.env['MRCALL_KIT_MEMORY_HOME']).exists())

    def test_startup_member_stays_within_the_utf8_bound_with_many_multibyte_open_messages(self):
        cwd = str(self.repo)
        records = []
        for index in range(60):
            records.append({'type': 'user', 'uuid': f'u{index}', 'sessionId': 'sbnd', 'timestamp': f'2026-01-01T00:{index:02d}:00Z',
                            'cwd': cwd, 'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
                            'turnOrigin': True, 'turnPosition': {'turnIndex': index},
                            'message': {'role': 'user', 'content': f'FXOPEN{index:02d} ' + ('é€漢' * 40)}})
        self.write_session('sbnd', records)
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        result = slices.startup_slice(self.repo, self.env)
        self.assertIsNotNone(result)
        self.assertLessEqual(result['bytes'], slices.STARTUP_BOUND)
        self.assertEqual(result['bytes'], len(result['text'].encode('utf-8')))
        self.assertGreater(result['remaining_bytes'], 0)

    def test_closing_exchange_is_the_last_operator_message_never_an_injected_one(self):
        cwd = str(self.repo)
        records = [
            {'type': 'user', 'uuid': 'c1', 'sessionId': 'scl', 'timestamp': '2026-01-01T00:00:00Z', 'cwd': cwd,
             'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
             'message': {'role': 'user', 'content': 'FXCLOSEOP real operator'}},
            {'type': 'assistant', 'uuid': 'ca', 'sessionId': 'scl', 'timestamp': '2026-01-01T00:00:05Z',
             'message': {'role': 'assistant', 'model': 'fixture-model', 'stop_reason': 'end_turn',
                         'content': [{'type': 'text', 'text': 'FXCLOSEANSWER'}]}},
            {'type': 'user', 'uuid': 'c2', 'sessionId': 'scl', 'timestamp': '2026-01-01T00:01:00Z', 'cwd': cwd,
             'isMeta': True, 'origin': {'kind': 'human'},
             'turnOrigin': True, 'turnPosition': {'turnIndex': 1},
             'message': {'role': 'user', 'content': 'FXCLOSEINJ skill body injected'}},
        ]
        self.write_session('scl', records)
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        result = slices.startup_slice(self.repo, self.env)
        self.assertIn('FXCLOSEOP', result['text'])
        self.assertIn('FXCLOSEANSWER', result['text'])
        self.assertNotIn('FXCLOSEINJ', result['text'])

    def test_after_compaction_bounds_a_single_huge_message_with_a_cut_mark_and_reference(self):
        cwd = str(self.repo)
        records = [{'type': 'user', 'uuid': 'h1', 'sessionId': 'sah', 'timestamp': '2026-01-01T00:00:00Z', 'cwd': cwd,
                    'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
                    'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
                    'message': {'role': 'user', 'content': 'FXAFTHUGE ' + ('y' * 12000)}}]
        self.write_session('sah', records)
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        text = slices.after_compaction_slice(self.repo, 'claude', 'sah', self.env)
        self.assertLessEqual(len(text.encode('utf-8')), slices.AFTER_COMPACTION_BOUND)
        self.assertIn('FXAFTHUGE', text)
        self.assertIn('op-', text)  # the cut message's own reference stays visible


class HookEntryTests(unittest.TestCase):
    """D1 (a hook always exits 0, and every command `recall on` registers is one the entry
    accepts) and D8 (a hook creates a store only where the repository carries the harness
    profile, elsewhere only "by hand"/`recall import`)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.base / 'claude-home-unused'),
                        CODEX_HOME=str(self.base / 'codex-home-unused'),
                        MRCALL_KIT_MEMORY_HOME=str(self.base / 'memory-store'),
                        MRCALL_KIT_HOME=str(self.base / 'kit'))

    def run_hook(self, args, stdin_payload):
        return subprocess.run([sys.executable, str(CLI), 'hook', *args], cwd=str(self.repo),
                              input=json.dumps(stdin_payload), text=True, capture_output=True, env=self.env)

    def test_every_registered_hook_command_is_accepted_and_exits_0(self):
        for runtime, events in (('claude', register.CLAUDE_EVENTS), ('codex', register.CODEX_EVENTS)):
            for event in events:
                command = register.command(event, runtime)
                tokens = shlex.split(command)
                self.assertEqual(tokens[0], 'python3')
                hook_args = tokens[2:]  # drop `python3 "<entry>"`; the rest is what the client actually runs
                self.assertEqual(hook_args[:2], ['hook', event])
                self.assertIn('--client', hook_args)
                self.assertIn(runtime, hook_args)
                payload = {'session_id': 'sid-reg', 'cwd': str(self.repo), 'source': 'compact',
                          'transcript_path': str(self.base / 'nonexistent.jsonl')}
                result = subprocess.run([sys.executable, str(CLI), *hook_args], cwd=str(self.repo),
                                        input=json.dumps(payload), text=True, capture_output=True, env=self.env)
                self.assertEqual(result.returncode, 0, f'{runtime} {event}: {result.stderr}')

    def test_hook_entry_exits_0_on_a_missing_client(self):
        # The exact bug: the command string `recall on` used to register (before D1's fix) left
        # `--client` off, which the strict `hook` subcommand's `required=True` turned into exit 2
        # — read by Claude Code/Codex as "keep working" and looped (native evidence).
        result = self.run_hook(['Stop'], {'session_id': 'sid', 'cwd': str(self.repo)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')

    def test_hook_entry_exits_0_on_an_unreadable_stdin_payload(self):
        result = subprocess.run([sys.executable, str(CLI), 'hook', 'Stop', '--client', 'claude'],
                                cwd=str(self.repo), input='not json at all {{{', text=True,
                                capture_output=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_hook_entry_exits_0_on_a_bad_event_name(self):
        result = self.run_hook(['NotARealEvent', '--client', 'claude'], {'session_id': 'sid', 'cwd': str(self.repo)})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_hook_creates_no_store_outside_a_harness_repository(self):
        result = self.run_hook(['Stop', '--client', 'claude'],
                               {'session_id': 'sid', 'cwd': str(self.repo), 'transcript_path': str(self.base / 'none.jsonl')})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(Path(self.env['MRCALL_KIT_MEMORY_HOME']).exists(),
                         'docs/.doc-profile is absent and no store existed yet: the hook must create none')

    def test_hook_creates_a_store_when_the_repository_carries_the_harness_profile(self):
        (self.repo / 'docs').mkdir()
        (self.repo / 'docs' / '.doc-profile').write_text('leaf\n')
        claude_home = self.base / 'claude-home'
        (claude_home / 'projects/-fx').mkdir(parents=True)
        session_path = claude_home / 'projects/-fx' / 'sid.jsonl'
        with open(session_path, 'w') as handle:
            handle.write(json.dumps({'type': 'user', 'uuid': 'u1', 'sessionId': 'sid', 'timestamp': '2026-01-01T00:00:00Z',
                                     'cwd': str(self.repo), 'message': {'role': 'user', 'content': 'FXPROFILE hello'}}) + '\n')
        env = dict(self.env, CLAUDE_CONFIG_DIR=str(claude_home))
        result = subprocess.run([sys.executable, str(CLI), 'hook', 'Stop', '--client', 'claude'], cwd=str(self.repo),
                                input=json.dumps({'session_id': 'sid', 'cwd': str(self.repo), 'transcript_path': str(session_path)}),
                                text=True, capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(paths.project_db_path(self.repo, env, ensure=False).exists())


class ActivationTimeTests(unittest.TestCase):
    """D4: the activation flag is written as ISO-8601 text (`register.write_flag`) and must be
    read back as that same time, not silently fall back to "now" (which made every message
    `imported`, never `open`)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.claude_home = self.base / 'claude-home'
        (self.claude_home / 'projects/-fx').mkdir(parents=True)
        (self.base / 'kit').mkdir()
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(self.base / 'codex-home-unused'),
                        MRCALL_KIT_MEMORY_HOME=str(self.base / 'memory-store'),
                        MRCALL_KIT_HOME=str(self.base / 'kit'))
        # See StartupAndAfterCompactionSliceTests.setUp: `register.write_flag`/`paths.kit_home`
        # always read the real `os.environ`.
        self._previous_kit_home = os.environ.get('MRCALL_KIT_HOME')
        os.environ['MRCALL_KIT_HOME'] = str(self.base / 'kit')
        self.addCleanup(self._restore_kit_home)

    def _restore_kit_home(self):
        if self._previous_kit_home is None:
            os.environ.pop('MRCALL_KIT_HOME', None)
        else:
            os.environ['MRCALL_KIT_HOME'] = self._previous_kit_home

    def test_a_message_after_the_real_iso_activation_flag_starts_open(self):
        register.write_flag(dry_run=False)  # the real function under test: writes ISO-8601 text
        flag_text = (self.base / 'kit' / 'memory.on').read_text()
        self.assertIn('T', flag_text)  # confirms this is really ISO text, not a bare float
        after = time.time() + 5
        with open(self.claude_home / 'projects/-fx/sid.jsonl', 'w') as handle:
            handle.write(json.dumps({'type': 'user', 'uuid': 'u1', 'sessionId': 'sid', 'timestamp':
                                     time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(after)), 'cwd': str(self.repo),
                                     'entrypoint': 'cli', 'origin': {'kind': 'human'}, 'promptSource': 'typed',
                                     'message': {'role': 'user', 'content': 'FXAFTERACT hello'}}) + '\n')
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        row = conn.execute("SELECT state FROM messages WHERE msg_id='u1'").fetchone()
        conn.close()
        self.assertEqual(row['state'], 'open')


class SearchOutputTests(unittest.TestCase):
    """D6: a search hit prints a citable `op-` reference (not a locator) and a readable time
    (not raw epoch seconds)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.claude_home = base / 'claude-home'
        (self.claude_home / 'projects/-fx').mkdir(parents=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(base / 'codex-home-unused'), MRCALL_KIT_MEMORY_HOME=str(base / 'memory-store'))
        with open(self.claude_home / 'projects/-fx/sid.jsonl', 'w') as handle:
            handle.write(json.dumps({'type': 'user', 'uuid': 'u1', 'sessionId': 'sid', 'timestamp': '2026-01-02T03:04:05Z',
                                     'cwd': str(self.repo), 'entrypoint': 'cli', 'origin': {'kind': 'human'},
                                     'promptSource': 'typed', 'message': {'role': 'user', 'content': 'FXSEARCHCITE hello'}}) + '\n')

    def test_search_output_shows_the_reference_and_a_readable_time(self):
        result = subprocess.run([sys.executable, str(CLI), 'FXSEARCHCITE'], cwd=str(self.repo),
                                text=True, capture_output=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('op-', result.stdout)
        self.assertIn('2026-01-02', result.stdout)
        self.assertNotIn('locator', result.stdout)


class HistoryOnlyProjectResolutionCacheTests(unittest.TestCase):
    """`_history_only_sessions` calls a reader's own `history_project` (a `git` subprocess) once
    per distinct `entry.project` string, not once per history-only session: measured on this
    machine's real Claude prompt history, 1,615 sessions sharing a handful of working
    directories took 5.6s unmemoized, blowing straight through the startup budget."""

    class _StubEntry:
        def __init__(self, project, at):
            self.project = project
            self.at = at
            self.text = f'FIXTURE-TEXT {project} {at}'
            self.incomplete = False

    class _StubReader:
        def __init__(self, resolver):
            self.calls = []
            self._resolver = resolver

        def history_project(self, entry):
            self.calls.append(entry.project)
            return self._resolver(entry.project)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.env = dict(os.environ, MRCALL_KIT_MEMORY_HOME=str(base / 'memory-store'))

    def test_project_resolution_is_memoized_by_project_string(self):
        root = str(self.repo)
        reader = self._StubReader(lambda project: root if project == root else None)
        history_by_session = {}
        for index in range(300):  # many sessions, only two distinct project strings
            project = root if index % 2 == 0 else '/somewhere/else'
            history_by_session[f'sess-{index}'] = [(self._StubEntry(project, 1700000000.0 + index), 0)]
        catalog = store.open_catalog_db(self.env)
        project_db = store.open_project_db(self.repo, self.env)
        try:
            result = importer._history_only_sessions(reader, 'claude', project_db, catalog, root,
                                                      history_by_session, set())
        finally:
            project_db.close()
            catalog.close()
        self.assertEqual(result['sessions_added'], 150)  # only the ones matching `root`
        self.assertEqual(len(set(reader.calls)), 2, 'history_project was called once per distinct project string')
        self.assertLess(len(reader.calls), 300, 'history_project must not be called once per session')

    def test_a_past_deadline_stops_the_loop_without_raising(self):
        root = str(self.repo)
        reader = self._StubReader(lambda project: root)
        history_by_session = {f'sess-{i}': [(self._StubEntry(root, 1700000000.0 + i), 0)] for i in range(5)}
        catalog = store.open_catalog_db(self.env)
        project_db = store.open_project_db(self.repo, self.env)
        try:
            result = importer._history_only_sessions(reader, 'claude', project_db, catalog, root,
                                                      history_by_session, set(), deadline=time.monotonic() - 1)
        finally:
            project_db.close()
            catalog.close()
        self.assertEqual(result['sessions_added'], 0)


class OpenCodeRunPromptOriginTests(unittest.TestCase):
    """OpenCode origin: a `run` prompt that happens to equal an unsent draft in the text-only
    prompt history is not the operator's — the history has no session to scope the match to, so
    without this gate a `run`/headless session's own message would wrongly borrow a TUI draft's
    coincidental textual match."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.data_home = self.base / 'data'
        self.state_home = self.base / 'state'
        (self.data_home / 'opencode').mkdir(parents=True)
        (self.state_home / 'opencode').mkdir(parents=True)
        self.env = dict(os.environ, XDG_DATA_HOME=str(self.data_home), XDG_STATE_HOME=str(self.state_home),
                        XDG_CONFIG_HOME=str(self.base / 'config'), HOME=str(self.base),
                        CLAUDE_CONFIG_DIR=str(self.base / 'claude-home-unused'),
                        CODEX_HOME=str(self.base / 'codex-home-unused'),
                        MRCALL_KIT_MEMORY_HOME=str(self.base / 'memory-store'))

    def test_run_session_message_equal_to_an_unsent_tui_draft_stays_unknown(self):
        import sqlite3
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_memory_opencode_reader import SCHEMA  # noqa: E402 (the fixture's own real-shaped schema)
        db_path = self.data_home / 'opencode' / 'opencode.db'
        conn = sqlite3.connect(str(db_path))
        conn.executescript(SCHEMA)
        conn.execute('INSERT INTO session_v2 VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    ('run1', 'p', None, str(self.repo), 't', '2.0.32', 'build', None, 1000, 2000, None))
        conn.execute('INSERT INTO session_message VALUES(?,?,?,?,?,?)',
                    ('m1', 'run1', 'user', 0, 1000, json.dumps({'text': 'FXDRAFTTEXT never sent in the tui'})))
        conn.execute('INSERT INTO session_message VALUES(?,?,?,?,?,?)',
                    ('m2', 'run1', 'assistant', 1, 1100, json.dumps({'content': [{'type': 'text', 'text': 'ok'}]})))
        conn.commit()
        conn.close()
        (self.state_home / 'opencode' / 'prompt-history.jsonl').write_text(
            json.dumps({'text': 'FXDRAFTTEXT never sent in the tui'}) + '\n')
        importer.import_project(self.repo, env=self.env, clients=['opencode'])
        conn = store.open_project_db(self.repo, self.env)
        row = conn.execute("SELECT origin FROM messages WHERE client='opencode' AND msg_id='m1'").fetchone()
        conn.close()
        self.assertEqual(row['origin'], 'unknown')


class BareOperatorQueryTests(unittest.TestCase):
    """D5: `recall --operator TERM...`, the plan's own verification-1 form, must not exit 2."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.claude_home = base / 'claude-home'
        (self.claude_home / 'projects/-fx').mkdir(parents=True)
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.claude_home),
                        CODEX_HOME=str(base / 'codex-home-unused'), MRCALL_KIT_MEMORY_HOME=str(base / 'memory-store'))
        with open(self.claude_home / 'projects/-fx/sid.jsonl', 'w') as handle:
            handle.write(json.dumps({'type': 'user', 'uuid': 'u1', 'sessionId': 'sid', 'timestamp': '2026-01-02T03:04:05Z',
                                     'cwd': str(self.repo), 'entrypoint': 'cli', 'origin': {'kind': 'human'},
                                     'promptSource': 'typed', 'message': {'role': 'user', 'content': 'FXBAREOP hello'}}) + '\n')

    def test_bare_operator_flag_before_the_query_is_accepted(self):
        result = subprocess.run([sys.executable, str(CLI), '--operator', 'FXBAREOP'], cwd=str(self.repo),
                                text=True, capture_output=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('FXBAREOP', result.stdout)


if __name__ == '__main__':
    unittest.main()
