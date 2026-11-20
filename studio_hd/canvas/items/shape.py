"""Kształty wektorowe."""
from __future__ import annotations

import math

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QLinearGradient, QPainter, QPainterPath, QPainterPathStroker, QPen,
                           QPolygonF, QRadialGradient)

from studio_hd.canvas.items.base import BaseItem, qcolor
from studio_hd.core.paint import is_gradient, paint_brush

SHAPE_KINDS = {
    "rect": "Prostokąt",
    "ellipse": "Elipsa",
    "triangle": "Trójkąt",
    "line": "Linia",
    "arrow": "Strzałka",
    "double_arrow": "Strzałka podwójna",
    "star": "Gwiazda",
    "polygon": "Wielokąt",
    "bubble": "Dymek",
    "burst": "Odznaka / wybuch",
    "heart": "Serce",
    "check": "Ptaszek",
    "cross": "Krzyżyk",
}

FILL_TYPES = {"solid": "Kolor", "linear": "Gradient liniowy", "radial": "Gradient radialny", "none": "Brak"}
STROKE_STYLES = {"solid": "Ciągła", "dash": "Kreskowana", "dot": "Kropkowana"}


def make_brush(rect: QRectF, fill_type: str, c1: str, c2: str, angle: float, opacity: float = 100) -> QBrush:
    if fill_type == "none":
        return QBrush(Qt.BrushStyle.NoBrush)
    if fill_type == "linear":
        cx, cy = rect.center().x(), rect.center().y()
        rad = math.radians(angle)
        half = (abs(rect.width() * math.cos(rad)) + abs(rect.height() * math.sin(rad))) / 2
        dx, dy = math.cos(rad) * half, math.sin(rad) * half
        g = QLinearGradient(QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy + dy))
        g.setColorAt(0, qcolor(c1, opacity))
        g.setColorAt(1, qcolor(c2, opacity))
        return QBrush(g)
    if fill_type == "radial":
        g = QRadialGradient(rect.center(), max(rect.width(), rect.height()) / 2)
        g.setColorAt(0, qcolor(c1, opacity))
        g.setColorAt(1, qcolor(c2, opacity))
        return QBrush(g)
    return QBrush(qcolor(c1, opacity))


def shape_path(kind: str, w: float, h: float, p: dict) -> QPainterPath:
    path = QPainterPath()
    r = QRectF(0, 0, w, h)
    if kind == "rect":
        rad = min(p.get("radius", 0), w / 2, h / 2)
        path.addRoundedRect(r, rad, rad)
    elif kind == "ellipse":
        path.addEllipse(r)
    elif kind == "triangle":
        path.addPolygon(QPolygonF([QPointF(w / 2, 0), QPointF(w, h), QPointF(0, h)]))
        path.closeSubpath()
    elif kind in ("star", "burst"):
        n = int(p.get("points", 5 if kind == "star" else 16))
        inner = p.get("inner", 45 if kind == "star" else 78) / 100.0
        pts = []
        for i in range(n * 2):
            ang = math.pi * i / n - math.pi / 2
            rr = 1.0 if i % 2 == 0 else inner
            pts.append(QPointF(w / 2 + math.cos(ang) * w / 2 * rr, h / 2 + math.sin(ang) * h / 2 * rr))
        path.addPolygon(QPolygonF(pts))
        path.closeSubpath()
    elif kind == "polygon":
        n = max(3, int(p.get("sides", 6)))
        pts = [QPointF(w / 2 + math.cos(2 * math.pi * i / n - math.pi / 2) * w / 2,
                       h / 2 + math.sin(2 * math.pi * i / n - math.pi / 2) * h / 2) for i in range(n)]
        path.addPolygon(QPolygonF(pts))
        path.closeSubpath()
    elif kind in ("arrow", "double_arrow"):
        shaft = h * p.get("shaft", 40) / 100.0
        head = min(w * 0.45, h * 1.1)
        y0, y1 = (h - shaft) / 2, (h + shaft) / 2
        if kind == "arrow":
            pts = [QPointF(0, y0), QPointF(w - head, y0), QPointF(w - head, 0), QPointF(w, h / 2),
                   QPointF(w - head, h), QPointF(w - head, y1), QPointF(0, y1)]
        else:
            head = min(w * 0.3, h * 1.1)
            pts = [QPointF(head, y0), QPointF(w - head, y0), QPointF(w - head, 0), QPointF(w, h / 2),
                   QPointF(w - head, h), QPointF(w - head, y1), QPointF(head, y1), QPointF(head, h),
                   QPointF(0, h / 2), QPointF(head, 0)]
        path.addPolygon(QPolygonF(pts))
        path.closeSubpath()
    elif kind == "bubble":
        body = QRectF(0, 0, w, h * 0.78)
        rad = min(p.get("radius", 30), body.width() / 2, body.height() / 2)
        path.addRoundedRect(body, rad, rad)
        tail = QPainterPath()
        tail.addPolygon(QPolygonF([QPointF(w * 0.22, h * 0.7), QPointF(w * 0.42, h * 0.7), QPointF(w * 0.15, h)]))
        tail.closeSubpath()
        path = path.united(tail)
    elif kind == "heart":
        path.moveTo(w / 2, h * 0.28)
        path.cubicTo(w / 2, h * 0.05, w * 0.05, h * -0.02, w * 0.03, h * 0.32)
        path.cubicTo(w * 0.02, h * 0.58, w * 0.35, h * 0.75, w / 2, h)
        path.cubicTo(w * 0.65, h * 0.75, w * 0.98, h * 0.58, w * 0.97, h * 0.32)
        path.cubicTo(w * 0.95, h * -0.02, w / 2, h * 0.05, w / 2, h * 0.28)
        path.closeSubpath()
    elif kind == "check":
        t = min(w, h) * 0.18
        pts = [QPointF(0, h * 0.55), QPointF(t, h * 0.55 - t), QPointF(w * 0.38, h - t * 2.2),
               QPointF(w - t, 0), QPointF(w, t), QPointF(w * 0.38, h)]
        path.addPolygon(QPolygonF(pts))
        path.closeSubpath()
    elif kind == "cross":
        t = min(w, h) * 0.2
        a = QPainterPath()
        a.addPolygon(QPolygonF([QPointF(t, 0), QPointF(w, h - t), QPointF(w - t, h), QPointF(0, t)]))
        b = QPainterPath()
        b.addPolygon(QPolygonF([QPointF(w - t, 0), QPointF(w, t), QPointF(t, h), QPointF(0, h - t)]))
        path = a.united(b)
    else:  # line – ścieżka pomocnicza do trafień
        path.moveTo(0, h / 2)
        path.lineTo(w, h / 2)
    return path


