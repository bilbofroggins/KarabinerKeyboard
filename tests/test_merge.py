from src.logic.merge_kb_config import fix_legacy_key_codes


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


def test_lint_rule_reports_karabiner_errors():
    import os

    import pytest

    from src.logic import merge_kb_config
    if not os.path.isfile(merge_kb_config.KARABINER_CLI):
        pytest.skip("Karabiner-Elements is not installed")
    good = {'description': 'KBKeyboard', 'manipulators': [
        {'type': 'basic', 'from': {'key_code': 'a'}, 'to': [{'key_code': 'b'}]}]}
    assert merge_kb_config.lint_rule(good) is None
    bad = {'description': 'KBKeyboard', 'manipulators': [
        {'type': 'basic', 'from': {'key_code': 'not_a_key'}, 'to': [{'key_code': 'b'}]}]}
    error = merge_kb_config.lint_rule(bad)
    assert error is not None and 'not_a_key' in error


def test_lint_rule_skips_when_cli_missing(monkeypatch):
    from src.logic import merge_kb_config
    monkeypatch.setattr(merge_kb_config, 'KARABINER_CLI', '/nonexistent/karabiner_cli')
    assert merge_kb_config.lint_rule({'description': 'x', 'manipulators': []}) is None


def test_merge_refuses_a_rule_karabiner_would_reject(tmp_path, monkeypatch):
    import json

    from src.logic import merge_kb_config
    from src.logic.yaml_config import YAML_Config

    kb_json = tmp_path / 'karabiner.json'
    monkeypatch.setattr(merge_kb_config, 'KARABINER_CONFIG_PATH', str(kb_json))
    monkeypatch.setattr(merge_kb_config, 'ERROR_LOG_FILE', str(tmp_path / 'errors.log'))
    monkeypatch.setattr(merge_kb_config, 'lint_rule', lambda rule: 'bad rule')
    original = json.dumps({'profiles': [{'name': 'P', 'selected': True}]})
    kb_json.write_text(original)
    YAML_Config().save(0, 'a', 'single', 'b')

    assert merge_kb_config.merge_into_karabiner_config() is False
    assert kb_json.read_text() == original
    assert 'bad rule' in (tmp_path / 'errors.log').read_text()


def _manipulators(layers):
    from src.logic.merge_kb_config import yaml_to_karabiner
    return yaml_to_karabiner({'layers': layers})['manipulators']


def test_lt_tap_of_only_modifiers_is_one_shot():
    from src.logic.merge_kb_config import ONE_SHOT_TIMEOUT_MILLISECONDS
    [manipulator] = _manipulators({
        0: {'grave_accent_and_tilde': {'type': 'layer|LT', 'data': '2|left_shift'}},
        2: {},
    })
    assert manipulator['to'] == [{'set_variable': {'name': 'layer2', 'value': 1}}]
    assert manipulator['to_after_key_up'] == [{'set_variable': {'name': 'layer2', 'value': 0}}]
    assert manipulator['to_if_alone'] == [{'sticky_modifier': {'left_shift': 'on'}}]
    # Arms however long the key is held, not only within Karabiner's 1 s default.
    assert manipulator['parameters'] == {
        'basic.to_if_alone_timeout_milliseconds': ONE_SHOT_TIMEOUT_MILLISECONDS}
    assert ONE_SHOT_TIMEOUT_MILLISECONDS > 0  # 0 would never arm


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


def test_osm_key_holds_as_modifiers_and_taps_as_one_shot():
    from src.logic.merge_kb_config import ONE_SHOT_TIMEOUT_MILLISECONDS
    [manipulator] = _manipulators({0: {'right_shift': {'type': 'osm', 'data': 'left_shift + left_alt'}}})
    assert manipulator['to'] == [{'key_code': 'left_shift', 'modifiers': ['left_alt']}]
    assert manipulator['to_if_alone'] == [
        {'sticky_modifier': {'left_shift': 'on'}},
        {'sticky_modifier': {'left_option': 'on'}},
    ]
    assert manipulator['parameters'] == {
        'basic.to_if_alone_timeout_milliseconds': ONE_SHOT_TIMEOUT_MILLISECONDS}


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
    assert merge_kb_config.lint_rule(rule) is None
