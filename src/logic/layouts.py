"""Keyboard layout files: which keys a keyboard has and where they are drawn.

A layout is a YAML file. Built-in layouts ship in resources/layouts/; users add
their own to ~/.config/karabiner_keyboard/layouts/. A user layout with the same
file name as a built-in one replaces it. See LAYOUTS.md for the format.
"""
import logging
import os
from dataclasses import dataclass, field

import yaml

from src.logic.key_codes import (
    KARABINER_KEY_CODES,
    LEGACY_KEY_CODE_FIXES,
    display_label,
)
from src.logic.paths import resource_path

logger = logging.getLogger(__name__)

DEFAULT_LAYOUT_ID = 'mac-ansi'


class LayoutError(ValueError):
    pass


@dataclass(frozen=True)
class LayoutKey:
    code: str
    label: str
    x: float
    y: float
    w: float
    h: float


@dataclass
class Layout:
    id: str
    name: str
    keys: list[LayoutKey]
    width: float
    height: float
    description: str = ''
    author: str = ''
    source: str = 'builtin'  # 'builtin' or 'user'
    path: str = ''


@dataclass
class LayoutCatalog:
    layouts: dict[str, Layout] = field(default_factory=dict)
    # (file path, error message) for files that could not be loaded
    errors: list[tuple[str, str]] = field(default_factory=list)

    def get(self, layout_id: str) -> Layout | None:
        return self.layouts.get(layout_id)

    def ordered(self) -> list[Layout]:
        """Built-ins first (default first), then user layouts, each by name."""
        return sorted(
            self.layouts.values(),
            key=lambda lay: (lay.source != 'builtin', lay.id != DEFAULT_LAYOUT_ID, lay.name.lower()),
        )


