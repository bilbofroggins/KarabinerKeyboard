"""The in-app updater (src/versions/updater.py) and its installer script (update.sh)."""
import os
import plistlib
import shutil
import struct
import subprocess
import threading
from pathlib import Path

import pytest

from src.versions import updater as up
from src.versions.updater import State, UpdateError, Updater

ROOT = Path(__file__).resolve().parents[1]
UPDATE_SH = ROOT / 'src' / 'versions' / 'update.sh'
RELEASE_ZIP = ROOT / 'KarabinerKeyboard-arm.zip'  # left by `task release`; not in git


# --- versions and assets ----------------------------------------------------------

@pytest.mark.parametrize('text, expected', [
    ('0.1.13', (0, 1, 13)),
    ('v0.2.0', (0, 2, 0)),
    ('0.02.0', (0, 2, 0)),
    (' 1.0 ', (1, 0)),
    ('0.2.0-rc1', None),
    ('latest', None),
    ('', None),
    (None, None),
])
def test_parse_version(text, expected):
    assert up.parse_version(text) == expected


def test_is_newer_pads_with_zeros():
    assert up.is_newer((0, 1, 14), (0, 1, 13))
    assert up.is_newer((0, 2), (0, 1, 13))
    assert not up.is_newer((0, 1, 13), (0, 1, 13, 0))
    assert not up.is_newer((0, 1), (0, 1, 0))


def _asset(name):
    return {'name': name, 'browser_download_url': f'https://example.invalid/{name}', 'size': 1}


def test_pick_asset_by_architecture():
    assets = [_asset(n) for n in ('KarabinerKeyboard-arm.zip', 'KarabinerKeyboard-intel.zip',
                                  'KarabinerKeyboard.zip')]
    assert up.pick_asset(assets, 'arm64')['name'] == 'KarabinerKeyboard-arm.zip'
    assert up.pick_asset(assets, 'x86_64')['name'] == 'KarabinerKeyboard-intel.zip'


def test_legacy_zip_only_for_arm():
    legacy_only = [_asset('KarabinerKeyboard.zip')]
    assert up.pick_asset(legacy_only, 'arm64')['name'] == 'KarabinerKeyboard.zip'
    with pytest.raises(UpdateError, match='no Intel build'):
        up.pick_asset(legacy_only, 'x86_64')
    with pytest.raises(UpdateError):
        up.pick_asset([], 'arm64')


def test_macho_archs(tmp_path):
    assert up.macho_archs(Path('/bin/ls')) >= {'arm64', 'x86_64'}  # universal
    thin = tmp_path / 'thin'
    thin.write_bytes(struct.pack('<II', 0xFEEDFACF, 0x01000007) + bytes(24))
    assert up.macho_archs(thin) == {'x86_64'}
    text = tmp_path / 'script'
    text.write_text('#!/bin/sh\n')
    assert up.macho_archs(text) == set()
    with pytest.raises(UpdateError):
        up.macho_archs(tmp_path / 'missing')


# --- checking -----------------------------------------------------------------------

class FakeResponse:
    def __init__(self, payload=None, status=200):
        self.payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise up.requests.HTTPError(f'{self.status_code} error')

    def json(self):
        return self.payload


def _release(tag):
    return {'tag_name': tag, 'assets': [_asset('KarabinerKeyboard-arm.zip')]}


@pytest.fixture
def no_telemetry(monkeypatch):
    events = []
    monkeypatch.setattr(up, 'track_event', events.append)
    return events


def _checked(monkeypatch, response):
    def fake_get(*args, **kwargs):
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr(up.requests, 'get', fake_get)
    monkeypatch.setattr(up, '__version__', '0.1.13')
    updater = Updater(check=False)
    updater._check()  # what check() runs on its thread
    return updater


def test_newer_release_is_available(monkeypatch, no_telemetry):
    updater = _checked(monkeypatch, FakeResponse(_release('0.1.14')))
    snap = updater.snapshot()
    assert (snap.state, snap.latest) == (State.AVAILABLE, '0.1.14')
    assert updater.can_install


