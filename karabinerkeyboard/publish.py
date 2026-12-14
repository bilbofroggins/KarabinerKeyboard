"""Record what `task release` built, and publish it as a GitHub release.

`task release` calls check_release_branch() and check_clean_tree() before it
bumps the version, and write_record() once the zips are notarized. The record
(dist/release.json) holds the version, the commit the zips were built from and
their SHA-256.

`task publish` calls publish(), which checks everything before it sends
anything to GitHub:

- the zips are the ones in the record (copied to a temp dir first, so they
  cannot change between the checks and the upload);
- HEAD differs from the recorded commit only in src/versions/version.py (and
  *.md files), has the new version committed, and is in origin/main, so the
  tag points at the source the zips were built from;
- neither the tag nor a release for it (including a draft) exists, and the
  version is newer than the latest release by the app's own rules;
- each zip unpacks with plain `unzip`, as the in-app updater does, to a single
  KarabinerKeyboard.app with the right version and architecture, a valid code
  signature and a stapled notarization ticket that Gatekeeper accepts.

Then it opens $VISUAL / $EDITOR (vi if neither is set) on the release notes,
prefilled with the commit subjects since the previous release, shows a summary
and asks for confirmation.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from karabinerkeyboard.util import BuildError, run, version_in
from src.app_identity import APP_NAME, LEGACY_ZIP

# Documentation never goes into the app, so it may differ between build and tag.
NOT_BUILT = ':(exclude)*.md'
TOOLS = ('git', 'gh', 'unzip', 'plutil', 'lipo', 'codesign', 'xcrun', 'spctl')
SCISSORS = '# ------------------------ >8 ------------------------'


@dataclass(frozen=True)
class Project:
    repo: str              # 'owner/name', the repo the in-app updater checks
    branch: str            # a release's commit must be on origin/<branch>
    version_file: Path
    record: Path           # written by task release, read by task publish
    zips: dict[str, Path]  # arch ('arm64', 'x86_64') -> release zip
    legacy_arch: str       # whose zip is also uploaded as LEGACY_ZIP


# ------------------------------------------------------------------ task release

def check_release_branch(project: Project) -> None:
    """BuildError unless HEAD is on project.branch and has everything in origin's copy.

    task publish needs the release commit on origin/<branch>, so a release
    built on another branch, or behind origin, could only be thrown away after
    notarizing it.
    """
    branch = _out(['git', 'branch', '--show-current'])
    if branch != project.branch:
        raise BuildError(f"Releases are built from {project.branch}, but you are on "
                         f"{branch or 'a detached HEAD'}; `git switch {project.branch}` first")
    _check_origin(project.repo)
    _out(['git', 'fetch', '--quiet', 'origin', project.branch])
    upstream = f'origin/{project.branch}'
    contained = subprocess.run(['git', 'merge-base', '--is-ancestor', upstream, 'HEAD']
                               ).returncode
    if contained == 1:
        raise BuildError(f"{upstream} has commits that HEAD does not; `git pull` and run "
                         "task release again")
    if contained != 0:
        raise BuildError(f"Could not check whether HEAD has everything in {upstream}")


def check_clean_tree() -> str:
    """Return HEAD's sha; BuildError if the build would pick up uncommitted work."""
    dirty = _dirty_files()
    if dirty:
        raise BuildError(
            "These uncommitted changes would go into the release but not into its tag:\n"
            + '\n'.join(f"  {line}" for line in dirty)
            + "\nCommit them, or put them aside with `git stash --include-untracked`, "
              "then run task release again. (*.md files are allowed.)")
    return _out(['git', 'rev-parse', 'HEAD'])


