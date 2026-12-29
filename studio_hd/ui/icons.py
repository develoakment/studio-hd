"""Ikony liniowe rysowane z SVG (bez zewnętrznych plików)."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QIconEngine, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_P = {
    "select": '<path d="M5 3l13 7.5-5.6 1.6L10 18z"/><path d="M12.5 12l5 6"/>',
    "hand": '<path d="M8 13V5.5a1.5 1.5 0 013 0V11"/><path d="M11 11V4.5a1.5 1.5 0 013 0V11"/><path d="M14 11V6a1.5 1.5 0 013 0v8a6 6 0 01-6 6h-.5a6 6 0 01-4.8-2.4L3.4 14a1.5 1.5 0 012.4-1.8L8 14.5"/>',
    "shape": '<rect x="3" y="10" width="10" height="10" rx="1.5"/><circle cx="16.5" cy="7.5" r="4.5"/>',
    "text": '<path d="M5 6V4h14v2"/><path d="M12 4v16"/><path d="M9 20h6"/>',
    "pen": '<path d="M4 20l1-4.5L16 4.5a2.1 2.1 0 013 3L8 18.5z"/><path d="M14 6.5l3.5 3.5"/>',
    "eraser": '<path d="M8.5 20H20"/><path d="M4.6 15.4l9.9-9.9a2 2 0 012.8 0l2.2 2.2a2 2 0 010 2.8L11 19H8.2z"/><path d="M9 10l5 5"/>',
    "eyedropper": '<path d="M14.5 4.5a2.8 2.8 0 014 4L16 11l-3-3z"/><path d="M13 8L5 16v3h3l8-8"/>',
    "section": '<rect x="3" y="5" width="18" height="14" rx="1.5" stroke-dasharray="3 2.4"/><path d="M3 9h7V5"/>',
    "crop": '<path d="M6 2v14a2 2 0 002 2h14"/><path d="M2 6h14a2 2 0 012 2v14"/>',
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 010 11H11"/>',
    "redo": '<path d="M15 14l5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 000 11H13"/>',
    "save": '<path d="M5 3h11l4 4v12a2 2 0 01-2 2H6a2 2 0 01-2-2V5a2 2 0 011-2z"/><path d="M8 3v5h7V3"/><rect x="7" y="13" width="10" height="6" rx="1"/>',
    "open": '<path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/>',
    "new": '<path d="M14 3H6a2 2 0 00-2 2v14a2 2 0 002 2h12a2 2 0 002-2V9z"/><path d="M14 3v6h6"/><path d="M12 12v6M9 15h6"/>',
    "export": '<path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M4 17v2a2 2 0 002 2h12a2 2 0 002-2v-2"/>',
    "upload": '<path d="M12 15V3"/><path d="M7 8l5-5 5 5"/><path d="M4 17v2a2 2 0 002 2h12a2 2 0 002-2v-2"/>',
    "eye": '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "eye_off": '<path d="M3 3l18 18"/><path d="M10.6 5.1A10 10 0 0112 5c6.4 0 10 7 10 7a17 17 0 01-3 3.9"/><path d="M6.6 6.6C3.8 8.4 2 12 2 12s3.6 7 10 7a9.6 9.6 0 005.4-1.6"/><path d="M9.9 9.9a3 3 0 004.2 4.2"/>',
    "lock": '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 018 0v4"/>',
    "unlock": '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 017.7-1.5"/>',
    "trash": '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M6 6l1 14a2 2 0 002 2h6a2 2 0 002-2l1-14"/>',
    "copy": '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 01-1-1V4a1 1 0 011-1h10a1 1 0 011 1v1"/>',
    "cut": '<circle cx="6" cy="18" r="2.6"/><circle cx="18" cy="18" r="2.6"/><path d="M7.8 16L17 3M16.2 16L7 3"/>',
    "paste": '<rect x="5" y="4" width="14" height="17" rx="2"/><rect x="9" y="2" width="6" height="4" rx="1"/><path d="M9 12h6M9 16h4"/>',
    "duplicate": '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M5 16H4a1 1 0 01-1-1V4a1 1 0 011-1h11a1 1 0 011 1v1"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="M21 15l-5-5L5 21"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "star": '<path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9z"/>',
    "layers": '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    "magic": '<path d="M15 4V2M15 10V8M11 6h2M17 6h2"/><path d="M3 21l11-11 2 2L5 23z" transform="translate(0 -2)"/>',
    "sparkles": '<path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
    "grid": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M9 3v18M15 3v18"/>',
    "monitor": '<rect x="2" y="4" width="20" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>',
    "safe": '<rect x="3" y="3" width="18" height="18" rx="2"/><rect x="7" y="7" width="10" height="10" stroke-dasharray="2.5 2"/>',
    "formats": '<rect x="2" y="6" width="12" height="8" rx="1.5"/><rect x="16" y="3" width="6" height="12" rx="1.5"/><path d="M8 18v2h10v-3"/>',
    "wand": '<path d="M4 20L16 8"/><path d="M14 6l4 4"/><path d="M19 3v3M17.5 4.5h3M7 3v2M6 4h2M20 13v2M19 14h2"/>',
    "palette": '<path d="M12 3a9 9 0 100 18c1.1 0 2-.9 2-2 0-.5-.2-1-.5-1.3-.3-.4-.5-.8-.5-1.3 0-1.1.9-2 2-2h2.4A4.6 4.6 0 0022 9.8C22 6 17.5 3 12 3z"/><circle cx="7.5" cy="11" r="1.2"/><circle cx="10" cy="7" r="1.2"/><circle cx="15" cy="7" r="1.2"/>',
    "align_left": '<path d="M4 3v18"/><rect x="7" y="6" width="12" height="4" rx="1"/><rect x="7" y="14" width="7" height="4" rx="1"/>',
    "align_hcenter": '<path d="M12 3v18"/><rect x="5" y="6" width="14" height="4" rx="1"/><rect x="8" y="14" width="8" height="4" rx="1"/>',
    "align_right": '<path d="M20 3v18"/><rect x="5" y="6" width="12" height="4" rx="1"/><rect x="10" y="14" width="7" height="4" rx="1"/>',
    "align_top": '<path d="M3 4h18"/><rect x="6" y="7" width="4" height="12" rx="1"/><rect x="14" y="7" width="4" height="7" rx="1"/>',
    "align_vcenter": '<path d="M3 12h18"/><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="8" width="4" height="8" rx="1"/>',
    "align_bottom": '<path d="M3 20h18"/><rect x="6" y="5" width="4" height="12" rx="1"/><rect x="14" y="10" width="4" height="7" rx="1"/>',
    "dist_h": '<path d="M4 3v18M20 3v18"/><rect x="9.5" y="7" width="5" height="10" rx="1"/>',
    "dist_v": '<path d="M3 4h18M3 20h18"/><rect x="7" y="9.5" width="10" height="5" rx="1"/>',
    "front": '<rect x="8" y="8" width="12" height="12" rx="1.5" fill="currentColor" fill-opacity=".35"/><path d="M4 16V5a1 1 0 011-1h11"/>',
    "back": '<rect x="4" y="4" width="12" height="12" rx="1.5"/><path d="M20 8v11a1 1 0 01-1 1H8"/>',
    "group": '<rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="13" width="8" height="8" rx="1"/><path d="M3 15v6h6M21 9V3h-6"/>',
    "flip_h": '<path d="M12 3v18"/><path d="M8 7L3 12l5 5z"/><path d="M16 7l5 5-5 5z"/>',
    "flip_v": '<path d="M3 12h18"/><path d="M7 8l5-5 5 5z"/><path d="M7 16l5 5 5-5z"/>',
    "zoom_in": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5M11 8v6M8 11h6"/>',
    "zoom_out": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5M8 11h6"/>',
    "fit": '<path d="M3 8V3h5M16 3h5v5M21 16v5h-5M8 21H3v-5"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5"/>',
    "tag": '<path d="M20.6 13.4l-7.2 7.2a2 2 0 01-2.8 0L3 13V3h10l7.6 7.6a2 2 0 010 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
    "folder_plus": '<path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/><path d="M12 10v6M9 13h6"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 01-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 010-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 014 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 010 4h-.1a1.7 1.7 0 00-1.5 1z"/>',
    "magnifier": '<circle cx="10" cy="10" r="6.5"/><path d="M15 15l6 6"/><circle cx="10" cy="10" r="3" stroke-dasharray="1.5 1.5"/>',
    "scissors": '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12"/>',
    "emoji": '<circle cx="12" cy="12" r="9"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><path d="M9 9h.01M15 9h.01" stroke-width="2.6"/>',
    "tools": '<path d="M14.7 6.3a4 4 0 00-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 005.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"/>',
    "heart": '<path d="M12 21s-7-4.4-9.3-9A5.3 5.3 0 0112 6a5.3 5.3 0 019.3 6c-2.3 4.6-9.3 9-9.3 9z"/>',
    "chevron_down": '<path d="M6 9l6 6 6-6"/>',
    "chevron_up": '<path d="M18 15l-6-6-6 6"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "check": '<path d="M5 12l5 5L20 7"/>',
    "refresh": '<path d="M21 12a9 9 0 01-15.5 6.3L3 16"/><path d="M3 12A9 9 0 0118.5 5.7L21 8"/><path d="M21 3v5h-5M3 21v-5h5"/>',
    "layout": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M9 21V9"/>',
    "rect": '<rect x="4" y="5" width="16" height="14" rx="1.5"/>',
    "ellipse": '<ellipse cx="12" cy="12" rx="9" ry="7"/>',
    "triangle": '<path d="M12 4l9 16H3z"/>',
    "line": '<path d="M4 20L20 4"/>',
    "arrow": '<path d="M3 12h15M13 6l6 6-6 6"/>',
    "double_arrow": '<path d="M5 12h14M9 7l-5 5 5 5M15 7l5 5-5 5"/>',
    "polygon": '<path d="M12 3l8.5 6.2-3.2 9.8H6.7L3.5 9.2z"/>',
    "bubble": '<path d="M4 5h16a1 1 0 011 1v9a1 1 0 01-1 1H10l-5 4v-4H4a1 1 0 01-1-1V6a1 1 0 011-1z"/>',
    "burst": '<path d="M12 2l2 3.5 4-1-0.5 4 3.5 2-3 2.8 1.5 3.7-4 .3L14 21l-2-3-2 3-1.5-3.7-4-.3L6 13.3 3 10.5l3.5-2L6 4.5l4 1z"/>',
    "cross": '<path d="M6 6l12 12M18 6L6 18"/>',
    "film": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 8h4M3 12h4M3 16h4M17 8h4M17 12h4M17 16h4"/>',
    "music": '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    "play": '<path d="M7 4l13 8-13 8z"/>',
    "link": '<path d="M10 14a4.5 4.5 0 006.4 0l3-3a4.5 4.5 0 00-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 00-6.4 0l-3 3a4.5 4.5 0 006.4 6.4l1-1"/>',
    "folder_open": '<path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v1"/><path d="M3 7v10a2 2 0 002 2h12.5a2 2 0 001.9-1.4L22 11H7.4a2 2 0 00-1.9 1.4L3 19"/>',
    "warning": '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18v.5"/>',
    "pause": '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    "to_start": '<path d="M5 4v16"/><path d="M19 4L8 12l11 8z"/>',
    "to_end": '<path d="M19 4v16"/><path d="M5 4l11 8-11 8z"/>',
    "step_back": '<path d="M18 5l-9 7 9 7z"/><path d="M6 5v14"/>',
    "step_fwd": '<path d="M6 5l9 7-9 7z"/><path d="M18 5v14"/>',
    "flag": '<path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/>',
    "phone": '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
    "waves": '<path d="M2 12h2M6 8v8M10 5v14M14 8v8M18 10v4M22 12h-2"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0014 0M12 18v3M8 21h8"/>',
    "record": '<circle cx="12" cy="12" r="7" fill="currentColor"/>',                      # etap 28: ● Nagraj
    "stop": '<rect x="6" y="6" width="12" height="12" rx="1.5" fill="currentColor"/>',
    "volume": '<path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16 9a4 4 0 010 6M18.5 6.5a7.5 7.5 0 010 11"/>',
    "volume_off": '<path d="M4 9v6h4l5 4V5L8 9z"/><path d="M17 9l5 6M22 9l-5 6"/>',
    "magnet": '<path d="M6 3v8a6 6 0 0012 0V3"/><path d="M6 7h4M14 7h4"/><path d="M10 3v8a2 2 0 004 0V3"/>',
    "fullscreen": '<path d="M3 9V3h6M15 3h6v6M21 15v6h-6M9 21H3v-6"/>',
    "link_off": '<path d="M10 14a4.5 4.5 0 006.4 0l3-3a4.5 4.5 0 00-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 00-6.4 0l-3 3a4.5 4.5 0 006.4 6.4l1-1"/><path d="M3 3l18 18"/>',
    "in_point": '<path d="M8 4v16"/><path d="M8 4h5M8 20h5"/><path d="M14 12h7M18 9l3 3-3 3"/>',
    "out_point": '<path d="M16 4v16"/><path d="M16 4h-5M16 20h-5"/><path d="M10 12H3M6 9l-3 3 3 3"/>',
    "diamond": '<path d="M12 4l7 8-7 8-7-8z"/>',
    "chevron_left": '<path d="M15 6l-6 6 6 6"/>',
    "chevron_right": '<path d="M9 6l6 6-6 6"/>',
    "zoom_region": '<rect x="3" y="5" width="18" height="14" rx="1.5"/><rect x="11" y="10" width="7" height="6"/>'
                   '<path d="M6 8l4 3"/>',
    "freeze": '<rect x="3" y="5" width="18" height="14" rx="1.5"/><path d="M10 9v6M14 9v6"/>',
    "speed": '<path d="M4 17a8 8 0 1116 0"/><path d="M12 17l4-6"/>',
    "reverse": '<path d="M9 7L4 12l5 5"/><path d="M4 12h11a5 5 0 010 10h-2"/>',
    # etap 22: folder synchronizowany – dwie strzałki w kółku
    "sync": '<path d="M20 11a8 8 0 00-14.3-4.3L4 8.5"/><path d="M4 4v4.5h4.5"/>'
            '<path d="M4 13a8 8 0 0014.3 4.3l1.7-1.8"/><path d="M20 20v-4.5h-4.5"/>',
}
_P["check_shape"] = _P["check"]


def svg(name: str, color: str = "#e7e7ee", size: int = 24, stroke: float = 1.7) -> str:
    body = _P.get(name, _P["rect"]).replace("currentColor", color)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" '
            f'fill="none" stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">'
            f'{body}</svg>')


# Kolory „z motywu” (etap 17): None / "text" = kolor ikon motywu, "dim" = przygaszony. Ikony z takim kolorem
# rysują się przy każdym malowaniu w barwach bieżącego motywu (QIconEngine) – zmiana motywu nie wymaga
# ponownego ustawiania ikon na przyciskach.
THEMED = (None, "text", "dim")


def _resolve(color: str | None) -> str:
    if color not in THEMED:
        return color
    from studio_hd.ui.theme import current
    t = current()
    return t.icon_dim if color == "dim" else t.icon


@lru_cache(maxsize=1024)
def _pixmap(name: str, color: str, size: int) -> QPixmap:
    ratio = 2
    pm = QPixmap(size * ratio, size * ratio)
    pm.fill(Qt.GlobalColor.transparent)
    r = QSvgRenderer(QByteArray(svg(name, color).encode()))
    p = QPainter(pm)
    r.render(p, QRectF(0, 0, size * ratio, size * ratio))
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def pixmap(name: str, color: str | None = None, size: int = 22) -> QPixmap:
    """Pixmapa ikony; ``color`` None / "text" / "dim" = kolor z bieżącego motywu (w chwili wywołania)."""
    return _pixmap(name, _resolve(color), size)


class _ThemedEngine(QIconEngine):
    """Ikona malowana w kolorach bieżącego motywu (normalna / wyłączona / aktywna)."""

    def __init__(self, name: str, role: str | None):
        super().__init__()
        self.name = name
        self.role = role

    def _color(self, mode) -> str:
        from studio_hd.ui.theme import current
        t = current()
        if mode == QIcon.Mode.Disabled:
            return t.menu_disabled
        if mode == QIcon.Mode.Active:
            return t.icon_active
        return t.icon_dim if self.role == "dim" else t.icon

    def pixmap(self, size, mode, state):
        return _pixmap(self.name, self._color(mode), max(1, min(size.width(), size.height())))

    def scaledPixmap(self, size, mode, state, scale):
        return self.pixmap(size, mode, state)

    def paint(self, painter, rect, mode, state):
        painter.drawPixmap(rect, _pixmap(self.name, self._color(mode), max(1, min(rect.width(), rect.height()))))

    def clone(self):
        return _ThemedEngine(self.name, self.role)

    def key(self):
        return "studio-themed"


@lru_cache(maxsize=512)
def icon(name: str, color: str | None = None) -> QIcon:
    """Ikona; ``color`` None / "text" / "dim" – w barwach motywu (zmienia się z motywem), inny – stały kolor."""
    if color in THEMED:
        return QIcon(_ThemedEngine(name, "dim" if color == "dim" else None))
    ic = QIcon()
    ic.addPixmap(_pixmap(name, color, 22), QIcon.Mode.Normal)
    ic.addPixmap(_pixmap(name, "#5d5d6b", 22), QIcon.Mode.Disabled)
    ic.addPixmap(_pixmap(name, "#ffffff", 22), QIcon.Mode.Active)
    return ic


def theme_changed() -> None:
    """Po zmianie motywu: pixmapy w kolorach motywu liczą się od nowa (stare zostają w LRU – nie szkodzą)."""
