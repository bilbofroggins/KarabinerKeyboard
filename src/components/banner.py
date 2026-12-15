"""The box in the bottom-right corner, used for update offers and errors."""
from collections.abc import Callable
from dataclasses import dataclass, field

import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.config import config
from src.panels.click_handler import ClickHandler

Link = tuple[str, Callable[[], None]]

MAX_TEXT_WIDTH = 520  # pixels; longer details wrap
MAX_DETAIL_LINES = 4
CLOSE_TEXT = "x"
# raylib's default font is ASCII only, hence '...' rather than an ellipsis character.
CUT = '...'


@dataclass
class Banner:
    title: str
    detail: str = ''  # wrapped under the title
    links: list[Link] = field(default_factory=list)
    on_close: Callable[[], None] | None = None  # shows an x when set


def _split_long_word(word: str, width: int, size: int) -> list[str]:
    """Break a word wider than `width` (a long path, say) into pieces that fit."""
    pieces = ['']
    for char in word:
        if pieces[-1] and ray.measure_text(pieces[-1] + char, size) > width:
            pieces.append('')
        pieces[-1] += char
    return pieces


def wrap(text: str, width: int, size: int, max_lines: int = MAX_DETAIL_LINES) -> list[str]:
    """Split text into lines no wider than width; '...' ends the last line if cut short."""
    lines: list[str] = []
    for word in text.split():
        for piece in _split_long_word(word, width, size):
            if lines and ray.measure_text(f"{lines[-1]} {piece}", size) <= width:
                lines[-1] = f"{lines[-1]} {piece}"
            else:
                lines.append(piece)
    if len(lines) > max_lines:
        last = lines[max_lines - 1]
        while last and ray.measure_text(last + CUT, size) > width:
            last = last[:-1]
        lines = lines[:max_lines - 1] + [last.rstrip() + CUT]
    return lines


def draw_banner(banner: Banner, left_limit: int, bottom: int, right: int) -> int:
    """Draw `banner` with its bottom-right corner at (right, bottom), no further
    left than left_limit. Returns the row of its top edge."""
    pad = config.generic_padding
    size = config.font_size
    color = config.default_text_color
    close_width = ray.measure_text(CLOSE_TEXT, size)

    limit = min(MAX_TEXT_WIDTH, right - left_limit - pad * 2)
    detail = wrap(banner.detail, limit, size) if banner.detail else []
    title_width = ray.measure_text(banner.title, size)
    if banner.on_close:
        title_width += pad + close_width
    links_width = sum(ray.measure_text(text, size) for text, _ in banner.links)
    links_width += pad * max(len(banner.links) - 1, 0)
    text_width = max([title_width, links_width]
                     + [ray.measure_text(line, size) for line in detail])

    line_gap = pad // 2  # between detail lines, which sit closer than other rows
    height = pad + size + pad  # title
    if detail:
        height += len(detail) * (line_gap + size) + line_gap
    if banner.links:
        height += size + pad
    top = bottom - height
    left = max(left_limit, right - text_width - pad * 2)
    ray.draw_rectangle(left, top, right - left, bottom - top, ray.BLUE)
    mouse = ray.get_mouse_position()
    if DrawingHelper.is_mouse_over(mouse.x, mouse.y, left, top, right - left, height):
        # Discard covered controls before registering this banner's own links.
        ClickHandler.block_underlay()

    row = top + pad
    ray.draw_text(banner.title, left + pad, row, size, color)
    if banner.on_close:
        DrawingHelper.clickable_link(CLOSE_TEXT, row, right - pad - close_width,
                                     size, color, banner.on_close)
    for line in detail:
        row += size + line_gap
        ray.draw_text(line, left + pad, row, size, color)
    if detail:
        row += line_gap
    col = left + pad
    for text, callback in banner.links:
        col += DrawingHelper.clickable_link(text, row + size + pad, col, size, color,
                                            callback) + pad
    return top
