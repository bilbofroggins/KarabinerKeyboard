import copy
import json
import logging
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from typing import NamedTuple

from src.config import config
from src.logic.key_codes import canonical_key_code
from src.logic.key_mappings import is_one_shot_tap, modification_keys, rl_to_kb_key_map
from src.logic.keyboards import binding_label, keyboard_manager, layers_fingerprint
from src.logic.notices import describe_os_error, notices
from src.logic.paths import tilde
from src.logic.safe_write import write_text
from src.logic.yaml_config import YAML_Config, layer_target, uses_release_order

# Constants
KARABINER_CONFIG_PATH = config.kb_config_location
RULE_DESCRIPTION = "KBKeyboard"
# Karabiner counts Caps Lock being on as a modifier. Without it here, no
# binding (including a Caps Lock toggle) would work while Caps Lock is on.
OPTIONAL_MODIFIERS = [
    "left_shift", "left_control", "left_alt", "left_command",
    "right_shift", "right_control", "right_alt", "right_command", "caps_lock"
]
# macOS ignores Caps Lock presses shorter than about 100 ms (its accidental
# keystroke prevention), so a sent Caps Lock is held this long. Karabiner's
# docs: complex-modifications-manipulator-definition/to/hold-down-milliseconds
CAPS_LOCK_HOLD_MILLISECONDS = 200
# Installed with Karabiner-Elements.
KARABINER_CLI = '/Library/Application Support/org.pqrs/Karabiner-Elements/bin/karabiner_cli'
LINT_TIMEOUT_SECONDS = 10
# sticky_modifier only knows Karabiner's names for the Option keys.
STICKY_MODIFIER_NAMES = {'left_alt': 'left_option', 'right_alt': 'right_option'}
# Keep a lone release eligible for a tap even after the default 1000 ms.
# Karabiner treats 0 as never, so use a day for release-order LT and one-shot keys.
LONG_TAP_TIMEOUT_MILLISECONDS = 24 * 60 * 60 * 1000

logger = logging.getLogger(__name__)


class MergeError(Exception):
    """A reason karabiner.json can't be changed that the user can act on.
    The message is shown in the error banner, under the caller's title."""


