import json
import logging
import os
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime

from src.config import config
from src.logic.key_codes import canonical_key_code
from src.logic.key_mappings import is_one_shot_tap, modification_keys
from src.logic.keyboards import keyboard_manager
from src.logic.yaml_config import YAML_Config


# Constants
KARABINER_CONFIG_PATH = config.kb_config_location
RULE_DESCRIPTION = "KBKeyboard"
OPTIONAL_MODIFIERS = [
    "left_shift", "left_control", "left_alt", "left_command",
    "right_shift", "right_control", "right_alt", "right_command"
]
ERROR_LOG_FILE = os.path.expanduser('~/.config/karabiner_keyboard/errors.log')
# Installed with Karabiner-Elements.
KARABINER_CLI = '/Library/Application Support/org.pqrs/Karabiner-Elements/bin/karabiner_cli'
LINT_TIMEOUT_SECONDS = 10
# sticky_modifier only knows Karabiner's names for the Option keys.
STICKY_MODIFIER_NAMES = {'left_alt': 'left_option', 'right_alt': 'right_option'}
# Karabiner skips to_if_alone when the key is held longer than this (default
# 1000 ms). One-shot keys should arm however long they are held, like QMK's
# one-shot mods, but 0 would mean never, so use a day.
ONE_SHOT_TIMEOUT_MILLISECONDS = 24 * 60 * 60 * 1000

logger = logging.getLogger(__name__)


def log_error(message, exception=None):
    """Write error messages to log file.

    Args:
        message: Error message to log
        exception: Optional exception object to include traceback
    """
    try:
        os.makedirs(os.path.dirname(ERROR_LOG_FILE), exist_ok=True)
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        with open(ERROR_LOG_FILE, 'a') as f:
            f.write(f"[{timestamp}] {message}\n")
            if exception:
                f.write(f"Exception: {type(exception).__name__}: {exception}\n")
                f.write(f"Traceback:\n{traceback.format_exc()}\n")
            f.write("-" * 80 + "\n")
    except Exception as e:
        # Fallback to console if logging fails
        print(f"[LOG ERROR] {e}: {message}")


