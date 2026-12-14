"""App-wide settings, kept in ~/.config/karabiner_keyboard/settings.yaml.

    telemetry: false              # don't send anonymous usage statistics
    telemetry_notice_seen: true   # the banner about them was closed

A missing file or key means the default. Keys this version doesn't know are
kept when the file is saved. A file that can't be read is reported once and
moved aside the next time a setting is saved; until then, telemetry is off.
"""
import logging
import os
import threading

import yaml

from src.config import config
from src.logic.notices import describe_os_error, notices
from src.logic.paths import tilde
from src.logic.safe_write import move_aside, write_yaml

logger = logging.getLogger(__name__)

UNREADABLE = "Couldn't read your settings"


class Settings:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict | None = None  # None until loaded
        self._unreadable = False

    @staticmethod
    def path() -> str:
        return os.path.join(config.app_config_dir, 'settings.yaml')

    def _load(self) -> dict:
        """The settings, read from disk the first time. Call with the lock held."""
        if self._data is not None:
            return self._data
        path = self.path()
        try:
            with open(path, encoding='utf-8') as file:
                data = yaml.safe_load(file)
            if data is None:
                data = {}
            if not isinstance(data, dict):
                raise yaml.YAMLError("it isn't a list of settings")
        except FileNotFoundError:
            data = {}
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
            reason = describe_os_error(e) if isinstance(e, OSError) else str(e)
            notices.report(UNREADABLE, f"{tilde(path)}: {reason}. Usage statistics "
                           "are off until a setting is saved.")
            data = {}
            self._unreadable = True
        self._data = data
        return data

    @property
    def unreadable(self) -> bool:
        with self._lock:
            self._load()
            return self._unreadable

    def get(self, key: str, default: object = None) -> object:
        with self._lock:
            return self._load().get(key, default)

    def update(self, **changes: object) -> bool:
        """Save the given settings. Returns False (and shows why) if it can't."""
        with self._lock:
            data = {**self._load(), **changes}
            path = self.path()
            try:
                if self._unreadable and os.path.exists(path):
                    aside = move_aside(path)
                    logger.warning("Moved unreadable %s to %s", path, aside)
                write_yaml(path, data)
            except (OSError, yaml.YAMLError) as e:
                reason = describe_os_error(e) if isinstance(e, OSError) else str(e)
                notices.report("Couldn't save your settings", reason)
                return False
            self._data = data
            self._unreadable = False
            notices.dismiss(UNREADABLE)
            return True


settings = Settings()
