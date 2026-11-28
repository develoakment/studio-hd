"""Scena pojedynczego artboardu (formatu) z cofaniem opartym na migawkach."""
from __future__ import annotations

import copy
import json

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QUndoCommand, QUndoStack
from PySide6.QtWidgets import QGraphicsScene

from studio_hd.canvas.items import BaseItem, ImageItem, SectionItem, item_from_dict, new_uid
from studio_hd.core.formats import Format, get_format
from studio_hd.i18n import tr

PASTEBOARD = 1400


class SnapshotCommand(QUndoCommand):
    def __init__(self, scene: "ArtboardScene", before: dict, after: dict, text: str):
        super().__init__(text)
        self.scene = scene
        self.before = before
        self.after = after
        self._first = True

    def redo(self):
        if self._first:
            self._first = False
            return
        self.scene.restore(self.after)

    def undo(self):
        self.scene.restore(self.before)


class ArtboardScene(QGraphicsScene):
    changed_state = Signal()  # po każdej zatwierdzonej zmianie
    items_rebuilt = Signal()

    def __init__(self, data: dict, parent=None):
        super().__init__(parent)
        self.uid: str = data.get("uid") or new_uid()
        self.name: str = data.get("name", "")
        self.format_key: str = data.get("format", "yt_thumb")
        self.aw: int = int(data.get("w", 1280))
        self.ah: int = int(data.get("h", 720))
        self.bg_color: str = data.get("bg_color", "#ffffff")
        self.bg_transparent: bool = bool(data.get("bg_transparent", False))
        self.is_master: bool = bool(data.get("is_master", False))
        self.source_uid: str = data.get("source_uid", "")
        self.show_sections = True
        self.show_safe = False
        self.show_grid = False
        self.grid_size = 40
        self.exporting = False
        self.no_background = False  # render samych obiektów (miniatury elementów, schowek)
        self.guides: list[tuple[str, float]] = []  # linie przyciągania (orientacja, pozycja)
        self.undo_stack = QUndoStack(self)
        self._update_rect()
        for d in sorted(data.get("items", []), key=lambda x: x.get("z", 0)):
            self.addItem(item_from_dict(d))
        self._committed = self.snapshot()

    # ------------------------------------------------------------ basics
    # PySide nie zawsze przejmuje własność elementów dodanych w __init__ podklasy,
    # więc trzymamy silne referencje sami.
    def addItem(self, item) -> None:  # noqa: N802 (API Qt)
        if not hasattr(self, "_refs"):
            self._refs = set()
        self._refs.add(item)
        super().addItem(item)

    def removeItem(self, item) -> None:  # noqa: N802
        super().removeItem(item)
        if hasattr(self, "_refs"):
            self._refs.discard(item)

    @property
    def fmt(self) -> Format:
        return get_format(self.format_key, self.aw, self.ah)

    def artboard_rect(self) -> QRectF:
        return QRectF(0, 0, self.aw, self.ah)

    def _update_rect(self):
        m = max(self.aw, self.ah) * 0.6 + 200
        self.setSceneRect(QRectF(-m, -m, self.aw + 2 * m, self.ah + 2 * m))

    def set_size(self, w: int, h: int, fmt_key: str | None = None):
        self.aw, self.ah = int(w), int(h)
        if fmt_key:
            self.format_key = fmt_key
        self._update_rect()
        self.update()

    def design_items(self) -> list[BaseItem]:
        return [i for i in self.items() if isinstance(i, BaseItem) and i.parentItem() is None]

    def sorted_items(self) -> list[BaseItem]:
        return sorted(self.design_items(), key=lambda i: i.zValue())

    def item_by_uid(self, uid: str) -> BaseItem | None:
        for i in self.design_items():
            if i.uid == uid:
                return i
        return None

    def selected(self) -> list[BaseItem]:
        return [i for i in self.selectedItems() if isinstance(i, BaseItem)]

    def next_z(self) -> float:
        zs = [i.zValue() for i in self.design_items()]
        return (max(zs) + 1) if zs else 1

    def add(self, item: BaseItem, select: bool = True, commit: str | None = None) -> BaseItem:
        if item.zValue() == 0:
            item.setZValue(self.next_z())
        self.addItem(item)
        if select:
            self.clearSelection()
            item.setSelected(True)
        if commit:
            self.commit(commit)
        return item

    def remove_items(self, items: list[BaseItem]) -> None:
        for it in items:
            self.removeItem(it)

    def normalize_z(self):
        for n, it in enumerate(self.sorted_items(), start=1):
            it.setZValue(n)

    # ------------------------------------------------------------ state / undo
    def snapshot(self) -> dict:
        return {
            "uid": self.uid,
            "name": self.name,
            "format": self.format_key,
            "w": self.aw,
            "h": self.ah,
            "bg_color": self.bg_color,
            "bg_transparent": self.bg_transparent,
            "is_master": self.is_master,
            "source_uid": self.source_uid,
            "items": [i.to_dict() for i in self.sorted_items()],
        }

    def restore(self, state: dict) -> None:
        sel = {i.uid for i in self.selected()}
        for it in self.design_items():
            self.removeItem(it)
        self.name = state.get("name", self.name)
        self.bg_color = state["bg_color"]
        self.bg_transparent = state["bg_transparent"]
        self.set_size(state["w"], state["h"], state.get("format"))
        for d in state["items"]:
            it = item_from_dict(d)
            self.addItem(it)
            if it.uid in sel:
                it.setSelected(True)
        self._committed = copy.deepcopy(state)
        self.items_rebuilt.emit()
        self.changed_state.emit()
        self.update()

    def commit(self, text: str = "Zmiana") -> bool:
        """Zatwierdza bieżący stan jako krok cofania (jeśli coś się zmieniło)."""
        now = self.snapshot()
        if json.dumps(now, sort_keys=True, default=str) == json.dumps(self._committed, sort_keys=True, default=str):
            return False
        cmd = SnapshotCommand(self, self._committed, now, tr(text))
        self._committed = copy.deepcopy(now)
        self.undo_stack.push(cmd)
        self.changed_state.emit()
        return True

    # ------------------------------------------------------------ snapping
    def snap_targets(self, exclude: set[str]) -> tuple[list[float], list[float]]:
        xs = [0.0, self.aw / 2, float(self.aw)]
        ys = [0.0, self.ah / 2, float(self.ah)]
        for it in self.design_items():
            if it.uid in exclude or not it.isVisible() or isinstance(it, SectionItem) and not self.show_sections:
                continue
            b = it.scene_bounds()
            xs += [b.left(), b.center().x(), b.right()]
            ys += [b.top(), b.center().y(), b.bottom()]
        return xs, ys

    def compute_snap(self, rect: QRectF, exclude: set[str], tol: float) -> tuple[float, float, list]:
        xs, ys = self.snap_targets(exclude)
        best_dx, best_dy = None, None
        gx = gy = None
        for v in (rect.left(), rect.center().x(), rect.right()):
            for t in xs:
                d = t - v
                if abs(d) <= tol and (best_dx is None or abs(d) < abs(best_dx)):
                    best_dx, gx = d, t
        for v in (rect.top(), rect.center().y(), rect.bottom()):
            for t in ys:
                d = t - v
                if abs(d) <= tol and (best_dy is None or abs(d) < abs(best_dy)):
                    best_dy, gy = d, t
        guides = []
        if gx is not None:
            guides.append(("v", gx))
        if gy is not None:
            guides.append(("h", gy))
        return best_dx or 0.0, best_dy or 0.0, guides

    # ------------------------------------------------------------ drawing
    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        if self.no_background:
            return
        from studio_hd.ui.theme import current as _theme
        th = _theme()
        painter.fillRect(rect, QColor(th.canvas_bg))
        ab = self.artboard_rect()
        if not self.exporting:
            # cień artboardu
            painter.fillRect(ab.translated(0, 10).adjusted(-4, -4, 4, 4), QColor(0, 0, 0, 90))
        if self.bg_transparent:
            if self.exporting:
                return
            s = 16
            painter.save()
            painter.setClipRect(ab)
            painter.fillRect(ab, QColor(th.checker[0]))
            c2 = QColor(th.checker[1])
            x0 = int(max(ab.left(), rect.left()) // s * s)
            y0 = int(max(ab.top(), rect.top()) // s * s)
            for y in range(y0, int(min(ab.bottom(), rect.bottom())) + s, s):
                for x in range(x0, int(min(ab.right(), rect.right())) + s, s):
                    if ((x // s) + (y // s)) % 2:
                        painter.fillRect(QRectF(x, y, s, s), c2)
            painter.restore()
        else:
            painter.fillRect(ab, QColor(self.bg_color))

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        if self.exporting:
            return
        ab = self.artboard_rect()
        # przyciemnienie obszaru poza artboardem (wizualne przycięcie)
        from studio_hd.ui.theme import current as _theme
        dim = QColor(_theme().canvas_bg)                 # kolor tła płótna z motywu (etap 17)
        dim.setAlpha(200)
        sr = self.sceneRect()
        painter.fillRect(QRectF(sr.left(), sr.top(), sr.width(), ab.top() - sr.top()), dim)
        painter.fillRect(QRectF(sr.left(), ab.bottom(), sr.width(), sr.bottom() - ab.bottom()), dim)
        painter.fillRect(QRectF(sr.left(), ab.top(), ab.left() - sr.left(), ab.height()), dim)
        painter.fillRect(QRectF(ab.right(), ab.top(), sr.right() - ab.right(), ab.height()), dim)
        views = self.views()
        z = views[0].transform().m11() if views else 1.0
        z = max(z, 0.01)
        if self.show_grid:
            pen = QPen(QColor(255, 255, 255, 28), 1 / z)
            painter.setPen(pen)
            g = self.grid_size
            x = g
            while x < self.aw:
                painter.drawLine(QPointF(x, 0), QPointF(x, self.ah))
                x += g
            y = g
            while y < self.ah:
                painter.drawLine(QPointF(0, y), QPointF(self.aw, y))
                y += g
        if self.show_safe:
            f = self.fmt
            painter.setBrush(QColor(255, 50, 80, 60))
            painter.setPen(QPen(QColor(255, 50, 80, 160), 1 / z))
            for (x, y, w, h, _label) in f.covered:
                painter.drawRect(QRectF(x, y, w, h))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#00e0a4"), 2 / z, Qt.PenStyle.DashLine))
            sx, sy, sw, sh = f.safe
            painter.drawRect(QRectF(sx, sy, sw, sh))
            painter.setPen(QPen(QColor("#ffb020"), 1.5 / z, Qt.PenStyle.DotLine))
            for (x, y, w, h, _label) in f.crops:
                painter.drawRect(QRectF(x, y, w, h))
        if self.guides:
            painter.setPen(QPen(QColor("#ff3dbb"), 1 / z))
            for orient, v in self.guides:
                if orient == "v":
                    painter.drawLine(QPointF(v, sr.top()), QPointF(v, sr.bottom()))
                else:
                    painter.drawLine(QPointF(sr.left(), v), QPointF(sr.right(), v))

    # ------------------------------------------------------------ rendering
    def render_image(self, scale: float = 1.0, transparent: bool | None = None) -> QImage:
        sel = self.selectedItems()
        for it in sel:
            it.setSelected(False)
        self.exporting = True
        self.guides = []
        w, h = max(1, int(round(self.aw * scale))), max(1, int(round(self.ah * scale)))
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        if not self.bg_transparent and transparent is not True:
            p.fillRect(QRectF(0, 0, w, h), QColor(self.bg_color))
        self.render(p, QRectF(0, 0, w, h), self.artboard_rect())
        p.end()
        self.exporting = False
        for it in sel:
            it.setSelected(True)
        return img

    def sample_color(self, pt: QPointF) -> QColor:
        img = self.render_image(1.0)
        x = int(min(max(pt.x(), 0), self.aw - 1))
        y = int(min(max(pt.y(), 0), self.ah - 1))
        return QColor(img.pixel(x, y))

    # ------------------------------------------------------------ helpers
    def section_at(self, pt: QPointF) -> SectionItem | None:
        best = None
        for it in sorted(self.design_items(), key=lambda i: -i.zValue()):
            if isinstance(it, SectionItem) and it.mapToScene(it.shape()).contains(pt):
                best = it
                break
        return best

    def fill_placeholder(self, section: SectionItem, path: str) -> ImageItem:
        old = self.item_by_uid(section.props.get("content_uid", ""))
        z = section.zValue() - 0.5
        if old is not None:
            z = old.zValue()
            self.removeItem(old)
        img = ImageItem.from_file(path)
        img.set_geometry(section.pos().x(), section.pos().y(), section.w, section.h, section.rotation())
        img.props["role"] = section.props["role"]
        img.props["name"] = section.display_name().split(": ")[-1]
        img.fit_cover()
        img.setZValue(z)
        self.addItem(img)
        section.props["content_uid"] = img.uid
        section.update()
        self.clearSelection()
        img.setSelected(True)
        return img
