"""Build, smoke-test, sign and notarize the KarabinerKeyboard macOS app.

Entry point `bundle-app` (pyproject.toml), normally run through the Taskfile:

    task build          test build for this Mac's arch -> dist/<arch>/KarabinerKeyboard.app
    task build-intel    test build for Intel (x86_64)
    task smoke          launch this Mac's test build offline and check it starts
    task smoke-intel    the same for the Intel build, under Rosetta
    task notarize       sign, notarize, staple and zip what is already in dist/
    task release        bump the version, build both archs, notarize and zip them
    task publish        upload the release zips to a new GitHub release (after pushing)

Test builds never change the version number and are only ad-hoc signed.
`release` restores the old version number if any step fails.

Run from the repository root (the Taskfile does this).
"""
import argparse
import os
import platform
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from karabinerkeyboard import notarization, publish
from karabinerkeyboard.util import (
    VERSION_ASSIGNMENT,
    BuildError,
    macho_archs,
    macho_files,
    min_macos,
    run,
    version_in,
    version_tuple,
)

APP_NAME = 'KarabinerKeyboard'
SPEC_FILE = Path('KarabinerKeyboard.spec')
VERSION_FILE = Path('src/versions/version.py')
UPDATES_FILE = Path('src/versions/updates.py')  # holds the repo the app updates from
RELEASE_RECORD = Path('dist/release.json')  # what task release built, for task publish
RELEASE_BRANCH = 'main'
ARCHES = ('arm64', 'x86_64')
# Release zip names; the in-app updater downloads KarabinerKeyboard-<suffix>.zip.
ZIP_SUFFIX = {'arm64': 'arm', 'x86_64': 'intel'}

DEFAULT_SIGN_IDENTITY = 'Developer ID Application: Patrick Cunniff (GD76CFHAZT)'
DEFAULT_NOTARY_PROFILE = 'KarabinerKeyboard'

# Lets the app run normally but blocks outbound network traffic, so a smoke
# test sends no analytics and does not hit the GitHub update check.
SANDBOX_NO_NETWORK = '(version 1)(allow default)(deny network-outbound (remote ip))'
SMOKE_MARKER = 'Starting main loop'  # logged by src/main.py right before app.run()


# --------------------------------------------------------------------------- version

def read_version() -> str:
    version = version_in(VERSION_FILE.read_text())
    if version is None:
        raise BuildError(f"No __version__ found in {VERSION_FILE}")
    return version


def write_version(version: str) -> None:
    text = VERSION_ASSIGNMENT.sub(f"__version__ = '{version}'", VERSION_FILE.read_text(),
                                  count=1)
    VERSION_FILE.write_text(text)


def next_version(version: str) -> str:
    """'0.1.12' -> '0.1.13'."""
    parts = version.split('.')
    if not parts[-1].isdigit():
        raise BuildError(f"Cannot bump version {version!r}: last part is not a number")
    parts[-1] = str(int(parts[-1]) + 1)
    return '.'.join(parts)


# ------------------------------------------------------------------- architectures

def host_arch() -> str:
    """The Mac's real architecture, even when this Python runs under Rosetta."""
    machine = platform.machine()
    if machine == 'x86_64' and running_under_rosetta():
        return 'arm64'
    return 'arm64' if machine in ('arm64', 'aarch64') else machine


def running_under_rosetta() -> bool:
    out = subprocess.run(['sysctl', '-n', 'sysctl.proc_translated'],
                         capture_output=True, text=True)
    return out.returncode == 0 and out.stdout.strip() == '1'


def ensure_rosetta() -> None:
    if subprocess.run(['arch', '-x86_64', '/usr/bin/true'], capture_output=True).returncode:
        raise BuildError("Rosetta 2 is needed for x86_64 builds: "
                         "softwareupdate --install-rosetta --agree-to-license")


