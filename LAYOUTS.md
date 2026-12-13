# Keyboard layout files

A layout file describes the physical keys of a keyboard: which keys exist,
how wide they are and where they sit. Karabiner Keyboard draws the keyboard
from it. A layout holds no key settings, so it is safe to share.

Each keyboard you create in the app starts from a layout, and you can switch a
keyboard to another layout later from its ⚙ settings. Key settings are stored
by key code, so they are kept when you switch.

## Where layout files go

The app ships with two layouts:

| Layout | File |
|---|---|
| Mac (ANSI) | `resources/layouts/mac-ansi.yaml` |
| Mac (full size, keypad) | `resources/layouts/mac-full-keypad.yaml` |

Your own layouts go in `~/.config/karabiner_keyboard/layouts/`. The **Open
layouts folder** button on the New keyboard and settings screens creates that
folder and opens it in Finder. Layouts are read when the app starts, so
restart it after adding or editing a file.

- Files must end in `.yaml` or `.yml`.
- The file name (without the extension) is the layout's id. Keyboards refer to
  their layout by this id, so renaming a file breaks the link. A keyboard whose
  layout is missing is drawn with Mac (ANSI) and shows a warning.
- A file in your folder with the same name as a built-in one
  (`mac-ansi.yaml`) replaces the built-in layout.
- A file that fails to load is listed in red on the New keyboard screen with
  the reason, and in `~/.config/karabiner_keyboard/app.log`.

## Sharing a layout

Send the `.yaml` file. The other person drops it in their layouts folder
and restarts the app.

## Format

```yaml
---
name: My 60%                      # required, shown in the layout list
description: Compact board.       # optional
author: your-name                 # optional

rows:
  - [escape, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0, hyphen, equal_sign,
     {key: delete_or_backspace, w: 2}]
  - [{key: tab, w: 1.5}, q, w, e, r, t, y, u, i, o, p, open_bracket,
     close_bracket, {key: backslash, w: 1.5}]
  # A row can also be a mapping, to add vertical space above it:
  - space_above: 0.25
    keys: [a, s, d]
```

`rows` is a list of rows from top to bottom. Each row is a list of items from
left to right. Sizes are in key units: 1 is a normal letter key.

| Item | Meaning |
|---|---|
| `a`, `left_shift`, `1` | One 1×1 key with that Karabiner key code. |
| `{key: spacebar, w: 6.25}` | A key with a width (`w`) and/or height (`h`). |
| `{key: keypad_num_lock, label: '⌧'}` | A key with custom text instead of the default label. |
| `null` | Empty space one key wide. |
| `{gap: 0.25}` | Empty space of any width. |
| `{stack: [up_arrow, down_arrow]}` | Keys stacked vertically in one slot, splitting the row height. `null` leaves a part empty. A stack can set `w`; its keys cannot. |

A key taller than 1 (`h: 2`, like a keypad Enter) hangs down into the next
row, so leave a `{gap: ...}` or `null` in that row where it sits.

### Key codes

Keys use Karabiner-Elements key codes, the `key_code` names that appear in
`karabiner.json` (for example `left_command`, `grave_accent_and_tilde`,
`keypad_1`, `f13`). The full list the app accepts is
`KARABINER_KEY_CODES` in `src/logic/key_codes.py`. An unknown code is an error
that names the row and item, and suggests the right name for some common
mistakes (`keypad_divide` → `keypad_slash`).

Unquoted digits are fine: `1` means the `1` key.

The built-in files in `resources/layouts/` are complete examples, including
a full-size board with a navigation cluster and a keypad.
