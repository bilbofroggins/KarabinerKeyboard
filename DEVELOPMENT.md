# Development Best Practices

This document describes how code is written in the KarabinerKeyboard project. Follow these conventions when adding or modifying code.

## Project Layout

```
src/
├── main.py                  # Entry point, logging setup, bootstrap
├── config.py                # Central config class (colors, sizes, paths)
├── window.py                # MyApp: raylib window init and game loop
├── analytics.py             # Usage statistics (see "Usage Statistics")
├── app_identity.py          # App, bundle and team IDs, repo, release zip names
├── components/              # Reusable drawing primitives (DrawingHelper, TextInput)
├── devices/                 # Input controllers (keyboard, mouse)
├── logic/                   # Core business logic (YAML config, Karabiner merge, events)
├── panels/                  # Top-level UI shells (ListPanel, ContentPanel, BaseView)
├── views/                   # Feature views (KeyboardView, EditView, HelpView, etc.)
│   └── section_types/       # Per-mapping-type editors (keybind, layer, one-shot, shell, conditional)
└── versions/                # Version string, update checking, update UI
karabinerkeyboard/           # Packaging (PyInstaller builder, notarization, publish)
resources/                   # Fonts, images, built-in keyboard layouts (layouts/)
telemetry/                   # Cloudflare Worker that receives usage statistics
```

**Guiding principle:** Logic lives in `src/logic/`, presentation lives in `src/views/` and `src/panels/`, reusable drawing primitives live in `src/components/`, and input handling lives in `src/devices/`.

## Naming Conventions

| Element         | Convention        | Examples                                          |
|-----------------|-------------------|---------------------------------------------------|
| Classes         | `PascalCase`      | `KeyboardView`, `EditView`, `GlobalState`         |
| Functions       | `snake_case`      | `draw_keyboard`, `load_yaml`, `handle_clicks`     |
| Variables       | `snake_case`      | `current_key`, `shown_keyboard_id`, `panel_registry`  |
| Module files    | `snake_case.py`   | `keyboard_view.py`, `global_state.py`             |
| Constants       | `UPPER_SNAKE`     | `KARABINER_CONFIG_PATH`, `RULE_DESCRIPTION`       |
| Config class    | lowercase `config`| Accessed as `config.window_width`                 |

## Imports

Use **absolute imports** from the project root. Group imports in this order with blank lines between groups:

1. Standard library
2. Third-party (`pyray`, `yaml`, `requests`)
3. Local (`src.*`)

```python
import os

import pyray as ray

from src.config import config
from src.logic.global_state import GlobalState
from src.panels.base_panel import BaseView
import src.panels.global_vars as g
```

Never import a module by its bare name (`from config import config`). That
works only when `src/` happens to be on the path, and it loads the module a
second time with its own copy of its state; the built app used to contain
both `config` and `src.config` this way.

`pyray` is always imported as `ray`. The global vars module is always imported as `import src.panels.global_vars as g` (namespace import, not `from` import) so that mutations to module-level lists/dicts are shared.

## Singletons

Singletons use the `__new__` pattern. Instance state is initialized inside the `__new__` method on first creation, not in `__init__`:

```python
class GlobalState:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.input_focus = 'keyboard'
            cls._instance.frame = 0
        return cls._instance
```

Singletons are instantiated with a bare call: `GlobalState()`, `YAML_Config()`, `EventBus()`. This returns the existing instance after the first call. They have no `get_instance()` accessor.

Other shared objects are plain module-level instances (`settings` in `src/logic/settings.py`, `notices` in `src/logic/notices.py`) or come from `keyboard_manager()` (`src/logic/keyboards.py`), which creates the `KeyboardManager` on first use.

Current singletons: `GlobalState`, `YAML_Config`, `EventBus`, `BundleIds`.

## UI Lifecycle (BaseView)

Panels and most views inherit from `BaseView`. The constructor auto-registers the instance in the global `panel_registry`, so every registered view is updated and drawn each frame. Small pieces that their parent draws itself (`KeyView`, `LayoutPicker`, `NoticeView`, `StatisticsNoticeView`, `UpdateView`) don't inherit from it and aren't registered:

```python
class BaseView:
    def __init__(self):
        g.panel_registry.append(self)

    def update(self):
        pass

    def draw(self):
        pass
```

The game loop in `MyApp.run()` calls `update()` then `draw()` on every registered panel each frame. Override these methods to hook into the loop.

