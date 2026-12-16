from types import SimpleNamespace
from unittest.mock import Mock

import pyray as ray
import pytest

import src.panels.global_vars as g
from src.components import tooltip
from src.components.slider import Slider
from src.config import config
from src.logic.layer_guidance import has_return_path
from src.logic.yaml_config import YAML_Config
from src.panels.click_handler import ClickHandler, handle_clicks
from src.views.key_view import key_tip
from src.views.section_types.layer_section_view import LayerSectionView


def test_return_via_another_layer_or_chord() -> None:
    layers = {
        0: {},
        1: {'a': {'type': 'layer|TO', 'data': '2'}},
        2: {'j,k': {'type': 'layer|TO', 'data': '0|escape'}},
    }
    assert has_return_path(layers, 0, '1:a')
    assert has_return_path(layers, 1, '0:a')
    assert has_return_path(layers, 2, '0:a')
    assert not has_return_path(layers, 3, '0:a')  # New Layer
    # Replacing the only exit with TO 1 would create a cycle.
    assert not has_return_path(layers, 1, '2:j,k')


def test_no_reliable_exit() -> None:
    layers = {1: {
        'a': {'type': 'layer|TO', 'data': 1},
        'b': {'type': 'layer|MO', 'data': 0},
        'c': {'type': 'layer|LT', 'data': '0|escape'},
        'd': {'type': 'layer|TO', 'data': 'invalid'},
        'e': {'type': 'layer|TO', 'data': 0, 'if': 'work'},
        'f': {'type': 'layer|TO', 'data': 0, 'app': ['com.apple.Terminal']},
    }}
    assert not has_return_path(layers, 1, '0:a')


def test_layer_tips_distinguish_original_and_custom_taps() -> None:
    for mode in ('layer|LT', 'layer|TO'):
        assert 'original key' in key_tip(mode, 1, False, False, source=0)
        assert 'original key' not in key_tip(mode, '1|escape', False, False, source=0)
    assert 'next key' in key_tip('layer|LT', '1|left_shift', False, False, source=0)
    delayed = key_tip('layer|LT', 1, False, False, source=0, hold_delay=200)
    assert '200 ms' in delayed and 'original key' in delayed
    assert "layer's MO and LT keys" in delayed
    assert 'higher' in key_tip('layer|MO', 0, False, False, source=1)
    assert 'purple = Command' in key_tip('single', 'left_command + j', False, False, 0)
    tip = key_tip('layer|MO', 3, True, True, source=0)
    assert 'Layer 3' in tip and 'chord' in tip and 'condition' in tip


@pytest.fixture
def drawing(monkeypatch: pytest.MonkeyPatch) -> Mock:
    draw = Mock()
    monkeypatch.setattr(ray, 'draw_rectangle', draw.box)
    monkeypatch.setattr(ray, 'draw_text', draw.text)
    monkeypatch.setattr(ray, 'measure_text', lambda text, size: len(text) * 7)
    monkeypatch.setattr(ray, 'get_mouse_position', lambda: SimpleNamespace(x=319, y=5))
    monkeypatch.setattr(config, 'window_width', 320)
    return draw


def test_tooltip_stays_clear_and_expires(
    drawing: Mock, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ray, 'get_time', lambda: 0.0)
    tooltip.begin_frame()
    tooltip.hover('old')
    tooltip.hover('current', bounds=(0, 80))
    tooltip.draw_tooltip()
    drawing.box.assert_not_called()
    monkeypatch.setattr(ray, 'get_time', lambda: 0.5)
    tooltip.begin_frame()
    tooltip.hover('current', bounds=(0, 80))
    tooltip.draw_tooltip()
    x, y, width, _, _ = drawing.box.call_args.args
    assert y > 80 and x + width <= config.window_width
    assert drawing.text.call_args.args[0] == 'current'
    tooltip.begin_frame()
    tooltip.draw_tooltip()
    drawing.box.assert_called_once()


def test_hold_slider_drag_requires_an_unblocked_click(
    drawing: Mock, monkeypatch: pytest.MonkeyPatch,
) -> None:
    mouse = SimpleNamespace(x=120, y=10)
    monkeypatch.setattr(ray, 'get_mouse_position', lambda: mouse)
    monkeypatch.setattr(ray, 'draw_circle', drawing.circle)
    monkeypatch.setattr(ray, 'is_mouse_button_pressed', lambda button: True)
    monkeypatch.setattr(ray, 'is_mouse_button_down', lambda button: True)
    monkeypatch.setattr(ClickHandler, 'stack', [])
    slider = Slider(500, 10)
    slider.draw(0, 0, 240, 24)
    ClickHandler.block_underlay()
    handle_clicks()
    slider.draw(0, 0, 240, 24)
    assert slider.value == 0
    handle_clicks()
    assert slider.value == 250
    mouse.x = 400
    slider.draw(0, 0, 240, 24)
    assert slider.value == 500
    mouse.x = -10
    slider.draw(0, 0, 240, 24)
    assert slider.value == 0
    monkeypatch.setattr(ray, 'is_mouse_button_down', lambda button: False)
    slider.draw(0, 0, 240, 24)
    mouse.x = 300
    slider.draw(0, 0, 240, 24)
    assert slider.value == 0


def test_new_layer_warning_and_wrapping(
    drawing: Mock, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(g, 'panel_registry', [])
    YAML_Config().data['layers'] = {n: {} for n in range(15)}
    editor = LayerSectionView(['0:a'], lambda: None)
    editor.click_layer_callback(15)
    editor.click_layer_type_callback('TO')
    bottom = editor.draw_section(10, 40)
    labels = {call.args[0]: call.args[2] for call in drawing.text.call_args_list}
    assert labels['New Layer'] > labels['Default']
    assert 'Warning:' in ' '.join(labels) and 'Layer 15' in ' '.join(labels)
    assert editor.can_submit() and 15 not in YAML_Config().layers()
    for call in drawing.box.call_args_list:
        x, y, width, height, _ = call.args
        assert x + width <= config.window_width
        assert y + height <= bottom
    editor.click_layer_type_callback('MO')
    assert editor.draw_section(10, 40) < bottom


def test_chord_outlines_are_bright_and_distinct():
    from src.views.key_view import CHORD_COLORS, simultaneous_color
    colors = [simultaneous_color(i) for i in range(len(CHORD_COLORS))]
    assert len(set(colors)) == len(colors)
    for red, green, blue, _ in colors:
        # Saturated: one channel near full, one near empty. Never grey.
        assert max(red, green, blue) >= 230
        assert max(red, green, blue) - min(red, green, blue) >= 150
