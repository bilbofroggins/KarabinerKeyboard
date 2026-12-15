"""Vertical scrolling for fixed-height lists and the variable-height editor."""
import math

import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.config import config


def wheel_over(left: int, top: int, width: int, height: int) -> float:
    mouse = ray.get_mouse_position()
    if left <= mouse.x < left + width and top <= mouse.y < top + height:
        return ray.get_mouse_wheel_move()
    return 0


class ListScroll:
    """Page whole rows only: clipped controls never receive clicks."""

    def __init__(self) -> None:
        self.first = 0
        self._selection: str | None = None
        self._limit = 0

    def _step(self, amount: int) -> None:
        self.first = min(self._limit, max(0, self.first + amount))

    def visible(self, ids: list[str], selected: str, rows: int) -> range:
        self._limit = max(0, len(ids) - rows)
        if selected != self._selection and selected in ids:
            index = ids.index(selected)
            self.first = min(index, max(self.first, index - rows + 1))
        self._selection = selected
        self._step(0)
        return range(self.first, min(len(ids), self.first + rows))

    def draw(self, ids: list[str], selected: str, left: int, top: int,
             width: int, height: int, row_height: int) -> range:
        """Reserve a row for page controls only when the list overflows."""
        rows = max(1, height // row_height)
        if len(ids) <= rows:
            return self.visible(ids, selected, rows)
        rows = max(1, rows - 1)
        indices = self.visible(ids, selected, rows)
        wheel = wheel_over(left, top, width, height)
        if wheel:
            self._step(-math.ceil(wheel) if wheel > 0 else -math.floor(wheel))
            indices = self.visible(ids, selected, rows)
        row = top + rows * row_height
        size = config.small_font_size
        pad = config.small_padding
        for label, col, step, enabled in (
            ('<', left + pad, -rows, self.first > 0),
            ('>', left + width - 3 * pad - ray.measure_text('>', size),
             rows, self.first < self._limit),
        ):
            DrawingHelper.button(label, False, row, col, size, self._step, [step],
                                 enabled=enabled)
        label = f'{indices.start + 1}-{indices.stop}'
        if ray.measure_text(label, size) <= width - 60:
            x = left + (width - ray.measure_text(label, size)) // 2
            ray.draw_text(label, x, row + pad, size, ray.BLACK)
        return indices


class EditorScroll:
    """Translate the whole editor so rendering and hit testing stay together."""

    def __init__(self) -> None:
        self.offset = 0
        self._limit = 0

    def begin(self, left: int) -> int:
        wheel = wheel_over(left, 0, config.window_width - left, config.window_height)
        self.offset = min(self._limit, max(0, self.offset - round(wheel * 45)))
        return self.offset

    def finish(self, bottom: int) -> None:
        height = config.window_height
        total = bottom + self.offset + config.small_padding
        self._limit = max(0, total - height)
        self.offset = min(self.offset, self._limit)
        if self._limit:
            length = max(16, height * height // total)
            y = (height - length) * self.offset // self._limit
            ray.draw_rectangle(config.window_width - 4, y, 4, length, ray.DARKGRAY)
