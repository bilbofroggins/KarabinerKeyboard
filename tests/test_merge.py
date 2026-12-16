from src.logic.merge_kb_config import (
    LONG_TAP_TIMEOUT_MILLISECONDS,
    fix_legacy_key_codes,
)


def test_fix_legacy_key_codes_rewrites_nested_key_codes():
    rule = {
        'manipulators': [{
            'from': {'key_code': 'keypad_divide', 'modifiers': {'optional': ['any']}},
            'to': [{'key_code': 'delete'}, {'shell_command': 'echo delete'}],
            'to_if_alone': [{'key_code': 'num_lock'}],
        }],
    }
    fix_legacy_key_codes(rule)
    manipulator = rule['manipulators'][0]
    assert manipulator['from']['key_code'] == 'keypad_slash'
    assert manipulator['to'][0]['key_code'] == 'delete_forward'
    assert manipulator['to_if_alone'][0]['key_code'] == 'keypad_num_lock'
    # Only key_code values change; other strings that look like codes stay.
    assert manipulator['to'][1]['shell_command'] == 'echo delete'
    assert manipulator['from']['modifiers'] == {'optional': ['any']}


def test_fix_legacy_key_codes_leaves_valid_codes():
    rule = {'from': {'key_code': 'a'}, 'to': [{'key_code': 'left_shift'}]}
    assert fix_legacy_key_codes(rule) == {'from': {'key_code': 'a'}, 'to': [{'key_code': 'left_shift'}]}


def test_merging_a_keyboard_with_no_settings_removes_the_rule(tmp_path, monkeypatch):
    import json

    from src.logic import keyboards, merge_kb_config
    from src.logic.yaml_config import YAML_Config

    monkeypatch.setattr(keyboards.config, 'app_config_dir', str(tmp_path))
    monkeypatch.setattr(keyboards, '_manager', None)
    monkeypatch.setattr(YAML_Config, '_instance', None)
    kb_json = tmp_path / 'karabiner.json'
    monkeypatch.setattr(merge_kb_config, 'KARABINER_CONFIG_PATH', str(kb_json))
    other = {'description': 'Other', 'manipulators': [{'type': 'basic', 'from': {'key_code': 'a'}}]}
    old = {'description': 'KBKeyboard', 'manipulators': [{'type': 'basic', 'from': {'key_code': 'b'}}]}
    kb_json.write_text(json.dumps({'profiles': [{
        'name': 'P', 'selected': True, 'complex_modifications': {'rules': [old, other]}}]}))

    assert merge_kb_config.merge_into_karabiner_config()
    rules = json.loads(kb_json.read_text())['profiles'][0]['complex_modifications']['rules']
    # Karabiner rejects the whole file if any rule has an empty manipulators list.
    assert rules == [other]
    assert keyboards.keyboard_manager().active_id == 'default'
    # The editor shows it as merged until a key setting changes.
    assert keyboards.keyboard_manager().merge_status('default') == 'merged'


def test_lint_rules_reports_karabiner_errors():
    import os

    import pytest

    from src.logic import merge_kb_config
    if not os.path.isfile(merge_kb_config.KARABINER_CLI):
        pytest.skip("Karabiner-Elements is not installed")
    good = {'description': 'KBKeyboard', 'manipulators': [
        {'type': 'basic', 'from': {'key_code': 'a'}, 'to': [{'key_code': 'b'}]}]}
    assert merge_kb_config.lint_rules([good]) is None
    bad = {'description': 'Layer 1, key j', 'manipulators': [
        {'type': 'basic', 'from': {'key_code': 'not_a_key'}, 'to': [{'key_code': 'b'}]}]}
    error = merge_kb_config.lint_rules([good, bad])
    assert error is not None
    assert merge_kb_config.describe_lint_errors(error) == (
        'Layer 1, key j: unknown key_code: "not_a_key"')


def test_lint_rules_skips_when_cli_missing(monkeypatch):
    from src.logic import merge_kb_config
    monkeypatch.setattr(merge_kb_config, 'KARABINER_CLI', '/nonexistent/karabiner_cli')
    assert merge_kb_config.lint_rules([{'description': 'x', 'manipulators': []}]) is None


