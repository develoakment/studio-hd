"""Pociągnięcia pisakiem (edytowalne wektory).

Rodzaj „Strzałka odręczna” (``kind="arrow"``): ogon rysuje się jak pędzlem od początku do końca, a grot dokleja się
sam na końcu ruchu (albo na obu końcach) – skierowany wzdłuż końcówki linii, wielkość zależy od grubości.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF

from studio_hd.canvas.items.base import BaseItem
from studio_hd.core.paint import paint_brush

PEN_KINDS = {"pen": "Pisak", "marker": "Marker", "highlighter": "Zakreślacz", "arrow": "Strzałka odręczna"}
ARROW_HEADS = {"end": "Na końcu", "both": "Na obu końcach"}
HEAD_LEN = 3.2          # długość grotu = max(grubość × HEAD_LEN, 14 px) × wielkość grotu (%)
HEAD_WIDTH = 0.6        # połowa szerokości grotu względem jego długości


def smooth_path(points: list[list[float]]) -> QPainterPath:
    path = QPainterPath()
    if not points:
        return path
    pts = [QPointF(x, y) for x, y in points]
    path.moveTo(pts[0])
    if len(pts) == 1:
        path.lineTo(pts[0] + QPointF(0.01, 0.01))
        return path
    if len(pts) == 2:
        path.lineTo(pts[1])
        return path
    for i in range(1, len(pts) - 1):
        mid = (pts[i] + pts[i + 1]) / 2
        path.quadTo(pts[i], mid)
    path.lineTo(pts[-1])
    return path


def simplify(points: list[list[float]], min_dist: float = 1.5) -> list[list[float]]:
    out: list[list[float]] = []
    for p in points:
        if not out or (abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1])) >= min_dist:
            out.append(p)
    if points and out[-1] != points[-1]:
        out.append(points[-1])
    return out


def smooth_points(points: list[list[float]], passes: int = 2) -> list[list[float]]:
    """Wygładza drżenie ręki (średnia ważona z sąsiadami); pierwszy i ostatni punkt zostają na miejscu."""
    pts = [list(p) for p in points]
    for _ in range(passes):
        if len(pts) < 3:
            break
        pts = [pts[0]] + [[(pts[i - 1][0] + 2 * pts[i][0] + pts[i + 1][0]) / 4,
                           (pts[i - 1][1] + 2 * pts[i][1] + pts[i + 1][1]) / 4]
                          for i in range(1, len(pts) - 1)] + [pts[-1]]
    return pts


def head_length(width: float, head_size: float = 100) -> float:
    return max(width * HEAD_LEN, 14.0) * head_size / 100.0


def _cut_head(pts: list[list[float]], length: float) -> tuple[list[list[float]], QPolygonF | None]:
    """Odcina od końca linii odcinek długości ``length`` (mierzonej po linii) i stawia na nim grot.

    Kierunek grotu to cięciwa tego odcinka – uśrednia drżenie końcówki. Zwraca (trzon, wielokąt grotu).
    """
    total = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    length = min(length, total * 0.9)                    # krótka kreska: mniejszy grot, ale coś zostaje z trzonu
    tip = pts[-1]
    acc, i, base = 0.0, len(pts) - 1, list(pts[0])
    while i > 0:
        d = math.dist(pts[i - 1], pts[i])
        if d > 0 and acc + d >= length:
            t = (length - acc) / d
            base = [pts[i][0] + (pts[i - 1][0] - pts[i][0]) * t, pts[i][1] + (pts[i - 1][1] - pts[i][1]) * t]
            break
        acc += d
        i -= 1
    dx, dy = tip[0] - base[0], tip[1] - base[1]
    n = math.hypot(dx, dy)
    if n < 1e-6:
        return pts, None
    ux, uy = dx / n, dy / n
    hw = length * HEAD_WIDTH
    head = QPolygonF([QPointF(tip[0], tip[1]), QPointF(base[0] - uy * hw, base[1] + ux * hw),
                      QPointF(base[0] + uy * hw, base[1] - ux * hw)])
    inner = [base[0] + ux * n * 0.3, base[1] + uy * n * 0.3]   # trzon wchodzi w grot – bez szczeliny między nimi
    return pts[:i] + [base, inner], head


def arrow_parts(points: list[list[float]], width: float, head_size: float = 100,
                heads: str = "end") -> tuple[QPainterPath, list[QPolygonF]]:
    """Trzon (ścieżka do obrysu pisakiem) i groty (wielokąty do wypełnienia) strzałki odręcznej."""
    pts = [list(p) for p in points]
    if len(pts) < 2 or all(math.dist(pts[0], q) < 0.5 for q in pts[1:]):
        return smooth_path(pts), []
    length = head_length(width, head_size)
    polys: list[QPolygonF] = []
    shaft, head = _cut_head(pts, length)
    if head is not None:
        polys.append(head)
        if heads == "both":
            rev, head2 = _cut_head(shaft[::-1], length)
            if head2 is not None:
                shaft = rev[::-1]
                polys.append(head2)
    return smooth_path(shaft), polys


def arrow_outline(points: list[list[float]], width: float, head_size: float = 100, heads: str = "end",
                  min_width: float = 0.0) -> QPainterPath:
    """Cała strzałka jako jeden kształt do wypełnienia (podgląd w trakcie rysowania, trafienia myszą)."""
    shaft, polys = arrow_parts(points, width, head_size, heads)
    st = QPainterPathStroker()
    st.setWidth(max(width, min_width))
    st.setCapStyle(Qt.PenCapStyle.RoundCap)
    st.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    out = st.createStroke(shaft)
    for poly in polys:
        out.addPolygon(poly)
        out.closeSubpath()
    out.setFillRule(Qt.FillRule.WindingFill)
    return out


def prepare_points(points: list[list[float]], kind: str, width: float) -> list[list[float]]:
    """Punkty pociągnięcia po przerzedzeniu; strzałka jest dodatkowo wygładzona, żeby grot nie łapał drżenia ręki."""
    if kind != "arrow":
        return simplify(points)
    return smooth_points(simplify(points, max(3.0, width * 0.5)))


class StrokeItem(BaseItem):
    TYPE = "stroke"
    LABEL = "Rysunek"
    DEFAULTS = {"points": [], "color": "#ff2d55", "color_grad": None, "width": 8.0, "kind": "pen",
                "heads": "end", "head_size": 100}

    @classmethod
    def from_scene_points(cls, pts: list[QPointF], props: dict) -> "StrokeItem":
        width = float(props.get("width", 8))
        kind = props.get("kind", "pen")
        m = width / 2 + 1
        if kind == "arrow":      # grot jest szerszy niż linia – ramka elementu musi go objąć
            m = max(m, head_length(width, props.get("head_size", 100)) * HEAD_WIDTH + 1)
        xs = [p.x() for p in pts]
        ys = [p.y() for p in pts]
        x0, y0 = min(xs) - m, min(ys) - m
        w = max(xs) - min(xs) + 2 * m
        h = max(ys) - min(ys) + 2 * m
        local = prepare_points([[p.x() - x0, p.y() - y0] for p in pts], kind, width)
        d = dict(props)
        d["points"] = local
        item = cls(d, w, h)
        item.setPos(x0, y0)
        return item

    def main_color_key(self) -> str | None:
        return "color"

    def content_margin(self) -> float:
        p = self.props
        if p["kind"] != "arrow":
            return 0.0
        return head_length(p["width"], p.get("head_size", 100)) * HEAD_WIDTH + 1

    def display_name(self) -> str:
        from studio_hd.i18n import tr
        return self.props.get("name") or tr(PEN_KINDS.get(self.props["kind"], self.LABEL))

    def _pen(self) -> QPen:
        p = self.props
        brush = paint_brush(self.local_rect(), p["color"], p.get("color_grad"),
                            40 if p["kind"] == "highlighter" else 100)
        width = p["width"] * (2.2 if p["kind"] == "highlighter" else 1.0)
        pen = QPen(brush, width)
        if p["kind"] in ("pen", "arrow"):
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        else:
            pen.setCapStyle(Qt.PenCapStyle.SquareCap)
            pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
        return pen

    def path(self) -> QPainterPath:
        return smooth_path(self.props["points"])

    def shape(self) -> QPainterPath:
        p = self.props
        if p["kind"] == "arrow":
            return arrow_outline(p["points"], p["width"], p.get("head_size", 100), p.get("heads", "end"),
                                 min_width=12.0)
        st = QPainterPathStroker()
        st.setWidth(max(12.0, self.props["width"] * 1.5))
        return st.createStroke(self.path())

    def on_resize(self, sx, sy, handle, ax, ay) -> None:
        if handle in ("tl", "tr", "br", "bl"):
            s = sx if abs(sx - 1) > abs(sy - 1) else sy
            sx = sy = s
        self.set_size_anchored(self._w * sx, self._h * sy, ax, ay)
        self.props["points"] = [[x * sx, y * sy] for x, y in self.props["points"]]

    def scale_props(self, s: float) -> None:
        super().scale_props(s)
        self.props["points"] = [[x * s, y * s] for x, y in self.props["points"]]
        self.props["width"] = self.props["width"] * s

    def paint_content(self, painter: QPainter) -> None:
        p = self.props
        if p["kind"] == "arrow":
            shaft, heads = arrow_parts(p["points"], p["width"], p.get("head_size", 100), p.get("heads", "end"))
            painter.setPen(self._pen())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(shaft)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(paint_brush(self.local_rect(), p["color"], p.get("color_grad")))
            for poly in heads:
                painter.drawPolygon(poly)
            return
        if p["kind"] == "highlighter":
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        painter.setPen(self._pen())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self.path())
