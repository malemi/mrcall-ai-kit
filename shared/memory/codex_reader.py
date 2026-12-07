"""Codex rollout and prompt-history reader (reader interface in reader.py).

Reading messages, turns, files, commands and compactions from rollout files is new code: the
Codex supervision transport reads live messages through the app-server, not from the rollout
(design contract, section 2). This reader re-reads the whole file on every call rather than
resuming from a byte offset, unlike the Claude reader: `shared/memory/importer.py` only calls it
for a file whose size or inode changed since the last import, so the cost falls on a changed
file, not on every import, and a rollout is at most a few MB. A compressed `.jsonl.zst` rollout
is decompressed into memory through the `zstd` program and read the same way.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import time
import subprocess

from . import paths
from .reader import ReaderError, ScanResult, Message, Turn, Compaction, PromptEntry, session_file


CLIENT = 'codex'
# The TUI writes a complete prompt history; `exec` and app-server clients write none at all.
# That makes Codex a "complete history" client under the origin rule's rule 4: an unmatched
# message on any front end is `unknown`, never promoted by rule 5's post-activation fallback.
COMPLETE_HISTORY = True
TEXT_KINDS = ('input_text', 'output_text', 'text')
TOOL_CALL_TYPES = ('custom_tool_call', 'function_call', 'local_shell_call')
# This installation's tool surface wraps every shell command inside a JS `exec` call
# (`tools.exec_command({cmd:"...", ...})`); a `cmd` string is the closest deterministic text to
# "the command it ran" available without executing the JS. File paths an edit touched are not
# separable from an arbitrary shell command this way, so `commands` is populated and `files`
# stays empty for Codex: a stated limit (see the report).
EXEC_CMD = re.compile(r'cmd\s*:\s*(["\'])((?:\\.|(?!\1).)*)\1')


def _commands_in(call):
    name = call.get('name')
    if name == 'exec':
        text = call.get('input')
        if isinstance(text, str):
            return [match.group(2).encode().decode('unicode_escape') for match in EXEC_CMD.finditer(text)]
        return []
    command = call.get('command') or call.get('arguments')
    if isinstance(command, list) and all(isinstance(part, str) for part in command):
        return [' '.join(command)]
    if isinstance(command, str):
        try:
            parsed = json.loads(command)
            value = parsed.get('command') if isinstance(parsed, dict) else None
            if isinstance(value, list):
                return [' '.join(str(part) for part in value)]
            if isinstance(value, str):
                return [value]
        except ValueError:
            pass
    return []


def _load_session_scan():
    source = Path(__file__).resolve().parents[1] / 'session_scan.py'
    spec = importlib.util.spec_from_file_location('ai_kit_session_scan', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_scan = _load_session_scan()


def _thread_id_from_name(name):
    stem = name[:-len('.jsonl.zst')] if name.endswith('.jsonl.zst') else name[:-len('.jsonl')]
    return stem[-36:]


def _first_line(path):
    """The first line only, without decompressing the rest of a `.zst` rollout."""
    if path.name.endswith('.zst'):
        proc = subprocess.Popen(['zstd', '-dc', '--', str(path)], stdout=subprocess.PIPE)
        try:
            line = proc.stdout.readline()
        finally:
            proc.stdout.close()
            proc.terminate()
            proc.wait(timeout=5)
        return line
    with open(path, 'rb') as handle:
        return handle.readline()


def _is_worker_rollout(path):
    """A worker/subagent rollout's own `session_meta.id` differs from its `session_id` (the root's)."""
    try:
        record = json.loads(_first_line(path))
    except (ValueError, OSError, subprocess.SubprocessError):
        return False
    if not isinstance(record, dict) or record.get('type') != 'session_meta':
        return False
    payload = record.get('payload') or {}
    own_id, parent_id = payload.get('id'), payload.get('session_id')
    return bool(own_id and parent_id and own_id != parent_id)


def discover_session_files(env=None, deadline=None):
    """`deadline`, a `time.monotonic()` value, bounds discovery itself: the worker-rollout check
    below spawns `zstd` per compressed file, which a budgeted caller (the startup slice) must be
    able to cut short before it, not only between the entries this generator yields."""
    env = os.environ if env is None else env
    root = paths.codex_home(env) / 'sessions'
    if not root.is_dir():
        return
    for day_dir in sorted(root.glob('*/*/*')):
        if deadline is not None and time.monotonic() > deadline:
            return
        if not day_dir.is_dir():
            continue
        names = sorted(entry.name for entry in day_dir.iterdir()
                       if entry.name.startswith('rollout-') and (entry.name.endswith('.jsonl') or entry.name.endswith('.jsonl.zst')))
        for name in names:
            if deadline is not None and time.monotonic() > deadline:
                return
            path = day_dir / name
            session_id = _thread_id_from_name(name)
            try:
                info = path.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                    yield session_file(path, CLIENT, session_id, unreadable='ownership/type refused')
                    continue
            except OSError as error:
                yield session_file(path, CLIENT, session_id, unreadable=str(error))
                continue
            if _is_worker_rollout(path):
                continue
            yield session_file(path, CLIENT, session_id)


def _read_bytes(path):
    path = Path(path)
    try:
        info = path.lstat()
        if not stat.S_ISREG(path.stat().st_mode) or info.st_uid != os.getuid():
            raise ReaderError('Codex rollout ownership/type refused: ' + str(path))
    except OSError as error:
        raise ReaderError('Codex rollout unreadable: ' + str(path) + ': ' + str(error)) from error
    if path.name.endswith('.zst'):
        try:
            result = subprocess.run(['zstd', '-dc', '--', str(path)], capture_output=True, check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            raise ReaderError('zstd decompression failed for ' + str(path) + ': ' + str(error)) from error
        return result.stdout
    return path.read_bytes()


def _text_of(content):
    if not isinstance(content, list):
        return ''
    return '\n'.join(block.get('text', '') for block in content
                     if isinstance(block, dict) and block.get('type') in TEXT_KINDS and isinstance(block.get('text'), str))


def read_session(entry, cursor):
    data = _read_bytes(entry.path)
    meta = {'cwd': None, 'model': None, 'front_end': None, 'session_id': entry.session_id}
    turns_map = {}
    messages = []
    compactions = []
    findings = []
    current_turn = None
    last_usage_total = None
    pending_compaction = None
    for number, line in enumerate(data.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            findings.append({'path': entry.path, 'kind': 'unparsable-line', 'detail': f'line {number}', 'at': None})
            continue
        if not isinstance(record, dict):
            continue
        kind = record.get('type')
        at = _scan.parse_timestamp(record.get('timestamp'))
        payload = record.get('payload') if isinstance(record.get('payload'), dict) else {}
        if kind == 'session_meta':
            meta['cwd'] = payload.get('cwd') or meta['cwd']
            session_id = payload.get('session_id') or payload.get('id')
            if isinstance(session_id, str):
                meta['session_id'] = session_id
            source = payload.get('source')
            originator = payload.get('originator')
            meta['front_end'] = originator or source or meta['front_end']
        elif kind == 'event_msg' and payload.get('type') == 'thread_settings_applied':
            settings = payload.get('thread_settings') if isinstance(payload.get('thread_settings'), dict) else {}
            meta['model'] = settings.get('model') or meta['model']
        elif kind == 'token_usage_record':
            total = (payload.get('thread_token_usage') or {}).get('total_tokens')
            if isinstance(total, (int, float)):
                last_usage_total = total
                if pending_compaction is not None and pending_compaction['post_tokens'] is None:
                    pending_compaction['post_tokens'] = total
                    pending_compaction = None
        elif kind == 'compacted':
            compaction = {'at': at, 'trigger': None, 'pre_tokens': last_usage_total, 'post_tokens': None}
            compactions.append(compaction)
            pending_compaction = compaction
        elif kind == 'response_item' and payload.get('type') in TOOL_CALL_TYPES:
            # Keyed by the triggering user message's own id, the same turn_id every message and
            # turn here uses; the item's own metadata turn_id is a different namespace and would
            # create a turn no message ever points to.
            if current_turn is not None:
                turn = turns_map.setdefault(current_turn, {'started_at': at, 'ended_at': at, 'final_answer': None, 'commands': []})
                turn.setdefault('commands', []).extend(_commands_in(payload))
                turn['ended_at'] = at
        elif kind == 'response_item':
            role = payload.get('role')
            msg_id = payload.get('id')
            text = _text_of(payload.get('content'))
            kinds = payload.get('content_item_kinds')
            if role == 'user':
                marked = None
                if isinstance(kinds, list) and kinds and any(item not in ('user.text', 'user.image') for item in kinds):
                    marked = 'injected'
                current_turn = msg_id
                turns_map.setdefault(msg_id, {'started_at': at, 'ended_at': at, 'final_answer': None})
                messages.append(Message(msg_id, msg_id, at, text, marked, None))
            elif role == 'assistant' and current_turn is not None:
                turn = turns_map.setdefault(current_turn, {'started_at': at, 'ended_at': at, 'final_answer': None})
                turn['ended_at'] = at
                if text.strip():
                    turn['final_answer'] = text
    turns = [Turn(turn_id, info['started_at'], info['ended_at'], info['final_answer'], [], info.get('commands', []))
             for turn_id, info in turns_map.items()]
    compaction_objs = [Compaction(record['at'], record['trigger'], record['pre_tokens'], record['post_tokens'], meta['model'], None)
                       for record in compactions]
    new_cursor = {'offset': len(data), 'session_id': meta['session_id'], 'cwd': meta['cwd'],
                  'model': meta['model'], 'front_end': meta['front_end']}
    return ScanResult(new_cursor, messages, turns, compaction_objs, findings)


def session_meta(cursor):
    """Working directory, model and front end this scan observed, for `store.upsert_session`."""
    cursor = cursor or {}
    return cursor.get('cwd'), cursor.get('model'), cursor.get('front_end')


def read_prompt_history(env=None):
    env = os.environ if env is None else env
    path = paths.codex_home(env) / 'history.jsonl'
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ReaderError('Codex prompt history ownership/type refused: ' + str(path))
    except FileNotFoundError:
        return
    with open(path, 'rb') as stream:
        for line in stream:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if not isinstance(item, dict):
                continue
            text = item.get('text')
            if not isinstance(text, str):
                continue
            ts = item.get('ts')
            at = float(ts) if isinstance(ts, (int, float)) else None
            session_id = item.get('session_id')
            yield PromptEntry(CLIENT, session_id if isinstance(session_id, str) else None, at, text, False, False)