def test_describe_lint_errors_keeps_the_key_and_the_last_reason():
    from src.logic.merge_kb_config import describe_lint_errors
    output = ('`Layer 1, key j` error: `to` entry error: `key_code` error: unknown key_code: '
              '`"keypad_divide"`\n'
              '`Layer 3, key n` error: `to` entry error: `shell_command` must be string, '
              'but is `5`\n'
              'something else\n')
    assert describe_lint_errors(output) == (
        'Layer 1, key j: unknown key_code: "keypad_divide"; '
        'Layer 3, key n: shell_command must be string, but is 5; something else')


def _karabiner_json(rules=None):
    import json
    from pathlib import Path

    from src.logic import merge_kb_config
    path = Path(merge_kb_config.KARABINER_CONFIG_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    profile = {'name': 'P', 'selected': True}
    if rules is not None:
        profile['complex_modifications'] = {'rules': rules}
    path.write_text(json.dumps({'profiles': [profile]}))
    path.chmod(0o600)
    return path


def test_merge_refuses_a_rule_karabiner_would_reject(monkeypatch):
    from src.logic import merge_kb_config
    from src.logic.notices import notices
    from src.logic.yaml_config import YAML_Config

    linted = []
    def fake_lint(rules):
        linted.extend(rules)
        return '`Default layer, key a` error: `to` entry error: bad rule'
    monkeypatch.setattr(merge_kb_config, 'lint_rules', fake_lint)
    kb_json = _karabiner_json()
    original = kb_json.read_text()
    YAML_Config().save(0, 'a', 'single', 'b')

    assert merge_kb_config.merge_into_karabiner_config() is False
    assert kb_json.read_text() == original
    # Each key setting is checked as its own rule, so the error names the key.
    assert [rule['description'] for rule in linted] == ['Default layer, key a']
    notice = notices.current()
    assert notice is not None and notice.title == merge_kb_config.WOULD_REJECT
    assert notice.detail.startswith('Default layer, key a: bad rule.')


def test_merge_names_a_key_setting_it_cannot_convert(monkeypatch):
    from src.logic import merge_kb_config
    from src.logic.notices import notices
    from src.logic.yaml_config import YAML_Config

    kb_json = _karabiner_json()
    original = kb_json.read_text()
    YAML_Config().data['layers'][1] = {'j': {'type': 'layer|MO', 'data': 'two'}}

    assert merge_kb_config.merge_into_karabiner_config() is False
    assert kb_json.read_text() == original
    notice = notices.current()
    assert notice is not None and notice.title == merge_kb_config.MERGE_FAILED
    assert notice.detail.startswith('Layer 1, key j can\'t be converted')


def test_unknown_type_is_an_error_not_a_key_that_does_nothing():
    import pytest

    from src.logic.merge_kb_config import MergeError, yaml_to_karabiner
    with pytest.raises(MergeError, match="Default layer, key a.*unknown type 'nope'"):
        yaml_to_karabiner({'layers': {0: {'a': {'type': 'nope', 'data': 'b'}}}})


def test_empty_layers_convert_to_an_empty_rule():
    from src.logic.merge_kb_config import yaml_to_karabiner
    assert yaml_to_karabiner({'layers': {}})['manipulators'] == []


def test_merge_without_karabiner_json_says_so():
    from src.logic import merge_kb_config
    from src.logic.notices import notices
    from src.logic.yaml_config import YAML_Config

    YAML_Config().save(0, 'a', 'single', 'b')
    assert merge_kb_config.merge_into_karabiner_config() is False
    notice = notices.current()
    assert notice is not None and "doesn't exist" in notice.detail


def test_merge_with_invalid_json_leaves_it_alone():
    from src.logic import merge_kb_config
    from src.logic.notices import notices
    from src.logic.yaml_config import YAML_Config

    kb_json = _karabiner_json()
    kb_json.write_text('{"profiles": [')
    YAML_Config().save(0, 'a', 'single', 'b')
    assert merge_kb_config.merge_into_karabiner_config() is False
    assert kb_json.read_text() == '{"profiles": ['
    notice = notices.current()
    assert notice is not None and "isn't valid JSON (line 1" in notice.detail


def test_merge_writes_in_one_step_and_keeps_the_file_private(monkeypatch):
    import json
    import os
    import stat

    from src.logic import merge_kb_config
    from src.logic.notices import notices
    from src.logic.yaml_config import YAML_Config

    monkeypatch.setattr(merge_kb_config, 'lint_rules', lambda rules: None)
    other = {'description': 'Other', 'manipulators': [{'type': 'basic', 'from': {'key_code': 'z'}}]}
    kb_json = _karabiner_json([other])
    notices.report(merge_kb_config.MERGE_FAILED, 'from an earlier try')
    YAML_Config().save(0, 'a', 'single', 'b')

    assert merge_kb_config.merge_into_karabiner_config()
    rules = json.loads(kb_json.read_text())['profiles'][0]['complex_modifications']['rules']
    assert [rule['description'] for rule in rules] == ['Other', 'KBKeyboard']
    assert stat.S_IMODE(os.stat(kb_json).st_mode) == 0o600
    assert sorted(os.listdir(kb_json.parent)) == ['karabiner.json']  # no temp file left
    assert notices.current() is None  # the old failure is no longer true


def test_enabled_switch_only_writes_a_rule_that_is_there():
    import json

    from src.logic import merge_kb_config

    kb_json = _karabiner_json([])
    before = kb_json.read_text()
    assert merge_kb_config.write_enabled_flag(False)
    assert kb_json.read_text() == before

    ours = {'description': 'KBKeyboard', 'manipulators': [{'type': 'basic', 'from': {'key_code': 'a'}}]}
    _karabiner_json([ours])
    assert merge_kb_config.write_enabled_flag(False)
    [rule] = json.loads(kb_json.read_text())['profiles'][0]['complex_modifications']['rules']
    assert rule['enabled'] is False
    assert merge_kb_config.write_enabled_flag(True)
    [rule] = json.loads(kb_json.read_text())['profiles'][0]['complex_modifications']['rules']
    assert 'enabled' not in rule


def test_enabled_switch_reports_a_missing_karabiner_json():
    from src.logic import merge_kb_config
    from src.logic.notices import notices

    assert merge_kb_config.write_enabled_flag(False) is False
    notice = notices.current()
    assert notice is not None and notice.title == "Couldn't turn the keyboard off"


def _manipulators(layers):
    from src.logic.merge_kb_config import yaml_to_karabiner
    return yaml_to_karabiner({'layers': layers})['manipulators']


def test_lt_tap_of_only_modifiers_is_one_shot():
    [manipulator] = _manipulators({
        0: {'grave_accent_and_tilde': {'type': 'layer|LT', 'data': '2|left_shift'}},
        2: {},
    })
    assert manipulator['to'] == [{'set_variable': {'name': 'layer2', 'value': 1}}]
    assert manipulator['to_after_key_up'] == [{'set_variable': {'name': 'layer2', 'value': 0}}]
    assert manipulator['to_if_alone'] == [{'sticky_modifier': {'left_shift': 'on'}}]
    # Arms however long the key is held, not only within Karabiner's 1 s default.
    assert manipulator['parameters'] == {
        'basic.to_if_alone_timeout_milliseconds': LONG_TAP_TIMEOUT_MILLISECONDS}
    assert LONG_TAP_TIMEOUT_MILLISECONDS > 0  # 0 would never arm


def test_one_shot_uses_karabiner_option_names():
    [manipulator] = _manipulators({
        0: {'tab': {'type': 'layer|LT', 'data': '1|left_alt + right_alt + left_command'}},
        1: {},
    })
    assert manipulator['to_if_alone'] == [
        {'sticky_modifier': {'left_option': 'on'}},
        {'sticky_modifier': {'right_option': 'on'}},
        {'sticky_modifier': {'left_command': 'on'}},
    ]


def test_lt_tap_with_a_regular_key_is_unchanged():
    taps = _manipulators({
        0: {'caps_lock': {'type': 'layer|LT', 'data': '1|left_shift + hyphen'},
            'tab': {'type': 'layer|LT', 'data': '1'}},
        1: {},
    })
    assert [m['to_if_alone'] for m in taps] == [
        [{'key_code': 'hyphen', 'modifiers': ['left_shift']}],
        [{'key_code': 'tab'}],
    ]
    assert all('parameters' not in m for m in taps)


def test_delayed_lt_still_taps_on_a_long_lone_release() -> None:
    [m] = _manipulators({0: {'spacebar': {
        'type': 'layer|LT', 'data': 2, 'hold_delay': 200,
    }}, 2: {}})
    # No immediate layer, only the mark that the key is waiting for it.
    assert m['to'] == [{'set_variable': {
        'name': 'layer0_spacebar_waiting', 'value': 1, 'key_up_value': 0,
    }}]
    assert m['parameters'] == {
        'basic.to_if_alone_timeout_milliseconds': 24 * 60 * 60 * 1000,
        'basic.to_if_held_down_threshold_milliseconds': 200,
        'basic.to_delayed_action_delay_milliseconds': 200,
    }
    assert m['to_if_alone'] == [{'key_code': 'spacebar', 'halt': True}]
    # The tap halts, so this only runs after a layer key skipped the delay.
    assert m['to_after_key_up'] == [{'set_variable': {'name': 'layer2', 'value': 0}}]
    # Don't halt on layer activation: that would suppress the lone release.
    assert m['to_if_held_down'] == [{
        'set_variable': {'name': 'layer2', 'value': 1, 'key_up_value': 0},
    }]


def test_delayed_lt_uses_the_same_tap_on_roll_and_release() -> None:
    for data, tap in [
        ('1|left_shift + hyphen', [{'key_code': 'hyphen', 'modifiers': ['left_shift']}]),
        ('1|caps_lock', [{'key_code': 'caps_lock', 'hold_down_milliseconds': 200}]),
        ('1|left_alt + right_shift', [
            {'sticky_modifier': {'left_option': 'on'}},
            {'sticky_modifier': {'right_shift': 'on'}},
        ]),
    ]:
        [m] = _setting('tab', {'type': 'layer|LT', 'data': data, 'hold_delay': 150})
        tap[-1]['halt'] = True
        assert m['to_if_alone'] == tap
        waiting = 'layer0_tab_waiting'
        # Only while waiting: a layer key that skipped the delay ended it.
        assert m['to_delayed_action']['to_if_canceled'] == [
            {'set_variable': {'name': waiting, 'value': 0}},
            *({**event, 'conditions': [
                {'type': 'variable_if', 'name': waiting, 'value': 1},
            ]} for event in tap),
        ]
        params = m['parameters']
        timeout = params['basic.to_if_alone_timeout_milliseconds']
        assert timeout == LONG_TAP_TIMEOUT_MILLISECONDS
        assert params['basic.to_if_held_down_threshold_milliseconds'] == 150


def test_lt_rejects_invalid_delays_and_zero_is_off() -> None:
    import pytest

    from src.logic.merge_kb_config import MergeError

    lt = {'type': 'layer|LT', 'data': '1|left_shift'}
    assert _setting('a', {**lt, 'hold_delay': 0}) == _setting('a', lt)
    for delay in (-1, 501, 2.5, '200', True, None):
        with pytest.raises(MergeError, match='Default layer, key a.*hold_delay'):
            _setting('a', {**lt, 'hold_delay': delay})


def test_osm_key_holds_as_modifiers_and_taps_as_one_shot():
    [manipulator] = _manipulators({0: {'right_shift': {'type': 'osm', 'data': 'left_shift + left_alt'}}})
    assert manipulator['to'] == [{'key_code': 'left_shift', 'modifiers': ['left_alt']}]
    assert manipulator['to_if_alone'] == [
        {'sticky_modifier': {'left_shift': 'on'}},
        {'sticky_modifier': {'left_option': 'on'}},
    ]
    assert manipulator['parameters'] == {
        'basic.to_if_alone_timeout_milliseconds': LONG_TAP_TIMEOUT_MILLISECONDS}


def test_osm_key_with_one_modifier_has_no_extra_modifiers():
    [manipulator] = _manipulators({0: {'right_shift': {'type': 'osm', 'data': 'left_command'}}})
    assert manipulator['to'] == [{'key_code': 'left_command'}]


def test_osm_key_without_modifiers_is_skipped():
    assert _manipulators({0: {'right_shift': {'type': 'osm', 'data': ''}}}) == []


def test_one_shot_rules_pass_karabiner_lint():
    import os

    import pytest

    from src.logic import merge_kb_config
    if not os.path.isfile(merge_kb_config.KARABINER_CLI):
        pytest.skip("Karabiner-Elements is not installed")
    rule = merge_kb_config.yaml_to_karabiner({'layers': {
        0: {'grave_accent_and_tilde': {'type': 'layer|LT', 'data': '2|left_shift'},
            'tab': {'type': 'layer|LT', 'data': '2|right_alt + right_command'},
            'right_shift': {'type': 'osm', 'data': 'left_alt + left_control'}},
        2: {},
    }})
    assert merge_kb_config.lint_rules([rule]) is None


def _other_settings() -> dict:
    """A karabiner.json with two profiles and rules of other people's."""
    def rule(description, key, to):
        return {'description': description, 'manipulators': [{
            'type': 'basic', 'from': {'key_code': key}, 'to': [{'key_code': to}]}]}
    return {
        'global': {'show_in_menu_bar': False, 'check_for_updates_on_startup': True},
        'profiles': [
            {
                'name': 'Work',
                'complex_modifications': {'rules': [
                    rule('KBKeyboard', 'q', 'w'),  # ours, but not in the selected profile
                    rule('Caps → Esc', 'caps_lock', 'escape'),
                ]},
                'simple_modifications': [{'from': {'key_code': 'f1'}, 'to': [{'key_code': 'f2'}]}],
            },
            {
                'name': 'Default profile',
                'selected': True,
                'complex_modifications': {
                    'parameters': {'basic.to_if_alone_timeout_milliseconds': 250,
                                   'mouse_motion_to_scroll.speed': 100},
                    'rules': [
                        rule('Before ours — café', 'a', 'b'),
                        rule('KBKeyboard', 'c', 'd'),
                        rule('After ours', 'e', 'f'),
                    ],
                },
                'devices': [{'identifiers': {'is_keyboard': True, 'product_id': 834,
                                             'vendor_id': 1452},
                             'ignore': False, 'manipulate_caps_lock_led': True}],
                'fn_function_keys': [{
                    'from': {'key_code': 'f3'},
                    'to': [{'apple_vendor_keyboard_key_code': 'mission_control'}]}],
                'virtual_hid_keyboard': {'keyboard_type_v2': 'ansi', 'mouse_key_xy_scale': 1.5,
                                         'country_code': 0},
                'parameters': {'delay_milliseconds_before_open_device': 1000},
                'unknown_future_setting': None,
            },
        ],
    }


def _merge_into(settings: dict, monkeypatch) -> tuple[dict, dict]:
    """Merge a keyboard binding a to b into settings. Returns what's in
    karabiner.json afterwards and the rule the keyboard makes."""
    import json
    from pathlib import Path

    from src.logic import merge_kb_config
    from src.logic.yaml_config import YAML_Config

    monkeypatch.setattr(merge_kb_config, 'lint_rules', lambda rules: None)
    path = Path(merge_kb_config.KARABINER_CONFIG_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=4))
    YAML_Config().save(0, 'a', 'single', 'b')

    assert merge_kb_config.merge_into_karabiner_config()
    return (json.loads(path.read_text(encoding='utf-8')),
            merge_kb_config.yaml_to_karabiner(YAML_Config().data))


