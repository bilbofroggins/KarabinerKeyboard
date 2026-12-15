"""The "Pick a key…" search in the Keybind tab.

For keys that can't be typed into the recorder: volume, brightness, F13-F20
on a laptop, Japanese input keys. Opening it pauses recording; the search
box takes the typing instead. Clicking a key adds it as the next step, with
the modifiers held while clicking. Esc, or clicking outside the picker,
goes back to recording.
"""
from collections.abc import Callable

import pyray as ray

from src.components import tooltip
from src.components.drawing_helper import DrawingHelper
from src.components.text_font import TextFont
from src.components.text_input import TextInput
from src.config import config
from src.devices.mouse_controller import MouseController
from src.logic import output_keys
from src.logic.key_mappings import rl_to_kb_key_map
from src.panels.click_handler import ClickHandler

Key = ray.KeyboardKey
# Order modifiers are written in a step, like the recorder's usual order.
MODIFIER_KEYS = (Key.KEY_LEFT_CONTROL, Key.KEY_RIGHT_CONTROL, Key.KEY_LEFT_ALT,
                 Key.KEY_RIGHT_ALT, Key.KEY_LEFT_SHIFT, Key.KEY_RIGHT_SHIFT,
                 Key.KEY_LEFT_SUPER, Key.KEY_RIGHT_SUPER)
SEARCH_WIDTH = 260
CHIP_FONT = config.small_font_size + 2
CHIP_HEIGHT = CHIP_FONT + 2 * config.small_padding
LABEL_WIDTH = 80  # group names to the left of their keys
LINK = "Pick a key\u2026"
BACK = "Back to typing"


def held_modifiers() -> list[str]:
    """Karabiner names of the modifier keys held down now."""
    return [rl_to_kb_key_map[key] for key in MODIFIER_KEYS if ray.is_key_down(key)]


class KeyPicker:
    def __init__(self, on_pick: Callable[[list[str]], None]) -> None:
        self.on_pick = on_pick
        self.is_open = False
        self.search = TextInput()
        # (top, bottom) of the picker last frame; clicks inside keep it open.
        self._bounds: tuple[int, int] | None = None

    def open(self) -> None:
        self.is_open = True
        self.search.set_text('')
        self.search.is_focused = True

    def close(self) -> None:
        self.is_open = False
        self.search.set_text('')
        self.search.is_focused = False
        self._bounds = None

    def toggle(self) -> None:
        if self.is_open:
            self.close()
        else:
            self.open()

    def pick(self, code: str, modifiers: list[str] | None = None) -> None:
        """Add the key as a step and go back to recording."""
        if modifiers is None:
            modifiers = held_modifiers()
        self.on_pick([*modifiers, code])
        self.close()

    def draw_link(self, row: int, col: int) -> int:
        """The link that opens and closes the picker. Returns its width."""
        text = BACK if self.is_open else LINK
        font = TextFont.font(text)
        size = config.small_font_size + 2
        width = round(ray.measure_text_ex(font, text, size, 0).x)
        top = row + (config.font_size + 2 * config.small_padding - size) // 2
        mouse = ray.get_mouse_position()
        hover = DrawingHelper.is_mouse_over(mouse.x, mouse.y, col, top, width, size)
        color = ray.DARKBLUE
        ray.draw_text_ex(font, text, (col, top), size, 0, color)
        if hover:
            MouseController.set_hand_mouse(True)
            ray.draw_line(col, top + size, col + width, top + size, color)
            if ray.is_mouse_button_pressed(ray.MouseButton.MOUSE_BUTTON_LEFT):
                ClickHandler.append(self.toggle, [])
            tooltip.hover("Choose a key you can't type here, like volume, brightness or "
                          "F13-F20. Esc goes back to typing.", bounds=(top, top + size))
        return width

    def draw(self, row: int, col: int) -> int:
        """Draw the picker under the steps, if open. Returns the row below it."""
        if not self.is_open:
            return row
        if ray.is_key_pressed(Key.KEY_ESCAPE):
            self.close()
            return row
        mouse = ray.get_mouse_position()
        clicked = ray.is_mouse_button_pressed(ray.MouseButton.MOUSE_BUTTON_LEFT)
        inside = (self._bounds is not None and col <= mouse.x
                  and self._bounds[0] <= mouse.y <= self._bounds[1])
        if not self.search.is_focused and not inside:
            # Clicked somewhere else last frame.
            self.close()
            return row

        top = row
        right = config.window_width - config.generic_padding
        row, _ = self.search.draw(row, col, SEARCH_WIDTH)
        if clicked and inside:
            self.search.is_focused = True
        ray.draw_text("Type a name, like volume or kana. Esc goes back to typing keys.",
                      col + SEARCH_WIDTH + config.generic_padding,
                      row - CHIP_HEIGHT + (CHIP_HEIGHT - config.small_font_size) // 2 - 1,
                      config.small_font_size, config.hint_color)
        row += config.small_padding * 2

        query = self.search.get_text()
        if query.strip():
            found = output_keys.search(query)
            if found:
                row = self._draw_chips(found, row, col, right)
            else:
                ray.draw_text(f"No key matches \"{query.strip()}\".", col, row,
                              config.small_font_size, config.hint_color)
                row += CHIP_HEIGHT + config.small_padding
        else:
            for group, codes in output_keys.GROUPS:
                ray.draw_text(group, col, row + config.small_padding, config.small_font_size,
                              config.hint_color)
                row = self._draw_chips(codes, row, col + LABEL_WIDTH, right)
        self._bounds = (top, row)
        return row

    def _draw_chips(self, codes: list[str] | tuple[str, ...], row: int, start: int,
                    right: int) -> int:
        """Draw clickable keys, wrapping at right. Returns the row below them."""
        col = start
        mouse = ray.get_mouse_position()
        for code in codes:
            name = output_keys.key_name(code)
            font = TextFont.font(name)
            width = round(ray.measure_text_ex(font, name, CHIP_FONT, 0).x) + 4 * config.small_padding
            if col > start and col + width > right:
                col = start
                row += CHIP_HEIGHT + config.small_padding
            hover = DrawingHelper.is_mouse_over(mouse.x, mouse.y, col, row, width, CHIP_HEIGHT)
            fill = config.button_color if hover else ray.RAYWHITE
            ray.draw_rectangle(col, row, width, CHIP_HEIGHT, fill)
            ray.draw_rectangle_lines(col, row, width, CHIP_HEIGHT, ray.DARKGRAY)
            ray.draw_text_ex(font, name, (col + 2 * config.small_padding,
                                          row + config.small_padding), CHIP_FONT, 0,
                             config.default_text_color)
            if hover:
                MouseController.set_hand_mouse(True)
                tooltip.hover(f"Karabiner key code: {code}\nHold Shift, Control, Option or "
                              "Command while clicking to send it with them.",
                              bounds=(row, row + CHIP_HEIGHT))
                if ray.is_mouse_button_pressed(ray.MouseButton.MOUSE_BUTTON_LEFT):
                    ClickHandler.append(self.pick, [code])
            col += width + config.small_padding
        return row + CHIP_HEIGHT + config.small_padding
