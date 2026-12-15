"""Named keyboards: each one is a set of layers plus the layout it is drawn with.

Every keyboard is a YAML file in ~/.config/karabiner_keyboard/keyboards/:

    name: Work laptop
    layout: mac-ansi
    layers: {0: {...}, 1: {...}}

state.yaml in the same parent directory records which keyboard is open in the
editor ("selected"), which one was last merged into karabiner.json
("active") and a fingerprint of its key settings at that merge ("merged",
see layers_fingerprint). Only the active keyboard's rules are in Karabiner.
"""
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import yaml

from src.config import config
from src.logic.key_codes import canonical_key_code
from src.logic.layouts import DEFAULT_LAYOUT_ID
from src.logic.notices import describe_os_error, notices
from src.logic.safe_write import write_yaml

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
    """Load a YAML file. Raises OSError or yaml.YAMLError (also for a file
    that isn't UTF-8); callers decide."""
    try:
        with open(path, encoding='utf-8') as file:
            return yaml.safe_load(file)
    except FileNotFoundError:
        raise
    except UnicodeDecodeError as e:
        logger.error("Failed to read %s: %s", path, str(e))
        raise yaml.YAMLError(f"{path} isn't UTF-8 text") from e
    except (OSError, yaml.YAMLError) as e:
        logger.error("Failed to read %s: %s", path, str(e))
        raise


def _write_yaml(path: str, data: object) -> None:
    """Write safely (see write_yaml) and log failures."""
    try:
        write_yaml(path, data)
    except OSError as e:
        logger.error("Failed to write %s: %s", path, str(e))
        raise


@contextmanager
def _new_keyboard_file(path: str) -> Iterator[str]:
    """Publish a complete file without replacing even a dangling symlink.

    write_yaml follows symlinks and replaces existing files. Stage the write
    on the same filesystem, then link it into place only if the name is free.
    """
    with tempfile.TemporaryDirectory(dir=os.path.dirname(path)) as folder:
        staged = os.path.join(folder, 'keyboard.yaml')
        yield staged
        os.link(staged, path)


# layers_fingerprint by the key settings it was computed from. The status is
# drawn every frame; building the rule each time would be wasted work.
_fingerprints: dict[str, str] = {}


def layers_fingerprint(data: dict) -> str:
    """A short hash of the manipulators a merge would put in karabiner.json
    for this keyboard. Its name and layout don't count.

    It hashes the generated rule, not the settings, so an app update that
    changes the rule built from the same settings shows the keyboard as not
    merged until it's merged again.
    """
    layers = data.get('layers', {})
    try:
        source = json.dumps(layers, sort_keys=True, default=str)
    except TypeError:  # keys of mixed types can't be sorted
        source = repr(layers)
    fingerprint = _fingerprints.get(source)
    if fingerprint is None:
        # merge_kb_config imports this module.
        from src.logic.merge_kb_config import MergeError, binding_manipulators
        try:
            # The rule doesn't depend on the order settings are stored in
            # (see merge_kb_config.precedence), so caching by the sorted
            # settings is safe.
            rule = [m for _, manipulators in binding_manipulators({'layers': layers})
                    for m in manipulators]
            text = json.dumps(rule, sort_keys=True)
        except (MergeError, ValueError, TypeError, KeyError, AttributeError):
            text = 'unconvertible ' + source  # can't be merged as it is
        if len(_fingerprints) >= 64:
            _fingerprints.clear()
        fingerprint = _fingerprints[source] = hashlib.sha256(text.encode()).hexdigest()[:16]
    return fingerprint


def _file_signature(path: str) -> tuple[int, int]:
    """(mtime_ns, size), to notice that a file changed without reading it."""
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, -1)


def new_keyboard_data(name: str, layout: str) -> dict:
    return {'name': name, 'layout': layout, 'layers': {0: {}}}


def keyboard_structure_problem(data: object) -> str | None:
    """Check the document before normalization can hide a missing keyboard.

    An empty layers map is valid. clean_layers handles individual entries.
    """
    if not isinstance(data, dict):
        return "The keyboard must be a mapping"
    if 'layers' not in data:
        return "The keyboard is missing 'layers'"
    if not isinstance(data['layers'], dict):
        return "'layers' must be a mapping"
    return None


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


def layer_label(layer: int) -> str:
    return "Default layer" if layer == 0 else f"Layer {layer}"