def load_karabiner_config():
    """Load the Karabiner configuration file."""
    try:
        with open(KARABINER_CONFIG_PATH, 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        error_msg = f"Karabiner configuration file not found at {KARABINER_CONFIG_PATH}."
        print(error_msg)
        raise FileNotFoundError(error_msg)
    except json.JSONDecodeError as e:
        error_msg = f"Error decoding JSON from {KARABINER_CONFIG_PATH}."
        print(error_msg)
        raise json.JSONDecodeError(error_msg, e.doc, e.pos)


def save_karabiner_config(config_data):
    """Save the Karabiner configuration file."""
    try:
        with open(KARABINER_CONFIG_PATH, 'w') as f:
            json.dump(config_data, f, indent=4)
    except Exception as e:
        error_msg = f"Failed to save Karabiner configuration: {e}"
        print(error_msg)
        raise Exception(error_msg)


def get_selected_profile(config_data):
    """Retrieve the selected profile from the Karabiner configuration."""
    for profile in config_data.get('profiles', []):
        if profile.get('selected', False):
            return profile
    error_msg = "No selected profile found in Karabiner configuration."
    print(error_msg)
    raise ValueError(error_msg)


def find_rule_by_description(rules, description):
    """Find a rule within the rules list by its description."""
    for rule in rules:
        if rule.get('description') == description:
            return rule
    return None


def one_shot_events(modifiers: list[str]) -> list[dict[str, object]]:
    """to_if_alone events that arm modifiers for the next key press only."""
    return [{"sticky_modifier": {STICKY_MODIFIER_NAMES.get(mod, mod): "on"}} for mod in modifiers]


def one_shot_parameters() -> dict[str, object]:
    return {"basic.to_if_alone_timeout_milliseconds": ONE_SHOT_TIMEOUT_MILLISECONDS}


def build_conditions(layer_num, max_layer, apps):
    """Construct the conditions for a manipulator based on the layer and applications."""
    conditions = []
    if layer_num == 0:
        # All higher layer variables must be 0 (no higher layers active)
        for higher_layer in range(1, max_layer + 1):
            conditions.append({
                "type": "variable_if",
                "name": f"layer{higher_layer}",
                "value": 0
            })
    else:
        # Current layer variable must be 1
        conditions.append({
            "type": "variable_if",
            "name": f"layer{layer_num}",
            "value": 1
        })
        # All higher layer variables must be 0
        for higher_layer in range(layer_num + 1, max_layer + 1):
            conditions.append({
                "type": "variable_if",
                "name": f"layer{higher_layer}",
                "value": 0
            })

    # Add app conditions if any
    if apps:
        conditions.append({
            "type": "frontmost_application_if",
            "bundle_identifiers": [f".*{app}.*" for app in apps]
        })
    return conditions


def build_from_dict(key):
    """Construct the 'from' dictionary for a manipulator."""
    if ',' in key:
        key_parts = [kc.strip() for kc in key.split(',')]

        # Separate modifiers from regular keys
        modifiers = [kc for kc in key_parts if kc in modification_keys]
        regular_keys = [kc for kc in key_parts if kc not in modification_keys]

        # Build the result dictionary
        result = {}

        # Handle regular keys - simultaneous if multiple, key_code if single
        if len(regular_keys) > 1:
            result["simultaneous"] = [{"key_code": kc} for kc in regular_keys]
        elif len(regular_keys) == 1:
            result["key_code"] = regular_keys[0]
        else:
            # All keys were modifiers, which shouldn't happen but handle gracefully
            # Use the first modifier as the key_code
            result["key_code"] = modifiers[0]
            modifiers = modifiers[1:]

        # Add modifiers section
        result["modifiers"] = {"optional": OPTIONAL_MODIFIERS}
        if modifiers:
            result["modifiers"]["mandatory"] = modifiers

        return result
    else:
        return {
            "key_code": key,
            "modifiers": {
                "optional": OPTIONAL_MODIFIERS
            }
        }


def yaml_to_karabiner(yaml_data):
    """Convert YAML data to Karabiner JSON with updated layer handling."""
    karabiner_rule = {
        "description": RULE_DESCRIPTION,
        "manipulators": []
    }

    if not config.enabled_flag:
        karabiner_rule["enabled"] = False

    # Extract layer numbers and determine the maximum layer
    layers = yaml_data['layers']
    layer_numbers = [int(layer) for layer in layers.keys()]
    max_layer = max(layer_numbers)

    # Process each layer and its keys
    for layer, keys in layers.items():
        layer_num = int(layer)
        for key, details in keys.items():
            key_data = details['data']
            key_type = details['type']
            apps = details.get('app', None)
            if_variable = details.get('if', None)

            from_dict = build_from_dict(key)
            conditions = build_conditions(layer_num, max_layer, apps)

            # Add custom 'if' variable condition if present
            if if_variable:
                conditions.append({
                    "type": "variable_if",
                    "name": if_variable,
                    "value": 1
                })

            manipulator = {
                "type": "basic",
                "from": from_dict,
                "conditions": conditions
            }

            # Handle different key types
            if 'layer|MO' in key_type:  # Momentary layer
                target_layer = int(key_data)
                manipulator.update({
                    "to": [{"set_variable": {"name": f"layer{target_layer}", "value": 1}}],
                    "to_after_key_up": [{"set_variable": {"name": f"layer{target_layer}", "value": 0}}]
                })

            elif 'layer|LT' in key_type:  # Momentary layer with tap
                layernum = key_data
                tap_key_str = None
                # Handle both old format (int) and new format (dict with layer and tap_key)
                if isinstance(key_data, str):
                    layer_strings = key_data.split('|')
                    if len(layer_strings) > 1:
                        layernum = layer_strings[0]
                        tap_key_str = layer_strings[1]
                    else:
                        layernum = layer_strings[0]
                        tap_key_str = None

                target_layer = int(layernum)

                # Build the to_if_alone action
                parameters = None
                if tap_key_str and is_one_shot_tap(tap_key_str.split(' + ')):
                    # Modifiers only (e.g., "left_shift"): one-shot modifier
                    to_if_alone = one_shot_events(tap_key_str.split(' + '))
                    parameters = one_shot_parameters()
                elif tap_key_str:
                    # Custom tap key specified (e.g., "left_shift + hyphen")
                    # Split into key_code and modifiers
                    tap_key_parts = tap_key_str.split(' + ')
                    tap_key_code = tap_key_parts[-1]
                    tap_modifiers = [mod for mod in tap_key_parts[:-1] if mod in modification_keys]
                    to_if_alone: list[dict[str, object]] = [{"key_code": tap_key_code}]
                    if tap_modifiers:
                        to_if_alone[0]["modifiers"] = tap_modifiers
                else:
                    # No custom tap key, use original key
                    # Extract the actual key code from the 'from' key (may include modifiers from chord)
                    if ',' in key:
                        # For chords, use the first non-modifier key
                        key_parts = [k.strip() for k in key.split(',')]
                        actual_key = next((k for k in key_parts if k not in modification_keys), key_parts[0])
                    else:
                        actual_key = key
                    to_if_alone = [{"key_code": actual_key}]

                manipulator.update({
                    "to": [{"set_variable": {"name": f"layer{target_layer}", "value": 1}}],
                    "to_after_key_up": [{"set_variable": {"name": f"layer{target_layer}", "value": 0}}],
                    "to_if_alone": to_if_alone
                })
                if parameters:
                    manipulator["parameters"] = parameters

            # TODO: Tap key is not supported in the UI yet but could be similar to LT
            elif 'layer|TO' in key_type:  # Toggle layer with tap
                layernum = key_data
                tap_key_str = None

                # Handle format: "layernum|tap_key" (e.g., "1|left_shift")
                if isinstance(key_data, str):
                    layer_strings = key_data.split('|')
                    if len(layer_strings) > 1:
                        layernum = layer_strings[0]
                        tap_key_str = layer_strings[1]
                    else:
                        layernum = layer_strings[0]
                        tap_key_str = None

                target_layer = int(layernum)

                # Build the to action (send the key/modifier while held)
                if tap_key_str:
                    # Custom key specified (e.g., "left_shift" or "left_command")
                    tap_key_parts = tap_key_str.split(' + ')
                    tap_key_code = tap_key_parts[-1]
                    tap_modifiers = [mod for mod in tap_key_parts[:-1] if mod in modification_keys]
                    to_action: list[dict[str, object]] = [{"key_code": tap_key_code}]
                    if tap_modifiers:
                        to_action[0]["modifiers"] = tap_modifiers
                else:
                    # No custom key, use original key
                    if ',' in key:
                        key_parts = [k.strip() for k in key.split(',')]
                        actual_key = next((k for k in key_parts if k not in modification_keys), key_parts[0])
                    else:
                        actual_key = key
                    to_action = [{"key_code": actual_key}]

                # Build the to_if_alone action (toggle layer)
                to_if_alone_action = [
                    # Set all other layers to 0
                    *[{"set_variable": {"name": f"layer{i}", "value": 0}} for i in range(1, max_layer + 1) if i != target_layer],
                    # Set the target layer to 1
                    {"set_variable": {"name": f"layer{target_layer}", "value": 1}}
                ]

                manipulator.update({
                    "to": to_action,
                    "to_if_alone": to_if_alone_action
                })

            elif key_type == 'single':
                key_parts = key_data.split(' + ')
                key_code = key_parts[-1]
                modifiers = [mod for mod in key_parts[:-1] if mod in modification_keys]

                manipulator.update({
                    "to": [{
                        "key_code": key_code,
                        "repeat": False,
                        "modifiers": modifiers
                    }]
                })
                if key_code in modification_keys:
                    manipulator['to'][0]['repeat'] = True

            elif key_type == 'multi':
                to_sequence = []
                for item in key_data:
                    if isinstance(item, str):
                        key_parts = item.split(' + ')
                        key_code = key_parts[-1]
                        modifiers = [mod for mod in key_parts[:-1] if mod in modification_keys]
                        to_sequence.append({
                            "key_code": key_code,
                            "repeat": False,
                            "modifiers": modifiers
                        })
                manipulator.update({
                    "to": to_sequence
                })

            elif key_type == 'osm':  # One-shot modifier
                # key_data is e.g. "left_shift + left_command"
                modifiers = [mod for mod in (key_data or '').split(' + ') if mod in modification_keys]
                if not modifiers:
                    continue
                # Held, the key acts as the modifiers. Tapped, they apply to
                # the next key pressed.
                to_event: dict[str, object] = {"key_code": modifiers[0]}
                if modifiers[1:]:
                    to_event["modifiers"] = modifiers[1:]
                manipulator.update({
                    "to": [to_event],
                    "to_if_alone": one_shot_events(modifiers),
                    "parameters": one_shot_parameters()
                })

            elif key_type == 'shell':
                manipulator.update({
                    "to": [{"shell_command": key_data}]
                })

            elif key_type == 'conditional':
                # Toggle variable between 0 and 1
                var_name = key_data

                # Create two manipulators for toggle behavior
                # Manipulator 1: When var=0, set to 1
                manipulator_on = manipulator.copy()
                manipulator_on['conditions'] = list(manipulator_on['conditions'])
                manipulator_on['conditions'].append({
                    "type": "variable_if",
                    "name": var_name,
                    "value": 0
                })
                manipulator_on['to'] = [{"set_variable": {"name": var_name, "value": 1}}]
                karabiner_rule['manipulators'].append(manipulator_on)

                # Manipulator 2: When var=1, set to 0
                manipulator_off = manipulator.copy()
                manipulator_off['conditions'] = list(manipulator_off['conditions'])
                manipulator_off['conditions'].append({
                    "type": "variable_if",
                    "name": var_name,
                    "value": 1
                })
                manipulator_off['to'] = [{"set_variable": {"name": var_name, "value": 0}}]
                karabiner_rule['manipulators'].append(manipulator_off)

                # Skip the default append since we created our own manipulators
                continue

            karabiner_rule['manipulators'].append(manipulator)

    return karabiner_rule


def set_enabled_flag():
    """Set the enabled flag based on the current Karabiner configuration."""
    try:
        config_data = load_karabiner_config()
        selected_profile = get_selected_profile(config_data)

        rules = selected_profile.get('complex_modifications', {}).get('rules', [])
        rule = find_rule_by_description(rules, RULE_DESCRIPTION)

        if rule:
            config.enabled_flag = rule.get('enabled', True)
        else:
            print(f"Rule '{RULE_DESCRIPTION}' not found in the selected profile.")
            config.enabled_flag = True
    except Exception as e:
        error_msg = f"Error reading enabled flag: {e}"
        print(error_msg)
        log_error("Failed to read enabled flag from Karabiner configuration", e)
        # Default to True if we can't read the config
        config.enabled_flag = True


def write_enabled_flag():
    """Write the enabled flag back to the Karabiner configuration.

    Returns:
        bool: True if write was successful, False otherwise.
    """
    try:
        config_data = load_karabiner_config()
        selected_profile = get_selected_profile(config_data)

        complex_mods = selected_profile.setdefault('complex_modifications', {})
        rules = complex_mods.setdefault('rules', [])

        rule = find_rule_by_description(rules, RULE_DESCRIPTION)

        if rule:
            if config.enabled_flag:
                rule.pop('enabled', None)  # Enabled is default
            else:
                rule['enabled'] = False
            print(f"'enabled' flag for rule '{RULE_DESCRIPTION}' has been updated to {config.enabled_flag}.")
        else:
            print(f"Rule '{RULE_DESCRIPTION}' not found. No changes were made.")

        save_karabiner_config(config_data)
        return True
    except Exception as e:
        error_msg = f"Error writing enabled flag: {e}"
        print(error_msg)
        log_error("Failed to write enabled flag to Karabiner configuration", e)
        return False


def fix_legacy_key_codes(node):
    """Replace key codes Karabiner does not know (saved by older versions,
    e.g. 'keypad_divide') with the real ones, in place. Returns node."""
    if isinstance(node, dict):
        for field, value in node.items():
            if field == 'key_code' and isinstance(value, str):
                node[field] = canonical_key_code(value)
            else:
                fix_legacy_key_codes(value)
    elif isinstance(node, list):
        for item in node:
            fix_legacy_key_codes(item)
    return node


def lint_rule(rule):
    """Ask Karabiner-Elements whether it would accept rule.

    Returns Karabiner's error message if it would reject the rule, or None if
    the rule is fine. Also returns None, with a warning in the log, when
    karabiner_cli is missing or cannot run, so merging still works without it.
    """
    if not os.path.isfile(KARABINER_CLI):
        logger.warning("Not checking the rule: %s not found", KARABINER_CLI)
        return None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'kbkeyboard.json')
            with open(path, 'w') as f:
                json.dump({'title': 'KarabinerKeyboard', 'rules': [rule]}, f)
            result = subprocess.run(
                [KARABINER_CLI, '--lint-complex-modifications', path],
                capture_output=True, text=True, timeout=LINT_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as e:
        logger.warning("Not checking the rule: karabiner_cli could not run: %s", str(e))
        return None
    if result.returncode == 0:
        return None
    output = (result.stdout + result.stderr).strip().replace(path + ': ', '')
    return output or f"karabiner_cli exited with status {result.returncode}"


def merge_into_karabiner_config():
    """Merge the open keyboard's rule into the Karabiner configuration file
    and make it the active keyboard.

    Returns:
        bool: True if merge was successful, False otherwise.
    """
    try:
        yaml_data = YAML_Config().data
        new_rule = fix_legacy_key_codes(yaml_to_karabiner(yaml_data))

        # Karabiner rejects the whole karabiner.json if one rule is invalid,
        # keeps running the old settings and opens its settings window. Check
        # first and leave the file alone if it would.
        if new_rule['manipulators']:
            lint_error = lint_rule(new_rule)
            if lint_error is not None:
                print(f"Karabiner would reject the rule, so it was not merged: {lint_error}")
                log_error("Karabiner-Elements would reject this keyboard's rule, so "
                          f"karabiner.json was not changed: {lint_error}")
                return False

        config_data = load_karabiner_config()
        selected_profile = get_selected_profile(config_data)

        complex_mods = selected_profile.setdefault('complex_modifications', {})
        rules = complex_mods.setdefault('rules', [])

        existing_rule = find_rule_by_description(rules, new_rule['description'])

        if not new_rule['manipulators']:
            # A keyboard with no key settings. Karabiner rejects the whole
            # file if a rule has no manipulators ("`manipulators` is missing
            # or empty"), keeps running the old settings and opens its
            # settings window. Removing the rule gives the intended result:
            # no changes to any key.
            if existing_rule:
                rules.remove(existing_rule)
            print(f"No key settings: rule '{new_rule['description']}' removed from the selected profile.")
        elif existing_rule:
            index = rules.index(existing_rule)
            rules[index] = new_rule
            print(f"Rule '{new_rule['description']}' has been updated in the selected profile.")
        else:
            rules.append(new_rule)
            print(f"Rule '{new_rule['description']}' has been added to the selected profile.")

        save_karabiner_config(config_data)
        manager = keyboard_manager()
        manager.set_active(manager.selected_id)
        return True
    except Exception as e:
        error_msg = f"Error merging to Karabiner config: {e}"
        print(error_msg)
        log_error("Failed to merge YAML config to Karabiner configuration", e)
        return False
