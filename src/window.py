
import pyray as ray

import src.panels.global_vars as g
from src.config import config
from src.devices.keyboard_controller import KeyboardController
from src.devices.mouse_controller import MouseController
from src.logic.bundle_ids import BundleIds
from src.logic.global_state import GlobalState
from src.logic.paths import resource_path
from src.panels.click_handler import handle_clicks
from src.panels.content_panel import ContentPanel
from src.panels.list_panel import ListPanel


class MyApp:
    def __init__(self):

        title = "Karabiner Keyboard"
        ray.set_config_flags(ray.ConfigFlags.FLAG_WINDOW_RESIZABLE)
        ray.init_window(config.window_width, config.window_height, title)
        ray.set_window_min_size(config.window_width, config.window_height)
        ray.set_target_fps(60)
        # Prevent escape key from quitting app
        ray.set_exit_key(ray.KeyboardKey.KEY_NULL)

        font_path = resource_path('DejaVuSans.ttf')

        # Unicode characters needed for keyboard display
        font_chars = [ord(char) for char in g.unicode_chars]

        # Create proper C pointer for raylib 5.5+ API
        font_chars_ptr = ray.ffi.new('int[]', font_chars)
        g.special_font.append(ray.load_font_ex(font_path, 48, ray.ffi.cast('int *', font_chars_ptr), len(font_chars)))
        trash_path = resource_path('trash.png')
        image = ray.load_image(trash_path)
        g.textures['trash'] = ray.load_texture_from_image(image)

        self.list_panel = ListPanel()
        self.content_panel = ContentPanel(self.list_panel)
        BundleIds()

    def run(self):
        # Also stop when an update is ready: update.sh waits for this process to exit
        while not ray.window_should_close() and not self.content_panel.updater.restart_requested:
            config.window_width = ray.get_screen_width()
            config.window_height = ray.get_screen_height()
            KeyboardController.update()

            for panel in g.panel_registry:
                panel.update()

            ray.begin_drawing()
            ray.clear_background(ray.RAYWHITE)

            for panel in g.panel_registry:
                panel.draw()

            MouseController.draw()
            handle_clicks()

            ray.end_drawing()
            GlobalState().tick()

        ray.close_window()
