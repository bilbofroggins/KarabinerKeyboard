"""In-app updates: find a newer GitHub release, download it, check it, install it.

One Updater is shared by the update banner and the Help page; ContentPanel owns it.
Network and disk work runs on daemon threads, and the UI reads snapshot() each frame.

Installing hands off to update.sh, which waits for this process to quit, swaps the
bundle (keeping the old one until the new one is in place) and reopens the app. It
leaves a result file that the next launch reads, so a failed swap is still reported.
"""
from __future__ import annotations

import atexit
import contextlib
import logging
import os
import platform
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path

import requests

from src.analytics import track_event
from src.config import config
from src.versions.version import __version__

logger = logging.getLogger(__name__)

REPO = 'bilbofroggins/KarabinerKeyboard'
APP_NAME = 'KarabinerKeyboard'
BUNDLE_ID = 'com.patcunniff.karabinerkeyboard'
TEAM_ID = 'GD76CFHAZT'
# Signed with our Developer ID; the same terms as the app's designated requirement.
SIGNING_REQUIREMENT = (
    f'identifier "{BUNDLE_ID}" and anchor apple generic'
    ' and certificate 1[field.1.2.840.113635.100.6.2.6]'
    ' and certificate leaf[field.1.2.840.113635.100.6.1.13]'
    f' and certificate leaf[subject.OU] = "{TEAM_ID}"'
)
# Release assets by architecture (see karabinerkeyboard/publish.py).
ASSETS = {'arm64': f'{APP_NAME}-arm.zip', 'x86_64': f'{APP_NAME}-intel.zip'}
LEGACY_ASSET = f'{APP_NAME}.zip'  # an arm64 copy, for updaters older than 0.1.11
HTTP_TIMEOUT = (10, 30)  # connect, read (seconds)
TOOL_TIMEOUT = 120  # seconds for codesign, spctl and ditto

CPU_TYPES = {0x01000007: 'x86_64', 0x0100000C: 'arm64'}


class State(Enum):
    IDLE = 'idle'  # not checked yet, or the check failed (kept quiet: offline is normal)
    CHECKING = 'checking'
    UP_TO_DATE = 'up_to_date'
    AVAILABLE = 'available'
    DOWNLOADING = 'downloading'
    VERIFYING = 'verifying'
    RESTARTING = 'restarting'  # update.sh is waiting for us to quit
    FAILED = 'failed'


@dataclass(frozen=True)
class Snapshot:
    state: State
    latest: str | None = None  # tag of the newer release, if there is one
    progress: float | None = None  # 0..1 while downloading, when the size is known
    error: str | None = None


class UpdateError(Exception):
    """An update step failed; the message is shown to the user."""


class Cancelled(Exception):
    pass


def update_log_path() -> Path:
    return Path(config.app_config_dir) / 'update.log'


def result_path() -> Path:
    return Path(config.app_config_dir) / 'update-result'


def log_update(message: str, level: int = logging.INFO) -> None:
    """Log to app.log and to update.log, which update.sh appends to as well."""
    logger.log(level, message)
    try:
        path = update_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'a') as f:
            f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}\n")
    except OSError as e:
        logger.warning("Could not write %s: %s", update_log_path(), e)


def parse_version(text: str | None) -> tuple[int, ...] | None:
    """'0.1.13' or 'v0.1.13' -> (0, 1, 13). None for anything else, e.g. '0.2.0-rc1'."""
    match = re.fullmatch(r'v?(\d+(?:\.\d+)*)', (text or '').strip())
    return tuple(int(part) for part in match.group(1).split('.')) if match else None


def is_newer(candidate: tuple[int, ...], current: tuple[int, ...]) -> bool:
    width = max(len(candidate), len(current))
    pad = lambda v: v + (0,) * (width - len(v))  # noqa: E731
    return pad(candidate) > pad(current)


def machine() -> str:
    """The architecture of this process ('x86_64' under Rosetta)."""
    return 'arm64' if platform.machine() in ('arm64', 'aarch64') else platform.machine()


def pick_asset(assets: list[dict], arch: str) -> dict:
    """The release asset built for arch; never another architecture's build."""
    by_name = {a.get('name'): a for a in assets}
    wanted = ASSETS.get(arch)
    if wanted is None:
        raise UpdateError(f"No builds for this Mac's architecture ({arch})")
    if wanted in by_name:
        return by_name[wanted]
    if arch == 'arm64' and LEGACY_ASSET in by_name:
        return by_name[LEGACY_ASSET]
    kind = 'Intel' if arch == 'x86_64' else 'Apple Silicon'
    raise UpdateError(f"This release has no {kind} build")


