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
from src.logic.key_mappings import is_one_shot_tap, modification_keys
from src.logic.keyboards import binding_label, keyboard_manager, layers_fingerprint
from src.logic.notices import describe_os_error, notices
from src.logic.paths import tilde
from src.logic.safe_write import write_text
from src.logic.yaml_config import (
    MAX_HOLD_DELAY_MS,
    YAML_Config,
    hold_delay_ms,
    layer_target,
)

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
# Karabiner treats 0 as never, so use a day for delayed LT and one-shot keys.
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
    delayed = manipulator.get('to_delayed_action') or {}
    lists = {name: manipulator.get(name) for name in
             ('to', 'to_if_alone', 'to_if_held_down', 'to_after_key_up')}
    lists |= {name: delayed.get(name) for name in ('to_if_invoked', 'to_if_canceled')}
    for field, events in lists.items():
        events = events or []
        for event in events:
            if event.get('key_code') == 'caps_lock':
                event.setdefault('hold_down_milliseconds', CAPS_LOCK_HOLD_MILLISECONDS)
        if field == 'to' and events and events[-1].get('key_code') == 'caps_lock':
            events.append({'key_code': 'vk_none'})


def waiting_variable(layer: int, key: str) -> str:
    """The variable that is 1 while a delayed LT key is down but its layer
    hasn't started yet, e.g. 'layer0_spacebar_waiting'."""
    return f"layer{layer}_{key.replace(',', '+')}_waiting"


def _variable_if(name: str, value: int) -> dict[str, object]:
    return {'type': 'variable_if', 'name': name, 'value': value}


