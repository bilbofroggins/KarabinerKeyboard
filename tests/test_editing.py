"""What the editor's save, delete and condition actions do to a keyboard."""
import pytest
import yaml

from src.logic import keyboards
from src.logic.merge_kb_config import binding_manipulators
from src.logic.yaml_config import YAML_Config, layer_target


@pytest.fixture
def open_keyboard(tmp_path, monkeypatch):
    """Open a keyboard with the given layers; returns the editor and the file."""
    monkeypatch.setattr(keyboards.config, 'app_config_dir', str(tmp_path))

    def open_with(layers: dict):
        (tmp_path / 'keyboards').mkdir()
        path = tmp_path / 'keyboards' / 'default.yaml'
        path.write_text(yaml.safe_dump(
            {'name': 'Default', 'layout': 'mac-ansi', 'layers': layers}))
        keyboards.keyboard_manager()
        return YAML_Config(), path
    return open_with


def saved_layers(path):
    return yaml.safe_load(path.read_text())['layers']


def test_layer_target():
    assert layer_target('layer|MO', 2) == 2
    assert layer_target('layer|LT', '3|left_shift + a') == 3
    assert layer_target('layer|TO', '1') == 1
    assert layer_target('layer|TO', 'nonsense') is None
    assert layer_target('single', '1') is None
    assert layer_target(None, 1) is None


def test_saving_a_key_keeps_its_condition_and_apps(open_keyboard):
    editor, path = open_keyboard({0: {'caps_lock': {
        'type': 'single', 'data': 'escape', 'if': 'work_mode', 'app': ['com.apple.Terminal']}}})
    editor.save(0, 'caps_lock', 'single', 'left_control + escape')
    assert saved_layers(path)[0]['caps_lock'] == {
        'type': 'single', 'data': 'left_control + escape',
        'if': 'work_mode', 'app': ['com.apple.Terminal']}


def test_saving_none_removes_the_key(open_keyboard):
    editor, path = open_keyboard({0: {'a': {'type': 'single', 'data': 'b'}}})
    editor.save(0, 'a', None, None)
    assert saved_layers(path)[0] == {}
    assert editor.key_type(0, 'a') == ''


def test_a_layer_key_creates_its_layer_when_saved(open_keyboard):
    editor, path = open_keyboard({0: {}})
    editor.save(0, 'caps_lock', 'layer|LT', '1|escape')
    editor.save(0, 'tab', 'layer|MO', 2)
    assert set(saved_layers(path)) == {0, 1, 2}
    assert saved_layers(path)[1] == {}


def test_removing_a_condition(open_keyboard):
    editor, path = open_keyboard({0: {'a': {'type': 'single', 'data': 'b', 'if': 'x'}}})
    editor.set_if_variable(0, 'a', None)
    assert saved_layers(path)[0]['a'] == {'type': 'single', 'data': 'b'}


def test_deleting_a_layer_deletes_the_keys_that_go_to_it(open_keyboard):
    editor, path = open_keyboard({
        0: {'caps_lock': {'type': 'layer|TO', 'data': 1},
            'tab': {'type': 'layer|LT', 'data': '1|tab'},
            'f': {'type': 'layer|MO', 'data': 2},
            'a': {'type': 'single', 'data': 'b'}},
        1: {'j': {'type': 'single', 'data': 'down_arrow'},
            'escape': {'type': 'layer|TO', 'data': 1}},
        2: {'k': {'type': 'layer|MO', 'data': 1}},
    })
    assert editor.keys_going_to(1) == [(0, 'caps_lock'), (0, 'tab'), (2, 'k')]

    removed = editor.delete_layer(1)

    assert removed == [(0, 'caps_lock'), (0, 'tab'), (2, 'k')]
    assert saved_layers(path) == {
        0: {'f': {'type': 'layer|MO', 'data': 2}, 'a': {'type': 'single', 'data': 'b'}},
        2: {},
    }
    # Nothing left turns layer1 on, so no key is stuck waiting for it to go off.
    sets = [to['set_variable']['name']
            for _, manipulators in binding_manipulators(editor.data)
            for m in manipulators for to in m.get('to', []) if 'set_variable' in to]
    assert 'layer1' not in sets


def test_a_new_layer_does_not_show_the_keys_of_a_deleted_one(open_keyboard):
    editor, _ = open_keyboard({0: {}, 1: {'j': {'type': 'single', 'data': 'down_arrow'}}})
    assert editor.key_type(1, 'j') == 'single'  # drawn once, so cached
    editor.delete_layer(1)
    assert editor.key_type(1, 'j') == ''  # a deleted layer is drawn empty, not an error
    assert editor.key_overriddes(1, 'j') == (None, None)
    editor.add_layer(1)
    assert editor.key_type(1, 'j') == ''
    assert editor.all_simultaneous_overrides(1) == {}
