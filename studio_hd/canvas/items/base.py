"""Bazowa klasa elementów płótna.

Każdy element przechowuje swoje właściwości w słowniku ``props`` (łatwa
serializacja, cofanie i generyczny panel właściwości). Geometria to prostokąt
lokalny (0, 0, w, h) + pozycja + obrót wokół środka.
"""
from __future__ import annotations

import copy
import json
import uuid

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QTransform
from PySide6.QtWidgets import QGraphicsItem

from studio_hd.core.imaging import blurred_shadow
from studio_hd.core.paint import is_gradient, paint_brush

ROLES = {
    "": ("Brak", "#9aa0a6"),
    "background": ("Tło", "#4a90e2"),
    "subject": ("Główny obiekt", "#e94e77"),
    "title": ("Tytuł", "#f5a623"),
    "subtitle": ("Podtytuł", "#e8d43a"),
    "logo": ("Logo", "#50e3c2"),
    "decor": ("Dekoracja", "#9ad96b"),
}

BLEND_MODES = {
    "normal": ("Normalny", QPainter.CompositionMode.CompositionMode_SourceOver),
    "multiply": ("Mnożenie", QPainter.CompositionMode.CompositionMode_Multiply),
    "screen": ("Ekran", QPainter.CompositionMode.CompositionMode_Screen),
    "overlay": ("Nakładka", QPainter.CompositionMode.CompositionMode_Overlay),
    "darken": ("Ciemniej", QPainter.CompositionMode.CompositionMode_Darken),
    "lighten": ("Jaśniej", QPainter.CompositionMode.CompositionMode_Lighten),
    "color_dodge": ("Rozjaśnianie", QPainter.CompositionMode.CompositionMode_ColorDodge),
    "color_burn": ("Ściemnianie", QPainter.CompositionMode.CompositionMode_ColorBurn),
    "hard_light": ("Twarde światło", QPainter.CompositionMode.CompositionMode_HardLight),
    "soft_light": ("Miękkie światło", QPainter.CompositionMode.CompositionMode_SoftLight),
    "difference": ("Różnica", QPainter.CompositionMode.CompositionMode_Difference),
    "exclusion": ("Wykluczenie", QPainter.CompositionMode.CompositionMode_Exclusion),
}

COMMON_DEFAULTS = {
    "name": "",
    "opacity": 100,
    "blend": "normal",
    "role": "",
    "locked": False,
    "visible": True,
    "group": "",
    "shadow": False,
    "shadow_color": "#000000",
    "shadow_color_grad": None,
    "shadow_opacity": 65,
    "shadow_dx": 6,
    "shadow_dy": 8,
    "shadow_blur": 12,
    "glow": False,
    "glow_color": "#ffe600",
    "glow_color_grad": None,
    "glow_size": 16,
    "glow_opacity": 90,
}

# uchwyty: (fx, fy) – położenie na prostokącie
HANDLES = {
    "tl": (0, 0), "t": (0.5, 0), "tr": (1, 0), "r": (1, 0.5),
    "br": (1, 1), "b": (0.5, 1), "bl": (0, 1), "l": (0, 0.5),
}
CORNER_HANDLES = {"tl", "tr", "br", "bl"}


def new_uid() -> str:
    return uuid.uuid4().hex[:10]


def qcolor(hex_color: str, opacity_pct: float = 100) -> QColor:
    c = QColor(hex_color or "#000000")
    if opacity_pct < 100:
        c.setAlphaF(max(0.0, min(1.0, opacity_pct / 100.0)))
    return c


