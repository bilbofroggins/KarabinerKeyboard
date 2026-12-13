"""Safe YAML writes shared by the keyboard manager and the editor."""
import contextlib
import os

import yaml


def write_yaml(path: str, data: object) -> None:
    """Write `data` to `path` via a temp file and rename, so a crash never
    leaves a half-written file.

    If `path` is a symlink (e.g. into a dotfiles repo), the link's target is
    written and the link is kept; renaming onto the link itself would replace
    it with a plain file. Raises OSError; callers log it.
    """
    target = os.path.realpath(path)
    tmp_path = target + '.tmp'
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(tmp_path, 'w', encoding='utf-8') as file:
            yaml.safe_dump(data, file, sort_keys=False, allow_unicode=True)
        os.replace(tmp_path, target)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(tmp_path)
        raise