**Registration rule:** Call `super().__init__()` to auto-register. If a view is composed inside another (e.g., `EditView` owns section views), both parent and children register independently and each gets `update()`/`draw()` calls. Composed views that only draw on demand (via explicit `draw_*` calls from their parent) can leave `draw()` as a no-op.

## Shared Mutable State via Lists

To share a value that changes between composed views, wrap it in a single-element list:

```python
self.layer = [0]
self.current_key = [None]
self.keyboard_view = KeyboardView(self.layer, self.current_key)
self.edit_view = EditView(self.current_key)
```

Views mutate `self.layer[0]` or `self.current_key[0]` so that all holders of the same list see the change. This avoids needing explicit parent-child callbacks for simple shared values.

## Event Bus

The `EventBus` singleton provides simple pub-sub for cross-view communication:

```python
# Register (typically in __init__)
EventBus().register('key_click', self)

# Notify all listeners
EventBus().notify('key_click')
```

Listeners must implement a `notify()` method. Event types are plain strings. Use for events that multiple views need to react to (e.g., the selected key changing).

## Message Broadcasting

For lightweight messages that any panel can optionally handle, use `base_message`:

```python
self.base_message("some_message")
```

Any panel with a `message_consumer(message)` method will receive the call. This uses duck typing via `hasattr`/`getattr` checks.

## Click Handling

Clicks are **deferred** via `ClickHandler`. During `draw()`, interactive elements push callbacks onto a stack:

```python
ClickHandler.append(callback, args)
```

After all drawing completes, `handle_clicks()` pops one callback and fires it if a left-click occurred, then clears the stack. This means:

- The last-drawn interactive element under the mouse wins (LIFO stack).
- Only one click action fires per frame.
- Draw order determines click priority. A banner under the mouse clears
  pending clicks before registering its own links. Confirmation dialogs do
  this for the entire window. Text fields defer click-to-focus too.

## Drawing Helper

`DrawingHelper` is a collection of `@staticmethod` methods for common drawing operations: hit-testing, clickable links, buttons, Unicode text rendering, color manipulation. Use it instead of inlining `pyray` draw calls for interactive elements:

```python
DrawingHelper.clickable_link("Clear Key", row, col, config.font_size, ray.MAROON, self.clear_key, [])
DrawingHelper.button("Confirm", False, row, col, config.font_size, self.submit, [],
                     enabled=bool(self.state))  # greyed out and not clickable when False
```

An editor tab greys out its Confirm until something is entered, so Confirm
never saves an empty binding. "Clear Key" is the way to remove one.

For custom hover/click behavior, use `DrawingHelper.generic_clickable()` with separate draw/hover/click callbacks.

## Picking Keys That Can't Be Typed

The Keybind tab records what the user types (`KeyRecorder`), so it can only
record keys raylib reports (`rl_to_kb_key_map`). **Pick a key…**
(`KeyPicker`, `src/components/key_picker.py`) adds any key from
`src/logic/output_keys.py`: the typeable keys plus groups of keys Karabiner
can send but a Mac keyboard may lack or macOS keeps from the app (media,
brightness, F13–F20, Japanese input keys, `fn`, `vk_none`). Only codes
Karabiner can send go in the groups: `simple_modifications.json` in
Karabiner-Elements marks f21–f24, lang3–9 and the PC editing keys (copy,
paste, ...) `not_to`. Recording is paused while the picker is open, and
modifiers held while clicking are added to the step (`held_modifiers()`).
Give each new key a short `DISPLAY_LABELS` entry so it fits on a key cap.

## Text Boxes

`TextInput` (`src/components/text_input.py`) is the one-line text box used
for shell commands, variable names and keyboard names.

- The editing steps (word movement, deleting, which characters are allowed,
  clicking, scrolling) are plain functions in `src/logic/text_editing.py`,
  tested in `tests/test_text_input.py` without a window.
- `TextInput(allow_line_breaks=True)` (shell commands) keeps pasted line
  breaks and tabs, drawn as a grey `↵` and `⇥`. Other boxes turn them
  into spaces.
- Text is drawn with DejaVu Sans through `TextFont`
  (`src/components/text_font.py`), not raylib's built-in font, which only
  has codepoints 32-255. A raylib font holds a fixed set of glyphs, so
  `TextFont` reloads it when a box gets a character it hasn't loaded yet.
  The old font is unloaded a frame later, because draw calls earlier in the
  frame may still use its texture.
- A character DejaVu has no glyph for loads with no image and no advance,
  so it would be invisible and zero width. Boxes show it as a grey `□`.

