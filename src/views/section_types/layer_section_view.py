from typing import Any

import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.config import config
from src.devices.key_recorder import KeyRecorder
from src.devices.keyboard_controller import KeyboardController
from src.logic.global_state import GlobalState
from src.logic.key_codes import display_label
from src.logic.key_mappings import is_one_shot_tap
from src.logic.yaml_config import YAML_Config, layer_target
from src.panels.base_panel import BaseView


class LayerSectionView(BaseView):
    def __init__(self, current_key, reset_current_key_callback):
        super().__init__()
        self.state: dict[str, Any] = {'layer': None, 'layer_type': None, 'tap_key': None}
        self.current_key = current_key
        self.reset_current_key_callback = reset_current_key_callback
        self.recorder = KeyRecorder()

    def click_layer_callback(self, layer):
        # A new layer is only chosen here; saving the key creates it.
        self.state['layer'] = layer

    def click_layer_type_callback(self, layer_type):
        self.state['layer_type'] = layer_type

    def can_submit(self) -> bool:
        return self.state['layer'] is not None and self.state['layer_type'] is not None

    def submit(self):
        if not self.can_submit():
            return
        save_type = "layer|" + self.state['layer_type']
        if self.state['layer_type'] == 'LT' and self.state['tap_key'] is not None:
            # Join the array with ' + ' (e.g., ['left_shift', 'hyphen'] -> '1|left_shift + hyphen')
            save_data = str(self.state['layer']) + '|' + ' + '.join(self.state['tap_key'])
        else:
            save_data = self.state['layer']
        YAML_Config().save(self.current_key[0].split(':')[0], self.current_key[0].split(':')[1], save_type, save_data)
        self.reset_current_key_callback()

    def draw_layers(self, row, col):
        layers = YAML_Config().layers()
        for layer in layers:
            text = str(layer) if layer > 0 else "Default"
            col += DrawingHelper.button(text, self.state['layer'] == layer, row, col, config.small_font_size, self.click_layer_callback, [layer])
            col += config.small_padding

        text = "New Layer"
        new_layer = max(layers, default=-1) + 1
        chosen = self.state['layer'] is not None and self.state['layer'] not in layers
        col += DrawingHelper.button(text, chosen, row, col, config.small_font_size, self.click_layer_callback, [new_layer])
        col += config.small_padding

        return row + config.small_font_size + config.generic_padding

    def draw_layer_types(self, row, col):
        layer_types = ['MO', 'LT', 'TO'] # Momentary, Momentary w Tap, Toggle
        for layer_type in layer_types:
            col += DrawingHelper.button(layer_type, self.state['layer_type'] == layer_type, row, col, config.small_font_size, self.click_layer_type_callback, [layer_type])
            col += config.small_padding

        return row + config.small_font_size + config.generic_padding

    def add_tap_key(self):
        if GlobalState().input_focus == 'edit_view':
            steps = KeyboardController.record(self.recorder)
            if steps:
                # Keep the full array (e.g., ['left_shift', 'hyphen'])
                # Will be split into key_code + modifiers in merge_kb_config.py
                self.state['tap_key'] = steps[-1]
        else:
            self.recorder.reset()

    def draw_tap_key_input(self, row, col):
        DrawingHelper.draw_unicode_plus_text("Tap Key:", row, col, config.small_font_size, ray.BLACK)
        col += DrawingHelper.measure_unicode_plus_text("Tap Key:", config.small_font_size) + config.generic_padding * 2

        if self.state['tap_key']:
            # self.state['tap_key'] is an array like ['left_shift', 'hyphen']
            tap_text = ''.join([display_label(key) for key in self.state['tap_key']])
            if is_one_shot_tap(self.state['tap_key']):
                tap_text += " (one-shot: applies to the next key)"
            DrawingHelper.draw_unicode_plus_text(tap_text, row, col, config.small_font_size, ray.BLACK)
            col += DrawingHelper.measure_unicode_plus_text(tap_text, config.small_font_size) + config.small_padding * 5

            def clear_tap_key():
                self.state['tap_key'] = None
            DrawingHelper.clickable_link("Clear", row, col, config.small_font_size, ray.MAROON, clear_tap_key, [])
        else:
            DrawingHelper.draw_unicode_plus_text("(press a key or leave empty for default)", row, col, config.small_font_size, config.hint_color)

        self.add_tap_key()
        return row + config.small_font_size + config.generic_padding

    def draw_section(self, row, col):
        row = self.draw_layers(row, col)
        row = self.draw_layer_types(row, col)

        # Show tap key input only when LT is selected
        if self.state['layer_type'] == 'LT':
            row = self.draw_tap_key_input(row, col)

        DrawingHelper.button("Confirm", False, row, col, config.small_font_size, self.submit, [],
                             enabled=self.can_submit())

    def reset_values(self):
        self.state: dict[str, Any] = {'layer': None, 'layer_type': None, 'tap_key': None}
        self.recorder.reset()

    def set_values(self, current_key):
        self.reset_values()
        layer_type = YAML_Config().key_type(current_key[0].split(':')[0], current_key[0].split(':')[1]).split('|')[1]
        layer_data = YAML_Config().key_overriddes(current_key[0].split(':')[0], current_key[0].split(':')[1])[1]
        self.state['layer_type'] = layer_type
        # The layer number, or None if the file has something else there
        self.state['layer'] = layer_target('layer|' + layer_type, layer_data)

        # data is the layer number, or 'number|tap key' (e.g. '1|left_shift + hyphen')
        if isinstance(layer_data, str):
            tap_key_str = layer_data.partition('|')[2]
            if tap_key_str:
                self.state['tap_key'] = tap_key_str.split(' + ')

