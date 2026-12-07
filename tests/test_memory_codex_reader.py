"""Deterministic tests for shared/memory/codex_reader.py: multi-segment session stitching (gap
C) and structured file-change attribution (gap D), against invented fixture rollouts.

No text from a real session appears here; every id, path and command below is invented.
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

from memory import codex_reader, importer, store  # noqa: E402


def _record(kind, payload, at='2026-01-01T00:00:0{}Z'):
    return {'type': kind, 'timestamp': at, 'payload': payload}


class CodexSegmentStitchingTests(unittest.TestCase):
    """Gap C: a resumed Codex session can span `rollout-<ts>-<id>.jsonl` and
    `rollout-<ts>-<id>_<segment>.jsonl`, chained through `history_base`; one session, no record
    stored twice, under the first segment's own id."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
        self.codex_home = base / 'codex-home'
        self.day_dir = self.codex_home / 'sessions/2026/01/01'
        self.day_dir.mkdir(parents=True)
        self.env = dict(os.environ, CODEX_HOME=str(self.codex_home),
                        CLAUDE_CONFIG_DIR=str(base / 'claude-home-unused'),
                        MRCALL_KIT_MEMORY_HOME=str(base / 'memory-store'))

    def write_rollout(self, name, records):
        path = self.day_dir / name
        with open(path, 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')
        return path

    def first_segment_records(self, root_id, cwd):
        return [
            _record('session_meta', {'id': root_id, 'session_id': root_id, 'cwd': cwd,
                                      'source': 'vscode', 'originator': 'codex-tui'}, at='2026-01-01T00:00:00Z'),
            _record('response_item', {'type': 'message', 'role': 'user', 'id': 'seg1-msg-1',
                                       'content': [{'type': 'input_text', 'text': 'FIXTURE-SEGMENT-ONE first question'}],
                                       'content_item_kinds': ['user.text']}, at='2026-01-01T00:00:01Z'),
            _record('response_item', {'type': 'message', 'role': 'assistant', 'id': 'seg1-answer-1',
                                       'content': [{'type': 'output_text', 'text': 'FIXTURE-SEGMENT-ONE-ANSWER'}]},
                   at='2026-01-01T00:00:02Z'),
        ]

    def second_segment_records(self, root_id, segment_id, cwd):
        # Real evidence (not the probe's own wording): every segment's `id`/`session_id` stays
        # the *root*'s, constant across the whole chain; only `history_base.thread_id` (naming
        # the segment immediately before this one, irrelevant to session identity) varies.
        return [
            _record('session_meta', {'id': root_id, 'session_id': root_id, 'cwd': cwd,
                                      'source': 'vscode', 'originator': 'codex-tui',
                                      'history_base': {'thread_id': root_id, 'end_ordinal_exclusive': 3,
                                                       'end_byte_offset': 999}}, at='2026-01-02T00:00:00Z'),
            _record('response_item', {'type': 'message', 'role': 'user', 'id': 'seg2-msg-1',
                                       'content': [{'type': 'input_text', 'text': 'FIXTURE-SEGMENT-TWO second question'}],
                                       'content_item_kinds': ['user.text']}, at='2026-01-02T00:00:01Z'),
            _record('response_item', {'type': 'message', 'role': 'assistant', 'id': 'seg2-answer-1',
                                       'content': [{'type': 'output_text', 'text': 'FIXTURE-SEGMENT-TWO-ANSWER'}]},
                   at='2026-01-02T00:00:02Z'),
        ]

    def test_two_segments_resolve_to_one_session_under_the_first_segment_id(self):
        root_id, segment_id = '01afixtureroot0000000000000000000a', '01afixturesegmnt00000000000000000b'
        cwd = str(self.repo)
        self.write_rollout(f'rollout-2026-01-01T00-00-00-{root_id}.jsonl', self.first_segment_records(root_id, cwd))
        self.write_rollout(f'rollout-2026-01-02T00-00-00-{root_id}_{segment_id}.jsonl',
                          self.second_segment_records(root_id, segment_id, cwd))

        entries = list(codex_reader.discover_session_files(self.env))
        self.assertEqual(len(entries), 2)
        self.assertEqual({entry.session_id for entry in entries}, {root_id})

        stats = importer.import_project(self.repo, env=self.env, clients=['codex'])
        self.assertEqual(stats['codex']['files_scanned'], 2)
        conn = store.open_project_db(self.repo, self.env)
        rows = conn.execute("SELECT msg_id, text FROM messages WHERE client='codex' ORDER BY at").fetchall()
        sessions = conn.execute("SELECT session_id FROM sessions WHERE client='codex'").fetchall()
        conn.close()
        self.assertEqual([row['session_id'] for row in sessions], [root_id])
        self.assertEqual([row['msg_id'] for row in rows], ['seg1-msg-1', 'seg2-msg-1'])

        # Re-importing, in any order of file discovery, never stores a record twice.
        importer.import_project(self.repo, env=self.env, clients=['codex'])
        conn = store.open_project_db(self.repo, self.env)
        count = conn.execute("SELECT count(*) AS n FROM messages WHERE client='codex'").fetchone()['n']
        conn.close()
        self.assertEqual(count, 2)

    def test_segment_discovered_before_its_predecessor_still_resolves_correctly(self):
        # The day-directory sort visits the segment's own later date first only if the
        # predecessor is in a *later*-sorting directory; exercise the reverse-order case
        # directly by writing the segment into an earlier day directory than its predecessor.
        root_id, segment_id = '01afixturerootB000000000000000000a', '01afixturesegmntB00000000000000000b'
        cwd = str(self.repo)
        early_dir = self.codex_home / 'sessions/2025/12/31'
        early_dir.mkdir(parents=True)
        with open(early_dir / f'rollout-2025-12-31T00-00-00-{root_id}_{segment_id}.jsonl', 'w') as handle:
            for record in self.second_segment_records(root_id, segment_id, cwd):
                handle.write(json.dumps(record) + '\n')
        self.write_rollout(f'rollout-2026-01-01T00-00-00-{root_id}.jsonl', self.first_segment_records(root_id, cwd))

        entries = list(codex_reader.discover_session_files(self.env))
        self.assertEqual({entry.session_id for entry in entries}, {root_id})


class CodexFileChangeTests(unittest.TestCase):
    """Gap D: a Codex turn's changed files come from the structured `FileChange` item a
    `item_completed` event carries, not from shell-command text."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / 'repo'
        self.repo.mkdir()
        self.day_dir = base / 'codex-home/sessions/2026/01/01'
        self.day_dir.mkdir(parents=True)

    def test_filechange_item_names_the_turn_files(self):
        session_id = '01afixturefilechange0000000000000a'
        cwd = str(self.repo)
        records = [
            _record('session_meta', {'id': session_id, 'session_id': session_id, 'cwd': cwd,
                                      'source': 'vscode', 'originator': 'codex-tui'}, at='2026-01-01T00:00:00Z'),
            _record('response_item', {'type': 'message', 'role': 'user', 'id': 'fc-msg-1',
                                       'content': [{'type': 'input_text', 'text': 'FIXTURE-EDIT please fix the widget'}],
                                       'content_item_kinds': ['user.text']}, at='2026-01-01T00:00:01Z'),
            _record('event_msg', {'type': 'item_completed', 'item': {
                'id': 'item-1', 'type': 'FileChange', 'status': 'completed', 'stdout': '', 'stderr': '',
                'changes': {'/repo/widget.py': {'type': 'update', 'content': 'diff'},
                           '/repo/widget_test.py': {'type': 'add', 'content': 'diff2'}}}},
                   at='2026-01-01T00:00:02Z'),
            _record('response_item', {'type': 'message', 'role': 'assistant', 'id': 'fc-answer-1',
                                       'content': [{'type': 'output_text', 'text': 'FIXTURE-EDIT-DONE'}]},
                   at='2026-01-01T00:00:03Z'),
        ]
        path = self.day_dir / f'rollout-2026-01-01T00-00-00-{session_id}.jsonl'
        with open(path, 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')
        from memory.reader import session_file
        entry = session_file(path, 'codex', session_id)
        result = codex_reader.read_session(entry, None)
        self.assertEqual(len(result.turns), 1)
        turn = result.turns[0]
        self.assertEqual(sorted(turn.files), ['/repo/widget.py', '/repo/widget_test.py'])


if __name__ == '__main__':
    unittest.main()
