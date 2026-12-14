"""DejaVu Sans for text boxes, so any character typed or pasted shows as itself.

raylib's built-in font only has codepoints 32-255, and a raylib font holds a
fixed set of glyphs. So this loads the characters text boxes have needed so
far and reloads the font when a new one turns up. DejaVu has no glyphs for
some scripts (Chinese, Japanese) or for emoji; text boxes show those as a
grey MISSING box rather than as nothing.
"""

import logging
from typing import Any

import pyray as ray

from src.logic.global_state import GlobalState
from src.logic.paths import resource_path

logger = logging.getLogger(__name__)

# Twice the size text boxes draw at, so text stays sharp on Retina screens.
LOAD_SIZE = 40
# Loaded from the start so typical text never needs a reload.
COMMON = set(range(32, 127)) | set(range(160, 256)) | {ord(c) for c in '↵⇥□“”‘’–—…€•→←↑↓'}
MISSING = '□'


class TextFont:
    _font: Any = None  # a ray.Font; pyray has no type for it
    _codepoints: set[int] = set(COMMON)
    _missing: set[int] = set()  # loaded codepoints DejaVu has no glyph for
    # Replaced fonts, with the frame they were replaced in. Draw calls earlier
    # in that frame may still use their texture, so they are unloaded later.
    _replaced: list[tuple[Any, int]] = []
    _widths: dict[tuple[str, float], float] = {}

    @classmethod
    def font(cls, text: str = '') -> Any:
        """The font, with glyphs for every character in text."""
        cls._unload_replaced()
        missing = {ord(c) for c in text} - cls._codepoints
        if cls._font is None or missing:
            cls._codepoints |= missing
            new = cls._load(sorted(cls._codepoints))
            if cls._font is not None:
                cls._replaced.append((cls._font, GlobalState().frame))
            cls._font = new
            cls._missing = cls._codepoints_without_glyphs(new)
            cls._widths.clear()
        return cls._font

    @classmethod
    def has_glyph(cls, char: str) -> bool:
        cls.font(char)
        return ord(char) not in cls._missing

    @classmethod
    def width(cls, char: str, size: float) -> float:
        """How far drawing char moves along, at spacing 0."""
        key = (char, size)
        if key not in cls._widths:
            cls._widths[key] = ray.measure_text_ex(cls.font(char), char, size, 0).x
        return cls._widths[key]

    @staticmethod
    def _load(codepoints: list[int]) -> Any:
        array = ray.ffi.new('int[]', codepoints)
        font = ray.load_font_ex(resource_path('DejaVuSans.ttf'), LOAD_SIZE,
                                ray.ffi.cast('int *', array), len(codepoints))
        ray.set_texture_filter(font.texture, ray.TextureFilter.TEXTURE_FILTER_BILINEAR)
        logger.debug("Loaded text box font with %d glyphs", len(codepoints))
        return font

    @staticmethod
    def _codepoints_without_glyphs(font: Any) -> set[int]:
        # raylib leaves a codepoint the font lacks with no image and no advance.
        # A zero-width character such as U+200B looks the same, and showing
        # it is useful too: an invisible character in a command is a trap.
        return {font.glyphs[i].value for i in range(font.glyphCount)
                if font.glyphs[i].advanceX == 0 and font.glyphs[i].image.width == 0}

    @classmethod
    def _unload_replaced(cls) -> None:
        frame = GlobalState().frame
        keep = []
        for font, replaced_in in cls._replaced:
            if replaced_in < frame:
                ray.unload_font(font)
            else:
                keep.append((font, replaced_in))
        cls._replaced = keep
