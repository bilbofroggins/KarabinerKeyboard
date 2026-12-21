<h1 align="center">An alternate UI for Karabiner-Elements</h1>

<p align="center">
<img width="1295" alt="app-screenshot" src="https://github.com/user-attachments/assets/7838564a-f1f9-4229-be51-3ceda3b2dff8">
</p>

## Overview
Karabiner Keyboard gives Mac users QMK-style keyboard customization without having to learn [Karabiner-Elements](https://github.com/pqrs-org/Karabiner-Elements) JSON. For example, make Caps Lock send Escape when tapped and turn H, J, K and L into arrow keys while held.

## Instructions
For the latest release, please check the [Releases](https://github.com/bilbofroggins/KarabinerKeyboard/releases) section of this repository. Download & extract the zip file. The app stores one yaml file per keyboard behind the scenes within ~/.config/karabiner_keyboard/keyboards that gets translated into a karabiner config rule called "KBKeyboard" underneath complex modifications.

**Keyboards**: Click a keyboard in the sidebar to edit it, or **+ New** to start from a layout. Use ⚙ to rename the selected keyboard, change its layout or delete it. Resize the window or scroll over the keyboard, sidebar or layout list to see more. Hover over a key to see what its color and markings mean.

**Confirm and Merge**: Confirm saves a binding to the keyboard file. **Use this keyboard** or **Merge** applies that keyboard to the currently selected Karabiner profile. If a binding has unsaved changes, Merge asks whether to **Save & Merge**, **Discard & Merge**, or **Cancel** and keep editing.

**Chords**: A chord of regular keys (J+K) fires when you press them within about 50 ms of each other, in any order. A chord of only modifiers (both Shifts) fires when you hold either one and press the other. A key that sends Caps Lock holds it for 200 ms, because macOS ignores shorter Caps Lock presses. You'll be asked before an empty keyboard removes the installed `KBKeyboard` rule.

The ● marks the last keyboard you merged and turns orange for local changes. The app doesn't track profile switches. After changing profiles in Karabiner, click **Merge** again even if you haven't edited any keys.

**Undo and recovery**: Use **Undo** (⌘Z) or **Redo** (⇧⌘Z) for confirmed changes to keys, conditions and layers. Use the sidebar buttons while editing: the key recorder treats these shortcuts as literal input. **Reset Session** restores the selected keyboard's bindings to when you first opened it this session. You can undo the reset. Each keyboard keeps its own history until you quit. History doesn't change names, layouts or other keyboards, restore deleted keyboard files, or affect Karabiner until you merge.

**Layouts**: A layout is a YAML file describing a keyboard's physical keys. The app ships with a Mac laptop layout and a full-size layout with a keypad. To add your own or use one someone shared, put the file in `~/.config/karabiner_keyboard/layouts/`; see [LAYOUTS.md](LAYOUTS.md) for the format.

From the Keyboard panel, press the keys you want to change, or click on the key. You can configure keys using several types:

**Keybinding**: Override the key with a single sequence or an array of "to" sequences. Type the keys to send: each key is one step, with any modifiers you hold, so typing `a` then `b` sends `a` then `b`. For keys you can't type into the app, such as volume, brightness, F13–F20 on a laptop, or the Japanese Eisu and Kana keys, click **Pick a key…** and search by name. Hold Shift, Control, Option or Command while clicking a key to send it with them. Esc goes back to typing.

**Layer**: Create keyboard layers with different activation modes:
* **MO**: Hold for a higher layer. Release to leave it.
* **LT**: Hold for a higher layer, or tap to send a key. An empty tap sends the original key. A modifier-only tap (e.g. ⇧) applies to the next key you press.
  * **Release order** is off by default, so the layer works immediately. Turn it on for keys you type through, like Space. With `e` mapped to `3` on the layer, press Space then `e`. Release **Space first** to type a space followed by `e`. Release **`e` first** to type just `3`. It doesn't matter how long you held Space.
  * While both keys are down, pressing a third key sends the layer keys in press order. The layer stays active until you release Space. Keys that need to work on press, like Tab mapped to MO, still work immediately.
  * Release order requires [Karabiner-Elements 16.0 or newer](https://karabiner-elements.pqrs.org/docs/json/complex-modifications-manipulator-definition/to-if-other-key-pressed/). If you had a nonzero **Hold delay**, release order takes its place the next time you merge.
* **TO**: Tap alone to switch layers and stay there. This also sends the original key. Add a TO key on the destination layer to return to Default. The editor warns if it can't find an unconditional route back.

Pick "New Layer" to send the key to a layer that doesn't exist yet; it is created when you confirm. Deleting a layer (the x on its tab) also deletes the keys that switch to it.

**One-Shot**: Pick one or more modifiers. Hold the key and it acts as those modifiers. Tap it and they apply to the next key you press only. While a one-shot is waiting, Karabiner-Elements shows an indicator on screen (you can hide it in its Settings > UI).

**Shell**: Execute shell commands when a key is pressed. You can paste a command of several lines: each line break is kept and shown as a grey ↵, and the lines run in order. Any character can be typed or pasted; one the font can't draw (emoji, Chinese) shows as a grey □ but is saved as typed. The text boxes use the usual Mac keys: ⌥←/→ move a word, ⌘←/→ jump to the start or end, ⌥⌫ deletes a word, ⌘⌫ deletes to the start, and clicking puts the cursor there.

**Conditional**: Use variables to create dynamic behavior:
* **Get mode**: Make a key only activate when a variable is true (adds an `if` condition to what the key already does; "Remove condition" takes it off)
* **Toggle mode**: Make a key toggle a variable between true/false

Use separate keys for Get and Toggle. For example, let F5 toggle `work` and make J send the down arrow only when `work` is on. Confirming Toggle replaces the previous binding and any Get condition on that key.

**Note**: Configuration and logs are stored in `~/.config/karabiner_keyboard/`: `app.log` for the app and `update.log` for updates. Errors also appear in a banner in the bottom-right corner; its "Show log" link opens `app.log`.

### Usage statistics
Each time the app starts or installs an update, it sends one anonymous message to the developer: a random ID made the first time (kept in `~/.config/karabiner_keyboard/.analytics_id`), what happened (launch, update started, update finished), your Mac's chip (arm64 or x86_64), the macOS version and the app version. Nothing about your keyboards, keys or files. It goes to a small Cloudflare Worker ([telemetry/](telemetry/src/index.js)) that stores those five things and the time they arrived, and deletes them after 13 months. Cloudflare's servers see your IP address, as with any web request, but the Worker doesn't read or record it.

The first launch shows a banner about this. Click "Turn off" there or in Help to stop it; that also deletes the random ID, and the choice is saved in `~/.config/karabiner_keyboard/settings.yaml`. Nothing is sent either when the `DO_NOT_TRACK` environment variable is set to anything but an empty value or `0`. For an app opened from Finder, run `launchctl setenv DO_NOT_TRACK 1`, then quit and reopen the app (this lasts until you log out).

### Limitations
The built-in layouts are US English (ANSI) Mac keyboards; other layouts need a layout file (see [LAYOUTS.md](LAYOUTS.md))
Some assumptions are made
* Most key overrides are set to "repeat": false
* Most key overrides have all mod keys as optional
* You will not jump back up layers when using MO type. For example, having a "MO to layer 1" key set on layer 4

## Prerequisites
Before using KarabinerKeyboard, ensure that [Karabiner-Elements](https://github.com/pqrs-org/Karabiner-Elements) is installed on your machine.

## Contributing

### Prerequisites for Development
First, install [uv](https://github.com/astral-sh/uv) if you haven't already:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### Development - Running the app
```bash
uv run python -m src.main   # or: task run
task run:stats              # the same, with usage statistics as in the built app
```
Run it from the repo root. `python src/main.py` doesn't work, because the
code imports itself as `src.*`.

### Tests and type checking
```bash
task test       # pytest; task test -- -k merge runs some of them
task typecheck  # pyright
task check      # both; run before committing
task golden     # after changing what the merge writes on purpose
```

### Building the app
Builds need [Task](https://taskfile.dev) (`brew install go-task`). Each task
installs PyInstaller and the other build dependencies through uv as needed.

```bash
task build          # test build for this Mac -> dist/<arch>/KarabinerKeyboard.app
task build-intel    # test build for Intel Macs (x86_64), works on Apple Silicon
task smoke          # launch the test build offline and check that it starts
task smoke-intel    # the same for the Intel build, under Rosetta
```

Test builds keep the version number in `src/versions/version.py` as it is,
and are ad-hoc signed and not notarized, so they are for running on your own
Mac. Every build, test or release, runs in its own `.venv-build-arm64` or
`.venv-build-x86_64`, made from `uv.lock` with the exact Python in
`.python-version`, which uv downloads the first time. Your `.venv` is not used.
On Apple Silicon the Intel build needs Rosetta 2.

### Releasing (maintainers)
Releases are signed with a Developer ID certificate and notarized by Apple.
Save the notarization credentials in your keychain once per Mac (notarytool
asks for an [app-specific password](https://support.apple.com/102654)):
```bash
task setup-notary APPLE_ID=your-apple-id@example.com
```

Then:
```bash
task release        # bump version, build arm64 + x86_64, sign, notarize, zip
git commit -m "Release x.y.z" src/versions/version.py && git push
task publish        # create the GitHub release and upload the zips
task notarize       # or: sign, notarize and zip test builds already in dist/
```

`task release` adds 1 to the last number (0.1.13 to 0.1.14);
`task release -- minor` gives 0.2.0 and `task release -- major` gives 1.0.0.
It only runs on `main` with everything from `origin/main` pulled, and on a
clean working tree (`*.md` files excepted; `git stash --include-untracked`
anything else), so the zips match a commit that can be pushed. After signing
it launches each app, offline, to check it starts with the hardened runtime
that signing turns on, before sending anything to Apple. It puts the old
version number back if any step fails. It leaves
`KarabinerKeyboard-arm.zip` and `KarabinerKeyboard-intel.zip` in the repository
root (the in-app updater downloads those names) and records the commit and the
zips' checksums in `dist/release.json`.

`task publish` needs the [GitHub CLI](https://cli.github.com) (`gh auth login`).
It refuses to run unless HEAD is that commit plus the version bump (and `*.md`
changes), is pushed to `main`, and the zips are the recorded ones and unpack to
a signed, notarized app of that version. It then opens `$EDITOR` on the
release notes (prefilled with the commit subjects since the last release), asks
for confirmation and creates the release, tagged with the bare version number
(e.g. `0.1.12`) and marked Latest. To use a
different certificate or keychain profile, set `KK_SIGN_IDENTITY` and
`KK_NOTARY_PROFILE` (the latter for `task setup-notary` too). The team ID, app
name, bundle ID and GitHub repository are in `src/app_identity.py`, which the
app's updater also uses.

