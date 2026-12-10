"""M3: the checkpoint request, its delimited hand-off, and the per-client threshold.

Design contract (docs/briefs/2026-12-06-session-recall.md, "The checkpoint";
docs/execution-plans/2026-12-06-session-recall.md, milestone M3). Three things live here,
deliberately client-agnostic so a hook or the OpenCode plugin only ever asks this module a
plain arithmetic question and prints what it is given back:

- the request text, opening with the kit's own `checkpoint-request` envelope (already a
  recognised kind in `origin.ENVELOPE_KINDS`, so a client that stores this text as a `user`-role
  record -- Claude Code's and Codex's own Stop-continuation, section "Wiring" below -- is never
  misread as the operator's own message);
- `extract_checkpoint`, the delimited-block reader `importer.py` runs over every turn's own
  final answer, on every client alike, whether the hand-off arrived as a continuation turn
  (Claude, Codex) or inside the model's ordinary reply to an injected system part (OpenCode);
- `resolve_threshold`, half of "the context size at which the client compacts automatically:
  the model's window, or the client's own automatic-compaction point when that is lower" (brief),
  from each client's own documented override and default, or the kit's own explicit override.

Wiring (one paragraph, because the "why here and not there" is a recorded M3 decision, not an
accident): the plan named `claude/scripts/reread-hook.py` and the continuation in
`shared/scripts/auto_av.py` as the extension points. Both still demonstrate the one proprietary
technique this milestone actually needs -- a Stop hook that returns `{"decision": "block",
"reason": ...}` once and never twice, reading the client's own `stop_hook_active` replay flag to
know which pass it is in. Literally extending either file was rejected: `reread-hook.py` is
`/sc`'s own feature, with its own flags and docs, and mixing an unrelated arithmetic trigger into
it breaks the one-feature-per-file boundary `register.py`'s "the kit owns the groups it wrote"
already keeps; `auto_av.py` is RETIRED (its own `hook()` is dead code, never called from `main`)
specifically because its decision was a model call classifying free text, which milestone M3's
own design explicitly rejects for the checkpoint trigger ("A model call to decide when to act").
Resurrecting either file's own logic would reintroduce exactly what was rejected. So this module
holds the new arithmetic and text, and `shared/scripts/session_recall.py`'s own `_do_hook` --
already the one place Claude's and Codex's registered `Stop` hook calls into (`register.py`'s
`claude_events()`/`CODEX_EVENTS`) -- calls it, reusing the proven block-once-on-`stop_hook_active`
technique directly rather than through either retired/unrelated file.
"""
from __future__ import annotations

import json
import os
import re
import time

from . import paths, store


ENVELOPE_KIND = 'checkpoint-request'

HANDOFF_FIELDS = ('Goal', 'Constraints', 'Decided', 'Rejected', 'State', 'Next', 'Ask')

_OPEN_DELIM = '===MRCALL-CHECKPOINT-BEGIN==='
_CLOSE_DELIM = '===MRCALL-CHECKPOINT-END==='
_BLOCK_RE = re.compile(re.escape(_OPEN_DELIM) + r'\n(.*?)\n' + re.escape(_CLOSE_DELIM), re.DOTALL)

# Native D (M3 continuation): Codex wraps a Stop hook's own `reason` text in `<hook_prompt
# hook_run_id="...">`, HTML-escaping its content before delivery (`<` becomes `&lt;`, and so on).
# The first version of this text used `<<<`/`>>>` delimiters and `<...>` placeholders; a real
# Codex trial received them already escaped (`&lt;&lt;&lt;MRCALL-CHECKPOINT`) and answered the
# turn without acting on the request at all. Neither delimiter nor placeholder below uses `<`,
# `>` or `&`, so nothing in this text is ever altered by that -- or any other client's -- own
# escaping, and the request never reads as already-escaped markup quoted for reference rather
# than a live instruction.
# Native D, continued: three wordings were tried natively against a real Codex session, this
# "completion" framing included, none producing a recorded checkpoint there (docs/memory.md,
# "Real-model compliance"); the SAME framing, on a real Claude Code session, produced a
# complete, correctly delimited hand-off on every one of four real crossings in one long
# session. Kept as the shipped wording on that evidence; Codex's own non-compliance is recorded
# as a client limitation, not chased with a fourth wording.
REQUEST_TEXT = (
    f'<mrcall-kit-memory kind="{ENVELOPE_KIND}">\n'
    'Your last response is not finished yet: the required checkpoint has not been performed. '
    'This turn cannot complete until you have also written your own hand-off, in the router\'s '
    'fixed format, inside the exact delimiters below, with nothing else on their two lines. '
    'Continue now and include it:\n\n'
    f'{_OPEN_DELIM}\n'
    '## Hand-off\n'
    '- Goal: (the operator\'s request, in the operator\'s own words)\n'
    '- Constraints: (every instruction that narrows the solution space)\n'
    '- Decided: (what was settled, and what it turned on)\n'
    '- Rejected: (what was considered and ruled out, with the reason)\n'
    '- State: (what is done, half-done, untouched)\n'
    '- Next: (the immediate next action)\n'
    '- Ask: (what needs the operator, and nothing that does not)\n'
    f'{_CLOSE_DELIM}\n\n'
    'This writes to the private record only, never to a tracked file, and answers the question '
    'just asked exactly as you were about to. Then continue exactly where you left off.\n'
    '</mrcall-kit-memory>'
)


