"""Keys a binding can send, for the "Pick a key…" search in the Keybind tab.

Most keys are recorded by typing them. These are for keys the keyboard
doesn't have or macOS doesn't pass to the app (volume, brightness, F13-F20
on a laptop, Japanese input keys). No raylib, so it can be tested without a
window.
"""
from src.logic.key_codes import canonical_key_code, display_label
from src.logic.key_mappings import rl_to_kb_key_map

# Shown when the search is empty. Only key_codes Karabiner can send:
# Karabiner-Elements' simple_modifications.json (v16.3.0) marks f21-f24,
# lang3-lang9, most international keys and the PC editing keys (copy, paste,
# find...) as input-only ("not_to").
GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ('Function', tuple(f'f{n}' for n in range(13, 21))),
    ('Media', ('play_or_pause', 'rewind', 'fastforward', 'mute',
               'volume_decrement', 'volume_increment')),
    ('Display', ('display_brightness_decrement', 'display_brightness_increment',
                 'illumination_decrement', 'illumination_increment',
                 'mission_control', 'launchpad')),
    ('Language', ('japanese_eisuu', 'japanese_kana', 'lang1', 'lang2',
                  'international1', 'international3')),
    ('Other', ('fn', 'application', 'help', 'power', 'keypad_comma', 'vk_none')),
)

# Names in the picker. Other keys use their key cap label or code.
NAMES = {
    'play_or_pause': 'Play/Pause',
    # Karabiner calls fastforward "next" and rewind "previous"
    # (vk_consumer_next / vk_consumer_previous in simple_modifications.json).
    'rewind': 'Previous Track',
    'fastforward': 'Next Track',
    'mute': 'Mute',
    'volume_decrement': 'Volume Down',
    'volume_increment': 'Volume Up',
    'display_brightness_decrement': 'Brightness Down',
    'display_brightness_increment': 'Brightness Up',
    'illumination_decrement': 'Key Light Down',
    'illumination_increment': 'Key Light Up',
    'mission_control': 'Mission Control',
    'launchpad': 'Launchpad',
    'japanese_eisuu': 'Eisu',
    'japanese_kana': 'Kana',
    'lang1': 'Lang1',
    'lang2': 'Lang2',
    'international1': 'Ro',
    'international3': 'Yen',
    'fn': 'Fn',
    'application': 'PC Menu',
    'help': 'Help',
    'power': 'Power',
    'keypad_comma': 'Keypad ,',
    'vk_none': 'Nothing',
    'spacebar': 'Space',
    'escape': 'Escape',
    'return_or_enter': 'Return',
    'delete_or_backspace': 'Delete',
    'delete_forward': 'Forward Delete',
    'caps_lock': 'Caps Lock',
    'tab': 'Tab',
}

# Extra words a search matches, besides the name, code and group.
KEYWORDS = {
    'japanese_eisuu': 'english alphanumeric 英数',
    'japanese_kana': 'japanese かな',
    'lang1': 'korean hangul kana',
    'lang2': 'korean hanja eisu',
    'international1': 'japanese underscore',
    'international3': 'japanese',
    'vk_none': 'none disable off',
    'fn': 'globe function',
    'application': 'context menu windows',
    'help': 'insert',
    'fastforward': 'skip forward',
    'rewind': 'skip back',
    'illumination_decrement': 'keyboard backlight',
    'illumination_increment': 'keyboard backlight',
    'display_brightness_decrement': 'screen',
    'display_brightness_increment': 'screen',
    'mute': 'sound audio',
    'volume_decrement': 'sound audio quieter',
    'volume_increment': 'sound audio louder',
}

# Keys that can be typed, plus every key in GROUPS.
ALL_KEYS: tuple[str, ...] = tuple(dict.fromkeys(
    [code for _, codes in GROUPS for code in codes]
    + sorted({canonical_key_code(code) for code in rl_to_kb_key_map.values()})
))
_GROUP_OF = {code: group for group, codes in GROUPS for code in codes}


def key_name(code: str) -> str:
    """The name of a key in the picker."""
    if code in NAMES:
        return NAMES[code]
    if code.startswith('f') and code[1:].isdigit():
        return code.upper()
    label = display_label(code)
    if len(label) == 1 and label.isascii() and not code.startswith('keypad_'):
        return label  # letters, digits and symbols: 'A', ';'
    return code.replace('_', ' ').title()  # 'Page Up', 'Keypad 1'


def search(query: str, limit: int = 30) -> list[str]:
    """Key codes whose name, code, group or keywords contain every word of
    the query, best first: exact names, then names that start with it."""
    words = query.lower().split()
    if not words:
        return []
    matches = []
    for code in ALL_KEYS:
        name = key_name(code).lower()
        text = ' '.join((name, code.replace('_', ' '), code, _GROUP_OF.get(code, '').lower(),
                         KEYWORDS.get(code, '')))
        if all(word in text for word in words):
            joined = ' '.join(words)
            rank = 0 if name == joined else 1 if name.startswith(joined) else 2
            matches.append((rank, code))
    # sorted() is stable, so equal ranks keep ALL_KEYS order.
    return [code for _, code in sorted(matches, key=lambda match: match[0])][:limit]