def binding_label(layer: int, key: object) -> str:
    """'Layer 1, key j' or 'Default layer, key j + k' (a chord)."""
    return f"{layer_label(layer)}, key {_key_text(key)}"


def _key_text(key: object) -> str:
    return ' + '.join(part.strip() for part in str(key).split(','))


def _binding_problem(key: object, value: object) -> str | None:
    if not isinstance(key, str) or not key.strip():
        return "not a key name"
    if not isinstance(value, dict):
        return "not a key setting"
    if not isinstance(value.get('type'), str):
        return "no type"
    if 'data' not in value:
        return "no data"
    return None


def clean_layers(data: dict) -> list[str]:
    """Remove the parts of data['layers'] this app can't read, in place.

    Layer numbers saved as text ('1') and key names saved as numbers (1) are
    converted instead. Layer 0 always exists afterwards. Returns a
    description of each thing removed. Only the shape is checked here: an
    unknown type or key name is kept, and merging reports it.
    """
    layers = data['layers']
    dropped: list[str] = []
    for layer in list(layers):
        keys = layers.pop(layer)
        try:
            number = int(layer)
        except (TypeError, ValueError):
            number = -1
        if isinstance(layer, bool) or number < 0:
            dropped.append(f"layer {layer!r} (not a layer number)")
            continue
        if number in layers:
            dropped.append(f"layer {layer!r} (a second {layer_label(number)})")
            continue
        if keys is None:
            keys = {}
        if not isinstance(keys, dict):
            dropped.append(f"{layer_label(number)} (not a list of keys)")
            keys = {}
        layers[number] = keys
        for key in list(keys):
            value = keys.pop(key)
            if isinstance(key, int) and not isinstance(key, bool):
                key = str(key)  # e.g. a hand-written `1:` for the 1 key
            problem = _binding_problem(key, value)
            if problem is not None:
                dropped.append(f"{binding_label(number, key)} ({problem})")
            elif key in keys:
                dropped.append(f"{binding_label(number, key)} (set twice)")
            else:
                keys[key] = value
    if 0 not in layers:
        layers[0] = {}
    data['layers'] = dict(sorted(layers.items()))
    return dropped


# Binding types whose data holds key codes, as 'left_shift + a' or, for
# layer keys, '1|left_shift + a'. Other types hold a command or a variable name.
_KEY_CODE_TYPES = ('single', 'multi', 'layer|LT', 'layer|TO')


def _rename_codes(text: str, separator: str) -> str:
    parts = text.split(separator)
    renamed = [canonical_key_code(part.strip()) for part in parts]
    if renamed == [part.strip() for part in parts]:
        return text  # keep the original spacing when nothing changes
    return separator.join(renamed)


def _rename_codes_in_data(key_type: str, value: object) -> object:
    if key_type not in _KEY_CODE_TYPES:
        return value
    if isinstance(value, list):
        return [_rename_codes(item, ' + ') if isinstance(item, str) else item
                for item in value]
    if not isinstance(value, str):
        return value
    if key_type.startswith('layer|'):
        layer, bar, tap = value.partition('|')
        return layer + bar + _rename_codes(tap, ' + ') if bar else value
    return _rename_codes(value, ' + ')