def extract_checkpoint(text):
    """`(body, missing_fields)` for the first delimited block in `text`, or `(None, None)` when
    no exact `_OPEN_DELIM`/`_CLOSE_DELIM` pair is present at all -- never a loose, undelimited
    match: "the reader extracts the block by its exact delimiters" (design contract). `missing_fields`
    lists which of `HANDOFF_FIELDS` the block's own lines do not open with (`- Field:`), each
    checked independently so a partial hand-off is still stored, with its gaps named, rather than
    discarded outright.
    """
    if not isinstance(text, str):
        return None, None
    match_obj = _BLOCK_RE.search(text)
    if not match_obj:
        return None, None
    body = match_obj.group(1).strip('\n')
    # Milestone review 1, finding 5: `\s` matches a newline too, so a bare `[ \t]*` (never `\s*`)
    # between the dash and the field name is what keeps this a same-line check -- the same class
    # of bug `_FIELD_LINE_RE` below had at the colon.
    missing = [field for field in HANDOFF_FIELDS
               if not re.search(r'(?m)^-[ \t]*' + re.escape(field) + r'[ \t]*:', body)]
    return body, missing


# --- Checkpoint validity (plan M4, "First deliverable: continuity into a new session") --------
#
# "A block counts as a checkpoint when its fields carry text of their own. A block whose fields
# are empty, are placeholders, or repeat the format's own field descriptions is not one: a
# session that quotes the format leaves no checkpoint. The rule reads the block alone, as the
# session file holds it, so a rebuild yields the same checkpoints ... One shared check applies
# it wherever a checkpoint is read: this text, the after-compaction one, the re-arming
# arithmetic and `recall status`. No stored row is deleted."
#
# `extract_checkpoint`'s own `missing_fields` only checks that a field's own line is PRESENT
# (`- Field: ...`); it says nothing about whether the text after the colon is real. A session
# that pastes `REQUEST_TEXT`'s own template back verbatim, or writes a bare "..." for every
# field, produces a block with every field's own line present -- no `missing_fields` at all --
# yet carries no hand-off. This is the one shared function every reader calls instead of
# re-deriving validity itself: `_latest_mark` below (re-arming), `slices.after_compaction_slice`,
# `recall status` and `recall resume` (`session_recall.py`). It is applied at READ time against
# the row's own stored `text` (exactly what `extract_checkpoint` already returns as `body`) --
# never at write time, and `importer.py` still stores every extracted block, missing fields or
# placeholder fields alike, with `missing_fields_json` naming only the PRESENT/ABSENT gap it has
# always named: no stored row is ever deleted or rewritten because of this rule.

# A field's own value is the rest of its `- Field:` line (group 1) plus every line directly
# after it that is itself indented -- a real hand-off can write `- Constraints:` with nothing on
# that line and list the actual content as indented sub-bullets underneath (`  - one\n  - two`)
# rather than cramming it onto one line; group 2 captures that whole indented block, stopping at
# the first line with no leading whitespace at all (never crossing into the NEXT field's own
# `- Field:` line, which always starts at column 0). `[ \t]*`/`[ \t]+` -- horizontal whitespace
# only, never `\s`, which also matches a newline -- is what keeps an empty field (one with
# neither same-line text nor an indented continuation) reading as empty rather than silently
# picking up whatever follows it.
_FIELD_LINE_RE = {
    field: re.compile(r'(?m)^-[ \t]*' + re.escape(field) + r'[ \t]*:[ \t]*(.*)$((?:\n[ \t]+.*)*)')
    for field in HANDOFF_FIELDS
}


