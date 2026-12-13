import logging
import os

import yaml

logger = logging.getLogger(__name__)


class YAML_Config:
    """The layers of the keyboard that is open in the editor.

    Which file that is comes from the keyboard manager; switching keyboards
    calls load() with the new file.
    """
    _instance = None
    path: str
    data: dict
    overrides: dict
    types: dict
    simultaneous_overrides: dict

    def __new__(cls):
        if cls._instance is None:
            instance = super().__new__(cls)
            instance.path = ''
            instance.data = {'layers': {0: {}}}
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

    def load(self, path):
        """Switch to the keyboard stored at path."""
        from src.logic.keyboards import normalize_keyboard_data
        self.path = path
        self._clear_caches()
        try:
            with open(path, encoding='utf-8') as file:
                data = yaml.safe_load(file)
        except FileNotFoundError:
            data = None
        except (OSError, yaml.YAMLError) as e:
            # Do not overwrite a file we could not read.
            logger.error("Failed to load keyboard %s: %s", path, str(e))
            raise
        fallback_name = os.path.splitext(os.path.basename(path))[0]
        self.data = normalize_keyboard_data(data, fallback_name)
        if data is None:
            self.save_yaml()

    def load_yaml(self):
        self.load(self.path)

    def save_yaml(self):
        tmp_path = self.path + '.tmp'
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp_path, 'w', encoding='utf-8') as file:
                yaml.safe_dump(self.data, file, sort_keys=False, allow_unicode=True)
            os.replace(tmp_path, self.path)
        except OSError as e:
            logger.error("Failed to save keyboard %s: %s", self.path, str(e))
            raise

    def add_layer(self, layer):
        layer = int(layer)
        if layer not in self.data['layers']:
            self.data['layers'][layer] = {}
            self.save_yaml()

    def layers(self):
        return self.data.get('layers', {}).keys()

    def delete_layer(self, layer):
        del self.data['layers'][int(layer)]
        self.save_yaml()

    def save(self, layer, key, type, data, if_variable=None):
        cache_key = str(layer) + ':' + key
        if type is None:
            if key in self.data['layers'][int(layer)]:
                del self.data['layers'][int(layer)][key]
        else:
            self.data['layers'][int(layer)][key] = {'type': type, 'data': data}
            if if_variable:
                self.data['layers'][int(layer)][key]['if'] = if_variable

        if cache_key in self.overrides:
            del self.overrides[cache_key]
        if cache_key in self.types:
            del self.types[cache_key]
        if int(layer) in self.simultaneous_overrides:
            del self.simultaneous_overrides[int(layer)]
        self.save_yaml()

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
        cache_key = str(layer) + ':' + key

        if key not in self.data['layers'][layer]:
            # Key doesn't exist, can't set condition
            return

        if if_variable:
            self.data['layers'][layer][key]['if'] = if_variable
        else:
            # Remove the if condition
            if 'if' in self.data['layers'][layer][key]:
                del self.data['layers'][layer][key]['if']

        # Clear cache
        if cache_key in self.overrides:
            del self.overrides[cache_key]

        self.save_yaml()

    def key_type(self, layer, key_to_check):
        layer = int(layer)
        cache_key = str(layer) + ':' + key_to_check
        if cache_key in self.types:
            return self.types[cache_key]

        layers = self.data.get('layers', {})
        layer_data = layers[layer]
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

        layers = self.data.get('layers', {})
        layer_data = layers[layer]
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
        layers = self.data.get('layers', {})
        layer_data = layers[layer]
        for key, value in layer_data.items():
            key_list = key.split(',')
            if len(key_list) > 1:
                ret[key] = value
        self.simultaneous_overrides[layer] = ret
        return ret