def rename_legacy_key_codes(data: dict) -> tuple[int, list[str]]:
    """Rename key codes saved by versions up to 0.1.12 (e.g. 'delete',
    'keypad_divide') to the ones Karabiner accepts, in place.

    Run after clean_layers. Renames key names and the keys a binding sends.
    If a layer also binds the new name, that binding is kept and the old one
    is removed. Returns the number of bindings renamed and a description of
    each one removed.
    """
    renamed = 0
    dropped: list[str] = []
    for number, keys in data['layers'].items():
        new_keys = {}
        for key, value in keys.items():
            new_key = _rename_codes(key, ',')
            new_data = _rename_codes_in_data(value['type'], value['data'])
            if new_key != key and new_key in keys:
                dropped.append(f"{binding_label(number, key)} (an old name for "
                               f"{_key_text(new_key)}, which is also set)")
                continue
            if new_key != key or new_data != value['data']:
                renamed += 1
                value['data'] = new_data
            new_keys[new_key] = value
        data['layers'][number] = new_keys
    return renamed, dropped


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
        self.state: dict[str, str | None] = {'selected': None, 'active': None,
                                             'merged': None}
        # The list panel asks for every keyboard each frame. Files are only
        # re-read when they change, so a broken one is logged once, not 60
        # times a second. id -> ((mtime_ns, size), info)
        self._info_cache: dict[str, tuple[tuple[int, int], KeyboardInfo]] = {}
        # The same for layers_fingerprint of a keyboard that isn't open.
        self._fingerprint_cache: dict[str, tuple[tuple[int, int], str]] = {}
        self._listing_failed = False
        self._ensure_initialized()

    # ---- setup -------------------------------------------------------------

    def _ensure_initialized(self) -> None:
        self._load_state()
        try:
            os.makedirs(self.keyboards_dir, exist_ok=True)
            ids = self._keyboard_ids()
            if not ids:
                self._create_first_keyboard()
                ids = [DEFAULT_KEYBOARD_ID]
        except (OSError, yaml.YAMLError) as e:
            if not self._listing_failed:
                notices.report("Couldn't set up keyboards", describe_os_error(e))
            # Don't repair state or create files from an unknown inventory.
            # Only use a saved selection if it names a file in this folder.
            selected = self.state['selected']
            if (not selected or selected.startswith('.') or '\0' in selected
                    or os.path.basename(selected) != selected
                    or not os.path.isfile(self.keyboard_path(selected))):
                self.state['selected'] = DEFAULT_KEYBOARD_ID
            return
        if self.state.get('selected') not in ids:
            self.state['selected'] = ids[0]
        if self.state.get('active') not in ids:
            self.state['active'] = None
            self.state['merged'] = None
        self._save_state()

    def _create_first_keyboard(self) -> None:
        """Migrate the old single default.yaml, or start an empty keyboard.

        The old file is copied, not moved, so an older app version still works.
        """
        path = self.keyboard_path(DEFAULT_KEYBOARD_ID)
        migrated = False
        with _new_keyboard_file(path) as staged:
            try:
                data = _read_yaml(self.legacy_path)
                problem = keyboard_structure_problem(data)
                if problem:
                    raise yaml.YAMLError(problem)
            except FileNotFoundError:
                if os.path.lexists(self.legacy_path):  # dangling legacy link
                    raise
                fresh = new_keyboard_data(DEFAULT_KEYBOARD_NAME, DEFAULT_LAYOUT_ID)
                _write_yaml(staged, fresh)
            except yaml.YAMLError as e:
                # Let the editor recover the exact document, including its
                # merge protection. Never present it as a valid empty migration.
                shutil.copyfile(self.legacy_path, staged)
                notices.report("Couldn't migrate the old keyboard",
                               f"{e}. The original is still at {self.legacy_path}.")
            else:
                normalized = normalize_keyboard_data(data, DEFAULT_KEYBOARD_NAME)
                _write_yaml(staged, normalized)
                migrated = True
        self.state['selected'] = DEFAULT_KEYBOARD_ID
        # The old app had exactly one config and merged it, so treat it as
        # the one in Karabiner. A fresh install has nothing merged yet.
        self.state['active'] = DEFAULT_KEYBOARD_ID if migrated else None
        self.state['merged'] = None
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
            for key in ('selected', 'active', 'merged'):
                value = data.get(key)
                self.state[key] = value if isinstance(value, str) else None

    def _save_state(self) -> None:
        """Save which keyboards are open and active. A failure is shown, not
        raised: the app works without it, but forgets the choice on quit."""
        try:
            write_yaml(self.state_path, dict(self.state))
        except OSError as e:
            notices.report("Couldn't save which keyboard is open", describe_os_error(e))

    # ---- queries -----------------------------------------------------------

    def keyboard_path(self, keyboard_id: str) -> str:
        return os.path.join(self.keyboards_dir, keyboard_id + '.yaml')

    def _keyboard_ids(self) -> list[str]:
        try:
            names = os.listdir(self.keyboards_dir)
        except OSError as e:
            # The list panel retries every frame. Report once per outage,
            # and never let callers mistake a failed scan for an empty one.
            if not self._listing_failed:
                notices.report("Couldn't list keyboards", describe_os_error(e))
            self._listing_failed = True
            raise
        self._listing_failed = False
        return sorted(
            name[:-len('.yaml')]
            for name in names
            if name.endswith('.yaml') and not name.startswith('.')
        )

    def _keyboard_info(self, keyboard_id: str) -> KeyboardInfo:
        """Name and layout of a keyboard that isn't open. An unreadable file
        is listed under its file name; opening it reports the problem."""
        path = self.keyboard_path(keyboard_id)
        signature = _file_signature(path)
        cached = self._info_cache.get(keyboard_id)
        if cached is not None and cached[0] == signature:
            return cached[1]
        try:
            data = _read_yaml(path)
        except (OSError, yaml.YAMLError):
            data = None  # _read_yaml logged it
        data = normalize_keyboard_data(data, keyboard_id)
        info = KeyboardInfo(keyboard_id, data['name'], data['layout'])
        self._info_cache[keyboard_id] = (signature, info)
        return info

    def keyboards(self) -> list[KeyboardInfo]:
        """All keyboards, sorted by name."""
        try:
            ids = self._keyboard_ids()
        except OSError:
            return []  # Already reported; keep drawing and retry next frame.
        result = []
        for keyboard_id in ids:
            if keyboard_id == self.selected_id:
                data = self._selected_data()
                result.append(KeyboardInfo(keyboard_id, data['name'], data['layout']))
            else:
                result.append(self._keyboard_info(keyboard_id))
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
        with _new_keyboard_file(self.keyboard_path(keyboard_id)) as staged:
            _write_yaml(staged, data)
        return keyboard_id

    def select(self, keyboard_id: str) -> None:
        if keyboard_id not in self._keyboard_ids():
            raise KeyError(keyboard_id)
        self._select_known(keyboard_id)

    def _select_known(self, keyboard_id: str) -> None:
        self.state['selected'] = keyboard_id
        self._save_state()
        from src.logic.yaml_config import YAML_Config
        YAML_Config().load(self.selected_path())

    def set_active(self, keyboard_id: str | None, fingerprint: str | None = None) -> None:
        """Record the keyboard just merged and the layers_fingerprint of what
        was merged."""
        self.state['active'] = keyboard_id
        self.state['merged'] = fingerprint
        self._save_state()

    def _fingerprint(self, keyboard_id: str) -> str:
        """layers_fingerprint of a keyboard as the editor would load it."""
        if keyboard_id == self.selected_id:
            return layers_fingerprint(self._selected_data())
        path = self.keyboard_path(keyboard_id)
        signature = _file_signature(path)
        cached = self._fingerprint_cache.get(keyboard_id)
        if cached is not None and cached[0] == signature:
            return cached[1]
        try:
            data = _read_yaml(path)
        except (OSError, yaml.YAMLError):
            data = None  # _read_yaml logged it
        # The same clean-up the editor does on load, so a file that hasn't
        # been saved since (e.g. one with old key names) still matches.
        data = normalize_keyboard_data(data, keyboard_id)
        clean_layers(data)
        rename_legacy_key_codes(data)
        fingerprint = layers_fingerprint(data)
        self._fingerprint_cache[keyboard_id] = (signature, fingerprint)
        return fingerprint

    def merge_status(self, keyboard_id: str | None) -> str:
        """How a keyboard's key settings compare with the last merge:

        'not_active' - another keyboard (or none) was merged last
        'unknown'    - it was, but before this app kept a fingerprint
        'changed'    - its key settings changed since
        'merged'     - they are what was merged
        """
        if keyboard_id is None or keyboard_id != self.active_id:
            return 'not_active'
        merged = self.state.get('merged')
        if merged is None:
            return 'unknown'
        return 'merged' if self._fingerprint(keyboard_id) == merged else 'changed'

    def update(self, keyboard_id: str, *, name: str | None = None, layout: str | None = None) -> None:
        """Rename a keyboard or change its layout. The id (file name) stays.

        Raises OSError or yaml.YAMLError if the file can't be read or saved;
        an unreadable file is left alone rather than replaced.
        """
        if keyboard_id == self.selected_id:
            from src.logic.yaml_config import YAML_Config
            yaml_config = YAML_Config()
            data = self._selected_data()
        else:
            yaml_config = None
            raw = _read_yaml(self.keyboard_path(keyboard_id))
            problem = keyboard_structure_problem(raw)
            if problem:
                raise yaml.YAMLError(problem)
            data = normalize_keyboard_data(raw, keyboard_id)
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
        from src.logic.yaml_config import YAML_Config
        if YAML_Config._instance is not None:
            YAML_Config._instance.forget_history(self.keyboard_path(keyboard_id))
        if self.active_id == keyboard_id:
            self.state['active'] = None
            self.state['merged'] = None
        if self.selected_id == keyboard_id:
            # Use the successful scan; a second scan could fail after removal.
            remaining = (self._keyboard_info(i) for i in ids if i != keyboard_id)
            self._select_known(min(remaining, key=lambda k: (k.name.lower(), k.id)).id)
        else:
            self._save_state()
