from typing import Any

import pyray as ray

from src.components import tooltip
from src.components.drawing_helper import DrawingHelper
from src.components.slider import Slider
from src.config import config
from src.devices.key_recorder import KeyRecorder
from src.devices.keyboard_controller import KeyboardController
from src.logic.global_state import GlobalState
from src.logic.key_codes import display_label
from src.logic.key_mappings import is_one_shot_tap
from src.logic.layer_guidance import has_return_path
from src.logic.yaml_config import MAX_HOLD_DELAY_MS, YAML_Config, layer_target
from src.panels.base_panel import BaseView


def _tip(row: int, col: int, width: int, height: int, text: str) -> None:
    mouse = ray.get_mouse_position()
    if DrawingHelper.is_mouse_over(mouse.x, mouse.y, col, row, width, height):
        tooltip.hover(text, bounds=(row, row + height))


class LayerSectionView(BaseView):
    def __init__(self, current_key, reset_current_key_callback):
        super().__init__()
        self.current_key = current_key
        self.reset_current_key_callback = reset_current_key_callback
        self.recorder = KeyRecorder()
        self.reset_values()

    def click_layer_callback(self, layer):
        # A new layer is only chosen here; saving the key creates it.
        self.state['layer'] = layer

    def click_layer_type_callback(self, layer_type):
        self.state['layer_type'] = layer_type

    def draft(self) -> tuple:
        return (self.state['layer'], self.state['layer_type'],
                tuple(self.state['tap_key'] or ()), self.hold_delay.value)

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
        layer, key = self.current_key[0].split(':')
        YAML_Config().save(layer, key, save_type, save_data,
                           hold_delay=self.hold_delay.value)
        self.reset_current_key_callback()

    def draw_layers(self, row: int, col: int) -> int:
        layers = YAML_Config().layers()
        new_layer = max(layers, default=-1) + 1
        start = col
        pad = config.small_padding
        size = config.small_font_size
        for layer in [*layers, new_layer]:
            text = str(layer) if layer else 'Default'
            chosen = self.state['layer'] == layer
            if layer == new_layer:
                text = 'New Layer'
                target = self.state['layer']
                chosen = target is not None and target not in layers
            width = ray.measure_text(text, size) + 2 * pad
            if col != start and col + width > config.window_width - pad:
                row += size + 3 * pad
                col = start
            DrawingHelper.button(text, chosen, row, col, size,
                                 self.click_layer_callback, [layer])
            if layer == new_layer:
                _tip(row, col, width, size + 2 * pad,
                     f'Confirm to create Layer {layer} and use it as the destination.')
            col += width + pad
        return row + size + config.generic_padding

    def draw_layer_types(self, row: int, col: int) -> int:
        tips = {
            'MO': 'Momentary: hold to activate a higher layer. Release to turn it off.',
            'LT': ('Layer tap: hold for a higher layer. Tap alone to send the tap key '
                   'or, if empty, the original key.'),
            'TO': ('Tap alone to switch layers and stay there. This also sends the '
                   'original key. Use another TO key to switch back.'),
        }
        size = config.small_font_size
        for mode, tip in tips.items():
            width = DrawingHelper.button(
                mode, self.state['layer_type'] == mode, row, col, size,
                self.click_layer_type_callback, [mode],
            )
            _tip(row, col, width, size + 2 * config.small_padding, tip)
            col += width + config.small_padding
        return row + size + config.generic_padding

    def add_tap_key(self):
        if GlobalState().input_focus == 'edit_view':
            steps = KeyboardController.record(self.recorder)
            if steps:
                # Keep the full array (e.g., ['left_shift', 'hyphen'])
                # Will be split into key_code + modifiers in merge_kb_config.py
                self.state['tap_key'] = steps[-1]
        else:
            self.recorder.reset()

    def draw_tap_key_input(self, row: int, col: int) -> int:
        start = col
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
            col += DrawingHelper.draw_unicode_plus_text(
                '(press a key or keep original)', row, col,
                config.small_font_size, config.hint_color,
            )

        _tip(row, start, col - start, config.small_font_size,
             'Leave empty to send the original key on a tap. Record only modifiers '
             'to apply them to the next key instead.')
        self.add_tap_key()
        return row + config.small_font_size + 2 * config.small_padding

    def draw_hold_delay(self, row: int, col: int) -> int:
        size = config.small_font_size
        pad = config.small_padding
        height = size + 2 * pad
        width = config.window_width - col - config.generic_padding
        label = 'Hold delay:'
        ray.draw_text(label, col, row + pad, size, ray.BLACK)
        left = col + ray.measure_text(label, size) + 2 * pad
        readout = ray.measure_text(f'{MAX_HOLD_DELAY_MS} ms', size)
        track = min(240, width - (left - col) - readout - 2 * pad)
        self.hold_delay.draw(row, left, track, height)
        delay = self.hold_delay.value
        value = f'{delay} ms' if delay else 'Off'
        ray.draw_text(value, left + track + 2 * pad, row + pad, size, ray.BLACK)
        row += height + pad

        if delay:
            # One line at the default window width; a second one scrolls.
            hint = (f'Other keys use the layer after {delay} ms; its MO and LT keys '
                    'work at once. Pressing this key alone still taps.')
        else:
            hint = ('The layer starts immediately. Add a delay to avoid switching '
                    'layers when your keystrokes overlap.')
        for line in tooltip.wrap_text(hint, width):
            ray.draw_text(line, col, row, size, ray.BLACK)
            row += size + pad
        return row + pad

    def draw_return_warning(self, row: int, col: int, target: int) -> int:
        if has_return_path(YAML_Config().data['layers'], target, self.current_key[0]):
            return row
        text = ('Warning: No guaranteed return to Default. '
                f'On Layer {target}, add a TO key for Default.')
        size = config.small_font_size
        pad = config.small_padding
        lines = tooltip.wrap_text(text, config.window_width - col - 3 * pad)
        width = max(ray.measure_text(line, size) for line in lines) + 2 * pad
        height = len(lines) * (size + pad) + pad
        ray.draw_rectangle(col, row, width, height, ray.ORANGE)
        for i, line in enumerate(lines):
            ray.draw_text(line, col + pad, row + pad + i * (size + pad), size, ray.BLACK)
        return row + height + pad

    def draw_section(self, row: int, col: int) -> int:
        row = self.draw_layers(row, col)
        row = self.draw_layer_types(row, col)

        # Show tap key input only when LT is selected
        if self.state['layer_type'] == 'LT':
            row = self.draw_tap_key_input(row, col)
            row = self.draw_hold_delay(row, col)
        elif self.state['layer_type'] == 'TO' and self.state['layer'] is not None:
            row = self.draw_return_warning(row, col, self.state['layer'])

        DrawingHelper.button('Confirm', False, row, col, config.small_font_size,
                             self.submit, [], enabled=self.can_submit())
        return row + config.small_font_size + 2 * config.small_padding

    def reset_values(self) -> None:
        self.state: dict[str, Any] = {'layer': None, 'layer_type': None, 'tap_key': None}
        self.hold_delay = Slider(MAX_HOLD_DELAY_MS, step=10)
        self.recorder.reset()

    def set_values(self, current_key: list[str]) -> None:
        self.reset_values()
        layer, key = current_key[0].split(':')
        layer_type = YAML_Config().key_type(layer, key).split('|')[1]
        layer_data = YAML_Config().key_overriddes(layer, key)[1]
        self.hold_delay.value = YAML_Config().get_hold_delay(layer, key)
        self.state['layer_type'] = layer_type
        # The layer number, or None if the file has something else there
        self.state['layer'] = layer_target('layer|' + layer_type, layer_data)

        # data is the layer number, or 'number|tap key' (e.g. '1|left_shift + hyphen')
        if isinstance(layer_data, str):
            tap_key_str = layer_data.partition('|')[2]
            if tap_key_str:
                self.state['tap_key'] = tap_key_str.split(' + ')