def _normalize(text):
    return re.sub(r'\s+', ' ', text).strip().lower()


# The exact placeholder text `REQUEST_TEXT`'s own template shows the model for each field,
# normalised once here rather than at every check -- so a session that returns the template
# unfilled, word for word or with only whitespace/case changed, is caught as not a hand-off.
_FIELD_PLACEHOLDER_TEXT = {
    'Goal': "(the operator's request, in the operator's own words)",
    'Constraints': "(every instruction that narrows the solution space)",
    'Decided': "(what was settled, and what it turned on)",
    'Rejected': "(what was considered and ruled out, with the reason)",
    'State': "(what is done, half-done, untouched)",
    'Next': "(the immediate next action)",
    'Ask': "(what needs the operator, and nothing that does not)",
}
_FIELD_PLACEHOLDER_NORM = {field: _normalize(text) for field, text in _FIELD_PLACEHOLDER_TEXT.items()}

# A bare, generic placeholder a model might write instead of the template's own words -- "the
# format's own field descriptions" is one named case in the plan; an empty or elliptical field is
# the other ("empty, ... placeholders such as '...'"). `none` and `n/a` are deliberately NOT
# here, in any case and with or without a trailing period: "nothing was rejected" and "nothing
# needs the operator" are real, legitimate answers to `Rejected`/`Ask`, never fillers, whether or
# not a real session has happened to write exactly that word yet.
_GENERIC_PLACEHOLDER_NORM = {'', '...', '…', '.', '-', '–', '—', 'tbd'}


def field_values(body):
    """`{field: raw text}` for every `HANDOFF_FIELDS` member whose own `- Field:` line is present
    in `body`, matched the same way `extract_checkpoint`'s own `missing` check already matches a
    line. The value is the line's own tail PLUS any indented continuation lines directly below
    it (`_FIELD_LINE_RE`'s own group 2), so a field written as a bare heading with its real
    content in indented sub-bullets underneath still reads as non-empty. A field absent from
    `body` entirely is simply absent from this dict."""
    values = {}
    for field in HANDOFF_FIELDS:
        match_obj = _FIELD_LINE_RE[field].search(body)
        if match_obj:
            values[field] = (match_obj.group(1) + match_obj.group(2)).strip()
    return values


def _field_has_content(field, value):
    """`False` when `value` is empty, a bare/generic placeholder, or the template's own field
    description repeated verbatim (whitespace- and case-insensitive) -- the plan's own wording:
    "not empty, not placeholders such as '...', not the format's own field descriptions"."""
    normalized = _normalize(value)
    if normalized in _GENERIC_PLACEHOLDER_NORM:
        return False
    if normalized == _FIELD_PLACEHOLDER_NORM.get(field):
        return False
    return True


def invalid_fields(body):
    """Every `HANDOFF_FIELDS` member that is missing, empty, a generic placeholder, or the
    template's own description for that field -- the superset of `extract_checkpoint`'s own
    `missing_fields` the validity rule actually needs. `body is None` names every field."""
    if body is None:
        return list(HANDOFF_FIELDS)
    values = field_values(body)
    return [field for field in HANDOFF_FIELDS
            if field not in values or not _field_has_content(field, values[field])]


def is_valid_checkpoint(body):
    """The one shared validity check (plan M4): `True` only when every field carries text of its
    own. Reads `body` alone -- exactly what the `checkpoints.text` column stores -- so every
    reader (this module's own re-arming, `slices.py`, `session_recall.py`'s `recall status` and
    `recall resume`) agrees without recomputing anything beyond this, and a rebuild that
    re-derives the same stored text yields the same verdict every time."""
    return body is not None and not invalid_fields(body)


