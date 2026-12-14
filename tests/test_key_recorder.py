import pyray as ray

from src.devices.key_recorder import KeyRecorder

A = ray.KeyboardKey.KEY_A
B = ray.KeyboardKey.KEY_B
SHIFT = ray.KeyboardKey.KEY_LEFT_SHIFT
CMD = ray.KeyboardKey.KEY_LEFT_SUPER
UNMAPPED = 0  # raylib's "no key"


def test_typing_a_then_b_gives_two_steps():
    recorder = KeyRecorder()
    assert recorder.poll([A], {A}) == [['a']]
    assert recorder.poll([], set()) == []
    assert recorder.poll([B], {B}) == [['b']]


def test_rolling_from_a_to_b_still_gives_two_steps():
    # b goes down before a comes up
    recorder = KeyRecorder()
    assert recorder.poll([A], {A}) == [['a']]
    assert recorder.poll([B], {A, B}) == [['b']]
    assert recorder.poll([], set()) == []


def test_two_keys_in_one_frame_are_two_steps_in_order():
    assert KeyRecorder().poll([B, A], {A, B}) == [['b'], ['a']]


def test_held_modifiers_go_with_each_key():
    recorder = KeyRecorder()
    assert recorder.poll([SHIFT], {SHIFT}) == []
    assert recorder.poll([A], {SHIFT, A}) == [['left_shift', 'a']]
    assert recorder.poll([B], {SHIFT, B}) == [['left_shift', 'b']]
    assert recorder.poll([], set()) == []  # shift was used, so no shift-only step


def test_modifiers_alone_are_a_step_when_let_go():
    recorder = KeyRecorder()
    assert recorder.poll([CMD], {CMD}) == []
    assert recorder.poll([SHIFT], {CMD, SHIFT}) == []
    assert recorder.poll([], {CMD}) == [['left_command', 'left_shift']]
    assert recorder.poll([], set()) == []
    assert recorder.poll([CMD], set()) == [['left_command']]  # tapped within a frame


def test_keys_held_from_before_recording_are_ignored():
    recorder = KeyRecorder()
    assert recorder.poll([A], {SHIFT, A}) == [['a']]
    assert recorder.poll([], set()) == []


def test_keys_without_a_karabiner_code_are_ignored():
    assert KeyRecorder().poll([UNMAPPED, A], {A}) == [['a']]


def test_reset_forgets_held_modifiers():
    recorder = KeyRecorder()
    recorder.poll([SHIFT], {SHIFT})
    recorder.reset()
    assert recorder.poll([], set()) == []
