"""Pociągnięcia pisakiem (edytowalne wektory)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPainterPathStroker, QPen

from studio_hd.canvas.items.base import BaseItem
from studio_hd.core.paint import paint_brush

PEN_KINDS = {"pen": "Pisak", "marker": "Marker", "highlighter": "Zakreślacz"}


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


class StrokeItem(BaseItem):
    TYPE = "stroke"
    LABEL = "Rysunek"
    DEFAULTS = {"points": [], "color": "#ff2d55", "color_grad": None, "width": 8.0, "kind": "pen"}

    @classmethod
    def from_scene_points(cls, pts: list[QPointF], props: dict) -> "StrokeItem":
        width = float(props.get("width", 8))
        m = width / 2 + 1
        xs = [p.x() for p in pts]
        ys = [p.y() for p in pts]
        x0, y0 = min(xs) - m, min(ys) - m
        w = max(xs) - min(xs) + 2 * m
        h = max(ys) - min(ys) + 2 * m
        local = simplify([[p.x() - x0, p.y() - y0] for p in pts])
        d = dict(props)
        d["points"] = local
        item = cls(d, w, h)
        item.setPos(x0, y0)
        return item

    def main_color_key(self) -> str | None:
        return "color"

    def display_name(self) -> str:
        from studio_hd.i18n import tr
        return self.props.get("name") or tr(PEN_KINDS.get(self.props["kind"], self.LABEL))

    def _pen(self) -> QPen:
        p = self.props
        brush = paint_brush(self.local_rect(), p["color"], p.get("color_grad"),
                            40 if p["kind"] == "highlighter" else 100)
        width = p["width"] * (2.2 if p["kind"] == "highlighter" else 1.0)
        pen = QPen(brush, width)
        if p["kind"] == "pen":
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        else:
            pen.setCapStyle(Qt.PenCapStyle.SquareCap)
            pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
        return pen

    def path(self) -> QPainterPath:
        return smooth_path(self.props["points"])

    def shape(self) -> QPainterPath:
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
        if self.props["kind"] == "highlighter":
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        painter.setPen(self._pen())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self.path())
