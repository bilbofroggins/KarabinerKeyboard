"""Content-panel screens for creating and managing keyboards."""
import logging
import os
import subprocess
from collections.abc import Callable

import pyray as ray
import yaml

from src.components.drawing_helper import DrawingHelper
from src.components.scroll import ListScroll
from src.components.text_input import TextInput
from src.config import config
from src.logic.keyboards import keyboard_manager
from src.logic.layouts import DEFAULT_LAYOUT_ID, Layout, app_catalog
from src.logic.notices import describe_os_error
from src.panels.base_panel import BaseView
from src.panels.list_panel import ACTIVE_MARK, fit_text

logger = logging.getLogger(__name__)

PICKER_LIST_WIDTH = 220
PICKER_ROW_HEIGHT = config.small_font_size + config.small_padding * 2
NAME_INPUT_WIDTH = 300
MAX_ERROR_LINES = 3


def open_layouts_folder() -> None:
    """Open the user layouts folder in Finder, creating it if needed."""
    try:
        os.makedirs(config.layouts_dir, exist_ok=True)
        subprocess.run(['open', config.layouts_dir], check=False)
    except OSError as e:
        logger.error("Failed to open layouts folder: %s", str(e))


def draw_layout_preview(layout: Layout, row: int, col: int, max_width: int,
                        max_height: int) -> None:
    """Draw the layout's keys as plain rectangles, scaled to fit."""
    if layout.width <= 0 or layout.height <= 0:
        return
    unit = min(max_width / layout.width, max_height / layout.height)
    gap = max(1.0, unit * 0.08)
    for key in layout.keys:
        x = col + key.x * unit
        y = row + key.y * unit
        ray.draw_rectangle(int(x), int(y), max(1, int(key.w * unit - gap)),
                           max(1, int(key.h * unit - gap)), ray.LIGHTGRAY)


def draw_section_label(text: str, row: int, col: int) -> int:
    ray.draw_text(text, col, row, config.small_font_size, ray.DARKGRAY)
    return row + config.small_font_size + config.small_padding


class LayoutPicker:
    """A list of the available layouts with a preview of the chosen one."""

    def __init__(self, on_choose: Callable[[str], None] | None = None) -> None:
        self.selected_id = DEFAULT_LAYOUT_ID
        self.on_choose = on_choose  # called when the user clicks a layout
        self.scroll = ListScroll()

    def choose(self, layout_id: str) -> None:
        self.selected_id = layout_id
        if self.on_choose is not None:
            self.on_choose(layout_id)

    def selected_layout(self) -> Layout | None:
        return app_catalog().get(self.selected_id)

    def draw_row(self, layout: Layout, row: int, col: int) -> None:
        label = layout.name if layout.source == 'builtin' else layout.name + ' (custom)'
        label = fit_text(label, PICKER_LIST_WIDTH - 2 * config.small_padding,
                         config.small_font_size)
        is_selected = layout.id == self.selected_id

        def draw(r, c, hovered=False):
            if is_selected:
                color = config.button_color
            elif hovered:
                color = DrawingHelper.brighten(config.background_color, 40)
            else:
                color = config.background_color
            ray.draw_rectangle(c, r, PICKER_LIST_WIDTH, PICKER_ROW_HEIGHT, color)
            ray.draw_text(label, c + config.small_padding, r + config.small_padding,
                          config.small_font_size, config.default_text_color)

        DrawingHelper.generic_clickable(
            row, col, PICKER_LIST_WIDTH, PICKER_ROW_HEIGHT,
            lambda r, c: draw(r, c), lambda r, c: draw(r, c, hovered=True),
            self.choose, [layout.id])

    def draw(self, row: int, col: int, width: int, height: int) -> int:
        """Draw the picker in the given box and return the row below it."""
        layouts = app_catalog().ordered()
        if self.selected_id not in app_catalog().layouts and layouts:
            self.selected_id = layouts[0].id

        list_row = row
        visible = self.scroll.draw(
            [layout.id for layout in layouts], self.selected_id, col, row,
            PICKER_LIST_WIDTH, height, PICKER_ROW_HEIGHT,
        )
        for index in visible:
            self.draw_row(layouts[index], list_row, col)
            list_row += PICKER_ROW_HEIGHT

        layout = self.selected_layout()
        if layout is not None:
            preview_col = col + PICKER_LIST_WIDTH + config.generic_padding
            preview_width = width - PICKER_LIST_WIDTH - config.generic_padding
            text_row = row
            ray.draw_text(f"{len(layout.keys)} keys", preview_col, text_row,
                          config.small_font_size, config.default_text_color)
            text_row += config.small_font_size + config.small_padding
            details = [layout.description, f"by {layout.author}" if layout.author else '']
            for line in filter(None, details):
                ray.draw_text(fit_text(line, preview_width, config.small_font_size),
                              preview_col, text_row, config.small_font_size, ray.DARKGRAY)
                text_row += config.small_font_size + config.small_padding
            draw_layout_preview(layout, text_row + config.small_padding, preview_col,
                                preview_width, row + height - text_row - config.small_padding)
        return row + height


