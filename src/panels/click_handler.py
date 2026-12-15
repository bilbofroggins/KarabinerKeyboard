import pyray as ray

from src.logic.notices import notices


class ClickHandler:
    stack = []

    @staticmethod
    def block_underlay() -> None:
        ClickHandler.stack.clear()

    @staticmethod
    def append(callback, args):
        ClickHandler.stack.append((callback, args))

def handle_clicks():
    """Run the click callback of the topmost thing under the mouse.

    An error in a callback is a bug, but quitting would lose the user's
    place, so it is logged and shown in the error banner instead.
    """
    while ClickHandler.stack:
        callback, args = ClickHandler.stack.pop()
        if ray.is_mouse_button_pressed(ray.MouseButton.MOUSE_BUTTON_LEFT):
            try:
                callback(*args)
            except Exception as e:
                notices.report("Something went wrong", f"{type(e).__name__}: {e}",
                               traceback=True)
            break

    ClickHandler.stack = []
