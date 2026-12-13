## From the code review (2026-12-12)

Most urgent first. Line numbers are as of commit 26ec74e.

- Revoke the Apple app-specific password in `.env` and delete the file.
  It's a real 19-character value in a file anyone on the Mac can read (mode 644). Nothing reads it any more, since notarization uses the `KarabinerKeyboard` keychain profile. It was never committed.

- Make the updater safe. A broken updater can't be fixed by a later release.
  - Intel Macs can get the arm64 build. Any failure of the HEAD check for `KarabinerKeyboard-intel.zip` (timeout, 403/429, 5xx) falls back to `KarabinerKeyboard.zip`, which is the arm64 copy (`src/versions/updates.py:117-134`, `karabinerkeyboard/publish.py:41`). `update.sh` then replaces the working app with one that won't launch. Fall back only on a 404 and only on arm; better, pick the asset by name from the release JSON.
  - Nothing checks the download before installing it. Run `codesign --verify --deep --strict -R='anchor apple generic and certificate leaf[subject.OU] = "GD76CFHAZT"'` and `spctl --assess`, and check `CFBundleShortVersionString` and `lipo -archs`, as `publish._verify_zip` already does at publish time. Unverified: files fetched with `requests` get no quarantine flag, so Gatekeeper never checks them.
  - Any update failure quits the app with no message. Every failure branch in `updates.py` sets the done flag, which `UpdateView.draw_updates` (`src/versions/update_view.py:40`) and `src/views/help_view.py:24` turn into `sys.exit(0)`. Dev runs quit too. Use states (idle / checking / available / downloading / failed / ready) and show Retry/Close on failure.
  - Use one shared `Updater`, owned by `ContentPanel`. Today the banner and Help's "Update" link each start their own thread with their own done flag, so two installs can run at once, and each makes its own GitHub API call on every launch.
  - `src/versions/update.sh`:
    - `grep '[K]arabinerKeyboard'` matches any process with that text, such as an editor open on this repo, so it can wait forever. Pass the app's PID and loop on `kill -0` with a time limit.
    - Add `set -euo pipefail` and log to `update.log`.
    - Pass the full bundle path; the hard-coded `KarabinerKeyboard.app` misses a renamed copy.
    - Swap through `.new` / `.old` with rollback. A partly failed `rm` currently leaves the new app nested inside the old one.
    - Detect `/AppTranslocation/` and tell the user to move the app to /Applications.
  - The fixed `/tmp/KarabinerKeyboard.zip` and `/tmp/KarabinerKeyboard.app` paths, plus `unzip -o`, merge with leftovers from an earlier update. Use `tempfile.mkdtemp()`, download to a `.part` file, extract with `ditto -x -k`, and clean up on every exit path.
  - `requests.get` has no timeout (`updates.py:44`, `:69`). There's no progress or cancel, and the non-daemon threads keep the process alive after the window closes.
  - The version check fails silently. Offline or rate-limited gives a `TypeError` on `None` (`updates.py:82`); tags like `v0.2.0` or `0.2.0-rc1` give a `ValueError` (`version_compare.py:3`); a normalized tag (`0.02.0` → `0.2.0`) builds a URL that 404s (`updates.py:113`; keep the raw `tag_name`). Set `latest_version = None` in `UpdateView.__init__`.
  - `track_event("update_completed")` (`updates.py:190`) is sent before the install starts, and the exit probably kills it.
  - Dead code: `get_releases_since_version` (`updates.py:52`).

- Write `karabiner.json` and `default.yaml` safely, and check the rule before writing it.
  - Both are rewritten in place (`src/logic/merge_kb_config.py:61-62`, `src/logic/yaml_config.py:35-36`), so a crash mid-write truncates them. `karabiner.json` holds every profile and rule, not just ours. Write to a temp file in the same folder, fsync, then `os.replace`; resolve symlinks first; keep the file mode (0600); keep a rolling backup.
  - An empty `default.yaml` loads as `None` and crashes every launch. `YAMLError` isn't caught, and a missing `layers` key gives a `KeyError` (`yaml_config.py:25-29`). Validate the shape, move a broken file aside, and show an error.
  - Lint the generated rule with `/Library/Application Support/org.pqrs/Karabiner-Elements/bin/karabiner_cli --lint-complex-modifications` and refuse to merge if it fails. That would have caught the bad key names and the OSM output.
  - Error handling:
    - A `PermissionError` while saving is raised inside a click handler and kills the app.
    - `print()` output goes nowhere in the `.app`.
    - Errors are split between `errors.log` and `app.log`, neither with a size limit. Use `logging` throughout.
    - `write_enabled_flag()`'s result is ignored, so the ON/OFF switch can show the wrong state (`layer_tabs_view.py:57-58`). It also rewrites `karabiner.json` when our rule isn't there.
    - One bad entry blocks every merge with only "Err: check logs"; an empty `layers` also hits a `max()` error (`merge_kb_config.py:173`). Name the bad key in the UI.

