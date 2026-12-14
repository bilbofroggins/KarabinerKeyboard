# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for KarabinerKeyboard.app.
#
# Normally run by karabinerkeyboard/builder.py (task build / task build-intel):
#
#     python -m PyInstaller KarabinerKeyboard.spec -- --arch arm64
#
# The app version comes from src/versions/version.py, so the bundle's
# Info.plist always matches the version the in-app updater compares against.
# The names come from src/app_identity.py, which the updater uses too.
import argparse
import sys
from pathlib import Path

root = Path(SPECPATH)  # noqa: F821 -- SPECPATH is defined by PyInstaller
sys.path.insert(0, str(root))
from src.app_identity import APP_NAME, BUNDLE_ID  # noqa: E402
from src.versions.version import __version__ as version  # noqa: E402

# Oldest macOS the app declares it supports (LSMinimumSystemVersion), per arch.
# builder.py fails the build if a bundled binary needs a newer macOS than this.
# Every Apple Silicon Mac shipped with macOS 11 or later; 10.15 is the minimum
# of the uv-managed x86_64 CPython the Intel build uses.
MIN_MACOS = {'arm64': '11.0', 'x86_64': '10.15'}

parser = argparse.ArgumentParser(prog='KarabinerKeyboard.spec')
parser.add_argument('--arch', choices=sorted(MIN_MACOS), required=True)
options = parser.parse_args()

a = Analysis(  # noqa: F821
    [str(root / 'src' / 'main.py')],
    # The app imports `src.<module>`, which needs the repo root.
    pathex=[str(root)],
    datas=[
        (str(root / 'src' / 'versions' / 'update.sh'), 'Scripts'),
        # The glob matches no dotfiles, so resources/.DS_Store stays out.
        (str(root / 'resources' / '*'), 'resources'),
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
    strip=False,
    upx=False,
    target_arch=options.arch,
    codesign_identity=None,  # ad-hoc; builder.py re-signs with Developer ID for releases
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)
app = BUNDLE(  # noqa: F821
    coll,
    name=f'{APP_NAME}.app',
    icon=str(root / 'resources' / 'icon.icns'),
    bundle_identifier=BUNDLE_ID,
    version=version,
    info_plist={'LSMinimumSystemVersion': MIN_MACOS[options.arch]},
)
