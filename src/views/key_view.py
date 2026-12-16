from collections import defaultdict

import pyray as ray

import src.panels.global_vars as g
from src.components import tooltip
from src.components.drawing_helper import DrawingHelper
from src.config import config
from src.logic.event_bus import EventBus
from src.logic.global_state import GlobalState
from src.logic.key_codes import display_label
from src.logic.key_mappings import (
    get_shifted_key,
    is_one_shot_tap,
    modification_keys,
    shift_mapping,
)
from src.logic.layer_colors import layer_color
from src.logic.layouts import LayoutKey
from src.logic.yaml_config import YAML_Config, layer_target

_KEY_TIPS = {
    '': 'Gray: pressed alone, this key keeps its original action. Click to remap.',
    'single': 'Gold: sends one key.',
    'multi': 'Brown: sends a sequence of keys in order.',
    'osm': 'Blue: hold for modifiers, or tap to apply them to the next key only.',
    'shell': 'Magenta: runs a shell command.',
    'conditional': 'Orange IF: switches a condition variable on or off.',
}


def key_tip(
    key_type: str, data: object, chord: bool, condition: bool, source: int,
    hold_delay: int = 0,
) -> str:
    tip = _KEY_TIPS.get(key_type, 'Click to edit this mapping.')
    target = layer_target(key_type, data)
    if target is not None:
        layer = 'Default' if target == 0 else f'Layer {target}'
        tap = str(data).partition('|')[2]
        output = 'the key in parentheses' if tap else 'the original key'
        hold = (f'Hold for {layer}. Release to turn it off.' if target > source
                else f'Holding cannot switch to {layer}. Only higher layers take priority.')
        if key_type == 'layer|MO':
            tip = f'MO: {hold}'
        elif key_type == 'layer|LT':
            tip = f'LT: {hold} '
            if hold_delay:
                tip += (f'The layer starts after {hold_delay} ms. Pressing another '
                        'key sooner or releasing this key alone counts as a tap, '
                        'except for that layer\'s MO and LT keys, which work '
                        'right away. ')
            if is_one_shot_tap(tap.split(' + ')):
                tip += 'Tap to apply the modifiers to the next key only.'
            else:
                tip += f'Tap to send {output}.'
        elif key_type == 'layer|TO':
            tip = (f'TO: tap alone to switch to {layer} until another TO. '
                   f'Also sends {output}.')
        tip += ' The fill matches the destination tab.'
    if key_type in ('single', 'osm') and any(
        code in modification_keys for code in str(data).split(' + ')
    ):
        tip += ('\nCorners: blue = Shift, yellow = Control, green = Option, '
                'purple = Command.')
    if chord:
        tip += ('\nMatching outlines mark a chord. Press those keys together, '
                'or click while highlighted to edit the chord.')
    if condition:
        tip += '\nOrange ?: this mapping only works when its condition is on.'
    return tip


# Chord outlines: saturated colors that stand out on the grey background and
# the light grey keys, in an order that keeps neighbours far apart.
CHORD_COLORS = (
    (255, 40, 40, 255),    # red
    (0, 220, 255, 255),    # cyan
    (255, 150, 0, 255),    # orange
    (40, 230, 40, 255),    # green
    (255, 0, 220, 255),    # magenta
    (80, 130, 255, 255),   # blue
    (180, 70, 255, 255),   # violet
    (255, 240, 0, 255),    # yellow: last, it's the faintest on a light key
)


def simultaneous_color(index: int) -> tuple[int, int, int, int]:
    """The outline color for the layer's index-th chord, in file order, so
    chords on the same layer get different colors and adding one doesn't
    recolor the others."""
    return CHORD_COLORS[index % len(CHORD_COLORS)]


