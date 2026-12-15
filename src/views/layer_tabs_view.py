import pyray as ray

from src.components.drawing_helper import DrawingHelper
from src.config import config
from src.logic.global_state import GlobalState
from src.logic.keyboards import keyboard_manager
from src.logic.layer_colors import layer_color
from src.logic.merge_kb_config import merge_into_karabiner_config, write_enabled_flag
from src.logic.yaml_config import YAML_Config
from src.panels.base_panel import BaseView

PAD = config.small_padding
FONT = config.small_font_size
TAB_GAP = PAD                    # between two tabs
ROW_STEP = FONT + PAD * 4        # from one row of tabs to the next
TOGGLE_FROM_RIGHT = 300          # the ON/OFF switch's distance from the right edge
DELETE_QUESTION = "Delete?"
YES_COLOR = (0, 228, 48, 255)    # raylib GREEN
NO_COLOR = (230, 41, 55, 255)    # raylib RED


def tab_label(layer: int) -> str:
    return "Default" if layer == 0 else str(layer)


class LayerTabsView(BaseView):
    def __init__(self, layer, on_layer_deleted):
        """on_layer_deleted(layer, removed_keys) runs after a layer is deleted."""
        super().__init__()
        self.current_layer = layer
        self.on_layer_deleted = on_layer_deleted
        self.confirming_delete = None  # the layer whose tab asks "Delete?"
        self.merge_feedback_frame = 0
        self.merge_feedback_state = None  # None, 'success', or 'failure'

    def draw_layer_text(self, row, col):
        text = "Layers:"
        ray.draw_text(text, col, row, FONT, config.default_text_color)
        return col + ray.measure_text(text, FONT)

    def select_layer(self, layer):
        self.current_layer[0] = layer
        self.confirming_delete = None

    def draw_on_off_toggle(self, row, col):
        off_size = ray.measure_text("OFF", config.small_font_size)
        on_size = ray.measure_text("ON", config.small_font_size)

        def draw_callback(row, col):
            row += config.small_padding
            rect_width = 10
            ray.draw_text("OFF", col, row,
                          config.small_font_size, ray.DARKGRAY)
            col += config.generic_padding + off_size
            ray.draw_rectangle(col, row, rect_width, config.small_font_size, ray.DARKGRAY)
            if config.enabled_flag:
                ray.draw_circle(col, row + config.small_font_size // 2,
                                config.small_font_size // 2, ray.DARKGRAY)
                ray.draw_circle(col + rect_width, row + config.small_font_size // 2,
                                config.small_font_size // 2, ray.GREEN)
            else:
                ray.draw_circle(col + rect_width, row + config.small_font_size // 2,
                                config.small_font_size // 2,
                                ray.GREEN if config.enabled_flag else ray.DARKGRAY)
                ray.draw_circle(col, row + config.small_font_size // 2,
                                config.small_font_size // 2,
                                ray.DARKGRAY if config.enabled_flag else ray.BLACK)
            ray.draw_text("ON", col + config.generic_padding + config.small_padding, row,
                          config.small_font_size, ray.DARKGRAY)
        def hover_callback(row, col):
            draw_callback(row, col)
        def click_callback():
            # Flip the switch only once karabiner.json agrees, so it never
            # shows a state Karabiner isn't in.
            enabled = not config.enabled_flag
            if write_enabled_flag(enabled):
                config.enabled_flag = enabled

        DrawingHelper.generic_clickable(
            row, col,
            config.generic_padding + off_size + config.generic_padding + config.small_padding + on_size, config.small_font_size + config.small_padding*2,
            draw_callback, hover_callback, click_callback
        )

    def delete_layer(self, layer):
        self.confirming_delete = None
        removed = YAML_Config().delete_layer(layer)
        self.on_layer_deleted(layer, removed)

    def ask_to_delete(self, layer):
        self.confirming_delete = layer

    def cancel_delete(self):
        self.confirming_delete = None

    # ---- tabs ----------------------------------------------------------------
    # Each tab is a box FONT + 2*PAD high whose top-left corner is
    # (x, row - PAD); its label is drawn at (x + PAD, row). The open layer's
    # tab has a frame PAD wider on every side.

    @staticmethod
    def _label_width(layer):
        # At least FONT wide, so a one-digit tab is still easy to click.
        return max(FONT, ray.measure_text(tab_label(layer), FONT))

    @staticmethod
    def _close_width(layer):
        return PAD * 2 + FONT if layer > 0 else 0

    def tab_width(self, layer):
        if layer == self.confirming_delete:
            return self._question_width()
        return PAD + self._label_width(layer) + PAD + self._close_width(layer)

    @staticmethod
    def _answer_width(text):
        return ray.measure_text(text, FONT) + PAD * 2

    def _question_width(self):
        return (PAD + ray.measure_text(DELETE_QUESTION, FONT) + PAD * 2
                + self._answer_width("Yes") + PAD + self._answer_width("No") + PAD)

    def _draw_frame_if_open(self, layer, row, x, width):
        if layer == self.current_layer[0]:
            ray.draw_rectangle(x - PAD, row - PAD * 2, width + PAD * 2, FONT + PAD * 4,
                               config.error_color)

    def draw_tab(self, layer, row, x):
        width = self.tab_width(layer)
        label = tab_label(layer)
        label_area = PAD + self._label_width(layer) + PAD

        def draw(background):
            def callback(row, col):
                self._draw_frame_if_open(layer, row, x, width)
                ray.draw_rectangle(x, row - PAD, width, FONT + PAD * 2, background)
                text_x = x + PAD + (self._label_width(layer) - ray.measure_text(label, FONT)) // 2
                ray.draw_text(label, text_x, row, FONT, config.default_text_color)
            return callback

        DrawingHelper.generic_clickable(
            row - PAD, x, label_area, FONT + PAD * 2,
            lambda r, c: draw(layer_color(layer))(row, x),
            lambda r, c: draw(config.error_color)(row, x),
            self.select_layer, [layer])

        if layer > 0:
            DrawingHelper.clickable_link("x", row, x + width - FONT, FONT, ray.MAROON,
                                         self.ask_to_delete, [layer])

    def _draw_answer(self, text, row, x, color, text_color, callback, args):
        """A small Yes/No button inside the question; returns its width."""
        width = self._answer_width(text)
        top = row - PAD + 2
        height = FONT + PAD * 2 - 4

        def draw(background):
            ray.draw_rectangle(x, top, width, height, background)
            ray.draw_text(text, x + PAD, row, FONT, text_color)

        DrawingHelper.generic_clickable(
            top, x, width, height,
            lambda r, c: draw(color),
            lambda r, c: draw(DrawingHelper.brighten(color, 60)),
            callback, args)
        return width

    def draw_delete_question(self, layer, row, x):
        """Draw 'Delete? Yes No' in place of the layer's tab. Yes also
        deletes the keys that switch to the layer."""
        width = self._question_width()
        self._draw_frame_if_open(layer, row, x, width)
        ray.draw_rectangle(x, row - PAD, width, FONT + PAD * 2, layer_color(layer))
        col = x + PAD
        ray.draw_text(DELETE_QUESTION, col, row, FONT, config.default_text_color)
        col += ray.measure_text(DELETE_QUESTION, FONT) + PAD * 2
        col += self._draw_answer("Yes", row, col, YES_COLOR, config.default_text_color,
                                 self.delete_layer, [layer]) + PAD
        self._draw_answer("No", row, col, NO_COLOR, ray.WHITE, self.cancel_delete, [])

    def draw_tabs(self, row, col):
        """Draw the layer tabs, the ON/OFF switch and the Merge button.
        Tabs that don't fit before the switch go on further rows. Returns
        the row just below the last row of tabs."""
        top_row = row
        # Room for the open tab's frame after "Layers:"
        first_x = self.draw_layer_text(row, col) + PAD * 2
        right_limit = config.window_width - TOGGLE_FROM_RIGHT - config.generic_padding

        x = first_x
        for layer in YAML_Config().layers():
            width = self.tab_width(layer)
            if x > first_x and x + width + PAD > right_limit:
                row += ROW_STEP
                x = first_x
            if layer == self.confirming_delete:
                self.draw_delete_question(layer, row, x)
            else:
                self.draw_tab(layer, row, x)
            x += width + TAB_GAP

        self.draw_on_off_toggle(top_row - PAD, config.window_width - TOGGLE_FROM_RIGHT)
        self.draw_merge_button(top_row - PAD, config.window_width)
        return row + FONT

    # ---- merge button ----------------------------------------------------------

    def merge_button_callback(self):
        """Wrapper for merge that tracks success/failure state."""
        success = merge_into_karabiner_config()
        self.merge_feedback_frame = GlobalState().frame
        self.merge_feedback_state = 'success' if success else 'failure'

    def get_merge_feedback_state(self):
        """Check if merge button should still show feedback state.

        Returns 'success', 'failure', or None based on feedback state.
        Feedback displays for 2 seconds (120 frames at 60fps).
        """
        if self.merge_feedback_state is None:
            return None
        frames_to_show_feedback = 120  # 2 seconds at 60fps
        if GlobalState().frame - self.merge_feedback_frame > frames_to_show_feedback:
            self.merge_feedback_state = None
            return None
        return self.merge_feedback_state

    def merge_button_look(self):
        """The Merge button's text and colour: the result of the last click
        for 2 seconds, then whether the open keyboard is what was merged."""
        feedback_state = self.get_merge_feedback_state()
        if feedback_state == 'success':
            return "Merged Successfully!", ray.GREEN
        if feedback_state == 'failure':
            return "Not merged", ray.RED
        manager = keyboard_manager()
        status = manager.merge_status(manager.selected_id)
        if status == 'not_active':
            return "Use this keyboard ->", config.unmerged_color
        if status == 'changed':
            return "Merge changes ->", config.unmerged_color
        if status == 'merged':
            return "Merged", config.disabled_color
        return "Merge to Config ->", config.button_color  # 'unknown'

    def draw_merge_button(self, row, right_edge):
        """Draw merge button with success/failure feedback."""
        text, bg_color = self.merge_button_look()
        hover_bg_color = DrawingHelper.brighten(bg_color)

        text_width = ray.measure_text(text, config.small_font_size)
        button_width = text_width + config.small_padding * 2
        col = right_edge - button_width

        def draw_callback(row, col):
            ray.draw_rectangle(col, row,
                               button_width,
                               config.small_font_size + config.small_padding * 2,
                               bg_color)
            ray.draw_text(text, col + config.small_padding, row + config.small_padding,
                          config.small_font_size, config.default_text_color)

        def hover_callback(row, col):
            ray.draw_rectangle(col, row,
                               button_width,
                               config.small_font_size + config.small_padding * 2,
                               hover_bg_color)
            ray.draw_text(text, col + config.small_padding, row + config.small_padding,
                          config.small_font_size, DrawingHelper.brighten(config.default_text_color))

        DrawingHelper.generic_clickable(
            row, col,
            button_width, config.small_font_size + config.small_padding * 2,
            draw_callback, hover_callback, self.merge_button_callback, []
        )
