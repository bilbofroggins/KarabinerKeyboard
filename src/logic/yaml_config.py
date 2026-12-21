import logging
import os

import yaml

from src.logic.edit_history import Action, EditHistory
from src.logic.notices import describe_os_error, notices
from src.logic.paths import tilde
from src.logic.safe_write import copy_aside, move_aside, write_yaml

logger = logging.getLogger(__name__)


def uses_release_order(setting: dict) -> bool | None:
    """Read the LT toggle, including pre-toggle keyboards. None means invalid."""
    if setting.get('type') != 'layer|LT':
        return False
    if 'release_order' in setting:
        value = setting['release_order']
        return value if isinstance(value, bool) else None
    delay = setting.get('hold_delay', 0)
    if type(delay) is int and 0 <= delay <= 500:
        return delay > 0
    return None


def _read_error_reason(error: Exception) -> str:
    """A short reason a keyboard file couldn't be read, for the banner."""
    if isinstance(error, yaml.MarkedYAMLError) and error.problem_mark is not None:
        return f"Line {error.problem_mark.line + 1}: {error.problem or error.context}"
    if isinstance(error, yaml.YAMLError):
        return f"It isn't valid YAML ({error})"
    if isinstance(error, UnicodeDecodeError):
        return "It isn't UTF-8 text"
    if isinstance(error, OSError) and error.strerror:
        return error.strerror
    return str(error)


def layer_target(key_type: object, data: object) -> int | None:
    """The layer a layer key (MO, LT or TO) switches to, or None for any
    other key. data is the layer number, or 'number|tap key'."""
    if not isinstance(key_type, str) or not key_type.startswith('layer|'):
        return None
    try:
        return int(str(data).partition('|')[0])
    except ValueError:
        return None


