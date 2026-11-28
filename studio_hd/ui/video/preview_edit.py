"""Edycja klipów prosto na podglądzie (jak w Camtasii).

- klik – zaznacza najwyższy klip pod kursorem, przeciąganie przesuwa (przyciąganie do środka i krawędzi kadru,
  Ctrl – bez przyciągania),
- narożniki – skalowanie z zachowaniem proporcji (Shift – dowolnie), krawędzie – szerokość / wysokość,
- **Alt + uchwyt** – kadrowanie klipu wideo (obraz zostaje w miejscu, krawędź odsłania/zakrywa fragment),
- kółko nad ramką – obrót (Shift – co 15°),
- dwuklik na napisie – edycja tekstu w panelu Właściwości,
- **Zoom na fragment** (``start_zoom``): prostokąt o proporcjach klipu, przeciąganie i narożniki, „Gotowe”.
- **Pipeta** (``start_pick``, etap 21): kursor celownika i lupa z kolorem pod kursorem; klik – mediana 5×5,
  przeciągnięcie – mediana prostokąta (``ws.pick_color_at``); Esc / prawy przycisk – anuluj. Odtwarzanie stoi,
  klipów nie da się wtedy przesuwać.

Uchwyty pokazują klip w chwili głowicy (klatki kluczowe). Gdy właściwość ma klatki, przeciągnięcie tworzy albo
aktualizuje klatkę w głowicy (auto-klucz). Każde przeciągnięcie to jeden wpis w historii cofania
(``SequenceDocument.begin/preview/commit``).
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video.timeline import frame_ticks
from studio_hd.video.transform import (HANDLE_POS, clip_rect, clip_rot, contains, crop_edge, crop_of, hit_test,
                                       is_element, keep_rotated_anchor, normalized_crop, rect_center, resize_rect,
                                       source_size, to_local, visible_at)

HANDLE_PX = 9               # rozmiar uchwytu na ekranie
ROT_PX = 26                 # odległość uchwytu obrotu od górnej krawędzi
SNAP_PX = 8                 # zasięg przyciągania (piksele ekranu)
ACCENT = QColor("#7c5cff")
GUIDE = QColor("#ff4fd8")
LOUPE_N = 11                # lupa pipety: tyle pikseli kadru w boku …
LOUPE_CELL = 7              # … po tyle pikseli ekranu
PICK_DRAG_PX = 4            # dalej niż tyle – przeciągnięcie zaznacza prostokąt próbki
_CURSORS = {"tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor,
            "tr": Qt.CursorShape.SizeBDiagCursor, "bl": Qt.CursorShape.SizeBDiagCursor,
            "l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
            "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor}


class PreviewEditor(QObject):
    """Uchwyty i przeciąganie klipów na ``PreviewWidget``. ``ws`` – obszar roboczy (dokument, czas, zaznaczenie)."""

    text_edit_requested = Signal(str)        # uid klipu napisu (dwuklik)
    pick_changed = Signal(bool)              # tryb pipety włączony / wyłączony

    def __init__(self, preview, ws):
        super().__init__(preview)
        self.preview, self.ws = preview, ws
        self._drag: dict | None = None
        self.guides: list[tuple[str, float]] = []        # ("x"|"y", położenie w kadrze) – linie przyciągania
        self.zoom: dict | None = None                    # tryb „Zoom na fragment”: uid, prostokąt, przeciąganie
        # tryb pipety: on_pick, on_end, uid (kolor klucza – próbka samego klipu) albo None (widoczna klatka),
        # start / cur (pozycje na widżecie), img + img_t (klatka do próbki – liczona raz na chwilę głowicy)
        self.pick: dict | None = None
        self.zoom_bar = QWidget(preview)
        zl = QHBoxLayout(self.zoom_bar)
        zl.setContentsMargins(6, 6, 6, 6)
        self.zoom_ok = QPushButton(icon("check"), tr("Gotowe"))
        self.zoom_cancel = QPushButton(icon("close"), tr("Anuluj"))
        set_tip(self.zoom_ok, "Zatwierdź zoom")
        set_tip(self.zoom_cancel, "Anuluj zoom")
        self.zoom_ok.clicked.connect(self.finish_zoom)
        self.zoom_cancel.clicked.connect(self.cancel_zoom)
        zl.addWidget(self.zoom_ok)
        zl.addWidget(self.zoom_cancel)
        self.zoom_bar.hide()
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

    def _geom(self, c):
        """Prostokąt i obrót klipu w chwili głowicy."""
        t = self.ws._t()
        return clip_rect(self.seq, c, self.ws.doc.pool, t), clip_rot(c, t)

    def handle_at(self, c, pos: QPointF) -> str | None:
        r, rot = self._geom(c)
        pts = self._corners(r, rot)
        for name in ("rot", "tl", "tr", "br", "bl", "t", "r", "b", "l"):
            p = pts[name]
            if abs(p.x() - pos.x()) <= HANDLE_PX and abs(p.y() - pos.y()) <= HANDLE_PX:
                return name
        return None

    # ------------------------------------------------------------------ zdarzenia
    def eventFilter(self, obj, e):
        t = e.type()
        if self.pick is not None:
            return self._pick_event(e)
        if self.zoom is not None:
            return self._zoom_event(e)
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
            elif contains(*self._geom(c), *self.to_seq(pos)):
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
        r, rot = self._geom(c)
        self._drag = {"uid": c.uid, "mode": mode, "start": self.to_seq(pos), "rect": r, "rot": rot,
                      "crop": crop_of(c, ws._t()), "src": source_size(c, ws.doc.pool), "moved": False,
                      "t_rel": max(0, min(ws._t() - c.start, c.duration - 1))}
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
        uid, t_rel = d["uid"], d["t_rel"]
        tol = int(frame_ticks(self.seq.fps)) // 2

        def apply():
            _t, c = edit.find_clip(self.seq, uid)
            if c is not None:
                for k, v in props.items():               # auto-klucz, gdy właściwość ma klatki
                    KF.apply_value(c, k, v, t_rel, tol)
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
            elif contains(*self._geom(c), *self.to_seq(pos)):
                cur = Qt.CursorShape.SizeAllCursor
        self.preview.setCursor(cur)

    # ------------------------------------------------------------------ rysowanie
    def paint(self, p: QPainter) -> None:
        if self.pick is not None:
            self._paint_pick(p)
            return
        if self.zoom is not None:
            self._paint_zoom(p)
            return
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
        r, rot = self._geom(c)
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

    # ------------------------------------------------------------------ zoom na fragment
    def start_zoom(self, uid: str) -> None:
        """Pokazuje prostokąt zoomu (połowa klipu, na środku) i przyciski „Gotowe” / „Anuluj”."""
        _t, c = edit.find_clip(self.seq, uid)
        if c is None:
            return
        r, _rot = self._geom(c)
        w, h = r[2] / 2, r[3] / 2
        self.zoom = {"uid": uid, "clip": r, "rect": [r[0] + w / 2, r[1] + h / 2, w, h], "drag": None}
        self.zoom_bar.adjustSize()
        self.zoom_bar.move(max(0, self.preview.width() - self.zoom_bar.width() - 8), 8)
        self.zoom_bar.show()
        self.zoom_bar.raise_()
        self.preview.setFocus()
        self.preview.update()

    def region(self) -> list[float] | None:
        """Prostokąt zoomu jako ułamki widocznego obrazu klipu [x, y, w, h]."""
        if self.zoom is None:
            return None
        cx, cy, cw, ch = self.zoom["clip"]
        x, y, w, h = self.zoom["rect"]
        return [(x - cx) / cw, (y - cy) / ch, w / cw, h / ch]

    def finish_zoom(self) -> None:
        if self.zoom is None:
            return
        uid, reg = self.zoom["uid"], self.region()
        self._end_zoom()
        self.ws.apply_zoom(uid, reg)

    def cancel_zoom(self) -> None:
        self._end_zoom()

    def _end_zoom(self) -> None:
        self.zoom = None
        self.zoom_bar.hide()
        self.preview.unsetCursor()
        self.preview.update()

    def _zoom_hit(self, pos: QPointF) -> str | None:
        x, y, w, h = self.zoom["rect"]
        for name in ("tl", "tr", "br", "bl"):
            u, v = HANDLE_POS[name]
            q = self.to_widget(x + u * w, y + v * h)
            if abs(q.x() - pos.x()) <= HANDLE_PX and abs(q.y() - pos.y()) <= HANDLE_PX:
                return name
        sx, sy = self.to_seq(pos)
        return "move" if x <= sx <= x + w and y <= sy <= y + h else None

    def _zoom_event(self, e) -> bool:
        t = e.type()
        z = self.zoom
        if t == QEvent.Type.KeyPress:
            if e.key() == Qt.Key.Key_Escape:
                self.cancel_zoom()
                return True
            if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.finish_zoom()
                return True
            return False
        if t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            hit = self._zoom_hit(e.position())
            if hit:
                z["drag"] = (hit, self.to_seq(e.position()), list(z["rect"]))
            return True
        if t == QEvent.Type.MouseMove:
            if z["drag"] is None:
                hit = self._zoom_hit(e.position())
                self.preview.setCursor(_CURSORS.get(hit, Qt.CursorShape.SizeAllCursor if hit else
                                                    Qt.CursorShape.ArrowCursor))
                return False
            mode, (x0, y0), r0 = z["drag"]
            x, y = self.to_seq(e.position())
            z["rect"] = self._zoom_rect(mode, r0, x - x0, y - y0, x, y)
            self.preview.update()
            return True
        if t == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton:
            z["drag"] = None
            return True
        if t == QEvent.Type.MouseButtonDblClick:
            self.finish_zoom()
            return True
        return False

    def _zoom_rect(self, mode: str, r0, dx: float, dy: float, x: float, y: float) -> list[float]:
        """Nowy prostokąt zoomu w granicach klipu, z proporcjami klipu (powiększenie co najwyżej 8×)."""
        cx, cy, cw, ch = self.zoom["clip"]
        if mode == "move":
            nx = min(max(cx, r0[0] + dx), cx + cw - r0[2])
            ny = min(max(cy, r0[1] + dy), cy + ch - r0[3])
            return [nx, ny, r0[2], r0[3]]
        u, v = HANDLE_POS[mode]
        ax, ay = r0[0] + (1 - u) * r0[2], r0[1] + (1 - v) * r0[3]          # przeciwległy narożnik zostaje
        w = max(abs(x - ax), abs(y - ay) * cw / ch, cw / 8)
        w = min(w, (cx + cw - ax) if u else (ax - cx), cw)
        h = w * ch / cw
        if v:
            h = min(h, cy + ch - ay)
        else:
            h = min(h, ay - cy)
        w = h * cw / ch
        nx = ax if u else ax - w
        ny = ay if v else ay - h
        return [nx, ny, w, h]

    def _paint_zoom(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        x, y, w, h = self.zoom["rect"]
        tl, br = self.to_widget(x, y), self.to_widget(x + w, y + h)
        inner = QRectF(tl, br)
        fr = self.preview.frame_rect()
        shade = QColor(0, 0, 0, 120)
        p.fillRect(QRectF(fr.left(), fr.top(), fr.width(), inner.top() - fr.top()), shade)
        p.fillRect(QRectF(fr.left(), inner.bottom(), fr.width(), fr.bottom() - inner.bottom()), shade)
        p.fillRect(QRectF(fr.left(), inner.top(), inner.left() - fr.left(), inner.height()), shade)
        p.fillRect(QRectF(inner.right(), inner.top(), fr.right() - inner.right(), inner.height()), shade)
        p.setPen(QPen(GUIDE, 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(inner)
        p.setBrush(QColor("white"))
        p.setPen(QPen(GUIDE, 1))
        for q in (inner.topLeft(), inner.topRight(), inner.bottomRight(), inner.bottomLeft()):
            p.drawRect(QRectF(q.x() - HANDLE_PX / 2, q.y() - HANDLE_PX / 2, HANDLE_PX, HANDLE_PX))
        cw = self.zoom["clip"][2]
        p.setPen(QColor("white"))
        p.drawText(inner.adjusted(6, 4, -6, -4), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                   f"{cw / max(1.0, w):.1f}×".replace(".", ","))

    # ------------------------------------------------------------------ pipeta (etap 21)
    def start_pick(self, on_pick, uid: str | None = None, on_end=None) -> None:
        """Tryb pipety: ``on_pick(hex)`` po udanej próbce, ``on_end()`` przy każdym końcu trybu (także anulowaniu).
        ``uid`` – próbka samego klipu bez kluczowania (kolor klucza); ``None`` – widoczna klatka."""
        self.cancel_pick()
        if self.zoom is not None:
            self.cancel_zoom()
        if self._drag is not None:
            self.ws.doc.cancel()
            self._drag = None
            self.guides = []
        self.pick = {"on_pick": on_pick, "on_end": on_end, "uid": uid, "start": None, "cur": None,
                     "img": None, "img_t": None, "doc": self.ws.doc}
        if self.ws.doc is not None:
            self.ws.doc.changed.connect(self._pick_dirty)
        self.preview.setCursor(Qt.CursorShape.CrossCursor)
        self.preview.setFocus()
        self.preview.update()
        self.pick_changed.emit(True)

    def cancel_pick(self) -> None:
        if self.pick is not None:
            self._end_pick()

    @property
    def picking(self) -> bool:
        return self.pick is not None

    def _end_pick(self) -> None:
        p, self.pick = self.pick, None
        doc = p.get("doc")
        if doc is not None:
            try:
                doc.changed.disconnect(self._pick_dirty)
            except (RuntimeError, TypeError):
                pass
        self.preview.unsetCursor()
        self.preview.update()
        self.pick_changed.emit(False)
        if p.get("on_end") is not None:
            p["on_end"]()

    def _pick_dirty(self) -> None:
        if self.pick is not None:
            self.pick["img"] = self.pick["img_t"] = None

    def pick_image(self):
        """Klatka próbki w chwili głowicy (liczona raz; po zmianie głowicy albo dokumentu – od nowa)."""
        p = self.pick
        if p is None:
            return None
        t = self.ws._t()
        if p["img"] is None or p["img_t"] != t:
            p["img"], p["img_t"] = self.ws.pick_frame(p["uid"], t), t
        return p["img"]

    def _pick_event(self, e) -> bool:
        t = e.type()
        p = self.pick
        if t == QEvent.Type.ShortcutOverride and e.key() == Qt.Key.Key_Escape:
            e.accept()                               # Esc trafia do podglądu, nie do skrótów okna
            return True
        if t == QEvent.Type.KeyPress:
            if e.key() == Qt.Key.Key_Escape:
                self.cancel_pick()
                self.ws.status.emit(tr("Pipeta anulowana."))
                return True
            return False
        if t == QEvent.Type.MouseButtonPress:
            if e.button() == Qt.MouseButton.RightButton:
                self.cancel_pick()
                self.ws.status.emit(tr("Pipeta anulowana."))
            elif e.button() == Qt.MouseButton.LeftButton:
                p["start"] = p["cur"] = e.position()
                self.preview.update()
            return True
        if t == QEvent.Type.MouseMove:
            p["cur"] = e.position()
            self.preview.update()
            return True
        if t == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton:
            start, p["start"] = p["start"], None
            if start is None:
                return True
            end = e.position()
            rect = None
            if abs(end.x() - start.x()) + abs(end.y() - start.y()) > PICK_DRAG_PX:
                (x0, y0), (x1, y1) = self.to_seq(start), self.to_seq(end)
                rect = (x0, y0, x1, y1)
            x, y = self.to_seq(end)
            self.ws.pick_color_at(x, y, rect)
            self.preview.update()
            return True
        if t in (QEvent.Type.MouseButtonDblClick, QEvent.Type.Wheel):
            return True
        if t == QEvent.Type.Leave:
            p["cur"] = None
            self.preview.update()
        return False

    def _pick_rect(self) -> QRectF | None:
        p = self.pick
        if p is None or p["start"] is None or p["cur"] is None:
            return None
        a, b = p["start"], p["cur"]
        if abs(a.x() - b.x()) + abs(a.y() - b.y()) <= PICK_DRAG_PX:
            return None
        return QRectF(a, b).normalized()

    def _paint_pick(self, p: QPainter) -> None:
        """Prostokąt przeciągnięcia i lupa: powiększone piksele pod kursorem, ramka obszaru 5×5, kolor próbki."""
        from studio_hd.video import sample as SMP
        pk = self.pick
        r = self._pick_rect()
        if r is not None:
            p.setPen(QPen(QColor(0, 0, 0, 160), 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            p.setPen(QPen(QColor("white"), 1, Qt.PenStyle.DashLine))
            p.drawRect(r)
        cur = pk["cur"]
        if cur is None or not self.preview.frame_rect().contains(cur) or self.seq is None:
            return
        img = self.pick_image()
        if img is None or img.isNull():
            return
        x, y = self.to_seq(cur)
        ix, iy = int(math.floor(x)), int(math.floor(y))
        half, side = LOUPE_N // 2, LOUPE_N * LOUPE_CELL
        box = QRectF(cur.x() + 22, cur.y() + 22, side + 8, side + 32)
        if box.right() > self.preview.width():
            box.moveRight(cur.x() - 22)
        if box.bottom() > self.preview.height():
            box.moveBottom(cur.y() - 22)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.setPen(QPen(QColor(0, 0, 0, 200), 1))
        p.setBrush(QColor(20, 20, 24, 235))
        p.drawRect(box)
        grid = QRectF(box.x() + 4, box.y() + 4, side, side)
        p.fillRect(grid, QColor(0, 0, 0))
        p.drawImage(grid, img, QRectF(ix - half, iy - half, LOUPE_N, LOUPE_N))     # bez wygładzania = piksele
        mid = QRectF(grid.x() + half * LOUPE_CELL, grid.y() + half * LOUPE_CELL, LOUPE_CELL, LOUPE_CELL)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("white"), 1))
        p.drawRect(mid.adjusted(-2 * LOUPE_CELL, -2 * LOUPE_CELL, 2 * LOUPE_CELL, 2 * LOUPE_CELL))   # obszar 5×5
        p.setPen(QPen(QColor(0, 0, 0), 1))
        p.drawRect(mid)
        if pk["uid"] is not None:
            on = SMP.on_clip(self.seq, self.ws.doc.pool, pk["uid"], self.ws._t(), x, y)
            col = SMP.median_color(img, SMP.area(x, y)) if on else None
        else:
            col = SMP.median_color(img, SMP.area(x, y), min_alpha=0)
        sw = QRectF(grid.x(), grid.bottom() + 6, 18, 18)
        if col is not None:
            p.fillRect(sw, QColor(col))
        p.setPen(QPen(QColor("white"), 1))
        p.drawRect(sw)
        f = QFont(p.font())
        f.setPixelSize(12)
        p.setFont(f)
        p.drawText(QRectF(sw.right() + 6, sw.y(), side - 24, sw.height()),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   col.upper() if col is not None else tr("poza klipem"))