def latest_valid_checkpoint(conn, client, session_id, require_tokens=False):
    """`(at, context_tokens, text)` of the most recent row of `checkpoints` for this session
    whose own `text` passes `is_valid_checkpoint` -- the one shared accessor every reader uses
    instead of re-deriving validity itself. `(None, None, None)` when none exists (including a
    session with only placeholder/quoted-format rows).

    `require_tokens=True` (`_latest_mark`'s own re-arming baseline, the one caller that needs a
    USABLE number, not only a displayable hand-off) additionally skips a valid row whose own
    `context_tokens` is `NULL` and keeps looking further back for one that carries a number --
    never stopping at the newest valid row regardless, which would otherwise make the baseline
    silently fall back to raw occupancy (as if no checkpoint existed at all) the moment the
    single newest valid row happens to have no recorded token count, even though an EARLIER
    valid one does."""
    for row in conn.execute(
            'SELECT at, context_tokens, text FROM checkpoints WHERE client=? AND session_id=? '
            'ORDER BY at DESC', (client, session_id)).fetchall():
        if not is_valid_checkpoint(row['text']):
            continue
        if require_tokens and row['context_tokens'] is None:
            continue
        return row['at'], row['context_tokens'], row['text']
    return None, None, None


def valid_checkpoint_times(conn, client, session_id):
    """Every `at` in `checkpoints` for this session whose own `text` is a valid checkpoint,
    newest first -- what `recall status --audit`'s own gap-finding needs without re-deriving
    validity itself."""
    return [row['at'] for row in conn.execute(
        'SELECT at, text FROM checkpoints WHERE client=? AND session_id=? ORDER BY at DESC',
        (client, session_id)).fetchall() if is_valid_checkpoint(row['text'])]


# --- Threshold resolution -----------------------------------------------------------------

# Bounds confirmed against the installed 2.1.323 CLI's own `--autocompact` help text (100k-1M
# tokens).
#
# The default WINDOW below was re-derived, milestone review of M3, finding B1: the single
# piped-growth session this constant previously rested on (four prompts of ~250,000 tokens
# each, compacting at 998,928) grew in steps too coarse to locate the real trigger anywhere
# inside (749,952, 998,928] -- it could not show the default was safe, only that it had not yet
# been proven unsafe. The brief's own rule ("The checkpoint") is that the threshold is never
# above the size at which the client may compact on its own; plan M2 check 9 names the observed
# compaction sizes as "the reference for M3's resolver". So the real reference is the compaction
# sizes this machine's own stores already hold, read read-only with sqlite3 in mode=ro (never
# the real client configuration):
#     hb: 27 automatic compactions, 20 below 450,000
#     mrcall-ai-kit: 15 automatic compactions, 9 below 450,000
#     octopus: 1 automatic compaction, at 222,316
# 43 automatic compactions in total; the smallest is 202,575 (model claude-fable-5-2), with
# several more in the low 200,000s (207,688; 207,886; 210,543; 214,971; 216,961; 222,316;
# 222,813...). No per-compaction `window_size` is recorded by any of the three readers today, so
# there is no client-reported window to prefer here; this default is the fallback the brief
# itself anticipates ("or from the lowest size at which the client may compact"). WINDOW is set
# to 200,000 -- the largest round number still below the smallest real compaction -- giving a
# THRESHOLD (window // 2) of 100,000: comfortably below half of even the smallest real reading
# (101,287), with a 102,575-token margin to the smallest compaction itself to allow for the
# one-response lag between the hand-off firing and the model's own next turn landing. Against
# all 43 real automatic compactions this machine holds, a checkpoint at 100,000 tokens precedes
# every one of them by at least 102,575 tokens.
CLAUDE_WINDOW_MIN = 100_000
CLAUDE_WINDOW_MAX = 1_000_000
CLAUDE_DEFAULT_WINDOW = 200_000  # derived from 43 real automatic compactions; see docs/memory.md.

# Codex: `model_post_turn_compact_threshold_percent` (confirmed present in the installed 0.175.0
# binary's own strings) defaults to 90% of the model's context window unless
# `model_auto_compact_token_limit` configures a lower absolute limit (brief, M1 design table).
CODEX_DEFAULT_PERCENT = 0.90

# OpenCode: "the model limit less a 10% buffer" (brief, M1 design table); unconfirmed per-model
# by a native probe at the time this module was written.
OPENCODE_DEFAULT_BUFFER = 0.10

OVERRIDE_ENV = 'MRCALL_KIT_SESSION_MEMORY_THRESHOLD_TOKENS'