def load_karabiner_config() -> dict:
    """Read karabiner.json. Raises MergeError."""
    path = tilde(KARABINER_CONFIG_PATH)
    try:
        with open(KARABINER_CONFIG_PATH, encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError as e:
        raise MergeError(f"{path} doesn't exist. Open Karabiner-Elements once to "
                         "create it.") from e
    except json.JSONDecodeError as e:
        raise MergeError(f"{path} isn't valid JSON (line {e.lineno}: {e.msg}).") from e
    except UnicodeDecodeError as e:
        raise MergeError(f"{path} isn't UTF-8 text.") from e
    except OSError as e:
        raise MergeError(describe_os_error(e)) from e
    if not isinstance(data, dict):
        raise MergeError(f"{path} doesn't hold Karabiner-Elements settings.")
    return data


def save_karabiner_config(config_data: dict) -> None:
    """Replace karabiner.json in one step, as Karabiner-Elements does, so it
    never sees a half-written file. A new file is private (0600) like
    Karabiner's own. Raises MergeError."""
    try:
        write_text(KARABINER_CONFIG_PATH, json.dumps(config_data, indent=4),
                   new_file_mode=0o600)
    except OSError as e:
        raise MergeError(f"{describe_os_error(e)}. karabiner.json was not changed.") from e


def get_selected_profile(config_data: dict) -> dict:
    """The profile Karabiner-Elements is using. Raises MergeError."""
    profiles = config_data.get('profiles')
    for profile in profiles if isinstance(profiles, list) else []:
        if isinstance(profile, dict) and profile.get('selected', False):
            return profile
    raise MergeError(f"{tilde(KARABINER_CONFIG_PATH)} has no selected profile.")


def profile_rules(profile: dict) -> list:
    """The profile's complex-modification rules, created if missing.
    Raises MergeError if they aren't a list."""
    complex_mods = profile.setdefault('complex_modifications', {})
    rules = complex_mods.setdefault('rules', []) if isinstance(complex_mods, dict) else None
    if not isinstance(rules, list):
        raise MergeError(f"The rules in {tilde(KARABINER_CONFIG_PATH)} aren't a list.")
    return rules


def find_rule_by_description(rules, description):
    """Find a rule within the rules list by its description."""
    for rule in rules:
        if isinstance(rule, dict) and rule.get('description') == description:
            return rule
    return None


def one_shot_events(modifiers: list[str]) -> list[dict[str, object]]:
    """to_if_alone events that arm modifiers for the next key press only."""
    return [{"sticky_modifier": {STICKY_MODIFIER_NAMES.get(mod, mod): "on"}} for mod in modifiers]


def long_tap_parameters() -> dict[str, object]:
    return {"basic.to_if_alone_timeout_milliseconds": LONG_TAP_TIMEOUT_MILLISECONDS}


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


def _key_manipulators(key, details, layer_num, max_layer) -> list[dict]:
    """The Karabiner manipulators for one key setting. Raises ValueError,
    TypeError, KeyError or AttributeError if the setting can't be converted."""
    manipulators = _setting_manipulators(key, details, layer_num, max_layer)
    for manipulator in manipulators:
        _hold_caps_lock(manipulator)
    return [variant for manipulator in manipulators
            for variant in _in_any_order(key, manipulator)]


def _in_any_order(key: str, manipulator: dict) -> list[dict]:
    """A chord of only modifiers (both Shifts, say) as one manipulator per
    key, each with that key pressed last while the others are held, so the
    chord works in any order. Other settings are returned unchanged.

    Karabiner's own "Press Left Shift and Right Shift together to toggle Caps
    Lock" rule does the same. A chord with a regular key uses
    from.simultaneous, which already accepts any order.
    """
    keys = [k.strip() for k in key.split(',')]
    if len(keys) < 2 or not all(k in modification_keys for k in keys):
        return [manipulator]
    variants = []
    for last in keys:
        variant = copy.deepcopy(manipulator)
        variant['from']['key_code'] = last
        variant['from']['modifiers']['mandatory'] = [k for k in keys if k != last]
        variants.append(variant)
    return variants


def _hold_caps_lock(manipulator: dict) -> None:
    """Hold each Caps Lock this manipulator sends long enough for macOS to
    notice it. In `to`, a trailing vk_none makes the hold apply rather than
    following the physical key's release, as Karabiner's docs show."""
    for field in ('to', 'to_if_alone', 'to_after_key_up'):
        events = manipulator.get(field) or []
        for event in events:
            if event.get('key_code') == 'caps_lock':
                event.setdefault('hold_down_milliseconds', CAPS_LOCK_HOLD_MILLISECONDS)
        if field == 'to' and events and events[-1].get('key_code') == 'caps_lock':
            events.append({'key_code': 'vk_none'})


def _layer_tap(key: str, details: dict) -> dict:
    """All LTs use the same layer and tap. Release order also needs the
    other bindings, so binding_manipulators adds it after conversion."""
    release_order = uses_release_order(details)
    if release_order is None:
        raise ValueError(
            "release_order must be true or false; legacy hold_delay must be "
            "a whole number from 0 to 500 ms"
        )

    # data is a layer number or 'number|tap key'.
    layer, _, output = str(details['data']).partition('|')
    target = int(layer)
    parts = output.split(' + ') if output else []
    one_shot = is_one_shot_tap(parts)
    tap: list[dict[str, object]]
    if one_shot:
        tap = one_shot_events(parts)
    elif parts:
        tap = [{'key_code': parts[-1]}]
        modifiers = [mod for mod in parts[:-1] if mod in modification_keys]
        if modifiers:
            tap[0]['modifiers'] = modifiers
    else:
        # Original key, or the first non-modifier in a chord.
        sources = [part.strip() for part in key.split(',')]
        original = next((k for k in sources if k not in modification_keys), sources[0])
        tap = [{'key_code': original}]

    actions: dict = {
        'to': [{'set_variable': {'name': f'layer{target}', 'value': 1}}],
        'to_after_key_up': [{'set_variable': {'name': f'layer{target}', 'value': 0}}],
        'to_if_alone': tap,
    }
    if one_shot or release_order:
        actions['parameters'] = long_tap_parameters()
    return actions


def _setting_manipulators(key, details, layer_num, max_layer) -> list[dict]:
    key_data = details['data']
    key_type = details['type']
    apps = details.get('app', None)
    if_variable = details.get('if', None)

    from_dict = build_from_dict(key)
    conditions = build_conditions(layer_num, max_layer, apps)

    # Add custom 'if' variable condition if present
    if if_variable and key_type == 'conditional':
        raise ValueError("Choose Get or Toggle, not both. Remove the condition "
                         "or confirm the toggle again.")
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
        manipulator.update(_layer_tap(key, details))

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
            return []
        # Held, the key acts as the modifiers. Tapped, they apply to
        # the next key pressed.
        to_event: dict[str, object] = {"key_code": modifiers[0]}
        if modifiers[1:]:
            to_event["modifiers"] = modifiers[1:]
        manipulator.update({
            "to": [to_event],
            "to_if_alone": one_shot_events(modifiers),
            "parameters": long_tap_parameters()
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

        # Manipulator 2: When var=1, set to 0
        manipulator_off = manipulator.copy()
        manipulator_off['conditions'] = list(manipulator_off['conditions'])
        manipulator_off['conditions'].append({
            "type": "variable_if",
            "name": var_name,
            "value": 1
        })
        manipulator_off['to'] = [{"set_variable": {"name": var_name, "value": 0}}]

        return [manipulator_on, manipulator_off]

    else:
        raise ValueError(f"unknown type '{key_type}'")

    return [manipulator]


def precedence(key: str) -> tuple[int, int, str]:
    """Sort key putting a layer's more specific settings first.

    Karabiner uses the first manipulator that matches, top to bottom. A plain
    `j` also matches while Command is held, and starts before a `j,k` chord
    can, so chords come first (bigger ones first), then shortcuts with more
    modifiers, then single keys. Key name breaks ties.
    """
    parts = [part.strip() for part in key.split(',')]
    regular = [part for part in parts if part not in modification_keys]
    # A chord of only modifiers is one key pressed with the others held.
    keys = max(1, len(regular))

    return -keys, -(len(parts) - keys), key


def binding_manipulators(yaml_data: dict) -> list[tuple[str, list[dict]]]:
    """Each key setting's binding_label and Karabiner manipulators, in the
    order they go in the rule (see precedence).

    Raises MergeError naming the first key setting that can't be converted.
    """
    layers = yaml_data['layers']
    max_layer = max((int(layer) for layer in layers), default=0)
    # Convert once so a roll can use the source binding and a hold the target.
    converted: dict[int, dict[str, list[dict]]] = {}
    result = []
    ordered = []
    for number, keys in sorted(layers.items(), key=lambda item: int(item[0])):
        layer = int(number)
        converted[layer] = {}
        for key in sorted(keys, key=lambda k: precedence(str(k))):
            label = binding_label(layer, key)
            setting = keys[key]
            actions = _converted(label, key, setting, layer, max_layer)
            code = canonical_key_code(str(key))
            converted[layer][code] = actions
            result.append((label, actions))
            if uses_release_order(setting):
                target = layer_target(setting['type'], setting['data'])
                if target is not None and target > layer:
                    ordered.append((layer, code, target, label))

    # Finish higher LTs first: a destination shortcut can itself be an LT.
    # Put captures before ordinary mappings so a pending key sees a third
    # press before the mapping for that key consumes it.
    captures = []
    for layer, code, target, label in reversed(ordered):
        helpers = _release_order(
            layer, code, converted[layer], converted.get(target, {}), target, max_layer,
        )
        captures.append((label, helpers))
    return captures + result


def _converted(label: str, key: str, details: dict, layer_num: int,
               max_layer: int) -> list[dict]:
    """_key_manipulators for a key setting, or MergeError naming it."""
    try:
        manipulators = _key_manipulators(key, details, layer_num, max_layer)
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        logger.exception("Couldn't convert %s: %r", label, details)
        raise MergeError(f"{label} can't be converted ({e}).") from e
    return fix_legacy_key_codes(manipulators)


# A physical key must be named to replay it after LT goes up. Include keys
# with no mapping on either layer: rolling Space + an unmapped x still types " x".
TYPING_KEYS = frozenset(rl_to_kb_key_map.values()) - modification_keys - {'caps_lock'}


def _on_other_key(events: list[dict]) -> list[dict]:
    # Karabiner's "any" matches one HID usage page, not all keyboard keys.
    pages = ('key_code', 'consumer_key_code', 'apple_vendor_keyboard_key_code',
             'apple_vendor_top_case_key_code')
    return [{
        'other_keys': [{'any': page, 'modifiers': {'optional': ['any']}}
                       for page in pages],
        'to': events,
    }]


def _pending_output(key: str, bindings: list[dict], layer_conditions: int,
                    pending: dict) -> list[dict] | None:
    """Replay a single-key action, or the physical key when a guard fails.
    Bindings with a hold/release lifecycle must instead run normally."""
    plain = {'key_code': key, 'repeat': False}
    if not bindings:
        return [{**plain, 'conditions': [pending]}]
    if len(bindings) != 1:
        return None
    binding = bindings[0]
    if ('to_after_key_up' in binding or 'to_if_alone' in binding
            or any(e.get('key_code') in modification_keys for e in binding['to'])):
        return None

    # The layer may no longer be current on release. Keep only app and Get
    # guards, falling back to the original key exactly once if any fail.
    guards = binding['conditions'][layer_conditions:]
    events = [{**event, 'conditions': [pending, *guards]} for event in binding['to']]
    for i, guard in enumerate(guards):
        opposite = {**guard, 'type': guard['type'].removesuffix('_if') + '_unless'}
        events.append({**plain, 'conditions': [pending, *guards[:i], opposite]})
    return events


def _release_order(layer: int, key: str, source: dict[str, list[dict]],
                   destination: dict[str, list[dict]], target: int,
                   max_layer: int) -> list[dict]:
    """Arm on LT down, buffer one typing key, then commit on the first
    release or a third press. The layer itself is on throughout, so nested
    layer keys and subsequent presses use their ordinary mappings.

    The per-LT variable is 1 while armed, the key name while pending and
    0 once resolved. Karabiner filters an entire event list before posting
    any of it. Guard cleanup too: a late key-up must not cancel a new roll.
    """
    name = f"kbk_lt_{layer}_{key.replace(',', '+')}"
    armed = {'type': 'variable_if', 'name': name, 'value': 1}
    clear = {'set_variable': {'name': name, 'value': 0}}
    active = build_conditions(target, max_layer, None)
    source_conditions = len(build_conditions(layer, max_layer, None))
    helpers = []
    rolls = []

    # Preserve destination chords/shortcuts ahead of the plain-key captures.
    for other, bindings in destination.items():
        if ',' in other:
            for binding in bindings:
                helpers.append({
                    **binding,
                    'conditions': [armed, *binding['conditions']],
                    'to': [clear, *binding['to']],
                })

    keys = TYPING_KEYS | source.keys() | destination.keys()
    for other in sorted(keys - modification_keys - {key}):
        if ',' in other:
            continue
        pending = {**armed, 'value': other}
        base = _pending_output(other, source.get(other, []), source_conditions, pending)
        held = _pending_output(other, destination.get(other, []), len(active), pending)
        if base is None or held is None:
            continue
        rolls.extend(base)
        commit = [*held, {**clear, 'conditions': [pending]}]
        helpers.append({
            'type': 'basic',
            'from': build_from_dict(other),
            'conditions': [armed, *active],
            'to': [{'set_variable': {'name': name, 'value': other}}],
            # to_if_alone restores modifiers held at key-down (e.g. Shift
            # released before E). A scroll can cancel it, so keep a fallback.
            # The first path to fire clears pending, disabling the others.
            'to_if_alone': commit,
            'parameters': long_tap_parameters(),
            'to_after_key_up': commit,
            'to_if_other_key_pressed': _on_other_key(commit),
        })

    for lt in source[key]:
        lt['to'].append({'set_variable': {'name': name, 'value': 1}})
        # Non-typing keys (e.g. Tab mapped to MO) bypass the helpers. End
        # the decision without interrupting their original down/up actions.
        lt['to_if_other_key_pressed'] = _on_other_key([{**clear, 'conditions': [armed]}])
        rolling = [{**armed, 'type': 'variable_unless', 'value': value}
                   for value in (0, 1)]
        lt['to_after_key_up'] = [
            *({**event, 'conditions': rolling} for event in lt['to_if_alone']),
            *rolls, clear, *lt['to_after_key_up'],
        ]
    return helpers


def build_rule(bindings: list[tuple[str, list[dict]]]) -> dict:
    """The Karabiner rule made of binding_manipulators' output."""
    karabiner_rule: dict = {
        "description": RULE_DESCRIPTION,
        "manipulators": [m for _, manipulators in bindings for m in manipulators],
    }
    if not config.enabled_flag:
        karabiner_rule["enabled"] = False
    return karabiner_rule


def yaml_to_karabiner(yaml_data: dict) -> dict:
    """The Karabiner rule for a keyboard. Raises MergeError."""
    return build_rule(binding_manipulators(yaml_data))


def set_enabled_flag() -> None:
    """At startup, read whether our rule is on. If karabiner.json can't be
    read, the switch shows ON and the error banner says why."""
    config.enabled_flag = True
    try:
        rules = profile_rules(get_selected_profile(load_karabiner_config()))
    except MergeError as e:
        notices.report("Couldn't read Karabiner-Elements settings", str(e))
        return
    rule = find_rule_by_description(rules, RULE_DESCRIPTION)
    if rule is None:
        logger.info("Rule '%s' is not in the selected profile yet", RULE_DESCRIPTION)
    else:
        config.enabled_flag = bool(rule.get('enabled', True))


def write_enabled_flag(enabled: bool) -> bool:
    """Turn our rule on or off in karabiner.json.

    If the rule isn't there yet nothing is written; the next merge uses
    config.enabled_flag. Returns False, after showing why in the error
    banner, if karabiner.json couldn't be changed.
    """
    try:
        config_data = load_karabiner_config()
        rules = profile_rules(get_selected_profile(config_data))
        rule = find_rule_by_description(rules, RULE_DESCRIPTION)
        if rule is None:
            logger.info("Rule '%s' not merged yet; not writing 'enabled'", RULE_DESCRIPTION)
            return True
        if enabled:
            rule.pop('enabled', None)  # Enabled is the default
        else:
            rule['enabled'] = False
        save_karabiner_config(config_data)
    except MergeError as e:
        notices.report(f"Couldn't turn the keyboard {'on' if enabled else 'off'}", str(e))
        return False
    logger.info("Rule '%s' turned %s", RULE_DESCRIPTION, 'on' if enabled else 'off')
    return True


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


def lint_rules(rules: list[dict]) -> str | None:
    """Ask Karabiner-Elements whether it would accept rules.

    Returns Karabiner's error output if it would reject any of them, one
    line per bad rule, or None if they are fine. Also returns None, with a
    warning in the log, when karabiner_cli is missing or cannot run, so
    merging still works without it.
    """
    if not os.path.isfile(KARABINER_CLI):
        logger.warning("Not checking the rule: %s not found", KARABINER_CLI)
        return None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'kbkeyboard.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'title': 'KarabinerKeyboard', 'rules': rules}, f)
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


def describe_lint_errors(output: str) -> str:
    """Shorten karabiner_cli's output for the error banner.

    '`Layer 1, key j` error: `to` entry error: `key_code` error: unknown
    key_code: `"x"`' becomes 'Layer 1, key j: unknown key_code: "x"'. Lines
    in another shape are kept as they are.
    """
    problems = []
    for line in output.splitlines():
        match = re.match(r'`([^`]*)` error: (.*)', line.strip())
        if match:
            line = f"{match[1]}: {match[2].rsplit('error: ', 1)[-1]}"
        if line.strip():
            problems.append(line.replace('`', '').strip())
    return '; '.join(problems)


MERGE_FAILED = "Couldn't merge the keyboard"
WOULD_REJECT = "Karabiner-Elements would reject this keyboard"


class RemovalTarget(NamedTuple):
    """Snapshot of the selected profile, including the rule about to be removed."""
    profile_index: int
    profile: dict


def merge_into_karabiner_config(
    confirm_removal: Callable[[RemovalTarget], bool] | None = None,
) -> bool:
    """Merge the open keyboard's rule into the Karabiner configuration file
    and make it the active keyboard.

    Returns False if waiting for confirmation or after reporting an error.
    In either case karabiner.json is left unchanged.
    """
    try:
        if YAML_Config().merge_blocked:
            raise MergeError("The keyboard couldn't be fully loaded. Restore the "
                             "file or save an edit before merging.")
        bindings = binding_manipulators(YAML_Config().data)
        fingerprint = layers_fingerprint(YAML_Config().data)

        # Karabiner rejects the whole karabiner.json if one rule is invalid,
        # keeps running the old settings and opens its settings window. Check
        # first and leave the file alone if it would. Each key setting is
        # checked as a rule of its own, so Karabiner's errors name the key.
        lint_error = lint_rules([{'description': label, 'manipulators': manipulators}
                                 for label, manipulators in bindings if manipulators])
        if lint_error is not None:
            logger.error("karabiner_cli rejected the rule:\n%s", lint_error)
            notices.report(WOULD_REJECT, f"{describe_lint_errors(lint_error)}. "
                                         "karabiner.json was not changed.")
            return False

        new_rule = build_rule(bindings)
        config_data = load_karabiner_config()
        profile = get_selected_profile(config_data)
        rules = profile_rules(profile)
        existing_rule = find_rule_by_description(rules, RULE_DESCRIPTION)

        if not new_rule['manipulators']:
            # A keyboard with no key settings. Karabiner rejects the whole
            # file if a rule has no manipulators ("`manipulators` is missing
            # or empty"), keeps running the old settings and opens its
            # settings window. Removing the rule gives the intended result:
            # no changes to any key.
            if existing_rule:
                target = RemovalTarget(config_data['profiles'].index(profile), profile)
                if confirm_removal is not None and not confirm_removal(target):
                    return False
                rules.remove(existing_rule)
            logger.info("No key settings: rule '%s' removed", RULE_DESCRIPTION)
        elif existing_rule:
            rules[rules.index(existing_rule)] = new_rule
            logger.info("Rule '%s' updated", RULE_DESCRIPTION)
        else:
            rules.append(new_rule)
            logger.info("Rule '%s' added", RULE_DESCRIPTION)

        save_karabiner_config(config_data)
    except MergeError as e:
        notices.report(MERGE_FAILED, str(e))
        return False
    except Exception as e:  # a bug: still turn the button red and say what failed
        notices.report(MERGE_FAILED, f"{type(e).__name__}: {e}", traceback=True)
        return False
    notices.dismiss(MERGE_FAILED)
    notices.dismiss(WOULD_REJECT)
    manager = keyboard_manager()
    manager.set_active(manager.selected_id, fingerprint)
    return True