## Input Controllers

`KeyboardController` and `MouseController` use **class-level state** with `@classmethod`/`@staticmethod` methods. They are not instantiated:

```python
KeyboardController.update()        # called once per frame
KeyboardController.listen_to_keys() # keys pressed together, once one is let go
KeyboardController.record(recorder) # binding steps typed this frame
MouseController.set_hand_mouse(True)
MouseController.draw()              # resets cursor each frame
```

The two ways of reading keys differ on purpose:

- `listen_to_keys()` picks which key to edit. Keys held together are one
  answer, so pressing `j` and `k` together selects the chord `j,k`.
- `record()` records what a key sends, using a `KeyRecorder`
  (`src/devices/key_recorder.py`). Each non-modifier key is its own step, with
  the modifiers held when it went down, so typing `a` then `b` gives two steps
  even when `b` goes down before `a` comes up. Modifiers pressed and let go on
  their own are a step too (`left_command`). A step therefore has at most one
  non-modifier key, which is all a Karabiner `to` event can send.

## Editing a Keyboard

`YAML_Config` (`src/logic/yaml_config.py`) holds the open keyboard and saves
it after every change.

- `save()` keeps the `app` list and normally keeps `if`. A Toggle replaces
  Get, so saving `conditional` removes `if` and `set_if_variable()` won't add
  one to a toggle. Merging rejects a hand-written combination of the two.
  Saving a layer key whose
  layer doesn't exist yet creates that layer, so a "New Layer" picked in the
  Layer tab appears only once the key is confirmed.
- `layer|LT` accepts `release_order: true`. Absent or false means immediate
  activation. `uses_release_order()` also reads legacy `hold_delay` (1–500 ms
  means on, zero means off). Confirming the key replaces the old field;
  turning the option off or saving another type removes it. Merely loading
  or merging a keyboard doesn't rewrite that setting.
- For release order, `_release_order` turns on the higher layer and arms a
  per-LT variable. The first typing key sets it to that key's name. Releasing
  LT first sends its tap followed by the source key. Releasing the typing key
  first sends just the target key. A third press commits the target key
  before Karabiner processes the new press (`to_if_other_key_pressed`, 16.0+).
  Each path clears the variable, so the other release cannot send it again.
  The layer stays on until LT goes up. A lone tap keeps the same one-day
  timeout as one-shot keys; no timer decides between a roll and the layer.
  See `tests/test_release_order.py` for traces of the generated events.
- `delete_layer()` also deletes every key that switches to that layer
  (`keys_going_to()`). Such a key would turn on a layer variable that nothing
  turns off, and every key on the layers below only works while it is off. The
  layer tab asks "Delete? Yes No" first. That confirmation belongs to the
  keyboard and layer together, not just the layer number.
- `_finish_edit()` records the entire layers map as one undo step, clears
  lookup caches and saves. `restore()` uses the same persistence path without
  recording an extra edit. `EditHistory` stores snapshots per keyboard path
  until exit. Reset records the opening snapshot as a new edit. Deleting a
  keyboard or reloading different layers drops that path's old history.
- `ContentPanel` consumes history shortcuts only in the source key picker.
  The editor compares each tab's `draft()` with its value on open. A merge
  with changes prompts for confirmation or discard, even for a hidden tab.
  The editor stays attached to the original key across layer tab switches.
- `EditorScroll` moves drawing and hit testing together. Section renderers
  return their bottom row. `ListScroll` pages whole keyboard or layout rows;
  never register callbacks for offscreen rows.

## Configuration

`config` is a plain class with class-level attributes (no instances). Access directly:

```python
from src.config import config

x = config.window_width
color = config.button_color  # RGBA tuples: (r, g, b, a)
```

Colors are stored as RGBA tuples instead of `pyray.Color` to avoid importing `pyray` at module load time. The `config` class holds UI constants (sizes, padding, colors) and file paths.

Choices the user makes for the whole app go in `~/.config/karabiner_keyboard/settings.yaml`, through `settings.get(key, default)` and `settings.update(**changes)` (`src/logic/settings.py`). `update` keeps keys it doesn't know, writes with `write_yaml`, and returns False after showing why if it can't save. Read paths from `config` at call time, not import time, so the test fixture's temporary `app_config_dir` applies.

## Usage Statistics

`src/analytics.py` sends `app_launch` (`main.py`), `update_started` and `update_completed` (`src/versions/updater.py`) to `config.telemetry_url` on a background thread. Its docstring lists exactly what is sent. `off_reason()` decides; nothing is sent when it returns a reason:

- `"running from source"`: `sys.frozen` isn't set, so `task run` and the tests never send. `task run:stats` sets `KARABINER_KEYBOARD_STATS_PREVIEW=1`, which skips this check and makes `_send_telemetry` write each event to `app.log` instead of posting it. Use it to try the banner and the Help switch; it reads and writes the real `settings.yaml`, so once the banner is closed, delete `telemetry_notice_seen` (or the file) to see it again.
- `"DO_NOT_TRACK is set"`: any value but empty or `0`.
- `"turned off"`: `telemetry: false` in `settings.yaml`, from the banner or Help. Turning it off also deletes `.analytics_id`.
- `"settings.yaml can't be read"`: fail closed rather than override a choice we can't read.

While it's on, `StatisticsNoticeView` (`src/views/notice_view.py`) shows a banner until it's closed (`telemetry_notice_seen: true`). `tests/conftest.py` replaces `analytics._post` with a test failure, so a test can't send anything; `tests/test_analytics.py` pretends to be the built app and records what would be sent. Keep the README's "Usage statistics" section in step with what is sent.

### The Worker that receives them

`config.telemetry_url` is a Cloudflare Worker, `https://karabinerkeyboard-telemetry.pjcfifa.workers.dev/`, built from `telemetry/` (JavaScript, no runtime dependencies; `wrangler` is a pinned dev dependency there). It stores each event in a D1 (SQLite) database, `karabinerkeyboard-telemetry`, and a daily cron trigger deletes events older than 13 months (`RETENTION` in `telemetry/src/index.js`).

- `telemetry/src/event.js` accepts exactly the five fields `analytics.py` sends, each matching a pattern; anything else gets a 400 and isn't stored. The URL is public, so this is what keeps junk out. `tests/test_analytics.py` checks the app's payload against those patterns.
- Releases keep posting to this URL and keep sending the payload they shipped with. To add or change a field: add a migration in `telemetry/migrations/`, make the Worker accept both the old and new payloads, deploy it, then change `analytics.py`. Don't rename the Worker or the account's workers.dev subdomain (`pjcfifa`): either changes the URL.
- Workers Logs are off (`observability` in `telemetry/wrangler.jsonc`), so Cloudflare keeps no per-request log, and the Worker never reads the IP address or any header except `Content-Length` (to reject large posts early).

Tasks, from the repo root:

```bash
task telemetry:test      # node --test: the Worker on node:sqlite with the real migration
task telemetry:dev       # run it locally on a local database (see task --summary telemetry:dev)
task telemetry:deploy    # test, apply migrations, deploy
task telemetry:stats     # installs per week, versions, architecture, macOS, updates
task telemetry:sql -- "SELECT * FROM events ORDER BY id DESC LIMIT 20"
```

The tasks that reach Cloudflare run through `keyshroud run --only CLOUDFLARE_API_TOKEN`. That token (keyshroud item "Cloudflare API token (KarabinerKeyboard telemetry)") has only Workers Scripts: Edit, D1: Edit and Account Settings: Read on the one account. To make a new one, use the template link in `telemetry/README.md`. You can also query the database from its D1 page in the Cloudflare dashboard.

## File I/O

**YAML** (keyboards, `state.yaml`, `settings.yaml`, layouts): read with `yaml.safe_load`, opening the file with `encoding='utf-8'`. Write with `write_yaml(path, data)` from `src/logic/safe_write.py`, which dumps with `yaml.safe_dump(..., sort_keys=False, allow_unicode=True)` and writes atomically:

```python
with open(path, encoding='utf-8') as file:
    data = yaml.safe_load(file)

write_yaml(path, data)  # creates the folder if needed
```

**JSON** (Karabiner config): read with `json.load`; write with `write_text(path, json.dumps(data, indent=4))`. `karabiner.json` is written with `new_file_mode=0o600`.

See "Writing files" under Error Handling for what `write_text` guarantees.

## Caching

`YAML_Config` caches derived lookups in instance dicts. `overrides` and `types` are keyed by `"layer:key"` strings; `simultaneous_overrides` is keyed by layer. `_clear_caches()` empties all three; `load()`, `save()` and `delete_layer()` call it. `set_if_variable()` only deletes that key's `overrides` entry:

```python
if cache_key in self.overrides:
    del self.overrides[cache_key]
```

## Error Handling

