"""Wielokolorowe wypełnienia kolorów: gradienty, tęcze i paski.

Każdy kolor elementu (np. ``outline_color``) może mieć towarzyszącą właściwość
``<klucz>_grad`` ze specyfikacją gradientu. Gdy jest ustawiona, zastępuje kolor
jednolity. Specyfikacja to zwykły słownik (łatwa serializacja)::

    {"type": "linear" | "radial" | "conic",
     "angle": 0..360,          # kierunek (liniowy) / punkt startu (wokół)
     "stops": [[0.0, "#ff0000"], [1.0, "#0000ff"]],
     "repeat": 1..24,          # ile razy wzór się powtarza
     "hard": False}            # ostre pasy zamiast płynnych przejść
"""
from __future__ import annotations

import copy
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QGradient, QImage, QLinearGradient, QPainter, QRadialGradient

GRAD_TYPES = {"linear": "Liniowy", "radial": "Radialny", "conic": "Wokół (stożkowy)"}

RAINBOW = ["#ff1e1e", "#ff8a00", "#ffe600", "#2bd62b", "#00b7ff", "#3d4bff", "#b42bff"]

# nazwa -> (kolory, domyślne ustawienia)
GRADIENT_PRESETS: dict[str, tuple[list[str], dict]] = {
    "Tęcza": (RAINBOW, {}),
    "Tęcza wokół": (RAINBOW, {"type": "conic"}),
    "Pastelowa tęcza": (["#ffb3ba", "#ffdfba", "#ffffba", "#baffc9", "#bae1ff", "#d7baff"], {}),
    "Neon": (["#ff00d4", "#7b2bff", "#00e5ff"], {}),
    "Zachód słońca": (["#ffcf3f", "#ff6a3d", "#e8175d", "#6a1b9a"], {"angle": 90}),
    "Ogień": (["#fff36b", "#ffb000", "#ff4e00", "#c1121f"], {"angle": 90}),
    "Ocean": (["#00f5d4", "#00bbf9", "#3a0ca3"], {}),
    "Las": (["#d9ed92", "#52b69a", "#1a759f"], {}),
    "Złoto": (["#fff1b8", "#e0aa3e", "#8a5a12", "#f6d365", "#b07d1e"], {"angle": 90}),
    "Chrom": (["#ffffff", "#9aa3ad", "#f4f6f8", "#5d6670", "#dfe4ea"], {"angle": 90}),
    "Holo": (["#ff9de2", "#a5f3fc", "#c4b5fd", "#fde68a", "#86efac"], {"type": "conic"}),
    "Instagram": (["#feda75", "#fa7e1e", "#d62976", "#962fbf", "#4f5bd5"], {"angle": 45}),
    "Paski tęczy": (RAINBOW, {"hard": True}),
    "Cukierek": (["#ff2d55", "#ffffff"], {"hard": True, "repeat": 6, "angle": 45}),
    "Ostrzeżenie": (["#ffd400", "#111111"], {"hard": True, "repeat": 8, "angle": 45}),
    "Szachownica wokół": (["#111111", "#ffffff"], {"type": "conic", "hard": True, "repeat": 8}),
}


def make_spec(colors: list[str], type_: str = "linear", angle: float = 0, repeat: int = 1,
              hard: bool = False) -> dict:
    n = len(colors)
    stops = [[round(i / (n - 1), 4) if n > 1 else 0.0, c] for i, c in enumerate(colors)]
    return {"type": type_, "angle": float(angle), "stops": stops, "repeat": int(repeat), "hard": bool(hard)}


def preset_spec(name: str, base: dict | None = None) -> dict:
    """Specyfikacja presetu. Bez ``base`` – ustawienia presetu; z ``base`` – tylko kolory presetu."""
    colors, opts = GRADIENT_PRESETS[name]
    if base:
        spec = normalize(base) or make_spec(colors)
        spec["stops"] = make_spec(colors)["stops"]
        return spec
    o = {"type": "linear", "angle": 0, "repeat": 1, "hard": False}
    o.update(opts)
    return make_spec(colors, o["type"], o["angle"], o["repeat"], o["hard"])