def macho_archs(path: Path) -> set[str]:
    """CPU types in a Mach-O file. Read directly because lipo needs the Xcode tools."""
    try:
        with open(path, 'rb') as f:
            head = f.read(4096)
    except OSError as e:
        raise UpdateError(f"Can't read the downloaded app's program: {e}") from e
    if len(head) < 8:
        return set()
    magic = struct.unpack('>I', head[:4])[0]
    if magic in (0xCAFEBABE, 0xCAFEBABF):  # universal; entries are 20 or 32 bytes
        step = 20 if magic == 0xCAFEBABE else 32
        count = struct.unpack('>I', head[4:8])[0]
        cpus = [struct.unpack('>I', head[8 + i * step:12 + i * step])[0]
                for i in range(count) if 12 + i * step <= len(head)]
    elif magic == 0xCFFAEDFE:  # 64-bit, little-endian
        cpus = [struct.unpack('<I', head[4:8])[0]]
    else:
        return set()
    return {CPU_TYPES.get(cpu, hex(cpu)) for cpu in cpus}


def running_bundle() -> Path | None:
    """The .app this process runs from, or None when running from source.

    Raises UpdateError when macOS would not let the bundle be replaced.
    """
    if not getattr(sys, 'frozen', False):
        return None
    try:
        bundle = Path(sys.executable).resolve().parents[2]  # .app/Contents/MacOS/<exe>
        writable = os.access(bundle.parent, os.W_OK)
    except (OSError, RuntimeError, IndexError) as e:
        raise UpdateError(f"Can't find the app bundle (running {sys.executable}): {e}") from e
    if bundle.suffix != '.app':
        raise UpdateError(f"Can't find the app bundle (running {sys.executable})")
    if '/AppTranslocation/' in str(bundle):
        raise UpdateError("macOS is running this copy from a temporary location. "
                          "Move it to Applications, open it from there and try again.")
    if not writable:
        raise UpdateError(f"No permission to replace the app in {bundle.parent}")
    return bundle


def installer_script() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parents[1] / 'Resources' / 'Scripts' / 'update.sh'
    return Path(__file__).with_name('update.sh')


def _tool(args: list[str], what: str) -> None:
    """Run a macOS tool; UpdateError naming the check if it fails."""
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=TOOL_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise UpdateError(f"{what}: {e}") from e
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        log_update(f"{' '.join(args)} failed: {(result.stderr or result.stdout).strip()}",
                   logging.ERROR)
        raise UpdateError(f"{what}: {detail[-1] if detail else 'exit ' + str(result.returncode)}")


def extract(zip_path: Path, into: Path) -> Path:
    """Unpack the release zip; it must hold exactly KarabinerKeyboard.app."""
    _tool(['ditto', '-x', '-k', str(zip_path), str(into)], "Couldn't unpack the download")
    top = sorted(p.name for p in into.iterdir())
    if top != [f'{APP_NAME}.app']:
        raise UpdateError(f"The download holds {', '.join(top) or 'nothing'}, "
                          f"not {APP_NAME}.app")
    return into / f'{APP_NAME}.app'


def verify(app: Path, version: str, arch: str) -> None:
    """Check the unpacked app is ours, signed, notarized, the right version and arch.

    Files fetched with requests have no quarantine flag, so Gatekeeper would never
    look at this app; these checks stand in for it.
    """
    try:
        with open(app / 'Contents' / 'Info.plist', 'rb') as f:
            info = plistlib.load(f)
    except (OSError, plistlib.InvalidFileException, ValueError) as e:
        raise UpdateError(f"The downloaded app has no readable Info.plist: {e}") from e
    if info.get('CFBundleIdentifier') != BUNDLE_ID:
        raise UpdateError(f"The downloaded app is {info.get('CFBundleIdentifier')}, "
                          f"not {BUNDLE_ID}")
    found = info.get('CFBundleShortVersionString')
    if parse_version(found) != parse_version(version):
        raise UpdateError(f"The download is version {found}, expected {version}")
    exe = app / 'Contents' / 'MacOS' / str(info.get('CFBundleExecutable', APP_NAME))
    archs = macho_archs(exe)
    if arch not in archs:
        raise UpdateError(f"The download is built for {', '.join(sorted(archs)) or 'nothing'}, "
                          f"not {arch}")
    _tool(['codesign', '--verify', '--deep', '--strict', f'-R={SIGNING_REQUIREMENT}', str(app)],
          "The download's signature is not valid")
    _tool(['spctl', '--assess', '--type', 'exec', str(app)],
          "macOS Gatekeeper rejected the download")


