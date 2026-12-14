"""Crash-safe file writes, shared by the keyboard files and karabiner.json.

A write goes to a temp file in the same folder, is flushed to disk, and then
replaces the old file in one rename, so a crash or a full disk never leaves a
half-written file behind.
"""
import contextlib
import errno
import os
import shutil
import stat
import tempfile

import yaml


def write_text(path: str, text: str, new_file_mode: int = 0o644) -> None:
    """Replace the contents of `path` with `text` (UTF-8).

    If `path` is a symlink (e.g. into a dotfiles repo), the link's target is
    written and the link is kept; renaming onto the link itself would replace
    it with a plain file. An existing file keeps its permissions; a new one
    gets `new_file_mode`. Raises OSError.
    """
    target = os.path.realpath(path)
    folder = os.path.dirname(target)
    try:
        mode = stat.S_IMODE(os.stat(target).st_mode)
    except FileNotFoundError:
        mode = new_file_mode
    try:
        os.makedirs(folder, exist_ok=True)
    except FileExistsError as e:  # a file where the folder should be
        raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), folder) from e
    # A name of our own: Karabiner-Elements saves through karabiner.json.tmp.
    fd, tmp_path = tempfile.mkstemp(prefix=f'.{os.path.basename(target)}.', suffix='.tmp',
                                    dir=folder)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp_path)
        raise
    _fsync_folder(folder)


def _fsync_folder(folder: str) -> None:
    """Flush the rename itself to disk. Best effort: not every filesystem allows it."""
    with contextlib.suppress(OSError):
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_yaml(path: str, data: object) -> None:
    """Write `data` as YAML with write_text. Raises OSError or yaml.YAMLError."""
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    write_text(path, text)


def _free_name(path: str, suffix: str) -> str:
    candidate = path + suffix
    n = 2
    while os.path.lexists(candidate):
        candidate = f"{path}{suffix}-{n}"
        n += 1
    return candidate


def move_aside(path: str, suffix: str = '.broken') -> str:
    """Rename the file at `path` (its target, if a symlink) to <name><suffix>,
    or <name><suffix>-2 and so on if that is taken. Returns the new path.
    Raises OSError."""
    target = os.path.realpath(path)
    new_path = _free_name(target, suffix)
    try:
        os.rename(target, new_path)
    except OSError as e:
        raise OSError(e.errno, f"{e.strerror} (renaming it to {os.path.basename(new_path)})",
                      target) from e
    return new_path


def copy_aside(path: str, suffix: str = '.broken') -> str:
    """Like move_aside, but copies, leaving the original in place."""
    target = os.path.realpath(path)
    new_path = _free_name(target, suffix)
    shutil.copy2(target, new_path)
    return new_path