def _in_order(data: object) -> str:
    """Compared as text, so a change of key order shows up as well."""
    import json
    return json.dumps(data, ensure_ascii=False, indent=1)


def test_merge_replaces_only_our_rule(monkeypatch):
    import copy

    settings = _other_settings()
    merged, ours = _merge_into(copy.deepcopy(settings), monkeypatch)

    expected = settings
    expected['profiles'][1]['complex_modifications']['rules'][1] = ours
    assert _in_order(merged) == _in_order(expected)


def test_merge_adds_our_rule_last_and_leaves_the_rest(monkeypatch):
    import copy

    settings = _other_settings()
    rules = settings['profiles'][1]['complex_modifications']['rules']
    del rules[1]
    merged, ours = _merge_into(copy.deepcopy(settings), monkeypatch)

    expected = settings
    expected['profiles'][1]['complex_modifications']['rules'].append(ours)
    assert _in_order(merged) == _in_order(expected)


def _setting(key: str, setting: dict) -> list[dict]:
    return _manipulators({0: {key: setting}})


def test_modifier_only_chord_works_in_either_order():
    both = _setting('right_shift,left_shift', {'type': 'single', 'data': 'caps_lock'})
    froms = [(m['from']['key_code'], m['from']['modifiers']['mandatory']) for m in both]
    assert froms == [('right_shift', ['left_shift']), ('left_shift', ['right_shift'])]
    # Caps Lock on is a modifier to Karabiner; the toggle must still match.
    assert all('caps_lock' in m['from']['modifiers']['optional'] for m in both)
    assert both[0]['to'] is not both[1]['to']


