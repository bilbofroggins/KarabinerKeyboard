from typing import Any

panel_registry = []
special_font = []
# Drawn with the bundled DejaVu font; window.py loads exactly these glyphs.
unicode_chars = {'?', '⌫', '⇥', '⇪', '↵', '⇧', '␣', '⌘', '⌥', '⌃', '←', '↑', '↓',
                 '→', '⇱', '⇞', '⌦', '⇲', '⇟', '⇭', '·', '⚙', '●', '§', '⌧'}
textures: dict[str, Any] = {'trash': None}
