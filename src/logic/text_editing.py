"""Editing steps for the one-line text box (src/components/text_input.py).

They take and return plain strings and cursor positions, so they can be
tested without a window.
"""

from bisect import bisect_left
from collections.abc import Sequence

# Shown in place of characters that have no glyph of their own, in grey.
MARKERS = {'\n': '↵', '\t': '⇥'}


def clean_text(text: str, allow_line_breaks: bool) -> str:
    """Text as it is allowed into a box, from typing or pasting.

    Line endings become '\\n', or a space when the box is a single value such
    as a name, and so do tabs there. Other control characters are dropped:
    they can't be typed and a shell command or name can't use them. Every
    other character is kept.
    """
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    if not allow_line_breaks:
        text = text.replace('\n', ' ').replace('\t', ' ')
    return ''.join(c for c in text if c in MARKERS or not _is_control(c))


def _is_control(c: str) -> bool:
    code = ord(c)
    return code < 32 or 127 <= code < 160


def _is_word(c: str) -> bool:
    return c.isalnum() or c == '_'


def word_left(text: str, cursor: int) -> int:
    """Where ⌥← goes: the start of the word before the cursor."""
    while cursor > 0 and not _is_word(text[cursor - 1]):
        cursor -= 1
    while cursor > 0 and _is_word(text[cursor - 1]):
        cursor -= 1
    return cursor


def word_right(text: str, cursor: int) -> int:
    """Where ⌥→ goes: the end of the word after the cursor."""
    while cursor < len(text) and not _is_word(text[cursor]):
        cursor += 1
    while cursor < len(text) and _is_word(text[cursor]):
        cursor += 1
    return cursor


def insert(text: str, cursor: int, new: str) -> tuple[str, int]:
    return text[:cursor] + new + text[cursor:], cursor + len(new)


def delete_between(text: str, start: int, end: int) -> tuple[str, int]:
    """Delete text[start:end] (in either order); the cursor ends at the gap."""
    start, end = min(start, end), max(start, end)
    return text[:start] + text[end:], start


def index_at(offsets: Sequence[float], x: float) -> int:
    """The cursor position nearest to x.

    offsets[i] is the distance from the start of the text to the gap before
    character i, so offsets has one more entry than the text.
    """
    i = bisect_left(offsets, x)
    if i == 0:
        return 0
    if i == len(offsets):
        return len(offsets) - 1
    return i if offsets[i] - x < x - offsets[i - 1] else i - 1


def scroll_to_show(scroll: float, cursor_x: float, text_width: float,
                   visible_width: float) -> float:
    """How far the text is scrolled left so the cursor stays in view.

    It moves only when the cursor would leave the box, and never leaves an
    empty gap on the right while there is text scrolled out on the left.
    """
    if cursor_x - scroll > visible_width:
        scroll = cursor_x - visible_width
    if cursor_x < scroll:
        scroll = cursor_x
    return max(0.0, min(scroll, text_width - visible_width))
