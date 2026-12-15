import pyray as ray

from src.config import config
from src.devices.keyboard_controller import KeyboardController
from src.logic.event_bus import EventBus
from src.logic.global_state import GlobalState
from src.logic.keyboards import keyboard_manager
from src.logic.layouts import Layout, app_catalog, resolve_layout
from src.panels.base_panel import BaseView
from src.views.key_view import KeyView

# Size of a 1x1 key at scale 1.0, and the space between keys.
BASE_KEY_WIDTH = 50
BASE_KEY_HEIGHT = 40
KEY_PADDING = 5


class KeyboardView(BaseView):
    """Draws the open keyboard's layout, scaled down to fit when it is wide."""

    def __init__(self, layer, current_key):
        super().__init__()
        self.layer = layer
        self.current_key = current_key
        self._key_views: list[KeyView] = []
        self._signature = None
        self.layout_missing_id: str | None = None

    def current_layout(self) -> Layout:
        layout_id = keyboard_manager().selected().layout
        layout, missing = resolve_layout(app_catalog(), layout_id)
        self.layout_missing_id = layout_id if missing else None
        return layout

    @staticmethod
    def scale_for(layout: Layout, max_width: float) -> float:
        natural = layout.width * (BASE_KEY_WIDTH + KEY_PADDING) - KEY_PADDING
        return min(1.0, max_width / natural) if natural > 0 else 1.0

    @staticmethod
    def pixel_height(layout: Layout, scale: float) -> int:
        unit_h = (BASE_KEY_HEIGHT + KEY_PADDING) * scale
        return round(layout.height * unit_h)

    def _build_key_views(self, layout: Layout, start_x: int, start_y: int, scale: float) -> None:
        unit_w = (BASE_KEY_WIDTH + KEY_PADDING) * scale
        unit_h = (BASE_KEY_HEIGHT + KEY_PADDING) * scale
        padding = KEY_PADDING * scale
        self._key_views = []
        for key in layout.keys:
            col = round(start_x + key.x * unit_w)
            row = round(start_y + key.y * unit_h)
            width = round(start_x + (key.x + key.w) * unit_w - padding) - col
            height = round(start_y + (key.y + key.h) * unit_h - padding) - row
            self._key_views.append(KeyView(
                self.layer, key, self.current_key, row, col,
                max(1, width), max(1, height), scale))

    def draw_keyboard(self, start_x, start_y, max_width=None, *, listen=True):
        """Draw the keyboard and return the row just below it."""
        if listen and GlobalState().input_focus == 'keyboard':
            keys = KeyboardController.listen_to_keys()
            if keys:
                GlobalState().input_focus = 'edit_view'
                self.current_key[0] = str(self.layer[0]) + ':' + ','.join(keys)
                EventBus().notify('key_click')

        layout = self.current_layout()
        if max_width is None:
            max_width = config.window_width - start_x - config.generic_padding
        scale = self.scale_for(layout, max_width)

        # KeyViews keep hover state between frames, so only rebuild them when
        # something that moves or changes a key is different.
        signature = (id(layout), self.layer[0], start_x, start_y, scale)
        if signature != self._signature:
            self._build_key_views(layout, start_x, start_y, scale)
            self._signature = signature

        for key_view in self._key_views:
            key_view.draw_key()

        if not any(key_view.is_hover for key_view in self._key_views):
            GlobalState().highlighted_keys = []

        row = start_y + self.pixel_height(layout, scale)
        if self.layout_missing_id:
            message = (f"Layout '{self.layout_missing_id}' not found; "
                       f"showing {layout.name}. Choose another in keyboard settings.")
            ray.draw_text(message, start_x, row, config.small_font_size, config.error_color)
            row += config.small_font_size + config.small_padding
        return row
