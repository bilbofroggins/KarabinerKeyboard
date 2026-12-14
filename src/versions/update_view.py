from collections.abc import Callable
from dataclasses import dataclass, field

import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.config import config
from src.versions.updater import Snapshot, State, Updater

Link = tuple[str, Callable[[], None]]

MAX_TEXT_WIDTH = 520  # pixels; longer failure reasons wrap
MAX_DETAIL_LINES = 3


@dataclass
class Banner:
    title: str
    detail: str = ''  # wrapped under the title
    links: list[Link] = field(default_factory=list)
    closable: bool = False


def wrap(text: str, width: int, size: int, max_lines: int = MAX_DETAIL_LINES) -> list[str]:
    """Split text into lines no wider than width; '...' ends the last line if cut short.

    raylib's default font is ASCII only, hence '...' rather than an ellipsis character.
    """
    lines: list[str] = []
    for word in text.split():
        if lines and ray.measure_text(f"{lines[-1]} {word}", size) <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    if len(lines) > max_lines:
        last = lines[max_lines - 1]
        while last and ray.measure_text(last + '...', size) > width:
            last = last[:-1]
        lines = lines[:max_lines - 1] + [last.rstrip() + '...']
    return lines


class UpdateView:
    """The banner in the bottom-right corner: offer, progress and failures."""

    def __init__(self, updater: Updater) -> None:
        self.updater = updater
        self.close_text = "x"
        self.close_width = ray.measure_text(self.close_text, config.font_size)

    def banner(self, snap: Snapshot) -> Banner | None:
        """What to show for the current state, or None for no banner."""
        updater = self.updater
        if snap.state == State.AVAILABLE and not updater.dismissed:
            return Banner(f"Version {snap.latest} available",
                          links=[("Download & Install", updater.install)], closable=True)
        if snap.state == State.DOWNLOADING:
            percent = "" if snap.progress is None else f": {snap.progress:.0%}"
            return Banner(f"Downloading {snap.latest}{percent}",
                          links=[("Cancel", updater.cancel)])
        if snap.state == State.VERIFYING:
            return Banner(f"Checking {snap.latest}...")
        if snap.state == State.RESTARTING:
            return Banner("Restarting...")
        if snap.state == State.FAILED and not updater.dismissed:
            links: list[Link] = [("Retry", updater.install)] if updater.can_install else []
            links.append(("Show log", updater.open_log))
            return Banner("Update failed", detail=snap.error or '', links=links, closable=True)
        return None

    def draw_updates(self, start_row, start_col, max_row, max_col):
        banner = self.banner(self.updater.snapshot())
        if banner is None:
            return
        pad = config.generic_padding
        size = config.font_size
        color = config.default_text_color
        max_row -= pad
        max_col -= pad

        limit = min(MAX_TEXT_WIDTH, max_col - start_col - pad * 2)
        detail = wrap(banner.detail, limit, size) if banner.detail else []
        title_width = ray.measure_text(banner.title, size)
        if banner.closable:
            title_width += pad + self.close_width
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
        box_row = max_row - height
        box_col = max(start_col, max_col - text_width - pad * 2)
        ray.draw_rectangle(box_col, box_row, max_col - box_col, max_row - box_row, ray.BLUE)

        row = box_row + pad
        ray.draw_text(banner.title, box_col + pad, row, size, color)
        if banner.closable:
            DrawingHelper.clickable_link(self.close_text, row, max_col - pad - self.close_width,
                                         size, color, self.updater.dismiss)
        for line in detail:
            row += size + line_gap
            ray.draw_text(line, box_col + pad, row, size, color)
        if detail:
            row += line_gap
        col = box_col + pad
        for text, callback in banner.links:
            col += DrawingHelper.clickable_link(text, row + size + pad, col, size, color,
                                                callback) + pad
