import pyray as ray

from src.components import tooltip
from src.components.confirmation import Choice, Confirmation
from src.components.scroll import EditorScroll
from src.config import config
from src.devices.keyboard_controller import KeyboardController
from src.logic.edit_history import Action
from src.logic.keyboards import keyboard_manager
from src.logic.merge_kb_config import RemovalTarget, merge_into_karabiner_config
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
        self.layer_tabs_view = LayerTabsView(self.layer, self.layer_deleted, self.request_merge)
        self.list_panel.on_history = self.request_history
        self.scroll = EditorScroll()
        self.question: Confirmation | None = None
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

    def dismiss(self) -> None:
        self.question = None

    def request_history(self, action: Action) -> None:
        if not YAML_Config().history.available(action):
            return
        dirty = bool(self.edit_view.changed_tabs())
        if action != 'reset' and not dirty:
            self._restore(action)
            return
        title = 'Discard the unconfirmed edit?'
        detail = 'The unconfirmed edit will be discarded.' if dirty else ''
        if action == 'reset':
            title = 'Reset this keyboard to the start of the session?'
            detail = ('Restore keys and layers to when you first opened this keyboard. '
                      'You can undo the reset. ' + detail)
        self.question = Confirmation(
            title, detail + ' Karabiner will not change until you merge.',
            [Choice(action.title(), lambda: self._restore(action))],
        )

    def _restore(self, action: Action) -> None:
        self.edit_view.reset_current_key()
        self.layer_tabs_view.cancel_delete()
        self.layer_tabs_view.merge_feedback_state = None
        YAML_Config().restore(action)
        self.sync_selection()

    def request_merge(self) -> None:
        tabs = self.edit_view.changed_tabs()
        editing = self.current_key[0]
        if not tabs or editing is None:
            self._merge()
            return
        # changed_tabs puts the visible tab first; that's the one Save keeps.
        section = self.edit_view.sections[tabs[0]]
        # Only explain a button that can't be pressed.
        reasons = []
        if not section.can_submit():
            reasons.append(f'Finish the {tabs[0]} edit to save it.')
        can_discard = YAML_Config().last_save_ok
        if not can_discard:
            reasons.append("The last save failed, so there's no saved version to go back to.")
        detail = ' '.join(reasons)

        def confirm() -> None:
            section.submit()
            if self.current_key[0] is None and YAML_Config().last_save_ok:
                self._merge()

        def discard() -> None:
            self.edit_view.reset_current_key()
            self._merge()

        self.question = Confirmation('You have unsaved changes', detail, [
            Choice('Save & Merge', confirm, section.can_submit()),
            Choice('Discard & Merge', discard, can_discard),
        ])

    def _merge(self, approved: RemovalTarget | None = None) -> None:
        def confirm_removal(target: RemovalTarget) -> bool:
            # The user can switch profiles while the question is open.
            if target == approved:
                return True
            changed = 'The selected profile changed. ' if approved else ''
            self.question = Confirmation(
                'Remove the installed mappings?',
                changed + 'This keyboard has no mappings. Merging removes the KBKeyboard '
                'rule from the selected Karabiner profile. Other rules are not affected.',
                [Choice('Remove & Merge', lambda: self._merge(target))],
            )
            return False

        success = merge_into_karabiner_config(confirm_removal)
        if self.question is None:
            self.layer_tabs_view.show_merge_result(success)

    def sync_selection(self) -> None:
        """Reset editor state when the keyboard or the screen changes."""
        option = self.list_panel.selected_option
        keyboard_id = keyboard_manager().selected_id
        if keyboard_id != self.shown_keyboard_id or option != self.last_option:
            self.dismiss()
            self.layer_tabs_view.cancel_delete()
            self.layer_tabs_view.merge_feedback_state = None
            self.scroll = EditorScroll()
            KeyboardController.keys_held_down.clear()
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

        tooltip.begin_frame()
        self.sync_selection()
        if self.question is not None:
            self.question.draw(left_panel_width, self.dismiss)
            return
        option = self.list_panel.selected_option
        if option == "Keyboard":
            shortcut = (KeyboardController.history_shortcut()
                        if self.current_key[0] is None else None)
            if shortcut:
                self.request_history(shortcut)
            offset = self.scroll.begin(left_panel_width)
            row = self.layer_tabs_view.draw_tabs(config.small_padding * 3 - offset, col)
            row = self.keyboard_view.draw_keyboard(
                col, row + config.small_padding * 2, listen=shortcut is None,
            )
            bottom = self.edit_view.draw_edit_section(col, row + config.small_padding * 2)
            self.scroll.finish(bottom)
            tooltip.draw_tooltip()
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
