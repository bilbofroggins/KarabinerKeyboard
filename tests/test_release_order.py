"""Exercise the generated rule, not a second implementation of LT.

Trace just the Karabiner primitives used here, with no physical modifiers or
simultaneous chords. A bare name presses a key; '-name' releases it. A trace
entry lists the outputs at that particular step, including any extra taps.
"""
from collections.abc import Iterable

import pytest

from src.logic.merge_kb_config import LONG_TAP_TIMEOUT_MILLISECONDS, yaml_to_karabiner


def _trace(layers: dict, sequence: str, *, app: str = '') -> list[str]:
    rules = yaml_to_karabiner({'layers': layers})['manipulators']
    variables: dict[str, int | str] = {}
    pressed: dict[str, dict] = {}
    alone: set[str] = set()
    triggered: set[str] = set()
    trace = []

    def matches(item: dict) -> bool:
        for guard in item.get('conditions', []):
            kind, test = guard['type'].rsplit('_', 1)
            if kind == 'variable':
                ok = variables.get(guard['name'], 0) == guard['value']
            else:
                assert kind == 'frontmost_application'
                ok = f'.*{app}.*' in guard['bundle_identifiers']
            if ok != (test == 'if'):
                return False
        return True

    def post(events: Iterable[dict]) -> None:
        # Karabiner filters the whole list before applying variable changes.
        for event in [e for e in events if matches(e)]:
            if 'set_variable' in event:
                change = event['set_variable']
                variables[change['name']] = change['value']
            elif 'sticky_modifier' in event:
                output.extend(event['sticky_modifier'])
            else:
                output.extend(event.get('modifiers', []))
                output.append(event['key_code'])

    for step in sequence.split():
        output: list[str] = []
        key = step.removeprefix('-')
        if step.startswith('-'):
            rule = pressed.pop(key)
            if key in alone:
                post(rule.get('to_if_alone', []))
            post(rule.get('to_after_key_up', []))
            triggered.discard(key)
        else:
            alone = {key}
            for rule in rules:
                # Each rule sees a new key down until the first match consumes
                # it. An active other-key handler runs before its own match.
                source = rule['from']['key_code']
                if pressed.get(source) is rule and source not in triggered:
                    for handler in rule.get('to_if_other_key_pressed', []):
                        assert handler['other_keys'][0]['any'] == 'key_code'
                        post(handler['to'])
                        triggered.add(source)
                if source == key and matches(rule):
                    pressed[key] = rule
                    post(rule['to'])
                    break
            else:
                pressed[key] = {}
                output.append(key)
        trace.append(' '.join(output))
    assert not pressed
    assert not any(value for name, value in variables.items() if name.startswith('kbk_lt_'))
    return trace


SPACE = {'type': 'layer|LT', 'data': 2, 'release_order': True}
LAYER = {'e': {'type': 'single', 'data': '3'}, 'j': {'type': 'single', 'data': '4'}}
LAYERS = {0: {'spacebar': SPACE}, 2: LAYER}


def test_no_timer_decides_between_a_roll_and_the_layer() -> None:
    rules = yaml_to_karabiner({'layers': LAYERS})['manipulators']
    [lt] = [rule for rule in rules if rule['from']['key_code'] == 'spacebar']
    assert lt['parameters'] == {
        'basic.to_if_alone_timeout_milliseconds': LONG_TAP_TIMEOUT_MILLISECONDS,
    }
    assert all('to_delayed_action' not in m and 'to_if_held_down' not in m for m in rules)


def test_buffered_key_restores_modifiers_and_commits_on_media_keys() -> None:
    rules = yaml_to_karabiner({'layers': LAYERS})['manipulators']
    capture = next(rule for rule in rules if rule['from']['key_code'] == 'e')
    # Only to_if_alone restores modifiers from key-down. A scroll cancels
    # it, in which case to_after_key_up must still send the layer key.
    [third] = capture['to_if_other_key_pressed']
    assert capture['to_if_alone'] == capture['to_after_key_up'] == third['to']
    assert {key['any'] for key in third['other_keys']} == {
        'key_code', 'consumer_key_code', 'apple_vendor_keyboard_key_code',
        'apple_vendor_top_case_key_code',
    }