class ShapeItem(BaseItem):
    TYPE = "shape"
    LABEL = "Kształt"
    DEFAULTS = {
        "kind": "rect",
        "fill_type": "solid",
        "fill": "#7c5cff",
        "fill_grad": None,
        "fill2": "#ff5c8a",
        "grad_angle": 45,
        "stroke_color": "#ffffff",
        "stroke_color_grad": None,
        "stroke_width": 0,
        "stroke_style": "solid",
        "radius": 0,
        "points": 5,
        "inner": 45,
        "sides": 6,
        "shaft": 40,
    }

    def display_name(self) -> str:
        from studio_hd.i18n import tr
        return self.props.get("name") or tr(SHAPE_KINDS.get(self.props["kind"], self.LABEL))

    def main_color_key(self) -> str | None:
        return "stroke_color" if self.props["kind"] == "line" else "fill"

    def content_margin(self) -> float:
        return self.props["stroke_width"] / 2 + 1 if self.props["kind"] != "line" else self.props["stroke_width"]

    def scale_props(self, s: float) -> None:
        super().scale_props(s)
        self.props["stroke_width"] *= s
        self.props["radius"] *= s

    def _pen(self) -> QPen:
        p = self.props
        width = p["stroke_width"]
        if p["kind"] == "line":
            width = max(1.0, width or 6)
        pen = QPen(paint_brush(self.local_rect(), p["stroke_color"], p.get("stroke_color_grad")), width)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if p["stroke_style"] == "dash":
            pen.setStyle(Qt.PenStyle.DashLine)
        elif p["stroke_style"] == "dot":
            pen.setStyle(Qt.PenStyle.DotLine)
        return pen

    def shape(self) -> QPainterPath:
        p = self.props
        path = shape_path(p["kind"], self._w, self._h, p)
        if p["kind"] == "line":
            st = QPainterPathStroker()
            st.setWidth(max(14.0, p["stroke_width"]))
            return st.createStroke(path)
        out = QPainterPath()
        out.addRect(self.local_rect())
        return out

    def paint_content(self, painter: QPainter) -> None:
        p = self.props
        kind = p["kind"]
        if kind == "line":
            painter.setPen(self._pen())
            painter.drawLine(QLineF(0, self._h / 2, self._w, self._h / 2))
            return
        path = shape_path(kind, self._w, self._h, p)
        if p["fill_type"] != "none" and is_gradient(p.get("fill_grad")):
            painter.setBrush(paint_brush(self.local_rect(), p["fill"], p["fill_grad"]))
        else:
            painter.setBrush(make_brush(self.local_rect(), p["fill_type"], p["fill"], p["fill2"], p["grad_angle"]))
        if p["stroke_width"] > 0:
            painter.setPen(self._pen())
        else:
            painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(path)
