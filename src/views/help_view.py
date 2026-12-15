import pyray as ray

from src import analytics
from src.components.banner import wrap
from src.components.drawing_helper import DrawingHelper
from src.config import config
from src.panels.base_panel import BaseView
from src.versions.updater import State, Updater
from src.versions.version import __version__

TEXT_WIDTH = 560  # pixels; the statistics explanation wraps at this width


class HelpView(BaseView):
    def __init__(self, updater: Updater):
        super().__init__()
        self.updater = updater

    def draw_help(self, start_x, start_y):
        size = config.font_size
        color = config.default_text_color
        ray.draw_text(f"Version: {__version__}", start_x, start_y, size, color)
        start_y += size * 3

        snap = self.updater.snapshot()
        if snap.state in (State.DOWNLOADING, State.VERIFYING, State.RESTARTING):
            ray.draw_text(f"Updating to {snap.latest}...", start_x, start_y, size, color)
            start_y += size * 3
        elif self.updater.can_install:
            ray.draw_text(f"Update available: {snap.latest}", start_x, start_y, size, color)
            start_y += size * 2
            DrawingHelper.clickable_link("Update", start_y, start_x, size, color,
                                         self.updater.install)
            start_y += size * 3

        self.draw_statistics(start_x, start_y)

    def draw_statistics(self, start_x: int, start_y: int) -> None:
        size = config.font_size
        color = config.default_text_color
        reason = analytics.off_reason()
        if reason is None:
            status = "On (preview: events go to app.log)" if analytics.preview() else "On"
        elif reason == "turned off":
            status = "Off"
        else:
            status = f"Off ({reason})"
        label = f"Anonymous usage statistics: {status}"
        ray.draw_text(label, start_x, start_y, size, color)
        if analytics.can_change():
            col = start_x + ray.measure_text(label, size) + config.generic_padding
            if reason is None:
                DrawingHelper.clickable_link("Turn off", start_y, col, size, color,
                                             analytics.turn_off)
            else:
                DrawingHelper.clickable_link("Turn on", start_y, col, size, color,
                                             analytics.turn_on)
        width = min(TEXT_WIDTH, config.window_width - start_x - config.generic_padding)
        row = start_y + size + config.small_padding * 2
        for line in wrap(analytics.what_is_sent(reason is None), width, size):
            ray.draw_text(line, start_x, row, size, config.hint_color)
            row += size + config.small_padding