def test_nested_lt_chord_has_its_own_release_order() -> None:
    layers = {
        0: {'spacebar': SPACE},
        2: {'j,k': {**SPACE, 'data': 3}},
        3: LAYER,
    }
    rules = yaml_to_karabiner({'layers': layers})['manipulators']
    shortcut, normal = [rule for rule in rules if 'simultaneous' in rule['from']]
    assert shortcut['to'][1:] == normal['to']
    assert shortcut['to_after_key_up'] == normal['to_after_key_up']
    assert shortcut['to_if_other_key_pressed'] == normal['to_if_other_key_pressed']


@pytest.mark.parametrize(('sequence', 'outputs'), [
    ('spacebar -spacebar', ['', 'spacebar']),
    ('spacebar e -spacebar -e', ['', '', 'spacebar e', '']),
    ('spacebar e -e -spacebar', ['', '', '3', '']),
    ('spacebar x -spacebar -x', ['', '', 'spacebar x', '']),
    ('spacebar x -x -spacebar', ['', '', 'x', '']),
    ('spacebar e -e j -spacebar -j', ['', '', '3', '4', '', '']),
    ('spacebar e j -j -e -spacebar', ['', '', '3 4', '', '', '']),
    ('spacebar j e -spacebar -j -e', ['', '', '4 3', '', '', '']),
    ('spacebar e x -e -spacebar -x', ['', '', '3 x', '', '', '']),
    ('spacebar e -spacebar spacebar j -e -j -spacebar',
     ['', '', 'spacebar e', '', '', '', '4', '']),
    ('spacebar e -e -spacebar e -e', ['', '', '3', '', 'e', '']),
])
def test_release_order(sequence: str, outputs: list[str]) -> None:
    assert _trace(LAYERS, sequence) == outputs


def test_roll_uses_custom_tap_and_the_source_mapping() -> None:
    source = {
        'spacebar': {**SPACE, 'data': '2|left_shift + hyphen'},
        'e': {'type': 'multi', 'data': ['a', 'b'], 'app': ['editor']},
    }
    layers = {0: source, 2: LAYER}
    roll = 'spacebar e -spacebar -e'
    assert _trace(layers, roll, app='editor')[2] == 'left_shift hyphen a b'
    assert _trace(layers, roll)[2] == 'left_shift hyphen e'
    source['spacebar']['data'] = '2|left_alt + right_shift'
    assert _trace(layers, roll)[2] == 'left_option right_shift e'
    assert _trace(layers, 'spacebar e -e -spacebar') == ['', '', '3', '']


def test_layer_guards_fall_back_to_the_physical_key_once() -> None:
    layers = {0: {'spacebar': SPACE}, 2: {
        'e': {**LAYER['e'], 'app': ['editor'], 'if': 'work'},
    }}
    assert _trace(layers, 'spacebar e -e -spacebar') == ['', '', 'e', '']
    assert _trace(layers, 'spacebar e x -x -e -spacebar', app='editor')[2] == 'e x'


def test_nested_lts_have_independent_pending_keys() -> None:
    layers = {
        0: {'spacebar': SPACE},
        2: {**LAYER, 'tab': {**SPACE, 'data': 3}},
        3: {'e': {'type': 'single', 'data': 'left_arrow'}},
    }
    assert _trace(layers, 'spacebar tab e -tab -e j -j -spacebar') == [
        '', '', '', 'tab 3', '', '4', '', '',
    ]
    assert _trace(layers, 'spacebar tab e -e -tab -spacebar') == [
        '', '', '', 'left_arrow', '', '',
    ]


def test_nested_mo_is_immediate_and_does_not_rearm_on_release() -> None:
    layers = {
        0: {'spacebar': SPACE, 'tab': {'type': 'layer|LT', 'data': 3}},
        2: {**LAYER, 'tab': {'type': 'layer|MO', 'data': 4}},
        3: {}, 4: {'e': {'type': 'single', 'data': 'left_arrow'}},
    }
    assert _trace(layers, 'spacebar tab e -e -tab e -e -spacebar') == [
        '', '', 'left_arrow', '', '', '3', '', '',
    ]
    assert _trace(layers, 'spacebar e tab -e e -e -tab -spacebar') == [
        '', '', '3', '', 'left_arrow', '', '', '',
    ]
