"""M3 deterministic suite: the checkpoint request, its threshold, and its extraction.

Verification 7 of docs/execution-plans/2026-12-06-session-recall.md's M3: "A deterministic suite
drives the decision with counters shaped as each client writes them, including growth past a
second threshold and a compaction; the decision starts no process and opens no socket." Every
fixture below is invented; none comes from a real session.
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

from memory import checkpoint, store, importer, paths  # noqa: E402


class ExtractCheckpointTests(unittest.TestCase):
    def test_no_delimiters_returns_none(self):
        self.assertEqual(checkpoint.extract_checkpoint('just an ordinary answer'), (None, None))

    def test_well_formed_block_has_no_missing_fields(self):
        text = (
            'Here is my answer.\n\n===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
            '- Goal: fixture goal\n- Constraints: fixture constraint\n- Decided: fixture decision\n'
            '- Rejected: fixture rejection\n- State: fixture state\n- Next: fixture next\n'
            '- Ask: fixture ask\n===MRCALL-CHECKPOINT-END===\n\nback to the answer.'
        )
        body, missing = checkpoint.extract_checkpoint(text)
        self.assertIn('fixture goal', body)
        self.assertEqual(missing, [])

    def test_missing_fields_are_named_not_discarded(self):
        text = '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n- Goal: fixture goal\n===MRCALL-CHECKPOINT-END==='
        body, missing = checkpoint.extract_checkpoint(text)
        self.assertIsNotNone(body)
        self.assertIn('Constraints', missing)
        self.assertIn('Ask', missing)
        self.assertNotIn('Goal', missing)

    def test_open_without_close_is_not_a_block(self):
        text = '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n- Goal: fixture'
        self.assertEqual(checkpoint.extract_checkpoint(text), (None, None))

    def test_non_string_input(self):
        self.assertEqual(checkpoint.extract_checkpoint(None), (None, None))


def _block(goal='fixture goal', constraints='fixture constraint', decided='fixture decision',
          rejected='fixture rejection', state='fixture state', next_='fixture next', ask='fixture ask'):
    return (
        '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
        f'- Goal: {goal}\n- Constraints: {constraints}\n- Decided: {decided}\n'
        f'- Rejected: {rejected}\n- State: {state}\n- Next: {next_}\n- Ask: {ask}\n'
        '===MRCALL-CHECKPOINT-END==='
    )


class CheckpointValidityTests(unittest.TestCase):
    """M4 ("First deliverable"): "a block counts as a checkpoint when its fields carry text of
    their own. A block whose fields are empty, are placeholders, or repeat the format's own
    field descriptions is not one: a session that quotes the format leaves no checkpoint."""

    def test_a_well_filled_block_is_valid(self):
        body, _missing = checkpoint.extract_checkpoint(_block())
        self.assertEqual(checkpoint.invalid_fields(body), [])
        self.assertTrue(checkpoint.is_valid_checkpoint(body))

    def test_missing_field_line_is_invalid(self):
        text = '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n- Goal: only this one\n===MRCALL-CHECKPOINT-END==='
        body, _missing = checkpoint.extract_checkpoint(text)
        self.assertIn('Ask', checkpoint.invalid_fields(body))
        self.assertFalse(checkpoint.is_valid_checkpoint(body))

    def test_empty_field_value_is_invalid(self):
        body, _missing = checkpoint.extract_checkpoint(_block(ask=''))
        self.assertIn('Ask', checkpoint.invalid_fields(body))
        self.assertFalse(checkpoint.is_valid_checkpoint(body))

    def test_bare_ellipsis_placeholder_is_invalid(self):
        body, _missing = checkpoint.extract_checkpoint(_block(next_='...'))
        self.assertIn('Next', checkpoint.invalid_fields(body))

    def test_none_and_na_are_real_answers_not_placeholders(self):
        # Milestone review 1, finding 5: "nothing was rejected" and "nothing needs the operator"
        # are real answers to Rejected/Ask, in any case and with or without a trailing period --
        # never rejected as a filler.
        for value in ('none', 'None', 'NONE', 'none.', 'None.', 'n/a', 'N/A', 'n/a.'):
            body, _missing = checkpoint.extract_checkpoint(_block(ask=value))
            self.assertEqual(checkpoint.invalid_fields(body), [], value)
            body, _missing = checkpoint.extract_checkpoint(_block(rejected=value))
            self.assertEqual(checkpoint.invalid_fields(body), [], value)

    def test_an_empty_field_does_not_read_the_next_lines_value(self):
        # Milestone review 1, finding 5: the old `:\s*(.*)$` could cross the newline after an
        # EMPTY field's own colon and capture the FOLLOWING field's line as this field's value.
        text = (
            '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
            '- Goal: fixture goal\n- Constraints: fixture constraint\n- Decided: fixture decision\n'
            '- Rejected:\n- State: fixture state\n- Next: fixture next\n- Ask: fixture ask\n'
            '===MRCALL-CHECKPOINT-END==='
        )
        body, missing = checkpoint.extract_checkpoint(text)
        self.assertEqual(missing, [], 'the Rejected line is present, just empty')
        self.assertEqual(checkpoint.field_values(body)['Rejected'], '')
        self.assertIn('Rejected', checkpoint.invalid_fields(body))
        self.assertFalse(checkpoint.is_valid_checkpoint(body))

    def test_a_bare_heading_with_indented_sub_bullets_is_real_content(self):
        # Milestone review 2: a real 4 KB hand-off wrote several fields as a bare `- Field:`
        # heading with the actual content as indented `  - ...` sub-bullets underneath, which
        # the line-crossing fix above wrongly started reading as empty. The value is the
        # heading line's own tail PLUS the indented lines directly below it.
        text = (
            '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
            '- Goal: fixture goal\n'
            '- Constraints:\n'
            '  - keep backward compatibility\n'
            '  - never touch the real store\n'
            '- Decided: fixture decision\n- Rejected: fixture rejection\n- State: fixture state\n'
            '- Next: fixture next\n- Ask: fixture ask\n'
            '===MRCALL-CHECKPOINT-END==='
        )
        body, missing = checkpoint.extract_checkpoint(text)
        self.assertEqual(missing, [])
        value = checkpoint.field_values(body)['Constraints']
        self.assertIn('keep backward compatibility', value)
        self.assertIn('never touch the real store', value)
        self.assertEqual(checkpoint.invalid_fields(body), [])
        self.assertTrue(checkpoint.is_valid_checkpoint(body))

    def test_a_bare_heading_with_no_indented_continuation_is_still_empty(self):
        # The companion guarantee: a field with NO indented continuation at all -- just the bare
        # heading, immediately followed by the next top-level field -- is still correctly empty,
        # never silently satisfied by the nested-bullet allowance above.
        text = (
            '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
            '- Goal: fixture goal\n- Constraints: fixture constraint\n- Decided: fixture decision\n'
            '- Rejected:\n- State:\n- Next: fixture next\n- Ask: fixture ask\n'
            '===MRCALL-CHECKPOINT-END==='
        )
        body, missing = checkpoint.extract_checkpoint(text)
        self.assertEqual(missing, [])
        self.assertEqual(checkpoint.field_values(body)['Rejected'], '')
        self.assertEqual(checkpoint.field_values(body)['State'], '')
        self.assertIn('Rejected', checkpoint.invalid_fields(body))
        self.assertIn('State', checkpoint.invalid_fields(body))

    def test_the_last_fields_indented_continuation_stops_at_the_closing_delimiter(self):
        # Ask is the last field in the template; its own indented continuation must not reach
        # past the body (the closing delimiter is stripped before this ever runs, so the real
        # boundary here is simply the end of the string).
        text = (
            '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
            '- Goal: fixture goal\n- Constraints: fixture constraint\n- Decided: fixture decision\n'
            '- Rejected: fixture rejection\n- State: fixture state\n- Next: fixture next\n'
            '- Ask:\n  - the operator must confirm the deploy window\n'
            '===MRCALL-CHECKPOINT-END==='
        )
        body, missing = checkpoint.extract_checkpoint(text)
        self.assertEqual(missing, [])
        self.assertIn('confirm the deploy window', checkpoint.field_values(body)['Ask'])
        self.assertTrue(checkpoint.is_valid_checkpoint(body))

    def test_quoted_request_template_is_entirely_invalid(self):
        # Exactly REQUEST_TEXT's own template, unfilled: every field's own line is PRESENT (so
        # extract_checkpoint's own `missing` is empty) but none carries real content.
        text = checkpoint.REQUEST_TEXT.split(checkpoint._OPEN_DELIM, 1)[1]
        text = checkpoint._OPEN_DELIM + text.split(checkpoint._CLOSE_DELIM, 1)[0] + checkpoint._CLOSE_DELIM
        body, missing = checkpoint.extract_checkpoint(text)
        self.assertEqual(missing, [], 'the template itself names every field, so nothing is MISSING')
        self.assertEqual(set(checkpoint.invalid_fields(body)), set(checkpoint.HANDOFF_FIELDS))
        self.assertFalse(checkpoint.is_valid_checkpoint(body))

    def test_template_description_repeated_case_and_whitespace_insensitively_is_invalid(self):
        body, _missing = checkpoint.extract_checkpoint(
            _block(goal="  (THE operator's   request, in the operator's own words)  "))
        self.assertIn('Goal', checkpoint.invalid_fields(body))

    def test_none_body_names_every_field_invalid(self):
        self.assertEqual(checkpoint.invalid_fields(None), list(checkpoint.HANDOFF_FIELDS))
        self.assertFalse(checkpoint.is_valid_checkpoint(None))

    def test_a_real_sounding_parenthetical_is_not_mistaken_for_the_template(self):
        # A genuine hand-off can legitimately use parentheses; only an exact match (after
        # whitespace/case normalisation) to THIS field's own template text is a placeholder.
        body, _missing = checkpoint.extract_checkpoint(
            _block(state='(blocked on the API key, which the operator still has to provide)'))
        self.assertEqual(checkpoint.invalid_fields(body), [])


class LatestValidCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = str(Path(self.tmp.name) / 'repo')
        Path(self.root).mkdir()
        self.env = {'MRCALL_KIT_MEMORY_HOME': str(Path(self.tmp.name) / 'memory-store')}
        self.conn = store.open_project_db(self.root, self.env)
        self.addCleanup(self.conn.close)

    def test_skips_a_newer_placeholder_row_for_an_older_valid_one(self):
        store.insert_checkpoint(self.conn, 'claude', 'sess-v1', 'turn-1', 1.0, _block(), 1000, [])
        placeholder, missing = checkpoint.extract_checkpoint(
            '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n- Goal: ...\n- Constraints: ...\n'
            '- Decided: ...\n- Rejected: ...\n- State: ...\n- Next: ...\n- Ask: ...\n'
            '===MRCALL-CHECKPOINT-END===')
        store.insert_checkpoint(self.conn, 'claude', 'sess-v1', 'turn-2', 2.0, placeholder, 2000, missing)
        self.conn.commit()
        at, tokens, text = checkpoint.latest_valid_checkpoint(self.conn, 'claude', 'sess-v1')
        self.assertEqual((at, tokens), (1.0, 1000))
        self.assertIn('fixture goal', text)

    def test_no_valid_row_at_all_returns_none(self):
        placeholder, missing = checkpoint.extract_checkpoint(
            '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n- Goal: ...\n===MRCALL-CHECKPOINT-END===')
        store.insert_checkpoint(self.conn, 'claude', 'sess-v2', 'turn-1', 1.0, placeholder, 1000, missing)
        self.conn.commit()
        self.assertEqual(checkpoint.latest_valid_checkpoint(self.conn, 'claude', 'sess-v2'), (None, None, None))

    def test_re_arming_baseline_ignores_a_placeholder_checkpoint(self):
        # The shared validity rule must reach `_latest_mark` too: a placeholder-only checkpoint
        # must never become the new re-arming baseline.
        env = {**self.env, 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        placeholder, missing = checkpoint.extract_checkpoint(
            '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n- Goal: ...\n===MRCALL-CHECKPOINT-END===')
        store.insert_checkpoint(self.conn, 'claude', 'sess-v3', 'turn-1', 1.0, placeholder, 1500, missing)
        self.conn.commit()
        # Despite the stored row's own context_tokens (1500), the baseline must still be 0 (no
        # VALID mark at all), so a crossing well past 1500 is due.
        decision = checkpoint.decide(self.root, 'claude', 'sess-v3', 1600, env=env)
        self.assertEqual(decision['baseline'], 0)
        self.assertTrue(decision['due'])

    def test_re_arming_baseline_falls_back_past_a_valid_checkpoint_with_no_recorded_tokens(self):
        # Non-blocking note from milestone review 1: the NEWEST valid checkpoint can have a
        # NULL context_tokens (nothing ever recorded one); the baseline must still use an
        # EARLIER valid checkpoint's own real token count, never silently drop to raw occupancy
        # (baseline 0) as if no checkpoint had ever been recorded for this session at all.
        env = {**self.env, 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        store.insert_checkpoint(self.conn, 'claude', 'sess-v4', 'turn-1', 1.0, _block(), 1200, [])
        store.insert_checkpoint(self.conn, 'claude', 'sess-v4', 'turn-2', 2.0, _block(), None, [])
        self.conn.commit()
        at, tokens, _text = checkpoint.latest_valid_checkpoint(self.conn, 'claude', 'sess-v4')
        self.assertEqual((at, tokens), (2.0, None), 'the plain accessor still returns the newest valid row')
        at, tokens, _text = checkpoint.latest_valid_checkpoint(
            self.conn, 'claude', 'sess-v4', require_tokens=True)
        self.assertEqual((at, tokens), (1.0, 1200), 'require_tokens must skip the tokenless newer row')
        decision = checkpoint.decide(self.root, 'claude', 'sess-v4', 1300, env=env)
        self.assertEqual(decision['baseline'], 1200)
        self.assertFalse(decision['due'])


class ResolveThresholdTests(unittest.TestCase):
    def test_override_env_wins_over_everything(self):
        env = {checkpoint.OVERRIDE_ENV: '12345'}
        resolved = checkpoint.resolve_threshold('claude', env=env)
        self.assertEqual(resolved['threshold'], 12345)
        self.assertTrue(resolved['source'].startswith('override-'))
        # Same override resolves identically for every client.
        self.assertEqual(checkpoint.resolve_threshold('codex', env=env)['threshold'], 12345)
        self.assertEqual(checkpoint.resolve_threshold('opencode', env=env)['threshold'], 12345)

    def test_claude_env_window_within_bounds(self):
        env = {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '200000'}
        resolved = checkpoint.resolve_threshold('claude', env=env)
        self.assertEqual(resolved['window'], 200000)
        self.assertEqual(resolved['threshold'], 100000)
        self.assertEqual(resolved['source'], 'env-CLAUDE_CODE_AUTO_COMPACT_WINDOW')

    def test_claude_env_window_out_of_bounds_falls_back_to_default(self):
        env = {'CLAUDE_CODE_AUTO_COMPACT_WINDOW': '50'}  # below CLAUDE_WINDOW_MIN
        resolved = checkpoint.resolve_threshold('claude', env=env)
        self.assertEqual(resolved['window'], checkpoint.CLAUDE_DEFAULT_WINDOW)
        self.assertEqual(resolved['source'], 'default-native-200k')

    def test_claude_settings_json_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / 'claude-home'
            config_dir.mkdir()
            (config_dir / 'settings.json').write_text(json.dumps({'autoCompactWindow': 300000}))
            env = {'CLAUDE_CONFIG_DIR': str(config_dir)}
            resolved = checkpoint.resolve_threshold('claude', env=env)
            self.assertEqual(resolved['window'], 300000)
            self.assertEqual(resolved['source'], 'settings.autoCompactWindow')

    def test_claude_default_when_nothing_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {'CLAUDE_CONFIG_DIR': str(Path(tmp) / 'no-such-home')}
            resolved = checkpoint.resolve_threshold('claude', env=env)
            self.assertEqual(resolved['window'], checkpoint.CLAUDE_DEFAULT_WINDOW)
            self.assertEqual(resolved['threshold'], checkpoint.CLAUDE_DEFAULT_WINDOW // 2)

    def test_codex_observed_window_times_default_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {'CODEX_HOME': str(Path(tmp) / 'no-such-codex-home')}
            resolved = checkpoint.resolve_threshold('codex', env=env, model_context_window=200000)
            self.assertEqual(resolved['window'], int(200000 * checkpoint.CODEX_DEFAULT_PERCENT))
            self.assertEqual(resolved['source'], 'observed-window*default-90pct')

    def test_codex_no_observed_window_is_unresolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {'CODEX_HOME': str(Path(tmp) / 'no-such-codex-home')}
            resolved = checkpoint.resolve_threshold('codex', env=env)
            self.assertIsNone(resolved['threshold'])
            self.assertEqual(resolved['source'], 'unresolved-no-observed-window')

    def test_codex_config_toml_absolute_limit_wins_over_observed_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            codex_home = Path(tmp) / 'codex-home'
            codex_home.mkdir()
            (codex_home / 'config.toml').write_text('model_auto_compact_token_limit = 150000\n')
            env = {'CODEX_HOME': str(codex_home)}
            resolved = checkpoint.resolve_threshold('codex', env=env, model_context_window=900000)
            self.assertEqual(resolved['window'], 150000)
            self.assertEqual(resolved['source'], 'config.model_auto_compact_token_limit')

    def test_codex_config_toml_percent_overrides_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            codex_home = Path(tmp) / 'codex-home'
            codex_home.mkdir()
            (codex_home / 'config.toml').write_text('model_post_turn_compact_threshold_percent = 50\n')
            env = {'CODEX_HOME': str(codex_home)}
            resolved = checkpoint.resolve_threshold('codex', env=env, model_context_window=100000)
            self.assertEqual(resolved['window'], 50000)
            self.assertEqual(resolved['source'], 'observed-window*config-percent')

    def test_opencode_model_limit_minus_buffer(self):
        resolved = checkpoint.resolve_threshold('opencode', env={}, opencode_model_limit=100000)
        self.assertEqual(resolved['window'], int(100000 * (1 - checkpoint.OPENCODE_DEFAULT_BUFFER)))
        self.assertEqual(resolved['source'], 'model-limit-minus-10pct')

    def test_opencode_no_limit_is_unresolved(self):
        resolved = checkpoint.resolve_threshold('opencode', env={})
        self.assertIsNone(resolved['threshold'])
        self.assertEqual(resolved['source'], 'unresolved-no-model-limit')

    def test_unknown_client_raises(self):
        with self.assertRaises(ValueError):
            checkpoint.resolve_threshold('unknown-client', env={})


class CheckpointOffTests(unittest.TestCase):
    def test_off_flag(self):
        self.assertTrue(checkpoint.checkpoint_off({checkpoint.CHECKPOINT_OFF_ENV: 'off'}))
        self.assertTrue(checkpoint.checkpoint_off({checkpoint.CHECKPOINT_OFF_ENV: 'OFF'}))
        self.assertFalse(checkpoint.checkpoint_off({checkpoint.CHECKPOINT_OFF_ENV: 'on'}))
        self.assertFalse(checkpoint.checkpoint_off({}))

    def test_distinct_from_the_routers_own_off_switch(self):
        """Milestone review of M3, finding B3a: the router's `MRCALL_KIT_SESSION_MEMORY=off`
        (its own, unrelated shared-memory-file opt-out, set in the operator's real
        ~/.claude/settings.json) must never silently disable the checkpoint, and setting the
        checkpoint's own switch must never touch the router's."""
        self.assertFalse(checkpoint.checkpoint_off({'MRCALL_KIT_SESSION_MEMORY': 'off'}))
        self.assertNotEqual(checkpoint.CHECKPOINT_OFF_ENV, 'MRCALL_KIT_SESSION_MEMORY')


class CodexCheckpointOptInTests(unittest.TestCase):
    """Lead decision, 2026-12-09: Codex's own checkpoint request is opt-in, off by default,
    after the real trials recorded no hand-off (docs/memory.md, "Real-model compliance")."""

    def test_disabled_unless_explicitly_on(self):
        self.assertFalse(checkpoint.codex_checkpoint_enabled({}))
        self.assertFalse(checkpoint.codex_checkpoint_enabled({checkpoint.CODEX_CHECKPOINT_OPT_IN_ENV: 'off'}))
        self.assertFalse(checkpoint.codex_checkpoint_enabled({checkpoint.CODEX_CHECKPOINT_OPT_IN_ENV: ''}))

    def test_enabled_only_by_the_one_opt_in_value(self):
        self.assertTrue(checkpoint.codex_checkpoint_enabled({checkpoint.CODEX_CHECKPOINT_OPT_IN_ENV: 'on'}))
        self.assertTrue(checkpoint.codex_checkpoint_enabled({checkpoint.CODEX_CHECKPOINT_OPT_IN_ENV: 'ON'}))


class ClaudePostToolUseOptInTests(unittest.TestCase):
    """Lead decision, 2026-12-09, milestone review of M3: mid-turn delivery through
    `PostToolUse` is opt-in, off by default, after two real trials reproduced the real Claude
    API refusing the turn outright (`[reasoning_extraction]`) when the checkpoint request was
    injected right after a tool result. Stop's own delivery is unaffected by this switch."""

    def test_disabled_unless_explicitly_on(self):
        self.assertFalse(checkpoint.claude_posttooluse_checkpoint_enabled({}))
        self.assertFalse(checkpoint.claude_posttooluse_checkpoint_enabled(
            {checkpoint.CLAUDE_POSTTOOLUSE_OPT_IN_ENV: 'off'}))

    def test_enabled_only_by_the_one_opt_in_value(self):
        self.assertTrue(checkpoint.claude_posttooluse_checkpoint_enabled(
            {checkpoint.CLAUDE_POSTTOOLUSE_OPT_IN_ENV: 'on'}))
        self.assertTrue(checkpoint.claude_posttooluse_checkpoint_enabled(
            {checkpoint.CLAUDE_POSTTOOLUSE_OPT_IN_ENV: 'ON'}))