def test_chord_with_a_regular_key_is_unchanged():
    [chord] = _setting('j,k', {'type': 'single', 'data': 'escape'})
    assert chord['from']['simultaneous'] == [{'key_code': 'j'}, {'key_code': 'k'}]
    [shortcut] = _setting('left_command,j', {'type': 'single', 'data': 'c'})
    assert (shortcut['from']['key_code'], shortcut['from']['modifiers']['mandatory']) == (
        'j', ['left_command'])


def test_sent_caps_lock_is_held_long_enough_for_macos():
    [single] = _setting('a', {'type': 'single', 'data': 'caps_lock'})
    assert single['to'] == [
        {'key_code': 'caps_lock', 'repeat': False, 'modifiers': [], 'hold_down_milliseconds': 200},
        {'key_code': 'vk_none'},
    ]
    [tap] = _setting('tab', {'type': 'layer|LT', 'data': '1|caps_lock'})
    assert tap['to_if_alone'] == [{'key_code': 'caps_lock', 'hold_down_milliseconds': 200}]
    [other] = _setting('a', {'type': 'single', 'data': 'escape'})
    assert other['to'] == [{'key_code': 'escape', 'repeat': False, 'modifiers': []}]


def test_lint_accepts_double_shift_caps_lock():
    import os

    import pytest

    from src.logic import merge_kb_config
    if not os.path.isfile(merge_kb_config.KARABINER_CLI):
        pytest.skip("Karabiner-Elements is not installed")
    manipulators = _setting('right_shift,left_shift', {'type': 'single', 'data': 'caps_lock'})
    rule = {'description': 'KBKeyboard', 'manipulators': manipulators}
    assert merge_kb_config.lint_rules([rule]) is None