def draw_layout_errors(row: int, col: int) -> int:
    """List layout files that failed to load, so their authors can fix them."""
    errors = app_catalog().errors
    if not errors:
        return row
    for path, message in errors[:MAX_ERROR_LINES]:
        text = f"{os.path.basename(path)}: {message}"
        ray.draw_text(text[:110], col, row, config.small_font_size, config.error_color)
        row += config.small_font_size + config.small_padding
    if len(errors) > MAX_ERROR_LINES:
        ray.draw_text(f"...and {len(errors) - MAX_ERROR_LINES} more (see the log)",
                      col, row, config.small_font_size, config.error_color)
        row += config.small_font_size + config.small_padding
    return row


def draw_layout_folder_link(row: int, col: int) -> int:
    DrawingHelper.button("Open layouts folder", False, row, col, config.small_font_size,
                         open_layouts_folder, [])
    hint_col = (col + ray.measure_text("Open layouts folder", config.small_font_size)
                + config.small_padding * 2 + config.generic_padding)
    ray.draw_text("Restart the app after adding layout files there.", hint_col,
                  row + config.small_padding, config.small_font_size, ray.DARKGRAY)
    return row + config.small_font_size + config.small_padding * 3


def name_error(name: str, except_id: str | None = None) -> str | None:
    if not name.strip():
        return "Enter a name"
    if keyboard_manager().name_taken(name, except_id):
        return "A keyboard with that name already exists"
    return None


class NewKeyboardView(BaseView):
    """Name a new keyboard and pick the layout it starts from."""

    def __init__(self, on_created: Callable[[str], None]) -> None:
        super().__init__()
        self.on_created = on_created
        self.name_input = TextInput()
        self.picker = LayoutPicker()
        self.error: str | None = None

    def reset(self) -> None:
        self.name_input.set_text("")
        self.name_input.is_focused = True
        self.picker.selected_id = DEFAULT_LAYOUT_ID
        self.error = None

    def create(self) -> None:
        name = self.name_input.get_text()
        self.error = name_error(name)
        if self.error is not None:
            return
        if self.picker.selected_layout() is None:
            self.error = "Pick a layout"
            return
        try:
            keyboard_id = keyboard_manager().create(name, self.picker.selected_id)
        except OSError as e:
            logger.error("Failed to create keyboard: %s", str(e))
            self.error = f"Couldn't save the keyboard: {describe_os_error(e)}"
            return
        self.on_created(keyboard_id)

    def draw_view(self, col: int, row: int) -> None:
        width = config.window_width - col - config.generic_padding
        ray.draw_text("New keyboard", col, row, config.font_size, config.default_text_color)
        row += config.font_size + config.generic_padding

        row = draw_section_label("Name", row, col)
        self.name_input.draw(row, col, NAME_INPUT_WIDTH)
        if self.name_input.is_focused and ray.is_key_pressed(ray.KeyboardKey.KEY_ENTER):
            self.create()
        button_col = col + NAME_INPUT_WIDTH + config.generic_padding
        DrawingHelper.button("Create", False, row, button_col, config.font_size, self.create, [])
        row += config.font_size + config.small_padding * 2 + config.small_padding
        if self.error:
            ray.draw_text(self.error, col, row, config.small_font_size, config.error_color)
        row += config.small_font_size + config.small_padding * 2

        row = draw_section_label("Start from layout", row, col)
        bottom_reserved = config.small_font_size * 2 + config.generic_padding * 2
        if app_catalog().errors:
            bottom_reserved += (config.small_font_size + config.small_padding) * (MAX_ERROR_LINES + 1)
        picker_height = config.window_height - row - bottom_reserved
        row = self.picker.draw(row, col, width, picker_height) + config.small_padding

        row = draw_layout_folder_link(row, col)
        draw_layout_errors(row, col)