def python_machine(python: Path) -> str | None:
    """What platform.machine() says inside that interpreter, or None if it will not run."""
    try:
        out = subprocess.run([str(python), '-c', 'import platform; print(platform.machine())'],
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def python_for(arch: str) -> Path:
    """Interpreter (with PyInstaller installed) that builds for arch."""
    if arch == host_arch():
        # The .venv that `uv run --extra dev` set up. uv can build it on an
        # emulated interpreter if one is installed, which would produce the
        # wrong app, so check.
        if python_machine(Path(sys.executable)) != arch:
            raise BuildError(
                f"{sys.executable} is not an {arch} Python, so it cannot build for this Mac. "
                f"Recreate the environment: rm -rf .venv && uv sync --extra dev "
                f"--python cpython-{sys.version_info.major}.{sys.version_info.minor}-macos-{arch}")
        return Path(sys.executable)
    if arch == 'x86_64' and host_arch() == 'arm64':
        ensure_rosetta()
        return sync_cross_venv(arch)
    raise BuildError(f"Cannot build {arch} on a {host_arch()} Mac")


def sync_cross_venv(arch: str) -> Path:
    """Create or refresh .venv-<arch> from uv.lock, using a uv-managed CPython for arch.

    Runs `uv sync` every time, so the cross-arch environment always matches the
    lock file. uv downloads the interpreter the first time.
    """
    venv = Path(f'.venv-{arch}')
    python = venv / 'bin' / 'python'
    if venv.exists() and python_machine(python) != arch:
        print(f"Removing {venv}: its Python is missing, broken or not {arch}")
        remove_tree(venv)
    # Same minor Python version as the main environment.
    request = f'cpython-{sys.version_info.major}.{sys.version_info.minor}-macos-{arch}'
    env = {k: v for k, v in os.environ.items() if k != 'VIRTUAL_ENV'}
    env['UV_PROJECT_ENVIRONMENT'] = str(venv)
    # Keep the foreign-arch interpreter out of uv's shared Python directory
    # and out of ~/.local/bin. Otherwise uv can pick it (it may be the newest
    # patch release) for the native .venv here and in every other project.
    env['UV_PYTHON_INSTALL_DIR'] = str(Path(f'.venv-{arch}-python').resolve())
    env['UV_PYTHON_INSTALL_BIN'] = '0'
    uv = os.environ.get('UV') or shutil.which('uv') or 'uv'
    run([uv, 'sync', '--locked', '--extra', 'dev', '--python', request], env=env)
    if python_machine(python) != arch:
        raise BuildError(f"{python} is not an {arch} interpreter after `uv sync`")
    return python


# --------------------------------------------------------------------------- build

def remove_tree(path: Path) -> None:
    """Delete a directory if it exists; BuildError if it cannot be removed."""
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise BuildError(f"Could not remove {path}: {e}") from e


def dist_app(arch: str) -> Path:
    return Path('dist') / arch / f'{APP_NAME}.app'


def build(arch: str) -> Path:
    """PyInstaller build for one arch, then check the result. Returns the .app path."""
    if not SPEC_FILE.exists():
        raise BuildError(f"{SPEC_FILE} not found; run this from the repository root")
    version = read_version()
    print(f"\n=== Building {APP_NAME} {version} for {arch} ===\n", flush=True)
    python = python_for(arch)

    dist, work = Path('dist') / arch, Path('build') / arch
    remove_tree(dist)
    remove_tree(work)
    env = {k: v for k, v in os.environ.items() if k != 'VIRTUAL_ENV'}
    run(['arch', f'-{arch}', python, '-m', 'PyInstaller', '--noconfirm',
         '--distpath', dist, '--workpath', work, SPEC_FILE, '--', '--arch', arch], env=env)

    app = dist_app(arch)
    if not app.is_dir():
        raise BuildError(f"PyInstaller finished but {app} was not created")
    verify_bundle(app, arch, version)
    return app


def verify_bundle(app: Path, arch: str, version: str) -> None:
    """Static checks: every binary has the right arch and fits the declared minimum macOS."""
    info = plistlib.loads((app / 'Contents' / 'Info.plist').read_bytes())
    declared_min = info.get('LSMinimumSystemVersion', '0')
    problems = []

    if info.get('CFBundleShortVersionString') != version:
        problems.append(f"Info.plist version is {info.get('CFBundleShortVersionString')!r}, "
                        f"expected {version!r}")

    binaries = list(macho_files(app))
    wrong_arch = [p for p in binaries if arch not in macho_archs(p)]
    problems += [f"{p.relative_to(app)} has no {arch} code" for p in wrong_arch]

    needs = {p: min_macos(p, arch) for p in binaries if p not in wrong_arch}
    too_new = {p: v for p, v in needs.items() if v and version_tuple(v) > version_tuple(declared_min)}
    problems += [f"{p.relative_to(app)} needs macOS {v}, but LSMinimumSystemVersion is "
                 f"{declared_min} (raise MIN_MACOS in {SPEC_FILE})" for p, v in too_new.items()]

    signature = subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)],
                               capture_output=True, text=True)
    if signature.returncode != 0:
        problems.append(f"code signature does not verify: {signature.stderr.strip()}")

    if problems:
        raise BuildError(f"{app} failed verification:\n  - " + "\n  - ".join(problems))
    highest = max((v for v in needs.values() if v), key=version_tuple, default='?')
    print(f"Verified {app}: version {version}, {len(binaries)} binaries all {arch}, "
          f"newest macOS requirement {highest} (LSMinimumSystemVersion {declared_min})")


# ---------------------------------------------------------------------- smoke test