class KeyView:
    """One key cap on screen. KeyboardView creates these from the layout and
    keeps them while the layout, layer and size stay the same."""

    def __init__(self, layer, layout_key: LayoutKey, current_key, row: int, col: int,
                 width: int, height: int, scale: float = 1.0):
        self.corner_mod_width = max(6, round(10 * scale))
        self.corner_mod_height = self.corner_mod_width
        self.key_color = ray.LIGHTGRAY
        self.is_hover = False
        self.sim_keys: defaultdict[str, list[str]] = defaultdict(list)
        self.chord_index: dict[str, int] = {}

        self.layer = layer
        self.current_key = current_key
        self.kb_key = layout_key.code
        self.label = layout_key.label
        self.row = row
        self.col = col
        self.width = width
        self.height = height
        self.key_height = height
        self.font_size = max(10, round(config.font_size * scale))
        self.corner_font_size = max(7, round(config.corner_font_size * scale))

    def get_mods(self, override_string):
        shift, ctrl, alt, cmd = 0, 0, 0, 0
        override_chars = override_string.split(' + ')
        for char in override_chars:
            if ('left_shift' in char or 'right_shift' in char) and override_chars[-1] not in shift_mapping:
                shift = 1
            if 'left_control' in char or 'right_control' in char:
                ctrl = 1
            if 'left_alt' in char or 'right_alt' in char:
                alt = 1
            if 'left_command' in char or 'right_command' in char:
                cmd = 1

        return [shift, ctrl, alt, cmd]

    def draw_corner_mods(self, shift, ctrl, alt, cmd):
        if shift:
            ray.draw_rectangle(self.col, self.row, self.corner_mod_width, self.corner_mod_height, ray.BLUE)
            ray.draw_text_ex(g.special_font[0], '⇧', (self.col, self.row),
                             self.corner_font_size, 0, ray.BLACK)
        if ctrl:
            ray.draw_rectangle(self.col, self.row + self.key_height - self.corner_mod_height, self.corner_mod_width, self.corner_mod_height, ray.YELLOW)
            ray.draw_text_ex(g.special_font[0], '⌃', (self.col, self.row + self.key_height - self.corner_mod_height),
                             self.corner_font_size, 0, ray.BLACK)
        if alt:
            ray.draw_rectangle(self.col + self.width - self.corner_mod_width, self.row + self.key_height - self.corner_mod_height, self.corner_mod_width, self.corner_mod_height, ray.GREEN)
            ray.draw_text_ex(g.special_font[0], '⌥', (self.col + self.width - self.corner_mod_width, self.row + self.key_height - self.corner_mod_height),
                             self.corner_font_size, 0, ray.BLACK)
        if cmd:
            ray.draw_rectangle(self.col + self.width - self.corner_mod_width, self.row, self.corner_mod_width, self.corner_mod_height, ray.PURPLE)
            ray.draw_text_ex(g.special_font[0], '⌘', (self.col + self.width - self.corner_mod_width, self.row),
                             self.corner_font_size, 0, ray.BLACK)

    def get_brightness_value(self):
        frame = GlobalState().frame
        speed = 60
        val = 100 * (1 - abs((frame % speed) - (speed / 2)) / (speed / 2)) ** 2
        return val

    def adjust_key_color(self, color, darken=False):
        real_color = color
        if self.current_key[0] is not None:
            current_key_layer = int(self.current_key[0].split(":")[0])
            current_key_chars = self.current_key[0].split(":")[1].split(',')
            if self.layer[0] == current_key_layer and self.kb_key in current_key_chars:
                if darken:
                    real_color = DrawingHelper.darken(color, int(self.get_brightness_value()))
                else:
                    real_color = DrawingHelper.brighten(color, int(self.get_brightness_value()))
        if darken:
            return DrawingHelper.darken(tuple(real_color), 50)
        return real_color

    def update_sim_outline_data(self):
        self.sim_keys = defaultdict(list)
        self.chord_index: dict[str, int] = {}
        for index, key in enumerate(YAML_Config().all_simultaneous_overrides(self.layer[0])):
            self.chord_index[key] = index
            for k in key.split(','):
                self.sim_keys[k].append(key)

    def draw_sim_outlines(self):
        if self.kb_key in self.sim_keys:
            start_row, start_col, start_width, start_height = self.row, self.col, self.width, self.height
            for chord in self.sim_keys[self.kb_key]:
                rec = ray.Rectangle(start_col, start_row, start_width, start_height)
                ray.draw_rectangle_lines_ex(rec, 2, simultaneous_color(self.chord_index[chord]))
                start_row -= 2
                start_col -= 2
                start_width += 4
                start_height += 4

    def draw_key(self):
        override = YAML_Config().key_overriddes(self.layer[0], self.kb_key)
        key_type = YAML_Config().key_type(self.layer[0], self.kb_key)
        if_variable = YAML_Config().get_if_variable(self.layer[0], self.kb_key)

        key_text = self.label

        self.update_sim_outline_data()

        def draw_callback(row, col):
            ray.draw_rectangle(col, row, self.width, self.key_height,
                               self.adjust_key_color(self.key_color, self.kb_key in GlobalState().highlighted_chord_to_show()))
            self.is_hover = False
        def hover_callback(row, col):
            ray.draw_rectangle(col, row, self.width, self.key_height,
                               self.adjust_key_color(self.key_color, True))
            if not self.is_hover:
                GlobalState().highlighted_keys = []
                GlobalState().highlighted_keys.append([self.kb_key])
                for chord in self.sim_keys[self.kb_key]:
                    GlobalState().highlighted_keys.append(chord.split(','))

                GlobalState().highlighted_frame_start = GlobalState().frame
            self.is_hover = True
            tooltip.hover(
                key_tip(key_type, override[1], bool(self.sim_keys[self.kb_key]),
                        bool(if_variable), self.layer[0],
                        YAML_Config().get_hold_delay(self.layer[0], self.kb_key)),
                bounds=(row, row + self.key_height),
            )

        def click_callback():
            GlobalState().input_focus = 'edit_view'
            # Use the currently highlighted chord instead of just the single key
            highlighted_chord = GlobalState().highlighted_chord_to_show()
            if highlighted_chord:
                chord_key = ','.join(highlighted_chord)
            else:
                chord_key = self.kb_key
            self.current_key[0] = str(self.layer[0]) + ":" + chord_key
            EventBus().notify('key_click')

        DrawingHelper.generic_clickable(self.row, self.col, self.width, self.key_height, draw_callback, hover_callback, click_callback)

        if key_type == 'single':
            ray.draw_rectangle(self.col, self.row, self.width, self.key_height, self.adjust_key_color(ray.GOLD, self.kb_key in GlobalState().highlighted_chord_to_show()))
            single_value = str(override[1] or '')
            self.draw_corner_mods(*self.get_mods(single_value))

            chars = single_value.split(' + ')
            if len(chars) > 1 and ('left_shift' in chars or 'right_shift' in chars):
                if chars[-1] not in modification_keys:
                    key_text = get_shifted_key(display_label(chars[-1]))
                else:
                    key_text = ""
            else:
                chars_minus_mods = [char for char in chars if char not in modification_keys]
                if len(chars_minus_mods) > 0:
                    key_text = display_label(chars_minus_mods[-1])
                else:
                    key_text = ""
        elif key_type == 'multi':
            ray.draw_rectangle(self.col, self.row, self.width, self.key_height, self.adjust_key_color(ray.BROWN, self.kb_key in GlobalState().highlighted_chord_to_show()))
            key_text = '...'
        elif key_type == 'osm':
            key_text = 'OSM'
            ray.draw_rectangle(self.col, self.row, self.width, self.key_height, self.adjust_key_color(ray.SKYBLUE, self.kb_key in GlobalState().highlighted_chord_to_show()))
            self.draw_corner_mods(*self.get_mods(override[1]))
        elif key_type == 'shell':
            ray.draw_rectangle(self.col, self.row, self.width, self.key_height, self.adjust_key_color(ray.MAGENTA, self.kb_key in GlobalState().highlighted_chord_to_show()))
            key_text = '>_'
        elif key_type == 'conditional':
            ray.draw_rectangle(self.col, self.row, self.width, self.key_height, self.adjust_key_color(ray.ORANGE, self.kb_key in GlobalState().highlighted_chord_to_show()))
            key_text = 'IF'
        elif key_type.split('|')[0] == 'layer':
            key_text = key_type.split('|')[1]

            layernum = override[1]
            if isinstance(layernum, str):
                override_string = layernum.split('|')
                if len(override_string) > 1:
                    layernum = override_string[0]
                    tap_key_str = override_string[1]
                    # Parse tap_key_str which may contain modifiers (e.g., "left_shift + hyphen")
                    tap_keys = tap_key_str.split(' + ')
                    tap_display = ''.join([display_label(k) for k in tap_keys])
                    key_text = key_type.split('|')[1] + "(" + tap_display + ")"
            color = layer_color(layernum)

            ray.draw_rectangle(self.col, self.row, self.width, self.key_height, self.adjust_key_color(color, self.kb_key in GlobalState().highlighted_chord_to_show()))

        self.draw_sim_outlines()

        # Shrink long labels (e.g. 'clear', 'LT(⇧-)') to fit the key.
        font_size = self.font_size
        font_width = DrawingHelper.measure_unicode_plus_text(key_text, font_size)
        while font_width > self.width - 4 and font_size > 8:
            font_size -= 1
            font_width = DrawingHelper.measure_unicode_plus_text(key_text, font_size)

        text_col = int(self.col + self.width / 2 - font_width / 2)
        text_row = int(self.row + self.key_height / 2 - font_size / 2)
        DrawingHelper.draw_unicode_plus_text(key_text, text_row, text_col, font_size, config.default_text_color)

        # Draw indicator if key has an 'if' condition
        if if_variable:
            badge_size = 8
            badge_x = self.col + self.width - badge_size - 2
            badge_y = self.row + 2
            ray.draw_circle(badge_x + badge_size // 2, badge_y + badge_size // 2, badge_size // 2, ray.ORANGE)
            # Draw small "?" or "if" text in badge
            ray.draw_text("?", badge_x, badge_y - 1, 10, ray.WHITE)

