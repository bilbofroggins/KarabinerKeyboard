from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from src.logic import merge_kb_config
from src.logic.keyboards import keyboard_manager
from src.logic.notices import notices
from src.logic.yaml_config import YAML_Config


def saved_layers() -> dict:
    return yaml.safe_load(Path(YAML_Config().path).read_text())['layers']


def test_delete_and_restore_layer_is_a_single_edit() -> None:
    keyboard = YAML_Config()
    keyboard.save(0, 'tab', 'layer|LT', '1|escape')
    keyboard.save(1, 'j,k', 'single', 'down_arrow', 'work')
    keyboard.save(0, 'spacebar', 'layer|MO', 1)
    before = saved_layers()
    assert keyboard.all_simultaneous_overrides(1)
    keyboard.delete_layer(1)
    assert saved_layers() == {0: {}}
    assert not keyboard.all_simultaneous_overrides(1)
    keyboard.restore('undo')
    assert saved_layers() == before
    assert keyboard.key_type(0, 'tab') == 'layer|LT'
    assert keyboard.all_simultaneous_overrides(1)['j,k']['if'] == 'work'
    keyboard.restore('redo')
    assert not keyboard.key_type(0, 'tab')
    assert not keyboard.all_simultaneous_overrides(1)
    assert saved_layers() == {0: {}}


def test_undo_keeps_redo_until_a_real_change() -> None:
    keyboard = YAML_Config()
    keyboard.save(0, 'j', 'single', 'k')
    keyboard.set_if_variable(0, 'j', 'work')
    keyboard.restore('undo')
    assert keyboard.get_if_variable(0, 'j') is None
    keyboard.save(0, 'j', 'single', 'k')  # Unchanged Confirm.
    assert keyboard.history.available('redo')
    keyboard.save(0, 'j', 'single', 'f')
    assert not keyboard.history.available('redo')
    keyboard.restore('undo')
    assert saved_layers()[0]['j']['data'] == 'k'
    keyboard.restore('undo')
    assert not keyboard.history.available('undo')
    assert saved_layers() == {0: {}}


def test_reset_is_undoable_per_keyboard_and_preserves_metadata() -> None:
    manager = keyboard_manager()
    keyboard = YAML_Config()
    other = manager.create('Work', 'mac-ansi')
    path = Path(manager.keyboard_path(other))
    path.write_text('name: Work\nlayers: {0: {j: {type: single, data: b}}}')
    keyboard.add_layer(4)
    manager.select(other)
    keyboard.save(0, 'j', 'single', 'c')
    manager.update(other, name='Job', layout='mac-full-keypad')
    manager.select('default')
    keyboard.restore('undo')
    assert saved_layers() == {0: {}}
    manager.select(other)
    keyboard.restore('reset')
    assert saved_layers()[0]['j']['data'] == 'b'
    assert yaml.safe_load(path.read_text())['name'] == 'Job'
    assert keyboard.data['layout'] == 'mac-full-keypad'
    assert not keyboard.history.available('reset')
    keyboard.restore('undo')
    assert saved_layers()[0]['j']['data'] == 'c'
    manager.select('default')
    keyboard.restore('redo')
    assert 4 in saved_layers()


def test_reset_restores_key_order() -> None:
    manager = keyboard_manager()
    Path(manager.selected_path()).write_text(
        'layers: {0: {j: {type: single, data: b}, k: {type: single, data: c}}}'
    )
    keyboard = YAML_Config()
    keyboard.save(0, 'j', None, None)
    keyboard.save(0, 'j', 'single', 'b')
    assert list(saved_layers()[0]) == ['k', 'j']
    assert keyboard.history.available('reset')
    keyboard.restore('reset')
    assert list(saved_layers()[0]) == ['j', 'k']


def test_deleted_keyboard_id_cannot_inherit_history() -> None:
    manager = keyboard_manager()
    manager.create('Work', 'mac-ansi')
    keyboard = YAML_Config()
    keyboard.save(0, 'j', 'single', 'b')
    keyboard.restore('undo')
    manager.delete('default')
    manager.select(manager.create('Default', 'mac-ansi'))
    assert manager.selected_id == 'default'
    assert not keyboard.history.available('redo')


@pytest.mark.parametrize('invalid', [b'layers: []', b'{}', b'null', b'layers: [', b''])
def test_invalid_documents_cannot_remove_installed_rules(
    invalid: bytes, monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = keyboard_manager()
    path = Path(manager.selected_path())
    path.write_bytes(invalid)
    save = Mock()
    monkeypatch.setattr(merge_kb_config, 'save_karabiner_config', save)
    keyboard = YAML_Config()
    assert Path(f'{path}.broken').read_bytes() == invalid
    assert keyboard.merge_blocked and notices.current() is not None
    manager.select(manager.create('Work', 'mac-ansi'))
    assert not keyboard.merge_blocked
    manager.select('default')
    assert keyboard.merge_blocked
    monkeypatch.setattr(YAML_Config, '_instance', None)  # Reopen after a restart.
    keyboard = YAML_Config()
    assert keyboard.merge_blocked
    assert not merge_kb_config.merge_into_karabiner_config()
    save.assert_not_called()
    keyboard.save(0, 'j', 'single', 'k')
    assert not keyboard.merge_blocked
    keyboard.load_yaml()
    assert not keyboard.merge_blocked
    assert saved_layers()[0]['j']['data'] == 'k'
    assert Path(f'{path}.broken').read_bytes() == invalid


def test_missing_keyboard_is_not_created_by_an_edit() -> None:
    path = Path(keyboard_manager().selected_path())
    path.unlink()
    keyboard = YAML_Config()
    keyboard.save(0, 'j', 'single', 'k')
    assert keyboard.save_blocked and keyboard.merge_blocked
    assert not path.exists()


def test_access_error_does_not_move_an_unreadable_path() -> None:
    path = Path(keyboard_manager().selected_path())
    path.unlink()
    path.mkdir()
    keyboard = YAML_Config()
    assert keyboard.save_blocked and keyboard.merge_blocked
    assert path.is_dir() and not Path(f'{path}.broken').exists()