@pytest.mark.parametrize('tag', ['0.1.13', '0.1.12', '0.2.0-rc1', 'nightly'])
def test_same_older_or_odd_tags_are_not_offered(monkeypatch, no_telemetry, tag):
    updater = _checked(monkeypatch, FakeResponse(_release(tag)))
    assert updater.snapshot().state == State.UP_TO_DATE
    assert not updater.can_install


@pytest.mark.parametrize('response', [
    up.requests.ConnectionError('offline'),
    FakeResponse({'message': 'API rate limit exceeded'}, status=403),
    FakeResponse({'message': 'no tag here'}),
])
def test_failed_check_is_silent(monkeypatch, no_telemetry, response):
    updater = _checked(monkeypatch, response)
    assert updater.snapshot() == up.Snapshot(State.IDLE)
    assert 'Update check failed' in up.update_log_path().read_text()


# --- the result update.sh leaves for the next launch -------------------------------------

def test_previous_failure_is_shown_and_retry_offered(monkeypatch, no_telemetry):
    path = up.result_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('status=failed\nversion=0.1.14\nreason=could not move the old app aside\n')
    updater = _checked(monkeypatch, FakeResponse(_release('0.1.14')))
    snap = updater.snapshot()
    assert snap.state == State.FAILED
    assert snap.error == "Version 0.1.14 didn't install: could not move the old app aside"
    assert snap.latest == '0.1.14' and updater.can_install
    assert not path.exists()


def test_previous_success_is_reported_once(monkeypatch, no_telemetry):
    monkeypatch.setattr(up, '__version__', '0.1.14')
    path = up.result_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('status=ok\nversion=0.1.14\nreason=\n')
    Updater(check=False)
    assert no_telemetry == ['update_completed']
    assert not path.exists()
    Updater(check=False)
    assert no_telemetry == ['update_completed']


# --- installing (download mocked) ------------------------------------------------------

def _install_with(monkeypatch, fake_download, release=None, bundle=None):
    monkeypatch.setattr(up, '__version__', '0.1.12')
    monkeypatch.setattr(up, 'machine', lambda: 'arm64')
    monkeypatch.setattr(up, 'download', fake_download)
    monkeypatch.setattr(up, 'running_bundle', lambda: bundle)
    release = release or _release('0.1.13')
    updater = Updater(check=False)
    updater._release = release
    updater._snapshot = up.Snapshot(State.AVAILABLE, latest=release['tag_name'])
    return updater, release


def test_download_failure_is_shown_and_temp_dir_removed(monkeypatch, no_telemetry):
    seen = []

    def failing(url, size, dest, cancel, on_progress):
        seen.append(dest.parent)
        raise UpdateError('Download failed: 503 Service Unavailable')

    updater, release = _install_with(monkeypatch, failing)
    updater._install(release)
    snap = updater.snapshot()
    assert snap.state == State.FAILED and '503' in (snap.error or '')
    assert updater.can_install  # Retry
    assert not seen[0].exists()
    assert no_telemetry == ['update_started']


def test_cancel_returns_to_available(monkeypatch, no_telemetry):
    def cancelled(url, size, dest, cancel, on_progress):
        on_progress(0.5)
        cancel.set()
        raise up.Cancelled

    updater, release = _install_with(monkeypatch, cancelled)
    updater._install(release)
    assert updater.snapshot().state == State.AVAILABLE


def test_install_runs_on_a_daemon_thread(monkeypatch, no_telemetry):
    started = threading.Event()
    go = threading.Event()

    def slow(url, size, dest, cancel, on_progress):
        started.set()
        go.wait(5)
        raise UpdateError('stop here')

    updater, release = _install_with(monkeypatch, slow)
    updater.install()
    assert started.wait(5)
    threads = [t for t in threading.enumerate() if t.name == 'update-install']
    assert threads and all(t.daemon for t in threads)
    updater.install()  # ignored while one is running
    assert len([t for t in threading.enumerate() if t.name == 'update-install']) == 1
    go.set()
    threads[0].join(5)
    assert updater.snapshot().state == State.FAILED


