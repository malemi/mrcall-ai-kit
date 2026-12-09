#!/usr/bin/env python3
"""Real-model, default-configuration check 3 (plan verification 3) on Claude Code: fill context
the cheap way (large file content piped as the whole prompt, never long generations) until the
session's own real compaction fires, and confirm the checkpoint was requested and recorded
before it, then that the session continues afterward.

Real spend, authorized for this check specifically. Real credentials (never the real home's own
`~/.claude/settings.json`: `--setting-sources local --settings <json>` adds the one hook without
reading or writing it), disposable repository, no threshold override -- the resolver's own real
default (400,000 tokens, `default-unconfirmed`) applies, and this check is what settles it.

Run: python3 tests/memory_checkpoint_claude_real_compaction.py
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

    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_claude_real_compaction-'))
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
              MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT='on')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    env.pop('MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS', None)

    for name, tokens in (('big1.txt', 150_000), ('big2.txt', 150_000), ('big3.txt', 150_000)):
        make_big_file(workspace / name, tokens)

    def project_conn():
        return store.open_project_db(str(workspace), env)

    instruction = 'Reply with only the last line of the text below, nothing else.\n\n'
    session_id = None
    turn = 0
    for filename in ('big1.txt', 'big2.txt', 'big3.txt') * 6:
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
            session_row = conn.execute(
                "SELECT last_context_tokens FROM sessions WHERE client='claude' AND session_id=?",
                (session_id,)).fetchone()
            pending = conn.execute(
                "SELECT count(*) AS n FROM checkpoint_requests WHERE client='claude' AND session_id=?",
                (session_id,)).fetchone()['n']
            checkpoints = conn.execute(
                "SELECT count(*) AS n FROM checkpoints WHERE client='claude' AND session_id=?",
                (session_id,)).fetchone()['n']
            compactions = conn.execute(
                "SELECT count(*) AS n FROM compactions WHERE client='claude' AND session_id=?",
                (session_id,)).fetchone()['n']
        finally:
            conn.close()
        print(f'  store: session={session_id} last_context_tokens={session_row["last_context_tokens"] if session_row else None} '
              f'requests={pending} checkpoints={checkpoints} compactions={compactions}', file=sys.stderr)
        if compactions > 0:
            print('Real compaction observed; stopping the loop.', file=sys.stderr)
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
    print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