def _froms(manipulators: list[dict]) -> list[str]:
    def name(m: dict) -> str:
        source = m['from']
        keys = [k['key_code'] for k in source.get('simultaneous', [])] or [source['key_code']]
        return ','.join(source['modifiers'].get('mandatory', []) + keys)
    return [name(m) for m in manipulators]


def test_more_specific_settings_come_first():
    # Karabiner uses the first manipulator that matches. Plain j also matches
    # with Command held and starts before the j,k chord can.
    single = {'type': 'single', 'data': 'b'}
    layer = {'j': single, 's,d': single, 'left_command,j': single,
             'a,s,d,f': single, 'j,k': single, 'left_command,left_shift,j': single}
    assert _froms(_manipulators({0: layer})) == [
        'a,s,d,f', 'j,k', 's,d', 'left_command,left_shift,j', 'left_command,j', 'j']


def test_rolling_tap_precedes_remaps_without_shadowing_chords() -> None:
    single = {'type': 'single', 'data': 'b'}
    layer = {
        'a': single, 'left_command,a': single,
        'left_command,spacebar': single, 'j,spacebar': single,
        'spacebar': {'type': 'layer|LT', 'data': 1, 'hold_delay': 200},
    }
    assert _froms(_manipulators({0: layer})) == [
        'j,spacebar', 'left_command,spacebar', 'spacebar', 'left_command,a', 'a',
    ]
    assert _manipulators({0: layer}) == _manipulators({0: dict(reversed(layer.items()))})


