"""Errors to show the user, in the banner in the bottom-right corner.

One is shown at a time; a new one replaces the old. Every notice is logged
too, so the banner's "Show log" has the details.
"""
import logging
import threading
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Notice:
    title: str
    detail: str = ''


class Notices:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._current: Notice | None = None

    def report(self, title: str, detail: str = '', *, traceback: bool = False) -> None:
        """Log an error and show it. Pass traceback=True from an except block
        for errors that point at a bug rather than at a file or permission."""
        logger.error("%s: %s", title, detail, exc_info=traceback)
        with self._lock:
            self._current = Notice(title, detail)

    def current(self) -> Notice | None:
        with self._lock:
            return self._current

    def dismiss(self, title: str | None = None) -> None:
        """Hide the notice; with a title, only if it is the one showing."""
        with self._lock:
            if title is None or (self._current and self._current.title == title):
                self._current = None


notices = Notices()


def describe_os_error(e: BaseException) -> str:
    """'Permission denied: ~/x.yaml' rather than '[Errno 13] Permission denied: ...'."""
    from src.logic.paths import tilde
    if isinstance(e, OSError) and e.strerror:
        return f"{e.strerror}: {tilde(e.filename)}" if e.filename else e.strerror
    return str(e) or type(e).__name__
