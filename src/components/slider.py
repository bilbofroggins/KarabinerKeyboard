import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.config import config
from src.devices.mouse_controller import MouseController
from src.panels.click_handler import ClickHandler


class Slider:
    """Click or drag to pick a value from zero to maximum in equal steps."""

    def __init__(self, maximum: int, step: int) -> None:
        self.maximum = maximum
        self.step = step
        self.value = 0
        self._dragging = False

    def _pick(self, fraction: float) -> None:
        self._dragging = True
        position = min(1.0, max(0.0, fraction))
        self.value = round(position * self.maximum / self.step) * self.step

    def draw(self, row: int, col: int, width: int, height: int) -> None:
        mouse = ray.get_mouse_position()
        over = DrawingHelper.is_mouse_over(mouse.x, mouse.y, col, row, width, height)
        radius = height // 3
        start = col + radius
        length = max(1, width - 2 * radius)
        fraction = (mouse.x - start) / length
        if self._dragging:
            if ray.is_mouse_button_down(ray.MouseButton.MOUSE_BUTTON_LEFT):
                self._pick(fraction)
            else:
                self._dragging = False
        if over:
            # Defer the start of a drag so a banner can consume the click.
            ClickHandler.append(self._pick, [fraction])
        if over or self._dragging:
            MouseController.set_hand_mouse(True)

        y = row + height // 2
        filled = round(length * self.value / self.maximum)
        ray.draw_rectangle(start, y - 2, length, 4, config.disabled_color)
        ray.draw_rectangle(start, y - 2, filled, 4, config.active_tab_color)
        color = ray.WHITE if over or self._dragging else config.button_color
        ray.draw_circle(start + filled, y, radius, config.active_tab_color)
        ray.draw_circle(start + filled, y, radius - 2, color)
