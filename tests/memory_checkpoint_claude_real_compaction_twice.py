#!/usr/bin/env python3
"""Milestone review of M3, finding B4: check 5 (re-arming after a real compaction) was claimed
but never actually shown -- the plan's own "fourth request, after the real compaction" turned
out to be a request issued BEFORE a compaction whose ANSWER merely landed after it. This drives
a real Claude Code session through TWO real automatic compactions, cheaply, now that B1 lowered
the real default: `CLAUDE_CODE_AUTO_COMPACT_WINDOW` is set to a small real value, well within the
installed CLI's own documented 100,000-1,000,000 bound (`--autocompact` help text), the same
legitimate client-configuration knob `checkpoint.resolve_threshold`'s own `_claude_configured_
window` already reads -- never the kit's own `MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS`
override, so this exercises the real resolver against a real, if lowered, client setting, not a
synthetic one. Growth per turn is deliberately small relative to the window (a first, coarser
attempt at the 100,000 minimum with ~40,000-token turns reached BOTH real compactions within the
very first two turns, each one jumping straight past the checkpoint threshold and the real
compaction point in the same turn, with no Stop hook call ever landing in between to observe the
crossing) -- finer turns give the Stop hook an actual chance to see occupancy between a
compaction's own post-size and the next compaction.

Real spend, authorized for this check specifically (the review's own "once the threshold is
right, show it at reasonable cost"). Real credentials, disposable repository, the memory store
isolated.

Run: python3 tests/memory_checkpoint_claude_real_compaction_twice.py
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
from memory import store  # noqa: E402


def make_big_file(path, approx_tokens):
    lines = []
    size = 0
    target_bytes = approx_tokens * 4
    i = 0
    while size < target_bytes:
        line = f'line {i}: the quick brown fox jumps over the lazy dog near the riverbank at dawn, {i * 7 % 997}\n'
        lines.append(line)
        size += len(line)
        i += 1
    path.write_text(''.join(lines))


def main():
    claude_bin = shutil.which('claude')
    if not claude_bin:
        print('SKIP: no installed `claude` binary on PATH')
        return

    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_claude_real_compaction_twice-'))
    workspace = work / 'workspace'
    workspace.mkdir()
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
    (workspace / 'docs').mkdir()
    (workspace / 'docs' / '.doc-profile').write_text('v9\n')

    recall_entry = ROOT / 'shared/scripts/session_recall.py'
    settings = {'hooks': {
        'Stop': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client claude'}]}],
        'SessionStart': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook SessionStart --client claude'}]}],
        'PreCompact': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook PreCompact --client claude'}]}],
    }}

    memory_home = work / 'memory-store'
    # This script drives real `claude --print` runs, a non-interactive invocation the
    # session-close headless gate (checkpoint.CLAUDE_HEADLESS_OPT_IN_ENV) would otherwise skip;
    # it is deliberately exercising the checkpoint path, so it opts in.
    env = dict(os.environ, MRCALL_KIT_MEMORY_HOME=str(memory_home),
               CLAUDE_CODE_AUTO_COMPACT_WINDOW='150000',
               MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT='on')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    env.pop('MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS', None)

    chunk_names = ('big1.txt', 'big2.txt', 'big3.txt')
    for name in chunk_names:
        make_big_file(workspace / name, 8_000)

    def project_conn():
        return store.open_project_db(str(workspace), env)

    instruction = 'Reply with only the last line of the text below, nothing else.\n\n'
    session_id = None
    turn = 0
    compactions_seen = 0
    max_turns = 40  # bounded: ~8k tokens/turn, two compactions near a 150k window, finer granularity for check 5
    for filename in (chunk_names * (max_turns // len(chunk_names) + 1))[:max_turns]:
        turn += 1
        print(f'--- turn {turn}: {filename} ---', file=sys.stderr)
        stdin_text = instruction + (workspace / filename).read_text()
        argv = [claude_bin, '--print', '--setting-sources', 'local', '--settings', json.dumps(settings),
                '--tools', '', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}']
        if session_id is not None:
            argv += ['--resume', session_id]
        result = subprocess.run(argv, env=env, cwd=workspace, capture_output=True, text=True,
                                timeout=180, input=stdin_text)
        print('exit=', result.returncode, 'answer=', result.stdout.strip()[:120], file=sys.stderr)
        if result.returncode != 0:
            print('stderr:', result.stderr[-2000:], file=sys.stderr)
            break
        conn = project_conn()
        try:
            if session_id is None:
                row = conn.execute("SELECT session_id FROM sessions WHERE client='claude' ORDER BY last_at DESC LIMIT 1").fetchone()
                session_id = row['session_id'] if row else None
            compactions = conn.execute(
                "SELECT count(*) AS n FROM compactions WHERE client='claude' AND session_id=?",
                (session_id,)).fetchone()['n']
            pending = conn.execute(
                "SELECT count(*) AS n FROM checkpoint_requests WHERE client='claude' AND session_id=?",
                (session_id,)).fetchone()['n']
        finally:
            conn.close()
        print(f'  store: session={session_id} requests={pending} compactions={compactions}', file=sys.stderr)
        if compactions > compactions_seen:
            compactions_seen = compactions
            print(f'Real compaction #{compactions_seen} observed.', file=sys.stderr)
        if compactions_seen >= 2:
            print('Two real compactions observed; stopping the loop.', file=sys.stderr)
            break

    conn = project_conn()
    try:
        requests_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM checkpoint_requests WHERE client='claude' AND session_id=? ORDER BY at", (session_id,))]
        checkpoint_rows = [dict(r) for r in conn.execute(
            "SELECT at, turn_id, context_tokens, missing_fields_json FROM checkpoints WHERE client='claude' AND session_id=? ORDER BY at",
            (session_id,))]
        compaction_rows = [dict(r) for r in conn.execute(
            "SELECT at, pre_tokens, post_tokens, model, window_size FROM compactions WHERE client='claude' AND session_id=? ORDER BY at",
            (session_id,))]
    finally:
        conn.close()
    print('checkpoint requests:', requests_rows)
    print('checkpoints:', checkpoint_rows)
    print('compactions:', compaction_rows)

    if len(compaction_rows) >= 2:
        first_compaction_at = compaction_rows[0]['at']
        second_compaction_at = compaction_rows[1]['at']
        before_first = [r for r in requests_rows if r['at'] < first_compaction_at]
        between = [r for r in requests_rows if first_compaction_at <= r['at'] < second_compaction_at]
        after_second = [r for r in requests_rows if r['at'] >= second_compaction_at]
        print(f'requests before 1st compaction: {len(before_first)}')
        print(f'requests between the two compactions (re-armed from the 1st): {len(between)}')
        print(f'requests at/after the 2nd compaction: {len(after_second)}')
        print('RE-ARMING ACROSS A REAL COMPACTION:',
              'CONFIRMED (at least one request recorded after the first real compaction, '
              're-armed from its post-compaction baseline)' if between or after_second
              else 'NOT SHOWN (no request recorded between or after the two real compactions)')
    else:
        print('RE-ARMING ACROSS A REAL COMPACTION: NOT SHOWN (fewer than two real compactions observed '
              f'in {turn} turns -- only {len(compaction_rows)})')
    print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
