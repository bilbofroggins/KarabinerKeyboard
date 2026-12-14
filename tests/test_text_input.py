import pyray as ray
import pytest

from src.components.text_input import TextInput
from src.logic.text_editing import (
    clean_text,
    delete_between,
    index_at,
    scroll_to_show,
    word_left,
    word_right,
)

Key = ray.KeyboardKey


# --- pasting and typing --------------------------------------------------

def test_shell_box_keeps_pasted_line_breaks():
    assert clean_text('cd ~/proj\nmake', allow_line_breaks=True) == 'cd ~/proj\nmake'


def test_windows_and_old_mac_line_endings_become_line_breaks():
    assert clean_text('a\r\nb\rc', allow_line_breaks=True) == 'a\nb\nc'


def test_name_box_turns_line_breaks_and_tabs_into_spaces():
    assert clean_text('My\nkeyboard\there', allow_line_breaks=False) == 'My keyboard here'


def test_every_printable_character_is_kept():
    text = 'say "café" “hi” → €5 ✓ 日本 🎵'
    assert clean_text(text, allow_line_breaks=False) == text


def test_other_control_characters_are_dropped():
    assert clean_text('a\x00b\x1bc\x7fd\x85e', allow_line_breaks=True) == 'abcde'


# --- word movement -------------------------------------------------------

@pytest.mark.parametrize('cursor, expected', [
    (len('cd ~/my_proj && make'), len('cd ~/my_proj && ')),  # from the end
    (len('cd ~/my_proj && '), len('cd ~/')),                  # skips "&& " and the word
    (len('cd ~/my_'), len('cd ~/')),                          # from inside a word
    (2, 0),
    (0, 0),
])
def test_word_left(cursor, expected):
    assert word_left('cd ~/my_proj && make', cursor) == expected


@pytest.mark.parametrize('cursor, expected', [
    (0, 2),
    (2, len('cd ~/my_proj')),
    (len('cd ~/my_proj'), len('cd ~/my_proj && make')),
    (len('cd ~/my_proj && make'), len('cd ~/my_proj && make')),
])
def test_word_right(cursor, expected):
    assert word_right('cd ~/my_proj && make', cursor) == expected


def test_a_line_break_separates_words():
    assert word_left('cd ~/proj\nmake', len('cd ~/proj\n')) == len('cd ~/')


def test_delete_between_puts_the_cursor_in_the_gap():
    assert delete_between('hello world', 11, 6) == ('hello ', 6)


# --- clicking and scrolling ----------------------------------------------

def test_click_goes_to_the_nearest_gap():
    offsets = [0, 10, 20, 30]
    assert index_at(offsets, -5) == 0
    assert index_at(offsets, 4) == 0
    assert index_at(offsets, 6) == 1
    assert index_at(offsets, 29) == 3
    assert index_at(offsets, 500) == 3


def test_short_text_is_never_scrolled():
    assert scroll_to_show(0, 50, 100, 300) == 0


def test_scrolls_just_enough_to_follow_the_cursor_right():
    assert scroll_to_show(0, 350, 400, 300) == 50


def test_moving_left_inside_the_view_does_not_scroll():
    assert scroll_to_show(50, 200, 400, 300) == 50


def test_scrolls_back_when_the_cursor_leaves_on_the_left():
    assert scroll_to_show(50, 20, 400, 300) == 20


def test_no_empty_gap_on_the_right_after_deleting():
    assert scroll_to_show(200, 300, 320, 300) == 20


# --- keys, with raylib's input functions replaced -------------------------

