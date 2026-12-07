"""Oś czasu trybu Wideo: linijka, nagłówki ścieżek, klipy z miniaturami i falą, głowica, znaczniki.

Rysowana w całości przez QPainter (setki klipów bez obiektów sceny). Układ od góry: nakładki,
ścieżki wideo (najwyższa na górze – jest też najwyżej w obrazie), odstęp, ścieżki audio.
Przeciąganie klipów i krawędzi liczy operację od stanu sprzed chwytu (``SequenceDocument.preview``),
a puszczenie przycisku zapisuje jeden wpis w historii cofania.

Etap 5: na klipie romby klatek kluczowych (przeciąganie w czasie, Delete usuwa, prawy przycisk – krzywa),
trójkąty animacji wejścia/wyjścia, etykieta prędkości („0,5×”) i miniatury/fala zgodne z prędkością klipu.

Etap 6 (dźwięk): w nagłówku ścieżki audio solo (S), flaga „muzyka”, suwak głośności ścieżki (dB, dwuklik = 0 dB)
i wskaźnik poziomu (RMS + szczyt). Na klipie audio uchwyty wejścia/wyjścia w górnych rogach (jak w Filmorze),
linia głośności (przeciąganie w pionie – jak w Camtasii) i punkty obwiedni (Ctrl+klik na linii dodaje punkt).

Etap 14: ścieżki obrazu to jeden stos (kolejność wierszy = kolejność warstw, ``Sequence.visual_stack``), numerowane
jak w Filmorze. Klip przeciąga się na dowolną ścieżkę swojej grupy (obraz / dźwięk); nad najwyższą ścieżką obrazu (pas
``TOP_PAD``) i pod najniższą dźwięku powstaje nowa ścieżka („duch” w podglądzie przeciągania, najwyżej jedna pusta).

Etap 7: przejście jako półprzezroczysty blok na cięciu (klik zaznacza, przeciąganie krawędzi zmienia długość,
Delete usuwa, dwuklik otwiera Właściwości), znaczek „fx” na klipach z efektami / kolorem, upuszczanie kafelków
z zakładek Przejścia / Efekty (przejście – na podświetlone cięcie, efekt – na klip pod kursorem).

Etap 19 (2.2): fala od dołu albo od środka, skala liniowa / dB (``set_wave_style``, z Ustawień); strefy animacji
wejścia/wyjścia na całej wysokości klipu z uchwytem długości (``anim_hit``, tryb przeciągania ``anim``), dwuklik na
strefie → ``anim_activated``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QGridLayout, QMenu, QScrollBar, QToolTip, QWidget

from studio_hd.canvas.view import ASSET_MIME
from studio_hd.i18n import tr
from studio_hd.ui.icons import pixmap
from studio_hd.ui import theme as _theme

_th = _theme.current
from studio_hd.ui.video.fx_browser import FX_MIME, decode as decode_fx, decode_items
from studio_hd.ui.video.visuals import (DEFAULT_WAVE_SCALE, DEFAULT_WAVE_STYLE, WAVE_SCALES, WAVE_STYLES,
                                        MediaVisuals, wave_heights)
from studio_hd.video import audiofx as AFX
from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video import presets as P
from studio_hd.video import script as SC
from studio_hd.video import timemap as TM
from studio_hd.video import transitions as TR
from studio_hd.video import vfilters as VF
from studio_hd.video import vfx as VFX
from studio_hd.video.document import SequenceDocument
from studio_hd.video.media import MEDIA_EXT, WAVE_RATE
from studio_hd.video.timeline import Clip, Track, frame_ticks, new_uid, s_to_ticks, snap_to_frame, ticks_to_s

RULER_H = 30
HEADER_W = 172
ROW_H = {"video": 66, "overlay": 66, "audio": 62}
GAP_H = 8
TOP_PAD = 22                # pas nad najwyższą ścieżką obrazu – upuszczenie tworzy nową ścieżkę (etap 14)
BOTTOM_PAD = 30             # to samo pod najniższą ścieżką dźwięku
AUTO_EDGE = 24              # autoprzewijanie przy przeciąganiu blisko krawędzi (px)
NEW_VISUAL, NEW_AUDIO = "+visual", "+audio"     # „ścieżka” upuszczenia z biblioteki: nowa obrazu / dźwięku
TITLE_H = 15
EDGE_PX = 7
SNAP_PX = 9
MIN_PPS = 0.01
CLIP_COLORS = {"video": "#4c6ef5", "overlay": "#e8590c", "audio": "#2f9e44", "text": "#ae3ec9",
               "element": "#c2255c", "nested": "#0c8599"}
PLAYHEAD = "#ff4d5e"
KF_COLOR = QColor("#ffd43b")
KF_PX = 5                   # pół przekątnej rombu klatki kluczowej
FADE_R = 4.5               # promień uchwytu wejścia/wyjścia
ENV_R = 4                   # promień punktu obwiedni
VOL_PX = 4                  # tolerancja trafienia linii głośności
METER_W = 7
TRANS_EDGE = 5              # trafienie krawędzi bloku przejścia (zmiana długości)
TRANS_MIN_PX = 12           # najwęższy rysowany blok przejścia
CUT_SNAP_PX = 40            # upuszczone przejście trafia na cięcie w tej odległości od kursora
DB_LO, DB_HI = AFX.MIN_DB, AFX.MAX_DB        # zakres linii i suwaka głośności
RULER_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]      # sekundy
FRAME_STEPS = [1, 2, 5, 10, 15, 30]                                            # klatki (przy dużym zbliżeniu)

HEADER_BUTTONS = {
    "video": [("hidden", "eye", "eye_off", "Ukryj ścieżkę"), ("locked", "unlock", "lock", "Zablokuj ścieżkę")],
    "overlay": [("hidden", "eye", "eye_off", "Ukryj ścieżkę"), ("locked", "unlock", "lock", "Zablokuj ścieżkę")],
    "audio": [("muted", "volume", "volume_off", "Wycisz ścieżkę"), ("solo", "S", "S", "Solo ścieżki"),
              ("voice", "mic", "mic", "Ścieżka z głosem"), ("music", "music", "music", "Ścieżka z muzyką"),
              ("locked", "unlock", "lock", "Zablokuj ścieżkę")],
}


def db_frac(gain: float) -> float:
    """Mnożnik → położenie (0 = dół, 1 = góra) na linii głośności / suwaku ścieżki."""
    db = AFX.gain_to_db(gain)
    if db == float("-inf"):
        return 0.0
    return max(0.0, min(1.0, (db - DB_LO) / (DB_HI - DB_LO)))


def frac_gain(f: float) -> float:
    f = max(0.0, min(1.0, f))
    return 0.0 if f <= 0.002 else AFX.db_to_gain(DB_LO + f * (DB_HI - DB_LO))


@dataclass
class Row:
    track: Track
    y: int          # w treści (bez linijki, przed przewinięciem)
    h: int


def track_label(seq, track: Track) -> str:
    """Nazwa w nagłówku: nadana ręcznie albo numer jak w Filmorze („Ścieżka 2” od dołu, „Audio 1” od góry)."""
    if not edit.is_auto_name(track.name):
        return track.name
    n = edit.track_number(seq, track)
    return tr("Audio {n}").format(n=n) if track.kind == "audio" else tr("Ścieżka {n}").format(n=n)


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
    marker_selection_changed = Signal(list)      # zaznaczone znaczniki na linijce (Ctrl / Shift + klik)
    view_changed = Signal()                    # przewinięcie / zbliżenie / rozmiar treści
    fx_dropped = Signal(object, object, object, object)   # (rodzaj, …), uid ścieżki, ticki cięcia, uid klipu
    transition_activated = Signal(str)           # dwuklik na przejściu (uid klipu prawego)
    nested_activated = Signal(str)               # dwuklik na klipie sekwencji zagnieżdżonej (uid sekwencji)
    clip_activated = Signal(str)                 # dwuklik na zwykłym klipie – Właściwości (etap 15)
    anim_activated = Signal(str)                 # dwuklik na strefie animacji – zakładka Animacja (etap 19)
    clips_to_sequence = Signal(list, str, bool)  # klipy upuszczone na zakładkę: uid klipów, uid sekwencji, kopia (etap 26)

    def __init__(self, visuals: MediaVisuals | None = None, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(140)
        self.doc: SequenceDocument | None = None
        self.visuals = visuals or MediaVisuals(self)
        self.visuals.updated.connect(self.update)
        self.proxy_jobs = None                     # etap 10: ProxyJobs – znaczek „proxy 45%” na klipach obrazu
        self.pps = 40.0                          # pikseli na sekundę
        self.scroll_x = 0.0
        self.scroll_y = 0
        self.playhead = 0
        self.selection: set[str] = set()
        self.anchor: str | None = None           # ostatnio kliknięty klip w zaznaczeniu
        self.active_track: str | None = None     # etap 20: ostatnio kliknięta ścieżka – cel wklejania (Ctrl+V)
        self.snapping = True
        self.linked = True
        self.in_point: int | None = None
        self.out_point: int | None = None
        self._drag: dict | None = None
        self._pan: tuple | None = None                   # przesuwanie widoku środkowym przyciskiem
        self._snap_line: int | None = None
        self._drop_t: int | None = None
        self._header_hits: list[tuple[QRectF, str, str, str]] = []
        self._missing: dict[str, bool] = {}
        self._marker_hits: list[tuple[QRectF, str, str]] = []   # (obszar, uid, część: point/start/end/body)
        self.hl_pending: int | None = None                      # początek highlightu po pierwszym H (etap 8)
        # etap 28: nagrywanie głosu – (uid ścieżki | None = nowa, początek, teraz), poziomy do fali na żywo,
        # ``rec_guard()`` -> bool przy kliknięciu na osi (False = klik zignorowany)
        self.rec_pending: tuple | None = None
        self.rec_levels: list[float] = []
        self.rec_guard = None
        self.marker_sel: set[str] = set()                       # zaznaczone znaczniki (wspólne z listą Znaczniki)
        self._marker_anchor: str | None = None                  # ostatnio kliknięty znacznik (Shift + klik)
        self._kf_hits: list[tuple[QRectF, str, int]] = []       # (obszar, uid klipu, t względem klipu)
        self.kf_sel: tuple[str, int] | None = None             # zaznaczona klatka kluczowa (uid, t)
        self._vol_hits: list[tuple[QRectF, str]] = []           # suwaki głośności ścieżek (obszar, uid ścieżki)
        self.levels: dict[str, list[float]] = {}                # uid ścieżki → [szczyt, RMS] (wyświetlane, z opadaniem)
        self._drag_label: tuple[QPointF, str] | None = None     # wartość przy przeciąganiu (dB, s)
        # etap 26: przeciąganie klipów na zakładkę innej sekwencji – workspace podpina pasek zakładek
        self.tab_probe = None                    # (punkt ekranu) -> (uid, nazwa) | None
        self.tab_hover = None                    # (uid | None) – podświetlenie zakładki-celu
        self.trans_sel: str | None = None                       # zaznaczone przejście (uid klipu prawego)
        self._trans_hits: list[tuple[QRectF, str, int]] = []    # (blok, uid klipu prawego, cięcie)
        self._drop_cut: tuple[str, int] | None = None           # przeciągane przejście: (uid ścieżki, cięcie)
        self._drop_clip: str | None = None                      # przeciągany efekt: klip pod kursorem
        # etap 14: przeciąganie klipu między ścieżkami
        self.ghost: str | None = None                           # uid ścieżki „Nowa ścieżka” (tylko w podglądzie)
        self.drop_row: tuple[str, bool] | None = None           # podświetlony wiersz docelowy (uid, zablokowany)
        self.drop_new: str | None = None                        # upuszczanie z biblioteki: NEW_VISUAL / NEW_AUDIO
        self._last_pos: QPointF | None = None
        self._auto = QTimer(self)                               # autoprzewijanie przy krawędzi w czasie przeciągania
        self._auto.setInterval(30)
        self._auto.timeout.connect(self._auto_scroll)
        self._pix: dict[tuple, object] = {}
        self.wave_style = DEFAULT_WAVE_STYLE                     # etap 19: "bottom" | "center"
        self.wave_scale = DEFAULT_WAVE_SCALE                     # etap 19: "linear" | "db"
        _theme.notifier.changed.connect(self._theme_changed)     # etap 17: kolory osi z motywu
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
        self.marker_sel.clear()
        self._marker_anchor = None
        self.active_track = None
        self.scroll_x, self.scroll_y = 0.0, 0
        self._was_empty = doc is None or doc.seq.duration <= 0
        if doc is not None:
            doc.changed.connect(self._on_doc_changed)
            self.zoom_fit()
        self.view_changed.emit()
        self.update()

    @property
    def seq(self):
        return self.doc.seq if self.doc else None

    def set_wave_style(self, style: str, scale: str | None = None) -> None:
        """Etap 19: fala od dołu / od środka i skala liniowa / decybele (z Ustawień)."""
        style = style if style in WAVE_STYLES else DEFAULT_WAVE_STYLE
        scale = self.wave_scale if scale is None else (scale if scale in WAVE_SCALES else DEFAULT_WAVE_SCALE)
        if (style, scale) != (self.wave_style, self.wave_scale):
            self.wave_style, self.wave_scale = style, scale
            self.update()

    def _on_doc_changed(self) -> None:
        if self.seq is not None:
            alive = {c.uid for _t, c in edit.all_clips(self.seq)}
            if not self.selection <= alive:
                self.selection &= alive
                self.selection_changed.emit()
            if self.trans_sel is not None and self.trans_sel not in edit.trans_pairs(self.seq):
                self.trans_sel = None
                self.selection_changed.emit()
            marks = {m["uid"] for m in self.seq.markers}
            if not self.marker_sel <= marks:             # znacznik usunięty / cofnięty – znika z zaznaczenia
                self.marker_sel &= marks
                self.marker_selection_changed.emit(self.selected_markers())
            empty = self.seq.duration <= 0
            if getattr(self, "_was_empty", False) and not empty:
                self.zoom_fit()                      # pierwszy klip na pustej osi – widać go w całości
            self._was_empty = empty
        self.view_changed.emit()
        self.update()

    # ------------------------------------------------------------------ układ
    def rows(self) -> list[Row]:
        out: list[Row] = []
        if self.seq is None:
            return out
        y = TOP_PAD
        for t in reversed(self.seq.visual_stack()):     # najwyższa warstwa na górze
            out.append(Row(t, y, ROW_H[t.kind]))
            y += ROW_H[t.kind]
        y += GAP_H
        for t in self.seq.audio_stack():
            out.append(Row(t, y, ROW_H["audio"]))
            y += ROW_H["audio"]
        return out

    def content_height(self) -> int:
        r = self.rows()
        return (r[-1].y + r[-1].h + BOTTOM_PAD) if r else 0

    def viewport_w(self) -> int:
        return max(1, self.width() - HEADER_W)

    def viewport_h(self) -> int:
        return max(1, self.height() - RULER_H)

    def content_width(self) -> float:
        """Oś kończy się pół ekranu za ostatnim klipem albo za głowicą, jeśli stoi dalej (etap 18)."""
        dur = ticks_to_s(max(self.seq.duration, self.playhead)) if self.seq else 0.0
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

    def set_view(self, pps: float, sx: float = 0.0, sy: int = 0) -> None:
        """Zapamiętany widok zakładki (etap 25): powiększenie i przewinięcie, bez dopasowania do okna."""
        if pps > 0:
            self.pps = max(MIN_PPS, min(float(pps), self.max_pps()))
        self._fit_pending = False
        sx, sy = max(0.0, float(sx)), max(0, int(sy))
        if self.viewport_w() >= self.FIT_MIN_W:          # oś rozłożona – granice przewijania są znane
            sx, sy = min(sx, self.max_scroll_x()), min(sy, self.max_scroll_y())
        self.scroll_x, self.scroll_y = sx, sy
        self.view_changed.emit()
        self.update()

    def zoom_in(self) -> None:
        self.set_pps(self.pps * 1.5)

    def zoom_out(self) -> None:
        self.set_pps(self.pps / 1.5)

    FIT_MIN_W = 200                              # węższa oś (jeszcze nierozłożona) – dopasowanie po resizeEvent

    def zoom_fit(self) -> None:
        if self.viewport_w() < self.FIT_MIN_W:
            self._fit_pending = True                 # bez tego nowa oś startowała z MIN_PPS (0,01 px/s)
            return
        self._fit_pending = False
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
            dur = self.seq.duration if self.seq else 0
            past = max(t, self.playhead) > dur           # głowica za końcem – zmienia się długość osi
            self.playhead = t
            if past:
                self.view_changed.emit()
            new = self.t_to_x(t)
            lo, hi = int(min(old, new)) - 8, int(max(old, new)) + 9
            self.update(lo, 0, hi - lo, self.height())
            self.update(0, 0, HEADER_W, RULER_H)

    def select_transition(self, uid: str | None) -> None:
        """Zaznacza przejście (klip prawy ``uid``) – zaznaczenie klipów znika."""
        if uid == self.trans_sel and not self.selection:
            return
        self.trans_sel = uid
        self.selection = set()
        self.kf_sel = None
        self.selection_changed.emit()
        self.update()

    def select(self, uids, add: bool = False) -> None:
        uids = set(uids)
        if uids and self.trans_sel is not None:
            self.trans_sel = None
            if not add and edit.with_linked(self.seq, uids, self.linked) == self.selection:
                self.selection_changed.emit()
        old_anchor = self.anchor
        if len(uids) == 1:                       # kliknięty klip (np. dźwięk z grupy obraz + dźwięk)
            self.anchor = next(iter(uids))
        if self.seq is not None:
            uids = edit.with_linked(self.seq, uids, self.linked)
        new = (self.selection | uids) if add else uids
        if new != self.selection or self.anchor != old_anchor:
            self.selection = new
            self.selection_changed.emit()
            self.update()

    def _set_anchor(self, uid: str) -> None:
        if self.anchor != uid:
            self.anchor = uid
            self.selection_changed.emit()

    def clear_selection(self) -> None:
        if self.selection or self.trans_sel is not None:
            self.selection = set()
            self.trans_sel = None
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

    # --- klip audio: uchwyty wejścia/wyjścia, linia głośności, punkty obwiedni
    def _audio_geom(self, row: Row, c: Clip) -> tuple[QRectF, QRectF] | None:
        """(prostokąt klipu, obszar fali) dla klipu audio dość szerokiego, by miał uchwyty."""
        if c.audio_track is None or row.track.kind != "audio":
            return None
        x0, x1 = self.t_to_x(c.start), self.t_to_x(c.end)
        if x1 - x0 < 40:
            return None
        y = self.row_y(row)
        r = QRectF(x0, y + 2, x1 - x0, row.h - 5)
        return r, QRectF(r.x(), r.y() + TITLE_H, r.width(), r.height() - TITLE_H)

    def _line_y(self, body: QRectF, gain: float) -> float:
        return body.bottom() - 2 - db_frac(gain) * (body.height() - 4)

    def _gain_from_y(self, body: QRectF, y: float) -> float:
        return frac_gain((body.bottom() - 2 - y) / max(1.0, body.height() - 4))

    def _fade_points(self, c: Clip, r: QRectF) -> tuple[QPointF, QPointF]:
        fi, fo = AFX.fade_ticks(c)
        y = r.top() + TITLE_H
        xa = max(r.left() + FADE_R + 1, r.left() + ticks_to_s(fi) * self.pps)
        xb = min(r.right() - FADE_R - 1, r.right() - ticks_to_s(fo) * self.pps)
        return QPointF(xa, y), QPointF(xb, y)

    def _env_value(self, c: Clip, t_rel: int) -> float:
        return float(KF.value_at(c, "volume", t_rel, float(c.props.get("volume", 1.0))))

    def audio_hit(self, pos: QPointF) -> tuple[str, Track, Clip, object] | None:
        """Co pod kursorem na klipie audio: ("fade_in"|"fade_out"|"env"|"vol", ścieżka, klip, t punktu)."""
        row = self.row_at(pos.y())
        if row is None or row.track.kind != "audio" or row.track.locked or pos.x() < HEADER_W:
            return None
        for c in row.track.clips:
            g = self._audio_geom(row, c)
            if g is None or not g[0].adjusted(-FADE_R, 0, FADE_R, 0).contains(pos):
                continue
            r, body = g
            a, b = self._fade_points(c, r)
            for name, pt in (("fade_in", a), ("fade_out", b)):
                if abs(pos.x() - pt.x()) <= FADE_R + 2 and abs(pos.y() - pt.y()) <= FADE_R + 2:
                    return name, row.track, c, None
            if not body.contains(pos):
                continue
            for t in KF.kf_times(c, ("volume",)):
                if 0 <= t <= c.duration:
                    px = self.t_to_x(c.start + t)
                    py = self._line_y(body, self._env_value(c, t))
                    if abs(pos.x() - px) <= ENV_R + 2 and abs(pos.y() - py) <= ENV_R + 2:
                        return "env", row.track, c, t
            t_rel = self.x_to_t(pos.x()) - c.start
            if abs(pos.y() - self._line_y(body, self._env_value(c, max(0, t_rel)))) <= VOL_PX:
                return "vol", row.track, c, t_rel
        return None

    # --- klip obrazu: strefy animacji wejścia / wyjścia (etap 19)
    def _anim_geom(self, row: Row, c: Clip) -> QRectF | None:
        """Prostokąt klipu obrazu z animacją wejścia / wyjścia, dość szerokiego, by miał strefy i uchwyty."""
        if row.track.kind == "audio" or not P.has_anim(c):
            return None
        x0, x1 = self.t_to_x(c.start), self.t_to_x(c.end)
        if x1 - x0 < 40:
            return None
        return QRectF(x0, self.row_y(row) + 2, x1 - x0, row.h - 5)

    def _anim_points(self, c: Clip, r: QRectF) -> tuple[QPointF | None, QPointF | None]:
        """Uchwyty na granicy stref (na dolnej krawędzi paska tytułu), odsunięte od strefy przycinania krawędzi."""
        di, do = P.anim_spans(c)
        y = r.top() + TITLE_H
        pad = EDGE_PX + 1
        lo, hi = r.left() + pad, r.right() - pad

        def clamp(x: float) -> float:
            return min(max(x, lo), hi) if hi > lo else r.center().x()
        a = QPointF(clamp(r.left() + ticks_to_s(di) * self.pps), y) if di > 0 else None
        b = QPointF(clamp(r.right() - ticks_to_s(do) * self.pps), y) if do > 0 else None
        return a, b

    def anim_hit(self, pos: QPointF) -> tuple[str, Track, Clip] | None:
        """Uchwyt długości animacji pod kursorem: ("anim_in" | "anim_out", ścieżka, klip). Przy krawędzi klipu
        pierwszeństwo ma przycinanie."""
        row = self.row_at(pos.y())
        if row is None or row.track.kind == "audio" or row.track.locked or pos.x() < HEADER_W:
            return None
        best = None
        for c in row.track.clips:
            r = self._anim_geom(row, c)
            if r is None or not r.adjusted(-FADE_R, 0, FADE_R, 0).contains(pos):
                continue
            edge = min(EDGE_PX, max(2.0, r.width() / 4))
            if pos.x() <= r.left() + edge or pos.x() >= r.right() - edge:
                continue
            for name, pt in zip(("anim_in", "anim_out"), self._anim_points(c, r)):
                if pt is None:
                    continue
                dx, dy = abs(pos.x() - pt.x()), abs(pos.y() - pt.y())
                if dx <= FADE_R + 2 and dy <= FADE_R + 2 and (best is None or dx < best[0]):
                    best = (dx, name, row.track, c)
        return best[1:] if best else None

    def anim_zone_at(self, pos: QPointF) -> tuple[str, Clip] | None:
        """Strefa animacji (cały obszar wejścia / wyjścia na klipie) pod kursorem – dwuklik, podpowiedź."""
        row = self.row_at(pos.y())
        if row is None or row.track.kind == "audio" or pos.x() < HEADER_W:
            return None
        for c in row.track.clips:
            r = self._anim_geom(row, c)
            if r is None or not r.contains(pos):
                continue
            di, do = P.anim_spans(c)
            if di > 0 and pos.x() <= r.left() + ticks_to_s(di) * self.pps:
                return "anim_in", c
            if do > 0 and pos.x() >= r.right() - ticks_to_s(do) * self.pps:
                return "anim_out", c
        return None

    def anim_text(self, key: str, c: Clip, dur: int | None = None) -> str:
        """„Wejście: Pop · 0,50 s (30 kl.)” – długość w sekundach i klatkach sekwencji."""
        a = c.props.get(key) or {}
        if dur is None:
            di, do = P.anim_spans(c)
            dur = di if key == "anim_in" else do
        pre = P.PRESETS.get(a.get("preset", ""))
        frames = int(round(dur / frame_ticks(self.seq.fps))) if self.seq is not None else 0
        fmt = tr("Wejście: {name} · {s} s ({f})") if key == "anim_in" else tr("Wyjście: {name} · {s} s ({f})")
        return fmt.format(name=tr(pre.label) if pre else "?", s=f"{ticks_to_s(dur):.2f}".replace(".", ","),
                          f=tr("{n} kl.").format(n=frames))

    def _drag_anim(self, d: dict, pos: QPointF) -> None:
        """Przeciąganie uchwytu animacji: długość wyrównana do klatki, min. 1 klatka, maks. do drugiej strefy."""
        if not d["moved"] and abs(pos.x() - d["x0"]) < 3:
            return
        d["moved"] = True
        fps = self.seq.fps
        ft = snap_to_frame(int(round(frame_ticks(fps))), fps)      # jedna klatka (także przy 29,97 kl/s)
        t_abs, hit = self._snap(self.x_to_t(pos.x()), {d["uid"]})
        self._snap_line = hit
        di, do = d["spans"]
        key, uid = d["kind"], d["uid"]
        if key == "anim_in":
            v, other = t_abs - d["start"], do
        else:
            v, other = d["start"] + d["dur"] - t_abs, di
        v = int(max(ft, min(snap_to_frame(max(0, v), fps), d["dur"] - other)))

        def fn():
            c = edit.find_clip(self.seq, uid)[1]
            a = c.props.get(key) if c is not None else None
            if a and a.get("preset"):
                c.props[key] = dict(a, dur=v)
        self.doc.preview(fn)
        d["v"] = v
        _t, c = edit.find_clip(self.seq, uid)
        if c is not None:
            row = next((r for r in self.rows() if r.track.uid == d["track"]), None)
            y = self.row_y(row) + 2 if row is not None else RULER_H + 18
            self._drag_label = (QPointF(pos.x(), y), self.anim_text(key, c, v))

    def trans_at(self, pos: QPointF) -> tuple[str, int, str] | None:
        """Przejście pod kursorem: (uid klipu prawego, cięcie, strefa "start"/"end"/"body")."""
        for r, uid, cut in reversed(self._trans_hits):
            if r.adjusted(-2, 0, 2, 0).contains(pos):
                if pos.x() <= r.left() + TRANS_EDGE:
                    return uid, cut, "start"
                if pos.x() >= r.right() - TRANS_EDGE:
                    return uid, cut, "end"
                return uid, cut, "body"
        return None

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
        hit = self._marker_part(pos)
        return hit[0] if hit else None

    def _marker_part(self, pos: QPointF) -> tuple[str, str] | None:
        """Znacznik pod kursorem i część: ``point`` (znacznik), ``start`` / ``end`` (krawędź zakresu), ``body``."""
        for r, uid, part in reversed(self._marker_hits):         # krawędzie dopisane po pasku – mają pierwszeństwo
            if r.contains(pos):
                return uid, part
        return None

    def selected_markers(self) -> list[str]:
        """Zaznaczone znaczniki w kolejności na osi."""
        if self.seq is None:
            return []
        return [m["uid"] for m in sorted(self.seq.markers, key=lambda m: m["time"]) if m["uid"] in self.marker_sel]

    def set_marker_selection(self, uids) -> None:
        """Zaznaczenie znaczników z zewnątrz (lista Znaczniki) – bez sygnału."""
        uids = set(uids)
        if uids != self.marker_sel:
            self.marker_sel = uids
            self.update(0, 0, self.width(), RULER_H)

    def _click_marker(self, uid: str, mods) -> bool:
        """Klik w znacznik na linijce: sam – tylko on, Ctrl – przełącz, Shift – zakres od ostatnio klikniętego.
        Zwraca True, gdy głowica ma skoczyć do znacznika (klik bez modyfikatora)."""
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        order = [m["uid"] for m in sorted(self.seq.markers, key=lambda m: m["time"])]
        if shift and self._marker_anchor in order and uid in order:
            i, j = sorted((order.index(self._marker_anchor), order.index(uid)))
            self.marker_sel |= set(order[i:j + 1])
        elif ctrl:
            self.marker_sel ^= {uid}
            self._marker_anchor = uid
        else:
            self.marker_sel = {uid}
            self._marker_anchor = uid
        self.marker_selection_changed.emit(self.selected_markers())
        self.update(0, 0, self.width(), RULER_H)
        return not (ctrl or shift)

    def clear_marker_selection(self) -> bool:
        if not self.marker_sel:
            return False
        self.marker_sel.clear()
        self.marker_selection_changed.emit([])
        self.update(0, 0, self.width(), RULER_H)
        return True

    def set_rec_pending(self, rec: tuple | None, levels: list[float] | None = None) -> None:
        self.rec_pending = rec
        self.rec_levels = list(levels or [])[-2000:] if rec is not None else []
        self.update()

    def set_hl_pending(self, t: int | None) -> None:
        self.hl_pending = t
        self.update(0, 0, self.width(), RULER_H)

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
        if e.button() == Qt.MouseButton.MiddleButton and self._drag is None:
            self._pan = (e.position(), self.scroll_x, self.scroll_y)      # środkowy przycisk – przesuwanie widoku
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            e.accept()
            return
        if self.rec_pending is not None and self.rec_guard is not None and not self.rec_guard():
            return                                       # etap 28: nagrywanie trwa – „Zatrzymać nagrywanie?” → nie
        pos = e.position()
        self.setFocus()
        left = e.button() == Qt.MouseButton.LeftButton
        if pos.y() < RULER_H and pos.x() >= HEADER_W:
            hit = self._marker_part(pos)
            mk = hit[0] if hit else None
            if mk and left:
                m = edit.find_marker(self.seq, mk)
                self.doc.begin()
                self._drag = {"mode": "marker", "uid": mk, "part": hit[1], "x0": pos.x(), "moved": False,
                              "off": self.x_to_t(pos.x()) - int(m["time"]) if hit[1] == "body" else 0,
                              "mods": e.modifiers()}
                return
            if mk and e.button() == Qt.MouseButton.RightButton:
                if mk not in self.marker_sel:            # prawy na niezaznaczonym – zaznaczenie to tylko on
                    self._click_marker(mk, Qt.KeyboardModifier.NoModifier)
                self.context_requested.emit(e.globalPosition().toPoint(), None, None, ("marker", mk))
                return
            if left:
                self._drag = {"mode": "scrub"}
                self.scrub_active.emit(True)
                self.seek_requested.emit(self._scrub_time(pos.x()))
            elif e.button() == Qt.MouseButton.RightButton:       # pusta linijka: zakres I/O (etap 26)
                self.context_requested.emit(e.globalPosition().toPoint(), None, None, ("ruler", self.x_to_t(pos.x())))
            return
        row = self.row_at(pos.y())
        if row is not None and row.track is not None and row.track.uid != self.ghost:
            self.active_track = row.track.uid
        if pos.x() < HEADER_W:
            for r, uid, attr, _tip in self._header_hits:
                if r.contains(pos) and left:
                    self._toggle_track(uid, attr)
                    return
            for r, uid in self._vol_hits:
                if r.adjusted(-4, -4, 4, 4).contains(pos) and left:
                    self.doc.begin()
                    self._drag = {"mode": "track_vol", "uid": uid, "rect": r, "moved": False}
                    self._drag_track_vol(pos)
                    return
            row = self.row_at(pos.y())
            if e.button() == Qt.MouseButton.RightButton:         # puste pole nagłówków: menu dodawania ścieżek
                self.context_requested.emit(e.globalPosition().toPoint(), None, row.track.uid if row else None, None)
            return
        ah = self.audio_hit(pos) if left else None
        if ah is not None:
            kind, track, clip, kt = ah
            ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
            solo = self._solo_on_release(clip.uid, e.modifiers())
            if clip.uid not in self.selection:
                self.select([clip.uid])
            else:
                self._set_anchor(clip.uid)
            if kind == "vol" and ctrl:                       # Ctrl+klik na linii: nowy punkt obwiedni
                kt = max(0, min(snap_to_frame(kt, self.seq.fps), clip.duration))
                value = self._env_value(clip, kt)
                uid = clip.uid
                self.doc.edit(tr("Dodaj punkt głośności"), lambda: KF.set_kf(
                    edit.find_clip(self.seq, uid)[1], "volume", kt, value, tol=self._tol()))
                self.kf_sel = (uid, kt)
                self.update()
                return
            self.kf_sel = (clip.uid, kt) if kind == "env" else None
            self.doc.begin()
            self._drag = {"mode": "audio", "kind": kind, "uid": clip.uid, "track": track.uid, "t0": kt,
                          "solo": solo, "x0": pos.x(), "y0": pos.y(), "moved": False, "start": clip.start,
                          "dur": clip.duration, "fades": AFX.fade_ticks(clip),
                          "vol0": self._env_value(clip, max(0, kt or 0))}
            self.update()
            return
        anh = self.anim_hit(pos) if left else None
        if anh is not None:                              # etap 19: uchwyt długości animacji wejścia / wyjścia
            kind, track, clip = anh
            solo = self._solo_on_release(clip.uid, e.modifiers())
            if clip.uid not in self.selection:
                self.select([clip.uid])
            else:
                self._set_anchor(clip.uid)
            self.kf_sel = None
            self.doc.begin()
            self._drag = {"mode": "anim", "kind": kind, "uid": clip.uid, "track": track.uid, "x0": pos.x(),
                          "solo": solo, "moved": False, "start": clip.start, "dur": clip.duration,
                          "spans": P.anim_spans(clip)}
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            self.update()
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
        th = self.trans_at(pos)
        if th is not None and (left or e.button() == Qt.MouseButton.RightButton):
            uid, cut, zone = th
            self.select_transition(uid)
            if e.button() == Qt.MouseButton.RightButton:
                self.context_requested.emit(e.globalPosition().toPoint(), None, None, ("trans", uid))
                return
            tr_ = TR.trans_of(edit.find_clip(self.seq, uid)[1])
            self.doc.begin()
            self._drag = {"mode": "trans", "uid": uid, "cut": cut, "zone": zone, "x0": pos.x(), "moved": False,
                          "dur0": int(tr_["dur"]) if tr_ else 0}
            return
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
        solo = self._solo_on_release(clip.uid, mods)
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
        else:
            self._set_anchor(clip.uid)
        if track.locked:
            if solo:
                self.select([clip.uid])
            return
        if zone in ("start", "end"):
            self.doc.begin()
            self._drag = {"mode": "trim", "uid": clip.uid, "edge": zone, "x0": pos.x(), "sx0": self.scroll_x,
                          "t0": clip.start if zone == "start" else clip.end, "ripple": shift, "solo": solo,
                          "exclude": edit.with_linked(self.seq, [clip.uid], self.linked)}
        else:
            self.doc.begin()
            self._drag = {"mode": "move", "uid": clip.uid, "x0": pos.x(), "sx0": self.scroll_x, "track": track.uid,
                          "kind": track.kind, "start0": clip.start, "end0": clip.end, "uids": set(self.selection),
                          "moved": False, "ghost_uid": new_uid(), "solo": solo,
                          "exclude": edit.with_linked(self.seq, self.selection, self.linked)}

    def _solo_on_release(self, uid: str, mods) -> bool:
        """Klik bez modyfikatora w jeden z kilku zaznaczonych klipów: zaznaczenie zostaje (można przeciągnąć całą
        grupę), a puszczenie bez ruchu zostawia zaznaczony tylko ten klip (z połączonymi) – jak w Filmorze."""
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return False
        return uid in self.selection and bool(self.selection - edit.with_linked(self.seq, [uid], self.linked))

    def _drag_track_vol(self, pos: QPointF) -> None:
        d = self._drag
        r = d["rect"]
        gain = frac_gain((pos.x() - r.left()) / max(1.0, r.width()))
        uid = d["uid"]
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            gain = AFX.db_to_gain(round(AFX.gain_to_db(gain))) if gain > 0 else 0.0   # Shift: pełne dB
        self.doc.preview(lambda: setattr(self.doc.track(uid), "volume", round(gain, 5)))
        d["moved"] = True
        self._drag_label = (QPointF(r.right(), r.top()), AFX.format_db(gain))

    def _drag_audio(self, d: dict, pos: QPointF) -> None:
        """Przeciąganie uchwytu wejścia/wyjścia, linii głośności albo punktu obwiedni (od stanu sprzed chwytu)."""
        if not d["moved"] and abs(pos.x() - d["x0"]) < 3 and abs(pos.y() - d["y0"]) < 3:
            return
        d["moved"] = True
        uid, kind, tol = d["uid"], d["kind"], self._tol()
        row = next((r for r in self.rows() if r.track.uid == d["track"]), None)
        if row is None:
            return
        _t, c0 = edit.find_clip(self.seq, uid)
        geom = self._audio_geom(row, c0) if c0 is not None else None
        if geom is None:
            return
        r, body = geom
        ft = int(frame_ticks(self.seq.fps))
        if kind in ("fade_in", "fade_out"):
            if kind == "fade_in":
                v = snap_to_frame(max(0, self.x_to_t(pos.x()) - d["start"]), self.seq.fps)
                v = min(v, d["dur"] - d["fades"][1])
                self.doc.preview(lambda: edit.set_fades(edit.find_clip(self.seq, uid)[1], fade_in=v))
            else:
                v = snap_to_frame(max(0, d["start"] + d["dur"] - self.x_to_t(pos.x())), self.seq.fps)
                v = min(v, d["dur"] - d["fades"][0])
                self.doc.preview(lambda: edit.set_fades(edit.find_clip(self.seq, uid)[1], fade_out=v))
            self._drag_label = (QPointF(pos.x(), r.top()), f"{ticks_to_s(v):.2f} s".replace(".", ","))
        elif kind == "vol":
            gain = self._gain_from_y(body, pos.y())
            old = max(d["vol0"], 1e-9)

            def fn():
                c = edit.find_clip(self.seq, uid)[1]
                if KF.has_kf(c, "volume"):                   # z obwiednią: cała linia w górę / w dół
                    k = gain / old
                    c.props["kf"]["volume"] = [[e[0], round(float(e[1]) * k, 5), e[2]] for e in KF.kf_list(c, "volume")]
                    c.props["volume"] = round(float(c.props.get("volume", 1.0)) * k, 5)
                else:
                    c.props["volume"] = round(gain, 5)
            self.doc.preview(fn)
            self._drag_label = (QPointF(pos.x(), self._line_y(body, gain)), AFX.format_db(gain))
        elif kind == "env":
            t0 = int(d["t0"])
            nt = snap_to_frame(self.x_to_t(pos.x()) - d["start"], self.seq.fps)
            nt = max(0, min(nt, d["dur"] - ft))
            gain = self._gain_from_y(body, pos.y())

            def fn():
                c = edit.find_clip(self.seq, uid)[1]
                if nt != t0:
                    KF.move_kf(c, t0, nt, tol)
                KF.set_kf(c, "volume", nt, round(gain, 5), tol=tol)
            self.doc.preview(fn)
            self.kf_sel = (uid, nt)
            d["t1"] = nt
            self._drag_label = (QPointF(pos.x(), self._line_y(body, gain)), AFX.format_db(gain))

    def _scrub_time(self, x: float) -> int:
        t = self.x_to_t(x)
        if self.snapping and self.seq is not None and QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            t, _ = self._snap(t, ())
        return t                                         # etap 18: także za końcem (granica – Player.seek)

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._pan is not None:
            start, sx, sy = self._pan
            self.set_scroll_x(sx - (pos.x() - start.x()))
            self.set_scroll_y(int(sy - (pos.y() - start.y())))
            return
        d = self._drag
        if d is None:
            self._update_cursor(pos)
            return
        self._last_pos = QPointF(pos)
        if d["mode"] == "move" and self._tab_drop(d, e.globalPosition(), e.modifiers()):
            self._auto.stop()
            self.update()
            return
        if d["mode"] in ("move", "trim", "scrub") and self._edge_speed(pos, d["mode"] == "scrub") != (0.0, 0.0):
            if not self._auto.isActive():
                self._auto.start()
        else:
            self._auto.stop()
        self._drag_step(pos)

    def _tab_drop(self, d: dict, gpos, mods) -> bool:
        """Kursor nad zakładką innej sekwencji (etap 26): podgląd przesunięcia na osi wycofany, zakładka
        podświetlona, dymek „Przenieś / Kopiuj (Ctrl) na koniec „X””. False – zwykłe przeciąganie po osi."""
        hit = self.tab_probe(gpos) if self.tab_probe is not None and self.seq is not None else None
        if hit is None or hit[0] == self.seq.uid:            # bieżąca zakładka jako cel – ignorowana
            if d.get("tab"):
                d["tab"] = None
                self._set_tab_hover(None)
                self._drag_label = None
            return False
        uid, name = hit
        copy = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if d.get("tab") is None and self.doc is not None and self.doc.dragging:
            self.doc.preview(lambda: None)                   # klipy wracają na miejsce
        d["tab"], d["copy"] = uid, copy
        self._set_tab_hover(uid)
        self.ghost = None
        self.drop_row = None
        self._snap_line = None
        local = self.mapFromGlobal(gpos)
        text = (tr("Kopiuj na koniec „{name}”") if copy else tr("Przenieś na koniec „{name}”")).format(name=name)
        self._drag_label = (QPointF(max(HEADER_W, min(local.x(), self.width() - 8)), self.height() - 6), text)
        self.setCursor(Qt.CursorShape.DragCopyCursor if copy else Qt.CursorShape.DragMoveCursor)
        return True

    def _set_tab_hover(self, uid: str | None) -> None:
        if self.tab_hover is not None:
            self.tab_hover(uid)

    # --- autoprzewijanie (etap 14): kursor przy krawędzi osi w czasie przeciągania klipu / krawędzi
    def _edge_speed(self, pos: QPointF, scrub: bool = False) -> tuple[float, float]:
        """Prędkość przewijania (px na krok) w poziomie i pionie – rośnie, im bliżej (i dalej za) krawędzią.
        ``scrub`` – przeciąganie głowicy (etap 18): tylko w poziomie, w prawo także za koniec sekwencji."""
        def ramp(dist: float) -> float:
            return min(40.0, 4.0 + (AUTO_EDGE - dist) * 0.8) if dist < AUTO_EDGE else 0.0
        vx = vy = 0.0
        if pos.x() < HEADER_W + AUTO_EDGE and self.scroll_x > 0:
            vx = -ramp(pos.x() - HEADER_W)
        elif pos.x() > self.width() - AUTO_EDGE and (scrub or self.scroll_x < self.max_scroll_x()):
            vx = ramp(self.width() - pos.x())
        if scrub:
            return vx, 0.0
        if pos.y() < RULER_H + AUTO_EDGE // 2 and self.scroll_y > 0:
            vy = -ramp((pos.y() - RULER_H) * 2)
        elif pos.y() > self.height() - AUTO_EDGE // 2 and self.scroll_y < self.max_scroll_y():
            vy = ramp((self.height() - pos.y()) * 2)
        return vx, vy

    def _auto_scroll(self) -> None:
        d, pos = self._drag, self._last_pos
        if d is None or pos is None or d["mode"] not in ("move", "trim", "scrub"):
            self._auto.stop()
            return
        scrub = d["mode"] == "scrub"
        vx, vy = self._edge_speed(pos, scrub)
        if vx == 0 and vy == 0:
            self._auto.stop()
            return
        self.set_scroll_x(self.scroll_x + vx)       # głowica za końcem: content_width rośnie razem z nią
        self.set_scroll_y(int(self.scroll_y + vy))
        self._drag_step(pos)

    def _drag_step(self, pos: QPointF) -> None:
        d = self._drag
        mode = d["mode"]
        if mode == "scrub":
            self.seek_requested.emit(self._scrub_time(pos.x()))
        elif mode == "track_vol":
            self._drag_track_vol(pos)
        elif mode == "audio":
            self._drag_audio(d, pos)
        elif mode == "anim":
            self._drag_anim(d, pos)
        elif mode == "rubber":
            d["p1"] = pos
            self._rubber_select()
            self.update()
        elif mode == "marker":
            if abs(pos.x() - d["x0"]) < 3 and not d["moved"]:
                return
            d["moved"] = True
            t, hit = self._snap(self.x_to_t(pos.x()) - d["off"], ())
            self._snap_line = hit
            if d["part"] in ("start", "end"):
                self.doc.preview(lambda: edit.set_marker_edge(self.seq, d["uid"], d["part"], t))
            else:
                self.doc.preview(lambda: edit.move_marker(self.seq, d["uid"], t))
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
        elif mode == "trans":
            if abs(pos.x() - d["x0"]) < 3 and not d["moved"]:
                return
            d["moved"] = True
            if d["zone"] == "body":                  # przeciąganie środka: zmiana długości jak krawędzią
                dur = d["dur0"] + 2 * abs(s_to_ticks((pos.x() - d["x0"]) / self.pps))
            else:
                dur = 2 * abs(self.x_to_t(pos.x()) - d["cut"])
            uid = d["uid"]
            self.doc.preview(lambda: edit.set_transition(self.seq, uid, dur=max(1, dur)))
            _t, c = edit.find_clip(self.seq, uid)
            tr_ = TR.trans_of(c) if c is not None else None
            if tr_:
                self._drag_label = (QPointF(pos.x(), self.row_y(self.row_at(pos.y())) if self.row_at(pos.y())
                                            else RULER_H + 18),
                                    f"{ticks_to_s(int(tr_['dur'])):.2f} s".replace(".", ","))
        elif mode == "move":
            if abs(pos.x() - d["x0"]) < 3 and not d["moved"] and self.row_at(pos.y()) and \
                    self.row_at(pos.y()).track.uid == d["track"]:
                return
            d["moved"] = True
            self._drag_move(d, pos)
        elif mode == "trim":
            t = d["t0"] + s_to_ticks((pos.x() - d["x0"] + self.scroll_x - d["sx0"]) / self.pps)
            t, hit = self._snap(t, d["exclude"])
            self._snap_line = hit
            uid, edge, ripple = d["uid"], d["edge"], d["ripple"]
            self.doc.preview(lambda: edit.trim(self.seq, uid, edge, t, self.doc.pool, ripple, self.linked))
            _tr, c = edit.find_clip(self.seq, uid)
            if c is not None:
                ft = int(frame_ticks(self.seq.fps))
                self.peek_requested.emit(c.start if edge == "start" else max(c.start, c.end - ft))
        self.update()

    def move_target(self, d: dict, pos: QPointF) -> tuple[str, str | None]:
        """Cel przeciąganego klipu w pionie: ("track", uid), ("locked", uid) albo ("new", None) – nowa ścieżka.

        Grupa (obraz / dźwięk) z ``d["kind"]``; kursor w przerwie między grupami albo w drugiej grupie = najbliższa
        ścieżka własnej grupy; nad najwyższą ścieżką obrazu / pod najniższą dźwięku (albo nad „duchem”) = nowa."""
        audio = d["kind"] == "audio"
        mine = [r for r in self.rows() if (r.track.kind == "audio") == audio]
        if not mine:
            return "new", None
        ghost = self.ghost
        y = pos.y()
        row = self.row_at(y)
        if row is None or (row.track.kind == "audio") != audio:
            if not audio:
                row = None if y < self.row_y(mine[0]) else mine[-1]
            else:
                row = None if y >= self.row_y(mine[-1]) + mine[-1].h else mine[0]
        if row is None or row.track.uid == ghost:
            return "new", None
        return ("locked" if row.track.locked else "track"), row.track.uid

    def _drag_move(self, d: dict, pos: QPointF) -> None:
        seq = self.seq
        dt = s_to_ticks((pos.x() - d["x0"] + self.scroll_x - d["sx0"]) / self.pps)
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
        mode, tuid = self.move_target(d, pos)
        uids, linked, anchor = d["uids"], self.linked, d["uid"]
        group = "audio" if d["kind"] == "audio" else "visual"
        ghost_uid, exclude = d["ghost_uid"], d["exclude"]

        def place(dest):
            if edit.move_to(seq, uids, dt, dest, linked, anchor):
                return
            dt2 = edit.clamp_move(seq, uids, dt, linked)
            if not edit.move_to(seq, uids, dt2, dest, linked, anchor):
                edit.move_to(seq, uids, dt2, None, linked)

        def op():
            created = None
            dest = tuid if mode == "track" else None
            if mode == "new":            # najwyżej jedna pusta: pusta najwyższa / najniższa ścieżka albo nowa („duch”)
                t = edit.ensure_free_track(seq, group, exclude, uid=ghost_uid)
                created = t if t.uid == ghost_uid else None
                dest = t.uid
            place(dest)
            if created is not None and not created.clips:     # klip się nie zmieścił – bez pustej nowej ścieżki
                seq.tracks.remove(created)
                created = None
            return created is not None
        self.ghost = ghost_uid if self.doc.preview(op) else None
        tr_, _c = edit.find_clip(seq, anchor)
        if mode == "locked":
            self.drop_row = (tuid, True)
        else:
            self.drop_row = (tr_.uid, False) if tr_ is not None else None
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def cancel_drag(self) -> bool:
        """Esc w trakcie przeciągania: stan sprzed chwytu (także bez „ducha” nowej ścieżki)."""
        d, self._drag = self._drag, None
        if d is None:
            return False
        self._end_drag_visuals()
        if d["mode"] == "scrub":
            self.scrub_active.emit(False)
        if self.doc is not None and self.doc.dragging:
            self.doc.cancel()
        if d["mode"] in ("trim", "kf"):
            self.peek_requested.emit(None)
        self.update()
        return True

    def _end_drag_visuals(self) -> None:
        self._auto.stop()
        self._snap_line = None
        self._drag_label = None
        self.ghost = None
        self.drop_row = None
        self._set_tab_hover(None)
        self.unsetCursor()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and (self.cancel_drag() or self.clear_marker_selection()):
            e.accept()
            return
        super().keyPressEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton and self._pan is not None:
            self._pan = None
            self._update_cursor(e.position())
            return
        d, self._drag = self._drag, None
        self._end_drag_visuals()
        if d is None:
            return
        mode = d["mode"]
        if mode == "scrub":
            self.scrub_active.emit(False)
        elif mode == "track_vol":
            self.doc.commit(tr("Głośność ścieżki"))
        elif mode == "audio":
            if not d["moved"]:
                self.doc.cancel()
                if d.get("solo"):
                    self.select([d["uid"]])
                if d["kind"] == "env":
                    self.seek_requested.emit(d["start"] + int(d["t0"]))
            else:
                names = {"fade_in": "Wejście dźwięku", "fade_out": "Wyjście dźwięku", "vol": "Głośność klipu",
                         "env": "Przesuń punkt głośności"}
                self.doc.commit(tr(names[d["kind"]]))
        elif mode == "anim":
            if d["moved"]:
                self.doc.commit(tr("Długość animacji"))
            else:
                self.doc.cancel()
                if d.get("solo"):
                    self.select([d["uid"]])
        elif mode == "marker":
            if d["moved"]:
                self.doc.commit(tr("Zmień zakres highlightu") if d["part"] in ("start", "end") else
                                tr("Przesuń znacznik"))
            else:
                self.doc.cancel()
                m = next((m for m in self.seq.markers if m["uid"] == d["uid"]), None)
                if m and self._click_marker(m["uid"], d.get("mods", Qt.KeyboardModifier.NoModifier)):
                    self.seek_requested.emit(int(m["time"]))
        elif mode == "trans":
            if d["moved"]:
                self.doc.commit(tr("Długość przejścia"))
            else:
                self.doc.cancel()
        elif mode == "move" and d.get("tab"):                # upuszczenie na zakładkę innej sekwencji (etap 26)
            self.doc.cancel()
            copy = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self.clips_to_sequence.emit(sorted(d["uids"]), d["tab"], copy)
        elif mode == "move":
            if d["moved"]:
                self.doc.commit(tr("Przesuń klip"))
            else:
                self.doc.cancel()
                if d.get("solo"):
                    self.select([d["uid"]])
        elif mode == "trim":
            if not self.doc.commit(tr("Przytnij klip")) and d.get("solo"):
                self.select([d["uid"]])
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
        th = self.trans_at(pos) if self.doc is not None else None
        if th is not None:
            self.select_transition(th[0])
            self.transition_activated.emit(th[0])
            return
        if self.doc is not None and pos.x() < HEADER_W:
            for r, uid in self._vol_hits:                    # dwuklik na suwaku: 0 dB
                if r.adjusted(-4, -4, 4, 4).contains(pos):
                    self.doc.edit(tr("Głośność ścieżki"), lambda: setattr(self.doc.track(uid), "volume", 1.0))
                    return
        ah = self.audio_hit(pos) if self.doc is not None else None
        if ah is not None and ah[0] == "vol" and not KF.has_kf(ah[2], "volume"):     # dwuklik na linii: 0 dB
            uid = ah[2].uid
            self.doc.edit(tr("Głośność klipu"), lambda: edit.find_clip(self.seq, uid)[1].props.pop("volume", None))
            return
        if pos.y() < RULER_H:
            mk = self._marker_at(pos)
            if mk:
                self.marker_activated.emit(mk)
            return
        if self.doc is not None and pos.x() > HEADER_W:
            _t, c, zone = self.clip_at(pos)
            az = self.anim_zone_at(pos) if zone == "body" else None
            if az is not None:                           # etap 19: dwuklik na strefie animacji – zakładka Animacja
                if az[1].uid not in self.selection:
                    self.select([az[1].uid])
                self.anim_activated.emit(az[1].uid)
                return
            if c is not None and c.nested and self.doc.pool.find_sequence(c.media) is not None:
                self.nested_activated.emit(c.media)
            elif c is not None:
                if c.uid not in self.selection:
                    self.select([c.uid])
                self.clip_activated.emit(c.uid)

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
        ah = self.audio_hit(pos)
        if ah is not None:
            self.setCursor({"fade_in": Qt.CursorShape.SizeHorCursor, "fade_out": Qt.CursorShape.SizeHorCursor,
                            "env": Qt.CursorShape.SizeAllCursor, "vol": Qt.CursorShape.SizeVerCursor}[ah[0]])
            return
        if self.anim_hit(pos) is not None:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            return
        th = self.trans_at(pos)
        if th is not None:
            self.setCursor(Qt.CursorShape.SizeHorCursor if th[2] != "body" else Qt.CursorShape.PointingHandCursor)
            return
        track, clip, zone = self.clip_at(pos)
        if clip is not None and zone in ("start", "end") and not track.locked:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.unsetCursor()

    def _toggle_track(self, uid: str, attr: str) -> None:
        names = {"hidden": "Ukryj ścieżkę", "locked": "Zablokuj ścieżkę", "muted": "Wycisz ścieżkę",
                 "voice": "Ścieżka z głosem", "music": "Ścieżka z muzyką", "solo": "Solo ścieżki"}

        def fn():
            t = self.doc.track(uid)
            if t is not None:
                setattr(t, attr, not getattr(t, attr))
                if attr == "voice" and t.voice:              # głos i muzyka wykluczają się
                    t.music = False
                elif attr == "music" and t.music:
                    t.voice = False
        self.doc.edit(tr(names.get(attr, attr)), fn)

    def wheelEvent(self, e):
        if self.seq is None:
            return
        mods = e.modifiers()
        ad, pd = e.angleDelta(), e.pixelDelta()
        dx, dy = ad.x(), ad.y()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            # Alt+kółko Qt potrafi zgłosić jako ruch poziomy – do powiększania liczy się każdy kierunek
            z = dy or dx
            self.set_pps(self.pps * (1.25 ** (z / 120)), max(float(HEADER_W), e.position().x()))
            e.accept()
            return
        if mods & Qt.KeyboardModifier.ShiftModifier and not dx:
            dx, dy = dy, 0                               # Shift+kółko – w poziomie
        elif dy and not dx and (self.max_scroll_y() == 0 or e.position().y() < RULER_H):
            dx, dy = dy, 0                               # nic do przewinięcia w pionie albo kółko nad linijką
        if dx:                                           # gładzik / kółko poziome (pochylenie) – zawsze w poziomie
            px = pd.x() if not pd.isNull() and pd.x() and not mods & Qt.KeyboardModifier.ShiftModifier else dx * 0.8
            self.set_scroll_x(self.scroll_x - px)
        if dy:
            py = pd.y() if not pd.isNull() and pd.y() else dy // 3
            self.set_scroll_y(self.scroll_y - py)
        e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if getattr(self, "_fit_pending", False) and self.viewport_w() >= self.FIT_MIN_W:
            self.zoom_fit()
        self.set_scroll_x(self.scroll_x)
        self.set_scroll_y(self.scroll_y)
        self.view_changed.emit()

    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride and self._drag is not None and e.key() == Qt.Key.Key_Escape:
            e.accept()                                   # Esc w trakcie przeciągania należy do osi (anulowanie)
            return True
        if e.type() == QEvent.Type.ToolTip:
            pos = QPointF(e.pos())
            for r, _uid, _attr, tip in self._header_hits:
                if r.contains(pos):
                    QToolTip.showText(e.globalPos(), tr(tip), self)
                    return True
            for r, uid in self._vol_hits:
                if r.adjusted(-4, -4, 4, 4).contains(pos) and self.doc is not None:
                    t = self.doc.track(uid)
                    QToolTip.showText(e.globalPos(), tr("Głośność ścieżki") + f": {AFX.format_db(t.volume)}\n"
                                      + tr("Dwuklik – 0 dB, Shift – pełne decybele"), self)
                    return True
            ah = self.audio_hit(pos) if self.doc is not None else None
            if ah is not None:
                tips = {"fade_in": "Przeciągnij, aby ustawić wejście dźwięku",
                        "fade_out": "Przeciągnij, aby ustawić wyjście dźwięku",
                        "env": "Punkt głośności – przeciągnij; Delete usuwa",
                        "vol": "Linia głośności – przeciągnij w pionie; Ctrl+klik dodaje punkt"}
                QToolTip.showText(e.globalPos(), tr(tips[ah[0]]), self)
                return True
            anh = self.anim_hit(pos) if self.doc is not None else None
            az = (anh[0], anh[2]) if anh is not None else (self.anim_zone_at(pos) if self.doc is not None else None)
            if az is not None:
                tip = (("Przeciągnij, aby zmienić długość animacji wejścia" if az[0] == "anim_in" else
                        "Przeciągnij, aby zmienić długość animacji wyjścia") if anh is not None else
                       "Dwuklik – zakładka Animacja")
                QToolTip.showText(e.globalPos(), self.anim_text(az[0], az[1]) + "\n" + tr(tip), self)
                return True
            th = self.trans_at(pos) if self.doc is not None else None
            if th is not None:
                _t, c = edit.find_clip(self.seq, th[0])
                tr_ = TR.trans_of(c) if c is not None else None
                if tr_:
                    QToolTip.showText(e.globalPos(), tr("Przejście: {kind}, {s} s").format(
                        kind=tr(TR.KINDS[tr_["kind"]].label), s=f"{ticks_to_s(int(tr_['dur'])):.2f}".replace(
                            ".", ",")) + "\n" + tr("Krawędzie – długość, Delete usuwa, dwuklik – ustawienia"), self)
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
                    ref = None if c.nested else self.doc.pool.get(c.media)
                    from studio_hd.video.media import format_duration
                    txt = f"{c.name}\n{format_duration(ticks_to_s(c.duration))}"
                    if c.nested:
                        sub = self.doc.pool.find_sequence(c.media)
                        txt = (f"{sub.name}\n{format_duration(ticks_to_s(c.duration))}\n"
                               + tr("Sekwencja zagnieżdżona – dwuklik otwiera do edycji")) if sub else tr("Brak sekwencji")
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
        fx = decode_fx(md)
        if fx is not None:
            return ("fx", fx)
        keys = decode_items(md)                  # kafelki panelu biblioteki: sekwencje, kształty, tytuły (etap 15)
        if keys:
            if md.hasFormat(ASSET_MIME):
                keys = [f"asset:{x}" for x in bytes(md.data(ASSET_MIME)).decode().split(",") if x.strip().isdigit()]                     + keys
            return ("items", keys)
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

    def _fx_target(self, fx: tuple, pos: QPointF) -> bool:
        """Cel upuszczanego kafelka: przejście – cięcie najbliżej kursora na ścieżce obrazu, efekt – klip obrazu."""
        self._drop_cut, self._drop_clip = None, None
        row = self.row_at(pos.y())
        if row is None or row.track.kind == "audio" or row.track.locked or pos.x() < HEADER_W:
            return False
        if fx[0] == "trans":
            hit = edit.cut_near(self.seq, self.x_to_t(pos.x()), s_to_ticks(CUT_SNAP_PX / self.pps), row.track.uid)
            if hit is not None:
                self._drop_cut = (row.track.uid, hit[2].start)
            return hit is not None
        _t, clip, _z = self.clip_at(pos)
        if clip is None or not (fx[0] == "fx" or clip.stream == "video"):
            return False
        self._drop_clip = clip.uid
        return True

    def dragMoveEvent(self, e):
        if self.seq is None:
            return
        payload = self._payload(e.mimeData())
        if payload and payload[0] == "fx":
            ok = self._fx_target(payload[1], e.position())
            if ok:
                e.acceptProposedAction()
            else:
                e.ignore()
            self.update()
            return
        t, _hit = self._snap(self.x_to_t(e.position().x()), ())
        self._drop_t = t
        self._media_target(e.position())
        e.acceptProposedAction()
        self.update()

    def media_target(self, pos: QPointF) -> str | None:
        """Ścieżka dla pliku z biblioteki upuszczonego w ``pos``: uid wiersza, ``NEW_VISUAL`` (pas nad najwyższą
        ścieżką obrazu) / ``NEW_AUDIO`` (pod najniższą dźwięku) albo None (wybór automatyczny). Najwyżej jedna pusta:
        pusta najwyższa / najniższa ścieżka zamiast nowej."""
        rows = self.rows()
        row = self.row_at(pos.y())
        if row is not None:
            return row.track.uid
        vis = [r for r in rows if r.track.kind != "audio"]
        aud = [r for r in rows if r.track.kind == "audio"]
        edge = None
        if vis and pos.y() < self.row_y(vis[0]):
            edge, stack = NEW_VISUAL, vis[0]
        elif aud and pos.y() >= self.row_y(aud[-1]) + aud[-1].h:
            edge, stack = NEW_AUDIO, aud[-1]
        if edge is None:
            return None
        if not stack.track.clips and not stack.track.locked:
            return stack.track.uid
        return edge

    def _media_target(self, pos: QPointF) -> None:
        tgt = self.media_target(pos)
        self.drop_new = tgt if tgt in (NEW_VISUAL, NEW_AUDIO) else None
        self.drop_row = (tgt, self.doc.track(tgt).locked) if tgt and self.drop_new is None and self.doc.track(tgt) \
            else None

    def dragLeaveEvent(self, e):
        self._drop_t = None
        self._drop_cut, self._drop_clip = None, None
        self.drop_new, self.drop_row = None, None
        self.update()

    def dropEvent(self, e):
        payload = self._payload(e.mimeData())
        if payload and payload[0] == "fx":
            ok = self._fx_target(payload[1], e.position())
            cut, clip = self._drop_cut, self._drop_clip
            self._drop_cut, self._drop_clip = None, None
            self.update()
            if ok:
                e.acceptProposedAction()
                self.fx_dropped.emit(payload[1], cut[0] if cut else None, cut[1] if cut else None, clip)
            return
        t = self._drop_t if self._drop_t is not None else self.x_to_t(e.position().x())
        self._drop_t = None
        self.drop_new, self.drop_row = None, None
        target = self.media_target(e.position())
        self.update()
        if payload:
            e.acceptProposedAction()
            self.media_dropped.emit(payload, t, target)

    # ------------------------------------------------------------------ rysowanie
    def _theme_changed(self) -> None:
        self._pix.clear()
        self.update()

    def _icon(self, name: str, color: str, size: int = 15):
        key = (name, color, size)
        pm = self._pix.get(key)
        if pm is None:
            pm = self._pix[key] = pixmap(name, color, size)
        return pm

    def paintEvent(self, _e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(_th().timeline_bg))
        self._header_hits, self._marker_hits, self._kf_hits, self._vol_hits = [], [], [], []
        self._trans_hits = []
        self._missing: dict[str, bool] = {}       # stan plików liczony raz na rysowanie (stat na dysku)
        self._script_nums: dict[str, int] | None = None    # numery napisów scenariusza – raz na rysowanie
        if self.seq is None:
            p.setPen(QColor(_th().text_dim))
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
            p.fillRect(HEADER_W, y, w - HEADER_W, row.h, QColor(_th().lane if i % 2 else _th().lane_alt))
            p.fillRect(HEADER_W, y + row.h - 1, w - HEADER_W, 1, QColor(_th().grid))
            for c in row.track.clips:
                x0, x1 = self.t_to_x(c.start), self.t_to_x(c.end)
                if x1 < HEADER_W or x0 > w:
                    continue
                self._paint_clip(p, row, c, x0, x1, y, accent)
            if row.track.kind != "audio":
                self._paint_transitions(p, row, y, w, accent)
            if row.track.locked:
                p.fillRect(HEADER_W, y, w - HEADER_W, row.h - 1, QColor(0, 0, 0, 70))
        self._paint_drop_hints(p, rows, w, accent)
        if self.rec_pending is not None:
            self._paint_rec(p, rows, w)
        if rows and self.seq.tracks_of("audio"):
            ay = self.row_y(next(r for r in rows if r.track.kind == "audio")) - GAP_H
            p.fillRect(HEADER_W, ay, w - HEADER_W, GAP_H, QColor(_th().timeline_bg))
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
        if self._drag_label is not None:
            pt, text = self._drag_label
            p.setFont(self._small)
            tw = p.fontMetrics().horizontalAdvance(text) + 12     # miara czcionki malarza (dłuższe dymki – etap 19)
            box = QRectF(pt.x() + 8, pt.y() - 18, tw, 16)
            if box.right() > w - 2:
                box.moveRight(pt.x() - 8)
            p.fillRect(box, QColor(0, 0, 0, 200))
            p.setPen(QColor("white"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_rec(self, p: QPainter, rows: list[Row], w: int) -> None:
        """Etap 28: rosnący czerwony klip „● Nagrywanie…” na ścieżce docelowej (albo w pasie nowej ścieżki)."""
        uid, a, b = self.rec_pending
        row = next((r for r in rows if r.track.uid == uid), None) if uid else None
        if row is not None:
            y, h = self.row_y(row) + 2, row.h - 5
        else:
            aud = [r for r in rows if r.track.kind == "audio"]
            if not aud:
                return
            y, h = self.row_y(aud[-1]) + aud[-1].h + 2, BOTTOM_PAD - 6
        x0, x1 = self.t_to_x(a), max(self.t_to_x(b), self.t_to_x(a) + 2)
        r = QRectF(x0, y, x1 - x0, h)
        fill = QColor("#ff4d4f")
        fill.setAlpha(110)
        p.fillRect(r, fill)
        p.setPen(QPen(QColor("#ff4d4f"), 1))
        p.drawRect(r)
        lv = self.rec_levels
        if lv and r.width() > 4 and h > 8:                   # fala na żywo z poziomów porcji
            n = len(lv)
            p.setPen(QPen(QColor(255, 255, 255, 170), 1))
            step = max(1, int(n / max(1.0, r.width())))
            for i in range(0, n, step):
                x = x0 + r.width() * i / n
                v = min(1.0, max(lv[i:i + step]) * 1.5)
                p.drawLine(QPointF(x, y + h - 1), QPointF(x, y + h - 1 - (h - 3) * v))
        p.setPen(QColor("white"))
        p.setFont(self._small)
        p.drawText(r.adjusted(6, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   "● " + tr("Nagrywanie…"))

    def _paint_drop_hints(self, p: QPainter, rows: list[Row], w: int, accent: QColor) -> None:
        """Etap 14: wiersz docelowy przeciągania (czerwony – zablokowany), „duch” nowej ścieżki, pas nowej ścieżki."""
        by_uid = {r.track.uid: r for r in rows}
        if self.drop_row is not None and self.drop_row[0] in by_uid:
            row = by_uid[self.drop_row[0]]
            c = QColor("#ff4d4f") if self.drop_row[1] else QColor(accent)
            c.setAlpha(55 if self.drop_row[1] else 38)
            p.fillRect(QRectF(HEADER_W, self.row_y(row), w - HEADER_W, row.h - 1), c)
        if self.ghost in by_uid:
            row = by_uid[self.ghost]
            p.setPen(QPen(accent, 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(HEADER_W + 1, self.row_y(row) + 1, w - HEADER_W - 3, row.h - 3))
        vis = [r for r in rows if r.track.kind != "audio"]
        aud = [r for r in rows if r.track.kind == "audio"]
        band, active = None, False
        d = self._drag
        if self.drop_new == NEW_VISUAL or (d and d["mode"] == "move" and d["kind"] != "audio" and not self.ghost):
            if vis:
                band, active = QRectF(HEADER_W, self.row_y(vis[0]) - TOP_PAD + 2, w - HEADER_W, TOP_PAD - 4),                     self.drop_new == NEW_VISUAL
        elif self.drop_new == NEW_AUDIO or (d and d["mode"] == "move" and d["kind"] == "audio" and not self.ghost):
            if aud:
                band, active = QRectF(HEADER_W, self.row_y(aud[-1]) + aud[-1].h + 2, w - HEADER_W, BOTTOM_PAD - 6),                     self.drop_new == NEW_AUDIO
        if band is not None:
            c = QColor(accent)
            c.setAlpha(70 if active else 18)
            p.fillRect(band, c)
            p.setPen(QColor(_th().text) if active else QColor(_th().text_dim))
            p.setFont(self._small)
            p.drawText(band.adjusted(10, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       tr("Nowa ścieżka") if active else tr("Przeciągnij tutaj – nowa ścieżka"))

    def _paint_transitions(self, p: QPainter, row: Row, y: int, w: int, accent: QColor) -> None:
        """Bloki przejść na cięciach ścieżki (i podświetlenie cięcia przy przeciąganiu kafelka)."""
        for lft, rgt, tr_ in TR.pairs(row.track):
            a, b = TR.window(lft, rgt, tr_)
            xa, xb = self.t_to_x(a), self.t_to_x(b)
            xc = self.t_to_x(rgt.start)
            if xb - xa < TRANS_MIN_PX:
                xa, xb = xc - TRANS_MIN_PX / 2, xc + TRANS_MIN_PX / 2
            if xb < HEADER_W or xa > w:
                continue
            r = QRectF(xa, y + 2 + TITLE_H, xb - xa, row.h - 5 - TITLE_H)
            sel = rgt.uid == self.trans_sel
            p.fillRect(r, QColor(20, 20, 28, 150))
            p.fillRect(r, QBrush(QColor(255, 255, 255, 60), Qt.BrushStyle.Dense6Pattern))
            pen = QPen(accent if sel else QColor(255, 255, 255, 200), 2 if sel else 1)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
            p.drawLine(r.topLeft(), r.bottomRight())           # „klepsydra” jak w Filmorze
            p.drawLine(r.bottomLeft(), r.topRight())
            if sel:
                p.fillRect(QRectF(r.left(), r.top(), 3, r.height()), accent)
                p.fillRect(QRectF(r.right() - 3, r.top(), 3, r.height()), accent)
            self._trans_hits.append((r, rgt.uid, rgt.start))
        if self._drop_cut is not None and self._drop_cut[0] == row.track.uid:
            x = self.t_to_x(self._drop_cut[1])
            glow = QColor(accent)
            glow.setAlpha(110)
            p.fillRect(QRectF(x - 6, y + 2, 12, row.h - 5), glow)
            p.fillRect(QRectF(x - 1, y + 2, 2, row.h - 5), accent)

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

    def _script_color(self, c: Clip) -> QColor:
        return QColor(str((SC.style(self.seq, SC.style_id(c)).get("text") or {}).get("color", "#ffffff")))

    def _script_num(self, c: Clip) -> int:
        if getattr(self, "_script_nums", None) is None:
            self._script_nums = {e.uid: e.n for e in SC.entries(self.seq)}
        return self._script_nums.get(c.uid, 0)

    def _paint_clip(self, p: QPainter, row: Row, c: Clip, x0: float, x1: float, y: int, accent: QColor) -> None:
        r = QRectF(x0, y + 2, max(2.0, x1 - x0), row.h - 5)
        sel = c.uid in self.selection
        element = c.stream == "element"
        nested = c.nested
        kind = ("text" if _element_kind(c) == "text" else "element") if element else             ("audio" if row.track.kind == "audio" else "video")     # jeden stos obrazu – kolor wg treści (etap 14)
        kind = "nested" if nested else kind
        kind = kind if c.enabled else "off"
        base, dark, title = _clip_colors(kind)
        script = element and SC.is_script(c)
        if r.width() < 40:                       # oddalona oś: same prostokąty (setki klipów bez spadku płynności)
            p.fillRect(r, dark)
            p.fillRect(QRectF(r.x(), r.y(), r.width(), TITLE_H), base if sel else title)
            if script:
                p.fillRect(QRectF(r.x(), r.bottom() - 4, r.width(), 4), self._script_color(c))
            p.fillRect(QRectF(r.x(), r.y(), 1, r.height()), _WHITE if sel else _EDGE)
            if sel:
                p.fillRect(QRectF(r.right() - 1, r.y(), 1, r.height()), _WHITE)
            return
        sub = self.doc.pool.find_sequence(c.media) if nested else None
        ref = None if nested else self.doc.pool.get(c.media)
        missing = (sub is None) if nested else (not element and self._is_missing(ref))
        p.save()
        p.setClipRect(r, Qt.ClipOperation.IntersectClip)        # prostokąt – dużo tańszy niż ścieżka z zaokrągleniem
        p.fillRect(r, dark)
        body = QRectF(r.x(), r.y() + TITLE_H, r.width(), r.height() - TITLE_H)
        if script:                                # napis scenariusza: kolor stylu + numer i tekst (etap 24)
            col = self._script_color(c)
            p.fillRect(QRectF(r.x(), r.bottom() - 4, r.width(), 4), col)
            p.setPen(col)
            p.setFont(self._small)
            tx = body.adjusted(max(0.0, HEADER_W - body.x()) + 6, 0, -4, -4)
            line = SC.text_of(c).replace("\n", " ⏎ ")
            p.drawText(tx, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       self._small_fm.elidedText(line, Qt.TextElideMode.ElideRight, int(max(0.0, tx.width()))))
        elif element or nested:
            p.setPen(QColor(255, 255, 255, 150))
            p.setFont(self._small)
            icon_text = "▣" if nested else ("T" if kind == "text" else "◆")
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
            label = (sub.name if sub is not None else c.name) if nested else (c.name or (ref.display_name if ref else "?"))
            badge = _time_badge(c)
            if badge:
                label = badge + "  " + label
            if script:
                label = f"{self._script_num(c)} · {SC.style(self.seq, SC.style_id(c)).get('name', '')}"
            if missing:
                label = (tr("Brak sekwencji") if nested else tr("Brak pliku")) + " – " + label
            p.drawText(QRectF(tx, r.y(), r.right() - tx - 4, TITLE_H), Qt.AlignmentFlag.AlignVCenter,
                       self._small_fm.elidedText(label, Qt.TextElideMode.ElideRight, int(max(0, r.right() - tx - 4))))
        if TM.is_retimed(c) and not element:            # inny wzór: zmieniona prędkość / stopklatka / odwrócenie
            p.fillRect(body, QBrush(QColor(255, 255, 255, 34), Qt.BrushStyle.BDiagPattern))
        right = r.right()
        if r.width() > 46 and (VFX.has_fx(c) or VF.has_color(c) or c.props.get("dim")):   # znaczek „fx”
            fb = QRectF(r.right() - 22, r.y() + 2, 19, TITLE_H - 4)
            p.fillRect(fb, QColor(0, 0, 0, 150))
            p.setPen(QColor("#ffd43b"))
            p.setFont(self._small)
            p.drawText(fb, Qt.AlignmentFlag.AlignCenter, "fx")
            right = fb.x() - 2
        badge = self._proxy_badge(ref) if (ref is not None and c.stream == "video" and not missing) else ""
        if badge and r.width() > 90:                     # plik podglądowy: gotowy („proxy”) / tworzony („proxy 45%”)
            bw = self._small_fm.horizontalAdvance(badge) + 8
            pb = QRectF(right - bw - 3, r.y() + 2, bw, TITLE_H - 4)
            p.fillRect(pb, QColor(0, 0, 0, 150))
            p.setPen(QColor("#69db7c") if ref.proxy else QColor("#a5d8ff"))
            p.setFont(self._small)
            p.drawText(pb, Qt.AlignmentFlag.AlignCenter, badge)
        self._paint_anims(p, c, r)
        if c.audio_track is not None and row.track.kind == "audio" and not missing:
            self._paint_audio(p, c, r, body)
        if not c.enabled:
            p.fillRect(r, QColor(0, 0, 0, 90))
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        if c.uid == self._drop_clip:                   # cel upuszczanego efektu
            p.setPen(QPen(accent, 3))
            p.drawRect(r.adjusted(1.5, 1.5, -1.5, -1.5))
        elif sel:
            p.setPen(QPen(QColor("white"), 2))
            p.drawRect(r.adjusted(1, 1, -1, -1))
        else:
            p.setPen(QPen(base.darker(110), 1))
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        self._paint_kf(p, c, r)

    def _proxy_badge(self, ref) -> str:
        if ref.proxy:
            return "proxy"
        st = self.proxy_jobs.status(ref) if self.proxy_jobs is not None else None
        if st is not None and st >= 0:
            return f"proxy {int(st * 100)}%"
        return ""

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
        gain = 0.0 if (c.props.get("muted") or TM.is_freeze(c)) else AFX.clip_gain(c)
        frac = wave_heights(vals * gain, self.wave_scale)
        xs = lo + np.arange(n) + 0.5
        if self.wave_style == "center":
            amp = frac * (area.height() / 2 - 2)
            cy = area.center().y()
            top = [QPointF(x, cy - a - 0.5) for x, a in zip(xs, amp)]
            bot = [QPointF(x, cy + a + 0.5) for x, a in zip(xs[::-1], amp[::-1])]
        else:                                        # od dołu (etap 19): wielokąt zamknięty wzdłuż dolnej krawędzi
            amp = frac * (area.height() - 2)
            yb = area.bottom()
            top = [QPointF(x, yb - a - 0.5) for x, a in zip(xs, amp)]
            bot = [QPointF(xs[-1], yb), QPointF(xs[0], yb)]
        col = QColor(base).lighter(150) if not muted else QColor("#6c757d")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF(top + bot))

    def _paint_audio(self, p: QPainter, c: Clip, r: QRectF, body: QRectF) -> None:
        """Wejście/wyjście (przyciemnienie nad krzywą i uchwyty), linia głośności i punkty obwiedni."""
        if r.width() < 40:
            return
        fi, fo = AFX.fade_ticks(c)
        shade = QColor(0, 0, 0, 110)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for length, left in ((fi, True), (fo, False)):
            if length <= 0:
                continue
            fw = ticks_to_s(length) * self.pps
            pts = []
            for i in range(17):
                f = i / 16
                x = r.left() + f * fw if left else r.right() - f * fw
                pts.append(QPointF(x, body.bottom() - math.sin(0.5 * math.pi * f) * body.height()))
            edge_x = r.left() if left else r.right()
            far_x = r.left() + fw if left else r.right() - fw
            poly = [QPointF(edge_x, body.top())] + pts + [QPointF(far_x, body.top())]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(shade)
            p.drawPolygon(QPolygonF(poly))
            p.setPen(QPen(QColor(255, 255, 255, 150), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(QPolygonF(pts))
        # linia głośności (z obwiednią: łamana przez punkty)
        lo = max(r.left(), float(HEADER_W))
        hi = min(r.right(), float(self.width()))
        times = [t for t in KF.kf_times(c, ("volume",)) if 0 <= t <= c.duration]
        line = QColor("#ffd43b") if times else QColor(255, 255, 255, 220)
        outline = QPen(QColor(0, 0, 0, 130), 3.2)        # etap 19: obrys – linia czytelna na fali od dołu
        if times:
            xs = sorted({lo, hi, *[self.t_to_x(c.start + t) for t in times if lo <= self.t_to_x(c.start + t) <= hi]})
            pts = [QPointF(x, self._line_y(body, self._env_value(c, self.x_to_t(x) - c.start))) for x in xs]
            p.setPen(outline)
            p.drawPolyline(QPolygonF(pts))
            p.setPen(QPen(line, 1.3))
            p.drawPolyline(QPolygonF(pts))
            for t in times:
                x = self.t_to_x(c.start + t)
                if x < lo - ENV_R or x > hi + ENV_R:
                    continue
                y = self._line_y(body, self._env_value(c, t))
                sel = self.kf_sel is not None and self.kf_sel[0] == c.uid and abs(self.kf_sel[1] - t) <= 1
                p.setPen(QPen(QColor(0, 0, 0, 200), 1))
                p.setBrush(KF_COLOR if sel else QColor("white"))
                p.drawEllipse(QPointF(x, y), ENV_R, ENV_R)
        else:
            y = self._line_y(body, float(c.props.get("volume", 1.0)))
            p.setPen(outline)
            p.drawLine(QPointF(lo, y), QPointF(hi, y))
            p.setPen(QPen(line, 1.3))
            p.drawLine(QPointF(lo, y), QPointF(hi, y))
        a, b = self._fade_points(c, r)
        for pt in (a, b):
            p.setPen(QPen(QColor(0, 0, 0, 200), 1))
            p.setBrush(QColor("white"))
            p.drawEllipse(pt, FADE_R, FADE_R)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def _paint_anims(self, p: QPainter, c: Clip, r: QRectF) -> None:
        """Strefy wejścia / wyjścia na całej wysokości klipu (nakładka, skośna linia narastania, granica), uchwyty
        długości na pasku tytułu, podpis „Pop 0,50 s” w szerokiej strefie (etap 19) i znaczek animacji „w trakcie”."""
        if not P.has_anim(c):
            return
        di, do = P.anim_spans(c)
        top, bot = r.top(), r.bottom()
        d = self._drag
        active = d["kind"] if d is not None and d["mode"] == "anim" and d["uid"] == c.uid else None
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for span, key in ((di, "anim_in"), (do, "anim_out")):
            if span <= 0:
                continue
            w = min(r.width(), ticks_to_s(span) * self.pps)
            left = key == "anim_in"
            zone = QRectF(r.left(), top, w, r.height()) if left else QRectF(r.right() - w, top, w, r.height())
            p.fillRect(zone, QColor(255, 255, 255, 60 if key == active else 40))
            ramp = [QPointF(zone.left(), bot), QPointF(zone.right(), top + TITLE_H)] if left else \
                [QPointF(zone.left(), top + TITLE_H), QPointF(zone.right(), bot)]
            p.setPen(QPen(QColor(0, 0, 0, 120), 3))
            p.drawLine(*ramp)
            p.setPen(QPen(QColor(255, 255, 255, 220), 1.4))
            p.drawLine(*ramp)
            bx = zone.right() if left else zone.left()
            p.setPen(QPen(QColor(255, 255, 255, 170), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(bx, top + TITLE_H), QPointF(bx, bot))
            if w >= 60:                                  # podpis w szerokiej strefie
                pre = P.PRESETS.get((c.props.get(key) or {}).get("preset", ""))
                text = f"{tr(pre.label) if pre else '?'} {ticks_to_s(span):.2f} s".replace(".", ",")
                gap = FADE_R + 4                         # odstęp od uchwytu na granicy strefy
                lx = max(zone.left(), float(HEADER_W)) + (4 if left else gap)
                rx = zone.right() - (gap if left else 4)
                box = QRectF(lx, top + TITLE_H + 3, max(0.0, rx - lx), 13)
                if box.width() > 20:
                    p.setFont(self._small)
                    text = self._small_fm.elidedText(text, Qt.TextElideMode.ElideRight, int(box.width()))
                    p.setPen(QColor(0, 0, 0, 200))
                    p.drawText(box.translated(1, 1), Qt.AlignmentFlag.AlignVCenter | (
                        Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignRight), text)
                    p.setPen(QColor("white"))
                    p.drawText(box, Qt.AlignmentFlag.AlignVCenter | (
                        Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignRight), text)
        if (c.props.get("anim_loop") or {}).get("preset"):
            p.fillRect(QRectF(r.left(), top + TITLE_H - 2, r.width(), 2), QColor(255, 212, 59, 150))
        if r.width() >= 40:                              # uchwyty (jak wejście / wyjście dźwięku)
            for key, pt in zip(("anim_in", "anim_out"), self._anim_points(c, r)):
                if pt is not None:
                    p.setPen(QPen(QColor(0, 0, 0, 200), 1))
                    p.setBrush(KF_COLOR if key == active else QColor("white"))
                    p.drawEllipse(pt, FADE_R, FADE_R)
        p.restore()

    def _paint_kf(self, p: QPainter, c: Clip, r: QRectF) -> None:
        if c.audio_track is not None:                    # dźwięk: punkty obwiedni na linii głośności
            return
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
        p.fillRect(0, RULER_H, HEADER_W, h - RULER_H, QColor(_th().timeline_bg))
        p.setFont(self._font)
        for row in rows:
            y = self.row_y(row)
            if y > h or y + row.h < RULER_H:
                continue
            r = QRectF(0, y, HEADER_W - 1, row.h - 1)
            p.fillRect(r, QColor(_th().track_header if row.track.kind != "audio" else _th().track_header_audio))
            ghost = row.track.uid == self.ghost
            p.fillRect(QRectF(0, y, 3, row.h - 1), accent if ghost else
                       QColor(CLIP_COLORS["audio" if row.track.kind == "audio" else "video"]))
            p.setPen(accent if ghost else QColor(_th().text))
            name = tr("Nowa ścieżka") if ghost else track_label(self.seq, row.track)
            p.drawText(QRectF(10, y + 4, HEADER_W - 26, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(self._font).elidedText(name, Qt.TextElideMode.ElideRight, HEADER_W - 26))
            bx = 10
            by = y + row.h - 22
            for attr, on_icon, off_icon, tip in HEADER_BUTTONS[row.track.kind]:
                val = bool(getattr(row.track, attr))
                br = QRectF(bx, by, 18, 18)
                if attr == "solo":               # „S” jak w mikserach: żółte, gdy włączone
                    if val:
                        p.fillRect(br, QColor("#ffd43b"))
                    p.setPen(QColor("#1a1a1f") if val else QColor(_th().text_dim))
                    f = QFont(self._font)
                    f.setBold(True)
                    p.setFont(f)
                    p.drawText(br, Qt.AlignmentFlag.AlignCenter, "S")
                    p.setFont(self._font)
                else:
                    if attr in ("hidden", "muted", "locked"):
                        name = off_icon if val else on_icon
                        color = "#ff8787" if (val and attr != "locked") else ("#ffd43b" if val else _th().text_dim)
                    else:                        # głos / muzyka: podświetlone, gdy włączone
                        name, color = on_icon, (accent.name() if val else
                                                ("#5c5f66" if _th().key == "dark" else _th().menu_disabled))
                    if val and attr in ("voice", "music"):
                        bg = QColor(accent)
                        bg.setAlpha(60)
                        p.fillRect(br, bg)
                    p.drawPixmap(int(bx + 1.5), int(by + 1.5), self._icon(name, color))
                self._header_hits.append((br, row.track.uid, attr, tip))
                bx += 24
            if row.track.kind == "audio":
                self._paint_track_volume(p, row, y)
                self._paint_meter(p, row, y)
            p.fillRect(QRectF(0, y + row.h - 1, HEADER_W, 1), QColor(_th().border))
        p.fillRect(HEADER_W - 1, RULER_H, 1, h - RULER_H, QColor(_th().border))
        p.restore()

    def _paint_track_volume(self, p: QPainter, row: Row, y: int) -> None:
        """Suwak głośności ścieżki pod nazwą (−60…+12 dB) z wartością w dB."""
        x0, x1 = 10.0, float(HEADER_W - 66)
        cy = y + 27
        r = QRectF(x0, cy - 4, x1 - x0, 8)
        f = db_frac(row.track.volume)
        p.fillRect(QRectF(x0, cy - 1.5, x1 - x0, 3), QColor(_th().border))
        p.fillRect(QRectF(x0, cy - 1.5, (x1 - x0) * f, 3), QColor("#2f9e44"))
        zx = x0 + (x1 - x0) * db_frac(1.0)                 # kreska 0 dB
        p.fillRect(QRectF(zx, cy - 4, 1, 8), QColor(_th().text_dim))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor(0, 0, 0, 160), 1))
        p.setBrush(QColor("white"))
        p.drawEllipse(QPointF(x0 + (x1 - x0) * f, cy), 4.5, 4.5)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setFont(self._small)
        p.setPen(QColor(_th().text_dim))
        p.drawText(QRectF(x1 + 6, cy - 8, HEADER_W - METER_W - 10 - x1 - 6, 16),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, AFX.format_db(row.track.volume))
        p.setFont(self._font)
        self._vol_hits.append((r, row.track.uid))

    def _paint_meter(self, p: QPainter, row: Row, y: int) -> None:
        """Pionowy wskaźnik poziomu: RMS (pasek) i szczyt (kreska), skala −60…0 dBFS."""
        r = QRectF(HEADER_W - METER_W - 5, y + 4, METER_W, row.h - 9)
        p.fillRect(r, QColor(0, 0, 0, 120))
        peak, rms = self.levels.get(row.track.uid, (0.0, 0.0))

        def h(v):
            if v <= 1e-6:
                return 0.0
            return max(0.0, min(1.0, (20 * math.log10(v) + 60) / 60)) * r.height()
        hr = h(rms)
        if hr > 0:
            db = 20 * math.log10(max(rms, 1e-9))
            col = "#2f9e44" if db < -12 else ("#fab005" if db < -3 else "#fa5252")
            p.fillRect(QRectF(r.x(), r.bottom() - hr, r.width(), hr), QColor(col))
        hp = h(peak)
        if hp > 0:
            p.fillRect(QRectF(r.x(), r.bottom() - hp, r.width(), 2), QColor("#fa5252" if peak >= 0.89 else "white"))

    def set_levels(self, levels: dict | None) -> bool:
        """Poziomy z odtwarzacza (co ok. 30 ms); bez danych wskaźniki opadają. Zwraca, czy coś jeszcze widać."""
        if self.seq is None:
            return False
        alive = False
        for t in self.seq.tracks_of("audio"):
            new = (levels or {}).get(t.uid, (0.0, 0.0))
            old = self.levels.get(t.uid, [0.0, 0.0])
            cur = [max(float(new[0]), old[0] * 0.82), max(float(new[1]), old[1] * 0.75)]
            if cur[0] < 1e-4:
                cur = [0.0, 0.0]
            alive = alive or cur[0] > 0
            self.levels[t.uid] = cur
        self.update(0, RULER_H, HEADER_W, self.height() - RULER_H)
        return alive

    def _paint_ruler(self, p: QPainter, w: int, accent: QColor) -> None:
        p.fillRect(0, 0, w, RULER_H, QColor(_th().ruler_bg))
        p.fillRect(0, RULER_H - 1, w, 1, QColor(_th().border))
        fps = float(self.seq.fps)
        # timecode głowicy w rogu
        p.setFont(self._font)
        p.setPen(QColor(_th().text))
        p.drawText(QRectF(8, 0, HEADER_W - 12, RULER_H), Qt.AlignmentFlag.AlignVCenter,
                   format_ruler(ticks_to_s(self.playhead), fps, True))
        p.save()
        p.setClipRect(HEADER_W, 0, w - HEADER_W, RULER_H)
        self._paint_range(p, 0, RULER_H, accent, 90)
        step, frames = self._ruler_step(fps)
        minor = step / (5 if not frames or step * fps >= 5 else max(1, int(step * fps)))
        t0 = self.scroll_x / self.pps
        t1 = t0 + self.viewport_w() / self.pps
        p.setPen(QColor(_th().text_dim))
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
        for m in self.seq.markers:                       # highlighty (zakresy): pasek z uchwytami na krawędziach
            if not edit.is_range(m):
                continue
            a, b = edit.marker_span(m)
            x0, x1 = self.t_to_x(a), self.t_to_x(b)
            if x1 < HEADER_W - 8 or x0 > w + 8:
                continue
            col = QColor(m.get("color") or edit.MARKER_COLORS[1])
            bar = QRectF(x0, RULER_H - 13, max(2.0, x1 - x0), 9)
            fill = QColor(col)
            fill.setAlpha(110 if not m.get("done") else 55)
            p.setPen(QPen(col, 1))
            p.setBrush(fill)
            p.drawRoundedRect(bar, 2, 2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            for gx in (x0, x1):
                p.drawRect(QRectF(gx - 1.5, RULER_H - 16, 3, 15))
            if m["uid"] in self.marker_sel:              # zaznaczony – jasna ramka wokół paska
                p.setPen(QPen(QColor("#ffffff"), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(bar.adjusted(-1.5, -1.5, 1.5, 1.5), 3, 3)
            if x1 - x0 > 40 and m.get("name"):
                p.setPen(QColor("#101014"))
                p.drawText(bar.adjusted(4, -2, -4, 2), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           p.fontMetrics().elidedText(m["name"], Qt.TextElideMode.ElideRight, int(x1 - x0 - 8)))
            g = min(5.0, max(2.0, (x1 - x0) / 3))
            self._marker_hits.append((QRectF(x0, RULER_H - 16, x1 - x0, 16), m["uid"], "body"))
            self._marker_hits.append((QRectF(x0 - 5, RULER_H - 16, 5 + g, 16), m["uid"], "start"))
            self._marker_hits.append((QRectF(x1 - g, RULER_H - 16, 5 + g, 16), m["uid"], "end"))
        if self.hl_pending is not None:                  # H naciśnięte raz – highlight w trakcie zaznaczania
            x0, x1 = sorted((self.t_to_x(self.hl_pending), self.t_to_x(self.playhead)))
            col = QColor(edit.MARKER_COLORS[1])
            p.setPen(QPen(col, 1, Qt.PenStyle.DashLine))
            fill = QColor(col)
            fill.setAlpha(60)
            p.setBrush(fill)
            p.drawRect(QRectF(x0, RULER_H - 13, max(2.0, x1 - x0), 9))
        for m in self.seq.markers:
            if edit.is_range(m):
                continue
            x = self.t_to_x(int(m["time"]))
            if x < HEADER_W - 8 or x > w + 8:
                continue
            col = QColor(m.get("color") or "#ffd400")
            if m.get("chapter"):                         # rozdział YouTube: chorągiewka na drzewcu
                p.setPen(QPen(col, 1.5))
                p.drawLine(QPointF(x, RULER_H - 17), QPointF(x, RULER_H - 1))
                poly = QPolygonF([QPointF(x, RULER_H - 17), QPointF(x + 10, RULER_H - 17),
                                  QPointF(x + 7, RULER_H - 13.5), QPointF(x + 10, RULER_H - 10), QPointF(x, RULER_H - 10)])
            else:
                poly = QPolygonF([QPointF(x - 5, RULER_H - 14), QPointF(x + 5, RULER_H - 14),
                                  QPointF(x + 5, RULER_H - 6), QPointF(x, RULER_H - 1), QPointF(x - 5, RULER_H - 6)])
            p.setPen(QPen(QColor("#ffffff"), 1.5) if m["uid"] in self.marker_sel else Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawPolygon(poly)
            self._marker_hits.append((QRectF(x - 6, RULER_H - 16, 12, 16), m["uid"], "point"))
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
