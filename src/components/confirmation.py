"""A blocking question in the content panel, with an explicit Cancel action."""
from collections.abc import Callable
from dataclasses import dataclass

import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.components.tooltip import wrap_text
from src.config import config
from src.panels.click_handler import ClickHandler


@dataclass
class Choice:
    label: str
    callback: Callable[[], None]
    enabled: bool = True


@dataclass
class Confirmation:
    title: str
    detail: str
    choices: list[Choice]

    def draw(self, left: int, dismiss: Callable[[], None]) -> None:
        # The sidebar drew first; this frame only the question can act.
        ClickHandler.block_underlay()
        ray.draw_rectangle(0, 0, config.window_width, config.window_height,
                           (0, 0, 0, 110))
        pad = config.generic_padding
        width = min(710, config.window_width - left - 2 * pad)
        col = left + (config.window_width - left - width) // 2
        lines = wrap_text(self.detail, width - 2 * pad)
        height = 98 + (len(lines) * 20 + pad if lines else 0)
        row = (config.window_height - height) // 2
        ray.draw_rectangle(col, row, width, height, ray.RAYWHITE)
        col += pad
        row += pad
        ray.draw_text(self.title, col, row, config.font_size, ray.BLACK)
        row += 34
        for line in lines:
            ray.draw_text(line, col, row, config.small_font_size, ray.DARKGRAY)
            row += 20
        if lines:
            row += pad

        def choose(choice: Choice) -> None:
            dismiss()
            choice.callback()

        for choice in self.choices:
            col += DrawingHelper.button(choice.label, False, row, col,
                                        config.small_font_size, choose, [choice],
                                        enabled=choice.enabled) + pad
        # Neutral and outlined, so it neither competes with the actions nor
        # looks like a disabled (grey) button.
        width = DrawingHelper.button_with_color('Cancel', False, row, col, config.small_font_size,
                                                dismiss, [], config.secondary_button_color)
        ray.draw_rectangle_lines(col, row, width, config.small_font_size + config.small_padding * 2,
                                 ray.GRAY)
