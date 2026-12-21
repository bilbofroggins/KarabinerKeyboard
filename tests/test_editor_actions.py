"""Exercise the editor's action callbacks and files without opening a window."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pyray as ray
import pytest
import yaml

import src.panels.global_vars as g
from src.components.banner import Banner, draw_banner
from src.components.drawing_helper import DrawingHelper
from src.components.scroll import EditorScroll, ListScroll
from src.config import config
from src.devices.keyboard_controller import KeyboardController
from src.logic import merge_kb_config
from src.logic.event_bus import EventBus
from src.logic.global_state import GlobalState
from src.logic.keyboards import keyboard_manager
from src.logic.notices import notices
from src.logic.yaml_config import YAML_Config
from src.panels.click_handler import ClickHandler, handle_clicks
from src.panels.content_panel import ContentPanel
from src.panels.list_panel import ROW_HEIGHT, ListPanel
from src.versions.updater import Updater


@pytest.fixture
def editor(monkeypatch: pytest.MonkeyPatch) -> ContentPanel:
    monkeypatch.setattr(Updater, 'check', lambda self: None)
    monkeypatch.setattr(g, 'panel_registry', [])
    monkeypatch.setattr(EventBus, '_instance', None)
    monkeypatch.setattr(GlobalState, '_instance', None)
    monkeypatch.setattr(KeyboardController, 'keys_held_down', set())
    monkeypatch.setattr(merge_kb_config, 'lint_rules', lambda rules: None)
    monkeypatch.setattr(config, 'enabled_flag', True)
    path = Path(config.kb_config_location)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'profiles': [{
        'selected': True, 'complex_modifications': {'rules': [
            {'description': 'KBKeyboard', 'manipulators': [{'old': True}]},
            {'description': 'Other'},
        ]},
    }]}))
    return ContentPanel(ListPanel())


def rules() -> list[dict]:
    profile = json.loads(Path(config.kb_config_location).read_text())['profiles'][0]
    return profile['complex_modifications']['rules']


def edit(editor: ContentPanel, key: str = '0:j') -> None:
    editor.current_key[0] = key
    GlobalState().input_focus = 'edit_view'
    EventBus().notify('key_click')


def choose(editor: ContentPanel, label: str) -> None:
    question = editor.question
    assert question is not None
    choice = next(choice for choice in question.choices if choice.label == label)
    assert choice.enabled
    editor.dismiss()
    choice.callback()


def test_merge_pending_key_and_reapply_in_another_profile(editor: ContentPanel) -> None:
    edit(editor)
    editor.edit_view.section_shown.state = [['k']]
    editor.request_merge()
    assert rules()[0]['manipulators'] == [{'old': True}]
    editor.dismiss()
    assert editor.edit_view.changed_tabs() == ['Keybind']
    editor.request_merge()
    choose(editor, 'Save & Merge')
    assert rules()[0]['manipulators'][0]['to'][0]['key_code'] == 'k'
    saved = yaml.safe_load(Path(YAML_Config().path).read_text())
    assert saved['layers'][0]['j']['data'] == 'k'
    assert editor.current_key[0] is None
    GlobalState().frame += 121
    assert editor.layer_tabs_view.merge_button_look() == ('Merge', config.button_color)

    path = Path(config.kb_config_location)
    first = json.loads(path.read_text())['profiles'][0]
    first['selected'] = False
    path.write_text(json.dumps({'profiles': [first, {'selected': True}]}))
    editor.request_merge()
    profiles = json.loads(path.read_text())['profiles']
    assert profiles[0] == first
    assert profiles[1]['complex_modifications']['rules'] == [rules()[0]]


def test_discard_draft_still_requires_explicit_removal(editor: ContentPanel) -> None:
    edit(editor)
    editor.edit_view.section_shown.state = [['k']]
    editor.request_merge()
    choose(editor, 'Discard & Merge')
    assert editor.current_key[0] is None
    assert len(rules()) == 2
    assert keyboard_manager().active_id is None
    assert editor.layer_tabs_view.merge_feedback_state is None
    editor.dismiss()
    editor.request_merge()
    choose(editor, 'Remove & Merge')
    assert rules() == [{'description': 'Other'}]
    editor.request_merge()  # Nothing left to remove.
    assert editor.question is None


def test_removal_approval_is_not_transferable(editor: ContentPanel) -> None:
    editor.request_merge()
    assert editor.question
    path = Path(config.kb_config_location)
    first = json.loads(path.read_text())['profiles'][0]
    first['selected'] = False
    path.write_text(json.dumps({'profiles': [first, {**first, 'selected': True}]}))
    before = path.read_bytes()
    choose(editor, 'Remove & Merge')
    assert editor.question and 'profile changed' in editor.question.detail
    assert path.read_bytes() == before
    choose(editor, 'Remove & Merge')
    profiles = json.loads(path.read_text())['profiles']
    assert profiles[0] == first
    assert profiles[1]['complex_modifications']['rules'] == [{'description': 'Other'}]


def test_discard_applies_existing_binding_not_draft(editor: ContentPanel) -> None:
    YAML_Config().save(0, 'j', 'single', 'b')
    edit(editor)
    assert not editor.edit_view.changed_tabs()
    editor.edit_view.section_shown.state = [['c']]
    editor.request_merge()
    choose(editor, 'Discard & Merge')
    assert rules()[0]['manipulators'][0]['to'][0]['key_code'] == 'b'
    assert YAML_Config().key_overriddes(0, 'j') == ('single', 'b')


def test_release_order_is_a_per_key_draft_and_round_trips(editor: ContentPanel) -> None:
    keyboard = YAML_Config()
    keyboard.save(0, 'j', 'layer|LT', '1|left_shift')
    keyboard.save(0, 'spacebar', 'layer|LT', 1)
    edit(editor)
    layer = editor.edit_view.sections['Layer']
    assert not layer.release_order
    layer.toggle_release_order()
    assert editor.edit_view.changed_tabs() == ['Layer']
    editor.request_merge()
    choose(editor, 'Save & Merge')
    saved = yaml.safe_load(Path(keyboard.path).read_text())['layers'][0]
    assert saved['j'] == {
        'type': 'layer|LT', 'data': '1|left_shift', 'release_order': True,
    }
    assert 'release_order' not in saved['spacebar']
    assert any('to_if_other_key_pressed' in m for m in rules()[0]['manipulators'])

    edit(editor, '0:spacebar')
    assert not layer.release_order
    edit(editor)
    assert layer.release_order
    assert not editor.edit_view.changed_tabs()
    layer.toggle_release_order()
    layer.submit()
    assert 'release_order' not in keyboard.data['layers'][0]['j']
    keyboard.restore('undo')
    assert keyboard.get_release_order(0, 'j')
    edit(editor)
    layer.click_layer_type_callback('MO')
    layer.submit()
    assert keyboard.data['layers'][0]['j'] == {'type': 'layer|MO', 'data': 1}


def test_old_delay_only_migrates_when_confirmed(editor: ContentPanel) -> None:
    keyboard = YAML_Config()
    keyboard.save(0, 'j', 'layer|LT', 1)
    keyboard.data['layers'][0]['j']['hold_delay'] = 80
    edit(editor)
    layer = editor.edit_view.sections['Layer']
    assert layer.release_order and not editor.edit_view.changed_tabs()
    assert keyboard.data['layers'][0]['j']['hold_delay'] == 80
    layer.submit()
    assert keyboard.data['layers'][0]['j'] == {
        'type': 'layer|LT', 'data': 1, 'release_order': True,
    }


def test_incomplete_hidden_draft_cannot_be_confirmed(editor: ContentPanel) -> None:
    edit(editor)
    editor.edit_view.sections['Layer'].click_layer_type_callback('LT')
    editor.request_merge()
    question = editor.question
    assert question and 'Layer' in question.detail and not question.choices[0].enabled
    editor.dismiss()
    editor.edit_view.sections['Layer'].click_layer_callback(1)
    editor.request_merge()
    choose(editor, 'Save & Merge')
    assert YAML_Config().data['layers'][0]['j'] == {'type': 'layer|LT', 'data': 1}
    assert 1 in YAML_Config().layers()


def test_confirm_and_merge_does_not_apply_after_write_error(
    editor: ContentPanel, monkeypatch: pytest.MonkeyPatch,
) -> None:
    edit(editor)
    editor.edit_view.section_shown.state = [['k']]
    monkeypatch.setattr(YAML_Config, 'save_yaml', Mock(side_effect=OSError('disk full')))
    editor.request_merge()
    choose(editor, 'Save & Merge')
    assert rules()[0]['manipulators'] == [{'old': True}]
    assert notices.current() is not None
    edit(editor, '0:b')
    editor.edit_view.section_shown.state = [['c']]
    editor.request_merge()
    assert editor.question and not editor.question.choices[1].enabled


def test_delete_confirmation_cant_move_between_keyboards(editor: ContentPanel) -> None:
    manager = keyboard_manager()
    other = manager.create('Other', 'mac-ansi')
    YAML_Config().save(0, 'tab', 'layer|MO', 1)
    tabs = editor.layer_tabs_view
    tabs.ask_to_delete(1)
    editor.open_keyboard(other)
    YAML_Config().save(0, 'tab', 'layer|MO', 1)
    assert not tabs.is_confirming(1)  # Even before the next draw.
    editor.sync_selection()
    assert tabs.confirming_delete is None
    tabs.delete_layer(1)
    assert YAML_Config().keys_going_to(1) == [(0, 'tab')]
    edit(editor)
    tabs.select_layer(1)
    editor.edit_view.section_shown.state = [['b']]
    editor.edit_view.section_shown.submit()
    assert YAML_Config().key_type(0, 'j') == 'single'
    assert not YAML_Config().key_type(1, 'j')


def test_history_protects_draft_and_reset_leaves_karabiner_alone(editor: ContentPanel) -> None:
    YAML_Config().save(0, 'tab', 'layer|MO', 1)
    editor.layer_tabs_view.select_layer(1)
    edit(editor, '1:j')
    editor.edit_view.section_shown.state = [['k']]
    editor.request_history('undo')
    assert editor.question is not None and 1 in YAML_Config().layers()
    editor.dismiss()
    assert editor.edit_view.changed_tabs() == ['Keybind']
    editor.request_history('reset')
    choose(editor, 'Reset')
    assert editor.layer == [0] and editor.current_key == [None]
    assert YAML_Config().data['layers'] == {0: {}}
    editor.request_history('undo')
    assert YAML_Config().keys_going_to(1) == [(0, 'tab')]
    assert rules()[0]['manipulators'] == [{'old': True}]


def test_toggle_replaces_get_and_cannot_be_gated(editor: ContentPanel) -> None:
    keyboard = YAML_Config()
    keyboard.save(0, 'j', 'single', 'k', 'work')
    edit(editor)
    condition = editor.edit_view.sections['Conditional']
    condition.mode = 'toggle'
    condition.submit()
    assert keyboard.data['layers'][0]['j'] == {'type': 'conditional', 'data': 'work'}
    edit(editor)
    condition.mode = 'get'
    assert not condition.can_submit()
    keyboard.set_if_variable(0, 'j', 'elsewhere')
    assert keyboard.get_if_variable(0, 'j') is None
    keyboard.restore('undo')
    assert keyboard.get_if_variable(0, 'j') == 'work'


@pytest.mark.parametrize('condition', ['work', 'another'])
def test_hand_written_toggle_plus_condition_is_rejected(condition: str) -> None:
    toggle = {'type': 'conditional', 'data': 'work', 'if': condition}
    with pytest.raises(merge_kb_config.MergeError, match='key j.*Get or Toggle'):
        merge_kb_config.binding_manipulators({'layers': {0: {'j': toggle}}})


def test_shortcut_does_not_leak_into_chord_picker(monkeypatch: pytest.MonkeyPatch) -> None:
    ctrl = KeyboardController
    key = ray.KeyboardKey
    monkeypatch.setattr(ctrl, 'keys_held_down', {key.KEY_LEFT_SUPER})
    monkeypatch.setattr(ctrl, 'pressed_keys', {key.KEY_LEFT_SUPER})
    monkeypatch.setattr(ctrl, 'presses', [key.KEY_Z])
    assert ctrl.history_shortcut() == 'undo'
    assert not ctrl.keys_held_down
    ctrl.pressed_keys.add(key.KEY_RIGHT_SHIFT)
    assert ctrl.history_shortcut() == 'redo'
    ctrl.pressed_keys.add(key.KEY_LEFT_ALT)
    assert ctrl.history_shortcut() is None
    ctrl.pressed_keys = {key.KEY_RIGHT_SUPER, key.KEY_A}
    assert ctrl.history_shortcut() is None


def test_banner_eats_covered_action_but_not_own_links(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ClickHandler, 'stack', [])
    monkeypatch.setattr(ray, 'draw_rectangle', Mock())
    monkeypatch.setattr(ray, 'draw_text', Mock())
    monkeypatch.setattr(ray, 'draw_line', Mock())
    monkeypatch.setattr(ray, 'measure_text', lambda text, size: len(text) * 10)
    monkeypatch.setattr(ray, 'is_mouse_button_pressed', lambda key: True)
    mouse = SimpleNamespace(x=490, y=250)
    monkeypatch.setattr(ray, 'get_mouse_position', lambda: mouse)
    covered, dismiss = Mock(), Mock()
    for mouse.x in (490, 473):
        ClickHandler.append(covered, [])
        draw_banner(Banner('Title', on_close=dismiss), 0, 280, 500)
        handle_clicks()
    covered.assert_not_called()
    dismiss.assert_called_once()


def test_sidebar_paging_reserves_new_button_row(monkeypatch: pytest.MonkeyPatch) -> None:
    keyboard = keyboard_manager()
    for i in range(20):
        keyboard.create(f'Work {i:02}', 'mac-ansi')
    monkeypatch.setattr(g, 'panel_registry', [])
    monkeypatch.setattr(ray, 'draw_text', Mock())
    monkeypatch.setattr(ray, 'draw_rectangle', Mock())
    monkeypatch.setattr(ray, 'measure_text', lambda text, size: len(text) * 8)
    monkeypatch.setattr(ray, 'get_mouse_position', lambda: SimpleNamespace(x=50, y=60))
    monkeypatch.setattr(ray, 'get_mouse_wheel_move', lambda: -10)
    pager = Mock()
    monkeypatch.setattr(DrawingHelper, 'button', pager)
    sidebar = ListPanel()
    monkeypatch.setattr(sidebar, 'draw_keyboard_row', lambda info, row, **kw: row + ROW_HEIGHT)
    options = Mock()
    monkeypatch.setattr(sidebar, 'draw_option', options)
    sidebar.draw()
    assert sidebar.scroll.first > 0
    new_row = options.call_args_list[0].args[2]
    assert pager.call_args.args[2] + 24 <= new_row < config.window_height - 45


def test_lists_follow_selection_and_clamp_after_deletion() -> None:
    scroll = ListScroll()
    ids = [str(i) for i in range(30)]
    assert list(scroll.visible(ids, '29', 4)) == [26, 27, 28, 29]
    assert list(scroll.visible(ids, '1', 4)) == [1, 2, 3, 4]
    assert list(scroll.visible(ids[:3], '1', 4)) == [0, 1, 2]


def test_editor_scroll_is_independent_of_sidebar(monkeypatch: pytest.MonkeyPatch) -> None:
    mouse = SimpleNamespace(x=50, y=50)
    monkeypatch.setattr(ray, 'get_mouse_position', lambda: mouse)
    monkeypatch.setattr(ray, 'get_mouse_wheel_move', lambda: -20)
    monkeypatch.setattr(ray, 'draw_rectangle', Mock())
    scroll = EditorScroll()
    scroll.finish(config.window_height + 80)
    assert scroll.begin(125) == 0
    mouse.x = 500
    assert scroll.begin(125) == 80 + config.small_padding
    scroll.finish(30)
    assert scroll.begin(125) == 0
