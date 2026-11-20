"""Obraz w ramce: kadrowanie, przesuwanie/zoom treści, maski, filtry, obrys naklejki."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPen

from studio_hd.canvas.items.base import BaseItem
from studio_hd.core.imaging import processed_qimage, source_size
from studio_hd.core.paint import paint_brush

MASKS = {"none": "Brak", "rounded": "Zaokrąglona", "ellipse": "Elipsa / koło"}


class ImageItem(BaseItem):
    TYPE = "image"
    LABEL = "Obraz"
    DEFAULTS = {
        "src": "",
        "original_src": "",
        "content": [0.0, 0.0, 100.0, 100.0],  # prostokąt obrazu w lokalnych współrzędnych ramki
        "filters": [],
        "flip_h": False,
        "flip_v": False,
        "mask": "none",
        "radius": 24.0,
        "border_width": 0.0,
        "border_color": "#ffffff",
        "border_color_grad": None,
        "outline_width": 0.0,
        "outline_color": "#ffffff",
        "outline_color_grad": None,
        "focal": [0.5, 0.5],
    }

    @classmethod
    def from_file(cls, path: str, max_w: float | None = None, max_h: float | None = None, props=None):
        iw, ih = source_size(path)
        w, h = float(iw), float(ih)
        if max_w and max_h:
            s = min(max_w / w, max_h / h, 1.0)
            w, h = w * s, h * s
        p = {"src": path, "original_src": path, "content": [0.0, 0.0, w, h]}
        if props:
            p.update(props)
        return cls(p, w, h)

    def display_name(self) -> str:
        if self.props.get("name"):
            return self.props["name"]
        from pathlib import Path
        return Path(self.props["src"]).stem[:24] or self.LABEL

    # ------------------------------------------------------------ content geometry
    def content_rect(self) -> QRectF:
        x, y, w, h = self.props["content"]
        return QRectF(x, y, w, h)

    def set_content_rect(self, r: QRectF) -> None:
        self.props["content"] = [r.x(), r.y(), r.width(), r.height()]
        self.update()

    def is_cropped(self) -> bool:
        c = self.content_rect()
        return (abs(c.x()) > 0.5 or abs(c.y()) > 0.5 or abs(c.width() - self._w) > 0.5
                or abs(c.height() - self._h) > 0.5)

    def clamp_cover(self) -> None:
        """Pilnuje, by obraz zawsze wypełniał całą ramkę."""
        c = self.content_rect()
        if c.width() <= 0 or c.height() <= 0:
            return
        s = max(self._w / c.width(), self._h / c.height(), 1.0)
        if s > 1.0:
            cx, cy = c.center().x(), c.center().y()
            c = QRectF(0, 0, c.width() * s, c.height() * s)
            c.moveCenter(QPointF(cx, cy))
        x = min(0.0, max(self._w - c.width(), c.x()))
        y = min(0.0, max(self._h - c.height(), c.y()))
        c.moveTo(x, y)
        self.set_content_rect(c)

    def pan_content(self, dx: float, dy: float) -> None:
        self.set_content_rect(self.content_rect().translated(dx, dy))
        self.clamp_cover()

    def zoom_content(self, factor: float, local_pt: QPointF | None = None) -> None:
        c = self.content_rect()
        pt = local_pt or QPointF(self._w / 2, self._h / 2)
        nx = pt.x() - (pt.x() - c.x()) * factor
        ny = pt.y() - (pt.y() - c.y()) * factor
        self.set_content_rect(QRectF(nx, ny, c.width() * factor, c.height() * factor))
        self.clamp_cover()

    def fit_cover(self, focal: tuple[float, float] | None = None) -> None:
        iw, ih = self.natural_size()
        fx, fy = focal or tuple(self.props.get("focal", [0.5, 0.5]))
        s = max(self._w / iw, self._h / ih)
        cw, ch = iw * s, ih * s
        x = self._w / 2 - fx * cw
        y = self._h / 2 - fy * ch
        x = min(0.0, max(self._w - cw, x))
        y = min(0.0, max(self._h - ch, y))
        self.set_content_rect(QRectF(x, y, cw, ch))

    def reset_crop(self) -> None:
        """Usuwa kadrowanie – ramka przyjmuje rozmiar całego obrazu (obraz zostaje na miejscu)."""
        c = self.content_rect()
        top_left_scene = self.mapToScene(c.topLeft())
        self._set_size_raw(c.width(), c.height())
        self.setTransformOriginPoint(self._w / 2, self._h / 2)
        self.props["content"] = [0.0, 0.0, c.width(), c.height()]
        self.setPos(self.pos() + (top_left_scene - self.mapToScene(QPointF(0, 0))))
        self.update()

    def natural_size(self) -> tuple[int, int]:
        try:
            return source_size(self.props["src"])
        except Exception:
            c = self.content_rect()
            return int(c.width()), int(c.height())

    def aspect_locked_default(self) -> bool:
        return True

    # ------------------------------------------------------------ resizing
    def on_resize(self, sx, sy, handle, ax, ay) -> None:
        if handle in ("l", "r", "t", "b"):
            # krawędzie = kadrowanie, obraz zostaje w miejscu na scenie
            old_w, old_h = self._w, self._h
            new_w, new_h = old_w * sx, old_h * sy
            c = self.content_rect()
            if handle == "l":
                c.translate(-(old_w - new_w), 0)
            elif handle == "t":
                c.translate(0, -(old_h - new_h))
            self.set_size_anchored(new_w, new_h, ax, ay)
            self.set_content_rect(c)
            self.clamp_cover()
            return
        s = sx if abs(sx - 1) > abs(sy - 1) else sy
        s = max(0.01, s)
        self.set_size_anchored(self._w * s, self._h * s, ax, ay)
        c = self.content_rect()
        self.set_content_rect(QRectF(c.x() * s, c.y() * s, c.width() * s, c.height() * s))

    def scale_props(self, s: float) -> None:
        super().scale_props(s)
        p = self.props
        x, y, w, h = p["content"]
        p["content"] = [x * s, y * s, w * s, h * s]
        p["radius"] = p["radius"] * s
        p["border_width"] = p["border_width"] * s
        p["outline_width"] = p["outline_width"] * s

    # ------------------------------------------------------------ painting
    def mask_path(self) -> QPainterPath:
        path = QPainterPath()
        r = self.local_rect()
        m = self.props["mask"]
        if m == "ellipse":
            path.addEllipse(r)
        elif m == "rounded":
            rad = min(self.props["radius"], r.width() / 2, r.height() / 2)
            path.addRoundedRect(r, rad, rad)
        else:
            path.addRect(r)
        return path

    def content_margin(self) -> float:
        if self.props["mask"] == "none" and not self.is_cropped():
            return self.props["outline_width"] + self.props["border_width"]
        return self.props["border_width"]

    def shape(self) -> QPainterPath:
        return self.mask_path()

    def processed(self):
        p = self.props
        c = self.content_rect()
        iw, _ = self.natural_size()
        scale = iw / c.width() if c.width() > 0 else 1.0
        return processed_qimage(p["src"], p["filters"], p["flip_h"], p["flip_v"], p["outline_width"],
                                p["outline_color"], scale, p.get("outline_color_grad"))

    def paint_content(self, painter: QPainter) -> None:
        p = self.props
        if not p["src"]:
            return
        qimg, pad_ratio = self.processed()
        c = self.content_rect()
        pad = pad_ratio * c.width()
        target = c.adjusted(-pad, -pad, pad, pad)
        painter.save()
        clip = p["mask"] != "none" or self.is_cropped()
        if clip:
            painter.setClipPath(self.mask_path(), Qt.ClipOperation.IntersectClip)
        painter.drawImage(target, qimg)
        painter.restore()
        if p["border_width"] > 0:
            pen = QPen(paint_brush(self.local_rect(), p["border_color"], p.get("border_color_grad")),
                       p["border_width"])
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self.mask_path())
