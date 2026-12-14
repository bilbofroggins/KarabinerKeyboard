import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.config import config
from src.panels.base_panel import BaseView
from src.versions.updater import State, Updater
from src.versions.version import __version__


class HelpView(BaseView):
    def __init__(self, updater: Updater):
        super().__init__()
        self.updater = updater

    def draw_help(self, start_x, start_y):
        ray.draw_text(f"Version: {__version__}",
                      start_x, start_y, config.font_size, config.default_text_color)
        start_y += config.font_size * 5

        snap = self.updater.snapshot()
        if snap.state in (State.DOWNLOADING, State.VERIFYING, State.RESTARTING):
            ray.draw_text(f"Updating to {snap.latest}...",
                          start_x, start_y, config.font_size, config.default_text_color)
        elif self.updater.can_install:
            ray.draw_text(f"Update available: {snap.latest}",
                          start_x, start_y, config.font_size, config.default_text_color)
            start_y += config.font_size * 2
            DrawingHelper.clickable_link("Update", start_y, start_x, config.font_size,
                                         config.default_text_color, self.updater.install)