def test_intel_never_gets_the_arm_build(monkeypatch, no_telemetry):
    def must_not_download(*args):
        raise AssertionError('downloaded')

    updater, release = _install_with(monkeypatch, must_not_download,
                            release={'tag_name': '0.1.13',
                                     'assets': [_asset('KarabinerKeyboard.zip'),
                                                _asset('KarabinerKeyboard-arm.zip')]})
    monkeypatch.setattr(up, 'machine', lambda: 'x86_64')
    updater._install(release)
    snap = updater.snapshot()
    assert snap.state == State.FAILED and 'no Intel build' in (snap.error or '')


needs_release_zip = pytest.mark.skipif(not RELEASE_ZIP.exists(),
                                       reason='run `task release` to get a signed zip')


def _copy_zip(url, size, dest, cancel, on_progress):
    shutil.copyfile(RELEASE_ZIP, dest)
    on_progress(1.0)


def _release_zip_version(tmp_path):
    app = up.extract(RELEASE_ZIP, tmp_path / 'unpacked')
    with open(app / 'Contents' / 'Info.plist', 'rb') as f:
        return app, plistlib.load(f)['CFBundleShortVersionString']


@needs_release_zip
def test_real_release_zip_verifies(tmp_path):
    app, version = _release_zip_version(tmp_path)
    up.verify(app, version, 'arm64')
    with pytest.raises(UpdateError, match='expected 9.9.9'):
        up.verify(app, '9.9.9', 'arm64')
    with pytest.raises(UpdateError, match='not x86_64'):
        up.verify(app, version, 'x86_64')
    (app / 'Contents' / 'MacOS' / 'extra').write_text('tampered')
    with pytest.raises(UpdateError, match='signature'):
        up.verify(app, version, 'arm64')


@needs_release_zip
def test_full_install_from_source_stops_before_installing(monkeypatch, no_telemetry, tmp_path):
    _, version = _release_zip_version(tmp_path)
    updater, release = _install_with(monkeypatch, _copy_zip, release=_release(version))
    updater._install(release)
    snap = updater.snapshot()
    assert snap.state == State.FAILED and 'Running from source' in (snap.error or '')


@needs_release_zip
def test_full_install_hands_off_to_update_sh(monkeypatch, no_telemetry, tmp_path):
    _, version = _release_zip_version(tmp_path)
    launched = []
    monkeypatch.setattr(Updater, '_launch_installer',
                        staticmethod(lambda *args: launched.append(args)))
    bundle = tmp_path / 'Applications' / 'KarabinerKeyboard.app'
    updater, release = _install_with(monkeypatch, _copy_zip, release=_release(version), bundle=bundle)
    updater._install(release)
    assert updater.snapshot().state == State.RESTARTING and updater.restart_requested
    (target, app, tag, work), = launched
    assert (target, tag) == (bundle, version)
    assert work.exists()  # left for update.sh to delete
    shutil.rmtree(work)


# --- update.sh -------------------------------------------------------------------------

def _fake_app(path: Path, marker: str) -> Path:
    """An ad-hoc signed bundle whose Resources/marker says which copy it is."""
    (path / 'Contents' / 'MacOS').mkdir(parents=True)
    (path / 'Contents' / 'Resources').mkdir()
    shutil.copy('/usr/bin/true', path / 'Contents' / 'MacOS' / 'fake')
    with open(path / 'Contents' / 'Info.plist', 'wb') as f:
        plistlib.dump({'CFBundleExecutable': 'fake', 'CFBundleIdentifier': 'test.fake'}, f)
    (path / 'Contents' / 'Resources' / 'marker').write_text(marker)
    subprocess.run(['codesign', '-s', '-', '--force', str(path)], check=True,
                   capture_output=True)
    return path


