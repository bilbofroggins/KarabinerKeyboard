"""The "Pick a key…" search and adding a picked key to a binding."""
import json

import pyray as ray
import pytest

from src.components import key_picker
from src.components.key_picker import KeyPicker
from src.logic import output_keys
from src.logic.key_codes import KARABINER_KEY_CODES, display_label
from src.logic.merge_kb_config import binding_manipulators


def test_every_key_is_one_karabiner_can_send():
    assert set(output_keys.ALL_KEYS) <= KARABINER_KEY_CODES
    # simple_modifications.json marks these "not_to": Karabiner can't send them.
    assert not {'f21', 'f24', 'lang3', 'copy', 'paste'} & set(output_keys.ALL_KEYS)


def test_grouped_keys_have_names_and_short_labels():
    for _, codes in output_keys.GROUPS:
        for code in codes:
            assert output_keys.key_name(code) != code
            assert len(display_label(code)) <= 5, code  # fits on a key cap


@pytest.mark.parametrize('query, first', [
    ('vol', 'volume_decrement'),
    ('volume up', 'volume_increment'),
    ('brightness up', 'display_brightness_increment'),
    ('next', 'fastforward'),
    ('eisu', 'japanese_eisuu'),
    ('globe', 'fn'),
    ('a', 'a'),           # the exact name first
    ('f1', 'f1'),
    ('down', 'down_arrow'),   # names that start with it next
    ('Caps', 'caps_lock'),
])
def test_search(query, first):
    assert output_keys.search(query)[0] == first


def test_search_needs_every_word():
    assert output_keys.search('volume up') == ['volume_increment']
    assert output_keys.search('') == []
    assert output_keys.search('no such key') == []


def test_names_are_words_not_symbols():
    assert output_keys.key_name('down_arrow') == 'Down Arrow'
    assert output_keys.key_name('page_up') == 'Page Up'
    assert output_keys.key_name('semicolon') == ';'
    assert output_keys.key_name('keypad_1') == 'Keypad 1'


def test_picking_adds_a_step_with_the_held_modifiers(monkeypatch):
    held = {ray.KeyboardKey.KEY_LEFT_SUPER, ray.KeyboardKey.KEY_LEFT_SHIFT}
    monkeypatch.setattr(key_picker.ray, 'is_key_down', lambda key: key in held)
    steps = []
    picker = KeyPicker(steps.append)
    picker.open()
    picker.search.set_text('vol')
    picker.pick('volume_increment')
    assert steps == [['left_shift', 'left_command', 'volume_increment']]
    assert not picker.is_open and picker.search.get_text() == ''

    picker.pick('mute', [])
    assert steps[-1] == ['mute']


def test_picked_keys_merge():
    layers = {'layers': {0: {'f13': {'type': 'single', 'data': 'volume_increment'},
                  'f14': {'type': 'multi', 'data': ['left_command + mute', 'vk_none']}}}}
    rule = json.dumps(binding_manipulators(layers))
    assert '"key_code": "volume_increment"' in rule
    assert '"key_code": "vk_none"' in rule