class ClaudeHeadlessOptInTests(unittest.TestCase):
    """Session-close repair, 2026-12-09: a non-interactive Claude Code run (`claude -p`/
    `--print`) gets no checkpoint request unless this opt-in is set; see
    `checkpoint.CLAUDE_HEADLESS_OPT_IN_ENV`'s own comment."""

    def test_disabled_unless_explicitly_on(self):
        self.assertFalse(checkpoint.claude_headless_checkpoint_enabled({}))
        self.assertFalse(checkpoint.claude_headless_checkpoint_enabled(
            {checkpoint.CLAUDE_HEADLESS_OPT_IN_ENV: 'off'}))

    def test_enabled_only_by_the_one_opt_in_value(self):
        self.assertTrue(checkpoint.claude_headless_checkpoint_enabled(
            {checkpoint.CLAUDE_HEADLESS_OPT_IN_ENV: 'on'}))
        self.assertTrue(checkpoint.claude_headless_checkpoint_enabled(
            {checkpoint.CLAUDE_HEADLESS_OPT_IN_ENV: 'ON'}))


class ClaudeSessionIsHeadlessTests(unittest.TestCase):
    """`claude_session_is_headless` reads `sessions.front_end`, never the hook payload: the
    client's own `entrypoint` field (`'sdk-cli'` for `claude --print`, confirmed native) marks a
    session non-interactive; the terminal client's `'cli'`, or no row at all, does not."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = str(Path(self.tmp.name) / 'repo')
        Path(self.root).mkdir()
        self.env = {'MRCALL_KIT_MEMORY_HOME': str(Path(self.tmp.name) / 'memory-store')}

    def test_no_store_at_all_is_not_headless(self):
        self.assertFalse(checkpoint.claude_session_is_headless(self.root, 'sess-none', env=self.env))

    def test_interactive_front_end_is_not_headless(self):
        conn = store.open_project_db(self.root, self.env)
        store.upsert_session(conn, 'claude', 'sess-tui', '/tmp/x', 'cli', 'fixture-model', 1.0, 2.0)
        conn.commit()
        conn.close()
        self.assertFalse(checkpoint.claude_session_is_headless(self.root, 'sess-tui', env=self.env))

    def test_sdk_cli_front_end_is_headless(self):
        conn = store.open_project_db(self.root, self.env)
        store.upsert_session(conn, 'claude', 'sess-sdk', '/tmp/x', 'sdk-cli', 'fixture-model', 1.0, 2.0)
        conn.commit()
        conn.close()
        self.assertTrue(checkpoint.claude_session_is_headless(self.root, 'sess-sdk', env=self.env))


class DecideNoProcessTests(unittest.TestCase):
    """`decide` itself starts no process and opens no socket: a plain SQLite file read plus
    arithmetic, driven by invented counters shaped as each client's own reader would hand them
    in (`current_tokens`, `model_context_window`/`opencode_model_limit`), with no client file,
    no subprocess and no network socket touched anywhere in this class."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = str(Path(self.tmp.name) / 'repo')
        Path(self.root).mkdir()
        self.env = {'MRCALL_KIT_MEMORY_HOME': str(Path(self.tmp.name) / 'memory-store')}
        # Touching the store once, same as a real import would, so `decide` finds a project db.
        conn = store.open_project_db(self.root, self.env)
        conn.commit()
        conn.close()

    def test_below_threshold_is_not_due(self):
        decision = checkpoint.decide(self.root, 'claude', 'sess-1', 10000, env=self.env,
                                     model_context_window=None)
        self.assertFalse(decision['due'])

    def test_no_current_tokens_is_not_due(self):
        decision = checkpoint.decide(self.root, 'claude', 'sess-1', None, env=self.env)
        self.assertFalse(decision['due'])

    def test_crossing_raw_occupancy_is_due(self):
        # No compaction, no checkpoint, no pending request yet: judged against raw occupancy.
        env = {**self.env, 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        decision = checkpoint.decide(self.root, 'claude', 'sess-1', 1500, env=env)
        self.assertTrue(decision['due'])
        self.assertEqual(decision['baseline'], 0)

    def test_pending_unanswered_request_becomes_the_new_baseline(self):
        env = {**self.env, 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        first = checkpoint.decide(self.root, 'codex', 'sess-2', 1500, env=env)
        self.assertTrue(first['due'])
        checkpoint.record_request(self.root, 'codex', 'sess-2', first['current_tokens'], first, env=env)
        # A small extra turn (growth 1550 -> 1500 = +50) must NOT re-trigger: this is the
        # exact-one-checkpoint-per-crossing guarantee, with no replay-flag needed at all.
        second = checkpoint.decide(self.root, 'codex', 'sess-2', 1550, env=env)
        self.assertFalse(second['due'])
        self.assertEqual(second['baseline'], 1500)
        # Growth past a SECOND full threshold from that same pending mark re-arms it.
        third = checkpoint.decide(self.root, 'codex', 'sess-2', 2600, env=env)
        self.assertTrue(third['due'])

    def test_compaction_post_tokens_resets_the_baseline(self):
        env = {**self.env, 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        conn = store.open_project_db(self.root, env)
        from memory.reader import Compaction
        store.insert_compaction(conn, 'opencode', 'sess-3', Compaction(100.0, 'auto', 5000, 200, 'fixture', None))
        conn.commit()
        conn.close()
        # Occupancy now sits just above the post-compaction baseline (200) but far below the
        # raw threshold, so a stale pre-compaction baseline would wrongly call this due.
        decision = checkpoint.decide(self.root, 'opencode', 'sess-3', 700, env=env)
        self.assertFalse(decision['due'])
        self.assertEqual(decision['baseline'], 200)
        decision2 = checkpoint.decide(self.root, 'opencode', 'sess-3', 1300, env=env)
        self.assertTrue(decision2['due'])

    def test_valid_checkpoint_answers_the_pending_request_and_becomes_the_new_baseline(self):
        import time
        env = {**self.env, 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        first = checkpoint.decide(self.root, 'claude', 'sess-4', 1500, env=env)
        checkpoint.record_request(self.root, 'claude', 'sess-4', first['current_tokens'], first, env=env)
        conn = store.open_project_db(self.root, env)
        # The checkpoint's own turn ends strictly after the request was recorded, as it always
        # does in real use (the request is asked, the continuation turn happens, it ends). The
        # body must be a genuinely VALID checkpoint (every field filled): the shared validity
        # rule (`checkpoint.is_valid_checkpoint`, M4) means a bare placeholder body would never
        # become the new baseline at all, which is a different test (`LatestValidCheckpointTests`).
        valid_body, missing = checkpoint.extract_checkpoint(
            '===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n- Goal: g\n- Constraints: c\n'
            '- Decided: d\n- Rejected: r\n- State: s\n- Next: n\n- Ask: a\n'
            '===MRCALL-CHECKPOINT-END===')
        store.insert_checkpoint(conn, 'claude', 'sess-4', 'turn-1', time.time() + 1, valid_body,
                                1500, missing)
        conn.commit()
        pending = conn.execute(
            "SELECT answered_at FROM checkpoint_requests WHERE client='claude' AND session_id='sess-4'").fetchone()
        self.assertIsNotNone(pending['answered_at'])
        conn.close()
        decision = checkpoint.decide(self.root, 'claude', 'sess-4', 1600, env=env)
        self.assertFalse(decision['due'])
        self.assertEqual(decision['baseline'], 1500)

    def test_no_store_at_all_is_not_due(self):
        root = str(Path(self.tmp.name) / 'no-store-repo')
        Path(root).mkdir()
        decision = checkpoint.decide(root, 'claude', 'sess-5', 999999999,
                                     env={**self.env, 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'})
        self.assertTrue(decision['due'])  # baseline is 0 when the project has no store yet at all.

    def test_decide_from_store_reads_live_occupancy(self):
        env = {**self.env, 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        conn = store.open_project_db(self.root, env)
        store.upsert_session(conn, 'codex', 'sess-6', '/tmp/x', 'exec', 'fixture-model', 1.0, 2.0,
                             last_context_tokens=1500, last_context_window=200000)
        conn.commit()
        conn.close()
        decision = checkpoint.decide_from_store(self.root, 'codex', 'sess-6', env=env)
        self.assertTrue(decision['due'])
        self.assertEqual(decision['current_tokens'], 1500)

    def test_no_subprocess_or_socket_touched(self):
        """Verification 7's own wording, checked directly: patch out subprocess/socket
        construction for the duration of a `decide` call and confirm it never reaches them."""
        import socket
        import unittest.mock as mock
        env = {**self.env, 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        with mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('decide started a process')), \
             mock.patch.object(subprocess, 'run', side_effect=AssertionError('decide started a process')), \
             mock.patch.object(socket.socket, '__init__', side_effect=AssertionError('decide opened a socket')):
            checkpoint.decide(self.root, 'claude', 'sess-7', 1500, env=env)


class ImporterExtractsCheckpointTests(unittest.TestCase):
    """End to end through the real importer: a turn's own final answer carrying the delimited
    block is stored as a checkpoint, on a fixture shaped like a real Claude Code session file."""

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
        self.session_path = self.claude_home / 'projects/-fixture-project/fixture-session-ckpt.jsonl'

    def write_session(self, records):
        with open(self.session_path, 'w') as handle:
            for record in records:
                handle.write(json.dumps(record) + '\n')

    def test_valid_checkpoint_block_in_final_answer_is_recorded(self):
        cwd = str(self.repo)
        checkpoint_body = (
            'FIXTURE-ANSWER before the block.\n\n===MRCALL-CHECKPOINT-BEGIN===\n## Hand-off\n'
            '- Goal: fixture goal\n- Constraints: fixture constraint\n- Decided: fixture decision\n'
            '- Rejected: fixture rejection\n- State: fixture state\n- Next: fixture next\n'
            '- Ask: fixture ask\n===MRCALL-CHECKPOINT-END===\n\nFIXTURE continuing after.'
        )
        self.write_session([
            {'type': 'user', 'uuid': 'op-ckpt-1', 'sessionId': 'fixture-session-ckpt',
             'timestamp': '2026-01-01T00:00:00Z', 'cwd': cwd, 'entrypoint': 'cli',
             'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
             'message': {'role': 'user', 'content': 'FIXTURE-REQUEST please continue'}},
            {'type': 'assistant', 'uuid': 'asst-ckpt-1', 'sessionId': 'fixture-session-ckpt',
             'timestamp': '2026-01-01T00:00:05Z',
             'message': {'role': 'assistant', 'model': 'fixture-model', 'stop_reason': 'end_turn',
                         'content': [{'type': 'text', 'text': checkpoint_body}],
                         'usage': {'input_tokens': 10, 'cache_creation_input_tokens': 20,
                                   'cache_read_input_tokens': 5, 'output_tokens': 7}}},
        ])
        stats = importer.import_project(self.repo, env=self.env, clients=['claude'])
        self.assertEqual(stats['claude']['checkpoints_added'], 1)
        conn = store.open_project_db(self.repo, self.env)
        row = conn.execute("SELECT * FROM checkpoints WHERE client='claude'").fetchone()
        self.assertIn('fixture goal', row['text'])
        self.assertEqual(json.loads(row['missing_fields_json']), [])
        self.assertEqual(row['context_tokens'], 35)  # 10 + 20 + 5, never the output tokens.
        session_row = conn.execute(
            "SELECT last_context_tokens FROM sessions WHERE client='claude'").fetchone()
        self.assertEqual(session_row['last_context_tokens'], 35)
        conn.close()
        # Re-importing with nothing new must not duplicate the one checkpoint already recorded.
        importer.import_project(self.repo, env=self.env, clients=['claude'])
        conn = store.open_project_db(self.repo, self.env)
        self.assertEqual(conn.execute("SELECT count(*) AS n FROM checkpoints").fetchone()['n'], 1)
        conn.close()

    def test_answer_with_no_block_adds_no_checkpoint(self):
        cwd = str(self.repo)
        self.write_session([
            {'type': 'user', 'uuid': 'op-plain-1', 'sessionId': 'fixture-session-ckpt',
             'timestamp': '2026-01-01T00:00:00Z', 'cwd': cwd, 'entrypoint': 'cli',
             'origin': {'kind': 'human'}, 'promptSource': 'typed',
             'turnOrigin': True, 'turnPosition': {'turnIndex': 0},
             'message': {'role': 'user', 'content': 'FIXTURE-REQUEST plain'}},
            {'type': 'assistant', 'uuid': 'asst-plain-1', 'sessionId': 'fixture-session-ckpt',
             'timestamp': '2026-01-01T00:00:05Z',
             'message': {'role': 'assistant', 'model': 'fixture-model', 'stop_reason': 'end_turn',
                         'content': [{'type': 'text', 'text': 'FIXTURE-PLAIN-ANSWER, nothing delimited here'}]}},
        ])
        stats = importer.import_project(self.repo, env=self.env, clients=['claude'])
        self.assertEqual(stats['claude']['checkpoints_added'], 0)


class CodexCheckpointGateIntegrationTests(unittest.TestCase):
    """`_emit_checkpoint_request_if_due` itself, end to end: a Codex crossing that would fire
    for every other client prints nothing and records nothing unless the opt-in is set."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = str(Path(self.tmp.name) / 'repo')
        Path(self.root).mkdir()
        self.env = {'MRCALL_KIT_MEMORY_HOME': str(Path(self.tmp.name) / 'memory-store'),
                    'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        conn = store.open_project_db(self.root, self.env)
        store.upsert_session(conn, 'codex', 'sess-gate', '/tmp/x', 'exec', 'fixture-model', 1.0, 2.0,
                             last_context_tokens=5000, last_context_window=200000)
        conn.commit()
        conn.close()
        sys.path.insert(0, str(ROOT / 'shared/scripts'))
        global session_recall
        import session_recall  # noqa: E402

    def _call(self, env, capsys):
        old_environ = dict(os.environ)
        os.environ.clear()
        os.environ.update(env)
        try:
            session_recall._emit_checkpoint_request_if_due(
                'codex', 'Stop', 'sess-gate', self.root, {})
        finally:
            os.environ.clear()
            os.environ.update(old_environ)

    def test_no_opt_in_prints_and_records_nothing(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._call(self.env, None)
        self.assertEqual(buf.getvalue(), '')
        conn = store.open_project_db(self.root, self.env)
        try:
            self.assertEqual(
                conn.execute("SELECT count(*) AS n FROM checkpoint_requests WHERE client='codex'").fetchone()['n'], 0)
        finally:
            conn.close()

    def test_opt_in_fires_normally(self):
        import io
        import contextlib
        env = dict(self.env, MRCALL_KIT_SESSION_MEMORY_CODEX_CHECKPOINT='on')
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._call(env, None)
        self.assertIn('decision', buf.getvalue())
        self.assertIn('checkpoint-request', buf.getvalue())
        conn = store.open_project_db(self.root, self.env)
        try:
            self.assertEqual(
                conn.execute("SELECT count(*) AS n FROM checkpoint_requests WHERE client='codex'").fetchone()['n'], 1)
        finally:
            conn.close()


class ClaudePostToolUseGateIntegrationTests(unittest.TestCase):
    """`_emit_checkpoint_request_if_due` itself, end to end: a Claude `PostToolUse` crossing
    prints nothing and records nothing unless the mid-turn opt-in is set (two real trials
    reproduced the real API refusing the turn outright -- `CLAUDE_POSTTOOLUSE_OPT_IN_ENV`'s own
    comment); `Stop`'s own delivery for the SAME session is unaffected either way."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = str(Path(self.tmp.name) / 'repo')
        Path(self.root).mkdir()
        self.env = {'MRCALL_KIT_MEMORY_HOME': str(Path(self.tmp.name) / 'memory-store'),
                    'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        conn = store.open_project_db(self.root, self.env)
        store.upsert_session(conn, 'claude', 'sess-ptu-gate', '/tmp/x', 'cli', 'fixture-model', 1.0, 2.0,
                             last_context_tokens=5000, last_context_window=200000)
        conn.commit()
        conn.close()
        sys.path.insert(0, str(ROOT / 'shared/scripts'))
        global session_recall
        import session_recall  # noqa: E402

    def _call(self, env, event):
        old_environ = dict(os.environ)
        os.environ.clear()
        os.environ.update(env)
        try:
            session_recall._emit_checkpoint_request_if_due(
                'claude', event, 'sess-ptu-gate', self.root, {})
        finally:
            os.environ.clear()
            os.environ.update(old_environ)

    def test_no_opt_in_prints_and_records_nothing_for_posttooluse(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._call(self.env, 'PostToolUse')
        self.assertEqual(buf.getvalue(), '')
        conn = store.open_project_db(self.root, self.env)
        try:
            self.assertEqual(
                conn.execute("SELECT count(*) AS n FROM checkpoint_requests WHERE client='claude'").fetchone()['n'], 0)
        finally:
            conn.close()

    def test_opt_in_fires_normally_for_posttooluse(self):
        import io
        import contextlib
        env = dict(self.env, MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT='on')
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._call(env, 'PostToolUse')
        self.assertIn('additionalContext', buf.getvalue())
        self.assertIn('checkpoint-request', buf.getvalue())
        conn = store.open_project_db(self.root, self.env)
        try:
            self.assertEqual(
                conn.execute("SELECT count(*) AS n FROM checkpoint_requests WHERE client='claude'").fetchone()['n'], 1)
        finally:
            conn.close()

    def test_stop_is_unaffected_by_the_posttooluse_switch(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._call(self.env, 'Stop')
        self.assertIn('decision', buf.getvalue())
        self.assertIn('checkpoint-request', buf.getvalue())


class ClaudeHeadlessGateIntegrationTests(unittest.TestCase):
    """`_emit_checkpoint_request_if_due` itself, end to end: a Stop crossing that would fire for
    an interactive session prints nothing and records nothing for a session whose own record
    marks it non-interactive (an `sdk` front end), unless the headless
    opt-in is set; an interactive session is unaffected either way."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = str(Path(self.tmp.name) / 'repo')
        Path(self.root).mkdir()
        self.env = {'MRCALL_KIT_MEMORY_HOME': str(Path(self.tmp.name) / 'memory-store'),
                    'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS': '1000'}
        conn = store.open_project_db(self.root, self.env)
        store.upsert_session(conn, 'claude', 'sess-headless-gate', '/tmp/x', 'sdk-cli', 'fixture-model',
                             1.0, 2.0, last_context_tokens=5000, last_context_window=200000)
        store.upsert_session(conn, 'claude', 'sess-tui-gate', '/tmp/x', 'cli', 'fixture-model',
                             1.0, 2.0, last_context_tokens=5000, last_context_window=200000)
        conn.commit()
        conn.close()
        sys.path.insert(0, str(ROOT / 'shared/scripts'))
        global session_recall
        import session_recall  # noqa: E402

    def _call(self, env, session_id):
        old_environ = dict(os.environ)
        os.environ.clear()
        os.environ.update(env)
        try:
            session_recall._emit_checkpoint_request_if_due('claude', 'Stop', session_id, self.root, {})
        finally:
            os.environ.clear()
            os.environ.update(old_environ)

    def _off_switch_suppresses(self, client, session_id, extra_env):
        import io
        import contextlib
        fired = io.StringIO()
        with contextlib.redirect_stdout(fired):
            self._call_client(dict(self.env, **extra_env), client, session_id)
        self.assertIn('checkpoint-request', fired.getvalue())
        conn = store.open_project_db(self.root, self.env)
        conn.execute('DELETE FROM checkpoint_requests')
        conn.commit()
        conn.close()
        silent = io.StringIO()
        with contextlib.redirect_stdout(silent):
            self._call_client(dict(self.env, MRCALL_KIT_SESSION_MEMORY_CHECKPOINT='off', **extra_env),
                              client, session_id)
        self.assertEqual(silent.getvalue(), '')
        conn = store.open_project_db(self.root, self.env)
        try:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM checkpoint_requests').fetchone()['n'], 0)
        finally:
            conn.close()

    def _call_client(self, env, client, session_id):
        old_environ = dict(os.environ)
        os.environ.clear()
        os.environ.update(env)
        try:
            session_recall._emit_checkpoint_request_if_due(client, 'Stop', session_id, self.root, {})
        finally:
            os.environ.clear()
            os.environ.update(old_environ)

    def test_off_switch_suppresses_a_due_request_on_claude(self):
        self._off_switch_suppresses('claude', 'sess-tui-gate', {})

    def test_off_switch_suppresses_a_due_request_on_codex(self):
        conn = store.open_project_db(self.root, self.env)
        store.upsert_session(conn, 'codex', 'sess-codex-off', '/tmp/x', 'codex-tui', 'fixture-model',
                             1.0, 2.0, last_context_tokens=5000, last_context_window=200000)
        conn.commit()
        conn.close()
        self._off_switch_suppresses('codex', 'sess-codex-off',
                                    {'MRCALL_KIT_SESSION_MEMORY_CODEX_CHECKPOINT': 'on'})

    def test_headless_session_gets_no_request_by_default(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._call(self.env, 'sess-headless-gate')
        self.assertEqual(buf.getvalue(), '')
        conn = store.open_project_db(self.root, self.env)
        try:
            self.assertEqual(conn.execute(
                "SELECT count(*) AS n FROM checkpoint_requests WHERE client='claude' "
                "AND session_id='sess-headless-gate'").fetchone()['n'], 0)
        finally:
            conn.close()

    def test_headless_session_fires_once_opted_in(self):
        import io
        import contextlib
        env = dict(self.env, MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT='on')
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._call(env, 'sess-headless-gate')
        self.assertIn('decision', buf.getvalue())
        self.assertIn('checkpoint-request', buf.getvalue())
        conn = store.open_project_db(self.root, self.env)
        try:
            self.assertEqual(conn.execute(
                "SELECT count(*) AS n FROM checkpoint_requests WHERE client='claude' "
                "AND session_id='sess-headless-gate'").fetchone()['n'], 1)
        finally:
            conn.close()

    def test_interactive_session_is_unaffected_by_the_headless_switch(self):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._call(self.env, 'sess-tui-gate')
        self.assertIn('decision', buf.getvalue())
        self.assertIn('checkpoint-request', buf.getvalue())


if __name__ == '__main__':
    unittest.main()
