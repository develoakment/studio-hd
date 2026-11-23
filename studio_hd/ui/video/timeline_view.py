"""Oś czasu trybu Wideo: linijka, nagłówki ścieżek, klipy z miniaturami i falą, głowica, znaczniki.

Rysowana w całości przez QPainter (setki klipów bez obiektów sceny). Układ od góry: nakładki,
ścieżki wideo (najwyższa na górze – jest też najwyżej w obrazie), odstęp, ścieżki audio.
Przeciąganie klipów i krawędzi liczy operację od stanu sprzed chwytu (``SequenceDocument.preview``),
a puszczenie przycisku zapisuje jeden wpis w historii cofania.

Etap 5: na klipie romby klatek kluczowych (przeciąganie w czasie, Delete usuwa, prawy przycisk – krzywa),
trójkąty animacji wejścia/wyjścia, etykieta prędkości („0,5×”) i miniatury/fala zgodne z prędkością klipu.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QGridLayout, QMenu, QScrollBar, QToolTip, QWidget

from studio_hd.canvas.view import ASSET_MIME
from studio_hd.i18n import tr
from studio_hd.ui.icons import pixmap
from studio_hd.ui.theme import BG, BG2, BG3, BORDER, TEXT, TEXT_DIM
from studio_hd.ui.video.visuals import MediaVisuals
from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video import presets as P
from studio_hd.video import timemap as TM
from studio_hd.video.document import SequenceDocument
from studio_hd.video.media import MEDIA_EXT, WAVE_RATE
from studio_hd.video.timeline import Clip, Track, frame_ticks, s_to_ticks, snap_to_frame, ticks_to_s

RULER_H = 30
HEADER_W = 172
ROW_H = {"video": 66, "overlay": 46, "audio": 52}
GAP_H = 8
TITLE_H = 15
EDGE_PX = 7
SNAP_PX = 9
MIN_PPS = 0.01
CLIP_COLORS = {"video": "#4c6ef5", "overlay": "#e8590c", "audio": "#2f9e44", "text": "#ae3ec9",
               "element": "#c2255c"}
PLAYHEAD = "#ff4d5e"
KF_COLOR = QColor("#ffd43b")
KF_PX = 5                   # pół przekątnej rombu klatki kluczowej
RULER_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]      # sekundy
FRAME_STEPS = [1, 2, 5, 10, 15, 30]                                            # klatki (przy dużym zbliżeniu)

HEADER_BUTTONS = {
    "video": [("hidden", "eye", "eye_off", "Ukryj ścieżkę"), ("locked", "unlock", "lock", "Zablokuj ścieżkę")],
    "overlay": [("hidden", "eye", "eye_off", "Ukryj ścieżkę"), ("locked", "unlock", "lock", "Zablokuj ścieżkę")],
    "audio": [("muted", "volume", "volume_off", "Wycisz ścieżkę"), ("voice", "mic", "mic", "Ścieżka z głosem"),
              ("locked", "unlock", "lock", "Zablokuj ścieżkę")],
}


@dataclass
class Row:
    track: Track
    y: int          # w treści (bez linijki, przed przewinięciem)
    h: int


def format_ruler(seconds: float, fps: float, with_frames: bool) -> str:
    s = int(seconds + 1e-6)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    base = f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"
    if with_frames:
        f = int(round((seconds - s) * fps))
        return f"{base}.{f:02d}"
    return base


_WHITE = QColor("white")
_EDGE = QColor(0, 0, 0, 160)
_COLOR_CACHE: dict[str, tuple[QColor, QColor, QColor]] = {}


def _element_kind(c) -> str:
    items = (c.props.get("element") or {}).get("items") or []
    return items[0].get("type", "element") if len(items) == 1 else "element"


def _clip_colors(kind: str) -> tuple[QColor, QColor, QColor]:
    """(kolor bazowy, tło klipu, pasek tytułu) – liczone raz na rodzaj ścieżki."""
    c = _COLOR_CACHE.get(kind)
    if c is None:
        base = QColor(CLIP_COLORS.get(kind, "#5c5f66"))
        c = _COLOR_CACHE[kind] = (base, base.darker(230), base.darker(140))
    return c


class TimelineCanvas(QWidget):
    seek_requested = Signal(object)              # ticki
    peek_requested = Signal(object)              # podgląd klatki bez ruszania głowicy (przycinanie); None = koniec
    scrub_active = Signal(bool)
    selection_changed = Signal()
    context_requested = Signal(object, object, object, object)   # QPoint (globalny), uid klipu, uid ścieżki, ticki
    media_dropped = Signal(object, object, object)   # ("assets", [id]) | ("paths", [str]), ticki, uid ścieżki
    marker_activated = Signal(str)
    view_changed = Signal()                      # przewinięcie / zbliżenie / rozmiar treści

    def __init__(self, visuals: MediaVisuals | None = None, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(140)
        self.doc: SequenceDocument | None = None
        self.visuals = visuals or MediaVisuals(self)
        self.visuals.updated.connect(self.update)
        self.pps = 40.0                          # pikseli na sekundę
        self.scroll_x = 0.0
        self.scroll_y = 0
        self.playhead = 0
        self.selection: set[str] = set()
        self.snapping = True
        self.linked = True
        self.in_point: int | None = None
        self.out_point: int | None = None
        self._drag: dict | None = None
        self._snap_line: int | None = None
        self._drop_t: int | None = None
        self._header_hits: list[tuple[QRectF, str, str, str]] = []
        self._missing: dict[str, bool] = {}
        self._marker_hits: list[tuple[QRectF, str]] = []
        self._kf_hits: list[tuple[QRectF, str, int]] = []       # (obszar, uid klipu, t względem klipu)
        self.kf_sel: tuple[str, int] | None = None             # zaznaczona klatka kluczowa (uid, t)
        self._pix: dict[tuple, object] = {}
        self._font = QFont(self.font())
        self._font.setPixelSize(11)
        self._small = QFont(self.font())
        self._small.setPixelSize(10)
        self._small_fm = QFontMetrics(self._small)

    # ------------------------------------------------------------------ model
    def set_document(self, doc: SequenceDocument | None) -> None:
        if self.doc is not None:
            try:
                self.doc.changed.disconnect(self._on_doc_changed)
            except (RuntimeError, TypeError):
                pass
        self.doc = doc
        self.selection.clear()
        self.scroll_x, self.scroll_y = 0.0, 0
        if doc is not None:
            doc.changed.connect(self._on_doc_changed)
            self.zoom_fit()
        self.view_changed.emit()
        self.update()

    @property
    def seq(self):
        return self.doc.seq if self.doc else None

    def _on_doc_changed(self) -> None:
        if self.seq is not None:
            alive = {c.uid for _t, c in edit.all_clips(self.seq)}
            if not self.selection <= alive:
                self.selection &= alive
                self.selection_changed.emit()
        self.view_changed.emit()
        self.update()

    # ------------------------------------------------------------------ układ
    def rows(self) -> list[Row]:
        out: list[Row] = []
        if self.seq is None:
            return out
        y = 0
        visual = list(reversed(self.seq.tracks_of("overlay"))) + list(reversed(self.seq.tracks_of("video")))
        for t in visual:
            out.append(Row(t, y, ROW_H[t.kind]))
            y += ROW_H[t.kind]
        y += GAP_H
        for t in self.seq.tracks_of("audio"):
            out.append(Row(t, y, ROW_H["audio"]))
            y += ROW_H["audio"]
        return out

    def content_height(self) -> int:
        r = self.rows()
        return (r[-1].y + r[-1].h) if r else 0

    def viewport_w(self) -> int:
        return max(1, self.width() - HEADER_W)

    def viewport_h(self) -> int:
        return max(1, self.height() - RULER_H)

    def content_width(self) -> float:
        dur = ticks_to_s(self.seq.duration) if self.seq else 0.0
        return max(dur * self.pps + self.viewport_w() * 0.5, self.viewport_w())

    def max_scroll_x(self) -> float:
        return max(0.0, self.content_width() - self.viewport_w())

    def max_scroll_y(self) -> int:
        return max(0, self.content_height() - self.viewport_h() + 8)

    def set_scroll_x(self, v: float) -> None:
        v = max(0.0, min(float(v), self.max_scroll_x()))
        if v != self.scroll_x:
            self.scroll_x = v
            self.view_changed.emit()
            self.update()

    def set_scroll_y(self, v: int) -> None:
        v = max(0, min(int(v), self.max_scroll_y()))
        if v != self.scroll_y:
            self.scroll_y = v
            self.view_changed.emit()
            self.update()

    def t_to_x(self, t: int) -> float:
        return HEADER_W + ticks_to_s(t) * self.pps - self.scroll_x

    def x_to_t(self, x: float) -> int:
        return max(0, s_to_ticks((x - HEADER_W + self.scroll_x) / self.pps))

    def row_y(self, row: Row) -> int:
        return RULER_H + row.y - self.scroll_y

    def row_at(self, y: float) -> Row | None:
        cy = y - RULER_H + self.scroll_y
        for r in self.rows():
            if r.y <= cy < r.y + r.h:
                return r
        return None

    # ------------------------------------------------------------------ zbliżenie
    def max_pps(self) -> float:
        fps = float(self.seq.fps) if self.seq else 60.0
        return fps * 14.0                       # 14 px na klatkę

    def set_pps(self, pps: float, anchor_x: float | None = None) -> None:
        pps = max(MIN_PPS, min(pps, self.max_pps()))
        if anchor_x is None:
            anchor_x = self.t_to_x(self.playhead)
            if not HEADER_W <= anchor_x <= self.width():
                anchor_x = HEADER_W
        t = (anchor_x - HEADER_W + self.scroll_x) / self.pps
        self.pps = pps
        self.scroll_x = 0.0
        self.set_scroll_x(t * pps - (anchor_x - HEADER_W))
        self.view_changed.emit()
        self.update()

    def zoom_in(self) -> None:
        self.set_pps(self.pps * 1.5)

    def zoom_out(self) -> None:
        self.set_pps(self.pps / 1.5)

    def zoom_fit(self) -> None:
        dur = ticks_to_s(self.seq.duration) if self.seq else 0.0
        self.pps = max(MIN_PPS, min((self.viewport_w() - 40) / max(dur, 10.0), self.max_pps()))
        self.scroll_x = 0.0
        self.view_changed.emit()
        self.update()

    def ensure_visible(self, t: int) -> None:
        """Przy odtwarzaniu: gdy głowica wyjdzie poza widok, przewija o stronę."""
        x = self.t_to_x(t)
        if x > self.width() - 30 or x < HEADER_W:
            self.set_scroll_x(ticks_to_s(t) * self.pps - self.viewport_w() * 0.1)

    # ------------------------------------------------------------------ zaznaczenie i głowica
    def set_playhead(self, t: int) -> None:
        if t != self.playhead:
            old = self.t_to_x(self.playhead)
            self.playhead = t
            new = self.t_to_x(t)
            lo, hi = int(min(old, new)) - 8, int(max(old, new)) + 9
            self.update(lo, 0, hi - lo, self.height())
            self.update(0, 0, HEADER_W, RULER_H)

    def select(self, uids, add: bool = False) -> None:
        uids = set(uids)
        if self.seq is not None:
            uids = edit.with_linked(self.seq, uids, self.linked)
        new = (self.selection | uids) if add else uids
        if new != self.selection:
            self.selection = new
            self.selection_changed.emit()
            self.update()

    def clear_selection(self) -> None:
        if self.selection:
            self.selection = set()
            self.selection_changed.emit()
            self.update()

    def set_in_out(self, a: int | None, b: int | None) -> None:
        self.in_point, self.out_point = a, b
        self.update()

    # ------------------------------------------------------------------ trafienia
    def clip_at(self, pos: QPointF) -> tuple[Track | None, Clip | None, str]:
        row = self.row_at(pos.y())
        if row is None or pos.x() < HEADER_W:
            return (row.track if row else None), None, ""
        best = None
        for c in row.track.clips:
            x0, x1 = self.t_to_x(c.start), self.t_to_x(c.end)
            edge = min(EDGE_PX, max(2.0, (x1 - x0) / 4))
            if x0 - edge <= pos.x() <= x1 + edge:
                if pos.x() <= x0 + edge:
                    zone = "start"
                elif pos.x() >= x1 - edge:
                    zone = "end"
                else:
                    zone = "body"
                if x0 <= pos.x() <= x1 or best is None:
                    best = (row.track, c, zone)
        return best if best else (row.track, None, "")

    def _kf_at(self, pos: QPointF) -> tuple[str, int] | None:
        for r, uid, t in reversed(self._kf_hits):
            if r.contains(pos):
                return uid, t
        return None

    def _tol(self) -> int:
        return int(frame_ticks(self.seq.fps)) // 2

    def delete_selected_kf(self) -> bool:
        if self.kf_sel is None or self.doc is None:
            return False
        uid, t = self.kf_sel
        self.kf_sel = None
        tol = self._tol()
        self.doc.edit(tr("Usuń klatkę kluczową"), lambda: KF.remove_kf(edit.find_clip(self.seq, uid)[1], t, None, tol)
                      if edit.find_clip(self.seq, uid)[1] is not None else 0)
        self.update()
        return True

    def _kf_menu(self, gpos, uid: str, t: int) -> None:
        _tr, c = edit.find_clip(self.seq, uid)
        if c is None:
            return
        tol = self._tol()
        cur = KF.ease_at(c, t, tol)
        m = QMenu(self)
        sub = m.addMenu(tr("Krzywa przejścia"))
        for key, label in KF.EASES.items():
            a = sub.addAction(tr(label), lambda k=key: self.doc.edit(
                tr("Krzywa klatki kluczowej"), lambda: KF.set_ease(edit.find_clip(self.seq, uid)[1], t, k, tol)))
            a.setCheckable(True)
            a.setChecked(key == cur)
        m.addAction(pixmap_icon("trash"), tr("Usuń klatkę kluczową"), self.delete_selected_kf)
        m.exec(gpos)

    def _marker_at(self, pos: QPointF) -> str | None:
        for r, uid in self._marker_hits:
            if r.contains(pos):
                return uid
        return None

    def _targets(self, exclude) -> list[int]:
        pts = edit.snap_targets(self.seq, exclude, self.playhead)
        pts += [p for p in (self.in_point, self.out_point) if p is not None]
        return pts

    def _snap(self, t: int, exclude) -> tuple[int, int | None]:
        if not self.snapping or self.seq is None:
            return t, None
        return edit.snap(t, self._targets(exclude), s_to_ticks(SNAP_PX / self.pps))

    # ------------------------------------------------------------------ mysz
    def mousePressEvent(self, e):
        if self.seq is None:
            return
        pos = e.position()
        self.setFocus()
        left = e.button() == Qt.MouseButton.LeftButton
        if pos.y() < RULER_H and pos.x() >= HEADER_W:
            mk = self._marker_at(pos)
            if mk and left:
                self.doc.begin()
                self._drag = {"mode": "marker", "uid": mk, "x0": pos.x(), "moved": False}
                return
            if mk and e.button() == Qt.MouseButton.RightButton:
                self.context_requested.emit(e.globalPosition().toPoint(), None, None, ("marker", mk))
                return
            if left:
                self._drag = {"mode": "scrub"}
                self.scrub_active.emit(True)
                self.seek_requested.emit(self._scrub_time(pos.x()))
            return
        if pos.x() < HEADER_W:
            for r, uid, attr, _tip in self._header_hits:
                if r.contains(pos) and left:
                    self._toggle_track(uid, attr)
                    return
            row = self.row_at(pos.y())
            if row and e.button() == Qt.MouseButton.RightButton:
                self.context_requested.emit(e.globalPosition().toPoint(), None, row.track.uid, None)
            return
        hit_kf = self._kf_at(pos)
        if hit_kf is not None and (left or e.button() == Qt.MouseButton.RightButton):
            uid, kt = hit_kf
            self.kf_sel = hit_kf
            if uid not in self.selection:
                self.select([uid])
            self.update()
            if left:
                self.doc.begin()
                _tr, c = edit.find_clip(self.seq, uid)
                self._drag = {"mode": "kf", "uid": uid, "t0": kt, "x0": pos.x(), "moved": False,
                              "start": c.start, "dur": c.duration}
            else:
                self._kf_menu(e.globalPosition().toPoint(), uid, kt)
            return
        if self.kf_sel is not None:
            self.kf_sel = None
            self.update()
        track, clip, zone = self.clip_at(pos)
        t = self.x_to_t(pos.x())
        if e.button() == Qt.MouseButton.RightButton:
            if clip is not None and clip.uid not in self.selection:
                self.select([clip.uid])
            self.context_requested.emit(e.globalPosition().toPoint(), clip.uid if clip else None,
                                        track.uid if track else None, t)
            return
        if not left:
            return
        mods = e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if clip is None:
            if not ctrl and not shift:
                self.clear_selection()
            self._drag = {"mode": "rubber", "p0": pos, "p1": pos, "base": set(self.selection)}
            return
        if ctrl:
            group = edit.with_linked(self.seq, [clip.uid], self.linked)
            if clip.uid in self.selection:
                self.selection -= group
                self.selection_changed.emit()
                self.update()
                return
            self.select(group, add=True)
        elif shift:
            self.select([clip.uid], add=True)
        elif clip.uid not in self.selection:
            self.select([clip.uid])
        if track.locked:
            return
        if zone in ("start", "end"):
            self.doc.begin()
            self._drag = {"mode": "trim", "uid": clip.uid, "edge": zone, "x0": pos.x(),
                          "t0": clip.start if zone == "start" else clip.end, "ripple": shift,
                          "exclude": edit.with_linked(self.seq, [clip.uid], self.linked)}
        else:
            self.doc.begin()
            self._drag = {"mode": "move", "uid": clip.uid, "x0": pos.x(), "track": track.uid, "kind": track.kind,
                          "start0": clip.start, "end0": clip.end, "uids": set(self.selection), "moved": False,
                          "exclude": edit.with_linked(self.seq, self.selection, self.linked)}

    def _scrub_time(self, x: float) -> int:
        t = self.x_to_t(x)
        if self.snapping and self.seq is not None and QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            t, _ = self._snap(t, ())
        return min(t, self.seq.duration) if self.seq else t

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if d is None:
            self._update_cursor(pos)
            return
        mode = d["mode"]
        if mode == "scrub":
            self.seek_requested.emit(self._scrub_time(pos.x()))
        elif mode == "rubber":
            d["p1"] = pos
            self._rubber_select()
            self.update()
        elif mode == "marker":
            if abs(pos.x() - d["x0"]) < 3 and not d["moved"]:
                return
            d["moved"] = True
            t, hit = self._snap(self.x_to_t(pos.x()), ())
            self._snap_line = hit
            self.doc.preview(lambda: edit.update_marker(self.seq, d["uid"], time=snap_to_frame(t, self.seq.fps)))
        elif mode == "kf":
            if abs(pos.x() - d["x0"]) < 3 and not d["moved"]:
                return
            d["moved"] = True
            t_abs, hit = self._snap(self.x_to_t(pos.x()), ())
            self._snap_line = hit
            nt = max(0, min(snap_to_frame(t_abs, self.seq.fps) - d["start"], d["dur"] - 1))
            uid, t0, tol = d["uid"], d["t0"], self._tol()
            self.doc.preview(lambda: KF.move_kf(edit.find_clip(self.seq, uid)[1], t0, nt, tol))
            d["t1"] = nt
            self.kf_sel = (uid, nt)
            self.peek_requested.emit(d["start"] + nt)
        elif mode == "move":
            if abs(pos.x() - d["x0"]) < 3 and not d["moved"] and self.row_at(pos.y()) and \
                    self.row_at(pos.y()).track.uid == d["track"]:
                return
            d["moved"] = True
            self._drag_move(d, pos)
        elif mode == "trim":
            t = d["t0"] + s_to_ticks((pos.x() - d["x0"]) / self.pps)
            t, hit = self._snap(t, d["exclude"])
            self._snap_line = hit
            uid, edge, ripple = d["uid"], d["edge"], d["ripple"]
            self.doc.preview(lambda: edit.trim(self.seq, uid, edge, t, self.doc.pool, ripple, self.linked))
            _tr, c = edit.find_clip(self.seq, uid)
            if c is not None:
                ft = int(frame_ticks(self.seq.fps))
                self.peek_requested.emit(c.start if edge == "start" else max(c.start, c.end - ft))
        self.update()

    def _drag_move(self, d: dict, pos: QPointF) -> None:
        seq = self.seq
        dt = s_to_ticks((pos.x() - d["x0"]) / self.pps)
        self._snap_line = None
        if self.snapping:
            targets = self._targets(d["exclude"])
            tol = s_to_ticks(SNAP_PX / self.pps)
            ns, h1 = edit.snap(d["start0"] + dt, targets, tol)
            ne, h2 = edit.snap(d["end0"] + dt, targets, tol)
            if h1 is not None and (h2 is None or abs(ns - d["start0"] - dt) <= abs(ne - d["end0"] - dt)):
                dt, self._snap_line = ns - d["start0"], h1
            elif h2 is not None:
                dt, self._snap_line = ne - d["end0"], h2
        dtrack = 0
        row = self.row_at(pos.y())
        kind = d["kind"]
        if row is not None and row.track.kind == kind:
            uids = [t.uid for t in seq.tracks_of(kind)]
            if d["track"] in uids:
                dtrack = uids.index(row.track.uid) - uids.index(d["track"])
        uids, linked = d["uids"], self.linked

        def op():
            if edit.move(seq, uids, dt, dtrack, linked, kind):
                return
            dt2 = edit.clamp_move(seq, uids, dt, linked)
            if not edit.move(seq, uids, dt2, dtrack, linked, kind):
                edit.move(seq, uids, dt2, 0, linked, kind)
        self.doc.preview(op)

    def mouseReleaseEvent(self, e):
        d, self._drag = self._drag, None
        self._snap_line = None
        if d is None:
            return
        mode = d["mode"]
        if mode == "scrub":
            self.scrub_active.emit(False)
        elif mode == "marker":
            if d["moved"]:
                self.doc.commit(tr("Przesuń znacznik"))
            else:
                self.doc.cancel()
                m = next((m for m in self.seq.markers if m["uid"] == d["uid"]), None)
                if m:
                    self.seek_requested.emit(int(m["time"]))
        elif mode == "move":
            if d["moved"]:
                self.doc.commit(tr("Przesuń klip"))
            else:
                self.doc.cancel()
        elif mode == "trim":
            self.doc.commit(tr("Przytnij klip"))
            self.peek_requested.emit(None)
        elif mode == "kf":
            if d["moved"]:
                self.doc.commit(tr("Przesuń klatkę kluczową"))
                self.peek_requested.emit(None)
                self.seek_requested.emit(d["start"] + d.get("t1", d["t0"]))
            else:
                self.doc.cancel()
                self.seek_requested.emit(d["start"] + d["t0"])
        self.update()

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        if pos.y() < RULER_H:
            mk = self._marker_at(pos)
            if mk:
                self.marker_activated.emit(mk)

    def _rubber_select(self) -> None:
        d = self._drag
        r = QRectF(d["p0"], d["p1"]).normalized()
        hit = set()
        for row in self.rows():
            y = self.row_y(row)
            if y + row.h < r.top() or y > r.bottom():
                continue
            for c in row.track.clips:
                if self.t_to_x(c.end) >= r.left() and self.t_to_x(c.start) <= r.right():
                    hit.add(c.uid)
        hit = edit.with_linked(self.seq, hit, self.linked) if hit else set()
        new = d["base"] | hit
        if new != self.selection:
            self.selection = new
            self.selection_changed.emit()

    def _update_cursor(self, pos: QPointF) -> None:
        if self.seq is None or pos.y() < RULER_H or pos.x() < HEADER_W:
            self.unsetCursor()
            return
        track, clip, zone = self.clip_at(pos)
        if clip is not None and zone in ("start", "end") and not track.locked:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.unsetCursor()

    def _toggle_track(self, uid: str, attr: str) -> None:
        names = {"hidden": "Ukryj ścieżkę", "locked": "Zablokuj ścieżkę", "muted": "Wycisz ścieżkę",
                 "voice": "Ścieżka z głosem"}

        def fn():
            t = self.doc.track(uid)
            if t is not None:
                setattr(t, attr, not getattr(t, attr))
        self.doc.edit(tr(names.get(attr, attr)), fn)

    def wheelEvent(self, e):
        if self.seq is None:
            return
        mods = e.modifiers()
        dy = e.angleDelta().y() or e.angleDelta().x()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            self.set_pps(self.pps * (1.25 ** (dy / 120)), max(float(HEADER_W), e.position().x()))
        elif mods & Qt.KeyboardModifier.ShiftModifier or self.max_scroll_y() == 0:
            self.set_scroll_x(self.scroll_x - dy * 0.8)
        else:
            self.set_scroll_y(self.scroll_y - dy // 3)
        e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.set_scroll_x(self.scroll_x)
        self.set_scroll_y(self.scroll_y)
        self.view_changed.emit()

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            pos = QPointF(e.pos())
            for r, _uid, _attr, tip in self._header_hits:
                if r.contains(pos):
                    QToolTip.showText(e.globalPos(), tr(tip), self)
                    return True
            mk = self._marker_at(pos)
            if mk and self.seq is not None:
                m = next((m for m in self.seq.markers if m["uid"] == mk), None)
                if m and m.get("name"):
                    QToolTip.showText(e.globalPos(), m["name"], self)
                    return True
            if pos.y() > RULER_H and pos.x() > HEADER_W and self.doc is not None:
                _t, c, _z = self.clip_at(pos)
                if c is not None:
                    ref = self.doc.pool.get(c.media)
                    from studio_hd.video.media import format_duration
                    txt = f"{c.name}\n{format_duration(ticks_to_s(c.duration))}"
                    if ref is not None and ref.missing:
                        txt += "\n" + tr("Brak pliku")
                    QToolTip.showText(e.globalPos(), txt, self)
                    return True
            QToolTip.hideText()
            return True
        return super().event(e)

    # ------------------------------------------------------------------ przeciągnij i upuść
    @staticmethod
    def _payload(md):
        if md.hasFormat(ASSET_MIME):
            ids = [int(x) for x in bytes(md.data(ASSET_MIME)).decode().split(",") if x.strip().isdigit()]
            return ("assets", ids) if ids else None
        if md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            paths = [p for p in paths if p.lower().endswith(tuple(MEDIA_EXT))]
            return ("paths", paths) if paths else None
        return None

    def dragEnterEvent(self, e):
        if self.seq is not None and self._payload(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self.seq is None:
            return
        t, _hit = self._snap(self.x_to_t(e.position().x()), ())
        self._drop_t = t
        e.acceptProposedAction()
        self.update()

    def dragLeaveEvent(self, e):
        self._drop_t = None
        self.update()

    def dropEvent(self, e):
        payload = self._payload(e.mimeData())
        t = self._drop_t if self._drop_t is not None else self.x_to_t(e.position().x())
        self._drop_t = None
        row = self.row_at(e.position().y())
        self.update()
        if payload:
            e.acceptProposedAction()
            self.media_dropped.emit(payload, t, row.track.uid if row else None)

    # ------------------------------------------------------------------ rysowanie
    def _icon(self, name: str, color: str, size: int = 15):
        key = (name, color, size)
        pm = self._pix.get(key)
        if pm is None:
            pm = self._pix[key] = pixmap(name, color, size)
        return pm

    def paintEvent(self, _e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(BG))
        self._header_hits, self._marker_hits, self._kf_hits = [], [], []
        self._missing: dict[str, bool] = {}       # stan plików liczony raz na rysowanie (stat na dysku)
        if self.seq is None:
            p.setPen(QColor(TEXT_DIM))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("Brak sekwencji"))
            return
        accent = QApplication.palette().highlight().color()
        rows = self.rows()
        p.save()
        p.setClipRect(HEADER_W, RULER_H, w - HEADER_W, h - RULER_H)
        for i, row in enumerate(rows):
            y = self.row_y(row)
            if y > h or y + row.h < RULER_H:
                continue
            p.fillRect(HEADER_W, y, w - HEADER_W, row.h, QColor(BG2 if i % 2 else "#1f1f26"))
            p.fillRect(HEADER_W, y + row.h - 1, w - HEADER_W, 1, QColor(BORDER))
            for c in row.track.clips:
                x0, x1 = self.t_to_x(c.start), self.t_to_x(c.end)
                if x1 < HEADER_W or x0 > w:
                    continue
                self._paint_clip(p, row, c, x0, x1, y, accent)
            if row.track.locked:
                p.fillRect(HEADER_W, y, w - HEADER_W, row.h - 1, QColor(0, 0, 0, 70))
        if rows and self.seq.tracks_of("audio"):
            ay = self.row_y(next(r for r in rows if r.track.kind == "audio")) - GAP_H
            p.fillRect(HEADER_W, ay, w - HEADER_W, GAP_H, QColor(BG))
        self._paint_range(p, RULER_H, h, accent, 28)
        if self._snap_line is not None:
            x = self.t_to_x(self._snap_line)
            p.setPen(QPen(QColor("#ffd43b"), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, RULER_H), QPointF(x, h))
        if self._drop_t is not None:
            x = self.t_to_x(self._drop_t)
            p.setPen(QPen(accent, 2))
            p.drawLine(QPointF(x, RULER_H), QPointF(x, h))
        if self._drag and self._drag["mode"] == "rubber":
            r = QRectF(self._drag["p0"], self._drag["p1"]).normalized()
            fill = QColor(accent)
            fill.setAlpha(40)
            p.fillRect(r, fill)
            p.setPen(QPen(accent, 1))
            p.drawRect(r)
        p.restore()
        self._paint_headers(p, rows, h, accent)
        self._paint_ruler(p, w, accent)
        self._paint_playhead(p, h)

    def _is_missing(self, ref) -> bool:
        if ref is None:
            return True
        m = self._missing.get(ref.uid)
        if m is None:
            m = self._missing[ref.uid] = ref.missing
        return m

    def _paint_range(self, p: QPainter, top: int, bottom: int, accent: QColor, alpha: int) -> None:
        if self.in_point is None and self.out_point is None:
            return
        a = self.t_to_x(self.in_point or 0)
        b = self.t_to_x(self.out_point if self.out_point is not None else self.seq.duration)
        c = QColor(accent)
        c.setAlpha(alpha)
        p.fillRect(QRectF(a, top, max(1.0, b - a), bottom - top), c)

    def _paint_clip(self, p: QPainter, row: Row, c: Clip, x0: float, x1: float, y: int, accent: QColor) -> None:
        r = QRectF(x0, y + 2, max(2.0, x1 - x0), row.h - 5)
        sel = c.uid in self.selection
        element = c.stream == "element"
        kind = ("text" if _element_kind(c) == "text" else "element") if element else row.track.kind
        kind = kind if c.enabled else "off"
        base, dark, title = _clip_colors(kind)
        if r.width() < 40:                       # oddalona oś: same prostokąty (setki klipów bez spadku płynności)
            p.fillRect(r, dark)
            p.fillRect(QRectF(r.x(), r.y(), r.width(), TITLE_H), base if sel else title)
            p.fillRect(QRectF(r.x(), r.y(), 1, r.height()), _WHITE if sel else _EDGE)
            if sel:
                p.fillRect(QRectF(r.right() - 1, r.y(), 1, r.height()), _WHITE)
            return
        ref = self.doc.pool.get(c.media)
        missing = not element and self._is_missing(ref)
        p.save()
        p.setClipRect(r, Qt.ClipOperation.IntersectClip)        # prostokąt – dużo tańszy niż ścieżka z zaokrągleniem
        p.fillRect(r, dark)
        body = QRectF(r.x(), r.y() + TITLE_H, r.width(), r.height() - TITLE_H)
        if element:
            p.setPen(QColor(255, 255, 255, 150))
            p.setFont(self._small)
            icon_text = "T" if kind == "text" else "◆"
            p.drawText(body.adjusted(max(0.0, HEADER_W - body.x()) + 6, 0, 0, 0),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, icon_text)
        elif not missing and r.width() >= 40:
            if row.track.kind in ("video", "overlay"):
                self._paint_thumbs(p, ref, c, body)
            elif c.audio_track is not None:
                self._paint_wave(p, ref, c, body, base, row.track.muted)
        p.fillRect(QRectF(r.x(), r.y(), r.width(), TITLE_H), title if not sel else base)
        if missing:
            p.fillRect(body, QColor(120, 20, 30, 150))
        if r.width() > 24:
            p.setFont(self._small)
            p.setPen(QColor("white"))
            tx = max(r.x(), HEADER_W) + 5
            label = c.name or (ref.display_name if ref else "?")
            badge = _time_badge(c)
            if badge:
                label = badge + "  " + label
            if missing:
                label = tr("Brak pliku") + " – " + label
            p.drawText(QRectF(tx, r.y(), r.right() - tx - 4, TITLE_H), Qt.AlignmentFlag.AlignVCenter,
                       self._small_fm.elidedText(label, Qt.TextElideMode.ElideRight, int(max(0, r.right() - tx - 4))))
        if TM.is_retimed(c) and not element:            # inny wzór: zmieniona prędkość / stopklatka / odwrócenie
            p.fillRect(body, QBrush(QColor(255, 255, 255, 34), Qt.BrushStyle.BDiagPattern))
        self._paint_anims(p, c, r)
        if not c.enabled:
            p.fillRect(r, QColor(0, 0, 0, 90))
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        if sel:
            p.setPen(QPen(QColor("white"), 2))
            p.drawRect(r.adjusted(1, 1, -1, -1))
        else:
            p.setPen(QPen(base.darker(110), 1))
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        self._paint_kf(p, c, r)

    def _paint_thumbs(self, p: QPainter, ref, c: Clip, area: QRectF) -> None:
        th = self.visuals.thumbs(ref)
        if th is None or area.height() < 6:
            return
        tw = area.height() * th.tw / th.th
        lo = max(area.left(), float(HEADER_W))
        hi = min(area.right(), float(self.width()))
        k = int(max(0.0, (lo - area.left()) // tw))
        while True:
            sx = area.left() + k * tw
            if sx > hi:
                break
            src = TM.src_time(c, c.start + s_to_ticks((sx - area.left()) / self.pps))
            i = th.index_at(ticks_to_s(src))
            p.drawImage(QRectF(sx, area.top(), tw, area.height()), th.atlas, QRectF(*th.source_rect(i)))
            k += 1

    def _paint_wave(self, p: QPainter, ref, c: Clip, area: QRectF, base: QColor, muted: bool) -> None:
        peaks = self.visuals.wave(ref, c.audio_track)
        if peaks is None or not len(peaks) or area.height() < 6:
            return
        lo = max(area.left(), float(HEADER_W))
        hi = min(area.right(), float(self.width()))
        n = int(hi - lo)
        if n <= 0:
            return
        cols = np.arange(n, dtype=np.float64) + (lo - area.left())
        sp = TM.speed(c)
        if TM.is_reversed(c):                       # fala ściśnięta / rozciągnięta jak dźwięk klipu
            pos = ticks_to_s(c.src_out) - cols / self.pps * sp
            idx = (pos * WAVE_RATE).astype(np.int64)[::-1]
        else:
            idx = ((ticks_to_s(c.src_in) + cols / self.pps * sp) * WAVE_RATE).astype(np.int64)
        idx = np.clip(idx, 0, len(peaks) - 1)
        per_px = WAVE_RATE * max(sp, 1e-3) / self.pps
        if per_px > 1.0:
            end = min(len(peaks) - 1, int(idx[-1] + per_px) + 1)
            vals = np.maximum.reduceat(peaks, np.append(idx, end))[:-1] if end > idx[-1] else peaks[idx]
        else:
            vals = peaks[idx]
        if TM.is_reversed(c):
            vals = vals[::-1]
        gain = 0.0 if (c.props.get("muted") or TM.is_freeze(c)) else float(c.props.get("volume", 1.0))
        amp = np.clip(vals * gain, 0, 1) * (area.height() / 2 - 2)
        cy = area.center().y()
        xs = lo + np.arange(n) + 0.5
        top = [QPointF(x, cy - a - 0.5) for x, a in zip(xs, amp)]
        bot = [QPointF(x, cy + a + 0.5) for x, a in zip(xs[::-1], amp[::-1])]
        col = QColor(base).lighter(150) if not muted else QColor("#6c757d")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF(top + bot))

    def _paint_anims(self, p: QPainter, c: Clip, r: QRectF) -> None:
        """Trójkąty wejścia / wyjścia na pasku tytułu (jak w Camtasii) i znaczek animacji „w trakcie”."""
        if not P.has_anim(c):
            return
        di, do = P.anim_spans(c)
        col = QColor(255, 255, 255, 90)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        top, bot = r.top(), r.top() + TITLE_H
        if di:
            x1 = r.left() + ticks_to_s(di) * self.pps
            p.drawPolygon(QPolygonF([QPointF(r.left(), top), QPointF(x1, top), QPointF(r.left(), bot)]))
        if do:
            x0 = r.right() - ticks_to_s(do) * self.pps
            p.drawPolygon(QPolygonF([QPointF(x0, top), QPointF(r.right(), top), QPointF(r.right(), bot)]))
        if (c.props.get("anim_loop") or {}).get("preset"):
            p.fillRect(QRectF(r.left(), bot - 2, r.width(), 2), QColor(255, 212, 59, 150))

    def _paint_kf(self, p: QPainter, c: Clip, r: QRectF) -> None:
        times = [t for t in KF.kf_times(c) if 0 <= t < c.duration]
        if not times:
            return
        y = r.bottom() - KF_PX - 2
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for t in times:
            x = self.t_to_x(c.start + t)
            if x < HEADER_W - KF_PX or x > self.width() + KF_PX:
                continue
            sel = self.kf_sel is not None and self.kf_sel[0] == c.uid and abs(self.kf_sel[1] - t) <= 1
            poly = QPolygonF([QPointF(x, y - KF_PX), QPointF(x + KF_PX, y), QPointF(x, y + KF_PX),
                              QPointF(x - KF_PX, y)])
            p.setPen(QPen(QColor(0, 0, 0, 200), 1))
            p.setBrush(KF_COLOR if sel else QColor("white"))
            p.drawPolygon(poly)
            self._kf_hits.append((QRectF(x - KF_PX - 2, y - KF_PX - 2, 2 * KF_PX + 4, 2 * KF_PX + 4), c.uid, t))
        p.restore()

    def _paint_headers(self, p: QPainter, rows: list[Row], h: int, accent: QColor) -> None:
        p.save()
        p.setClipRect(0, RULER_H, HEADER_W, h - RULER_H)
        p.fillRect(0, RULER_H, HEADER_W, h - RULER_H, QColor(BG))
        p.setFont(self._font)
        for row in rows:
            y = self.row_y(row)
            if y > h or y + row.h < RULER_H:
                continue
            r = QRectF(0, y, HEADER_W - 1, row.h - 1)
            p.fillRect(r, QColor(BG3 if row.track.kind != "audio" else BG2))
            p.fillRect(QRectF(0, y, 3, row.h - 1), QColor(CLIP_COLORS.get(row.track.kind, "#888")))
            p.setPen(QColor(TEXT))
            p.drawText(QRectF(10, y + 4, HEADER_W - 16, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       row.track.name)
            bx = 10
            by = y + row.h - 22
            for attr, on_icon, off_icon, tip in HEADER_BUTTONS[row.track.kind]:
                val = bool(getattr(row.track, attr))
                if attr in ("hidden", "muted", "locked"):
                    name = off_icon if val else on_icon
                    color = "#ff8787" if (val and attr != "locked") else ("#ffd43b" if val else TEXT_DIM)
                else:                            # voice: podświetlony, gdy włączony
                    name, color = on_icon, (accent.name() if val else "#5c5f66")
                br = QRectF(bx, by, 18, 18)
                if val and attr == "voice":
                    bg = QColor(accent)
                    bg.setAlpha(60)
                    p.fillRect(br, bg)
                p.drawPixmap(int(bx + 1.5), int(by + 1.5), self._icon(name, color))
                self._header_hits.append((br, row.track.uid, attr, tip))
                bx += 24
            p.fillRect(QRectF(0, y + row.h - 1, HEADER_W, 1), QColor(BORDER))
        p.fillRect(HEADER_W - 1, RULER_H, 1, h - RULER_H, QColor(BORDER))
        p.restore()

    def _paint_ruler(self, p: QPainter, w: int, accent: QColor) -> None:
        p.fillRect(0, 0, w, RULER_H, QColor(BG2))
        p.fillRect(0, RULER_H - 1, w, 1, QColor(BORDER))
        fps = float(self.seq.fps)
        # timecode głowicy w rogu
        p.setFont(self._font)
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(8, 0, HEADER_W - 12, RULER_H), Qt.AlignmentFlag.AlignVCenter,
                   format_ruler(ticks_to_s(self.playhead), fps, True))
        p.save()
        p.setClipRect(HEADER_W, 0, w - HEADER_W, RULER_H)
        self._paint_range(p, 0, RULER_H, accent, 90)
        step, frames = self._ruler_step(fps)
        minor = step / (5 if not frames or step * fps >= 5 else max(1, int(step * fps)))
        t0 = self.scroll_x / self.pps
        t1 = t0 + self.viewport_w() / self.pps
        p.setPen(QColor(TEXT_DIM))
        p.setFont(self._small)
        k = math.floor(t0 / minor)
        while k * minor <= t1 + minor:
            t = k * minor
            x = HEADER_W + t * self.pps - self.scroll_x
            major = abs(t / step - round(t / step)) < 1e-6
            hh = 10 if major else 5
            p.drawLine(QPointF(x, RULER_H - hh), QPointF(x, RULER_H - 1))
            if major and t >= 0:
                p.drawText(QPointF(x + 3, 12), format_ruler(t, fps, frames))
            k += 1
        for m in self.seq.markers:
            x = self.t_to_x(int(m["time"]))
            if x < HEADER_W - 8 or x > w + 8:
                continue
            col = QColor(m.get("color") or "#ffd400")
            poly = QPolygonF([QPointF(x - 5, RULER_H - 14), QPointF(x + 5, RULER_H - 14), QPointF(x + 5, RULER_H - 6),
                              QPointF(x, RULER_H - 1), QPointF(x - 5, RULER_H - 6)])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawPolygon(poly)
            self._marker_hits.append((QRectF(x - 6, RULER_H - 16, 12, 16), m["uid"]))
        p.restore()

    def _ruler_step(self, fps: float) -> tuple[float, bool]:
        """Odstęp głównych kresek (sekundy) – etykiety co najmniej 70 px."""
        for f in FRAME_STEPS:
            s = f / fps
            if s * self.pps >= 70 and s < 1:
                return s, True
        for s in RULER_STEPS:
            if s * self.pps >= 70:
                return float(s), False
        return float(RULER_STEPS[-1]) * math.ceil(70 / (RULER_STEPS[-1] * self.pps)), False

    def _paint_playhead(self, p: QPainter, h: int) -> None:
        x = self.t_to_x(self.playhead)
        if x < HEADER_W - 1 or x > self.width() + 1:
            return
        col = QColor(PLAYHEAD)
        p.setPen(QPen(col, 1.5))
        p.drawLine(QPointF(x, RULER_H - 8), QPointF(x, h))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([QPointF(x - 6, 2), QPointF(x + 6, 2), QPointF(x + 6, RULER_H - 12),
                                 QPointF(x, RULER_H - 5), QPointF(x - 6, RULER_H - 12)]))


def _time_badge(c: Clip) -> str:
    """Znaczek na pasku klipu: prędkość, stopklatka, odwrócenie."""
    if c.stream == "element":
        return ""
    if TM.is_freeze(c):
        return "❚❚"
    out = []
    if TM.speed(c) != 1.0:
        out.append(TM.speed_label(TM.speed(c)))
    if TM.is_reversed(c):
        out.append("◀◀")
    return " ".join(out)


def pixmap_icon(name: str):
    from studio_hd.ui.icons import icon
    return icon(name)


class TimelinePanel(QWidget):
    """Oś czasu z paskami przewijania."""

    def __init__(self, visuals: MediaVisuals | None = None, parent=None):
        super().__init__(parent)
        self.canvas = TimelineCanvas(visuals, self)
        self.hbar = QScrollBar(Qt.Orientation.Horizontal, self)
        self.vbar = QScrollBar(Qt.Orientation.Vertical, self)
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.canvas, 0, 0)
        lay.addWidget(self.vbar, 0, 1)
        lay.addWidget(self.hbar, 1, 0)
        self._sync = False
        self.canvas.view_changed.connect(self._update_bars)
        self.hbar.valueChanged.connect(self._h)
        self.vbar.valueChanged.connect(self._v)

    def _update_bars(self) -> None:
        c = self.canvas
        self._sync = True
        self.hbar.setRange(0, int(c.max_scroll_x()))
        self.hbar.setPageStep(c.viewport_w())
        self.hbar.setSingleStep(max(1, c.viewport_w() // 20))
        self.hbar.setValue(int(c.scroll_x))
        self.vbar.setRange(0, c.max_scroll_y())
        self.vbar.setPageStep(c.viewport_h())
        self.vbar.setValue(c.scroll_y)
        self.vbar.setVisible(c.max_scroll_y() > 0)
        self._sync = False

    def _h(self, v: int) -> None:
        if not self._sync:
            self.canvas.set_scroll_x(v)

    def _v(self, v: int) -> None:
        if not self._sync:
            self.canvas.set_scroll_y(v)
