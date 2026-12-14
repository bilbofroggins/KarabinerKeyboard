## From the code review (2026-12-12)

Most urgent first. Line numbers are as of commit 26ec74e.

- Decide on and fix layer behaviour in the generated rule (`src/logic/merge_kb_config.py`).
  - Fall-through needs a decision. Today a key with no binding on the active layer sends its normal key, but layer-0 *remaps* don't carry up. I checked this by running `yaml_to_karabiner`. Layer-0 rules require every `layerN == 0` (`build_conditions`, `:87-119`), so with caps_lock→escape on layer 0, holding an LT key makes caps lock send plain caps lock. QMK-style transparency would mean also emitting each lower-layer binding under a higher layer's conditions when that layer doesn't bind the key.
  - TO puts the original key in `to` (`:284-296`), so each tap types the key and also switches layer. Nothing returns from the target layer unless it has a TO 0 key. Leave `to` out (or use `vk_none`) when there's no custom key, and offer a TO 0 key or warn.
  - Karabiner uses the first manipulator that matches, top to bottom. Single keys are written before chords, and `yaml.safe_dump` sorts keys, so binding both `j` and `j,k` on one layer means the chord never fires. Emit `simultaneous` manipulators first in each layer, and dump with `sort_keys=False`.
  - `"repeat": False` on every non-modifier output (`:307`, `:323`) stops held keys repeating (e.g. hjkl → arrows). Leave the default.
  - The variable names `layer1`... are common in community rules, and variables are shared by all rules, so another rule can switch our layers. Namespace them (e.g. `kbk_layer1`) with a migration.
  - The app regex `f".*{app}.*"` isn't escaped (`:117`).
  - Only the selected profile gets the rule, and a new rule is appended last, so earlier rules on the same keys win (`:69-76`, `:459`).
  - `json.dump` escapes non-ASCII characters; use `ensure_ascii=False`.
  - `tests/golden/*.json` record what the merge makes today. After these changes, run `task golden` and check the diff.

- Releases, later.
  - The app has never run on macOS 11-14. raylib's arm64 wheel is tagged macOS 15, but every binary in the app declares macOS 11.0 (arm64) or 10.15 (x86_64) in its load commands, raylib's included, and the build checks that. Only a run on an older macOS is missing.
  - Stop uploading `KarabinerKeyboard.zip` (`LEGACY_ZIP` in `src/app_identity.py`) once Intel copies of 0.1.11–0.1.13 have updated. Their updater falls back to that file, which is the arm64 build, if its check for the `-intel` zip fails. The updater since 0.1.14 never gives it to an Intel Mac. Dropping it means apps up to 0.1.10 can only be updated by hand.

- Disclose telemetry and add an opt-out.
  `track_event("app_launch")` (`src/main.py:47-48`) runs on every launch. It sends a persistent anonymous ID (`~/.config/karabiner_keyboard/.analytics_id`), the architecture, macOS version and app version to a Google Apps Script URL (`src/config.py:38`), which also sees the IP address. The README and the site don't mention it, and it can only be turned off by editing the source. Add a note, a toggle in Help, and an environment variable such as `KBK_NO_TELEMETRY`.

- Shell commands can't find Homebrew tools. Wait until someone runs into it.
  - Karabiner runs `shell_command` with `/bin/sh -c` and very few environment variables, so PATH is `/usr/bin:/bin:/usr/sbin:/sbin` (Karabiner docs: "to.shell_command" and "Set environment variables"). A key bound to `yabai -m window --focus next` fails without any message; `/opt/homebrew/bin/yabai` works.
  - Ideas: a hint under the Shell box; a check that suggests the full path when the first word is in `/opt/homebrew/bin` or `/usr/local/bin`; or adding those to PATH at merge. Karabiner's own fix is a PATH line in `/Library/Application Support/org.pqrs/config/karabiner_environment`, which needs sudo.

- UI cleanup (low priority).
  - Clicking a key that's part of a chord opens either the key or the chord, depending on a 60-frame timer (`key_view.py:174-178`, `global_state.py:18-22`).
  - Text width is measured with `small_padding//2` but drawn with `small_padding` (`drawing_helper.py:22` vs `:36`), so labels are off-centre and hover areas are short.
  - `EventBus` raises `KeyError` for an event nobody listens to (`event_bus.py:17`). `base_panel.py:6` registers every view, and `window.py:56-63` updates and draws them all.
  - `AskView` (`src/views/ask_view.py`) is dead, but `BundleIds()` still runs `mdfind` with `check=True` at every startup just for it (`window.py:49`, `bundle_ids.py:27`).
  - `random.seed` is called on the global generator (`key_view.py:116`, `layer_colors.py:7`).
  - The app redraws at 60fps even when idle.
  - The special-character list is defined twice (`window.py:35-36`, `global_vars.py:3-4`).
  - Style: the `key_overriddes` typo and wildcard imports.

- Repo hygiene.
  - The generated Hugo `karabinerkeyboardsite/public/` folder and `.hugo_build.lock` are committed, including orphan files.
  - `AGENTS.md` and `CLAUDE.md` are gitignored, and `CLAUDE.md` still says to use Poetry.
  - Leftovers: `native/build`, `src/backend/__pycache__`, the root `KarabinerKeyboard.zip`, and "Better Keyboard UI" on README line 42.
  - Git history holds two ~13 MB zips. Only rewrite history if clone size matters.
