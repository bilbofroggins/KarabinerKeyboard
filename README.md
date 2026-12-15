<h1 align="center">An alternate UI for Karabiner-Elements</h1>

<p align="center">
<img width="1295" alt="app-screenshot" src="https://github.com/user-attachments/assets/7838564a-f1f9-4229-be51-3ceda3b2dff8">
</p>

## Overview
Karabiner Keyboard is a user interface designed to simplify the customization of keyboard configurations using [Karabiner-Elements](https://github.com/pqrs-org/Karabiner-Elements). It eliminates the need to manually edit JSON files by providing a friendly UI for writing configurations directly to the Karabiner-Elements JSON file. This tool took inspiration from qmk, where users can adjust their keyboard settings through layers without diving into complex key overrides.

## Instructions
For the latest release, please check the [Releases](https://github.com/bilbofroggins/KarabinerKeyboard/releases) section of this repository. Download & extract the zip file. The app stores one yaml file per keyboard behind the scenes within ~/.config/karabiner_keyboard/keyboards that gets translated into a karabiner config rule called "KBKeyboard" underneath complex modifications.

**Keyboards**: The sidebar lists your keyboards. Each one is a separate, named set of key settings, so you can keep completely different setups (for example a laptop and an external board with a keypad). Click a keyboard to edit it. The button in the top right writes the keyboard you are editing to Karabiner and makes it the active one (marked ● in the sidebar); only one keyboard is active at a time. It reads "Use this keyboard" on a keyboard that isn't active, "Merge changes" (orange, and the ● turns orange too) once the active keyboard has key settings Karabiner doesn't have yet, and "Merged" when they are the same. Layer tabs that don't fit on one row continue on a second. Use "+ New" to create a keyboard from a layout template, and the ⚙ next to the selected keyboard to rename it, change its layout or delete it (click ⚙ again, the keyboard's name or "Done" to go back to its keys).

**Layouts**: A layout is a YAML file describing a keyboard's physical keys. The app ships with a Mac laptop layout and a full-size layout with a keypad. To add your own or use one someone shared, put the file in `~/.config/karabiner_keyboard/layouts/`; see [LAYOUTS.md](LAYOUTS.md) for the format.

From the Keyboard panel, press the keys you want to change, or click on the key. You can configure keys using several types:

**Keybinding**: Override the key with a single sequence or an array of "to" sequences. Type the keys to send: each key is one step, with any modifiers you hold, so typing `a` then `b` sends `a` then `b`.

**Layer**: Create keyboard layers with different activation modes:
* Layer|MO = Momentary (layer activates while holding the key, resets when released)
* Layer|LT = Layer with Tap (momentary layer, but taps the key if no layer keys were pressed). If the tap is only modifiers (e.g. just ⇧), tapping the key is a one-shot: the modifiers apply to the next key you press
* Layer|TO = Toggle (one tap toggles the layer on; use another key to toggle back). Right now each tap also types the key itself

Pick "New Layer" to send the key to a layer that doesn't exist yet; it is created when you confirm. Deleting a layer (the x on its tab) also deletes the keys that switch to it.

**One-Shot**: Pick one or more modifiers. Hold the key and it acts as those modifiers. Tap it and they apply to the next key you press only. While a one-shot is waiting, Karabiner-Elements shows an indicator on screen (you can hide it in its Settings > UI).

**Shell**: Execute shell commands when a key is pressed. You can paste a command of several lines: each line break is kept and shown as a grey ↵, and the lines run in order. Any character can be typed or pasted; one the font can't draw (emoji, Chinese) shows as a grey □ but is saved as typed. The text boxes use the usual Mac keys: ⌥←/→ move a word, ⌘←/→ jump to the start or end, ⌥⌫ deletes a word, ⌘⌫ deletes to the start, and clicking puts the cursor there.

**Conditional**: Use variables to create dynamic behavior:
* **Get mode**: Make a key only activate when a variable is true (adds an `if` condition to what the key already does; "Remove condition" takes it off)
* **Toggle mode**: Make a key toggle a variable between true/false

Variables allow you to create modes (like vim mode, gaming mode, etc.) where certain keys only work when that mode is active, and other keys toggle the modes on/off.

Then click the button in the top right ("Use this keyboard" or "Merge changes") to merge it to the Karabiner-Elements config file, and you should be good to go!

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