# Milestone review of M3, finding B3a: this module used to read `MRCALL_KIT_SESSION_MEMORY`
# itself, the SAME variable the opt-in model router's own `router-hook.py` already defines as
# its own, unrelated off-switch ("a scheduled headless run ... sets MRCALL_KIT_SESSION_MEMORY=
# off in its environment and gets no [router shared-memory] output either" -- that hook's own
# docstring; README.md "Model router", docs/model-router.md). The operator's real
# ~/.claude/settings.json sets exactly that variable to "off" for the router's own reason, and
# every real Claude Code session and its hooks inherit it -- so the checkpoint, reusing the same
# name, was silently off in every real session on this machine, for a reason that had nothing to
# do with the checkpoint at all. The two features are unrelated (the plan's own "Out of scope"
# says the router's file "stays as it is"), so the checkpoint gets its own, dedicated variable
# here, read by nothing else in this repository.
CHECKPOINT_OFF_ENV = 'MRCALL_KIT_SESSION_MEMORY_CHECKPOINT'

# Lead decision, 2026-12-09, before the M3 milestone review: of the real trials run across this
# milestone, two still have their evidence retained on disk -- one single-exchange trial against
# the shipped wording, and the real default-configuration compaction session (two requests) --
# and both recorded zero compliance (three requests total, none answered); the other wordings'
# own evidence is no longer retained, so they are unverifiable rather than confirmed either way
# (docs/memory.md, "Real-model compliance"). The two retained trials are enough on their own for
# this decision: asking anyway would cost the operator one real extra turn per crossing and
# record nothing. The code path stays, deliberately: the arithmetic, the request text and the
# extraction are exactly what a future Codex version, or a different delivery point, would need,
# and `recall status` can still show the resolved threshold for Codex even while this keeps it
# from ever firing. Off by default; this one env var is the only way to turn it on, and turning
# it on does not change the compliance finding above.
CODEX_CHECKPOINT_OPT_IN_ENV = 'MRCALL_KIT_SESSION_MEMORY_CODEX_CHECKPOINT'

# Lead decision, 2026-12-09, milestone review of M3 (made while answering the review's own
# "unverified" item -- whether a real model's mid-turn hand-off lands where extraction looks):
# two independent real trials (`tests/memory_checkpoint_claude_real_posttooluse.py`), same
# prompt, same lowered threshold, driving a real `claude-opus-5-5` session through one tool call
# with the checkpoint request delivered through `PostToolUse`'s own `additionalContext` right
# after the tool result -- both times the real API refused the turn outright with "Opus 5.5's
# safeguards flagged this message ... Details: `[reasoning_extraction]`", before the model ever
# produced a reply to classify as compliant or not. The STOP-based delivery has no such finding
# anywhere in this milestone's record (four real crossings, docs/memory.md "Real-model
# compliance", no safety refusal); only the mid-turn, same-turn injection right after a tool
# result reproduced it, twice. This is a materially different and more serious risk than B5's
# own cost finding: a real session crossing the threshold mid-turn could have that whole turn
# fail with an API error, not merely answer slowly. Mirroring the Codex opt-in precedent exactly:
# the mechanism stays (correct, fixture-tested), but the mid-turn REQUEST is never emitted unless
# this one variable turns it on; Stop's own delivery is unaffected by this switch. Milestone
# review of M3, round 2, finding R1: leaving `PostToolUse` registered unconditionally cost about
# 0.09-0.22s per real tool call (not the 7ms first measured, which omitted this module's own
# imports) for a request that is off by default anyway, so `register.py`'s `claude_events()` now
# registers `PostToolUse` only when this same variable is already `on` at the moment `recall on
# claude` runs; a default installation never registers it at all.
CLAUDE_POSTTOOLUSE_OPT_IN_ENV = 'MRCALL_KIT_SESSION_MEMORY_CLAUDE_POSTTOOLUSE_CHECKPOINT'

