import os
from pathlib import Path

import pytest
import yaml

from src.logic import keyboards
from src.logic.keyboards import KeyboardManager, keyboard_structure_problem
from src.logic.notices import notices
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


@pytest.mark.parametrize('text', [
    '', 'null', 'hello', '[a, b]', '{}', 'name: Work', 'layers:', 'layers: []',
    'layers: false', 'layers: wrong',
])
def test_structure_problem_precedes_normalization(text: str) -> None:
    data = yaml.safe_load(text)
    assert keyboard_structure_problem(data)
    assert data == yaml.safe_load(text)


@pytest.mark.parametrize('text', [
    'layers: {}', 'layers: {0: null}', 'layers: {1: bad}',
])
def test_structure_check_leaves_individual_layers_to_clean_layers(text: str) -> None:
    data = yaml.safe_load(text)
    assert keyboard_structure_problem(data) is None
    assert data == yaml.safe_load(text)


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


@pytest.mark.parametrize('original', [
    b'null\n', b'layers: []\n', b'layers: [', b'\xff',
])
def test_bad_legacy_file_reaches_editor_recovery_intact(
    base_dir: Path, original: bytes,
) -> None:
    legacy = base_dir / 'default.yaml'
    legacy.write_bytes(original)
    manager = keyboards.keyboard_manager()

    assert manager.active_id is None
    assert legacy.read_bytes() == original
    assert Path(manager.selected_path()).read_bytes() == original
    notice = notices.current()
    assert notice is not None and 'default.yaml' in notice.detail


def test_unreadable_legacy_is_not_a_fresh_install(base_dir: Path) -> None:
    (base_dir / 'default.yaml').mkdir()
    manager = keyboards.keyboard_manager()
    assert not Path(manager.selected_path()).exists()
    assert not (base_dir / 'state.yaml').exists()
    assert notices.current() is not None


def test_migration_runs_only_once(base_dir):
    (base_dir / 'default.yaml').write_text(yaml.safe_dump({'layers': {0: {}}}))
    manager = keyboards.keyboard_manager()
    manager.create('Second', 'mac-ansi')
    manager.delete('default')
    # A new process: default.yaml still exists but must not come back.
    again = KeyboardManager(str(base_dir))
    assert [k.id for k in again.keyboards()] == ['second']


def test_list_failure_at_startup_and_during_draw_is_not_an_empty_install(
    base_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = base_dir / 'keyboards'
    folder.mkdir()
    default = folder / 'default.yaml'
    original = 'layers: {0: {a: {type: single, data: b}}}\n'
    default.write_text(original)
    (folder / 'work.yaml').write_text('layers: {}')
    state = base_dir / 'state.yaml'
    state.write_text('selected: work\nactive: default\n')
    listdir = os.listdir

    def refuse(path: str) -> list[str]:
        if path == str(folder):
            raise PermissionError(13, 'Permission denied', path)
        return listdir(path)

    with monkeypatch.context() as patch:
        patch.setattr(os, 'listdir', refuse)
        manager = keyboards.keyboard_manager()
        assert manager.selected_id == 'work'
        assert manager.active_id == 'default'
        assert manager.keyboards() == []
        notice = notices.current()
        assert notice is not None and 'Permission denied' in notice.detail
        notices.dismiss()
        assert manager.keyboards() == []
        assert notices.current() is None  # don't repeat the banner every frame
        with pytest.raises(PermissionError):
            manager.create('Default', 'mac-ansi')
        with pytest.raises(PermissionError):
            manager.create('New', 'mac-ansi')

    assert default.read_text() == original
    assert state.read_text() == 'selected: work\nactive: default\n'
    assert [k.id for k in manager.keyboards()] == ['default', 'work']
    with monkeypatch.context() as patch:
        patch.setattr(os, 'listdir', refuse)
        assert manager.keyboards() == []
        assert notices.current() is not None  # a new outage


def test_list_failure_without_state_does_not_start_migration(
    base_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    (base_dir / 'default.yaml').write_text('layers: {}')

    def fail(path: str) -> list[str]:
        raise OSError('disk error')

    monkeypatch.setattr(os, 'listdir', fail)
    manager = keyboards.keyboard_manager()
    assert manager.selected_id == 'default'
    assert manager.active_id is None
    assert not Path(manager.selected_path()).exists()
    assert not (base_dir / 'state.yaml').exists()
    assert notices.current() is not None


@pytest.mark.parametrize('dangling', [True, False])
@pytest.mark.parametrize('startup', [True, False])
def test_stale_listing_cannot_overwrite_a_destination(
    base_dir: Path, monkeypatch: pytest.MonkeyPatch, dangling: bool, startup: bool,
) -> None:
    folder = base_dir / 'keyboards'
    folder.mkdir()
    manager = None if startup else keyboards.keyboard_manager()
    path = folder / ('default.yaml' if startup else 'work.yaml')
    target = base_dir / 'missing.yaml'
    if dangling:
        path.symlink_to(target)
    else:
        path.write_text('layers: {2: {}}')

    # Even a successful scan can be stale by the time the file is published.
    monkeypatch.setattr(KeyboardManager, '_keyboard_ids', lambda self: [])
    if manager is None:
        keyboards.keyboard_manager()
        assert notices.current() is not None
        assert not (base_dir / 'state.yaml').exists()
    else:
        with pytest.raises(FileExistsError):
            manager.create('Work', 'mac-ansi')
    if dangling:
        assert path.is_symlink() and not target.exists()
    else:
        assert path.read_text() == 'layers: {2: {}}'
    assert not any(item.is_dir() for item in folder.iterdir())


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


def test_delete_does_not_depend_on_another_scan_after_removal(
    base_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = keyboards.keyboard_manager()
    manager.create('Other', 'mac-ansi')
    original = Path(manager.selected_path())
    listdir = os.listdir

    def fail_after_removal(path: str) -> list[str]:
        if path == manager.keyboards_dir and not original.exists():
            raise OSError('disk error')
        return listdir(path)

    monkeypatch.setattr(os, 'listdir', fail_after_removal)
    manager.delete('default')
    assert manager.selected_id == 'other'
    assert read(base_dir / 'state.yaml')['selected'] == 'other'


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


@pytest.mark.parametrize('original', ['layers: [\n', 'layers: []\n', 'null\n'])
def test_renaming_an_unreadable_keyboard_that_is_not_open_leaves_it_alone(
    base_dir: Path, original: str,
) -> None:
    manager = keyboards.keyboard_manager()
    other = base_dir / 'keyboards' / 'other.yaml'
    other.write_text(original)
    assert [k.name for k in manager.keyboards()] == ['Default', 'other']
    with pytest.raises(yaml.YAMLError):
        manager.update('other', name='Renamed')
    assert other.read_text() == original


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
