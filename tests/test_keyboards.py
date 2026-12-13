import pytest
import yaml

from src.logic import keyboards
from src.logic.keyboards import KeyboardManager
from src.logic.yaml_config import YAML_Config


@pytest.fixture
def base_dir(tmp_path, monkeypatch):
    """Point the app-wide singletons at an empty config dir."""
    monkeypatch.setattr(keyboards.config, 'app_config_dir', str(tmp_path))
    monkeypatch.setattr(keyboards, '_manager', None)
    monkeypatch.setattr(YAML_Config, '_instance', None)
    return tmp_path


def read(path):
    return yaml.safe_load(path.read_text())


def test_fresh_install_creates_default_keyboard_not_active(base_dir):
    manager = keyboards.keyboard_manager()
    assert [k.id for k in manager.keyboards()] == ['default']
    assert manager.selected_id == 'default'
    assert manager.active_id is None
    data = read(base_dir / 'keyboards' / 'default.yaml')
    assert data == {'name': 'Default', 'layout': 'mac-ansi', 'layers': {0: {}}}


def test_old_default_yaml_is_copied_and_marked_active(base_dir):
    old = {'layers': {0: {'a': {'type': 'single', 'data': 'b'}}, 1: {}}}
    (base_dir / 'default.yaml').write_text(yaml.safe_dump(old))

    manager = keyboards.keyboard_manager()
    assert manager.active_id == 'default'
    data = read(base_dir / 'keyboards' / 'default.yaml')
    assert data['layers'] == old['layers']
    assert data['name'] == 'Default'
    assert data['layout'] == 'mac-ansi'
    # The original stays for older app versions.
    assert read(base_dir / 'default.yaml') == old
    assert YAML_Config().data['layers'][0]['a']['data'] == 'b'


def test_migration_runs_only_once(base_dir):
    (base_dir / 'default.yaml').write_text(yaml.safe_dump({'layers': {0: {}}}))
    manager = keyboards.keyboard_manager()
    manager.create('Second', 'mac-ansi')
    manager.delete('default')
    # A new process: default.yaml still exists but must not come back.
    again = KeyboardManager(str(base_dir))
    assert [k.id for k in again.keyboards()] == ['second']


def test_create_select_and_edit_are_separate_files(base_dir):
    manager = keyboards.keyboard_manager()
    YAML_Config().save(0, 'a', 'single', 'b')

    work_id = manager.create('Work', 'mac-full-keypad')
    assert work_id == 'work'
    manager.select(work_id)
    assert YAML_Config().key_overriddes(0, 'a') == (None, None)
    YAML_Config().save(0, 'c', 'single', 'd')

    manager.select('default')
    assert YAML_Config().key_overriddes(0, 'a') == ('single', 'b')
    assert YAML_Config().key_overriddes(0, 'c') == (None, None)
    assert read(base_dir / 'keyboards' / 'work.yaml')['layers'][0] == {
        'c': {'type': 'single', 'data': 'd'}}
    assert read(base_dir / 'state.yaml')['selected'] == 'default'


def test_ids_are_unique_and_rename_keeps_the_id(base_dir):
    manager = keyboards.keyboard_manager()
    assert manager.create('My Board!', 'mac-ansi') == 'my-board'
    assert manager.create('my board', 'mac-ansi') == 'my-board-2'
    manager.update('my-board', name='Renamed')
    renamed = manager.get('my-board')
    assert renamed is not None and renamed.name == 'Renamed'
    assert manager.name_taken('renamed')
    assert not manager.name_taken('renamed', except_id='my-board')


def test_updating_the_selected_keyboard_keeps_unsaved_layers(base_dir):
    manager = keyboards.keyboard_manager()
    YAML_Config().save(0, 'a', 'single', 'b')
    manager.update('default', name='Laptop', layout='mac-full-keypad')
    data = read(base_dir / 'keyboards' / 'default.yaml')
    assert data['name'] == 'Laptop'
    assert data['layout'] == 'mac-full-keypad'
    assert data['layers'][0]['a']['data'] == 'b'
    assert manager.selected().name == 'Laptop'


def test_delete_rules(base_dir):
    manager = keyboards.keyboard_manager()
    with pytest.raises(ValueError):
        manager.delete('default')
    other = manager.create('Other', 'mac-ansi')
    manager.set_active('default')
    manager.delete('default')
    assert manager.active_id is None
    assert manager.selected_id == other
    assert YAML_Config().path.endswith('other.yaml')


def test_state_pointing_at_missing_keyboards_is_repaired(base_dir):
    keyboards.keyboard_manager()
    (base_dir / 'state.yaml').write_text(yaml.safe_dump({'selected': 'gone', 'active': 'gone'}))
    manager = KeyboardManager(str(base_dir))
    assert manager.selected_id == 'default'
    assert manager.active_id is None


def test_hand_edited_file_with_missing_fields_loads(base_dir):
    (base_dir / 'keyboards').mkdir()
    (base_dir / 'keyboards' / 'bare.yaml').write_text('layers:\n  0:\n')
    manager = keyboards.keyboard_manager()
    info = manager.get('bare')
    assert info is not None
    assert (info.name, info.layout) == ('bare', 'mac-ansi')
    assert YAML_Config().data['layers'] == {0: {}}


def test_saving_through_a_symlinked_file_keeps_the_link(base_dir, tmp_path_factory):
    """A keyboard file linked into a dotfiles repo must stay linked after a save."""
    repo = tmp_path_factory.mktemp('repo')
    real = repo / 'default.yaml'
    real.write_text(yaml.safe_dump({'name': 'Default', 'layout': 'mac-ansi', 'layers': {0: {}}}))
    (base_dir / 'keyboards').mkdir()
    link = base_dir / 'keyboards' / 'default.yaml'
    link.symlink_to(real)

    keyboards.keyboard_manager().update('default', name='Renamed')
    editor = YAML_Config()
    editor.add_layer(3)
    editor.save_yaml()

    assert link.is_symlink()
    assert read(real)['name'] == 'Renamed'
    assert 3 in read(real)['layers']
    assert not list(repo.glob('*.tmp'))


def test_saving_through_a_symlinked_keyboards_folder(base_dir, tmp_path_factory):
    repo = tmp_path_factory.mktemp('repo')
    (base_dir / 'keyboards').symlink_to(repo, target_is_directory=True)

    manager = keyboards.keyboard_manager()
    new_id = manager.create('Laptop', 'mac-ansi')

    assert (base_dir / 'keyboards').is_symlink()
    assert read(repo / f'{new_id}.yaml')['name'] == 'Laptop'