@pytest.fixture
def keys(monkeypatch):
    """Simulate one frame: keys pressed, keys held, typed text, clipboard."""
    state = {'pressed': set(), 'down': set(), 'typed': [], 'clipboard': ''}

    def get_char_pressed():
        return ord(state['typed'].pop(0)) if state['typed'] else 0

    monkeypatch.setattr(ray, 'is_key_pressed', lambda k: k in state['pressed'])
    monkeypatch.setattr(ray, 'is_key_pressed_repeat', lambda k: False)
    monkeypatch.setattr(ray, 'is_key_down', lambda k: k in state['down'] | state['pressed'])
    monkeypatch.setattr(ray, 'get_char_pressed', get_char_pressed)
    monkeypatch.setattr(ray, 'get_clipboard_text', lambda: state['clipboard'])
    monkeypatch.setattr(ray, 'set_clipboard_text', lambda t: state.update(clipboard=t))

    def frame(box, *pressed, held=(), typed='', clipboard=None):
        state.update(pressed=set(pressed), down=set(held), typed=list(typed))
        if clipboard is not None:
            state['clipboard'] = clipboard
        box.handle_input()
        return state
    return frame


def box_with(text, cursor=None, allow_line_breaks=False):
    box = TextInput(allow_line_breaks=allow_line_breaks)
    box.set_text(text)
    if cursor is not None:
        box.cursor_position = cursor
    return box


def test_typing_accented_and_other_characters(keys):
    box = box_with('say ""', cursor=5)
    keys(box, typed='café “x”')
    assert box.text == 'say "café “x”"'


def test_paste_into_shell_box_keeps_line_breaks(keys):
    box = box_with('', allow_line_breaks=True)
    keys(box, Key.KEY_V, held=[Key.KEY_LEFT_SUPER], clipboard='cd ~/proj\nmake\n')
    assert box.text == 'cd ~/proj\nmake\n'
    assert box.cursor_position == len(box.text)


def test_paste_into_name_box_uses_spaces(keys):
    box = box_with('')
    keys(box, Key.KEY_V, held=[Key.KEY_LEFT_SUPER], clipboard='Work\nlaptop')
    assert box.text == 'Work laptop'


def test_option_backspace_deletes_a_word(keys):
    box = box_with('open -a Safari')
    keys(box, Key.KEY_BACKSPACE, held=[Key.KEY_LEFT_ALT])
    assert (box.text, box.cursor_position) == ('open -a ', len('open -a '))


def test_command_backspace_deletes_to_the_start(keys):
    box = box_with('open -a Safari', cursor=len('open -a '))
    keys(box, Key.KEY_BACKSPACE, held=[Key.KEY_RIGHT_SUPER])
    assert (box.text, box.cursor_position) == ('Safari', 0)


def test_backspace_at_the_start_does_nothing(keys):
    box = box_with('abc', cursor=0)
    keys(box, Key.KEY_BACKSPACE)
    assert (box.text, box.cursor_position) == ('abc', 0)


def test_delete_removes_the_character_after_the_cursor(keys):
    box = box_with('abc', cursor=1)
    keys(box, Key.KEY_DELETE)
    assert (box.text, box.cursor_position) == ('ac', 1)


def test_command_arrows_jump_to_the_ends(keys):
    box = box_with('open -a Safari', cursor=5)
    keys(box, Key.KEY_LEFT, held=[Key.KEY_LEFT_SUPER])
    assert box.cursor_position == 0
    keys(box, Key.KEY_RIGHT, held=[Key.KEY_LEFT_SUPER])
    assert box.cursor_position == len('open -a Safari')


def test_option_arrows_move_by_word(keys):
    box = box_with('open -a Safari')
    keys(box, Key.KEY_LEFT, held=[Key.KEY_LEFT_ALT])
    assert box.cursor_position == len('open -a ')
    keys(box, Key.KEY_RIGHT, held=[Key.KEY_LEFT_ALT])
    assert box.cursor_position == len('open -a Safari')


def test_held_backspace_repeats(keys, monkeypatch):
    box = box_with('abc')
    monkeypatch.setattr(ray, 'is_key_pressed_repeat', lambda k: k == Key.KEY_BACKSPACE)
    keys(box)
    keys(box)
    assert box.text == 'a'


def test_copy_copies_everything(keys):
    box = box_with('cd ~/proj\nmake', allow_line_breaks=True)
    state = keys(box, Key.KEY_C, held=[Key.KEY_LEFT_SUPER])
    assert state['clipboard'] == 'cd ~/proj\nmake'
