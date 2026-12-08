"""Text normalization for matching a prompt-history entry to a session message (origin rule 3).

A paste is stored by the history as a placeholder (`[Pasted text #2 +22 lines]`, `[Image #1]`)
and by the session file with the paste expanded inline (`<pasted_content id="...">...`). Both
sides are reduced to the same skeleton — every placeholder or pasted block replaced by one
marker, whitespace collapsed — and compared for equality: "the text around the placeholders
must appear in the message in the same order" (design contract, section 4).
"""
import re


_WS = re.compile(r'\s+')
_HISTORY_PLACEHOLDER = re.compile(r'\[(?:Pasted text #\d+(?: \+\d+ lines?)?|Image #\d+)\]')
# The real closing tag carries the same `id="..."` attribute as the opening one (probe evidence,
# memory-probes-20261207/claude/paste.out), not a bare `</pasted_content>`.
_SESSION_PASTE = re.compile(r'<pasted_content[^>]*>.*?</pasted_content[^>]*>', re.S)
_MARK = '￼'
# Codex's own skill-mention form in the prompt history is a markdown link, `[$name](path)`; the
# rollout stores only the bare `$name` the operator actually typed (design contract, "Matching
# and references"). Reduced to the bare form before the generic placeholder/paste normalization.
_CODEX_SKILL_LINK = re.compile(r'\[(\$[\w-]+)\]\([^)]*\)')


def normalize(text):
    text = _CODEX_SKILL_LINK.sub(r'\1', text)
    text = _SESSION_PASTE.sub(_MARK, text)
    text = _HISTORY_PLACEHOLDER.sub(_MARK, text)
    return _WS.sub(' ', text).strip()


def matches(prompt_text, message_text):
    if not prompt_text or not message_text:
        return False
    return normalize(prompt_text) == normalize(message_text)


def is_bare_command_or_shell(text):
    """Whether `text` (a prompt-history entry's own typed text) is a *bare* custom-command/skill
    invocation (no arguments) or shell-mode input -- design contract item 5: "a bare command and
    shell-mode input are not messages", never the operator's, in a file-backed session (where the
    reader itself already excludes them) or a history-only one (where only this text-shape check
    can tell). `!`-prefixed shell-mode input is never a message whatever follows the `!`; a
    `/`-prefixed command (never `//`, to avoid misreading a path or URL fragment as one) is bare
    only when nothing but whitespace follows its own first word."""
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    if stripped.startswith('!'):
        return True
    if not stripped.startswith('/') or stripped.startswith('//'):
        return False
    rest = stripped[1:].split(None, 1)
    return len(rest) < 2 or not rest[1].strip()


def is_command_with_args(text):
    """Whether `text` (a prompt-history entry's own typed text) is a `/`-prefixed command or
    skill invocation typed *with* arguments -- the exact complement of `is_bare_command_or_shell`
    for the `/` case, and never true for `!`-prefixed shell-mode input regardless of what
    follows it (task item 2: "a bare command and shell input stay out, as now"). Used to find a
    *built-in* client command (a model switch, a rename, a goal and its text) that a file-backed
    session's own file carries no record of at all, under any shape -- its prompt-history entry
    is then the only place it exists, exactly as for a session whose file is gone entirely."""
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    if not stripped.startswith('/') or stripped.startswith('//'):
        return False
    rest = stripped[1:].split(None, 1)
    return len(rest) >= 2 and bool(rest[1].strip())
