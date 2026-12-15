import pyray as ray

from src.components.text_font import MISSING, TextFont
from src.config import config
from src.devices.mouse_controller import MouseController
from src.logic.global_state import GlobalState
from src.logic.text_editing import (
    MARKERS,
    clean_text,
    delete_between,
    index_at,
    insert,
    scroll_to_show,
    word_left,
    word_right,
)
from src.panels.click_handler import ClickHandler

Key = ray.KeyboardKey
BLINK_FRAMES = 30


def _pressed(key: int) -> bool:
    """Pressed this frame, or held long enough to repeat."""
    return ray.is_key_pressed(key) or ray.is_key_pressed_repeat(key)


class TextInput:
    """A one-line text box. Any character can be typed or pasted, and is
    drawn with DejaVu Sans (src/components/text_font.py).

    With allow_line_breaks (shell commands), pasted line breaks and tabs are
    kept and shown as a grey ↵ and ⇥; otherwise they become spaces. A
    character the font has no glyph for (emoji, Chinese) shows as a grey □.

    Keys: ←/→ move (⌥ a word, ⌘ to the start/end), Home/End, ⌫ (⌥ a word,
    ⌘ back to the start), ⌦, ⌘A moves to the end, ⌘C copies all, ⌘V pastes.
    Held keys repeat. Clicking puts the cursor at the nearest gap.
    """

    def __init__(self, allow_line_breaks: bool = False):
        self.text = ""
        self.cursor_position = 0
        self.is_focused = False
        self.allow_line_breaks = allow_line_breaks
        self.scroll = 0.0           # pixels of text scrolled out on the left
        self.changed_frame = 0      # the cursor stays visible for a moment after this

    def set_text(self, text) -> None:
        """Set the text value; the cursor goes to the end."""
        self.text = clean_text(str(text) if text else "", self.allow_line_breaks)
        self.cursor_position = len(self.text)

    def get_text(self) -> str:
        """Get the current text value."""
        return self.text

    def handle_input(self) -> None:
        """Handle keyboard input for the text field."""
        typed = []
        char = ray.get_char_pressed()
        while char > 0:
            typed.append(chr(char))
            char = ray.get_char_pressed()
        if typed:
            self._insert(''.join(typed))

        cmd = ray.is_key_down(Key.KEY_LEFT_SUPER) or ray.is_key_down(Key.KEY_RIGHT_SUPER)
        opt = ray.is_key_down(Key.KEY_LEFT_ALT) or ray.is_key_down(Key.KEY_RIGHT_ALT)
        self._delete_keys(cmd, opt)
        self._move_keys(cmd, opt)
        if cmd:
            if ray.is_key_pressed(Key.KEY_A):
                self._move(len(self.text))
            if ray.is_key_pressed(Key.KEY_V):
                self._insert(ray.get_clipboard_text() or "")
            if ray.is_key_pressed(Key.KEY_C):
                ray.set_clipboard_text(self.text)

    def _delete_keys(self, cmd: bool, opt: bool) -> None:
        if _pressed(Key.KEY_BACKSPACE):
            cursor = self.cursor_position
            start = 0 if cmd else word_left(self.text, cursor) if opt else cursor - 1
            self._set(*delete_between(self.text, max(start, 0), cursor))
        if _pressed(Key.KEY_DELETE):
            cursor = self.cursor_position
            self._set(*delete_between(self.text, cursor, min(cursor + 1, len(self.text))))

    def _move_keys(self, cmd: bool, opt: bool) -> None:
        if _pressed(Key.KEY_LEFT):
            cursor = self.cursor_position
            self._move(0 if cmd else word_left(self.text, cursor) if opt else cursor - 1)
        if _pressed(Key.KEY_RIGHT):
            cursor = self.cursor_position
            self._move(len(self.text) if cmd else word_right(self.text, cursor) if opt
                       else cursor + 1)
        if ray.is_key_pressed(Key.KEY_HOME):
            self._move(0)
        if ray.is_key_pressed(Key.KEY_END):
            self._move(len(self.text))

    def draw(self, row, col, width, height=None):
        """Draw the text input field.

        Args:
            row: Y position
            col: X position
            width: Width of the input field
            height: Height of the input field (defaults to font size + padding)
        """
        if height is None:
            height = config.font_size + config.small_padding * 2

        mouse = ray.get_mouse_position()
        is_hovering = col <= mouse.x <= col + width and row <= mouse.y <= row + height
        if is_hovering:
            MouseController.set_hand_type(True)
        clicked = ray.is_mouse_button_pressed(ray.MouseButton.MOUSE_BUTTON_LEFT)
        if clicked and not is_hovering:
            self.is_focused = False
        if self.is_focused:
            self.handle_input()

        size = config.font_size
        font = TextFont.font(self.text)
        shown = ''.join(self._shown(c) for c in self.text)
        grey = [shown[i] != c for i, c in enumerate(self.text)]
        offsets = [0.0]  # offsets[i]: from the start of the text to the gap before character i
        for c in shown:
            offsets.append(offsets[-1] + TextFont.width(c, size))

        text_x = col + config.small_padding
        text_y = row + config.small_padding
        if clicked and is_hovering:
            index = index_at(offsets, mouse.x - text_x + self.scroll)
            ClickHandler.append(self._focus_at, [index])
        self.scroll = scroll_to_show(self.scroll, offsets[self.cursor_position], offsets[-1],
                                     width - config.small_padding * 2)

        bg_color = ray.LIGHTGRAY if self.is_focused else ray.GRAY
        ray.draw_rectangle(col, row, width, height, bg_color)
        border_color = config.error_color if self.is_focused else ray.DARKGRAY
        ray.draw_rectangle_lines(col, row, width, height, border_color)

        # Text scrolled out of view is cut off just inside the border.
        ray.begin_scissor_mode(col + 1, row + 1, width - 2, height - 2)
        left = text_x - self.scroll
        run_start = 0  # draw runs of characters with the same colour
        for i in range(1, len(shown) + 1):
            if i == len(shown) or grey[i] != grey[run_start]:
                color = config.hint_color if grey[run_start] else config.default_text_color
                ray.draw_text_ex(font, shown[run_start:i], (left + offsets[run_start], text_y),
                                 size, 0, color)
                run_start = i
        ray.end_scissor_mode()

        if self.is_focused and (GlobalState().frame - self.changed_frame) // BLINK_FRAMES % 2 == 0:
            cursor_x = round(left + offsets[self.cursor_position])
            ray.draw_line(cursor_x, text_y, cursor_x, text_y + size, config.default_text_color)

        return (row + height, col + width)

    @staticmethod
    def _shown(char: str) -> str:
        if char in MARKERS:
            return MARKERS[char]
        return char if TextFont.has_glyph(char) else MISSING

    def _focus_at(self, index: int) -> None:
        self.is_focused = True
        self._move(index)

    def _insert(self, new: str) -> None:
        new = clean_text(new, self.allow_line_breaks)
        if new:
            self._set(*insert(self.text, self.cursor_position, new))

    def _set(self, text: str, cursor: int) -> None:
        self.text = text
        self._move(cursor)

    def _move(self, cursor: int) -> None:
        self.cursor_position = max(0, min(cursor, len(self.text)))
        self.changed_frame = GlobalState().frame
