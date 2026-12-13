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
