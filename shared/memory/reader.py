"""The reader interface `shared/memory/importer.py` uses for every client.

A reader module is named for its client (`claude_reader`, `codex_reader`, `opencode_reader`,
each inside `shared/memory/`) and exposes the three functions below. `shared/memory/importer.py`
is the only caller; a reader never writes to the client's own store, never starts a process
except the `zstd` program a compressed Codex rollout needs, and never opens a file it does not
own (checked by ownership and type before any read).

    CLIENT = "claude" | "codex" | "opencode"            # module-level constant

    discover_session_files(env=os.environ) -> Iterator[SessionFile]
        Every root session file the client's own store holds, honouring the client's own
        relocation variables (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `XDG_DATA_HOME`,
        `XDG_STATE_HOME`) and otherwise `$HOME`; a subagent's own file is not a root session.
        A file the reader cannot even stat or whose owner is not the caller is still yielded,
        with `SessionFile.unreadable` set to why: nothing is skipped silently. Order is not
        significant; the importer sorts what it needs sorted.

    read_session(session_file, cursor) -> ScanResult
        Reads what `session_file.path` gained since `cursor` (`None` on a session's first read).
        Deterministic: the same bytes always yield the same messages, turns and compactions, and
        the same new cursor, so a rebuild from the same files matches byte for byte. An
        unparsable record is skipped and counted in `ScanResult.findings`, never raised; a
        genuine ownership/type refusal on the path itself raises `ReaderError`. Ordinary
        truncation of a live file's last line is not a finding. The reader opens a compressed
        Codex rollout (`.jsonl.zst`) itself, through the `zstd` program, read-only.

    read_prompt_history(env=os.environ) -> Iterator[PromptEntry]
        Every entry the client's own prompt history holds, for every project, oldest first.
        `PromptEntry.session_id` and `.at` are set where the client's history carries them
        (Claude Code, Codex); left `None` where it does not (OpenCode), and the importer then
        matches by text alone. An entry the client itself marks as a draft never sent, or an
        image placeholder, is yielded with `is_draft` or `is_placeholder` set, never silently
        dropped, so the importer can tell "no prompt here" from "a prompt the history does not
        explain".

Shapes (plain tuples of built-in types; no reader constructs a `sqlite3` row or touches a store):

    SessionFile    = (path, client, session_id, working_dir, front_end, model, unreadable)
                     `unreadable` is `None` or a short reason string.
    ScanResult     = (cursor, messages, turns, compactions, findings)
    Message        = (id, turn_id, at, text, client_marked_origin, prompt_source)
                     `client_marked_origin` is one of "typed", "injected", "inter_agent", or
                     `None` when the client marks nothing for this record (the origin rule then
                     falls through to the prompt-history match). `prompt_source` is whatever
                     short tag the client itself attaches (e.g. Claude's `promptSource`), or
                     `None`.
    Turn           = (id, started_at, ended_at, final_answer, files, commands)
                     `files` and `commands` are lists of strings (a changed path, a run command
                     line), in first-seen order, a subagent's own folded into its parent turn
                     where the client's files attribute them deterministically; `[]` otherwise,
                     never `None`.
    Compaction     = (at, trigger, pre_tokens, post_tokens, model, window)
    PromptEntry    = (client, session_id, at, text, is_draft, is_placeholder)
    Finding        = (path, kind, detail, at)

`ReaderError` is the one exception a reader raises; the importer reports it as a finding and
continues with the other files.

    session_meta(cursor) -> (working_dir, model, front_end)
        Optional. What the reader's own cursor dict learned about the session as it scanned, for
        `store.upsert_session`. A reader that already fills these in `SessionFile` at discovery
        time may omit this function; the importer calls it only when present.
"""
from collections import namedtuple


class ReaderError(RuntimeError):
    """An owned/typed-file problem found while discovering or reading a client's store."""


SessionFile = namedtuple('SessionFile', 'path client session_id working_dir front_end model unreadable')
ScanResult = namedtuple('ScanResult', 'cursor messages turns compactions findings')
Message = namedtuple('Message', 'id turn_id at text client_marked_origin prompt_source')
Turn = namedtuple('Turn', 'id started_at ended_at final_answer files commands')
Turn.__new__.__defaults__ = ([], [])  # files, commands default to empty for a reader built before this grew
Compaction = namedtuple('Compaction', 'at trigger pre_tokens post_tokens model window')
PromptEntry = namedtuple('PromptEntry', 'client session_id at text is_draft is_placeholder')
Finding = namedtuple('Finding', 'path kind detail at')


def session_file(path, client, session_id, working_dir=None, front_end=None, model=None, unreadable=None):
    return SessionFile(str(path), client, session_id, working_dir, front_end, model, unreadable)


def finding(path, kind, detail, at=None):
    return Finding(str(path), kind, detail, at)
