"""Shared helpers for the build tooling: running commands and inspecting Mach-O files."""
import os
import re
import shlex
import subprocess
from collections.abc import Iterator, Sequence
from pathlib import Path

# First four bytes of the Mach-O variants we can meet in an app bundle.
_MACHO_MAGICS = {
    b'\xcf\xfa\xed\xfe',  # 64-bit, little-endian
    b'\xce\xfa\xed\xfe',  # 32-bit, little-endian
    b'\xca\xfe\xba\xbe',  # universal (fat)
    b'\xca\xfe\xba\xbf',  # universal (fat, 64-bit offsets)
}


class BuildError(Exception):
    """A build step failed; the message says what to do about it."""


# `__version__ = '0.1.12'` in src/versions/version.py
VERSION_ASSIGNMENT = re.compile(r"""__version__\s*=\s*['"]([^'"]+)['"]""")


def version_in(text: str) -> str | None:
    """The __version__ value assigned in a version.py's text, if any."""
    match = VERSION_ASSIGNMENT.search(text)
    return match.group(1) if match else None


def run(cmd: Sequence[str | os.PathLike], **kwargs) -> subprocess.CompletedProcess:
    """Run a command, echoing it first. Raise BuildError if it exits non-zero."""
    args = [str(c) for c in cmd]
    print('+ ' + shlex.join(args), flush=True)
    result = subprocess.run(args, **kwargs)
    if result.returncode != 0:
        raise BuildError(f"`{shlex.join(args[:3])} ...` failed with exit code {result.returncode}")
    return result


def macho_files(root: Path) -> Iterator[Path]:
    """Yield every Mach-O file under root, skipping symlinks."""
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            try:
                with open(path, 'rb') as fh:
                    magic = fh.read(4)
            except OSError:
                continue  # unreadable files cannot be binaries we need to check
            if magic in _MACHO_MAGICS:
                yield path


def macho_archs(path: Path) -> list[str]:
    """CPU architectures contained in a Mach-O file, e.g. ['x86_64']."""
    try:
        out = subprocess.run(['lipo', '-archs', str(path)], capture_output=True, text=True)
    except OSError as e:
        raise BuildError(f"Could not run lipo: {e}") from e
    if out.returncode != 0:
        raise BuildError(f"lipo cannot read {path}: {(out.stderr or out.stdout).strip()}")
    return out.stdout.split()


def min_macos(path: Path, arch: str) -> str | None:
    """Minimum macOS version recorded in a Mach-O file's load commands for one arch.

    Newer binaries record it as `minos` in LC_BUILD_VERSION, older ones as
    `version` in LC_VERSION_MIN_MACOSX.
    """
    out = subprocess.run(['otool', '-arch', arch, '-l', str(path)], capture_output=True, text=True)
    wanted = None
    for line in out.stdout.splitlines():
        fields = line.split()
        if fields[:2] == ['cmd', 'LC_BUILD_VERSION']:
            wanted = 'minos'
        elif fields[:2] == ['cmd', 'LC_VERSION_MIN_MACOSX']:
            wanted = 'version'
        elif wanted and len(fields) == 2 and fields[0] == wanted:
            return fields[1]
    return None


def version_tuple(version: str) -> tuple[int, ...]:
    """'10.15.1' -> (10, 15, 1)."""
    return tuple(int(part) for part in version.split('.'))