class YAML_Config:
    """The layers of the keyboard that is open in the editor.

    Which file that is comes from the keyboard manager; switching keyboards
    calls load() with the new file.
    """
    _instance = None
    path: str
    data: dict
    # Set when the file couldn't be read or moved aside, so saving would overwrite it.
    save_blocked: bool
    last_save_ok: bool
    history: EditHistory
    _histories: dict[str, EditHistory]
    overrides: dict
    types: dict
    simultaneous_overrides: dict

    def __new__(cls):
        if cls._instance is None:
            instance = super().__new__(cls)
            instance.path = ''
            instance.data = {'layers': {0: {}}}
            instance.save_blocked = False
            instance._histories = {}
            instance._clear_caches()
            cls._instance = instance
            # Imported here: the manager imports this module too.
            from src.logic.keyboards import keyboard_manager
            instance.load(keyboard_manager().selected_path())
        return cls._instance

    def _clear_caches(self):
        self.overrides = {}
        self.types = {}
        self.simultaneous_overrides = {}

    @property
    def merge_blocked(self) -> bool:
        return self.save_blocked or self.data.get('_recovery_pending') is True

    def load(self, path: str) -> None:
        """Switch to the keyboard stored at path.

        Invalid documents are moved aside. A missing or inaccessible file
        is left alone. Malformed individual settings are left out after
        keeping a copy of the original. The banner explains the problem.
        Old key names are renamed in memory only; the file is updated the
        next time the keyboard is saved.
        """
        from src.logic.keyboards import (
            clean_layers,
            keyboard_structure_problem,
            normalize_keyboard_data,
            rename_legacy_key_codes,
        )
        self.path = path
        self.save_blocked = False
        self.last_save_ok = True
        self._clear_caches()
        file_id = os.path.splitext(os.path.basename(path))[0]
        try:
            with open(path, encoding='utf-8') as file:
                data = yaml.safe_load(file)
        except OSError as e:
            # A missing path or a temporary access failure is not evidence of
            # corruption. Only KeyboardManager should create a new keyboard.
            data = None
            self.save_blocked = True
            notices.report("Couldn't open the keyboard", describe_os_error(e))
        except (yaml.YAMLError, UnicodeDecodeError) as e:
            data = None
            self._set_aside_unreadable(file_id, e)
        else:
            problem = keyboard_structure_problem(data)
            if problem:
                self._set_aside_unreadable(file_id, yaml.YAMLError(problem))
                data = None
        self.data = normalize_keyboard_data(data, file_id)
        dropped = clean_layers(self.data)
        renamed, clashes = rename_legacy_key_codes(self.data)
        dropped += clashes
        if renamed:
            logger.info("Keyboard '%s': renamed old key names in %d key setting(s); "
                        "the file is updated on the next save", file_id, renamed)
        if dropped:
            self._keep_copy_of_dropped(dropped)
        if (data is None or dropped) and not self.save_blocked:
            # Opening the fallback after a switch or restart must not turn
            # recovery into approval to replace the installed mappings.
            self.data['_recovery_pending'] = True
            self.last_save_ok = self._save_or_report()

        layers = self.data['layers']
        previous = self._histories.get(path)
        if previous is None or self.merge_blocked or not previous.matches(layers):
            previous = self._histories[path] = EditHistory(layers)
        self.history = previous

    def forget_history(self, path: str) -> None:
        """A new keyboard can reuse a deleted keyboard's file name."""
        self._histories.pop(path, None)

    def _finish_edit(self) -> None:
        self.history.record(self.data['layers'])
        self._persist_edit()

    def _persist_edit(self) -> None:
        self._clear_caches()
        recovering = self.data.pop('_recovery_pending', False)
        self.last_save_ok = self._save_or_report()
        if recovering and not self.last_save_ok:
            self.data['_recovery_pending'] = True

    def restore(self, action: Action) -> None:
        if not self.history.available(action):
            return
        self.data['layers'] = self.history.apply(action)
        self._persist_edit()

    def _set_aside_unreadable(self, file_id: str, error: Exception) -> None:
        title = f"Couldn't read keyboard '{file_id}'"
        reason = _read_error_reason(error)
        try:
            moved_to = move_aside(self.path)
        except OSError as e:
            self.save_blocked = True
            notices.report(title, f"{reason}. It couldn't be moved aside either "
                                  f"({describe_os_error(e)}), so changes to it won't be saved.")
            return
        notices.report(title, f"{reason}. Moved it to {tilde(moved_to)} and opened "
                              "the keyboard empty.")

    def _keep_copy_of_dropped(self, dropped: list[str]) -> None:
        title = f"Left out part of keyboard '{self.data['name']}'"
        left_out = f"Couldn't read {'; '.join(dropped)}."
        try:
            copy = copy_aside(self.path)
        except OSError as e:
            self.save_blocked = True
            notices.report(title, f"{left_out} Couldn't keep a copy of the file "
                                  f"({describe_os_error(e)}), so changes won't be saved.")
            return
        notices.report(title, f"{left_out} The original file is kept at {tilde(copy)}.")

    def load_yaml(self):
        self.load(self.path)

    def save_yaml(self):
        """Write the keyboard file. Raises OSError or yaml.YAMLError."""
        if self.save_blocked:
            raise PermissionError(f"{tilde(self.path)} couldn't be read, so it is not "
                                  "overwritten")
        write_yaml(self.path, self.data)
        self.last_save_ok = True

    def _save_or_report(self) -> bool:
        """Save after an edit. A failure goes to the error banner, not up to
        the click handler; the edit stays on screen and the next save that
        works writes it."""
        try:
            self.save_yaml()
            return True
        except (OSError, yaml.YAMLError) as e:
            notices.report("Couldn't save the keyboard",
                           f"{describe_os_error(e)}. The change shows here but isn't saved.")
            return False

    def add_layer(self, layer):
        layer = int(layer)
        if layer not in self.data['layers']:
            self.data['layers'][layer] = {}
            self._finish_edit()

    def layers(self):
        return self.data.get('layers', {}).keys()

    def keys_going_to(self, layer) -> list[tuple[int, str]]:
        """(layer, key) of each key on another layer that switches to layer."""
        layer = int(layer)
        return [(number, key)
                for number, keys in self.data['layers'].items() if number != layer
                for key, setting in keys.items()
                if layer_target(setting.get('type'), setting.get('data')) == layer]

    def delete_layer(self, layer) -> list[tuple[int, str]]:
        """Delete a layer and the keys that switch to it, and return those keys.

        A key left pointing at a deleted layer would turn on a layer variable
        that nothing turns off, and every key on the layers below checks
        that it is off.
        """
        layer = int(layer)
        removed = self.keys_going_to(layer)
        for number, key in removed:
            del self.data['layers'][number][key]
        self.data['layers'].pop(layer, None)
        self._finish_edit()
        return removed

    def save(self, layer: int | str, key: str, type: str | None, data: object,
             if_variable: str | None = None, *, release_order: bool = False) -> None:
        """Set what a key does. type None removes the key's setting.

        Keep the existing app list and condition, except when a toggle
        replaces the condition. A layer key whose layer doesn't exist
        yet creates it.
        """
        layers = self.data['layers']
        keys = layers[int(layer)]
        if type is None:
            keys.pop(key, None)
        else:
            setting = {**keys.get(key, {}), 'type': type, 'data': data}
            setting.pop('hold_delay', None)
            if type == 'layer|LT' and release_order:
                setting['release_order'] = True
            else:
                setting.pop('release_order', None)
            if type == 'conditional':
                setting.pop('if', None)
            elif if_variable:
                setting['if'] = if_variable
            keys[key] = setting
            target = layer_target(type, data)
            if target is not None:
                layers.setdefault(target, {})

        self._finish_edit()

    def get_release_order(self, layer: int | str, key: str) -> bool:
        # Keep a malformed key editable. Merge reports the invalid value.
        setting = self.data['layers'].get(int(layer), {}).get(key, {})
        return uses_release_order(setting) or False

    def get_if_variable(self, layer, key):
        """Get the 'if' variable for a key, if it exists."""
        layer = int(layer)
        layers = self.data.get('layers', {})
        if layer in layers and key in layers[layer]:
            return layers[layer][key].get('if', None)
        return None

    def set_if_variable(self, layer, key, if_variable):
        """Set or remove the 'if' variable for a key without changing its type/data."""
        layer = int(layer)
        setting = self.data['layers'][layer].get(key)
        if not setting or (if_variable and setting['type'] == 'conditional'):
            return
        if if_variable:
            setting['if'] = if_variable
        else:
            setting.pop('if', None)
        self._finish_edit()

    def key_type(self, layer, key_to_check):
        layer = int(layer)
        cache_key = str(layer) + ':' + key_to_check
        if cache_key in self.types:
            return self.types[cache_key]

        layer_data = self.data.get('layers', {}).get(layer, {})
        if key_to_check in layer_data:
            value = layer_data[key_to_check]
            self.types[cache_key] = value['type']
            return value['type']
        self.types[cache_key] = ""
        return ""

    def key_overriddes(self, layer, key_to_check):
        layer = int(layer)
        cache_key = str(layer) + ':' + key_to_check
        if cache_key in self.overrides:
            return self.overrides[cache_key]

        layer_data = self.data.get('layers', {}).get(layer, {})
        if key_to_check in layer_data:
            value = layer_data[key_to_check]
            if value['type'] == 'single':
                return_data = ('single', value['data'])
                self.overrides[cache_key] = return_data
                return return_data
            elif value['type'] == 'shell':
                return_data = ('shell', value['data'])
                self.overrides[cache_key] = return_data
                return return_data
            else:
                return_data = ('complex', value['data'])
                self.overrides[cache_key] = return_data
                return return_data

        return_data = (None, None)
        self.overrides[cache_key] = return_data
        return return_data

    # Handle cases where multiple keys are specified (e.g., 'j,k')
    def all_simultaneous_overrides(self, layer):
        layer = int(layer)
        if layer in self.simultaneous_overrides:
            return self.simultaneous_overrides[layer]

        ret = {}
        layer_data = self.data.get('layers', {}).get(layer, {})
        for key, value in layer_data.items():
            key_list = key.split(',')
            if len(key_list) > 1:
                ret[key] = value
        self.simultaneous_overrides[layer] = ret
        return ret