- Fix Karabiner key names and unknown-key crashes. worktree-multkeyboards has uncommitted work on this; check there first.
  - 8 names in `src/logic/key_mappings.py:83-106` aren't Karabiner key codes: `delete`, `pause_break`, `num_lock`, and `keypad_divide/multiply/subtract/add/decimal`. The correct names are `delete_forward`, `pause`, `keypad_num_lock`, and `keypad_slash/asterisk/hyphen/plus/period`. Karabiner drops each binding that uses them. Existing YAML needs a migration.
  - Keypad Enter is labelled `keypad_=` (`key_mappings.py:201`).
  - A key name in the YAML that isn't in the raylib table crashes drawing on every frame (`src/views/key_view.py:191-224`). Fall back to showing the raw name.
  - Add a test that every key name is in Karabiner's list (`/Applications/Karabiner-Elements.app/Contents/Resources/simple_modifications.json`).

- Stop the editor from losing bindings.
  - Saving a key drops its `if` condition and `app` list (`src/logic/yaml_config.py:51`). Update `type` and `data` on the existing entry instead of replacing it.
  - Confirm with nothing entered saves `multi: []`, which disables the key (`keybind_section_view.py:24`). On the Layer tab it deletes the existing binding, because that tab's state only loads when it's the visible tab (`layer_section_view.py:28-32`, `edit_view.py:56-60`). Disable Confirm when nothing is entered.
  - Deleting a layer:
    - It happens with no confirmation.
    - The caches aren't cleared, so a new layer with the same number shows the old bindings.
    - Deleting the layer you're on and then saving a key crashes with a `KeyError` (`yaml_config.py:41-43`, `layer_tabs_view.py:67-68`).
    - Also warn about MO/LT/TO keys that point at the deleted layer.
  - "New Layer" creates a layer before Confirm, one per click, and numbers it from the leftover loop variable instead of `max(layers) + 1` (`layer_section_view.py:21-22`, `:53`).
  - A condition "Get" on an unbound key silently does nothing, and there's no way to remove a condition (`conditional_section_view.py:21-33`, `yaml_config.py:76-78`).
  - Combos keep only the last non-modifier key, so `"a + b"` becomes `b` (`merge_kb_config.py:228-229`, `:300-302`).

- Decide on and fix layer behaviour in the generated rule (`src/logic/merge_kb_config.py`).
  - Fall-through needs a decision. Today a key with no binding on the active layer sends its normal key, but layer-0 *remaps* don't carry up. I checked this by running `yaml_to_karabiner`. Layer-0 rules require every `layerN == 0` (`build_conditions`, `:87-119`), so with caps_lock→escape on layer 0, holding an LT key makes caps lock send plain caps lock. QMK-style transparency would mean also emitting each lower-layer binding under a higher layer's conditions when that layer doesn't bind the key.
  - TO puts the original key in `to` (`:284-296`), so each tap types the key and also switches layer. Nothing returns from the target layer unless it has a TO 0 key. Leave `to` out (or use `vk_none`) when there's no custom key, and offer a TO 0 key or warn.
  - Karabiner uses the first manipulator that matches, top to bottom. Single keys are written before chords, and `yaml.safe_dump` sorts keys, so binding both `j` and `j,k` on one layer means the chord never fires. Emit `simultaneous` manipulators first in each layer, and dump with `sort_keys=False`.
  - `"repeat": False` on every non-modifier output (`:307`, `:323`) stops held keys repeating (e.g. hjkl → arrows). Leave the default.
  - The variable names `layer1`... are common in community rules, and variables are shared by all rules, so another rule can switch our layers. Namespace them (e.g. `kbk_layer1`) with a migration.
  - The app regex `f".*{app}.*"` isn't escaped (`:117`).
  - Only the selected profile gets the rule, and a new rule is appended last, so earlier rules on the same keys win (`:69-76`, `:459`).
  - `json.dump` escapes non-ASCII characters; use `ensure_ascii=False`.

