import os
import sys


def resource_path(*parts: str) -> str:
    """Path to a file under resources/, in a source checkout or a PyInstaller bundle."""
    bundle_dir = getattr(sys, '_MEIPASS', None)  # set by PyInstaller
    if getattr(sys, 'frozen', False) and bundle_dir:
        base_path = bundle_dir
    else:
        # src/logic/paths.py -> project root
        base_path = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base_path, 'resources', *parts)


def tilde(path: str | os.PathLike) -> str:
    """`path` with the home folder shown as ~, for messages."""
    path = os.fspath(path)
    home = os.path.expanduser('~')
    if path == home or path.startswith(home + os.sep):
        return '~' + path[len(home):]
    return path