# Session-close repair, 2026-12-09: a non-interactive Claude Code run (`claude -p`/`--print`,
# including every kit-launched headless script and every one of this milestone's own zero-spend
# native checks) gets its turn blocked by the Stop-hook continuation exactly like an interactive
# one, and the text the process prints changes from the model's ordinary answer to the
# continuation's own delimited hand-off -- a real effect on whatever reads that process's
# stdout, confirmed natively (`tests/memory_checkpoint_claude_native.py`'s own evidence: the
# session file's `entrypoint` field reads `"sdk-cli"`, and the captured `stdout.log` holds the
# hand-off block, never the fixture's first-turn ack). `recall status`'s own distinction is the
# session record's own front end (`store.session_front_end`, `importer.session_meta`'s third
# element): the client's own `entrypoint` string, `'cli'` for its terminal client and
# `'sdk-cli'` for `--print`/`-p`, both read from real session files; only an `sdk` value marks a
# session non-interactive; no
# Claude Code hook-input field (the `Stop`/`PostToolUse` payload itself) carries that
# distinction directly, so this reads the session record the hook's own import already
# refreshed, never the payload. Off by default: a headless run gets no checkpoint request
# unless this variable turns it on; an interactive terminal session is unaffected either way.
CLAUDE_HEADLESS_OPT_IN_ENV = 'MRCALL_KIT_SESSION_MEMORY_CLAUDE_HEADLESS_CHECKPOINT'


def claude_headless_checkpoint_enabled(env=None):
    """The checkpoint request is never sent to a non-interactive Claude Code session (`claude
    -p`/`--print`) unless this variable is `on` -- see `CLAUDE_HEADLESS_OPT_IN_ENV`'s own
    comment. An interactive terminal session is unaffected either way."""
    env = os.environ if env is None else env
    return env.get(CLAUDE_HEADLESS_OPT_IN_ENV, '').strip().lower() == 'on'


def claude_session_is_headless(root, session_id, env=None):
    """Whether Claude Code's own session record marks `session_id` non-interactive: the
    client's own `entrypoint` field, stored as `sessions.front_end` by the import this hook
    always runs before reaching this gate (`Stop`'s full `import_session`, `PostToolUse`'s own
    `peek_live_occupancy` -- both call `session_meta`). `False` (fail open, the behaviour every
    session had before this gate existed) when the store holds no row yet or the field is
    anything but an `sdk-` value: the terminal client records `cli`, a `claude -p` run `sdk-cli`."""
    db_path = paths.project_db_path(root, env, ensure=False)
    if not db_path.exists():
        return False
    conn = store.open_project_db(root, env)
    try:
        front_end = store.session_front_end(conn, 'claude', session_id)
    finally:
        conn.close()
    return isinstance(front_end, str) and front_end.startswith('sdk')


def claude_posttooluse_checkpoint_enabled(env=None):
    """Mid-turn delivery through `PostToolUse` is opt-in, never on by default (see
    `CLAUDE_POSTTOOLUSE_OPT_IN_ENV`'s own comment: two real trials reproduced the real Claude
    API refusing the turn outright). Stop's own delivery is unaffected either way."""
    env = os.environ if env is None else env
    return env.get(CLAUDE_POSTTOOLUSE_OPT_IN_ENV, '').strip().lower() == 'on'


def checkpoint_off(env=None):
    """Whether the checkpoint request itself is switched off -- `CHECKPOINT_OFF_ENV`, a variable
    this module alone reads, never the router's own `MRCALL_KIT_SESSION_MEMORY` (B3a: the two
    used to collide under one name; see `CHECKPOINT_OFF_ENV`'s own comment)."""
    env = os.environ if env is None else env
    return env.get(CHECKPOINT_OFF_ENV, '').strip().lower() == 'off'


def codex_checkpoint_enabled(env=None):
    """Codex's own checkpoint request is opt-in, never on by default (see
    `CODEX_CHECKPOINT_OPT_IN_ENV`'s own comment for why); every other client's is on whenever
    the checkpoint as a whole is not turned off by `checkpoint_off`."""
    env = os.environ if env is None else env
    return env.get(CODEX_CHECKPOINT_OPT_IN_ENV, '').strip().lower() == 'on'


