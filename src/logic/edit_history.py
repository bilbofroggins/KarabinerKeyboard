"""Session history for one keyboard. Only confirmed layers belong here."""
from copy import deepcopy
from typing import Literal

Action = Literal['undo', 'redo', 'reset']
Layers = dict[int, dict]


class EditHistory:
    def __init__(self, layers: Layers) -> None:
        self._states = [deepcopy(layers)]
        self._index = 0

    def matches(self, layers: Layers) -> bool:
        # A key removed and re-added at the end can have different priority.
        current = self._states[self._index]
        return current == layers and all(
            list(keys) == list(layers[number]) for number, keys in current.items()
        )

    def record(self, layers: Layers) -> None:
        if self.matches(layers):
            return
        self._index += 1
        self._states[self._index:] = [deepcopy(layers)]

    def available(self, action: Action) -> bool:
        if action == 'undo':
            return self._index > 0
        if action == 'redo':
            return self._index + 1 < len(self._states)
        return not self.matches(self._states[0])

    def apply(self, action: Action) -> Layers:
        """Return editable data, never the stored snapshot. Reset is undoable."""
        if self.available(action):
            if action == 'reset':
                self.record(self._states[0])
            else:
                self._index += 1 if action == 'redo' else -1
        return deepcopy(self._states[self._index])