- Fix the text box (`src/components/text_input.py`), used for shell commands.
  - Pasted newlines are removed with no separator (`cd ~/proj` + newline + `make` → `cd ~/projmake`), and non-ASCII characters are dropped silently (`:30`, `:74`).
  - The cursor is drawn in the wrong place when the text is cut off on the right (`:150-155`).
  - Holding Backspace deletes only one character; use `is_key_pressed_repeat`.
  - Unverified: Karabiner runs `shell_command` with a minimal PATH, so Homebrew tools may not be found. A hint in the UI would help.

- Tests, type checking and dev docs.
  - `uv run python src/main.py` (`AGENTS.md:7`, `DEVELOPMENT.md:263-264`) fails to import `src`. `src/window.py:15` imports `config` instead of `src.config`, which creates two separate config objects. Use `src.*` everywhere and run with `python -m src.main`.
  - pytest isn't in the dev extra, so `task test` runs Homebrew's pytest, which has no raylib. Make it `uv run --locked --extra dev pytest`. Add golden YAML→JSON tests, plus a test that merging leaves other rules and profiles byte-for-byte unchanged. worktree-multkeyboards adds a `tests/` folder.
  - `pyrightconfig.json` uses setting names pyright ignores and points at a Poetry venv that no longer exists. Use `{"venvPath": ".", "venv": ".venv", "pythonVersion": "3.11", "extraPaths": ["src"]}`.
  - There's no CI.

- Release tooling.
  - `task release` never launches the app it ships. `task smoke` tests only the ad-hoc build, which has no hardened runtime. Smoke-test each signed app in `cmd_release` after notarizing.
  - The two architectures use different toolchains. The arm64 build uses the dev `.venv` (`uv run --extra dev`, not locked or exact): Python 3.11.11, OpenSSL 3.0.16, plus `pyobjc-*` and `rumps`, which aren't in `uv.lock`. Intel gets a fresh locked 3.11.18 with OpenSSL 3.5.10. Add a `.python-version` and build both with `uv sync --locked --exact`.
  - If `write_record` fails, the zips have already been moved to the repo root, contrary to the `sign_notarize_zip_all` docstring. Write the record first, or fix the docstring.
  - raylib's arm64 wheel is tagged macOS 15, but the app claims macOS 11. Untested on 11-14.
  - Minor:
    - Constants are duplicated: TEAM_ID, APP_NAME and the version regex.
    - `pyproject.toml` says version 0.1.0.
    - `macho_archs` ignores lipo failures.
    - Nothing checks for an up-to-date `main` before the 20-minute notarize.
    - `release` can only bump the patch number.

- Disclose telemetry and add an opt-out.
  `track_event("app_launch")` (`src/main.py:47-48`) runs on every launch. It sends a persistent anonymous ID (`~/.config/karabiner_keyboard/.analytics_id`), the architecture, macOS version and app version to a Google Apps Script URL (`src/config.py:38`), which also sees the IP address. The README and the site don't mention it, and it can only be turned off by editing the source. Add a note, a toggle in Help, and an environment variable such as `KBK_NO_TELEMETRY`.

- UI cleanup (low priority).
  - Clicking a key that's part of a chord opens either the key or the chord, depending on a 60-frame timer (`key_view.py:174-178`, `global_state.py:18-22`).
  - Text width is measured with `small_padding//2` but drawn with `small_padding` (`drawing_helper.py:22` vs `:36`), so labels are off-centre and hover areas are short.
  - `EventBus` raises `KeyError` for an event nobody listens to (`event_bus.py:17`). `base_panel.py:6` registers every view, and `window.py:56-63` updates and draws them all.
  - `AskView` (`src/views/ask_view.py`) is dead, but `BundleIds()` still runs `mdfind` with `check=True` at every startup just for it (`window.py:49`, `bundle_ids.py:27`).
  - `random.seed` is called on the global generator (`key_view.py:116`, `layer_colors.py:7`).
  - The app redraws at 60fps even when idle.
  - The special-character list is defined twice (`window.py:35-36`, `global_vars.py:3-4`).
  - Style: the `key_overriddes` typo, wildcard imports, and a bare `except:` in `application.py:20`.

- Repo hygiene.
  - The generated Hugo `karabinerkeyboardsite/public/` folder and `.hugo_build.lock` are committed, including orphan files.
  - `AGENTS.md` and `CLAUDE.md` are gitignored, and `CLAUDE.md` still says to use Poetry.
  - Leftovers: `native/build`, `src/backend/__pycache__`, the root `KarabinerKeyboard.zip`, and "Better Keyboard UI" on README line 42.
  - Git history holds two ~13 MB zips. Only rewrite history if clone size matters.