class KeyboardSettingsView(BaseView):
    """Rename, change the layout of, or delete the selected keyboard."""

    def __init__(self, on_done: Callable[[str], None]) -> None:
        super().__init__()
        self.on_done = on_done  # called with the keyboard id to show next
        self.name_input = TextInput()
        self.picker = LayoutPicker(self.change_layout)
        self.keyboard_id: str | None = None
        self.message: str | None = None
        self.message_is_error = False
        self.confirm_delete = False

    def reset(self) -> None:
        info = keyboard_manager().selected()
        self.keyboard_id = info.id
        self.name_input.set_text(info.name)
        self.name_input.is_focused = False
        self.picker.selected_id = info.layout
        self.message = None
        self.confirm_delete = False

    def set_message(self, text: str | None, is_error: bool = False) -> None:
        self.message = text
        self.message_is_error = is_error

    def rename(self) -> None:
        if self.keyboard_id is None:
            return
        name = self.name_input.get_text()
        error = name_error(name, self.keyboard_id)
        if error is not None:
            self.set_message(error, True)
            return
        if self.save(name=name):
            self.set_message("Renamed")

    def change_layout(self, layout_id: str) -> None:
        """Save the clicked layout straight away."""
        layout = app_catalog().get(layout_id)
        if self.keyboard_id is None or layout is None:
            return
        if layout_id == keyboard_manager().selected().layout:
            return
        if self.save(layout=layout_id):
            self.set_message(f"Layout changed to {layout.name}")

    def save(self, **changes: str) -> bool:
        """Save a rename or layout change; on failure, say why under the form."""
        if self.keyboard_id is None:
            return False
        try:
            keyboard_manager().update(self.keyboard_id, **changes)
        except (OSError, yaml.YAMLError) as e:
            logger.error("Failed to save keyboard %s: %s", self.keyboard_id, str(e))
            self.set_message(f"Couldn't save: {describe_os_error(e)}", True)
            return False
        return True

    def done(self) -> None:
        if self.keyboard_id is not None:
            self.on_done(self.keyboard_id)

    def ask_delete(self) -> None:
        self.confirm_delete = True

    def cancel_delete(self) -> None:
        self.confirm_delete = False

    def delete(self) -> None:
        if self.keyboard_id is None:
            return
        manager = keyboard_manager()
        try:
            manager.delete(self.keyboard_id)
        except (KeyError, ValueError, OSError) as e:
            logger.error("Failed to delete keyboard %s: %s", self.keyboard_id, str(e))
            self.set_message("Could not delete this keyboard", True)
            self.confirm_delete = False
            return
        self.on_done(manager.selected_id)

    def draw_status(self, row: int, col: int) -> int:
        manager = keyboard_manager()
        status = manager.merge_status(self.keyboard_id)
        if status == 'changed':
            col += DrawingHelper.draw_unicode_plus_text(
                ACTIVE_MARK, row + 1, col, config.small_font_size, config.unmerged_color) + config.small_padding
            text = "Last merged keyboard. Press 'Merge' to apply your changes."
            color = config.hint_color
        elif status != 'not_active':
            col += DrawingHelper.draw_unicode_plus_text(
                ACTIVE_MARK, row + 1, col, config.small_font_size, ray.DARKGREEN) + config.small_padding
            text, color = "Last merged keyboard. Press 'Merge' to apply it again.", ray.DARKGREEN
        else:
            text, color = "Not active. Press 'Use this keyboard' while editing it to make it active.", ray.DARKGRAY
        ray.draw_text(text, col, row, config.small_font_size, color)
        return row + config.small_font_size + config.generic_padding

    def draw_actions(self, row: int, col: int) -> int:
        if self.confirm_delete:
            text = "Delete this keyboard and all its key settings?"
            ray.draw_text(text, col, row + config.small_padding, config.small_font_size, config.error_color)
            col += ray.measure_text(text, config.small_font_size) + config.generic_padding
            col += DrawingHelper.button_with_color("Delete", False, row, col, config.small_font_size,
                                                   self.delete, [], ray.RED)
            col += config.small_padding
            DrawingHelper.button("Cancel", False, row, col, config.small_font_size,
                                 self.cancel_delete, [])
            return row + config.small_font_size + config.small_padding * 3

        if len(keyboard_manager().keyboards()) > 1:
            DrawingHelper.button_with_color("Delete...", False, row, col, config.small_font_size,
                                            self.ask_delete, [], DrawingHelper.brighten(ray.RED, 60))
        else:
            ray.draw_text("(the only keyboard can't be deleted)", col, row + config.small_padding,
                          config.small_font_size, ray.DARKGRAY)
        return row + config.small_font_size + config.small_padding * 3

    def draw_view(self, col: int, row: int) -> None:
        if self.keyboard_id != keyboard_manager().selected_id:
            self.reset()
        width = config.window_width - col - config.generic_padding
        ray.draw_text("Keyboard settings", col, row, config.font_size, config.default_text_color)
        done_width = ray.measure_text("Done", config.font_size) + config.small_padding * 2
        DrawingHelper.button("Done", False, row, col + width - done_width, config.font_size,
                             self.done, [])
        row += config.font_size + config.small_padding
        row = self.draw_status(row, col)

        row = draw_section_label("Name", row, col)
        self.name_input.draw(row, col, NAME_INPUT_WIDTH)
        if self.name_input.is_focused and ray.is_key_pressed(ray.KeyboardKey.KEY_ENTER):
            self.rename()
        DrawingHelper.button("Rename", False, row, col + NAME_INPUT_WIDTH + config.generic_padding,
                             config.font_size, self.rename, [])
        row += config.font_size + config.small_padding * 3

        row = draw_section_label("Layout (key settings are kept when you change it)", row, col)
        bottom_reserved = (config.small_font_size + config.small_padding * 3) * 3 + config.generic_padding
        picker_height = min(170, config.window_height - row - bottom_reserved)
        row = self.picker.draw(row, col, width, picker_height) + config.small_padding
        row = draw_layout_folder_link(row, col)

        row += config.small_padding
        row = self.draw_actions(row, col)
        if self.message:
            color = config.error_color if self.message_is_error else ray.DARKGREEN
            ray.draw_text(self.message, col, row, config.small_font_size, color)
