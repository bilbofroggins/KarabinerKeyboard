"""The last hovered control in this frame supplies the tooltip."""

import pyray as ray

from src.config import config

_pending: tuple[str, tuple[int, int] | None] | None = None
_last: tuple[str, tuple[int, int] | None] | None = None
_since = 0.0


def begin_frame() -> None:
    global _pending
    _pending = None


def hover(text: str, *, bounds: tuple[int, int] | None = None) -> None:
    """Queue a tip after hit testing. Bounds are the control's top and bottom."""
    global _pending
    _pending = (text, bounds)


def wrap_text(text: str, width: int) -> list[str]:
    """Wrap small-font guidance at word boundaries, preserving line breaks."""
    lines = []
    for paragraph in text.splitlines():
        line = ''
        for word in paragraph.split():
            candidate = f'{line} {word}' if line else word
            if line and ray.measure_text(candidate, config.small_font_size) > width:
                lines.append(line)
                line = word
            else:
                line = candidate
        if line:
            lines.append(line)
    return lines


def draw_tooltip() -> None:
    global _last, _since
    if _last != _pending:
        _last = _pending
        _since = ray.get_time()
    if _pending is None or ray.get_time() - _since < 0.45:
        return
    text, bounds = _pending
    mouse = ray.get_mouse_position()
    top, bottom = bounds or (int(mouse.y) - config.font_size,
                             int(mouse.y) + config.font_size)
    pad = config.small_padding
    size = config.small_font_size
    lines = wrap_text(text, min(420, config.window_width - 4 * pad))
    if not lines:
        return
    width = max(ray.measure_text(line, size) for line in lines) + 2 * pad
    height = len(lines) * (size + pad) + pad
    x = max(pad, min(int(mouse.x), config.window_width - width - pad))
    y = top - height - pad
    if y < pad:
        y = bottom + pad
        if y + height > config.window_height - pad:
            return  # Neither side fits; never obscure the control.
    ray.draw_rectangle(x, y, width, height, ray.BLACK)
    for line in lines:
        ray.draw_text(line, x + pad, y + pad, size, ray.WHITE)
        y += size + pad
