"""Karabiner-Elements key codes and the labels the app draws for them.

This module has no raylib dependency so layouts and config logic can use it
(and be tested) without a window.
"""

# Every "key_code" Karabiner-Elements accepts, taken from
# Karabiner-Elements.app/Contents/Resources/simple_modifications.json (v16.3.0).
KARABINER_KEY_CODES = frozenset({
    '0', '1', '2', '3', '4', '5', '6', '7', '8', '9', 'a', 'again', 'alternate_erase',
    'apple_display_brightness_decrement', 'apple_display_brightness_increment',
    'apple_top_case_display_brightness_decrement',
    'apple_top_case_display_brightness_increment', 'application', 'b', 'backslash', 'c',
    'cancel', 'caps_lock', 'clear', 'clear_or_again', 'close_bracket', 'comma', 'copy',
    'cr_sel_or_props', 'cut', 'd', 'dashboard', 'delete_forward', 'delete_or_backspace',
    'display_brightness_decrement', 'display_brightness_increment', 'down_arrow', 'e',
    'end', 'equal_sign', 'escape', 'ex_sel', 'execute', 'f', 'f1', 'f10', 'f11', 'f12',
    'f13', 'f14', 'f15', 'f16', 'f17', 'f18', 'f19', 'f2', 'f20', 'f21', 'f22', 'f23',
    'f24', 'f3', 'f4', 'f5', 'f6', 'f7', 'f8', 'f9', 'fastforward', 'find', 'fn', 'g',
    'grave_accent_and_tilde', 'h', 'help', 'home', 'hyphen', 'i',
    'illumination_decrement', 'illumination_increment', 'insert', 'international1',
    'international2', 'international3', 'international4', 'international5',
    'international6', 'international7', 'international8', 'international9', 'j',
    'japanese_eisuu', 'japanese_kana', 'japanese_pc_katakana', 'japanese_pc_nfer',
    'japanese_pc_xfer', 'k', 'keypad_0', 'keypad_1', 'keypad_2', 'keypad_3', 'keypad_4',
    'keypad_5', 'keypad_6', 'keypad_7', 'keypad_8', 'keypad_9', 'keypad_asterisk',
    'keypad_comma', 'keypad_enter', 'keypad_equal_sign', 'keypad_equal_sign_as400',
    'keypad_hyphen', 'keypad_num_lock', 'keypad_period', 'keypad_plus', 'keypad_slash',
    'l', 'lang1', 'lang2', 'lang3', 'lang4', 'lang5', 'lang6', 'lang7', 'lang8',
    'lang9', 'launchpad', 'left_alt', 'left_arrow', 'left_command', 'left_control',
    'left_gui', 'left_option', 'left_shift', 'locking_caps_lock', 'locking_num_lock',
    'locking_scroll_lock', 'm', 'menu', 'mission_control', 'mute', 'n',
    'non_us_backslash', 'non_us_pound', 'o', 'open_bracket', 'oper', 'out', 'p',
    'page_down', 'page_up', 'paste', 'pause', 'period', 'play_or_pause', 'power',
    'print_screen', 'prior', 'q', 'quote', 'r', 'return', 'return_or_enter', 'rewind',
    'right_alt', 'right_arrow', 'right_command', 'right_control', 'right_gui',
    'right_option', 'right_shift', 's', 'scroll_lock', 'select', 'semicolon',
    'separator', 'slash', 'spacebar', 'stop', 'sys_req_or_attention', 't', 'tab', 'u',
    'undo', 'up_arrow', 'v', 'vk_consumer_brightness_down', 'vk_consumer_brightness_up',
    'vk_consumer_illumination_down', 'vk_consumer_illumination_up', 'vk_consumer_next',
    'vk_consumer_play', 'vk_consumer_previous', 'vk_dashboard', 'vk_launchpad',
    'vk_mission_control', 'vk_none', 'volume_decrement', 'volume_down',
    'volume_increment', 'volume_up', 'w', 'x', 'y', 'z',
})

# Codes older versions of this app wrote that Karabiner does not accept.
LEGACY_KEY_CODE_FIXES = {
    'keypad_divide': 'keypad_slash',
    'keypad_multiply': 'keypad_asterisk',
    'keypad_subtract': 'keypad_hyphen',
    'keypad_add': 'keypad_plus',
    'keypad_decimal': 'keypad_period',
    'pause_break': 'pause',
    'delete': 'delete_forward',
    'num_lock': 'keypad_num_lock',
}


def canonical_key_code(code: str) -> str:
    """Return the Karabiner key code for a code this app may have stored."""
    return LEGACY_KEY_CODE_FIXES.get(code, code)


# Key cap labels. Codes not listed here are drawn as their code.
DISPLAY_LABELS = {
    'escape': 'esc',
    'grave_accent_and_tilde': '`',
    'hyphen': '-',
    'equal_sign': '=',
    'open_bracket': '[',
    'close_bracket': ']',
    'backslash': '\\',
    'non_us_backslash': '§',
    'semicolon': ';',
    'quote': "'",
    'comma': ',',
    'period': '.',
    'slash': '/',
    'delete_or_backspace': '⌫',
    'tab': '⇥',
    'caps_lock': '⇪',
    'return_or_enter': '↵',
    'left_shift': '⇧',
    'right_shift': '⇧',
    'spacebar': 'space',
    'left_command': '⌘',
    'right_command': '⌘',
    'command': '⌘',
    'left_option': '⌥',
    'right_option': '⌥',
    'left_alt': '⌥',
    'right_alt': '⌥',
    'left_control': '⌃',
    'right_control': '⌃',
    'control': '⌃',
    'fn': 'fn',
    'left_arrow': '←',
    'up_arrow': '↑',
    'down_arrow': '↓',
    'right_arrow': '→',
    'print_screen': 'print',
    'scroll_lock': 'slock',
    'pause': 'pause',
    'insert': 'ins',
    'home': '⇱',
    'end': '⇲',
    'page_up': '⇞',
    'page_down': '⇟',
    'delete_forward': '⌦',
    'keypad_num_lock': '⌧',
    'keypad_slash': '/',
    'keypad_asterisk': '*',
    'keypad_hyphen': '-',
    'keypad_plus': '+',
    'keypad_enter': '↵',
    'keypad_period': '.',
    'keypad_comma': ',',
    'keypad_equal_sign': '=',
    # Keys that can only be picked by name (src/logic/output_keys.py)
    'play_or_pause': 'play',
    'rewind': 'prev',
    'fastforward': 'next',
    'mute': 'mute',
    'volume_decrement': 'vol-',
    'volume_increment': 'vol+',
    'display_brightness_decrement': 'bri-',
    'display_brightness_increment': 'bri+',
    'illumination_decrement': 'kbl-',
    'illumination_increment': 'kbl+',
    'mission_control': 'mctl',
    'launchpad': 'lpad',
    'japanese_eisuu': 'eisu',
    'japanese_kana': 'kana',
    'international1': 'ro',
    'international3': 'yen',
    'application': 'menu',
    'vk_none': 'none',
}
for _digit in '0123456789':
    DISPLAY_LABELS['keypad_' + _digit] = _digit
for _letter in 'abcdefghijklmnopqrstuvwxyz':
    DISPLAY_LABELS[_letter] = _letter.upper()


def display_label(code: str) -> str:
    """Label to draw for a Karabiner key code (legacy codes included)."""
    code = canonical_key_code(code)
    return DISPLAY_LABELS.get(code, code)
