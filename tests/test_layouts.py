import os

import pytest
import yaml

from src.logic.key_codes import KARABINER_KEY_CODES
from src.logic.layouts import (
    DEFAULT_LAYOUT_ID,
    LayoutError,
    load_catalog,
    parse_layout,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILTIN_DIR = os.path.join(ROOT, 'resources', 'layouts')


def parse(rows, **extra):
    return parse_layout({'name': 'Test', 'rows': rows, **extra}, 'test')


def test_builtin_layouts_load_without_errors(tmp_path):
    catalog = load_catalog(str(tmp_path), BUILTIN_DIR)
    assert catalog.errors == []
    assert DEFAULT_LAYOUT_ID in catalog.layouts
    assert 'mac-full-keypad' in catalog.layouts
    assert catalog.ordered()[0].id == DEFAULT_LAYOUT_ID


def test_mac_ansi_matches_the_original_hardcoded_keyboard(tmp_path):
    layout = load_catalog(str(tmp_path), BUILTIN_DIR).layouts[DEFAULT_LAYOUT_ID]
    assert layout.width == 14.5
    assert layout.height == 6
    by_code = {k.code: k for k in layout.keys}
    assert by_code['escape'].w == 1.5
    assert by_code['return_or_enter'].w == 1.75
    assert by_code['spacebar'].w == 5
    # Up sits on top of down; both are half height.
    assert (by_code['up_arrow'].x, by_code['up_arrow'].y) == (12.5, 5.0)
    assert (by_code['down_arrow'].x, by_code['down_arrow'].y) == (12.5, 5.5)
    assert by_code['up_arrow'].h == 0.5


def test_full_keypad_has_keypad_keys(tmp_path):
    layout = load_catalog(str(tmp_path), BUILTIN_DIR).layouts['mac-full-keypad']
    codes = {k.code for k in layout.keys}
    for code in ('keypad_slash', 'keypad_asterisk', 'keypad_hyphen', 'keypad_plus',
                 'keypad_enter', 'keypad_period', 'keypad_equal_sign', 'f19'):
        assert code in codes
    enter = next(k for k in layout.keys if k.code == 'keypad_enter')
    assert enter.h == 2
    assert all(k.code in KARABINER_KEY_CODES for k in layout.keys)


def test_positions_widths_gaps_and_nulls():
    layout = parse([[{'key': 'tab', 'w': 1.5}, None, {'gap': 0.25}, 'a'], ['b']])
    a = next(k for k in layout.keys if k.code == 'a')
    assert a.x == 2.75 and a.y == 0
    assert layout.width == 3.75
    assert layout.height == 2


def test_space_above_moves_the_row_down():
    layout = parse([['a'], {'space_above': 0.5, 'keys': ['b']}])
    b = next(k for k in layout.keys if k.code == 'b')
    assert b.y == 1.5
    assert layout.height == 2.5


def test_digits_can_be_unquoted():
    layout = parse([[1, '2']])
    assert [k.code for k in layout.keys] == ['1', '2']


def test_custom_label():
    layout = parse([[{'key': 'keypad_num_lock', 'label': 'clear'}]])
    assert layout.keys[0].label == 'clear'


@pytest.mark.parametrize('rows, message', [
    ([['not_a_key']], "not a Karabiner key code"),
    ([['keypad_divide']], "did you mean 'keypad_slash'"),
    ([[{'key': 'a', 'w': -1}]], "must not be negative"),
    ([[{'key': 'a', 'width': 2}]], "unknown field"),
    ([[{'gap': 1, 'key': 'a'}]], "cannot be combined"),
    ([[{'stack': ['a', {'key': 'b', 'h': 2}]}]], "cannot set w or h"),
    ([], "non-empty list"),
    ([[None]], "no keys"),
])
def test_bad_layouts_are_rejected(rows, message):
    with pytest.raises(LayoutError, match=message):
        parse(rows)


def test_user_layout_overrides_builtin_and_bad_files_are_reported(tmp_path):
    builtin = tmp_path / 'builtin'
    user = tmp_path / 'user'
    builtin.mkdir()
    user.mkdir()
    (builtin / 'one.yaml').write_text(yaml.safe_dump({'name': 'Built in', 'rows': [['a']]}))
    (user / 'one.yaml').write_text(yaml.safe_dump({'name': 'Mine', 'rows': [['b']]}))
    (user / 'broken.yaml').write_text('name: [unclosed')
    (user / 'empty.yml').write_text('')
    (user / 'latin1.yaml').write_bytes('name: Clavier français\n'.encode('latin-1'))

    catalog = load_catalog(str(user), str(builtin))
    assert catalog.layouts['one'].name == 'Mine'
    assert catalog.layouts['one'].source == 'user'
    errors = {os.path.basename(p): message for p, message in catalog.errors}
    assert sorted(errors) == ['broken.yaml', 'empty.yml', 'latin1.yaml']
    assert errors['latin1.yaml'] == "it isn't UTF-8 text"


def test_missing_user_dir_is_fine(tmp_path):
    catalog = load_catalog(str(tmp_path / 'nope'), BUILTIN_DIR)
    assert catalog.errors == []

