"""Widok płótna: zoom, przesuwanie, narzędzia, uchwyty transformacji, przyciąganie."""
from __future__ import annotations

import math

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QGraphicsPathItem, QGraphicsView, QWidget

from studio_hd.canvas.elements import scale_items_about, selection_bounds
from studio_hd.canvas.items import BaseItem, ImageItem, SectionItem, ShapeItem, StrokeItem, TextItem
from studio_hd.canvas.items.base import CORNER_HANDLES, HANDLES
from studio_hd.canvas.items.stroke import arrow_outline, prepare_points, smooth_path
from studio_hd.canvas.scene import ArtboardScene
from studio_hd.i18n import tr
from studio_hd.ui import theme as _theme

ASSET_MIME = "application/x-studiohd-asset"
# kafelki Trybu Wideo spoza bazy assetów: „seq:<uid>”, „ref:<uid>”, „shape:<rodzaj>”, „title:<preset>” (etap 15)
ITEM_MIME = "application/x-studiohd-item"

TOOLS = ["select", "hand", "shape", "text", "pen", "eraser", "eyedropper", "section", "crop"]

_HANDLE_CURSORS = {
    "tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor,
    "tr": Qt.CursorShape.SizeBDiagCursor, "bl": Qt.CursorShape.SizeBDiagCursor,
    "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor,
    "l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
}


