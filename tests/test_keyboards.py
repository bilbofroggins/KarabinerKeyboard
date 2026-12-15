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


def test_unreadable_keyboard_is_moved_aside_and_opens_empty(base_dir):
    from src.logic.notices import notices
    (base_dir / 'keyboards').mkdir()
    broken = base_dir / 'keyboards' / 'default.yaml'
    broken.write_text('layers: {0: {a: [unclosed\n')

    keyboards.keyboard_manager()
    assert YAML_Config().data['layers'] == {0: {}}
    assert (base_dir / 'keyboards' / 'default.yaml.broken').read_text() == (
        'layers: {0: {a: [unclosed\n')
    assert read(broken)['layers'] == {0: {}}  # a fresh, valid file in its place
    notice = notices.current()
    assert notice is not None and notice.title == "Couldn't read keyboard 'default'"
    assert 'default.yaml.broken' in notice.detail


def test_keyboard_that_cannot_be_moved_aside_is_never_overwritten(base_dir, monkeypatch):
    from src.logic import yaml_config

    def refuse(path, suffix='.broken'):
        raise PermissionError(13, 'Permission denied', path)
    monkeypatch.setattr(yaml_config, 'move_aside', refuse)
    (base_dir / 'keyboards').mkdir()
    broken = base_dir / 'keyboards' / 'default.yaml'
    broken.write_text('layers: [\n')

    keyboards.keyboard_manager()
    editor = YAML_Config()
    assert editor.save_blocked
    editor.save(0, 'a', 'single', 'b')  # shown in the banner, not raised
    with pytest.raises(PermissionError):
        editor.save_yaml()
    assert broken.read_text() == 'layers: [\n'


def test_bad_key_settings_are_left_out_and_the_original_kept(base_dir):
    from src.logic.notices import notices
    (base_dir / 'keyboards').mkdir()
    path = base_dir / 'keyboards' / 'default.yaml'
    original = yaml.safe_dump({'name': 'Default', 'layout': 'mac-ansi', 'layers': {
        0: {'a': {'type': 'single', 'data': 'b'}, 'c': 'not a setting', 1: {'type': 'single', 'data': 'x'}},
        '2': {'d': {'data': 'e'}},
        'two': {},
    }})
    path.write_text(original)

    keyboards.keyboard_manager()
    layers = YAML_Config().data['layers']
    assert layers == {0: {'a': {'type': 'single', 'data': 'b'}, '1': {'type': 'single', 'data': 'x'}},
                      2: {}}
    assert read(path)['layers'] == layers
    assert (base_dir / 'keyboards' / 'default.yaml.broken').read_text() == original
    notice = notices.current()
    assert notice is not None
    assert "Default layer, key c (not a key setting)" in notice.detail
    assert "Layer 2, key d (no type)" in notice.detail
    assert "layer 'two' (not a layer number)" in notice.detail


def test_old_key_names_are_renamed_in_memory_and_saved_later(base_dir):
    from src.logic.notices import notices
    (base_dir / 'keyboards').mkdir()
    path = base_dir / 'keyboards' / 'default.yaml'
    original = yaml.safe_dump({'name': 'Default', 'layout': 'mac-ansi', 'layers': {
        0: {
            'delete': {'type': 'single', 'data': 'left_shift + keypad_divide'},
            'pause_break,j': {'type': 'multi', 'data': ['num_lock', 'a']},
            'caps_lock': {'type': 'layer|LT', 'data': '1|left_command + keypad_add'},
            'f13': {'type': 'shell', 'data': 'echo delete'},
            'f14': {'type': 'conditional', 'data': 'delete'},
            'a': {'type': 'single', 'data': 'b'},
        },
        1: {},
    }})
    path.write_text(original)

    keyboards.keyboard_manager()
    editor = YAML_Config()
    assert editor.data['layers'][0] == {
        'delete_forward': {'type': 'single', 'data': 'left_shift + keypad_slash'},
        'pause,j': {'type': 'multi', 'data': ['keypad_num_lock', 'a']},
        'caps_lock': {'type': 'layer|LT', 'data': '1|left_command + keypad_plus'},
        'f13': {'type': 'shell', 'data': 'echo delete'},  # a command, not key codes
        'f14': {'type': 'conditional', 'data': 'delete'},  # a variable name
        'a': {'type': 'single', 'data': 'b'},
    }
    assert path.read_text() == original  # opening a keyboard doesn't rewrite it
    assert notices.current() is None

    editor.save(0, 'a', 'single', 'c')
    saved = read(path)['layers'][0]
    assert 'delete_forward' in saved and 'delete' not in saved