def _claude_configured_window(env):
    value = env.get('CLAUDE_CODE_AUTO_COMPACT_WINDOW')
    if value is not None:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = None
        if parsed is not None and CLAUDE_WINDOW_MIN <= parsed <= CLAUDE_WINDOW_MAX:
            return parsed, 'env-CLAUDE_CODE_AUTO_COMPACT_WINDOW'
    try:
        settings = json.loads((paths.claude_config_dir(env) / 'settings.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        settings = {}
    value = settings.get('autoCompactWindow') if isinstance(settings, dict) else None
    if isinstance(value, (int, float)) and not isinstance(value, bool) and CLAUDE_WINDOW_MIN <= value <= CLAUDE_WINDOW_MAX:
        return int(value), 'settings.autoCompactWindow'
    return None, None


def _codex_config(env):
    """`(limit, percent)` from Codex's own `config.toml` -- `model_auto_compact_token_limit`
    (an absolute override) and `model_post_turn_compact_threshold_percent` (the default-90%
    row's own configurable percentage), both confirmed present as top-level keys in the
    installed 0.175.0 binary's own strings, consistent with every other flat key
    (`approval_policy`, `model`, ...) this machine's real `config.toml` already uses at the top
    level. `(None, None)` when the file is absent, unreadable, or carries neither key -- the
    caller then falls back to the observed window and the documented 90% default."""
    import tomllib
    try:
        data = tomllib.loads((paths.codex_home(env) / 'config.toml').read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeDecodeError):
        return None, None
    limit = data.get('model_auto_compact_token_limit')
    percent = data.get('model_post_turn_compact_threshold_percent')
    limit = limit if isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > 0 else None
    percent = percent / 100 if isinstance(percent, (int, float)) and not isinstance(percent, bool) and 0 < percent <= 100 else None
    return limit, percent


def resolve_threshold(client, env=None, model_context_window=None, codex_config_limit=None,
                      codex_config_percent=None, opencode_model_limit=None):
    """`{"window": compaction point in tokens, "threshold": half of it, "source": str}`.

    `model_context_window` is the live window a reader observed this session (Codex's own
    `last_context_window`, read straight from its `token_count` records); `codex_config_limit`/
    `codex_config_percent` override what this function would otherwise read from Codex's own
    `config.toml` itself (`_codex_config`) -- given mainly so a test can fix them without writing
    a real file; `opencode_model_limit` is the model's own configured `limit.context`, read by
    the plugin, which already holds it live, and has no file this function could read on its own.
    """
    env = os.environ if env is None else env
    override = env.get(OVERRIDE_ENV)
    if override:
        try:
            tokens = int(override)
        except ValueError:
            tokens = None
        if tokens and tokens > 0:
            return {'window': tokens * 2, 'threshold': tokens, 'source': 'override-' + OVERRIDE_ENV}
    if client == 'claude':
        window, source = _claude_configured_window(env)
        if window is None:
            window, source = CLAUDE_DEFAULT_WINDOW, 'default-native-200k'
        return {'window': window, 'threshold': window // 2, 'source': source}
    if client == 'codex':
        if codex_config_limit is None and codex_config_percent is None:
            codex_config_limit, codex_config_percent = _codex_config(env)
        if codex_config_limit:
            return {'window': codex_config_limit, 'threshold': codex_config_limit // 2,
                    'source': 'config.model_auto_compact_token_limit'}
        window_basis = model_context_window
        percent = codex_config_percent if codex_config_percent else CODEX_DEFAULT_PERCENT
        if window_basis:
            window = int(window_basis * percent)
            return {'window': window, 'threshold': window // 2,
                    'source': 'observed-window*' + ('config-percent' if codex_config_percent else 'default-90pct')}
        return {'window': None, 'threshold': None, 'source': 'unresolved-no-observed-window'}
    if client == 'opencode':
        if opencode_model_limit:
            window = int(opencode_model_limit * (1 - OPENCODE_DEFAULT_BUFFER))
            return {'window': window, 'threshold': window // 2, 'source': 'model-limit-minus-10pct'}
        return {'window': None, 'threshold': None, 'source': 'unresolved-no-model-limit'}
    raise ValueError('unknown client: ' + str(client))


# --- Due-ness, re-arming and the store's own bookkeeping ---------------------------------

def _latest_mark(conn, client, session_id):
    """`(at, tokens)` of whichever is most recent among: the last recorded compaction's own
    `post_tokens` (the context resets there -- a session's growth toward the next threshold
    starts over at that size, never at zero when the client reports a genuine post-compaction
    size), the last VALID checkpoint's own `context_tokens` (the shared validity rule,
    `is_valid_checkpoint`/`latest_valid_checkpoint` above -- a session that quoted the format
    back is never treated as a real mark here), and the last still-unanswered request's own
    `context_tokens` (so a pending request immediately becomes the new baseline --
    "exactly one checkpoint carrying the hand-off fields, and a session below it produces none" --
    without waiting for that request to be answered first). `(None, None)` when nothing of the
    three exists yet for this session: the very first crossing is judged against raw occupancy
    alone.
    """
    candidates = []
    row = conn.execute(
        'SELECT at, post_tokens FROM compactions WHERE client=? AND session_id=? AND post_tokens IS NOT NULL '
        'ORDER BY at DESC LIMIT 1', (client, session_id)).fetchone()
    if row:
        candidates.append((row['at'], row['post_tokens']))
    valid_at, valid_tokens, _valid_text = latest_valid_checkpoint(conn, client, session_id, require_tokens=True)
    if valid_at is not None and valid_tokens is not None:
        candidates.append((valid_at, valid_tokens))
    row = conn.execute(
        'SELECT at, context_tokens FROM checkpoint_requests WHERE client=? AND session_id=? AND answered_at IS NULL '
        'AND context_tokens IS NOT NULL ORDER BY at DESC LIMIT 1', (client, session_id)).fetchone()
    if row:
        candidates.append((row['at'], row['context_tokens']))
    if not candidates:
        return None, None
    candidates.sort(key=lambda pair: pair[0] or 0)
    return candidates[-1]


def decide(root, client, session_id, current_tokens, env=None, **threshold_kwargs):
    """Whether a checkpoint request is due right now, and the resolved threshold either way.

    Pure arithmetic against what the store already holds plus `current_tokens` (the caller's own
    live reading of this session's occupancy); never calls a model and never reads a client file
    itself. Returns `{"due": bool, "window": ..., "threshold": ..., "source": ..., "baseline": ...,
    "current_tokens": ...}`. `current_tokens is None` (the client offered no live reading at all,
    e.g. Claude Code before its first assistant usage record) always answers `due: False`.
    """
    resolved = resolve_threshold(client, env=env, **threshold_kwargs)
    if current_tokens is None or resolved['threshold'] is None:
        return dict(resolved, due=False, baseline=None, current_tokens=current_tokens)
    db_path = paths.project_db_path(root, env, ensure=False)
    baseline = 0
    if db_path.exists():
        conn = store.open_project_db(root, env)
        try:
            _at, tokens = _latest_mark(conn, client, session_id)
            baseline = tokens or 0
        finally:
            conn.close()
    due = (current_tokens - baseline) >= resolved['threshold']
    return dict(resolved, due=due, baseline=baseline, current_tokens=current_tokens)


def decide_from_store(root, client, session_id, env=None, opencode_model_limit=None):
    """`decide`, reading `current_tokens`/`model_context_window` from the store's own `sessions`
    row (`store.session_live_occupancy`) instead of requiring the caller to carry them --
    the convenience wrapper every hook entry and the OpenCode CLI slice actually call; `decide`
    itself stays a plain function of its own arguments for the deterministic suite (task item 7:
    "starts no process and opens no socket")."""
    db_path = paths.project_db_path(root, env, ensure=False)
    if not db_path.exists():
        return {'due': False, 'window': None, 'threshold': None, 'source': 'no-store', 'baseline': None,
                'current_tokens': None}
    conn = store.open_project_db(root, env)
    try:
        current_tokens, window = store.session_live_occupancy(conn, client, session_id)
    finally:
        conn.close()
    return decide(root, client, session_id, current_tokens, env=env,
                  model_context_window=window, opencode_model_limit=opencode_model_limit)


def record_request(root, client, session_id, current_tokens, resolved, env=None):
    db_path = paths.project_db_path(root, env, ensure=False)
    if not db_path.exists():
        return
    conn = store.open_project_db(root, env)
    try:
        store.insert_checkpoint_request(conn, client, session_id, time.time(), current_tokens,
                                        resolved.get('threshold'), resolved.get('window'), resolved.get('source'))
        conn.commit()
    finally:
        conn.close()


def has_pending_request(root, client, session_id, env=None):
    db_path = paths.project_db_path(root, env, ensure=False)
    if not db_path.exists():
        return False
    conn = store.open_project_db(root, env)
    try:
        return conn.execute(
            'SELECT 1 FROM checkpoint_requests WHERE client=? AND session_id=? AND answered_at IS NULL LIMIT 1',
            (client, session_id)).fetchone() is not None
    finally:
        conn.close()
