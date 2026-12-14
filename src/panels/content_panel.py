import pyray as ray

from src.config import config
from src.logic.keyboards import keyboard_manager
from src.logic.notices import notices
from src.logic.yaml_config import YAML_Config
from src.panels.base_panel import BaseView
from src.versions.update_view import UpdateView
from src.versions.updater import Updater
from src.views.edit_view import EditView
from src.views.help_view import HelpView
from src.views.keyboard_forms import KeyboardSettingsView, NewKeyboardView
from src.views.keyboard_view import KeyboardView
from src.views.layer_tabs_view import LayerTabsView
from src.views.notice_view import NoticeView, StatisticsNoticeView


class ContentPanel(BaseView):
    def __init__(self, list_panel):
        super().__init__()
        self.list_panel = list_panel
        self.background_color = config.background_color
        self.layer = [0]
        self.current_key: list[str | None] = [None]  # 'layer:key' being edited
        self.keyboard_view = KeyboardView(self.layer, self.current_key)
        self.edit_view = EditView(self.current_key)
        self.layer_tabs_view = LayerTabsView(self.layer, self.layer_deleted)
        self.updater = Updater()  # shared by the update banner and Help
        self.help_view = HelpView(self.updater)
        self.update_view = UpdateView(self.updater)
        self.notice_view = NoticeView(notices)
        self.statistics_notice_view = StatisticsNoticeView()
        self.new_keyboard_view = NewKeyboardView(self.open_keyboard)
        self.keyboard_settings_view = KeyboardSettingsView(self.open_keyboard)
        self.shown_keyboard_id = keyboard_manager().selected_id
        self.last_option = self.list_panel.selected_option

    def open_keyboard(self, keyboard_id: str) -> None:
        """Select a keyboard and show its editor."""
        self.list_panel.open_keyboard(keyboard_id)

    def layer_deleted(self, layer: int, removed: list[tuple[int, str]]) -> None:
        """Leave a deleted layer, and close the editor if its key is gone."""
        if self.layer[0] == layer:
            self.layer[0] = 0
        editing = self.current_key[0]
        if editing is not None:
            key_layer, key = editing.split(':')
            if int(key_layer) == layer or (int(key_layer), key) in removed:
                self.edit_view.reset_current_key()

    def sync_selection(self) -> None:
        """Reset editor state when the keyboard or the screen changes."""
        option = self.list_panel.selected_option
        keyboard_id = keyboard_manager().selected_id
        if keyboard_id != self.shown_keyboard_id:
            self.shown_keyboard_id = keyboard_id
            self.layer[0] = 0
            self.edit_view.reset_current_key()
        if option != self.last_option:
            self.last_option = option
            if self.current_key[0] is not None:
                self.edit_view.reset_current_key()
            if option == "NewKeyboard":
                self.new_keyboard_view.reset()
            elif option == "KeyboardSettings":
                self.keyboard_settings_view.reset()
        if self.layer[0] not in YAML_Config().layers():
            self.layer[0] = 0

    def draw(self):
        left_panel_width = self.list_panel.panel_width
        col = left_panel_width + config.generic_padding

        # Draw the background for the content panel
        ray.draw_rectangle(left_panel_width, 0, config.window_width - left_panel_width, config.window_height,
                      self.background_color)

        self.sync_selection()
        option = self.list_panel.selected_option
        if option == "Keyboard":
            row = self.layer_tabs_view.draw_tabs(config.small_padding*3, col)
            row = self.keyboard_view.draw_keyboard(col, row + config.small_padding*2)
            self.edit_view.draw_edit_section(col, row + config.small_padding*2)
        elif option == "NewKeyboard":
            self.new_keyboard_view.draw_view(col, config.generic_padding)
        elif option == "KeyboardSettings":
            self.keyboard_settings_view.draw_view(col, config.generic_padding)
        elif option == "Help":
            self.help_view.draw_help(col, config.generic_padding)

        # Banners stack up from the bottom-right corner: updates, errors, then
        # the one-time note about usage statistics.
        pad = config.generic_padding
        right = config.window_width - pad
        bottom = config.window_height - pad
        for view in (self.update_view, self.notice_view, self.statistics_notice_view):
            top = view.draw(left_panel_width + pad, bottom, right)
            if top != bottom:
                bottom = top - pad