def _layer_tap(key: str, details: dict, layer_num: int) -> dict:
    """Build the same tap action for instant and delayed LT bindings."""
    delay = hold_delay_ms(details)
    if delay is None:
        raise ValueError(
            f"hold_delay must be a whole number from 0 to {MAX_HOLD_DELAY_MS} ms"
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

    if delay:
        return _delayed_layer_tap(target, tap, delay, waiting_variable(layer_num, key))

    actions: dict = {
        'to': [{'set_variable': {'name': f'layer{target}', 'value': 1}}],
        'to_after_key_up': [{'set_variable': {'name': f'layer{target}', 'value': 0}}],
        'to_if_alone': tap,
    }
    if one_shot:
        actions['parameters'] = long_tap_parameters()
    return actions


def _delayed_layer_tap(
    target: int, tap: list[dict[str, object]], delay: int, waiting: str,
) -> dict:
    """The delay gates layer activation, not the tap on a lone release.

    An early second key cancels both timers and sends the tap before that key.
    Halt after the tap to avoid duplicates, but not on layer activation: only
    another key should cancel the release tap. key_up_value resets the layer
    only when this binding actually activated it.

    `waiting` is 1 from the press until the layer starts (Karabiner sends the
    key_up of `to` before to_if_held_down) or the key is released. A layer
    key of the target layer pressed meanwhile skips the delay (see
    _skip_delay_bindings): it sets `waiting` to 0 and turns the layer on
    before this binding cancels, so the condition drops the canceled tap,
    and to_after_key_up turns the layer off again. A canceled tap halts that,
    which is fine because then nothing turned the layer on.
    """
    tap[-1]['halt'] = True
    # Karabiner checks every event's conditions before sending the first, so
    # clearing `waiting` in the same list doesn't drop the tap.
    canceled = [
        {'set_variable': {'name': waiting, 'value': 0}},
        *({**copy.deepcopy(event), 'conditions': [_variable_if(waiting, 1)]}
          for event in tap),
    ]
    return {
        'to': [{'set_variable': {'name': waiting, 'value': 1, 'key_up_value': 0}}],
        'to_if_alone': tap,
        'to_delayed_action': {'to_if_canceled': canceled},
        'to_if_held_down': [{
            'set_variable': {'name': f'layer{target}', 'value': 1, 'key_up_value': 0},
        }],
        'to_after_key_up': [{'set_variable': {'name': f'layer{target}', 'value': 0}}],
        'parameters': {
            **long_tap_parameters(),
            'basic.to_if_held_down_threshold_milliseconds': delay,
            'basic.to_delayed_action_delay_milliseconds': delay,
        },
    }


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
        manipulator.update(_layer_tap(key, details, layer_num))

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


def precedence(
    key: str, delayed: frozenset[str] = frozenset(),
) -> tuple[int, bool, int, bool, str]:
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

    # Karabiner posts a rolling tap when it reaches the delayed LT, so put
    # Space before unrelated remaps (even Cmd+A), but bring Cmd+Space with
    # it so that shortcut still wins. Simultaneous chords stay first.
    priority = keys == 1 and not delayed.isdisjoint(regular or parts)
    return -keys, not priority, -(len(parts) - keys), key not in delayed, key


def binding_manipulators(yaml_data: dict) -> list[tuple[str, list[dict]]]:
    """Each key setting's binding_label and Karabiner manipulators, in the
    order they go in the rule (see precedence).

    Raises MergeError naming the first key setting that can't be converted.
    """
    layers = yaml_data['layers']
    max_layer = max((int(layer) for layer in layers), default=0)
    # Hand-written files may number layers as text.
    by_number = {int(layer): keys for layer, keys in layers.items()}
    result = []
    # Each layer's conditions exclude the others, so only the order within a
    # layer changes what a key does. Layers go in number order to read well.
    for layer, keys in sorted(layers.items(), key=lambda item: int(item[0])):
        layer_num = int(layer)
        delayed = frozenset(
            key for key, setting in keys.items()
            if isinstance(setting, dict) and hold_delay_ms(setting)
        )
        # First, so they act before the delayed key cancels (see
        # _delayed_layer_tap) and before this layer's own setting of the key.
        result.extend(_skip_delay_bindings(by_number, layer_num, max_layer))
        for key, details in sorted(
            keys.items(), key=lambda item: precedence(str(item[0]), delayed)
        ):
            label = binding_label(layer_num, key)
            result.append((label, _converted(label, key, details, layer_num, max_layer)))
    return result


def _converted(label: str, key: str, details: dict, layer_num: int,
               max_layer: int) -> list[dict]:
    """_key_manipulators for a key setting, or MergeError naming it."""
    try:
        manipulators = _key_manipulators(key, details, layer_num, max_layer)
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        logger.exception("Couldn't convert %s: %r", label, details)
        raise MergeError(f"{label} can't be converted ({e}).") from e
    return fix_legacy_key_codes(manipulators)


# Layer keys of a delayed LT's target layer that skip the delay.
SKIP_DELAY_TYPES = ('layer|MO', 'layer|LT')


def _skip_delay_bindings(layers: dict, layer_num: int,
                         max_layer: int) -> list[tuple[str, list[dict]]]:
    """Settings that let a delayed LT key on this layer go straight to
    another layer key of its target layer.

    Pressing Space (LT 2 with a delay) and then Tab (MO 4 on layer 2) before
    the delay ends would type a space and use Tab on this layer. Instead,
    while the delayed key is waiting, a copy of each MO and LT key of the
    target layer works here: it ends the wait, turns the target layer on
    and does what it does there, without its own delay. Chords aren't
    copied. Labelled like the target layer's setting, which is what a lint
    error in the copy would be about.
    """
    keys = layers[layer_num]
    result = []
    for key, setting in sorted(keys.items(), key=lambda item: str(item[0])):
        if not (isinstance(setting, dict) and setting.get('type') == 'layer|LT'
                and hold_delay_ms(setting)):
            continue
        target = layer_target(setting['type'], setting.get('data'))
        if target is None or not isinstance(layers.get(target), dict):
            continue
        target_keys = layers[target]
        waiting = waiting_variable(layer_num, str(key))
        for other, details in sorted(target_keys.items(), key=lambda item: str(item[0])):
            other = str(other)
            if (other == key or ',' in other or not isinstance(details, dict)
                    or details.get('type') not in SKIP_DELAY_TYPES):
                continue
            label = binding_label(target, other)
            instant = {name: value for name, value in details.items()
                       if name != 'hold_delay'}
            manipulators = _converted(label, other, instant, layer_num, max_layer)
            for manipulator in manipulators:
                manipulator['conditions'].append(_variable_if(waiting, 1))
                manipulator['to'] = [
                    {'set_variable': {'name': waiting, 'value': 0}},
                    {'set_variable': {'name': f'layer{target}', 'value': 1}},
                    *manipulator.get('to', []),
                ]
            result.append((label, manipulators))
    return result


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