def download(url: str, size: int | None, dest: Path, cancel: threading.Event,
             on_progress: Callable[[float | None], None]) -> None:
    """Stream url to dest via a .part file, checking cancel between chunks."""
    part = dest.with_name(dest.name + '.part')
    done = 0
    try:
        with requests.get(url, stream=True, timeout=HTTP_TIMEOUT) as response:
            response.raise_for_status()
            total = size or int(response.headers.get('Content-Length') or 0) or None
            with open(part, 'wb') as f:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if cancel.is_set():
                        raise Cancelled
                    f.write(chunk)
                    done += len(chunk)
                    on_progress(min(done / total, 1.0) if total else None)
    except requests.RequestException as e:
        raise UpdateError(f"Download failed: {e}") from e
    except OSError as e:
        raise UpdateError(f"Couldn't save the download: {e}") from e
    if size and done != size:
        raise UpdateError(f"Download incomplete: got {done} of {size} bytes")
    part.rename(dest)


class Updater:
    def __init__(self, check: bool = True) -> None:
        self._lock = threading.Lock()
        self._snapshot = Snapshot(State.IDLE)
        self._release: dict | None = None  # newer release from GitHub, if any
        self._cancel = threading.Event()
        self._busy = False  # a check or install thread is running
        self._work_dir: Path | None = None  # temp dir of an install in progress
        self.dismissed = False  # banner closed for this session
        atexit.register(self._remove_work_dir)
        self._read_previous_result()
        if check:
            self.check()

    # --- read by the UI ---------------------------------------------------------

    def snapshot(self) -> Snapshot:
        with self._lock:
            return self._snapshot

    @property
    def can_install(self) -> bool:
        snap = self.snapshot()
        return self._release is not None and snap.state in (State.AVAILABLE, State.FAILED)

    @property
    def restart_requested(self) -> bool:
        """True once update.sh is waiting for the app to quit."""
        return self.snapshot().state == State.RESTARTING

    # --- actions ----------------------------------------------------------------

    def check(self) -> None:
        """Look for a newer release in the background (one GitHub API call)."""
        with self._lock:
            if self._busy:
                return
            self._busy = True
            if self._snapshot.state != State.FAILED:
                self._snapshot = Snapshot(State.CHECKING)
        threading.Thread(target=self._check, daemon=True, name='update-check').start()

    def install(self) -> None:
        """Download, verify and install the newer release, then restart."""
        with self._lock:
            if self._busy or self._release is None:
                return
            if self._snapshot.state not in (State.AVAILABLE, State.FAILED):
                return
            self._busy = True
            self._cancel.clear()
            release = self._release
            self._snapshot = Snapshot(State.DOWNLOADING, latest=release['tag_name'])
        self.dismissed = False
        threading.Thread(target=self._install, args=(release,), daemon=True,
                         name='update-install').start()

    def cancel(self) -> None:
        self._cancel.set()

    def dismiss(self) -> None:
        self.dismissed = True

    @staticmethod
    def open_log() -> None:
        path = update_log_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            subprocess.Popen(['open', '-t', str(path)], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            logger.error("Could not open %s: %s", path, e)

    # --- workers ----------------------------------------------------------------

    def _set(self, state: State, **fields) -> None:
        with self._lock:
            latest = self._release['tag_name'] if self._release else None
            self._snapshot = Snapshot(state, **{'latest': latest, **fields})

    def _check(self) -> None:
        try:
            release = self._fetch_newer_release()
        except Exception as e:  # noqa: BLE001 -- a failed check is never shown
            log_update(f"Update check failed: {type(e).__name__}: {e}", logging.WARNING)
            with self._lock:
                if self._snapshot.state == State.CHECKING:
                    self._snapshot = Snapshot(State.IDLE)
                self._busy = False
            return
        with self._lock:
            self._release = release
            if self._snapshot.state == State.FAILED:  # keep the previous launch's failure
                latest = release['tag_name'] if release else None
                self._snapshot = Snapshot(State.FAILED, latest=latest,
                                          error=self._snapshot.error)
            elif release is None:
                self._snapshot = Snapshot(State.UP_TO_DATE)
            else:
                self._snapshot = Snapshot(State.AVAILABLE, latest=release['tag_name'])
            self._busy = False

    @staticmethod
    def _fetch_newer_release() -> dict | None:
        response = requests.get(f'https://api.github.com/repos/{REPO}/releases/latest',
                                headers={'Accept': 'application/vnd.github+json'},
                                timeout=HTTP_TIMEOUT)
        response.raise_for_status()
        release = response.json()
        tag = release.get('tag_name') if isinstance(release, dict) else None
        if not isinstance(tag, str):
            raise ValueError(f"no tag_name in the GitHub response: {str(release)[:200]}")
        latest, current = parse_version(tag), parse_version(__version__)
        if latest is None or current is None:
            log_update(f"Ignoring release {tag!r} (running {__version__}): "
                       "not a plain version number", logging.WARNING)
            return None
        if not is_newer(latest, current):
            return None
        log_update(f"Version {tag} is available (running {__version__})")
        return release

    def _install(self, release: dict) -> None:
        tag = release['tag_name']
        arch = machine()
        handed_off = False
        work = Path(tempfile.mkdtemp(prefix='kbk-update-'))
        self._work_dir = work
        try:
            bundle = running_bundle()
            asset = pick_asset(release.get('assets', []), arch)
            log_update(f"Downloading {tag} for {arch}: {asset['browser_download_url']}")
            track_event("update_started")
            zip_path = work / asset['name']
            download(asset['browser_download_url'], asset.get('size'), zip_path, self._cancel,
                     lambda p: self._set(State.DOWNLOADING, progress=p))
            if self._cancel.is_set():
                raise Cancelled
            self._set(State.VERIFYING)
            app = extract(zip_path, work / 'unpacked')
            verify(app, tag, arch)
            log_update(f"Verified {app}")
            if self._cancel.is_set():
                raise Cancelled
            if bundle is None:
                raise UpdateError(f"Running from source: {tag} downloaded and checked, "
                                  "but only the packaged app can install it")
            self._launch_installer(bundle, app, tag, work)
            handed_off = True
            self._work_dir = None  # update.sh deletes it
            self._set(State.RESTARTING)
        except Cancelled:
            log_update(f"Update to {tag} cancelled")
            self._set(State.AVAILABLE)
        except UpdateError as e:
            log_update(f"Update to {tag} failed: {e}", logging.ERROR)
            self._set(State.FAILED, error=str(e))
        except Exception as e:  # noqa: BLE001 -- show it rather than kill the thread silently
            logger.exception("Update to %s failed", tag)
            log_update(f"Update to {tag} failed: {type(e).__name__}: {e}", logging.ERROR)
            self._set(State.FAILED, error=f"Unexpected error: {e}")
        finally:
            if not handed_off:
                self._remove_work_dir()
            with self._lock:
                self._busy = False

    @staticmethod
    def _launch_installer(bundle: Path, app: Path, tag: str, work: Path) -> None:
        """Start update.sh from the temp dir; it waits for this process to exit."""
        source = installer_script()
        script = work / 'update.sh'
        try:
            shutil.copy2(source, script)
            subprocess.Popen(
                ['/bin/bash', str(script), str(os.getpid()), str(bundle), str(app), tag,
                 str(result_path()), str(update_log_path()), str(work)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,  # keep running after the app quits
            )
        except OSError as e:
            raise UpdateError(f"Couldn't start the installer ({source}): {e}") from e
        log_update(f"Started update.sh to replace {bundle} with {tag}; quitting")

    def _remove_work_dir(self) -> None:
        work, self._work_dir = self._work_dir, None
        if work is None:
            return
        try:
            shutil.rmtree(work)
        except OSError as e:
            logger.warning("Could not remove %s: %s", work, e)

    def _read_previous_result(self) -> None:
        """Report what update.sh did after the last launch quit."""
        path = result_path()
        try:
            text = path.read_text()
        except FileNotFoundError:
            return
        except OSError as e:
            logger.warning("Could not read %s: %s", path, e)
            return
        with contextlib.suppress(OSError):
            path.unlink()
        fields = dict(line.split('=', 1) for line in text.splitlines() if '=' in line)
        version = fields.get('version', '?')
        if fields.get('status') == 'ok':
            if parse_version(version) == parse_version(__version__):
                track_event("update_completed")
            return
        if fields.get('status') == 'failed':
            reason = fields.get('reason') or 'unknown error'
            self._snapshot = Snapshot(State.FAILED,
                                      error=f"Version {version} didn't install: {reason}")