def write_record(project: Project, version: str, commit: str, zips: dict[str, Path]) -> None:
    """Save what was built, after checking nothing else changed during the build.

    zips are the finished zips by arch, before they are moved to project.zips;
    the record names the final paths.
    """
    expected = [f" M {project.version_file.as_posix()}"]
    dirty = _dirty_files()
    if dirty != expected:
        raise BuildError("Files changed while the release was building, so the zips may not "
                         "match any commit:\n" + '\n'.join(f"  {line}" for line in dirty))
    record = {
        'version': version,
        'commit': commit,
        'zips': {arch: {'file': str(path), 'sha256': _sha256(zips[arch])}
                 for arch, path in project.zips.items()},
    }
    try:
        project.record.parent.mkdir(parents=True, exist_ok=True)
        project.record.write_text(json.dumps(record, indent=2) + '\n')
    except OSError as e:
        raise BuildError(f"Could not write {project.record}: {e}") from e


def _dirty_files() -> list[str]:
    """`git status --porcelain` lines for everything except *.md files."""
    status = _out(['git', 'status', '--porcelain', '--untracked-files=all', '--', '.',
                   NOT_BUILT], strip=False)
    return [line for line in status.splitlines() if line.strip()]


# ------------------------------------------------------------------ task publish

def publish(project: Project, version: str) -> None:
    if not sys.stdin.isatty():
        raise BuildError("task publish opens an editor and asks for confirmation, "
                         "so run it in a terminal")
    _check_tools()
    tag = version
    _app_version(version, 'version.py')
    record = _read_record(project, version)
    _check_origin(project.repo)
    head = _check_head(project, version, record['commit'])
    previous = _check_releases(project.repo, tag)

    with tempfile.TemporaryDirectory(prefix='kk-publish-') as tmp_name:
        tmp = Path(tmp_name)
        assets_dir = tmp / 'assets'
        assets_dir.mkdir()
        for arch, zip_path in project.zips.items():
            copy = assets_dir / zip_path.name
            _copy_recorded(zip_path, copy, record['zips'].get(arch, {}).get('sha256'))
            _verify_zip(copy, arch, version, tmp / 'unzipped' / arch)
            print(f"Checked {zip_path}: {version}, {arch}, signed, notarized, stapled")
        legacy = assets_dir / LEGACY_ZIP
        shutil.copyfile(assets_dir / project.zips[project.legacy_arch].name, legacy)
        assets = sorted(assets_dir.iterdir())

        notes = _edit_notes(version, previous, project.version_file, tmp / 'RELEASE_NOTES')
        notes_file = tmp / 'notes.md'
        notes_file.write_text(notes + '\n')

        subject = _out(['git', 'log', '-1', '--format=%s', head])
        print(f"\nAbout to publish {project.repo} release {tag} (marked Latest)")
        print(f"  commit:  {head[:12]} {subject}")
        print(f"  assets:  {', '.join(p.name for p in assets)}")
        print(f"           ({LEGACY_ZIP} is a copy of the {project.legacy_arch} zip, "
              "for apps up to 0.1.10)")
        print("  notes:\n" + '\n'.join(f"    {line}" for line in notes.splitlines()))
        print("Installed copies of the app will offer this update as soon as it is published.")
        try:
            answer = input("Publish? [y/N] ")
        except EOFError:
            answer = ''
        if answer.strip().lower() not in ('y', 'yes'):
            raise BuildError("Not published")

        _create_release(project.repo, tag, head, assets, notes_file)

    _check_published(project.repo, tag, [p.name for p in assets])
    subprocess.run(['git', 'fetch', '--quiet', 'origin', 'tag', tag])
    url = _out(['gh', 'release', 'view', tag, '--repo', project.repo, '--json', 'url',
                '-q', '.url'])
    print(f"\nPublished {tag}: {url}")