def smoke_test(arch: str, timeout: float) -> None:
    """Launch a built app with no network and a throwaway HOME; pass if it reaches the main loop.

    Your real ~/.config is not touched, nothing is sent over the network, and
    the window is closed again after a few seconds.
    """
    app = dist_app(arch)
    if not app.is_dir():
        raise BuildError(f"{app} not found; build it first (task build-intel / task build)")
    if arch == 'x86_64' and host_arch() == 'arm64':
        ensure_rosetta()
    exe = app / 'Contents' / 'MacOS' / APP_NAME

    with tempfile.TemporaryDirectory(prefix='kk-smoke-') as home:
        log = Path(home) / '.config' / 'karabiner_keyboard' / 'app.log'
        output = Path(home) / 'output.txt'
        print(f"Launching {app} as {arch} (offline, HOME={home}); a window will open briefly",
              flush=True)
        reached, exit_code = _launch_and_watch(exe, arch, home, log, output, timeout)
        log_text = log.read_text(errors='replace') if log.exists() else ''
        right_arch = f'Machine architecture: {arch}' in log_text

        if reached and exit_code is None and right_arch:
            print(f"PASS: {app} started as {arch} and its main loop ran without crashing")
            return
        if not reached and exit_code is not None:
            reason = f"exited with code {exit_code} before reaching its main loop"
        elif not reached:
            reason = f"did not reach its main loop within {timeout:.0f}s"
        elif not right_arch:
            reason = f"did not run as {arch}"
        else:
            reason = f"exited with code {exit_code} right after starting its main loop"
        tail = '\n'.join(output.read_text(errors='replace').splitlines()[-25:])
        raise BuildError(f"Smoke test FAILED: the app {reason}.\n"
                         f"Last output:\n{tail or '(none)'}")