def test_layer_keys_of_the_target_layer_skip_the_delay() -> None:
    mo4 = {'type': 'layer|MO', 'data': 4}
    layers = {
        0: {
            'spacebar': {'type': 'layer|LT', 'data': 2, 'hold_delay': 100},
            'tab': {'type': 'layer|LT', 'data': 3},
            'a': {'type': 'single', 'data': 'b'},
        },
        2: {
            'tab': mo4,
            'caps_lock': {'type': 'layer|LT', 'data': '1|escape', 'hold_delay': 200},
            # Not layer keys, a chord, the waiting key itself, a toggle.
            'f': {'type': 'single', 'data': '1'},
            'j,k': mo4, 'spacebar': mo4, 'g': {'type': 'layer|TO', 'data': 1},
        },
        1: {}, 3: {'spacebar': mo4}, 4: {},
    }
    rule = _manipulators(layers)
    # The copies go first, before the delayed key and layer 0's own tab.
    assert _froms(rule)[:5] == ['caps_lock', 'tab', 'spacebar', 'a', 'tab']
    caps, tab = rule[:2]
    waiting = {'type': 'variable_if', 'name': 'layer0_spacebar_waiting', 'value': 1}
    for copy in (caps, tab):
        assert copy['conditions'] == [
            *({'type': 'variable_if', 'name': f'layer{n}', 'value': 0} for n in range(1, 5)),
            waiting,
        ]
    assert tab['to'] == [
        {'set_variable': {'name': 'layer0_spacebar_waiting', 'value': 0}},
        {'set_variable': {'name': 'layer2', 'value': 1}},
        {'set_variable': {'name': 'layer4', 'value': 1}},
    ]
    assert tab['to_after_key_up'] == [{'set_variable': {'name': 'layer4', 'value': 0}}]
    # A delayed LT on the target layer starts its own layer right away.
    assert 'to_delayed_action' not in caps
    assert caps['to'][-1] == {'set_variable': {'name': 'layer1', 'value': 1}}
    assert caps['to_if_alone'] == [{'key_code': 'escape'}]
    # Only layer 0 waits for layer 2, so only it gets copies.
    assert sum(waiting in m['conditions'] for m in rule) == 2
    assert _manipulators(layers) == _manipulators({
        layer: dict(reversed(keys.items())) for layer, keys in reversed(layers.items())
    })