def _create_release(repo: str, tag: str, head: str, assets: list[Path], notes: Path) -> None:
    # gh uploads to a draft and publishes it once every asset is up, so users
    # never see a release with missing zips. If it stops half way, say what is left.
    try:
        run(['gh', 'release', 'create', tag, *assets, '--repo', repo, '--target', head,
             '--title', tag, '--notes-file', notes, '--latest'])
    except (BuildError, KeyboardInterrupt):
        try:
            leftovers = [line for line in _release_list(repo) if line[0] == tag]
        except BuildError:
            leftovers = [(tag, '?')]
        if leftovers:
            print(f"\nA release for {tag} may have been left on GitHub (draft: "
                  f"{', '.join(d for _, d in leftovers)}). Check "
                  f"https://github.com/{repo}/releases and delete it with:\n"
                  f"  gh release delete {tag} --repo {repo} --cleanup-tag --yes",
                  file=sys.stderr)
        raise


# ------------------------------------------------------------------------- checks

def _check_tools() -> None:
    missing = [tool for tool in TOOLS if shutil.which(tool) is None]
    if missing:
        hint = " (brew install gh)" if 'gh' in missing else ""
        raise BuildError(f"Missing command(s): {', '.join(missing)}{hint}")
    if subprocess.run(['gh', 'auth', 'status', '--hostname', 'github.com'],
                      capture_output=True).returncode:
        raise BuildError("gh is not logged in to github.com; run `gh auth login`")


def _read_record(project: Project, version: str) -> dict:
    try:
        record = json.loads(project.record.read_text())
        built, commit = record['version'], record['commit']
    except FileNotFoundError:
        raise BuildError(f"{project.record} not found; build the release with task release"
                         ) from None
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise BuildError(f"{project.record} is unreadable ({e}); run task release again"
                         ) from e
    if built != version:
        raise BuildError(f"The last task release built {built}, but {project.version_file} "
                         f"says {version}")
    if subprocess.run(['git', 'cat-file', '-e', f'{commit}^{{commit}}'],
                      capture_output=True).returncode:
        raise BuildError(f"Commit {commit[:12]}, which {version} was built from, is not in "
                         "this repository")
    return record


def _check_origin(repo: str) -> None:
    origin = _out(['git', 'remote', 'get-url', 'origin']).removesuffix('.git')
    if not re.search(rf'github\.com[:/]{re.escape(repo)}$', origin, re.IGNORECASE):
        raise BuildError(f"origin is {origin}, but the app checks {repo} for updates")


def _check_head(project: Project, version: str, built_from: str) -> str:
    """Return HEAD's sha if it is what the zips were built from, plus the version bump."""
    vf = project.version_file.as_posix()
    changed = subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', vf]).returncode
    if changed == 1:
        raise BuildError(f"{vf} has uncommitted changes; commit and push it first")
    if changed != 0:
        raise BuildError(f"`git diff HEAD -- {vf}` failed")
    committed = version_in(_out(['git', 'show', f'HEAD:{vf}']))
    if committed != version:
        raise BuildError(f"HEAD's {vf} says {committed}, not {version}; commit it first")

    head = _out(['git', 'rev-parse', 'HEAD'])
    extra = _out(['git', 'diff', '--name-only', built_from, head, '--', '.', NOT_BUILT,
                  f':(exclude){vf}']).splitlines()
    if extra:
        raise BuildError(
            f"The zips were built from {built_from[:12]}, but HEAD also changes:\n"
            + '\n'.join(f"  {name}" for name in extra)
            + "\nThe tag would not match the zips. Run task release again "
              "(it builds the next version number).")

    _out(['git', 'fetch', '--quiet', '--prune', 'origin'])
    upstream = f'origin/{project.branch}'
    on_branch = subprocess.run(['git', 'merge-base', '--is-ancestor', head, upstream]).returncode
    if on_branch == 1:
        raise BuildError(f"HEAD ({head[:12]}) is not on {upstream}; push it to "
                         f"{project.branch} first")
    if on_branch != 0:
        raise BuildError(f"Could not check whether HEAD is on {upstream}")

    tag = version
    if _out(['git', 'ls-remote', '--tags', 'origin', f'refs/tags/{tag}']):
        raise BuildError(f"Tag {tag} already exists on GitHub")
    local = subprocess.run(['git', 'rev-parse', '--verify', '--quiet', f'refs/tags/{tag}^{{}}'],
                           capture_output=True, text=True).stdout.strip()
    if local and local != head:
        raise BuildError(f"A local tag {tag} points at {local[:12]}; "
                         f"remove it with `git tag -d {tag}`")
    return head


