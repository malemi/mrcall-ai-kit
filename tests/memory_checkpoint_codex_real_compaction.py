#!/usr/bin/env python3
"""Real-model, default-configuration check 3 (plan verification 3) on Codex: fill context the
cheap way (large tool output, never long generations) until the session's own real compaction
fires, and confirm the checkpoint was requested and recorded before it, then that the session
continues afterward. Also records whether the after-compaction SessionStart/compact delivery
(M2) appears, and under what role, on the installed Codex 0.175.0.

Real spend, authorized for this check specifically. Isolated CODEX_HOME (a copied auth.json
only; the real ~/.codex/config.toml and hooks.json are never read or touched), disposable
repository, no threshold override -- the resolver's own real default applies.

Run: python3 tests/memory_checkpoint_codex_real_compaction.py
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'shared'))
from memory import store  # noqa: E402


def make_big_file(path, approx_tokens):
    # ~4 bytes/token for ordinary English-shaped text; varied lines so it is not a single
    # repeated run the tokenizer could collapse to far fewer tokens than its byte size implies.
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
    codex_bin = shutil.which('codex')
    if not codex_bin:
        print('SKIP: no installed `codex` binary on PATH')
        return
    real_auth = Path.home() / '.codex' / 'auth.json'
    if not real_auth.is_file():
        print('SKIP: no real Codex auth.json to copy')
        return

    work = Path(tempfile.mkdtemp(prefix='memory_checkpoint_codex_real_compaction-'))
    workspace = work / 'workspace'
    workspace.mkdir()
    subprocess.run(['git', 'init', '-q', str(workspace)], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '--allow-empty', '-m', 'init'], check=True)
    (workspace / 'docs').mkdir()
    (workspace / 'docs' / '.doc-profile').write_text('v9\n')

    codex_home = work / 'codex-home'
    codex_home.mkdir()
    shutil.copy2(real_auth, codex_home / 'auth.json')
    os.chmod(codex_home / 'auth.json', 0o600)
    recall_entry = ROOT / 'shared/scripts/session_recall.py'
    (codex_home / 'hooks.json').write_text(json.dumps({'hooks': {
        'Stop': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook Stop --client codex'}]}],
        'SessionStart': [{'hooks': [{'type': 'command', 'command': f'python3 "{recall_entry}" hook SessionStart --client codex'}]}],
    }}))
    # Default configuration for compaction itself: no model/threshold override at all. The one
    # exception, `tool_output_token_limit`, is not a compaction setting -- native D found Codex
    # truncates a shell tool's own output well below what a `token_count` event ever sees unless
    # this is raised, so the file-read trick this check's own docstring asks for ("fill context
    # the cheap way... large file reads or tool output") needs it raised to work at all; without
    # it, five real 150k-token `cat` turns left the session's own tracked occupancy flat near
    # 21k the whole time (confirmed: /tmp/memory_checkpoint_codex_real_compaction-h6r9i4xv).
    (codex_home / 'config.toml').write_text('approval_policy = "never"\ntool_output_token_limit = 2000000\n')

    memory_home = work / 'memory-store'
    # Codex's own checkpoint request is opt-in, off by default, since the lead decided it after
    # five real trials recorded zero compliance (docs/memory.md, "Real-model compliance"); this
    # script is the one that reached a real compaction and is the fifth of those five, so it
    # still sets the opt-in deliberately, at the real default threshold (no override below).
    env = dict(os.environ, CODEX_HOME=str(codex_home), MRCALL_KIT_MEMORY_HOME=str(memory_home),
               MRCALL_KIT_SESSION_MEMORY_CODEX_CHECKPOINT='on')
    env.pop('MRCALL_KIT_SESSION_MEMORY', None)
    env.pop('MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS', None)

    for name, tokens in (('big1.txt', 150_000), ('big2.txt', 150_000), ('big3.txt', 150_000)):
        make_big_file(workspace / name, tokens)
    subprocess.run(['git', '-C', str(workspace), 'add', '-A'], check=True)
    subprocess.run(['git', '-C', str(workspace), 'commit', '-q', '-m', 'fixtures'], check=True)

    def project_conn():
        return store.open_project_db(str(workspace), env)

    instruction = 'Reply with only the last line of the <stdin> block just given to you.'

    def first_argv():
        return [codex_bin, 'exec', '--json', '--skip-git-repo-check', '--sandbox', 'read-only',
                '--dangerously-bypass-hook-trust', '--cd', str(workspace), instruction]

    def resume_argv(session_id):
        # `exec resume` has neither `--sandbox` nor `--cd` (it inherits both from the session it
        # resumes, confirmed by its own `--help`). Its own `[PROMPT]` only gets the `<stdin>`-
        # block treatment `exec`'s top-level `--help` describes when invoked the FIRST time
        # (confirmed: a plain prompt argument alongside piped stdin on a RESUMED turn left the
        # stdin content out of the conversation entirely -- the stored user message was just the
        # instruction's own 69 bytes, not the file). `-` makes resume read the WHOLE prompt from
        # stdin instead, so the instruction is prepended into the SAME stream as the file,
        # confirmed native: occupancy actually grew (180,887 -> 350,605) once this was fixed.
        return [codex_bin, 'exec', 'resume', '--json', '--skip-git-repo-check',
                '--dangerously-bypass-hook-trust', session_id, '-']

    session_id = None
    turn = 0
    compaction_seen = False
    for filename in ('big1.txt', 'big2.txt', 'big3.txt') * 6:
        turn += 1
        print(f'--- turn {turn}: {filename} ---', file=sys.stderr)
        file_text = (workspace / filename).read_text()
        if session_id is None:
            argv = first_argv()
            stdin_text = file_text
        else:
            argv = resume_argv(session_id)
            stdin_text = instruction + '\n\n' + file_text
        result = subprocess.run(argv, env=env, cwd=workspace, capture_output=True, text=True,
                                timeout=180, input=stdin_text)
        last_tokens = 0
        for line in result.stdout.splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get('type') == 'thread.started':
                session_id = rec.get('thread_id')
            if rec.get('type') == 'turn.completed':
                last_tokens = rec.get('usage', {}).get('input_tokens', 0)
            if 'compact' in json.dumps(rec).lower():
                compaction_seen = True
        print(f'exit={result.returncode} input_tokens={last_tokens} compaction_seen_so_far={compaction_seen}',
              file=sys.stderr)
        if result.returncode != 0:
            print('stderr:', result.stderr[-2000:], file=sys.stderr)
        conn = project_conn()
        try:
            pending = conn.execute(
                "SELECT count(*) AS n FROM checkpoint_requests WHERE client='codex' AND session_id=?",
                (session_id,)).fetchone()['n']
            checkpoints = conn.execute(
                "SELECT count(*) AS n FROM checkpoints WHERE client='codex' AND session_id=?",
                (session_id,)).fetchone()['n']
            compactions = conn.execute(
                "SELECT count(*) AS n FROM compactions WHERE client='codex' AND session_id=?",
                (session_id,)).fetchone()['n']
        finally:
            conn.close()
        print(f'  store: requests={pending} checkpoints={checkpoints} compactions={compactions}', file=sys.stderr)
        if compactions > 0:
            print('Real compaction observed; stopping the loop.', file=sys.stderr)
            break

    conn = project_conn()
    try:
        session_row = conn.execute(
            "SELECT last_context_tokens, last_context_window FROM sessions WHERE client='codex' AND session_id=?",
            (session_id,)).fetchone()
        requests_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM checkpoint_requests WHERE client='codex' AND session_id=? ORDER BY at", (session_id,))]
        checkpoint_rows = [dict(r) for r in conn.execute(
            "SELECT at, turn_id, context_tokens, missing_fields_json FROM checkpoints WHERE client='codex' AND session_id=? ORDER BY at",
            (session_id,))]
        compaction_rows = [dict(r) for r in conn.execute(
            "SELECT at, pre_tokens, post_tokens, model, window_size FROM compactions WHERE client='codex' AND session_id=? ORDER BY at",
            (session_id,))]
        delivery_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM after_compaction_deliveries WHERE client='codex' AND session_id=?", (session_id,))]
    finally:
        conn.close()
    print('session row:', dict(session_row) if session_row else None)
    print('checkpoint requests:', requests_rows)
    print('checkpoints:', checkpoint_rows)
    print('compactions:', compaction_rows)
    print('after-compaction deliveries:', delivery_rows)

    rollout = None
    for p in (codex_home / 'sessions').rglob(f'*{session_id}*.jsonl'):
        rollout = p
    print('rollout:', rollout)
    print('Evidence: ' + str(work))


if __name__ == '__main__':
    main()
