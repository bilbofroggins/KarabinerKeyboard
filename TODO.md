## Resume the standalone remapper (replace Karabiner-Elements)

- Local branch `standalone-engine` (checkpoint `96c676b`), not the old
  `standalone-remapper` research branch. From `main`, read the handoff with
  `git show standalone-engine:agent/README.md` and find the checkout with
  `git worktree list`.
- Virtual output worked in ordinary and secure test fields. **Paused before
  the foreground arrow test.** Review the watchdog and get fresh approval
  before signing or running it. The engine still needs `main`'s release-order
  layer taps (`3165549`) before testing a current keymap.

## From the code review (2026-12-12)

Most urgent first. Line numbers are as of commit e68b902.

- Decide on and fix layer behaviour in the generated rule (`src/logic/merge_kb_config.py`).
  - Fall-through needs a decision. Today a key with no binding on the active layer sends its normal key, but layer-0 *remaps* don't carry up. I checked this by running `yaml_to_karabiner`. Layer-0 rules require every `layerN == 0` (`build_conditions`, `:110-142`), so with caps_lock→escape on layer 0, holding an LT key makes caps lock send plain caps lock. QMK-style transparency would mean also emitting each lower-layer binding under a higher layer's conditions when that layer doesn't bind the key.
  - TO puts the original key in `to` (`:266-310`), so each tap types the key and also switches layer. Nothing returns from the target layer unless it has a TO 0 key. Leave `to` out (or use `vk_none`) when there's no custom key, and offer a TO 0 key or warn.
  - `"repeat": False` on every non-modifier output (`:321`, `:337`) stops held keys repeating (e.g. hjkl → arrows). Leave the default.
  - The variable names `layer1`... are common in community rules, and variables are shared by all rules, so another rule can switch our layers. Namespace them (e.g. `kbk_layer1`) with a migration.
  - The app regex `f".*{app}.*"` isn't escaped (`:140`).
  - Only the selected profile gets the rule, and a new rule is appended last, so earlier rules on the same keys win (`:74-80`, `:581`).
  - `json.dumps` (`:68`) escapes non-ASCII characters; use `ensure_ascii=False`.
  - `tests/golden/*.json` record what the merge makes today. After these changes, run `task golden` and check the diff.

- A failed save can still be merged (product review 2.3, 2026-12-15).
  - Example: set Caps Lock → Escape and click Confirm while the disk is full. The save fails and the banner says so, but the edit stays in `YAML_Config.data`, so Merge installs it. Switch keyboards and back and the editor reloads the file without it, while Karabiner keeps doing Caps Lock → Escape.
  - `merge_blocked` (`src/logic/yaml_config.py`) only covers a file that couldn't be loaded, not `last_save_ok` being False. Block or warn on merge while the last save failed, keep the edit so the save can be retried, and warn before switching away from a keyboard with an unsaved edit.

- Releases, later.
  - The app has never run on macOS 11-14. raylib's arm64 wheel is tagged macOS 15, but every binary in the app declares macOS 11.0 (arm64) or 10.15 (x86_64) in its load commands, raylib's included, and the build checks that. Only a run on an older macOS is missing.
  - Stop uploading `KarabinerKeyboard.zip` (`LEGACY_ZIP` in `src/app_identity.py`) once Intel copies of 0.1.11–0.1.13 have updated. Their updater falls back to that file, which is the arm64 build, if its check for the `-intel` zip fails. The updater from the next release (0.1.14) on never gives it to an Intel Mac. Dropping it means apps up to 0.1.10 can only be updated by hand.

- Shell commands can't find Homebrew tools. Wait until someone runs into it.
  - Karabiner runs `shell_command` with `/bin/sh -c` and very few environment variables, so PATH is `/usr/bin:/bin:/usr/sbin:/sbin` (Karabiner docs: "to.shell_command" and "Set environment variables"). A key bound to `yabai -m window --focus next` fails without any message; `/opt/homebrew/bin/yabai` works.
  - Ideas: a hint under the Shell box; a check that suggests the full path when the first word is in `/opt/homebrew/bin` or `/usr/local/bin`; or adding those to PATH at merge. Karabiner's own fix is a PATH line in `/Library/Application Support/org.pqrs/config/karabiner_environment`, which needs sudo.

- UI cleanup (low priority).
  - Clicking a key that's part of a chord opens either the key or the chord, depending on a 60-frame timer (`key_view.py:134-155`, `global_state.py:23-28`).
  - `EventBus` raises `KeyError` for an event nobody listens to (`event_bus.py:17`). `base_panel.py:6` registers every view, and `window.py:46-53` updates and draws them all.
  - `AskView` (`src/views/ask_view.py`) is dead, but `BundleIds()` still runs `mdfind` with `check=True` at every startup just for it (`window.py:39`, `bundle_ids.py:27`).
  - `random.seed` is called on the global generator (`layer_colors.py:7`).
  - The app redraws at 60fps even when idle.
  - Style: the `key_overriddes` typo (`yaml_config.py:255` and its callers).
