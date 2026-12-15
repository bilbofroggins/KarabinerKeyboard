## Dependencies

- Go through the Dependabot security alerts (GitHub: Security > Dependabot, or `gh api repos/bilbofroggins/KarabinerKeyboard/dependabot/alerts`). On 2026-12-15 there were 11 open, all for Python packages in `uv.lock`.
  - Shipped inside the app: `certifi` 2025.10.5 (1 critical, compromised emSign intermediate CAs), `urllib3` 2.5.0 (6 high), `requests` 2.32.5 (1 medium), `idna` 3.11 (1 medium). They come in through `requests`, which the app uses for update checks, downloads and usage statistics.
  - Build only: `setuptools` 80.9.0 (1 medium, 1 low), pulled in by PyInstaller. The built app carries only 8 metadata files from its `_vendor` folder, not its code, and both alerts are about building or installing packages.
  - Updating means `uv lock --upgrade-package ...`, then `task check`, `task build` and `task smoke`; the fixes reach users in the next release.
  - Dependabot only sees what's pushed, so `telemetry/package-lock.json` (npm) gets checked once it's on GitHub.

## From the code review (2026-12-12)

Most urgent first. Line numbers are as of commit e68b902.

- A layout file that isn't UTF-8 isn't reported like other bad layout files. `load_layout_file` (`src/logic/layouts.py:192-199`) only turns `yaml.YAMLError` into `LayoutError`, and `load_catalog` (`:222-228`) catches `LayoutError` and `OSError`, so a `UnicodeDecodeError` escapes. The catalog loads while the keyboard view is built, so the app probably won't start (not tried). LAYOUTS.md promises the file is listed in red instead. Catch `UnicodeDecodeError` as `keyboards._read_yaml` does.

- Decide on and fix layer behaviour in the generated rule (`src/logic/merge_kb_config.py`).
  - Fall-through needs a decision. Today a key with no binding on the active layer sends its normal key, but layer-0 *remaps* don't carry up. I checked this by running `yaml_to_karabiner`. Layer-0 rules require every `layerN == 0` (`build_conditions`, `:110-142`), so with caps_lock→escape on layer 0, holding an LT key makes caps lock send plain caps lock. QMK-style transparency would mean also emitting each lower-layer binding under a higher layer's conditions when that layer doesn't bind the key.
  - TO puts the original key in `to` (`:266-310`), so each tap types the key and also switches layer. Nothing returns from the target layer unless it has a TO 0 key. Leave `to` out (or use `vk_none`) when there's no custom key, and offer a TO 0 key or warn.
  - Karabiner uses the first manipulator that matches, top to bottom. Manipulators follow the order keys are stored in the file (`:405-415`), and files saved by 0.1.12 and older had their keys sorted, so a single key can come before its chord. Binding both `j` and `j,k` on one layer can then mean the chord never fires. Emit `simultaneous` manipulators first in each layer.
  - `"repeat": False` on every non-modifier output (`:321`, `:337`) stops held keys repeating (e.g. hjkl → arrows). Leave the default.
  - The variable names `layer1`... are common in community rules, and variables are shared by all rules, so another rule can switch our layers. Namespace them (e.g. `kbk_layer1`) with a migration.
  - The app regex `f".*{app}.*"` isn't escaped (`:140`).
  - Only the selected profile gets the rule, and a new rule is appended last, so earlier rules on the same keys win (`:74-80`, `:581`).
  - `json.dumps` (`:68`) escapes non-ASCII characters; use `ensure_ascii=False`.
  - `tests/golden/*.json` record what the merge makes today. After these changes, run `task golden` and check the diff.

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
