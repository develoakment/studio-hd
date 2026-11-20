"""Edycja klipów prosto na podglądzie (jak w Camtasii).

- klik – zaznacza najwyższy klip pod kursorem, przeciąganie przesuwa (przyciąganie do środka i krawędzi kadru,
  Ctrl – bez przyciągania),
- narożniki – skalowanie z zachowaniem proporcji (Shift – dowolnie), krawędzie – szerokość / wysokość,
- **Alt + uchwyt** – kadrowanie klipu wideo (obraz zostaje w miejscu, krawędź odsłania/zakrywa fragment),
- kółko nad ramką – obrót (Shift – co 15°),
- dwuklik na napisie – edycja tekstu w panelu Właściwości.

Każde przeciągnięcie to jeden wpis w historii cofania (``SequenceDocument.begin/preview/commit``).
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from studio_hd.i18n import tr
from studio_hd.video import edit
from studio_hd.video.transform import (HANDLE_POS, clip_rect, contains, crop_edge, crop_of, hit_test, is_element,
                                       keep_rotated_anchor, normalized_crop, rect_center, resize_rect, source_size,
                                       to_local, visible_at, vprop)

HANDLE_PX = 9               # rozmiar uchwytu na ekranie
ROT_PX = 26                 # odległość uchwytu obrotu od górnej krawędzi
SNAP_PX = 8                 # zasięg przyciągania (piksele ekranu)
ACCENT = QColor("#7c5cff")
GUIDE = QColor("#ff4fd8")
_CURSORS = {"tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor,
            "tr": Qt.CursorShape.SizeBDiagCursor, "bl": Qt.CursorShape.SizeBDiagCursor,
            "l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
            "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor}


class PreviewEditor(QObject):
    """Uchwyty i przeciąganie klipów na ``PreviewWidget``. ``ws`` – obszar roboczy (dokument, czas, zaznaczenie)."""

    text_edit_requested = Signal(str)        # uid klipu napisu (dwuklik)

    def __init__(self, preview, ws):
        super().__init__(preview)
        self.preview, self.ws = preview, ws
        self._drag: dict | None = None
        self.guides: list[tuple[str, float]] = []        # ("x"|"y", położenie w kadrze) – linie przyciągania
        preview.setMouseTracking(True)
        preview.installEventFilter(self)
        preview.overlay = self.paint

    # ------------------------------------------------------------------ geometria
    @property
    def seq(self):
        return self.ws.seq

    def _k(self) -> float:
        return self.preview.frame_rect().width() / max(1, self.seq.width)

    def to_seq(self, pos: QPointF) -> tuple[float, float]:
        fr, k = self.preview.frame_rect(), self._k()
        return (pos.x() - fr.x()) / k, (pos.y() - fr.y()) / k

    def to_widget(self, x: float, y: float) -> QPointF:
        fr, k = self.preview.frame_rect(), self._k()
        return QPointF(fr.x() + x * k, fr.y() + y * k)

    def selected_clip(self):
        """Jedyny zaznaczony klip obrazu widoczny w bieżącej chwili."""
        if self.ws.doc is None or self.seq is None:
            return None
        sel = self.ws.timeline.selection
        vis = [c for _t, c in visible_at(self.seq, self.ws._t()) if c.uid in sel]
        return vis[0] if len(vis) == 1 else None

    def _corners(self, r, rot) -> dict[str, QPointF]:
        cx, cy = rect_center(r)
        a = math.radians(rot)
        out = {}
        for name, (u, v) in list(HANDLE_POS.items()) + [("rot", (0.5, None))]:
            px = r[0] + u * r[2] - cx
            py = (r[1] - ROT_PX / self._k() if v is None else r[1] + v * r[3]) - cy
            out[name] = self.to_widget(cx + px * math.cos(a) - py * math.sin(a), cy + px * math.sin(a) + py * math.cos(a))
        return out

    def handle_at(self, c, pos: QPointF) -> str | None:
        r, rot = clip_rect(self.seq, c, self.ws.doc.pool), float(vprop(c, "rot"))
        pts = self._corners(r, rot)
        for name in ("rot", "tl", "tr", "br", "bl", "t", "r", "b", "l"):
            p = pts[name]
            if abs(p.x() - pos.x()) <= HANDLE_PX and abs(p.y() - pos.y()) <= HANDLE_PX:
                return name
        return None

    # ------------------------------------------------------------------ zdarzenia
    def eventFilter(self, obj, e):
        t = e.type()
        if t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            return self._press(e)
        if t == QEvent.Type.MouseMove:
            if self._drag is not None:
                self._move(e)
                return True
            self._hover(e.position())
            return False
        if t == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton and self._drag:
            self._release()
            return True
        if t == QEvent.Type.MouseButtonDblClick and self.ws.doc is not None:
            x, y = self.to_seq(e.position())
            c = hit_test(self.seq, self.ws.doc.pool, self.ws._t(), x, y)
            if c is not None and is_element(c):
                self.ws.timeline.select([c.uid])
                self.text_edit_requested.emit(c.uid)
                return True
        if t == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape and self._drag:
            self.ws.doc.cancel()
            self._drag = None
            self.guides = []
            self.preview.update()
            return True
        return False

    def _press(self, e) -> bool:
        ws = self.ws
        if ws.doc is None or self.seq is None:
            return False
        if ws.player is not None and ws.player.playing:
            ws.player.pause()
        pos = e.position()
        mods = e.modifiers()
        c = self.selected_clip()
        mode = None
        if c is not None:
            h = self.handle_at(c, pos)
            if h == "rot":
                mode = "rotate"
            elif h:
                mode = ("crop" if mods & Qt.KeyboardModifier.AltModifier and not is_element(c) else "resize", h)
            elif contains(clip_rect(self.seq, c, ws.doc.pool), float(vprop(c, "rot")), *self.to_seq(pos)):
                mode = "move"
        if mode is None:
            x, y = self.to_seq(pos)
            hit = hit_test(self.seq, ws.doc.pool, ws._t(), x, y)
            if hit is None:
                ws.timeline.clear_selection()
                self.preview.update()
                return True
            tr_, _c = edit.find_clip(self.seq, hit.uid)
            if tr_ is not None and tr_.locked:
                return True
            ws.timeline.select([hit.uid])
            c, mode = hit, "move"
        tr_, _c = edit.find_clip(self.seq, c.uid)
        if tr_ is not None and tr_.locked:
            ws.status.emit(tr("Ścieżka jest zablokowana."))
            return True
        self._drag = {"uid": c.uid, "mode": mode, "start": self.to_seq(pos),
                      "rect": clip_rect(self.seq, c, ws.doc.pool), "rot": float(vprop(c, "rot")),
                      "crop": crop_of(c), "src": source_size(c, ws.doc.pool), "moved": False}
        ws.doc.begin()
        return True

    def _move(self, e) -> None:
        d = self._drag
        x, y = self.to_seq(e.position())
        mods = e.modifiers()
        d["moved"] = True
        mode = d["mode"]
        r0, rot = d["rect"], d["rot"]
        props: dict = {}
        self.guides = []
        if mode == "move":
            dx, dy = x - d["start"][0], y - d["start"][1]
            r = [r0[0] + dx, r0[1] + dy, r0[2], r0[3]]
            if not mods & Qt.KeyboardModifier.ControlModifier:
                r = self._snap(r)
            props["rect"] = r
        elif mode == "rotate":
            cx, cy = rect_center(r0)
            ang = math.degrees(math.atan2(y - cy, x - cx)) + 90
            if mods & Qt.KeyboardModifier.ShiftModifier:
                ang = round(ang / 15) * 15
            ang = (ang + 180) % 360 - 180
            props["rot"] = round(ang, 2)
        else:
            kind, h = mode
            lx, ly = to_local(r0, rot, x, y)
            if kind == "resize":
                keep = not (mods & Qt.KeyboardModifier.ShiftModifier)
                new = resize_rect(r0, h, lx, ly, keep_aspect=keep)
                props["rect"] = keep_rotated_anchor(r0, new, rot, h)
            else:
                sw, sh = d["src"]
                new, crop = crop_edge(r0, d["crop"], h, lx, ly, sw, sh)
                props["rect"] = keep_rotated_anchor(r0, new, rot, h)
                props["crop"] = normalized_crop(crop)
        uid = d["uid"]

        def apply():
            _t, c = edit.find_clip(self.seq, uid)
            if c is not None:
                c.props.update(props)
        self.ws.doc.preview(apply)
        self.preview.update()

    def _snap(self, r) -> list[float]:
        W, H = self.seq.width, self.seq.height
        tol = SNAP_PX / self._k()
        out = list(r)
        for axis, pos_i, size_i, limit in (("x", 0, 2, W), ("y", 1, 3, H)):
            best = None
            for edge in (0.0, 0.5, 1.0):                       # krawędź / środek klipu
                v = r[pos_i] + r[size_i] * edge
                for target in (0.0, limit / 2, float(limit)):
                    dist = abs(v - target)
                    if dist <= tol and (best is None or dist < best[0]):
                        best = (dist, target - v, target)
            if best is not None:
                out[pos_i] = r[pos_i] + best[1]
                self.guides.append((axis, best[2]))
        return out

    def _release(self) -> None:
        d, self._drag = self._drag, None
        self.guides = []
        if not d["moved"]:
            self.ws.doc.cancel()
        else:
            names = {"move": "Przesuń klip", "rotate": "Obróć klip"}
            text = names.get(d["mode"]) if isinstance(d["mode"], str) else (
                "Kadruj klip" if d["mode"][0] == "crop" else "Zmień rozmiar klipu")
            self.ws.doc.commit(tr(text))
        self.preview.update()

    def _hover(self, pos: QPointF) -> None:
        cur = Qt.CursorShape.ArrowCursor
        c = self.selected_clip()
        if c is not None:
            h = self.handle_at(c, pos)
            if h == "rot":
                cur = Qt.CursorShape.CrossCursor
            elif h:
                cur = _CURSORS[h]
            elif contains(clip_rect(self.seq, c, self.ws.doc.pool), float(vprop(c, "rot")), *self.to_seq(pos)):
                cur = Qt.CursorShape.SizeAllCursor
        self.preview.setCursor(cur)

    # ------------------------------------------------------------------ rysowanie
    def paint(self, p: QPainter) -> None:
        if self.ws.player is not None and self.ws.player.playing:
            return
        c = self.selected_clip()
        fr = self.preview.frame_rect()
        if self.guides:
            p.setPen(QPen(GUIDE, 1, Qt.PenStyle.DashLine))
            for axis, v in self.guides:
                if axis == "x":
                    q = self.to_widget(v, 0)
                    p.drawLine(QPointF(q.x(), fr.top()), QPointF(q.x(), fr.bottom()))
                else:
                    q = self.to_widget(0, v)
                    p.drawLine(QPointF(fr.left(), q.y()), QPointF(fr.right(), q.y()))
        if c is None:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r, rot = clip_rect(self.seq, c, self.ws.doc.pool), float(vprop(c, "rot"))
        pts = self._corners(r, rot)
        p.setPen(QPen(ACCENT, 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygonF([pts["tl"], pts["tr"], pts["br"], pts["bl"]]))
        p.drawLine(pts["t"], pts["rot"])
        p.setBrush(QColor("white"))
        for name in ("tl", "t", "tr", "r", "br", "b", "bl", "l"):
            q = pts[name]
            p.drawRect(QRectF(q.x() - HANDLE_PX / 2, q.y() - HANDLE_PX / 2, HANDLE_PX, HANDLE_PX))
        p.setBrush(ACCENT)
        p.drawEllipse(pts["rot"], HANDLE_PX / 2 + 1, HANDLE_PX / 2 + 1)