- **Top-level:** `main.py` wraps the entire app in `try/except Exception` with `logger.error` and traceback, then re-raises.
- **Showing errors:** `notices.report(title, detail)` (`src/logic/notices.py`) logs an error and shows it in the banner in the bottom-right corner (`src/views/notice_view.py`), above the update banner. One shows at a time; "Show log" opens `app.log`. Use it for anything the user should know about, instead of `print()` (which goes nowhere in the `.app`).
- **Click handlers:** `handle_clicks()` (`src/panels/click_handler.py`) catches any exception from a click callback, logs its traceback and shows "Something went wrong", so a bug doesn't quit the app. Still catch expected errors (`OSError` from a save) where they happen and say what failed.
- **Writing files:** Use `write_text`/`write_yaml` from `src/logic/safe_write.py`: temp file in the same folder, fsync, `os.replace`. They follow symlinks and keep the file mode, so `karabiner.json` stays 0600.
- **Keyboard files:** `YAML_Config.load()` never raises. A file it can't parse is moved aside to `<name>.yaml.broken` and the keyboard opens empty; key settings with the wrong shape are left out by `clean_layers()` and the original file is copied aside. Both go to the banner. If the file can't be moved aside, `save_blocked` stops it being overwritten. Key codes saved by 0.1.12 and older (`delete`, `keypad_divide`, ...; see `LEGACY_KEY_CODE_FIXES` in `src/logic/key_codes.py`) are renamed in memory by `rename_legacy_key_codes()`, so the file only changes on the next save. Merging also renames them, as a safety net for hand-edited files.
- **Recovery:** The top level and `layers` must both be mappings. Recovered empty or partial files carry `_recovery_pending: true` until a binding or layer edit is saved. This blocks merging the fallback even after restart. File access failures block both saving and merging without moving anything. A failed directory scan must never trigger first-run creation.
- **Merging:** `merge_into_karabiner_config()` returns False after reporting errors or while waiting for removal confirmation. Each key setting is linted with `karabiner_cli` as a rule of its own, so Karabiner's errors name the key (`Layer 1, key j: unknown key_code ...`). The editor re-reads the selected profile and checks it against the approved removal target before deleting an installed rule.
- **Usage statistics:** `_send_telemetry` logs a failure at `DEBUG` and never shows it; they are not the user's problem.

## Logging

Logging is configured once by `setup_logging()` (`src/logic/app_log.py`), called from `main.py`: `DEBUG` level, to `~/.config/karabiner_keyboard/app.log` (rotated at 1 MB, 3 old files kept) and `stdout`. Use `logging.getLogger(__name__)` in modules that need it. The updater also writes `update.log`, which `update.sh` appends to after the app quits.

## Global Vars Module

`src/panels/global_vars.py` holds module-level mutable state shared across the UI:

```python
panel_registry = []
special_font = []
unicode_chars = {'⌫', '⇥', '⇪', ...}
textures = {'trash': None}
```

Import as `import src.panels.global_vars as g` and access as `g.panel_registry`, `g.special_font`, etc. This pattern ensures all modules share the same mutable objects.

## Section Views Pattern

Per-mapping-type editors (keybind, layer, one-shot, shell, conditional) follow a consistent interface:

```python
class SomeSectionView(BaseView):
    def __init__(self, current_key, reset_current_key_callback):
        super().__init__()
        self.current_key = current_key
        self.reset_current_key_callback = reset_current_key_callback

    def reset_values(self):
        """Clear section state when switching away or deselecting a key."""

    def set_values(self, current_key):
        """Load section state from YAML_Config for the given key."""

    def draft(self) -> object:
        """Return an immutable value for detecting unconfirmed edits."""

    def can_submit(self) -> bool:
        """Whether Confirm and Save & Merge can save this tab."""

    def draw_section(self, row: int, col: int) -> int:
        """Draw the section at (row, col) and return its bottom row."""

    def submit(self):
        """Save the current section state to YAML_Config."""
```

`EditView` manages which section is active and calls these methods.

## Tests and Type Checking

```bash
task test       # pytest (task test -- -k golden passes arguments on)
task typecheck  # pyright, the version in uv.lock
task check      # both; there is no CI, so run this before committing
```

The tasks use `uv run --locked`, which fails if `uv.lock` is out of date
instead of quietly updating it. `tests/conftest.py` points every config
path at a temporary directory, so tests never touch the real
`~/.config/karabiner_keyboard` or `karabiner.json`. Tests that need
`karabiner_cli` are skipped when Karabiner-Elements isn't installed.

### Golden tests