def test_old_key_name_also_set_under_its_new_name_is_left_out(base_dir):
    from src.logic.notices import notices
    (base_dir / 'keyboards').mkdir()
    path = base_dir / 'keyboards' / 'default.yaml'
    original = yaml.safe_dump({'name': 'Default', 'layout': 'mac-ansi', 'layers': {0: {
        'delete': {'type': 'single', 'data': 'a'},
        'delete_forward': {'type': 'single', 'data': 'b'},
    }}})
    path.write_text(original)

    keyboards.keyboard_manager()
    assert YAML_Config().data['layers'][0] == {'delete_forward': {'type': 'single', 'data': 'b'}}
    assert (base_dir / 'keyboards' / 'default.yaml.broken').read_text() == original
    notice = notices.current()
    assert notice is not None
    assert ('Default layer, key delete (an old name for delete_forward, which is also set)'
            in notice.detail)


def test_renaming_an_unreadable_keyboard_that_is_not_open_leaves_it_alone(base_dir):
    manager = keyboards.keyboard_manager()
    other = base_dir / 'keyboards' / 'other.yaml'
    other.write_text('layers: [\n')
    assert [k.name for k in manager.keyboards()] == ['Default', 'other']
    with pytest.raises(yaml.YAMLError):
        manager.update('other', name='Renamed')
    assert other.read_text() == 'layers: [\n'


def test_keyboard_list_rereads_a_file_only_when_it_changes(base_dir, monkeypatch):
    manager = keyboards.keyboard_manager()
    manager.create('Other', 'mac-ansi')
    reads = []
    real_read = keyboards._read_yaml
    monkeypatch.setattr(keyboards, '_read_yaml', lambda path: reads.append(path) or real_read(path))
    for _ in range(3):
        manager.keyboards()
    assert len(reads) == 1
    path = base_dir / 'keyboards' / 'other.yaml'
    path.write_text(yaml.safe_dump({'name': 'Changed name', 'layout': 'mac-ansi', 'layers': {0: {}}}))
    assert 'Changed name' in [k.name for k in manager.keyboards()]


def test_saving_keeps_the_file_mode_and_leaves_no_temp_file(base_dir):
    import os
    import stat
    keyboards.keyboard_manager()
    path = base_dir / 'keyboards' / 'default.yaml'
    path.chmod(0o600)
    YAML_Config().save(0, 'a', 'single', 'b')
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert sorted(os.listdir(path.parent)) == ['default.yaml']


def _merged(manager):
    """What merge_into_karabiner_config records after a merge."""
    manager.set_active(manager.selected_id, keyboards.layers_fingerprint(YAML_Config().data))


def test_merge_status_follows_edits_since_the_merge(base_dir):
    manager = keyboards.keyboard_manager()
    assert manager.merge_status('default') == 'not_active'
    _merged(manager)
    assert manager.merge_status('default') == 'merged'

    YAML_Config().save(0, 'a', 'single', 'b')
    assert manager.merge_status('default') == 'changed'
    YAML_Config().save(0, 'a', None, None)  # undone by hand: as merged again
    assert manager.merge_status('default') == 'merged'

    # Name and layout aren't part of the rule.
    manager.update('default', name='Renamed', layout='mac-full-keypad')
    assert manager.merge_status('default') == 'merged'

    YAML_Config().save(0, 'a', 'single', 'b')
    # Remembered across launches.
    reopened = KeyboardManager(str(base_dir))
    assert reopened.merge_status('default') == 'changed'


def test_merge_status_of_the_active_keyboard_while_another_is_open(base_dir):
    manager = keyboards.keyboard_manager()
    # A file with an old key name: the editor renames it on load but only
    # saves on the next edit, so the file still differs from what was merged.
    path = base_dir / 'keyboards' / 'default.yaml'
    path.write_text(yaml.safe_dump({'name': 'Default', 'layout': 'mac-ansi', 'layers': {
        0: {'keypad_divide': {'type': 'single', 'data': 'b'}}}}))
    YAML_Config().load(str(path))
    assert 'keypad_slash' in YAML_Config().data['layers'][0]
    _merged(manager)
    assert 'keypad_divide' in path.read_text()
    other = manager.create('Other', 'mac-ansi')
    manager.select(other)
    assert manager.merge_status(other) == 'not_active'
    assert manager.merge_status('default') == 'merged'

    path.write_text(path.read_text().replace("data: b", "data: c"))
    assert manager.merge_status('default') == 'changed'


def test_merge_status_unknown_before_fingerprints_were_kept(base_dir):
    keyboards.keyboard_manager()
    (base_dir / 'state.yaml').write_text(yaml.safe_dump({'selected': 'default',
                                                         'active': 'default'}))
    manager = KeyboardManager(str(base_dir))
    assert manager.merge_status('default') == 'unknown'


def test_deleting_the_active_keyboard_forgets_the_fingerprint(base_dir):
    manager = keyboards.keyboard_manager()
    other = manager.create('Other', 'mac-ansi')
    _merged(manager)
    manager.delete('default')
    assert manager.state['merged'] is None
    assert manager.merge_status(other) == 'not_active'