class BaseItem(QGraphicsItem):
    TYPE = "base"
    DEFAULTS: dict = {}
    LABEL = "Element"

    def __init__(self, props: dict | None = None, w: float = 200, h: float = 200, uid: str | None = None):
        super().__init__()
        self.uid = uid or new_uid()
        self.props: dict = copy.deepcopy(COMMON_DEFAULTS)
        self.props.update(copy.deepcopy(self.DEFAULTS))
        if props:
            self.props.update(copy.deepcopy(props))
        self._w = float(w)
        self._h = float(h)
        self._effect_cache: tuple[str, QImage, QImage, float] | None = None
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setTransformOriginPoint(self._w / 2, self._h / 2)
        self.apply_common()

    # ------------------------------------------------------------ geometry
    @property
    def w(self) -> float:
        return self._w

    @property
    def h(self) -> float:
        return self._h

    def local_rect(self) -> QRectF:
        return QRectF(0, 0, self._w, self._h)

    def _set_size_raw(self, w: float, h: float) -> None:
        self.prepareGeometryChange()
        self._w = max(1.0, float(w))
        self._h = max(1.0, float(h))
        self._effect_cache = None

    def set_size_anchored(self, w: float, h: float, fx: float = 0.0, fy: float = 0.0) -> None:
        """Zmienia rozmiar tak, by punkt (fx, fy) prostokąta został w miejscu na scenie."""
        anchor_scene = self.mapToScene(QPointF(fx * self._w, fy * self._h))
        self._set_size_raw(w, h)
        self.setTransformOriginPoint(self._w / 2, self._h / 2)
        new_anchor = self.mapToScene(QPointF(fx * self._w, fy * self._h))
        self.setPos(self.pos() + (anchor_scene - new_anchor))

    def set_geometry(self, x: float, y: float, w: float, h: float, rotation: float | None = None) -> None:
        """Ustawia geometrię w układzie 'nieobróconym' (x, y = lewy górny róg przed obrotem)."""
        self._set_size_raw(w, h)
        self.setTransformOriginPoint(self._w / 2, self._h / 2)
        if rotation is not None:
            self.setRotation(rotation)
        self.setPos(x, y)

    def resize_to(self, new_rect: QRectF, handle: str, keep_aspect: bool = False) -> None:
        """Zmiana rozmiaru uchwytem. new_rect w lokalnych (starych) współrzędnych."""
        fx, fy = HANDLES[handle]
        ax, ay = 1 - fx if handle not in ("t", "b") else 0.5, 1 - fy if handle not in ("l", "r") else 0.5
        sx = new_rect.width() / self._w if self._w else 1
        sy = new_rect.height() / self._h if self._h else 1
        if handle in ("t", "b"):
            sx = 1.0
        if handle in ("l", "r"):
            sy = 1.0
        self.on_resize(sx, sy, handle, ax, ay)

    def on_resize(self, sx: float, sy: float, handle: str, ax: float, ay: float) -> None:
        self.set_size_anchored(self._w * sx, self._h * sy, ax, ay)

    def scale_uniform(self, s: float) -> None:
        """Skalowanie elementu (używane przy przekształcaniu formatów)."""
        self._set_size_raw(self._w * s, self._h * s)
        self.setTransformOriginPoint(self._w / 2, self._h / 2)
        self.scale_props(s)

    def scale_props(self, s: float) -> None:
        p = self.props
        for k in ("shadow_dx", "shadow_dy", "shadow_blur", "glow_size"):
            p[k] = p[k] * s

    def aspect_locked_default(self) -> bool:
        return False

    # ------------------------------------------------------------ props
    def set_prop(self, key: str, value) -> None:
        self.props[key] = value
        self._effect_cache = None
        if key in COMMON_DEFAULTS:
            self.apply_common()
        self.on_prop_changed(key)
        self.prepareGeometryChange()
        self.update()

    def on_prop_changed(self, key: str) -> None:
        pass

    def apply_common(self) -> None:
        self.setOpacity(self.props["opacity"] / 100.0)
        self.setVisible(bool(self.props["visible"]))

    def display_name(self) -> str:
        return self.props.get("name") or self.LABEL

    def main_color_key(self) -> str | None:
        return None

    # ------------------------------------------------------------ serialization
    def to_dict(self) -> dict:
        return {
            "type": self.TYPE,
            "uid": self.uid,
            "x": self.pos().x(),
            "y": self.pos().y(),
            "w": self._w,
            "h": self._h,
            "rotation": self.rotation(),
            "z": self.zValue(),
            "props": copy.deepcopy(self.props),
        }

    def apply_state(self, d: dict) -> None:
        """Przywraca geometrię i właściwości ze słownika ``to_dict``."""
        self.props = copy.deepcopy(d["props"])
        self._set_size_raw(d["w"], d["h"])
        self.setTransformOriginPoint(self._w / 2, self._h / 2)
        self.setRotation(d.get("rotation", 0))
        self.setPos(d["x"], d["y"])
        self.setZValue(d.get("z", 0))
        self.apply_common()
        self.on_prop_changed("*")
        self.update()

    # ------------------------------------------------------------ painting
    def content_margin(self) -> float:
        return 0.0

    def effect_margin(self) -> float:
        p = self.props
        m = 0.0
        if p["shadow"]:
            m = max(m, p["shadow_blur"] * 2.5 + max(abs(p["shadow_dx"]), abs(p["shadow_dy"])))
        if p["glow"]:
            m = max(m, p["glow_size"] * 2.5)
        return m

    def boundingRect(self) -> QRectF:
        m = self.content_margin() + self.effect_margin() + 2
        return QRectF(-m, -m, self._w + 2 * m, self._h + 2 * m)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self.local_rect())
        return path

    def paint_content(self, painter: QPainter) -> None:  # pragma: no cover - nadpisywane
        pass

    def _effect_images(self):
        p = self.props
        key = json.dumps([p, self._w, self._h], sort_keys=True, default=str)
        if self._effect_cache and self._effect_cache[0] == key:
            return self._effect_cache[1:]
        cm = self.content_margin()
        blur_max = max(p["shadow_blur"] if p["shadow"] else 0, p["glow_size"] if p["glow"] else 0)
        m = cm + blur_max * 2.5 + 2
        # jakość efektów: skala renderu ograniczona dla dużych elementów
        longest = max(self._w, self._h) + 2 * m
        scale = min(1.0, 1600.0 / longest) if longest > 0 else 1.0
        iw, ih = max(1, int((self._w + 2 * m) * scale)), max(1, int((self._h + 2 * m) * scale))
        base = QImage(iw, ih, QImage.Format.Format_ARGB32_Premultiplied)
        base.fill(Qt.GlobalColor.transparent)
        qp = QPainter(base)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        qp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        qp.scale(scale, scale)
        qp.translate(m, m)
        self.paint_content(qp)
        qp.end()
        shadow = glow = None
        if p["shadow"]:
            shadow = blurred_shadow(base, p["shadow_blur"] * scale / 2.0, qcolor(p["shadow_color"], p["shadow_opacity"]),
                                    self._effect_fill(p.get("shadow_color_grad"), iw, ih, scale, m))
        if p["glow"]:
            glow = blurred_shadow(base, p["glow_size"] * scale / 2.0, qcolor(p["glow_color"], p["glow_opacity"]),
                                  self._effect_fill(p.get("glow_color_grad"), iw, ih, scale, m))
        self._effect_cache = (key, shadow, glow, m, scale)
        return shadow, glow, m, scale

    def _effect_fill(self, grad, iw: int, ih: int, scale: float, m: float) -> QImage | None:
        """Obraz gradientu dla cienia / poświaty (w układzie bufora efektów)."""
        if not is_gradient(grad):
            return None
        img = QImage(iw, ih, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        qp = QPainter(img)
        qp.scale(scale, scale)
        qp.translate(m, m)
        qp.fillRect(QRectF(-m, -m, self._w + 2 * m, self._h + 2 * m), paint_brush(self.local_rect(), "#000000", grad))
        qp.end()
        return img

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        mode = BLEND_MODES.get(self.props.get("blend", "normal"), BLEND_MODES["normal"])[1]
        painter.setCompositionMode(mode)
        p = self.props
        if p["shadow"] or p["glow"]:
            shadow, glow, m, scale = self._effect_images()
            target = QRectF(-m, -m, self._w + 2 * m, self._h + 2 * m)
            if glow is not None:
                painter.drawImage(target, glow)
                painter.drawImage(target, glow)  # podwójnie – mocniejsza poświata
            if shadow is not None:
                painter.drawImage(target.translated(p["shadow_dx"], p["shadow_dy"]), shadow)
        self.paint_content(painter)

    # ------------------------------------------------------------ helpers
    def scene_corners(self) -> list[QPointF]:
        r = self.local_rect()
        return [self.mapToScene(pt) for pt in (r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft())]

    def scene_bounds(self) -> QRectF:
        return self.mapToScene(self.local_rect()).boundingRect()

    def local_transform_no_pos(self) -> QTransform:
        t = QTransform()
        o = self.transformOriginPoint()
        t.translate(o.x(), o.y())
        t.rotate(self.rotation())
        t.translate(-o.x(), -o.y())
        return t