`tests/golden/<case>.yaml` is a keyboard file and `<case>.json` is the
Karabiner rule the merge makes from it (`tests/test_golden.py`). The rules
are also checked with `karabiner_cli`. After changing what the merge
produces on purpose, run `task golden` to rewrite the `.json` files, and
read `git diff tests/golden` to check the change is the one you meant. To
cover something new, add a `.yaml` and run `task golden`.

Karabiner uses the first manipulator that matches, so the order of the
rule matters. `binding_manipulators` sorts each layer by `precedence`:
chords first (bigger ones first), then shortcuts with more modifiers,
then single keys. Release-order helpers go before the ordinary rules so
a pending key sees a third press before a matching rule consumes it.
Target chords and shortcuts take priority over single-key captures. Keys
with their own hold/release behavior (including MO, LT and TO) bypass
buffering. The helpers also cover unmapped typing keys: replaying a key
from LT's release requires its explicit key code, not LT's `from` event.
Key name breaks ties. The rule never depends on the order settings are
stored in. `layers_fingerprint` hashes that generated rule, so a change to
what the merge produces also shows the active keyboard as not merged.

`tests/test_merge.py` checks that a merge leaves everything in
`karabiner.json` except our rule as it was, in the same order. The file
is still rewritten in Python's JSON layout, not Karabiner's more compact
one.

## Running the App

```bash
uv run python -m src.main   # or: task run
```

Run it from the repo root. `python src/main.py` fails with "No module
named 'src'".

Or using the Taskfile:

```bash
task run
```

## Building

```bash
task build          # Test build, this Mac's arch -> dist/<arch>/KarabinerKeyboard.app
task build-intel    # Test build for Intel (x86_64)
task smoke          # Launch the test build offline, check it reaches its main loop
task smoke-intel    # Same for the Intel build, under Rosetta
task notarize       # Developer ID sign, notarize, staple, zip what is in dist/
task release        # Bump version, build both archs, notarize, zip (-- minor / -- major)
task publish        # After committing + pushing: GitHub release with both zips
task setup-notary APPLE_ID=...   # Once per Mac: notarytool keychain profile
```

Test builds leave `src/versions/version.py` alone and are ad-hoc signed.
`task release` bumps the version first (the app reads it at runtime for update
checks, so it must be set before PyInstaller runs) and restores the old number
if any build, signing or notarization step fails. It refuses to start off
`main`, behind `origin/main` or with uncommitted changes other than `*.md`
files. It signs both apps and smoke-tests the signed copies before notarizing
either: signing turns on the hardened runtime, whose library validation
refuses to load a binary signed by another team (an ad-hoc test build would
not notice). Once both zips are notarized it writes `dist/release.json`
(version, commit, zip SHA-256s) and only then moves the zips to the
repository root. `task publish` (`karabinerkeyboard/publish.py`)
checks HEAD against that record (same commit plus only the version bump, on
`origin/main`) and the zips against their checksums before it calls
`gh release create`.

The build is defined by `KarabinerKeyboard.spec` (checked in; it imports the
version from `src/versions/version.py`, the names from `src/app_identity.py`
and takes the target arch from `-- --arch`). `src/app_identity.py` holds the
app name, bundle ID, team ID, GitHub repository and release zip names for both
the app's updater and the build tools, so keep it free of imports. The build
tools import it from the repository root, which `karabinerkeyboard/__init__.py`
puts on `sys.path`.
`karabinerkeyboard/builder.py` runs it, then checks that every binary in the
bundle has the right arch and does not need a newer macOS than
`LSMinimumSystemVersion` (`MIN_MACOS` in the spec: 11.0 for arm64, 10.15 for
x86_64).

PyInstaller runs in `.venv-build-arm64` or `.venv-build-x86_64` (the latter
under Rosetta), never in the dev `.venv`. Each build runs
`uv sync --locked --extra build --managed-python` on it, so it holds the exact
CPython in `.python-version` and exactly the packages in `uv.lock` plus
PyInstaller (the `build` extra), and `uv sync` removes anything else. uv
installs those interpreters in `.venv-build-python/`, not its shared directory,
so no project picks up the x86_64 one by accident. `--managed-python` keeps out
system interpreters such as Homebrew's, whose libraries need the macOS they
were built on rather than the app's minimum. To move to a newer Python, change
`.python-version` and rebuild; the build environments are recreated.

`pyproject.toml` reads its version from `src/versions/version.py`, so there is
only one version number. The project is reinstalled when that file changes
(`cache-keys` under `[tool.uv]`).