class CanvasView(QGraphicsView):
    zoom_changed = Signal(float)
    cursor_moved = Signal(QPointF)
    tool_changed = Signal(str)
    request_text_edit = Signal(object)
    request_fill_placeholder = Signal(object)
    color_picked = Signal(QColor)
    files_dropped = Signal(list, QPointF)
    assets_dropped = Signal(list, QPointF)
    context_requested = Signal(QPointF, object)
    geometry_live = Signal()  # podczas przeciągania (odświeżenie paneli)
    committed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
                            | QPainter.RenderHint.TextAntialiasing)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setBackgroundBrush(QColor(_theme.current().canvas_bg))
        _theme.notifier.changed.connect(self._theme_changed)     # etap 17: tło płótna z motywu
        self.tool = "select"
        self.shape_kind = "rect"
        self.shape_defaults: dict = {}
        self.text_defaults: dict = {}
        self.pen_props = {"color": "#ff2d55", "width": 8.0, "kind": "pen", "heads": "end", "head_size": 100}
        self.section_role = "subject"
        self.snap_enabled = True
        self.crop_item: ImageItem | None = None
        self._state: str | None = None
        self._press_scene = QPointF()
        self._press_view = QPointF()
        self._solo: list = []            # klik w jeden z kilku zaznaczonych: puszczenie bez ruchu zaznacza tylko go
        self._start_states: dict[str, dict] = {}
        self._handle: str | None = None
        self._multi_rect: QRectF | None = None
        self._temp = None
        self._pen_points: list[QPointF] = []
        self._rubber: QRectF | None = None
        self._space = False
        self._pan_last = QPointF()
        self._prev_tool: str | None = None

    # ------------------------------------------------------------ scene access
    def ascene(self) -> ArtboardScene | None:
        s = self.scene()
        return s if isinstance(s, ArtboardScene) else None

    def zoom(self) -> float:
        return self.transform().m11()

    def set_tool(self, tool: str) -> None:
        if self.crop_item is not None and tool != "crop":
            self.exit_crop()
        self.tool = tool
        cursors = {
            "hand": Qt.CursorShape.OpenHandCursor, "text": Qt.CursorShape.IBeamCursor,
            "pen": Qt.CursorShape.CrossCursor, "shape": Qt.CursorShape.CrossCursor,
            "section": Qt.CursorShape.CrossCursor, "eyedropper": Qt.CursorShape.CrossCursor,
            "eraser": Qt.CursorShape.PointingHandCursor,
        }
        self.viewport().setCursor(cursors.get(tool, Qt.CursorShape.ArrowCursor))
        if tool == "crop":
            sel = self.ascene().selected() if self.ascene() else []
            img = next((i for i in sel if isinstance(i, ImageItem)), None)
            if img:
                self.enter_crop(img)
            else:
                self.tool = "select"
        self.tool_changed.emit(self.tool)

    # ------------------------------------------------------------ zoom
    def set_zoom(self, z: float, anchor_view: QPointF | None = None) -> None:
        z = max(0.03, min(16.0, z))
        anchor_view = anchor_view if anchor_view is not None else QPointF(self.viewport().rect().center())
        before = self.mapToScene(anchor_view.toPoint())
        self.setTransform(QTransform.fromScale(z, z))
        after = self.mapToScene(anchor_view.toPoint())
        d = after - before
        self.translate(d.x(), d.y())
        self.zoom_changed.emit(self.zoom())
        self.viewport().update()

    def zoom_by(self, factor: float, anchor_view: QPointF | None = None) -> None:
        self.set_zoom(self.zoom() * factor, anchor_view)

    def fit_artboard(self) -> None:
        sc = self.ascene()
        if not sc:
            return
        r = sc.artboard_rect()
        m = max(r.width(), r.height()) * 0.06
        self.fitInView(r.adjusted(-m, -m, m, m), Qt.AspectRatioMode.KeepAspectRatio)
        self.zoom_changed.emit(self.zoom())

    def zoom_to_selection(self) -> None:
        sc = self.ascene()
        if not sc or not sc.selected():
            return self.fit_artboard()
        r = QRectF()
        for it in sc.selected():
            r = r.united(it.scene_bounds())
        m = max(r.width(), r.height()) * 0.15 + 10
        self.fitInView(r.adjusted(-m, -m, m, m), Qt.AspectRatioMode.KeepAspectRatio)
        self.zoom_changed.emit(self.zoom())

    def wheelEvent(self, e) -> None:
        pos = e.position()
        if self.crop_item is not None:
            sp = self.mapToScene(pos.toPoint())
            if self.crop_item.mapToScene(self.crop_item.shape()).contains(sp) or True:
                f = 1.1 if e.angleDelta().y() > 0 else 1 / 1.1
                self.crop_item.zoom_content(f, self.crop_item.mapFromScene(sp))
                self.viewport().update()
                self._schedule_crop_commit()
                return
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
            self.zoom_by(f, pos)
            return
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - e.angleDelta().y())
            return
        super().wheelEvent(e)

    def _schedule_crop_commit(self):
        sc = self.ascene()
        if sc:
            sc.commit("Kadrowanie")
            self.committed.emit()

    # ------------------------------------------------------------ crop mode
    def enter_crop(self, item: ImageItem) -> None:
        self.crop_item = item
        self.tool = "crop"
        self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
        self.tool_changed.emit("crop")
        self.viewport().update()

    def exit_crop(self) -> None:
        if self.crop_item is None:
            return
        self.crop_item = None
        self.tool = "select"
        self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        sc = self.ascene()
        if sc:
            sc.commit("Kadrowanie")
            self.committed.emit()
        self.tool_changed.emit("select")
        self.viewport().update()

    # ------------------------------------------------------------ hit testing
    def item_at(self, sp: QPointF, include_locked: bool = False, alt: bool = False) -> BaseItem | None:
        sc = self.ascene()
        if not sc:
            return None
        cands = [i for i in sc.items(sp) if isinstance(i, BaseItem) and i.isVisible()
                 and (include_locked or not i.props.get("locked"))]
        cands = [i for i in cands if i.mapToScene(i.shape()).contains(sp)]
        cands.sort(key=lambda i: -i.zValue())
        if alt:
            secs = [i for i in cands if isinstance(i, SectionItem)]
            if secs:
                return secs[0]
        non_sec = [i for i in cands if not isinstance(i, SectionItem)]
        if non_sec:
            # pusty placeholder nad obrazem wygrywa (żeby dało się go wypełnić)
            top = non_sec[0]
            for s in cands:
                if isinstance(s, SectionItem) and s.zValue() > top.zValue() and s.is_empty_placeholder():
                    return s
            return top
        return cands[0] if cands else None

    def handle_positions(self, item: BaseItem) -> dict[str, QPointF]:
        out = {k: item.mapToScene(QPointF(fx * item.w, fy * item.h)) for k, (fx, fy) in HANDLES.items()}
        z = max(self.zoom(), 0.01)
        out["rot"] = item.mapToScene(QPointF(item.w / 2, -28 / z))
        return out

    def handle_at(self, sp: QPointF) -> tuple[BaseItem | None, str | None]:
        sc = self.ascene()
        if not sc:
            return None, None
        sel = sc.selected()
        if len(sel) != 1 or sel[0].props.get("locked"):
            return None, None
        it = sel[0]
        tol = 8 / max(self.zoom(), 0.01)
        for k, pt in self.handle_positions(it).items():
            if isinstance(it, TextItem) and k in ("t", "b"):
                continue
            if isinstance(it, ShapeItem) and it.props["kind"] == "line" and k in ("t", "b", "tl", "tr", "bl", "br"):
                continue
            if QLineF(pt, sp).length() <= tol:
                return it, k
        return None, None

    def multi_selection_rect(self) -> QRectF | None:
        """Prostokąt obejmujący zaznaczenie wielu elementów (None, gdy zaznaczony jest jeden lub coś zablokowano)."""
        sc = self.ascene()
        if not sc:
            return None
        sel = sc.selected()
        if len(sel) < 2 or any(i.props.get("locked") for i in sel):
            return None
        return selection_bounds(sel)

    def multi_handle_at(self, sp: QPointF) -> str | None:
        r = self.multi_selection_rect()
        if r is None:
            return None
        tol = 9 / max(self.zoom(), 0.01)
        for k in CORNER_HANDLES:
            fx, fy = HANDLES[k]
            if QLineF(QPointF(r.x() + fx * r.width(), r.y() + fy * r.height()), sp).length() <= tol:
                return k
        return None

    # ------------------------------------------------------------ selection helpers
    def _expand_group(self, item: BaseItem) -> list[BaseItem]:
        g = item.props.get("group")
        sc = self.ascene()
        if not g or not sc:
            return [item]
        return [i for i in sc.design_items() if i.props.get("group") == g]

    def _begin_states(self, items: list[BaseItem]) -> None:
        self._start_states = {i.uid: i.to_dict() for i in items}

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, e) -> None:
        sc = self.ascene()
        if sc is None:
            return super().mousePressEvent(e)
        sp = self.mapToScene(e.position().toPoint())
        self._press_scene = sp
        self._press_view = e.position()
        self._solo = []
        if e.button() == Qt.MouseButton.MiddleButton or (e.button() == Qt.MouseButton.LeftButton and
                                                          (self._space or self.tool == "hand")):
            self._state = "pan"
            self._pan_last = e.position()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if e.button() == Qt.MouseButton.RightButton:
            it = self.item_at(sp)
            if it is not None and not it.isSelected():
                sc.clearSelection()
                for g in self._expand_group(it):
                    g.setSelected(True)
            self.context_requested.emit(e.globalPosition(), it)
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        mods = e.modifiers()
        tool = self.tool

        if tool == "crop" and self.crop_item is not None:
            if self.crop_item.mapToScene(self.crop_item.content_rect()).boundingRect().contains(sp) or \
                    self.crop_item.mapToScene(self.crop_item.shape()).contains(sp):
                self._state = "crop_pan"
                self._last_crop = sp
                return
            self.exit_crop()
            tool = "select"

        if tool == "select":
            corner = self.multi_handle_at(sp)
            if corner is not None:
                sel = sc.selected()
                self._begin_states(sel)
                self._multi_rect = selection_bounds(sel)
                self._handle = corner
                self._state = "multi_scale"
                return
            it, handle = self.handle_at(sp)
            if it is not None:
                self._handle = handle
                self._begin_states([it])
                self._state = "rotate" if handle == "rot" else "resize"
                return
            it = self.item_at(sp, alt=bool(mods & Qt.KeyboardModifier.AltModifier))
            if it is not None:
                # Ctrl/Shift+klik = dodaj do zaznaczenia / usuń z niego (całą grupę)
                # Alt+klik = dokładnie element pod kursorem (także pojedynczy element w grupie)
                single = bool(mods & Qt.KeyboardModifier.AltModifier)
                toggle = bool(mods & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier))
                group = [it] if single else self._expand_group(it)
                if toggle:
                    new_state = not it.isSelected()
                    for g in group:
                        g.setSelected(new_state)
                elif single or not it.isSelected():
                    sc.clearSelection()
                    for g in group:
                        g.setSelected(True)
                elif any(i not in group for i in sc.selected()):
                    self._solo = group       # zostaje do przeciągania; puszczenie bez ruchu – tylko on
                movable = [i for i in sc.selected() if not i.props.get("locked")]
                self._begin_states(movable)
                self._state = "move" if movable else None
                return
            if not (mods & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)):
                sc.clearSelection()
            self._state = "rubber"
            self._rubber = QRectF(sp, sp)
            return

        if tool in ("shape", "section"):
            self._state = "create"
            if tool == "shape":
                props = dict(self.shape_defaults)
                props["kind"] = self.shape_kind
                self._temp = ShapeItem(props, 1, 1)
            else:
                self._temp = SectionItem({"role": self.section_role, "placeholder": False}, 1, 1)
            self._temp.setPos(sp)
            sc.add(self._temp)
            return

        if tool == "text":
            props = dict(self.text_defaults)
            item = TextItem(props)
            item.setPos(sp - QPointF(0, item.h / 2))
            sc.add(item, commit="Dodaj tekst")
            self.committed.emit()
            self.set_tool("select")
            self.request_text_edit.emit(item)
            return

        if tool == "pen":
            self._state = "pen"
            self._pen_points = [sp]
            self._temp = QGraphicsPathItem()
            preview = StrokeItem({**self.pen_props, "points": []}, 1, 1)
            if self.pen_props["kind"] == "arrow":     # podgląd strzałki: wypełniony kształt z grotem na bieżąco
                self._temp.setPen(Qt.PenStyle.NoPen)
                self._temp.setBrush(QColor(self.pen_props["color"]))
            else:
                self._temp.setPen(preview._pen())
            self._temp.setZValue(1e6)
            sc.addItem(self._temp)
            return

        if tool == "eraser":
            self._state = "erase"
            self._erase_at(sp)
            return

        if tool == "eyedropper":
            self.color_picked.emit(sc.sample_color(sp))
            self.set_tool("select")
            return

    def _erase_at(self, sp: QPointF) -> None:
        sc = self.ascene()
        tol = 6 / max(self.zoom(), 0.01)
        area = QRectF(sp.x() - tol, sp.y() - tol, 2 * tol, 2 * tol)
        for it in sc.items(area):
            if isinstance(it, StrokeItem) and not it.props.get("locked"):
                sh = it.mapToScene(it.shape())
                if sh.intersects(area):
                    sc.removeItem(it)

    def mouseMoveEvent(self, e) -> None:
        sc = self.ascene()
        if sc is None:
            return super().mouseMoveEvent(e)
        sp = self.mapToScene(e.position().toPoint())
        self.cursor_moved.emit(sp)
        st = self._state
        if st == "pan":
            d = e.position() - self._pan_last
            self._pan_last = e.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(d.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(d.y()))
            return
        if st is None:
            self._update_hover(sp)
            return
        mods = e.modifiers()
        if st == "move":
            delta = sp - self._press_scene
            if mods & Qt.KeyboardModifier.ShiftModifier:
                if abs(delta.x()) > abs(delta.y()):
                    delta.setY(0)
                else:
                    delta.setX(0)
            bounds = QRectF()
            for uid, d in self._start_states.items():
                it = sc.item_by_uid(uid)
                if it:
                    it.setPos(d["x"] + delta.x(), d["y"] + delta.y())
                    bounds = bounds.united(it.scene_bounds())
            sc.guides = []
            if self.snap_enabled and not (mods & Qt.KeyboardModifier.ControlModifier):
                dx, dy, guides = sc.compute_snap(bounds, set(self._start_states), 7 / max(self.zoom(), 0.01))
                if dx or dy:
                    for uid in self._start_states:
                        it = sc.item_by_uid(uid)
                        if it:
                            it.moveBy(dx, dy)
                sc.guides = guides
            self.geometry_live.emit()
            self.viewport().update()
            return
        if st == "resize":
            uid, d = next(iter(self._start_states.items()))
            it = sc.item_by_uid(uid)
            if not it:
                return
            it.apply_state(d)
            lp = it.mapFromScene(sp)
            fx, fy = HANDLES[self._handle]
            w0, h0 = it.w, it.h
            new_w, new_h = w0, h0
            if fx == 1:
                new_w = lp.x()
            elif fx == 0:
                new_w = w0 - lp.x()
            if fy == 1:
                new_h = lp.y()
            elif fy == 0:
                new_h = h0 - lp.y()
            new_w, new_h = max(4.0, new_w), max(4.0, new_h)
            sx, sy = new_w / w0, new_h / h0
            keep = (mods & Qt.KeyboardModifier.ShiftModifier) or (self._handle in CORNER_HANDLES and it.aspect_locked_default())
            if keep and self._handle in CORNER_HANDLES:
                s = max(sx, sy)
                sx = sy = s
            if mods & Qt.KeyboardModifier.AltModifier:
                ax, ay = 0.5, 0.5
                sx = 1 + (sx - 1) * 2 if fx != 0.5 else 1
                sy = 1 + (sy - 1) * 2 if fy != 0.5 else 1
            else:
                ax = 1 - fx if fx != 0.5 else 0.5
                ay = 1 - fy if fy != 0.5 else 0.5
            it.on_resize(max(0.01, sx), max(0.01, sy), self._handle, ax, ay)
            self.geometry_live.emit()
            self.viewport().update()
            return
        if st == "multi_scale":
            r0 = self._multi_rect
            fx, fy = HANDLES[self._handle]
            from_center = bool(mods & Qt.KeyboardModifier.AltModifier)
            if from_center:
                anchor, bw, bh = r0.center(), r0.width() / 2, r0.height() / 2
            else:
                anchor = QPointF(r0.x() + (1 - fx) * r0.width(), r0.y() + (1 - fy) * r0.height())
                bw, bh = r0.width(), r0.height()
            s = max(abs(sp.x() - anchor.x()) / max(1.0, bw), abs(sp.y() - anchor.y()) / max(1.0, bh))
            s = max(0.02, s)
            items = []
            for uid, d in self._start_states.items():
                it = sc.item_by_uid(uid)
                if it:
                    it.apply_state(d)
                    items.append(it)
            scale_items_about(items, s, anchor)
            self.geometry_live.emit()
            self.viewport().update()
            return
        if st == "rotate":
            uid, d = next(iter(self._start_states.items()))
            it = sc.item_by_uid(uid)
            if not it:
                return
            c = it.mapToScene(QPointF(it.w / 2, it.h / 2))
            a0 = math.degrees(math.atan2(self._press_scene.y() - c.y(), self._press_scene.x() - c.x()))
            a1 = math.degrees(math.atan2(sp.y() - c.y(), sp.x() - c.x()))
            ang = d["rotation"] + (a1 - a0)
            if mods & Qt.KeyboardModifier.ShiftModifier:
                ang = round(ang / 15) * 15
            else:
                for snap in (0, 90, 180, 270, -90, -180, 360):
                    if abs(ang - snap) < 2:
                        ang = snap
            it.setRotation(ang % 360)
            self.geometry_live.emit()
            self.viewport().update()
            return
        if st == "rubber":
            self._rubber = QRectF(self._press_scene, sp).normalized()
            self.viewport().update()
            return
        if st == "create" and self._temp is not None:
            r = QRectF(self._press_scene, sp).normalized()
            if mods & Qt.KeyboardModifier.ShiftModifier:
                s = max(r.width(), r.height())
                r = QRectF(self._press_scene.x() if sp.x() >= self._press_scene.x() else self._press_scene.x() - s,
                           self._press_scene.y() if sp.y() >= self._press_scene.y() else self._press_scene.y() - s, s, s)
            self._temp.set_geometry(r.x(), r.y(), max(1, r.width()), max(1, r.height()))
            self.viewport().update()
            return
        if st == "pen":
            self._pen_points.append(sp)
            pts = [[p.x(), p.y()] for p in self._pen_points]
            pp = self.pen_props
            if pp["kind"] == "arrow":
                path = arrow_outline(prepare_points(pts, "arrow", pp["width"]), pp["width"],
                                     pp.get("head_size", 100), pp.get("heads", "end"))
            else:
                path = smooth_path(pts)
            self._temp.setPath(path)
            return
        if st == "erase":
            self._erase_at(sp)
            return
        if st == "crop_pan" and self.crop_item is not None:
            a = self.crop_item.mapFromScene(self._last_crop)
            b = self.crop_item.mapFromScene(sp)
            self.crop_item.pan_content(b.x() - a.x(), b.y() - a.y())
            self._last_crop = sp
            self.viewport().update()
            return

    def _update_hover(self, sp: QPointF) -> None:
        if self.tool != "select" or self._space:
            return
        corner = self.multi_handle_at(sp)
        if corner is not None:
            self.viewport().setCursor(_HANDLE_CURSORS[corner])
            return
        it, handle = self.handle_at(sp)
        if handle == "rot":
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        elif handle:
            self.viewport().setCursor(_HANDLE_CURSORS[handle])
        elif self.item_at(sp) is not None:
            self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, e) -> None:
        sc = self.ascene()
        if sc is None:
            return super().mouseReleaseEvent(e)
        st = self._state
        self._state = None
        sp = self.mapToScene(e.position().toPoint())
        if st == "pan":
            self.set_tool(self.tool) if not self._space else self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if st in ("move", "resize", "rotate", "multi_scale"):
            sc.guides = []
            label = {"move": "Przesuń", "resize": "Zmień rozmiar", "rotate": "Obróć", "multi_scale": "Skaluj"}[st]
            if sc.commit(label):
                self.committed.emit()
            elif st == "move" and self._solo and (e.position() - self._press_view).manhattanLength() < 4:
                sc.clearSelection()
                for g in self._solo:
                    g.setSelected(True)
            self._solo = []
            self.viewport().update()
            return
        if st == "rubber":
            r = self._rubber or QRectF()
            self._rubber = None
            if r.width() > 2 or r.height() > 2:
                for it in sc.design_items():
                    if it.isVisible() and not it.props.get("locked") and r.intersects(it.scene_bounds()):
                        if isinstance(it, SectionItem) and not sc.show_sections:
                            continue
                        it.setSelected(True)
            self.viewport().update()
            return
        if st == "create" and self._temp is not None:
            item = self._temp
            self._temp = None
            if item.w < 6 and item.h < 6:
                w, h = (300, 200) if isinstance(item, SectionItem) else (220, 220)
                if isinstance(item, ShapeItem) and item.props["kind"] in ("line", "arrow", "double_arrow"):
                    w, h = 320, 80 if item.props["kind"] != "line" else 30
                item.set_geometry(self._press_scene.x() - w / 2, self._press_scene.y() - h / 2, w, h)
            sc.clearSelection()
            item.setSelected(True)
            sc.commit("Dodaj sekcję" if isinstance(item, SectionItem) else "Dodaj kształt")
            self.committed.emit()
            self.set_tool("select")
            return
        if st == "pen":
            if self._temp is not None:
                sc.removeItem(self._temp)
                self._temp = None
            if self.pen_props["kind"] == "arrow" and self._pen_points and max(
                    QLineF(self._pen_points[0], p).length() for p in self._pen_points) < 4:
                self._pen_points = []                     # samo kliknięcie nie robi strzałki bez kierunku
            if len(self._pen_points) >= 1:
                pts =self._pen_points if len(self._pen_points) > 1 else [self._pen_points[0], self._pen_points[0] + QPointF(0.5, 0.5)]
                stroke = StrokeItem.from_scene_points(pts, dict(self.pen_props))
                sc.add(stroke, select=False)
                sc.commit("Rysowanie")
                self.committed.emit()
            self._pen_points = []
            return
        if st == "erase":
            sc.commit("Gumka")
            self.committed.emit()
            return
        if st == "crop_pan":
            sc.commit("Kadrowanie")
            self.committed.emit()

    def mouseDoubleClickEvent(self, e) -> None:
        sc = self.ascene()
        if sc is None or e.button() != Qt.MouseButton.LeftButton:
            return
        sp = self.mapToScene(e.position().toPoint())
        if self.crop_item is not None:
            self.exit_crop()
            return
        if self.tool != "select":
            return
        it = self.item_at(sp)
        if isinstance(it, TextItem):
            self.request_text_edit.emit(it)
        elif isinstance(it, ImageItem):
            sc.clearSelection()
            it.setSelected(True)
            self.enter_crop(it)
        elif isinstance(it, SectionItem) and it.props["placeholder"]:
            self.request_fill_placeholder.emit(it)

    # ------------------------------------------------------------ keyboard
    def keyPressEvent(self, e) -> None:
        sc = self.ascene()
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat():
            self._space = True
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if sc and e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 10 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            dx = {Qt.Key.Key_Left: -step, Qt.Key.Key_Right: step}.get(e.key(), 0)
            dy = {Qt.Key.Key_Up: -step, Qt.Key.Key_Down: step}.get(e.key(), 0)
            for it in sc.selected():
                if not it.props.get("locked"):
                    it.moveBy(dx, dy)
            self.geometry_live.emit()
            return
        if e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.crop_item is not None:
                self.exit_crop()
                return
            if e.key() == Qt.Key.Key_Escape and sc:
                if self.tool != "select":
                    self.set_tool("select")
                else:
                    sc.clearSelection()
                return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e) -> None:
        sc = self.ascene()
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat():
            self._space = False
            self.set_tool(self.tool) if self.tool != "crop" else None
            return
        if sc and e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down) and not e.isAutoRepeat():
            if sc.commit("Przesuń"):
                self.committed.emit()
            return
        super().keyReleaseEvent(e)

    # ------------------------------------------------------------ drag & drop
    def dragEnterEvent(self, e) -> None:
        md = e.mimeData()
        if md.hasUrls() or md.hasFormat(ASSET_MIME):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e) -> None:
        self.dragEnterEvent(e)

    def dropEvent(self, e) -> None:
        md = e.mimeData()
        sp = self.mapToScene(e.position().toPoint())
        if md.hasFormat(ASSET_MIME):
            ids = bytes(md.data(ASSET_MIME)).decode().split(",")
            self.assets_dropped.emit([int(i) for i in ids if i.strip().isdigit()], sp)
            e.acceptProposedAction()
            return
        if md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            self.files_dropped.emit(paths, sp)
            e.acceptProposedAction()

    # ------------------------------------------------------------ overlay drawing
    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        sc = self.ascene()
        if not sc or sc.exporting:
            return
        z = max(self.zoom(), 0.01)
        accent = QColor(_theme.current_accent())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.crop_item is not None:
            it = self.crop_item
            painter.save()
            painter.setTransform(it.sceneTransform(), True)
            qimg, pad_ratio = it.processed()
            c = it.content_rect()
            pad = pad_ratio * c.width()
            painter.setOpacity(0.35)
            painter.drawImage(c.adjusted(-pad, -pad, pad, pad), qimg)
            painter.setOpacity(1.0)
            painter.setPen(QPen(QColor("#ffffff"), 1 / z, Qt.PenStyle.DashLine))
            painter.drawRect(c)
            painter.setPen(QPen(accent, 2 / z))
            painter.drawPath(it.mask_path())
            # siatka trójpodziału
            painter.setPen(QPen(QColor(255, 255, 255, 120), 1 / z))
            for k in (1, 2):
                painter.drawLine(QPointF(it.w * k / 3, 0), QPointF(it.w * k / 3, it.h))
                painter.drawLine(QPointF(0, it.h * k / 3), QPointF(it.w, it.h * k / 3))
            painter.restore()
            return
        sel = sc.selected()
        for it in sel:
            painter.save()
            painter.setTransform(it.sceneTransform(), True)
            painter.setPen(QPen(accent, 1.5 / z))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(it.local_rect())
            painter.restore()
        if len(sel) == 1 and not sel[0].props.get("locked"):
            it = sel[0]
            hp = self.handle_positions(it)
            s = 9 / z
            top = hp["t"]
            painter.setPen(QPen(accent, 1.2 / z))
            painter.drawLine(top, hp["rot"])
            for k, pt in hp.items():
                if isinstance(it, TextItem) and k in ("t", "b"):
                    continue
                if isinstance(it, ShapeItem) and it.props["kind"] == "line" and k in ("t", "b", "tl", "tr", "bl", "br"):
                    continue
                painter.setPen(QPen(accent, 1.4 / z))
                painter.setBrush(QColor("#ffffff"))
                if k == "rot":
                    painter.drawEllipse(pt, s * 0.65, s * 0.65)
                elif k in CORNER_HANDLES:
                    painter.drawRect(QRectF(pt.x() - s / 2, pt.y() - s / 2, s, s))
                else:
                    painter.drawRoundedRect(QRectF(pt.x() - s / 2, pt.y() - s / 2, s, s), s / 2, s / 2)
        elif len(sel) > 1:
            r = selection_bounds(sel)
            painter.setPen(QPen(accent, 1.2 / z, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(r)
            groups = {i.props.get("group") for i in sel}
            label = tr("Grupa") if len(groups) == 1 and None not in groups and "" not in groups else tr("Zaznaczono")
            f = painter.font()
            f.setPixelSize(max(1, int(12 / z)))
            painter.setFont(f)
            painter.setPen(QPen(accent, 1 / z))
            painter.drawText(QPointF(r.x(), r.y() - 6 / z), f"{label}: {len(sel)}")
            if self.multi_selection_rect() is not None:
                s = 9 / z
                painter.setPen(QPen(accent, 1.4 / z))
                painter.setBrush(QColor("#ffffff"))
                for k in CORNER_HANDLES:
                    fx, fy = HANDLES[k]
                    pt = QPointF(r.x() + fx * r.width(), r.y() + fy * r.height())
                    painter.drawRect(QRectF(pt.x() - s / 2, pt.y() - s / 2, s, s))
        elif len(sel) == 1 and sel[0].props.get("locked"):
            it = sel[0]
            c = it.mapToScene(QPointF(it.w, 0))
            painter.setPen(QPen(QColor("#ffb020"), 1.5 / z))
            painter.drawText(c + QPointF(4 / z, -4 / z), "🔒")
        if self._rubber is not None:
            painter.setPen(QPen(accent, 1 / z, Qt.PenStyle.DashLine))
            fill = QColor(accent)
            fill.setAlpha(40)
            painter.setBrush(fill)
            painter.drawRect(self._rubber)

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        sc = self.ascene()
        if sc:
            sc.drawBackground(painter, rect)
        else:
            painter.fillRect(rect, QColor(_theme.current().canvas_bg))

    def _theme_changed(self) -> None:
        self.setBackgroundBrush(QColor(_theme.current().canvas_bg))
        self.viewport().update()


class Ruler(QWidget):
    """Linijka pozioma lub pionowa sprzężona z widokiem."""

    def __init__(self, view: CanvasView, horizontal: bool, parent=None):
        super().__init__(parent)
        self.view = view
        self.horizontal = horizontal
        self.cursor_pos: QPointF | None = None
        if horizontal:
            self.setFixedHeight(20)
        else:
            self.setFixedWidth(20)
        view.horizontalScrollBar().valueChanged.connect(self.update)
        view.verticalScrollBar().valueChanged.connect(self.update)
        view.zoom_changed.connect(lambda _z: self.update())
        view.cursor_moved.connect(self._on_cursor)
        _theme.notifier.changed.connect(self.update)

    def _on_cursor(self, p: QPointF):
        self.cursor_pos = p
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        th = _theme.current()
        p.fillRect(self.rect(), QColor(th.canvas_ruler))
        p.setPen(QColor(th.canvas_ruler_text))
        z = max(self.view.zoom(), 0.01)
        step = 10
        for cand in (10, 25, 50, 100, 250, 500, 1000):
            if cand * z >= 60:
                step = cand
                break
        else:
            step = 1000
        f = p.font()
        f.setPixelSize(9)
        p.setFont(f)
        vp = self.view.viewport()
        offset = vp.mapTo(self.parentWidget(), vp.rect().topLeft()) - self.pos()
        if self.horizontal:
            x0 = self.view.mapToScene(0, 0).x()
            x1 = self.view.mapToScene(vp.width(), 0).x()
            v = math.floor(x0 / step) * step
            while v <= x1:
                px = self.view.mapFromScene(QPointF(v, 0)).x() + offset.x()
                p.drawLine(int(px), 10, int(px), 20)
                p.drawText(int(px) + 3, 10, str(int(v)))
                for k in range(1, 5):
                    sx = self.view.mapFromScene(QPointF(v + step * k / 5, 0)).x() + offset.x()
                    p.drawLine(int(sx), 16, int(sx), 20)
                v += step
            if self.cursor_pos is not None:
                p.setPen(QColor(_theme.current_accent()))
                cx = self.view.mapFromScene(self.cursor_pos).x() + offset.x()
                p.drawLine(int(cx), 0, int(cx), 20)
        else:
            y0 = self.view.mapToScene(0, 0).y()
            y1 = self.view.mapToScene(0, vp.height()).y()
            v = math.floor(y0 / step) * step
            while v <= y1:
                py = self.view.mapFromScene(QPointF(0, v)).y() + offset.y()
                p.drawLine(10, int(py), 20, int(py))
                p.save()
                p.translate(9, int(py) + 3)
                p.rotate(-90)
                p.drawText(-30, 0, str(int(v)).rjust(1))
                p.restore()
                for k in range(1, 5):
                    sy = self.view.mapFromScene(QPointF(0, v + step * k / 5)).y() + offset.y()
                    p.drawLine(16, int(sy), 20, int(sy))
                v += step
            if self.cursor_pos is not None:
                p.setPen(QColor(_theme.current_accent()))
                cy = self.view.mapFromScene(self.cursor_pos).y() + offset.y()
                p.drawLine(0, int(cy), 20, int(cy))
        p.end()


class _RulerCorner(QWidget):
    """Róg między linijkami (kolor linijek z motywu)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(20, 20)
        _theme.notifier.changed.connect(self.update)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(_theme.current().canvas_ruler))
        p.end()


class CanvasArea(QWidget):
    """Widok + linijki."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout
        self.view = CanvasView(self)
        self.hruler = Ruler(self.view, True, self)
        self.vruler = Ruler(self.view, False, self)
        corner = _RulerCorner(self)
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(corner, 0, 0)
        lay.addWidget(self.hruler, 0, 1)
        lay.addWidget(self.vruler, 1, 0)
        lay.addWidget(self.view, 1, 1)

    def set_rulers_visible(self, v: bool) -> None:
        self.hruler.setVisible(v)
        self.vruler.setVisible(v)
        self.layout().itemAtPosition(0, 0).widget().setVisible(v)


__all__ = ["CanvasView", "CanvasArea", "ASSET_MIME", "TOOLS", "QPainterPath", "QCursor"]
