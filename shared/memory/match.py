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
_SESSION_PASTE = re.compile(r'<pasted_content[^>]*>.*?</pasted_content>', re.S)
_MARK = '￼'


def normalize(text):
    text = _SESSION_PASTE.sub(_MARK, text)
    text = _HISTORY_PLACEHOLDER.sub(_MARK, text)
    return _WS.sub(' ', text).strip()


def matches(prompt_text, message_text):
    if not prompt_text or not message_text:
        return False
    return normalize(prompt_text) == normalize(message_text)
