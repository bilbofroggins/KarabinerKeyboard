"""Names that identify the app and its releases.

The app's updater uses them, and so do the build tools (KarabinerKeyboard.spec
and karabinerkeyboard/), so a release is always built, signed and uploaded
under the names the installed apps look for. Keep this module free of imports.
"""
APP_NAME = 'KarabinerKeyboard'
BUNDLE_ID = 'com.patcunniff.karabinerkeyboard'
# The Apple Developer team that signs releases; the updater only installs
# apps signed by this team.
TEAM_ID = 'GD76CFHAZT'
# The GitHub repository whose releases the updater checks.
REPO = 'bilbofroggins/KarabinerKeyboard'

# The release zip for each architecture, which the updater downloads.
RELEASE_ZIPS = {'arm64': f'{APP_NAME}-arm.zip', 'x86_64': f'{APP_NAME}-intel.zip'}
# Apps up to 0.1.10 only ran on Apple Silicon and download this name, so
# each release also uploads a copy of the arm64 zip under it.
LEGACY_ZIP = f'{APP_NAME}.zip'
