"""Named keyboards: each one is a set of layers plus the layout it is drawn with.

Every keyboard is a YAML file in ~/.config/karabiner_keyboard/keyboards/:

    name: Work laptop
    layout: mac-ansi
    layers: {0: {...}, 1: {...}}

state.yaml in the same parent directory records which keyboard is open in the
editor ("selected") and which one was last merged into karabiner.json
("active"). Only the active keyboard's rules are in Karabiner.
"""
import logging
import os
import re
import shutil
from dataclasses import dataclass

import yaml

from src.config import config
from src.logic.layouts import DEFAULT_LAYOUT_ID

logger = logging.getLogger(__name__)

DEFAULT_KEYBOARD_ID = 'default'
DEFAULT_KEYBOARD_NAME = 'Default'


@dataclass(frozen=True)
class KeyboardInfo:
    id: str
    name: str
    layout: str


def slugify(name: str) -> str:
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    return slug or 'keyboard'


def _read_yaml(path: str) -> object:
    """Load a YAML file. Raises OSError or yaml.YAMLError; callers decide."""
    try:
        with open(path, encoding='utf-8') as file:
            return yaml.safe_load(file)
    except FileNotFoundError:
        raise
    except (OSError, yaml.YAMLError) as e:
        logger.error("Failed to read %s: %s", path, str(e))
        raise


def _write_yaml(path: str, data: object) -> None:
    """Write via a temp file so a crash never leaves a half-written file."""
    tmp_path = path + '.tmp'
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp_path, 'w', encoding='utf-8') as file:
            yaml.safe_dump(data, file, sort_keys=False, allow_unicode=True)
        os.replace(tmp_path, path)
    except OSError as e:
        logger.error("Failed to write %s: %s", path, str(e))
        raise


def new_keyboard_data(name: str, layout: str) -> dict:
    return {'name': name, 'layout': layout, 'layers': {0: {}}}


def normalize_keyboard_data(data: object, fallback_name: str) -> dict:
    """Fill in missing fields so a hand-edited or legacy file still loads."""
    if not isinstance(data, dict):
        data = {}
    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        data['name'] = fallback_name
    layout = data.get('layout')
    if not isinstance(layout, str) or not layout.strip():
        data['layout'] = DEFAULT_LAYOUT_ID
    layers = data.get('layers')
    if not isinstance(layers, dict) or not layers:
        data['layers'] = {0: {}}
    else:
        for layer, keys in list(layers.items()):
            if keys is None:
                layers[layer] = {}
    return data


_manager: 'KeyboardManager | None' = None


def keyboard_manager() -> 'KeyboardManager':
    """The app-wide manager for ~/.config/karabiner_keyboard."""
    global _manager
    if _manager is None:
        _manager = KeyboardManager(config.app_config_dir)
    return _manager


