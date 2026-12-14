import json
from pathlib import Path

import pytest

from src.logic.key_codes import (
    KARABINER_KEY_CODES,
    LEGACY_KEY_CODE_FIXES,
    canonical_key_code,
    display_label,
)
from src.logic.key_mappings import modification_keys, rl_to_kb_key_map

KARABINER_LIST = Path(
    '/Applications/Karabiner-Elements.app/Contents/Resources/simple_modifications.json')


def _key_codes_in(node: object) -> set[str]:
    if isinstance(node, dict):
        codes = set()
        for field, value in node.items():
            if field == 'key_code' and isinstance(value, str):
                codes.add(value)
            else:
                codes |= _key_codes_in(value)
        return codes
    if isinstance(node, list):
        return set().union(*(_key_codes_in(item) for item in node))
    return set()


def test_every_key_the_app_records_is_a_karabiner_key_code():
    assert sorted(set(rl_to_kb_key_map.values()) - KARABINER_KEY_CODES) == []
    assert sorted(modification_keys - KARABINER_KEY_CODES) == []


def test_old_names_are_not_key_codes_and_map_to_ones_that_are():
    for old, new in LEGACY_KEY_CODE_FIXES.items():
        assert old not in KARABINER_KEY_CODES
        assert new in KARABINER_KEY_CODES
        assert canonical_key_code(old) == new


@pytest.mark.skipif(not KARABINER_LIST.exists(), reason='Karabiner-Elements is not installed')
def test_our_key_codes_are_all_in_the_installed_karabiner_list():
    installed = _key_codes_in(json.loads(KARABINER_LIST.read_text()))
    assert len(installed) > 100  # the file format hasn't changed under us
    assert sorted(KARABINER_KEY_CODES - installed) == []


def test_unknown_names_are_drawn_as_they_are():
    assert display_label('not_a_real_key') == 'not_a_real_key'
    assert display_label('keypad_divide') == '/'  # an old name still gets its label
    assert display_label('keypad_enter') == '↵'
