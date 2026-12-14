"""The build and release tools in karabinerkeyboard/ (no building, signing or uploading)."""
import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from karabinerkeyboard import builder, publish
from karabinerkeyboard.util import BuildError, macho_archs


@pytest.mark.parametrize('version, bump, expected', [
    ('0.1.13', 'patch', '0.1.14'),
    ('0.1.13', 'minor', '0.2.0'),
    ('0.1.13', 'major', '1.0.0'),
    ('0.9.9', 'minor', '0.10.0'),
    ('1.2', 'patch', '1.2.1'),
    ('1.2.3.4', 'minor', '1.3.0.0'),
])
def test_next_version(version: str, bump: str, expected: str) -> None:
    assert builder.next_version(version, bump) == expected


@pytest.mark.parametrize('version, bump', [('0.2.0-rc1', 'patch'), ('v0.1.13', 'patch'),
                                           ('0.1.13', 'build')])
def test_next_version_refuses(version: str, bump: str) -> None:
    with pytest.raises(BuildError):
        builder.next_version(version, bump)


def test_build_python_version_must_be_exact(tmp_path: Path, monkeypatch) -> None:
    pin = tmp_path / '.python-version'
    monkeypatch.setattr(builder, 'PYTHON_VERSION_FILE', pin)
    pin.write_text('3.11.18\n')
    assert builder.build_python_version() == '3.11.18'
    pin.write_text('3.11\n')
    with pytest.raises(BuildError, match='exact'):
        builder.build_python_version()


def test_repo_pins_an_exact_build_python() -> None:
    assert builder.build_python_version()


def test_macho_archs_reports_unreadable_files(tmp_path: Path) -> None:
    not_a_binary = tmp_path / 'notes.txt'
    not_a_binary.write_text('hello')
    with pytest.raises(BuildError, match='lipo'):
        macho_archs(not_a_binary)


# ------------------------------------------------------- signing, notarizing, zipping

@pytest.fixture
def fake_signing(tmp_path: Path, monkeypatch) -> list[str]:
    """Stand-ins for signing, smoke-testing and notarizing; returns the call log."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'dist').mkdir()
    calls: list[str] = []

    def sign_and_smoke_test(app: Path, arch: str, identity: str) -> None:
        calls.append(f'sign {arch}')

    def notarize_and_zip(app: Path, arch: str, profile: str, staging: Path) -> Path:
        calls.append(f'notarize {arch}')
        zip_path = staging / builder.release_zip(arch).name
        zip_path.write_text(f'new {arch}')
        return zip_path

    monkeypatch.setattr(builder, 'sign_and_smoke_test', sign_and_smoke_test)
    monkeypatch.setattr(builder, 'notarize_and_zip', notarize_and_zip)
    return calls


def _apps() -> dict[str, Path]:
    return {arch: Path('dist') / arch / 'KarabinerKeyboard.app' for arch in builder.ARCHES}


def test_every_app_is_signed_and_started_before_any_is_notarized(fake_signing) -> None:
    builder.sign_notarize_zip_all(_apps(), 'identity', 'profile')
    assert fake_signing == ['sign arm64', 'sign x86_64', 'notarize arm64', 'notarize x86_64']


def test_zips_reach_the_repo_root_only_after_before_move(fake_signing) -> None:
    for arch in builder.ARCHES:
        builder.release_zip(arch).write_text(f'old {arch}')
    seen = {}

    def before_move(staged: dict[str, Path]) -> None:
        seen.update({arch: path.read_text() for arch, path in staged.items()})
        assert all(builder.release_zip(arch).read_text() == f'old {arch}'
                   for arch in builder.ARCHES)

    zips = builder.sign_notarize_zip_all(_apps(), 'identity', 'profile', before_move)
    assert seen == {arch: f'new {arch}' for arch in builder.ARCHES}
    assert [z.read_text() for z in zips] == [f'new {arch}' for arch in builder.ARCHES]


def test_a_failing_before_move_leaves_the_old_zips(fake_signing) -> None:
    for arch in builder.ARCHES:
        builder.release_zip(arch).write_text(f'old {arch}')

    def before_move(staged: dict[str, Path]) -> None:
        raise BuildError('cannot record')

    with pytest.raises(BuildError, match='cannot record'):
        builder.sign_notarize_zip_all(_apps(), 'identity', 'profile', before_move)
    assert [builder.release_zip(a).read_text() for a in builder.ARCHES] == \
        [f'old {arch}' for arch in builder.ARCHES]


def test_record_has_the_final_names_and_the_staged_checksums(tmp_path: Path,
                                                            monkeypatch) -> None:
    project = builder.release_project()
    project = publish.Project(**{**project.__dict__, 'record': tmp_path / 'release.json'})
    monkeypatch.setattr(publish, '_dirty_files',
                        lambda: [f" M {project.version_file.as_posix()}"])
    staged = {}
    for arch in builder.ARCHES:
        staged[arch] = tmp_path / f'{arch}.zip'
        staged[arch].write_bytes(arch.encode())

    publish.write_record(project, '0.1.14', 'abc123', staged)

    record = json.loads(project.record.read_text())
    assert record['version'] == '0.1.14' and record['commit'] == 'abc123'
    assert record['zips'] == {
        'arm64': {'file': 'KarabinerKeyboard-arm.zip',
                  'sha256': hashlib.sha256(b'arm64').hexdigest()},
        'x86_64': {'file': 'KarabinerKeyboard-intel.zip',
                   'sha256': hashlib.sha256(b'x86_64').hexdigest()},
    }


# --------------------------------------------------------------- release branch check

def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.com',
         '-c', 'init.defaultBranch=main', *args],
        cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def clone(tmp_path: Path, monkeypatch) -> Path:
    """A clone of a local 'origin' with one commit on main; the current directory."""
    origin = tmp_path / 'origin.git'
    _git(tmp_path, 'init', '--bare', str(origin))
    work = tmp_path / 'work'
    _git(tmp_path, 'clone', '--quiet', str(origin), str(work))
    _git(work, 'commit', '--quiet', '--allow-empty', '-m', 'first')
    _git(work, 'push', '--quiet', 'origin', 'HEAD:main')
    monkeypatch.chdir(work)
    monkeypatch.setattr(publish, '_check_origin', lambda repo: None)
    return work


def test_release_branch_up_to_date_or_ahead_is_fine(clone: Path) -> None:
    project = builder.release_project()
    publish.check_release_branch(project)
    _git(clone, 'commit', '--quiet', '--allow-empty', '-m', 'not pushed yet')
    publish.check_release_branch(project)


def test_release_branch_behind_origin_is_refused(clone: Path, tmp_path: Path) -> None:
    other = tmp_path / 'other'
    _git(tmp_path, 'clone', '--quiet', str(tmp_path / 'origin.git'), str(other))
    _git(other, 'commit', '--quiet', '--allow-empty', '-m', 'someone else')
    _git(other, 'push', '--quiet', 'origin', 'main')
    with pytest.raises(BuildError, match='git pull'):
        publish.check_release_branch(builder.release_project())


def test_release_from_another_branch_is_refused(clone: Path) -> None:
    _git(clone, 'switch', '--quiet', '-c', 'feature')
    with pytest.raises(BuildError, match='git switch main'):
        publish.check_release_branch(builder.release_project())