def _check_releases(repo: str, tag: str) -> str | None:
    """Fail if a release for tag exists or tag is not newer; return the latest tag."""
    for name, draft in _release_list(repo):
        if name == tag:
            kind = "A draft release" if draft == 'true' else "A release"
            raise BuildError(f"{kind} for {tag} already exists on GitHub. Delete it with "
                             f"`gh release delete {tag} --repo {repo} --cleanup-tag --yes` "
                             "if it is left over from a failed publish.")
    latest = subprocess.run(['gh', 'api', f'repos/{repo}/releases/latest', '--jq', '.tag_name'],
                            capture_output=True, text=True)
    if latest.returncode != 0:
        if 'HTTP 404' in latest.stderr:
            return None  # no published release yet
        raise BuildError(f"Could not get the latest release of {repo}: "
                         f"{latest.stderr.strip()}")
    previous = latest.stdout.strip()
    if _app_version(tag, 'new') <= _app_version(previous, 'latest release'):
        raise BuildError(f"{tag} is not newer than the latest release {previous}, so the "
                         "in-app updater would not offer it")
    return previous


def _release_list(repo: str) -> list[tuple[str, str]]:
    """(tag, 'true'/'false' for draft) for every release, drafts included."""
    out = _out(['gh', 'api', '--paginate', f'repos/{repo}/releases', '--jq',
                '.[] | [.tag_name, (.draft | tostring)] | @tsv'])
    pairs = [line.split('\t', 1) for line in out.splitlines() if '\t' in line]
    return [(name, draft) for name, draft in pairs]


def _app_version(version: str, what: str) -> tuple[int, ...]:
    """Parse like src/versions/updater.py, whose is_newer pads with zeros."""
    if not re.fullmatch(r'\d+(\.\d+)*', version):
        raise BuildError(f"The {what} version {version!r} is not dotted numbers like 0.1.12; "
                         "the in-app updater cannot parse it")
    parts = [int(part) for part in version.split('.')]
    return tuple(parts + [0] * (8 - len(parts)))


def _copy_recorded(zip_path: Path, copy: Path, expected: str | None) -> None:
    try:
        shutil.copyfile(zip_path, copy)
    except FileNotFoundError:
        raise BuildError(f"{zip_path} not found; run task release") from None
    if _sha256(copy) != expected:
        raise BuildError(f"{zip_path} is not the zip task release made (it changed since, "
                         "for example through task notarize); run task release again")


def _verify_zip(zip_path: Path, arch: str, version: str, into: Path) -> None:
    """Unpack like the in-app updater and check what users would get."""
    into.mkdir(parents=True)
    _out(['unzip', '-q', str(zip_path), '-d', str(into)])
    top = sorted(p.name for p in into.iterdir())
    if top != [f'{APP_NAME}.app']:
        raise BuildError(f"{zip_path.name} should contain only {APP_NAME}.app, found {top}")
    app = into / f'{APP_NAME}.app'
    built = _out(['plutil', '-extract', 'CFBundleShortVersionString', 'raw',
                  str(app / 'Contents' / 'Info.plist')])
    if built != version:
        raise BuildError(f"{zip_path.name} holds version {built}, not {version}")
    archs = _out(['lipo', '-archs', str(app / 'Contents' / 'MacOS' / APP_NAME)]).split()
    if archs != [arch]:
        raise BuildError(f"{zip_path.name} is built for {' '.join(archs)}, expected {arch}")
    for check in (['codesign', '--verify', '--deep', '--strict'],
                  ['xcrun', 'stapler', 'validate', '-q'],
                  ['spctl', '--assess', '--type', 'exec']):
        result = subprocess.run([*check, str(app)], capture_output=True, text=True)
        if result.returncode != 0:
            raise BuildError(f"{zip_path.name}: `{' '.join(check[:2])}` failed after "
                             f"unzipping:\n{(result.stderr or result.stdout).strip()}")