class Swap:
    """Old app in Applications/, new app in a temp dir, and a way to run update.sh."""

    def __init__(self, tmp_path: Path) -> None:
        self.apps = tmp_path / 'Applications'
        self.app = _fake_app(self.apps / 'KarabinerKeyboard.app', 'old')
        self.work = tmp_path / 'kbk-update-x'
        self.new = _fake_app(self.work / 'unpacked' / 'KarabinerKeyboard.app', 'new')
        self.result = tmp_path / 'update-result'
        self.log = tmp_path / 'update.log'

    def run(self, pid: int | None = None, target: Path | None = None,
            env: dict[str, str] | None = None) -> tuple[int, dict[str, str]]:
        if pid is None:  # a process that has already exited
            done = subprocess.Popen(['true'])
            done.wait()
            pid = done.pid
        proc = subprocess.run(
            ['/bin/bash', str(UPDATE_SH), str(pid), str(target or self.app), str(self.new),
             '0.1.14', str(self.result), str(self.log), str(self.work)],
            env={**os.environ, 'KBK_UPDATE_NO_OPEN': '1', **(env or {})}, timeout=60)
        fields = dict(line.split('=', 1) for line in self.result.read_text().splitlines())
        return proc.returncode, fields


@pytest.fixture
def swap(tmp_path):
    return Swap(tmp_path)


def _marker(app: Path) -> str:
    return (app / 'Contents' / 'Resources' / 'marker').read_text()


def test_update_sh_swaps_and_cleans_up(swap):
    code, fields = swap.run()
    assert code == 0 and fields['status'] == 'ok' and fields['version'] == '0.1.14'
    assert _marker(swap.app) == 'new'
    assert sorted(p.name for p in swap.apps.iterdir()) == ['KarabinerKeyboard.app']
    assert not swap.work.exists()
    assert 'installed 0.1.14' in swap.log.read_text()


def test_update_sh_waits_for_the_app_to_quit(swap):
    app_process = subprocess.Popen(['sleep', '1'])
    # Reap it when it exits, as launchd does for the real app; a zombie still answers kill -0.
    threading.Thread(target=app_process.wait, daemon=True).start()
    code, fields = swap.run(pid=app_process.pid)
    assert code == 0 and fields['status'] == 'ok'
    assert app_process.poll() is not None


def test_update_sh_gives_up_if_the_app_keeps_running(swap):
    code, fields = swap.run(pid=os.getpid(), env={'KBK_UPDATE_WAIT': '1'})
    assert code == 1 and 'did not quit' in fields['reason']
    assert _marker(swap.app) == 'old'
    assert not swap.work.exists()


def test_update_sh_keeps_the_old_app_if_the_copy_is_broken(swap):
    (swap.new / 'Contents' / 'MacOS' / 'extra').write_text('tampered')
    code, fields = swap.run()
    assert code == 1 and 'signature' in fields['reason']
    assert _marker(swap.app) == 'old'
    assert sorted(p.name for p in swap.apps.iterdir()) == ['KarabinerKeyboard.app']


def test_update_sh_rolls_back_if_the_new_app_cannot_be_moved_in(swap, tmp_path):
    shims = tmp_path / 'shims'
    shims.mkdir()
    (shims / 'mv').write_text('#!/bin/bash\n[[ $1 == *.app.new ]] && exit 1\nexec /bin/mv "$@"\n')
    (shims / 'mv').chmod(0o755)
    code, fields = swap.run(env={'PATH': f"{shims}:{os.environ['PATH']}"})
    assert code == 1 and 'could not move the new app into place' in fields['reason']
    assert _marker(swap.app) == 'old'
    assert sorted(p.name for p in swap.apps.iterdir()) == ['KarabinerKeyboard.app']
    assert 'put the old app back' in swap.log.read_text()


def test_update_sh_refuses_a_path_that_is_not_an_app(swap, tmp_path):
    code, fields = swap.run(target=tmp_path / 'Applications')
    assert code == 1 and 'not an app bundle' in fields['reason']
    assert _marker(swap.app) == 'old'