def test_no_copies_without_a_delay_or_a_target_layer() -> None:
    mo2 = {'type': 'layer|MO', 'data': 2}
    instant = _manipulators({0: {'spacebar': {'type': 'layer|LT', 'data': 1}},
                             1: {'tab': mo2}, 2: {}})
    assert 'waiting' not in str(instant)
    # Layer 1 has no settings yet.
    [delayed] = _setting('spacebar', {'type': 'layer|LT', 'data': 1, 'hold_delay': 100})
    assert _froms([delayed]) == ['spacebar']


def test_rule_does_not_depend_on_the_order_settings_were_made():
    first = {'j': {'type': 'single', 'data': 'b'},
             'left_command,j': {'type': 'single', 'data': 'c'}}
    # Deleting j and making it again puts it last in the file.
    remade = {'left_command,j': first['left_command,j'], 'j': first['j']}
    assert _manipulators({0: first}) == _manipulators({0: remade})
    assert _froms(_manipulators({0: remade})) == ['left_command,j', 'j']


def test_layers_go_in_number_order():
    single = {'type': 'single', 'data': 'b'}
    rule = _manipulators({2: {'a': single}, 0: {'b': single}, 1: {'c': single}})
    assert _froms(rule) == ['b', 'c', 'a']


def test_fingerprint_follows_the_generated_rule(monkeypatch):
    from src.logic import keyboards, merge_kb_config
    data = {'layers': {0: {'a': {'type': 'single', 'data': 'caps_lock'},
                           'j,k': {'type': 'single', 'data': 'escape'}}}}
    reordered = {'layers': {0: dict(reversed(list(data['layers'][0].items())))}}
    before = keyboards.layers_fingerprint(data)
    assert keyboards.layers_fingerprint(reordered) == before
    # An app update that builds a different rule from the same settings.
    monkeypatch.setattr(keyboards, '_fingerprints', {})
    monkeypatch.setattr(merge_kb_config, 'CAPS_LOCK_HOLD_MILLISECONDS', 300)
    assert keyboards.layers_fingerprint(data) != before


def test_fingerprint_of_a_setting_that_cant_be_merged():
    from src.logic import keyboards
    broken = {'layers': {0: {'a': {'type': 'nonsense', 'data': 'b'}}}}
    other = {'layers': {0: {'a': {'type': 'nonsense', 'data': 'c'}}}}
    assert keyboards.layers_fingerprint(broken) != keyboards.layers_fingerprint(other)