def _number(value: object, what: str, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LayoutError(f"{where}: {what} must be a number, got {value!r}")
    if value < 0:
        raise LayoutError(f"{where}: {what} must not be negative, got {value!r}")
    return float(value)


def _key_code(value: object, where: str) -> str:
    # Unquoted digits in YAML load as ints: `- 1` means key code '1'.
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise LayoutError(f"{where}: expected a Karabiner key code, got {value!r}")
    if value not in KARABINER_KEY_CODES:
        hint = ''
        if value in LEGACY_KEY_CODE_FIXES:
            hint = f" (did you mean '{LEGACY_KEY_CODE_FIXES[value]}'?)"
        raise LayoutError(f"{where}: '{value}' is not a Karabiner key code{hint}")
    return value


def _parse_key(item: object, where: str) -> tuple[str, str, float, float]:
    """Return (code, label, width, height) for a key entry."""
    if isinstance(item, dict):
        unknown = set(item) - {'key', 'w', 'h', 'label'}
        if unknown:
            raise LayoutError(f"{where}: unknown field(s) {sorted(unknown)}")
        if 'key' not in item:
            raise LayoutError(f"{where}: a key entry needs 'key'")
        code = _key_code(item['key'], where)
        w = _number(item.get('w', 1), 'w', where)
        h = _number(item.get('h', 1), 'h', where)
        label = item.get('label')
        if label is not None and not isinstance(label, str):
            label = str(label)
        return code, label if label is not None else display_label(code), w, h
    code = _key_code(item, where)
    return code, display_label(code), 1.0, 1.0


def parse_layout(data: object, layout_id: str, source: str = 'builtin', path: str = '') -> Layout:
    """Build a Layout from loaded YAML data. Raises LayoutError on bad input."""
    if not isinstance(data, dict):
        raise LayoutError("a layout file must be a mapping with 'name' and 'rows'")
    unknown = set(data) - {'name', 'description', 'author', 'rows'}
    if unknown:
        raise LayoutError(f"unknown top-level field(s) {sorted(unknown)}")
    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        raise LayoutError("'name' must be a non-empty string")
    rows = data.get('rows')
    if not isinstance(rows, list) or not rows:
        raise LayoutError("'rows' must be a non-empty list")

    keys: list[LayoutKey] = []
    width = 0.0
    height = 0.0
    y = 0.0
    for r, row in enumerate(rows, start=1):
        row_where = f"row {r}"
        if isinstance(row, dict):
            unknown = set(row) - {'keys', 'space_above'}
            if unknown:
                raise LayoutError(f"{row_where}: unknown field(s) {sorted(unknown)}")
            y += _number(row.get('space_above', 0), 'space_above', row_where)
            row = row.get('keys')
        if not isinstance(row, list):
            raise LayoutError(f"{row_where}: expected a list of keys")

        x = 0.0
        for i, item in enumerate(row, start=1):
            where = f"row {r}, item {i}"
            if item is None:
                x += 1
                continue
            if isinstance(item, dict) and 'gap' in item:
                if set(item) != {'gap'}:
                    raise LayoutError(f"{where}: 'gap' cannot be combined with other fields")
                x += _number(item['gap'], 'gap', where)
                continue
            if isinstance(item, dict) and 'stack' in item:
                unknown = set(item) - {'stack', 'w'}
                if unknown:
                    raise LayoutError(f"{where}: unknown field(s) {sorted(unknown)} in a stack")
                stack = item['stack']
                if not isinstance(stack, list) or not stack:
                    raise LayoutError(f"{where}: 'stack' must be a non-empty list")
                w = _number(item.get('w', 1), 'w', where)
                part = 1.0 / len(stack)
                for s, sub in enumerate(stack):
                    if sub is None:
                        continue
                    if isinstance(sub, dict) and ('w' in sub or 'h' in sub):
                        raise LayoutError(f"{where}: keys inside a stack cannot set w or h")
                    code, label, _, _ = _parse_key(sub, f"{where}, stack item {s + 1}")
                    keys.append(LayoutKey(code, label, x, y + s * part, w, part))
                x += w
                height = max(height, y + 1)
                continue
            code, label, w, h = _parse_key(item, where)
            keys.append(LayoutKey(code, label, x, y, w, h))
            x += w
            height = max(height, y + h)
        width = max(width, x)
        height = max(height, y + 1)
        y += 1

    if not keys:
        raise LayoutError("the layout has no keys")
    return Layout(
        id=layout_id,
        name=name.strip(),
        description=str(data.get('description') or '').strip(),
        author=str(data.get('author') or '').strip(),
        keys=keys,
        width=width,
        height=height,
        source=source,
        path=path,
    )


def load_layout_file(path: str, source: str) -> Layout:
    layout_id = os.path.splitext(os.path.basename(path))[0]
    try:
        with open(path, encoding='utf-8') as file:
            data = yaml.safe_load(file)
    except yaml.YAMLError as e:
        raise LayoutError(f"invalid YAML: {e}") from e
    except UnicodeDecodeError as e:
        raise LayoutError("it isn't UTF-8 text") from e
    return parse_layout(data, layout_id, source, path)


def _layout_files(directory: str) -> list[str]:
    try:
        names = os.listdir(directory)
    except OSError:  # missing or unreadable: no layouts from here
        return []
    return sorted(
        os.path.join(directory, name)
        for name in names
        if name.endswith(('.yaml', '.yml')) and not name.startswith('.')
    )


def builtin_layouts_dir() -> str:
    return resource_path('layouts')


def load_catalog(user_dir: str, builtin_dir: str | None = None) -> LayoutCatalog:
    """Load built-in and user layouts. Bad files are reported, not raised."""
    catalog = LayoutCatalog()
    for directory, source in ((builtin_dir or builtin_layouts_dir(), 'builtin'), (user_dir, 'user')):
        for path in _layout_files(directory):
            try:
                layout = load_layout_file(path, source)
            except (LayoutError, OSError) as e:
                logger.error("Failed to load layout %s: %s", path, str(e))
                catalog.errors.append((path, str(e)))
                continue
            catalog.layouts[layout.id] = layout
    return catalog


_app_catalog: LayoutCatalog | None = None


def app_catalog() -> LayoutCatalog:
    """Built-in layouts plus ~/.config/karabiner_keyboard/layouts/.

    Loaded once, at first use; files added later show up after a restart.
    """
    global _app_catalog
    if _app_catalog is None:
        from src.config import config
        _app_catalog = load_catalog(config.layouts_dir)
    return _app_catalog


def resolve_layout(catalog: LayoutCatalog, layout_id: str) -> tuple[Layout, bool]:
    """Return the layout to draw and whether layout_id was missing.

    A keyboard whose layout file was removed is drawn with the default one.
    """
    layout = catalog.get(layout_id)
    if layout is not None:
        return layout, False
    fallback = catalog.get(DEFAULT_LAYOUT_ID)
    if fallback is None:
        raise LayoutError(f"the built-in '{DEFAULT_LAYOUT_ID}' layout is missing")
    return fallback, True
