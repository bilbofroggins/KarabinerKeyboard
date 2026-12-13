import pyray as ray

from src.logic.key_mappings import rl_to_kb_key_map, modification_keys


class KeyboardController():
    last_frame_pressed_keys = set()
    pressed_keys = set()
    keys_held_down = set()

    @classmethod
    def update(cls):
        cls.last_frame_pressed_keys = cls.pressed_keys.copy()
        # macOS sends no key-up for caps lock. GLFW reports a press when the lock
        # turns on and a release when it turns off, so we can't tell when the key is
        # physically let go. Treat every toggle as a tap that lasts one frame.
        cls.pressed_keys.discard(ray.KEY_CAPS_LOCK)

        # Check for all key presses since the last frame
        pressed_key = ray.get_key_pressed()
        while pressed_key != 0:  # Loop until the queue is empty
            cls.pressed_keys.add(pressed_key)
            pressed_key = ray.get_key_pressed()

        # Turning caps lock off arrives as a release. Skip it when the window is
        # unfocused: GLFW releases every held key on focus loss, which would
        # otherwise register as a caps lock tap.
        if ray.is_key_released(ray.KEY_CAPS_LOCK) and ray.is_window_focused():
            cls.pressed_keys.add(ray.KEY_CAPS_LOCK)

        to_remove = []
        for key in cls.pressed_keys:
            if key != ray.KEY_CAPS_LOCK and ray.is_key_up(key):
                to_remove.append(key)
        for key in to_remove:
            cls.pressed_keys.remove(key)

    @classmethod
    def removed_keys(cls):
        return cls.last_frame_pressed_keys - cls.pressed_keys

    @classmethod
    def added_keys(cls):
        return cls.pressed_keys - cls.last_frame_pressed_keys

    @classmethod
    def listen_to_keys(cls):
        if len(cls.keys_held_down) and len(KeyboardController.removed_keys()):
            # Keys raylib reports that have no Karabiner code are ignored.
            kb_keys = [rl_to_kb_key_map[key] for key in cls.keys_held_down
                       if key in rl_to_kb_key_map]
            # Put the mod keys in first, then normal keys
            to_add = [k for k in kb_keys if k in modification_keys]
            to_add += [k for k in kb_keys if k not in modification_keys]

            cls.keys_held_down = set()
            return to_add[:]
        for key in KeyboardController.added_keys():
            cls.keys_held_down.add(key)