def _launch_and_watch(exe: Path, arch: str, home: str, log: Path, output: Path,
                      timeout: float) -> tuple[bool, int | None]:
    """Start the app, wait for the main-loop marker, then stop it.

    Returns (reached_main_loop, exit_code), where exit_code is None if the app
    was still running when we stopped it (3 seconds after reaching the loop).
    """
    try:
        with open(output, 'w') as out:
            proc = subprocess.Popen(
                ['sandbox-exec', '-p', SANDBOX_NO_NETWORK, 'arch', f'-{arch}', str(exe)],
                env={**os.environ, 'HOME': home}, stdout=out, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                reached = _wait_for_marker(proc, log, timeout)
                if reached:
                    time.sleep(3)  # the loop must keep running, not crash right after starting
                return reached, proc.poll()
            finally:
                _stop(proc)
    except OSError as e:
        raise BuildError(f"Could not launch {exe}: {e}") from e


def _wait_for_marker(proc: subprocess.Popen, log: Path, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and proc.poll() is None:
        if log.exists() and SMOKE_MARKER in log.read_text(errors='replace'):
            return True
        time.sleep(0.5)
    return False


def _stop(proc: subprocess.Popen) -> None:
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        if proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            continue


# ---------------------------------------------------------------- sign / notarize

def credentials() -> tuple[str, str]:
    identity = os.environ.get('KK_SIGN_IDENTITY', DEFAULT_SIGN_IDENTITY)
    profile = os.environ.get('KK_NOTARY_PROFILE', DEFAULT_NOTARY_PROFILE)
    notarization.check_signing_identity(identity)
    notarization.check_notary_profile(profile)
    return identity, profile


def release_zip(arch: str) -> Path:
    return Path(f'{APP_NAME}-{ZIP_SUFFIX[arch]}.zip')


def sign_notarize_zip(app: Path, arch: str, identity: str, profile: str,
                      staging: Path) -> Path:
    """Developer ID sign, notarize and staple app, then zip it into staging."""
    print(f"\n=== Signing and notarizing {app} ===\n", flush=True)
    notarization.sign_app(app, identity)
    notarization.notarize_and_staple(app, profile)
    zip_path = staging / release_zip(arch).name
    # --norsrc --noextattr: no ._* AppleDouble entries. The in-app updater extracts
    # with plain `unzip`, which would write them into the bundle and break its seal.
    run(['ditto', '-c', '-k', '--norsrc', '--noextattr', '--keepParent', app, zip_path])
    return zip_path


def sign_notarize_zip_all(apps: dict[str, Path], identity: str, profile: str) -> list[Path]:
    """Sign, notarize and zip every app.

    The zips are built in a staging folder and only moved to the repository root
    once all of them succeeded, so a failure never leaves a partial or
    mismatched set behind and older zips stay as they were.
    """
    try:
        with tempfile.TemporaryDirectory(prefix='zips-', dir='dist') as staging:
            staged = {arch: sign_notarize_zip(app, arch, identity, profile, Path(staging))
                      for arch, app in apps.items()}
            for arch, path in staged.items():
                os.replace(path, release_zip(arch))
    except OSError as e:
        raise BuildError(f"Could not write the release zips: {e}") from e
    return [release_zip(arch) for arch in apps]


# ------------------------------------------------------------------------ commands

def cmd_build(args: argparse.Namespace) -> None:
    app = build(args.arch)
    print(f"\nTest build ready: {app}\n(ad-hoc signed, not notarized, version unchanged)")


def cmd_smoke(args: argparse.Namespace) -> None:
    smoke_test(args.arch, args.timeout)


def cmd_notarize(args: argparse.Namespace) -> None:
    arches = [args.arch] if args.arch else [a for a in ARCHES if dist_app(a).is_dir()]
    if not arches or not all(dist_app(a).is_dir() for a in arches):
        raise BuildError("Nothing to notarize in dist/; run task build / task build-intel first")
    version = read_version()
    for arch in arches:
        built = plistlib.loads((dist_app(arch) / 'Contents' / 'Info.plist').read_bytes())
        built_version = built.get('CFBundleShortVersionString')
        if built_version != version:
            # e.g. left over from a failed release: the updater would compare the
            # wrong number, so rebuild instead of shipping it.
            raise BuildError(f"{dist_app(arch)} is version {built_version}, but "
                             f"{VERSION_FILE} says {version}; rebuild it first")
    identity, profile = credentials()
    zips = sign_notarize_zip_all({arch: dist_app(arch) for arch in arches}, identity, profile)
    print("\nNotarized and zipped: " + ", ".join(str(z) for z in zips))


def cmd_release(args: argparse.Namespace) -> None:
    if host_arch() != 'arm64':
        raise BuildError("release builds arm64 and x86_64, which needs an Apple Silicon Mac")
    project = release_project()
    # Both before touching the version number:
    commit = publish.check_clean_tree()
    identity, profile = credentials()
    project.record.unlink(missing_ok=True)

    old = read_version()
    new = next_version(old)
    # Closing the terminal (SIGHUP) or `kill` (SIGTERM) should roll back too, not
    # only Ctrl-C, so turn them into KeyboardInterrupt while the version is bumped.
    previous = {sig: signal.signal(sig, _interrupt) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        write_version(new)
        print(f"Version {old} -> {new}")
        apps = {arch: build(arch) for arch in ARCHES}
        zips = sign_notarize_zip_all(apps, identity, profile)
        publish.write_record(project, new, commit)
    except BaseException:
        write_version(old)
        print(f"\nRelease failed; {VERSION_FILE} restored to {old}", file=sys.stderr)
        raise
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    print(f"\nRelease {new} ready: " + ", ".join(str(z) for z in zips))
    print(f"Next: git commit -m 'Release {new}' {VERSION_FILE} && git push, "
          "then task publish")


def update_repo() -> str:
    """The GitHub repo the in-app updater checks, from UPDATES_FILE."""
    match = re.search(r"^repo = '([\w.-]+/[\w.-]+)'$", UPDATES_FILE.read_text(), re.M)
    if not match:
        raise BuildError(f"Could not find `repo = 'owner/name'` in {UPDATES_FILE}")
    return match.group(1)


def release_project() -> publish.Project:
    return publish.Project(
        repo=update_repo(), branch=RELEASE_BRANCH, version_file=VERSION_FILE,
        record=RELEASE_RECORD, zips={arch: release_zip(arch) for arch in ARCHES},
        legacy_arch='arm64',
    )


def cmd_publish(args: argparse.Namespace) -> None:
    publish.publish(release_project(), read_version())


def _interrupt(signum: int, _frame: object) -> None:
    raise KeyboardInterrupt(f"received {signal.Signals(signum).name}")


def bundle_app() -> None:
    parser = argparse.ArgumentParser(prog='bundle-app', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command')

    p = sub.add_parser('build', help='test build: no version bump, ad-hoc signed, not notarized')
    p.add_argument('--arch', choices=ARCHES, default=host_arch())
    p.set_defaults(func=cmd_build)

    p = sub.add_parser('smoke', help='launch a built app offline and check it reaches its main loop')
    p.add_argument('--arch', choices=ARCHES, default=host_arch())
    p.add_argument('--timeout', type=float, default=60, help='seconds to wait (default 60)')
    p.set_defaults(func=cmd_smoke)

    p = sub.add_parser('notarize', help='sign, notarize, staple and zip apps already in dist/')
    p.add_argument('--arch', choices=ARCHES, help='default: every arch built in dist/')
    p.set_defaults(func=cmd_notarize)

    p = sub.add_parser('release', help='bump version, build both archs, notarize and zip')
    p.set_defaults(func=cmd_release)

    p = sub.add_parser('publish', help='upload the release zips to a new GitHub release')
    p.set_defaults(func=cmd_publish)

    args = parser.parse_args()
    if args.command is None:  # plain `bundle-app` = test build for this Mac
        args = parser.parse_args(['build'])
    try:
        args.func(args)
    except BuildError as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
