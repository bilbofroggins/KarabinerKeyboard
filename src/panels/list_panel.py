from collections.abc import Callable

import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.components.scroll import ListScroll
from src.config import config
from src.logic.edit_history import Action
from src.logic.keyboards import KeyboardInfo, keyboard_manager
from src.logic.yaml_config import YAML_Config
from src.panels.base_panel import BaseView

# Narrow enough that the Mac (ANSI) layout still draws at full size.
SIDEBAR_WIDTH = 125
NAME_FONT_SIZE = 16
ROW_HEIGHT = NAME_FONT_SIZE + 10
ACTIVE_MARK = '●'
SETTINGS_MARK = '⚙'


def fit_text(text: str, max_width: int, font_size: int) -> str:
    """Shorten text with '..' until it fits in max_width pixels."""
    if ray.measure_text(text, font_size) <= max_width:
        return text
    while text and ray.measure_text(text + '..', font_size) > max_width:
        text = text[:-1]
    return text + '..'


class ListPanel(BaseView):
    """Left sidebar: the keyboards, '+ New', and Help.

    selected_option is what the content panel shows: 'Keyboard' (the
    selected keyboard's editor), 'NewKeyboard', 'KeyboardSettings' or 'Help'.
    """

    def __init__(self):
        super().__init__()
        self.selected_option = "Keyboard"
        self.panel_width = SIDEBAR_WIDTH
        self.scroll = ListScroll()
        self.on_history: Callable[[Action], None] | None = None

    def show(self, option: str) -> None:
        self.base_message("close_ask_window")
        self.selected_option = option

    def open_keyboard(self, keyboard_id: str) -> None:
        manager = keyboard_manager()
        if keyboard_id != manager.selected_id:
            manager.select(keyboard_id)
        self.show("Keyboard")

    def draw_keyboard_row(self, info: KeyboardInfo, row: int, is_selected: bool,
                          is_active: bool) -> int:
        col = config.list_padding
        # The active keyboard's mark turns orange once it has key settings
        # that haven't been merged into karabiner.json.
        mark_color = ray.DARKGREEN
        if is_active and keyboard_manager().merge_status(info.id) == 'changed':
            mark_color = config.unmerged_color
        mark_width = DrawingHelper.measure_unicode_plus_text(ACTIVE_MARK, config.small_font_size)
        gear_width = DrawingHelper.measure_unicode_plus_text(SETTINGS_MARK, NAME_FONT_SIZE)
        name_col = col + mark_width + config.small_padding
        name_width = self.panel_width - name_col - config.small_padding
        if is_selected:
            name_width -= gear_width + config.small_padding
        name = fit_text(info.name, name_width, NAME_FONT_SIZE)
        text_row = row + (ROW_HEIGHT - NAME_FONT_SIZE) // 2

        def draw_row(color, background=None):
            if background is not None:
                ray.draw_rectangle(0, row, self.panel_width, ROW_HEIGHT, background)
            if is_active:
                DrawingHelper.draw_unicode_plus_text(
                    ACTIVE_MARK, text_row + 1, col, config.small_font_size, mark_color)
            ray.draw_text(name, name_col, text_row, NAME_FONT_SIZE, color)

        in_settings = self.selected_option == "KeyboardSettings"
        if is_selected and not in_settings:
            draw_row(config.active_tab_color, DrawingHelper.darken(config.lime_color, 25))
        elif is_selected:
            # In its settings: clicking the name goes back to editing the keys.
            selected_background = DrawingHelper.darken(config.lime_color, 25)
            DrawingHelper.generic_clickable(
                row, 0, self.panel_width - gear_width - config.small_padding * 2, ROW_HEIGHT,
                lambda r, c: draw_row(config.active_tab_color, selected_background),
                lambda r, c: draw_row(DrawingHelper.brighten(config.active_tab_color),
                                      DrawingHelper.darken(config.lime_color, 15)),
                self.open_keyboard, [info.id])
        else:
            DrawingHelper.generic_clickable(
                row, 0, self.panel_width, ROW_HEIGHT,
                lambda r, c: draw_row(config.default_text_color),
                lambda r, c: draw_row(DrawingHelper.brighten(config.default_text_color),
                                      DrawingHelper.brighten(config.lime_color, 25)),
                self.open_keyboard, [info.id])

        if is_selected:
            gear_col = self.panel_width - gear_width - config.small_padding
            gear_color = config.active_tab_color if in_settings else config.default_text_color
            # The gear toggles the settings screen.
            DrawingHelper.clickable_link(
                SETTINGS_MARK, text_row, gear_col, NAME_FONT_SIZE, gear_color,
                self.show, ["Keyboard" if in_settings else "KeyboardSettings"])
        return row + ROW_HEIGHT

    def draw_option(self, text: str, option: str, row: int, font_size: int) -> int:
        if self.selected_option == option:
            ray.draw_text(text, config.list_padding, row, font_size, config.active_tab_color)
        else:
            DrawingHelper.generic_clickable(
                row, config.list_padding, self.panel_width - config.list_padding, font_size,
                lambda r, c: ray.draw_text(text, c, r, font_size, config.default_text_color),
                lambda r, c: ray.draw_text(text, c, r, font_size,
                                           DrawingHelper.brighten(config.default_text_color)),
                self.show, [option])
        return row + font_size

    def draw_history(self, bottom: int) -> int:
        if self.selected_option != "Keyboard" or not self.on_history:
            return bottom
        actions: list[tuple[Action, str]] = [
            ('undo', 'Undo'), ('redo', 'Redo'), ('reset', 'Reset Session'),
        ]
        row = bottom - len(actions) * (ROW_HEIGHT + config.small_padding)
        for index, (action, label) in enumerate(actions):
            DrawingHelper.button(
                label, False, row + index * (ROW_HEIGHT + config.small_padding),
                config.list_padding, config.small_font_size, self.on_history, [action],
                enabled=YAML_Config().history.available(action),
            )
        return row

    def draw(self):
        ray.draw_rectangle(0, 0, self.panel_width, config.window_height, config.lime_color)

        row = config.list_padding
        ray.draw_text("Keyboards", config.list_padding, row, config.small_font_size, ray.DARKGRAY)
        row += config.small_font_size + config.small_padding

        manager = keyboard_manager()
        showing_keyboard = self.selected_option in ("Keyboard", "KeyboardSettings")
        help_row = config.window_height - config.list_padding - config.font_size
        bottom = self.draw_history(help_row)
        keyboards = manager.keyboards()
        visible = self.scroll.draw(
            [info.id for info in keyboards], manager.selected_id, 0, row,
            self.panel_width, bottom - row - ROW_HEIGHT, ROW_HEIGHT,
        )
        for index in visible:
            info = keyboards[index]
            row = self.draw_keyboard_row(
                info, row,
                is_selected=showing_keyboard and info.id == manager.selected_id,
                is_active=info.id == manager.active_id)

        # The pager occupies the next row when the keyboard list overflows.
        if len(visible) < len(keyboards):
            row += ROW_HEIGHT
        self.draw_option("+ New", "NewKeyboard", row + config.small_padding, NAME_FONT_SIZE)

        self.draw_option("Help", "Help", help_row, config.font_size)