def _check_published(repo: str, tag: str, names: list[str]) -> None:
    info = _out(['gh', 'release', 'view', tag, '--repo', repo, '--json', 'isDraft,assets',
                 '-q', '[.isDraft, (.assets | map(.name) | join(","))] | @tsv'])
    is_draft, _, uploaded = info.partition('\t')
    missing = sorted(set(names) - set(uploaded.split(',')))
    if is_draft == 'true' or missing:
        raise BuildError(f"Release {tag} did not finish publishing (draft: {is_draft}, "
                         f"missing: {missing or 'none'}). Fix it on GitHub, or delete it "
                         f"with `gh release delete {tag} --repo {repo} --cleanup-tag --yes` "
                         "and run again.")


# -------------------------------------------------------------------------- notes

def _commit_subjects(previous: str | None, version_file: Path) -> list[str]:
    """Subjects of the commits since the previous release, skipping version-only bumps."""
    if previous is None:
        return []
    if subprocess.run(['git', 'rev-parse', '--verify', '--quiet', f'refs/tags/{previous}'],
                      capture_output=True).returncode:
        subprocess.run(['git', 'fetch', '--quiet', 'origin', 'tag', previous])
    log = subprocess.run(['git', 'log', '--no-merges', '--format=%s', f'{previous}..HEAD',
                          '--', '.', f':(exclude){version_file.as_posix()}'],
                         capture_output=True, text=True)
    if log.returncode != 0:
        print(f"Could not list the commits since {previous}: {log.stderr.strip()}",
              file=sys.stderr)
        return []
    return [line for line in log.stdout.splitlines() if line.strip()]


def _edit_notes(version: str, previous: str | None, version_file: Path, path: Path) -> str:
    """Let the user edit the notes in their editor, like `git commit` does."""
    since = f"since {previous}" if previous else "(no previous release found)"
    help_lines = [
        SCISSORS,
        f"# Release notes for {version}, in Markdown. GitHub shows them; the app does not.",
        f"# Prefilled with the commit subjects {since}.",
        "# Do not change or remove the line above; everything below it is ignored.",
        "# Save and quit to continue. Empty notes cancel the release.",
    ]
    path.write_text('\n'.join([*_commit_subjects(previous, version_file), '', *help_lines])
                    + '\n')
    editor = os.environ.get('VISUAL') or os.environ.get('EDITOR') or 'vi'
    # Through the shell like git does, so EDITOR may hold arguments, ~ or $VARS.
    status = subprocess.run(['sh', '-c', f'{editor} "$@"', editor, str(path)]).returncode
    if status != 0:
        raise BuildError(f"The editor ({editor}) exited with status {status}; "
                         "nothing was published")
    text = path.read_text()
    if f'\n{SCISSORS}\n' in f'\n{text}':
        text = f'\n{text}'.split(f'\n{SCISSORS}\n', 1)[0]
    else:  # scissors line deleted: at least drop the help lines we wrote
        text = '\n'.join(line for line in text.splitlines() if line not in help_lines)
    notes = '\n'.join(line.rstrip() for line in text.splitlines()).strip()
    if not notes:
        raise BuildError("The release notes are empty; nothing was published")
    return notes


# ------------------------------------------------------------------------ helpers

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _out(cmd: list[str], strip: bool = True) -> str:
    """Run a query command and return its stdout; BuildError if it fails."""
    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
    except OSError as e:
        raise BuildError(f"Could not run {cmd[0]}: {e}") from e
    if result.returncode != 0:
        raise BuildError(f"`{' '.join(cmd[:3])} ...` failed: "
                         f"{(result.stderr or result.stdout).strip()}")
    return result.stdout.strip() if strip else result.stdout
