import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.config import config
from src.logic.event_bus import EventBus
from src.logic.global_state import GlobalState
from src.logic.yaml_config import YAML_Config
from src.panels.base_panel import BaseView
from src.views.section_types.conditional_section_view import ConditionalSectionView
from src.views.section_types.keybind_section_view import KeybindSectionView
from src.views.section_types.layer_section_view import LayerSectionView
from src.views.section_types.osm_section_view import OSMSectionView
from src.views.section_types.shell_section_view import ShellSectionView


class EditView(BaseView):
    def __init__(self, current_key):
        super().__init__()
        EventBus().register('key_click', self)
        self.current_key = current_key
        self.sections = {
            "Keybind": KeybindSectionView(current_key, self.reset_current_key),
            "Layer": LayerSectionView(current_key, self.reset_current_key),
            "One-Shot": OSMSectionView(current_key, self.reset_current_key),
            "Shell": ShellSectionView(current_key, self.reset_current_key),
            "Conditional": ConditionalSectionView(current_key, self.reset_current_key)
        }
        self.section_shown = self.sections["Keybind"]
        self._opened: dict[str, object] = {}

    def changed_tabs(self) -> list[str]:
        """Put the visible tab first, but don't miss edits on hidden tabs."""
        if self.current_key[0] is None:
            return []
        changed = [name for name, section in self.sections.items()
                   if section.draft() != self._opened.get(name)]
        return sorted(changed, key=lambda name: self.sections[name] is not self.section_shown)

    def reset_current_key(self):
        GlobalState().input_focus = 'keyboard'
        self.current_key[0] = None
        EventBus().notify('key_click')

    def clear_key(self):
        YAML_Config().save(self.current_key[0].split(':')[0], self.current_key[0].split(':')[1], None, None)
        self.reset_current_key()

    # Clicked on a new key in keyboard
    def notify(self):
        for section in self.sections.values():
            section.reset_values()

        if self.current_key[0] is None:
            return

        key_type = YAML_Config().key_type(*(self.current_key[0].split(":")))
        if key_type in ['single', 'multi']:
            self.section_shown = self.sections["Keybind"]
        elif key_type == 'shell':
            self.section_shown = self.sections["Shell"]
        elif key_type == 'conditional':
            self.section_shown = self.sections["Conditional"]
        elif key_type.split('|')[0] == 'layer':
            self.section_shown = self.sections["Layer"]
        elif key_type == 'osm':
            self.section_shown = self.sections["One-Shot"]
        else:
            self.section_shown = self.sections["Keybind"]

        if key_type:
            self.section_shown.set_values(self.current_key)
            # Always load conditional section data (if it exists) regardless of which section is shown
            if self.section_shown != self.sections["Conditional"]:
                self.sections["Conditional"].set_values(self.current_key)
        self._opened = {name: section.draft() for name, section in self.sections.items()}

    def draw_section_titles(self, row, col):
        def click_callback(section_name):
            self.section_shown = self.sections[section_name]

        # Check if current key has an 'if' variable for conditional indicator
        has_if_condition = False
        if self.current_key[0]:
            layer, key = self.current_key[0].split(':')
            has_if_condition = YAML_Config().get_if_variable(layer, key) is not None

        for section_name, section_view in self.sections.items():
            selected = self.section_shown is section_view
            if section_name == "Conditional" and has_if_condition:
                width = DrawingHelper.button_with_color(
                    section_name, selected, row, col, config.font_size,
                    click_callback, [section_name], ray.ORANGE,
                )
            else:
                width = DrawingHelper.button(
                    section_name, selected, row, col, config.font_size,
                    click_callback, [section_name],
                )

            col += width + config.small_padding

        DrawingHelper.clickable_link("Clear Key", row + config.small_padding, col + config.generic_padding, config.font_size, ray.MAROON, self.clear_key, [])

        return row + config.font_size + config.generic_padding

    def draw_edit_section(self, col: int, row: int) -> int:
        if not self.current_key[0]:
            return row

        DrawingHelper.clickable_link("X", row, config.window_width - 50, config.font_size, ray.MAROON, self.reset_current_key, [])
        row = self.draw_section_titles(row, col)
        return self.section_shown.draw_section(row, col)