class KeyboardManager:
    """Lists, creates and switches keyboards stored under `base_dir`.
    The app uses `keyboard_manager()`; tests build their own instance."""

    def __init__(self, base_dir: str) -> None:
        self.base_dir = base_dir
        self.keyboards_dir = os.path.join(base_dir, 'keyboards')
        self.state_path = os.path.join(base_dir, 'state.yaml')
        self.legacy_path = os.path.join(base_dir, 'default.yaml')
        self.state: dict[str, str | None] = {'selected': None, 'active': None}
        self._ensure_initialized()

    # ---- setup -------------------------------------------------------------

    def _ensure_initialized(self) -> None:
        self._load_state()
        if not self._keyboard_ids():
            self._create_first_keyboard()
        ids = self._keyboard_ids()
        if self.state.get('selected') not in ids:
            self.state['selected'] = ids[0]
        if self.state.get('active') not in ids:
            self.state['active'] = None
        self._save_state()

    def _create_first_keyboard(self) -> None:
        """Migrate the old single default.yaml, or start an empty keyboard.

        The old file is copied, not moved, so an older app version still works.
        """
        path = self.keyboard_path(DEFAULT_KEYBOARD_ID)
        data: object = None
        migrated = False
        if os.path.exists(self.legacy_path):
            try:
                data = _read_yaml(self.legacy_path)
                migrated = True
            except (OSError, yaml.YAMLError) as e:
                logger.error("Failed to read old config %s: %s", self.legacy_path, str(e))
                backup = self.legacy_path + '.unreadable'
                shutil.copyfile(self.legacy_path, backup)
                logger.error("Kept a copy of it at %s", backup)
        data = normalize_keyboard_data(data, DEFAULT_KEYBOARD_NAME)
        data['name'] = data.get('name') or DEFAULT_KEYBOARD_NAME
        _write_yaml(path, data)
        self.state['selected'] = DEFAULT_KEYBOARD_ID
        # The old app had exactly one config and merged it, so treat it as
        # the one in Karabiner. A fresh install has nothing merged yet.
        self.state['active'] = DEFAULT_KEYBOARD_ID if migrated else None
        logger.info("Created keyboard %s (migrated=%s)", path, migrated)

    def _load_state(self) -> None:
        try:
            data = _read_yaml(self.state_path)
        except FileNotFoundError:
            return
        except (OSError, yaml.YAMLError) as e:
            logger.error("Failed to read %s: %s", self.state_path, str(e))
            return
        if isinstance(data, dict):
            for key in ('selected', 'active'):
                value = data.get(key)
                self.state[key] = value if isinstance(value, str) else None

    def _save_state(self) -> None:
        _write_yaml(self.state_path, dict(self.state))

    # ---- queries -----------------------------------------------------------

    def keyboard_path(self, keyboard_id: str) -> str:
        return os.path.join(self.keyboards_dir, keyboard_id + '.yaml')

    def _keyboard_ids(self) -> list[str]:
        try:
            names = os.listdir(self.keyboards_dir)
        except OSError:
            return []
        return sorted(
            name[:-len('.yaml')]
            for name in names
            if name.endswith('.yaml') and not name.startswith('.')
        )

    def _read_keyboard(self, keyboard_id: str) -> dict:
        path = self.keyboard_path(keyboard_id)
        try:
            data = _read_yaml(path)
        except (OSError, yaml.YAMLError) as e:
            logger.error("Failed to read keyboard %s: %s", path, str(e))
            data = None
        return normalize_keyboard_data(data, keyboard_id)

    def keyboards(self) -> list[KeyboardInfo]:
        """All keyboards, sorted by name."""
        result = []
        for keyboard_id in self._keyboard_ids():
            if keyboard_id == self.selected_id:
                data = self._selected_data()
            else:
                data = self._read_keyboard(keyboard_id)
            result.append(KeyboardInfo(keyboard_id, data['name'], data['layout']))
        return sorted(result, key=lambda k: (k.name.lower(), k.id))

    def get(self, keyboard_id: str) -> KeyboardInfo | None:
        for info in self.keyboards():
            if info.id == keyboard_id:
                return info
        return None

    @property
    def selected_id(self) -> str:
        selected = self.state['selected']
        if selected is None:  # _ensure_initialized always sets it
            raise RuntimeError("no keyboard selected")
        return selected

    @property
    def active_id(self) -> str | None:
        return self.state.get('active')

    def selected_path(self) -> str:
        return self.keyboard_path(self.selected_id)

    def selected(self) -> KeyboardInfo:
        data = self._selected_data()
        return KeyboardInfo(self.selected_id, data['name'], data['layout'])

    def name_taken(self, name: str, except_id: str | None = None) -> bool:
        wanted = name.strip().lower()
        return any(k.name.lower() == wanted for k in self.keyboards() if k.id != except_id)

    # ---- changes -----------------------------------------------------------

    def _selected_data(self) -> dict:
        # Imported here: yaml_config asks this module for the selected path.
        from src.logic.yaml_config import YAML_Config
        yaml_config = YAML_Config()
        if yaml_config.path != self.selected_path():
            yaml_config.load(self.selected_path())
        return yaml_config.data

    def _unique_id(self, name: str) -> str:
        base = slugify(name)
        existing = set(self._keyboard_ids())
        candidate = base
        n = 2
        while candidate in existing:
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    def create(self, name: str, layout: str) -> str:
        """Create a keyboard and return its id. Does not select it."""
        name = name.strip()
        keyboard_id = self._unique_id(name)
        data = new_keyboard_data(name, layout)
        _write_yaml(self.keyboard_path(keyboard_id), data)
        return keyboard_id

    def select(self, keyboard_id: str) -> None:
        if keyboard_id not in self._keyboard_ids():
            raise KeyError(keyboard_id)
        self.state['selected'] = keyboard_id
        self._save_state()
        from src.logic.yaml_config import YAML_Config
        YAML_Config().load(self.selected_path())

    def set_active(self, keyboard_id: str | None) -> None:
        self.state['active'] = keyboard_id
        self._save_state()

    def update(self, keyboard_id: str, *, name: str | None = None, layout: str | None = None) -> None:
        """Rename a keyboard or change its layout. The id (file name) stays."""
        if keyboard_id == self.selected_id:
            from src.logic.yaml_config import YAML_Config
            yaml_config = YAML_Config()
            data = self._selected_data()
        else:
            yaml_config = None
            data = self._read_keyboard(keyboard_id)
        if name is not None:
            data['name'] = name.strip()
        if layout is not None:
            data['layout'] = layout
        if yaml_config is not None:
            yaml_config.save_yaml()
        else:
            _write_yaml(self.keyboard_path(keyboard_id), data)

    def delete(self, keyboard_id: str) -> None:
        """Delete a keyboard. The last one cannot be deleted. Deleting the
        active keyboard leaves its rules in Karabiner until the next merge."""
        ids = self._keyboard_ids()
        if keyboard_id not in ids:
            raise KeyError(keyboard_id)
        if len(ids) == 1:
            raise ValueError("cannot delete the only keyboard")
        try:
            os.remove(self.keyboard_path(keyboard_id))
        except FileNotFoundError:
            # Already gone is fine; the state below still needs cleaning up.
            logger.info("Keyboard file for %s was already deleted", keyboard_id)
        if self.active_id == keyboard_id:
            self.state['active'] = None
        if self.selected_id == keyboard_id:
            remaining = [k for k in self.keyboards() if k.id != keyboard_id]
            self.select(remaining[0].id)
        self._save_state()
