<h1 align="center">An alternate UI for Karabiner-Elements</h1>

<p align="center">
<img width="1295" alt="app-screenshot" src="https://github.com/user-attachments/assets/7838564a-f1f9-4229-be51-3ceda3b2dff8">
</p>

## Overview
Karabiner Keyboard is a user interface designed to simplify the customization of keyboard configurations using [Karabiner-Elements](https://github.com/pqrs-org/Karabiner-Elements). It eliminates the need to manually edit JSON files by providing a friendly UI for writing configurations directly to the Karabiner-Elements JSON file. This tool took inspiration from qmk, where users can adjust their keyboard settings through layers without diving into complex key overrides.

## Instructions
For the latest release, please check the [Releases](https://github.com/bilbofroggins/KarabinerKeyboard/releases) section of this repository. Download & extract the zip file. The app stores a yaml file behind the scenes within ~/.config/karabiner_keyboard that gets translated into a karabiner config rule called "KBKeyboard" underneath complex modifications.

From the Keyboard panel, press the keys you want to change, or click on the key. You can configure keys using several types:

**Keybinding**: Override the key with a single sequence or an array of "to" sequences.

**Layer**: Create keyboard layers with different activation modes:
* Layer|MO = Momentary (layer activates while holding the key, resets when released)
* Layer|LT = Layer with Tap (momentary layer, but taps the key if no layer keys were pressed)
* Layer|TO = Toggle (one tap toggles the layer on; use another key to toggle back)

**Shell**: Execute shell commands when a key is pressed.

**Conditional**: Use variables to create dynamic behavior:
* **Get mode**: Make a key only activate when a variable is true (adds an `if` condition)
* **Toggle mode**: Make a key toggle a variable between true/false

Variables allow you to create modes (like vim mode, gaming mode, etc.) where certain keys only work when that mode is active, and other keys toggle the modes on/off.

Then click "Merge to config" in the top right to merge it to the Karabiner-Elements config file, and you should be good to go!

**Note**: Configuration and logs are stored in `~/.config/karabiner_keyboard/` (including `errors.log` and `update.log`).

### Limitations
English only hardcoded default keyboard at the moment
Some assumptions are made
* Most key overrides are set to "repeat": false
* Most key overrides have all mod keys as optional
* You will not jump back up layers when using MO type. For example, having a "MO to layer 1" key set on layer 4

## Prerequisites
Before using Better Keyboard UI, ensure that [Karabiner-Elements](https://github.com/pqrs-org/Karabiner-Elements) is installed on your machine.

## Contributing

### Prerequisites for Development
First, install [uv](https://github.com/astral-sh/uv) if you haven't already:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### Development - Running the app
```bash
export PYTHONPATH=.
uv sync
uv run python src/main.py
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
Mac. The Intel build uses a separate `.venv-x86_64` with an x86_64 Python that
uv downloads the first time; on Apple Silicon it needs Rosetta 2.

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

`task release` only runs on a clean working tree (`*.md` files excepted;
`git stash --include-untracked` anything else), so the zips match a commit. It
puts the old version number back if any step fails. It leaves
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
`KK_NOTARY_PROFILE` (plus `TEAM_ID=` and `NOTARY_PROFILE=` for
`task setup-notary`).