def normalize(spec) -> dict | None:
    """Sprawdza i porządkuje specyfikację. ``None`` = brak gradientu (kolor jednolity)."""
    if not isinstance(spec, dict):
        return None
    stops = []
    for s in spec.get("stops") or []:
        try:
            pos, col = float(s[0]), str(s[1])
        except (TypeError, ValueError, IndexError):
            continue
        if QColor(col).isValid():
            stops.append([max(0.0, min(1.0, pos)), col])
    if len(stops) < 2:
        return None
    stops.sort(key=lambda s: s[0])
    t = spec.get("type", "linear")
    return {
        "type": t if t in GRAD_TYPES else "linear",
        "angle": float(spec.get("angle", 0) or 0) % 360,
        "stops": stops,
        "repeat": max(1, min(24, int(spec.get("repeat", 1) or 1))),
        "hard": bool(spec.get("hard", False)),
    }


def is_gradient(spec) -> bool:
    return normalize(spec) is not None


def first_color(spec, fallback: str = "#ffffff") -> str:
    s = normalize(spec)
    return s["stops"][0][1] if s else fallback


def _qc(hex_color: str, opacity_pct: float) -> QColor:
    c = QColor(hex_color)
    if opacity_pct < 100:
        c.setAlphaF(c.alphaF() * max(0.0, min(1.0, opacity_pct / 100.0)))
    return c


def expanded_stops(spec: dict, opacity: float = 100) -> list[tuple[float, QColor]]:
    """Punkty gradientu rozpisane na przedział 0..1 (z powtórzeniami, pasami i zapętleniem)."""
    s = normalize(spec)
    if s is None:
        return []
    stops = [(p, _qc(c, opacity)) for p, c in s["stops"]]
    n = s["repeat"]
    out: list[tuple[float, QColor]] = []
    if s["hard"]:
        k = len(stops)
        eps = 1e-4
        for cyc in range(n):
            for i, (_, col) in enumerate(stops):
                a = (cyc + i / k) / n
                b = (cyc + (i + 1) / k) / n
                out.append((a + (eps if out else 0), col))
                out.append((b, col))
        return out
    # płynne: przy powtórzeniach i wokół koniec wraca do początku, bez ostrego szwu
    loop = n > 1 or s["type"] == "conic"
    cyc_stops = list(stops)
    if loop and stops[0][1] != stops[-1][1]:
        k = len(stops) - 1
        span = k / (k + 1) if stops[-1][0] >= 0.999 else 1.0
        cyc_stops = [(p * span, c) for p, c in stops] + [(1.0, stops[0][1])]
    for cyc in range(n):
        for p, col in cyc_stops:
            pos = (cyc + p) / n
            if out and pos <= out[-1][0]:
                pos = min(1.0, out[-1][0] + 1e-5)
            out.append((pos, col))
    return out


def make_gradient_brush(rect: QRectF, spec, opacity: float = 100) -> QBrush | None:
    s = normalize(spec)
    if s is None:
        return None
    t = s["type"]
    c = rect.center()
    if t == "radial":
        g: QGradient = QRadialGradient(c, max(1.0, math.hypot(rect.width(), rect.height()) / 2))
    elif t == "conic":
        g = QConicalGradient(c, -s["angle"])
    else:
        rad = math.radians(s["angle"])
        half = max(0.5, (abs(rect.width() * math.cos(rad)) + abs(rect.height() * math.sin(rad))) / 2)
        dx, dy = math.cos(rad) * half, math.sin(rad) * half
        g = QLinearGradient(QPointF(c.x() - dx, c.y() - dy), QPointF(c.x() + dx, c.y() + dy))
    for pos, col in expanded_stops(s, opacity):
        g.setColorAt(max(0.0, min(1.0, pos)), col)
    return QBrush(g)


def paint_brush(rect: QRectF, color: str, grad=None, opacity: float = 100) -> QBrush:
    """Pędzel koloru jednolitego albo gradientu (jeśli ustawiony)."""
    b = make_gradient_brush(rect, grad, opacity) if grad else None
    return b if b is not None else QBrush(_qc(color or "#000000", opacity))


def gradient_qimage(w: int, h: int, spec, rect: QRectF | None = None) -> QImage:
    img = QImage(max(1, w), max(1, h), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    brush = make_gradient_brush(rect or QRectF(0, 0, w, h), spec)
    if brush is not None:
        qp = QPainter(img)
        qp.fillRect(QRectF(0, 0, w, h), brush)
        qp.end()
    return img


def reversed_spec(spec: dict) -> dict:
    s = copy.deepcopy(normalize(spec) or spec)
    s["stops"] = sorted([[round(1.0 - p, 4), c] for p, c in s["stops"]], key=lambda x: x[0])
    return s
