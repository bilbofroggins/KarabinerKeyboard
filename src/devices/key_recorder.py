from src.logic.key_mappings import modification_keys, rl_to_kb_key_map


class KeyRecorder:
    """Turns what the user types into the steps of a binding.

    Each key that isn't a modifier is one step, together with the modifiers
    held down when it went down. Typing a then b gives [a], [b], also when b
    goes down before a comes up. Modifiers pressed and let go with no other
    key make a step of their own, e.g. [left_command].

    Only keys pressed while recording count, so a key still held from before
    recording started is ignored.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        # raylib key -> Karabiner name of each modifier held, in press order
        self._modifiers: dict[int, str] = {}
        # True once the held modifiers went into a step
        self._modifiers_used = False

    def poll(self, presses: list[int], held: set[int]) -> list[list[str]]:
        """The steps finished since the last poll.

        presses: raylib keys that went down since the last poll, in order.
        held: raylib keys down now.
        """
        steps: list[list[str]] = []
        for key in presses:
            name = rl_to_kb_key_map.get(key)
            if name is None:  # no Karabiner code for it
                continue
            if name in modification_keys:
                self._modifiers.setdefault(key, name)
            else:
                steps.append([*self._modifiers.values(), name])
                self._modifiers_used = True

        released = [key for key in self._modifiers if key not in held]
        if released and not self._modifiers_used:
            steps.append(list(self._modifiers.values()))
            self._modifiers_used = True
        for key in released:
            del self._modifiers[key]
        if not self._modifiers:
            self._modifiers_used = False
        return steps
