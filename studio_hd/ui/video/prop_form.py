"""Wspólne elementy stron Właściwości klipu (etap 16, układ jak w Filmorze): formularz z etykietami wyrównanymi do
prawej w stałej kolumnie i nagłówkami sekcji, pokrętło panoramy, pionowy wskaźnik poziomu, suwak głośności w dB
(skala linii głośności z osi czasu) i suwak prędkości w skali logarytmicznej."""
from __future__ import annotations

import math

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QDial, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QLayout, QSizePolicy,
                               QSlider, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip
from studio_hd.video import audiofx as AFX

LABEL_W = 118                    # kolumna etykiet formularza


def spin(mn: float, mx: float, step: float = 1.0, decimals: int = 0, suffix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(mn, mx)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


class FrameSpin(QDoubleSpinBox):
    """Czas w sekundach z dwoma miejscami po przecinku, krok strzałką = 1 klatka sekwencji (etap 19).

    Wartość zawsze odpowiada pełnej liczbie klatek (``frames()``): wpisane 0,53 s przy 60 kl/s → 32 klatki. Krok liczy
    klatki dokładnie (nie przez zaokrąglone sekundy), więc przy 60 kl/s żadna klatka nie jest pomijana."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDecimals(2)
        self.setSuffix(" s")
        self.setKeyboardTracking(False)
        self.fps = 30.0
        self._frames = 1
        self._max_frames = 10 ** 7
        self.set_fps(30.0)

    def set_fps(self, fps) -> None:
        self.fps = max(1.0, float(fps))
        self.setSingleStep(1.0 / self.fps)
        self.setMinimum(0.01)

    def set_max_frames(self, n: int) -> None:
        self._max_frames = max(1, int(n))
        self.setMaximum(max(0.01, self._max_frames / self.fps + 0.004))

    def set_frames(self, n: int) -> None:
        self._frames = max(1, min(int(n), self._max_frames))
        self.setValue(self._frames / self.fps)

    def frames(self) -> int:
        """Liczba klatek: dokładna po kroku strzałką / ``set_frames``, po wpisaniu – najbliższa wpisanym sekundom."""
        if abs(self._frames / self.fps - self.value()) <= 0.00501:
            return self._frames
        self._frames = max(1, min(int(round(self.value() * self.fps)), self._max_frames))
        return self._frames

    def stepBy(self, steps: int) -> None:
        self.set_frames(self.frames() + steps)


def hint(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setObjectName("Dim")
    return lab


class PropForm(QWidget):
    """Formularz: [etykieta → pole] w wierszach, opcjonalnie dwie pary w wierszu; nagłówki sekcji z linią."""

    def __init__(self, parent=None, columns: int = 1):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(12, 8, 12, 8)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(7)
        self.grid.setColumnMinimumWidth(0, LABEL_W)
        self.grid.setColumnStretch(1, 1)
        if columns == 2:
            self.grid.setColumnMinimumWidth(2, 70)
            self.grid.setColumnStretch(3, 1)
        self.columns = columns
        self.row_n = 0
        self.sections: dict[str, list[QWidget]] = {}
        self._cur: list[QWidget] | None = None

    def _track(self, *ws) -> None:
        if self._cur is not None:
            self._cur.extend(w for w in ws if w is not None)

    @staticmethod
    def _wrap(w) -> QWidget:
        if isinstance(w, QLayout):
            box = QWidget()
            w.setContentsMargins(0, 0, 0, 0)
            box.setLayout(w)
            return box
        return w

    def section(self, title: str, key: str | None = None) -> QWidget:
        """Nagłówek sekcji („Przekształcenie”, „Kadrowanie”…); ``key`` – grupa wierszy do chowania."""
        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 8 if self.row_n else 0, 0, 2)
        lab = QLabel(title)
        lab.setObjectName("SubHeading")
        lab.setStyleSheet("font-weight:600;")
        hl.addWidget(lab)
        line = QWidget()
        line.setFixedHeight(1)
        line.setObjectName("Line")
        line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        hl.addWidget(line, 1)
        self.grid.addWidget(head, self.row_n, 0, 1, 2 * self.columns)
        self.row_n += 1
        self._cur = self.sections.setdefault(key or title, [])
        self._track(head)
        return head

    def _label(self, text: str) -> QLabel | None:
        if not text:
            return None
        lab = QLabel(text)
        lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lab.setObjectName("Dim")
        return lab

    def row(self, label: str, w) -> QWidget:
        """Etykieta po lewej (do prawej), pole na całą resztę szerokości."""
        w = self._wrap(w)
        lab = self._label(label)
        if lab is not None:
            self.grid.addWidget(lab, self.row_n, 0)
            w.setProperty("form_label", lab)
        self.grid.addWidget(w, self.row_n, 1, 1, 2 * self.columns - 1)
        self.row_n += 1
        self._track(lab, w)
        return w

    def row2(self, l1: str, w1, l2: str, w2) -> tuple[QWidget, QWidget]:
        """Dwie pary w jednym wierszu (formularz dwukolumnowy)."""
        if self.columns < 2:
            return self.row(l1, w1), self.row(l2, w2)
        w1, w2 = self._wrap(w1), self._wrap(w2)
        a, b = self._label(l1), self._label(l2)
        if a is not None:
            self.grid.addWidget(a, self.row_n, 0)
        self.grid.addWidget(w1, self.row_n, 1)
        if b is not None:
            self.grid.addWidget(b, self.row_n, 2)
        self.grid.addWidget(w2, self.row_n, 3)
        self.row_n += 1
        self._track(a, w1, b, w2)
        return w1, w2

    def full(self, w) -> QWidget:
        w = self._wrap(w)
        self.grid.addWidget(w, self.row_n, 0, 1, 2 * self.columns)
        self.row_n += 1
        self._track(w)
        return w

    def end(self) -> None:
        self.grid.setRowStretch(self.row_n, 1)

    def show_section(self, key: str, on: bool) -> None:
        for w in self.sections.get(key, []):
            w.setVisible(on)


# ---------------------------------------------------------------- pokrętło panoramy

class _Dial(QDial):
    reset = Signal()

    def mouseDoubleClickEvent(self, e):
        self.reset.emit()
        e.accept()


class PanDial(QWidget):
    """Pokrętło panoramy L–R (−100…100), dwuklik = środek, pole wartości pod spodem."""

    value_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(2)
        left, right = QLabel(tr("L")), QLabel(tr("P"))
        for lab in (left, right):
            lab.setObjectName("Dim")
        self.dial = _Dial()
        self.dial.setRange(-100, 100)
        self.dial.setNotchesVisible(True)
        self.dial.setNotchTarget(10)
        self.dial.setWrapping(False)
        self.dial.setFixedSize(64, 64)
        self.dial.reset.connect(lambda: self.spin.setValue(0))
        row.addWidget(left, 0, Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self.dial)
        row.addWidget(right, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(row)
        self.spin = spin(-100, 100, 1, 0)
        self.spin.setFixedWidth(64)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.spin, 0, Qt.AlignmentFlag.AlignHCenter)
        self._block = False
        self.dial.valueChanged.connect(self._from_dial)
        self.spin.valueChanged.connect(self._from_spin)

    def _from_dial(self, v: int) -> None:
        if self._block:
            return
        self._block = True
        self.spin.setValue(v)
        self._block = False
        self.value_changed.emit(float(v))

    def _from_spin(self, v: float) -> None:
        if self._block:
            return
        self._block = True
        self.dial.setValue(int(round(v)))
        self._block = False
        self.value_changed.emit(float(v))

    def value(self) -> float:
        return self.spin.value()

    def set_value(self, v: float) -> None:
        self._block = True
        self.spin.setValue(float(v))
        self.dial.setValue(int(round(v)))
        self._block = False


# ---------------------------------------------------------------- wskaźnik poziomu

class LevelMeter(QWidget):
    """Pionowy wskaźnik poziomu (szczyt i RMS, liniowo 0–1) w skali dB od −60 do 0."""

    LO = -60.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.peak = self.rms = 0.0
        self.setFixedWidth(26)
        self.setMinimumHeight(110)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    @classmethod
    def frac(cls, v: float) -> float:
        if v <= 1e-6:
            return 0.0
        return max(0.0, min(1.0, (20 * math.log10(v) - cls.LO) / -cls.LO))

    def set_levels(self, peak: float, rms: float) -> None:
        if (peak, rms) != (self.peak, self.rms):
            self.peak, self.rms = float(peak), float(rms)
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(6, 2, -6, -2)
        p.fillRect(r, QColor("#15151a"))
        for frac, color in ((self.frac(self.rms), "#2f9e44"), (self.frac(self.peak), "#69db7c")):
            if frac <= 0:
                continue
            h = r.height() * frac
            bar = QRectF(r.left(), r.bottom() - h, r.width(), h)
            p.fillRect(bar if color == "#2f9e44" else QRectF(bar.left(), bar.top(), bar.width(), 2), QColor(color))
        p.setPen(QColor("#4a4a58"))
        for db in (-6, -12, -24, -48):                       # podziałka
            y = r.bottom() - r.height() * (db - self.LO) / -self.LO
            p.drawLine(int(r.left() - 4), int(y), int(r.left() - 1), int(y))
        if self.peak >= 0.99:                                # przesterowanie
            p.fillRect(QRectF(r.left(), r.top(), r.width(), 4), QColor("#fa5252"))
        p.end()


# ---------------------------------------------------------------- głośność w dB

class DbControl(QObject):
    """Suwak głośności w skali linii głośności osi czasu (``db_frac`` / ``frac_gain``) + pole w dB.

    Pole (``spin``) i suwak (``slider``) są osobnymi widżetami – strona Dźwięk kładzie je w różnych miejscach."""

    value_changed = Signal(float)                    # dB (AFX.SILENT_DB = cisza)

    STEPS = 1000

    def __init__(self, parent=None):
        super().__init__(parent)
        from studio_hd.ui.video.timeline_view import db_frac, frac_gain
        self._db_frac, self._frac_gain = db_frac, frac_gain
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self.STEPS)
        self.spin = spin(AFX.SILENT_DB, AFX.MAX_DB, 0.5, 1, " dB")
        self.spin.setSpecialValueText("−∞ dB")
        self.spin.setFixedWidth(76)
        self._block = False
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)

    def _from_slider(self, v: int) -> None:
        if self._block:
            return
        g = self._frac_gain(v / self.STEPS)
        db = AFX.ui_db(g)
        self._block = True
        self.spin.setValue(db)
        self._block = False
        self.value_changed.emit(self.spin.value())

    def _from_spin(self, db: float) -> None:
        if self._block:
            return
        self._block = True
        self.slider.setValue(int(round(self._db_frac(AFX.from_ui_db(db)) * self.STEPS)))
        self._block = False
        self.value_changed.emit(db)

    def value(self) -> float:
        return self.spin.value()

    def set_value(self, db: float) -> None:
        self._block = True
        self.spin.setValue(float(db))
        self.slider.setValue(int(round(self._db_frac(AFX.from_ui_db(float(db))) * self.STEPS)))
        self._block = False


# ---------------------------------------------------------------- prędkość (skala logarytmiczna)

class SpeedSlider(QWidget):
    """„Stała prędkość” jak w Filmorze: suwak logarytmiczny ``lo``–``hi`` (1× w środku) i pole „×”."""

    value_changed = Signal(float)
    STEPS = 1000

    def __init__(self, lo: float, hi: float, parent=None):
        super().__init__(parent)
        self.lo, self.hi = float(lo), float(hi)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self.STEPS)
        self.spin = spin(lo, hi, 0.05, 2, " ×")
        self.spin.setFixedWidth(76)
        lay.addWidget(QLabel(tr("Wolniej")))
        lay.addWidget(self.slider, 1)
        lay.addWidget(QLabel(tr("Szybciej")))
        lay.addWidget(self.spin)
        for i in (0, 2):
            lay.itemAt(i).widget().setObjectName("Dim")
        self._block = False
        self.slider.valueChanged.connect(self._from_slider)
        self.slider.sliderReleased.connect(lambda: self.value_changed.emit(self.spin.value()))
        self.spin.valueChanged.connect(self._from_spin)

    def to_pos(self, sp: float) -> int:
        sp = max(self.lo, min(self.hi, sp))
        return int(round(self.STEPS * math.log(sp / self.lo) / math.log(self.hi / self.lo)))

    def to_speed(self, pos: int) -> float:
        sp = self.lo * (self.hi / self.lo) ** (pos / self.STEPS)
        return round(sp, 2 if sp < 10 else 1)

    def _from_slider(self, v: int) -> None:
        if self._block:
            return
        self._block = True
        self.spin.setValue(self.to_speed(v))
        self._block = False
        if not self.slider.isSliderDown():           # przeciąganie – zmiana dopiero po puszczeniu
            self.value_changed.emit(self.spin.value())

    def _from_spin(self, v: float) -> None:
        if self._block:
            return
        self._block = True
        self.slider.setValue(self.to_pos(v))
        self._block = False
        self.value_changed.emit(v)

    def value(self) -> float:
        return self.spin.value()

    def set_value(self, sp: float) -> None:
        self._block = True
        self.spin.setValue(float(sp))
        self.slider.setValue(self.to_pos(float(sp)))
        self._block = False

    def set_tips(self, key: str) -> None:
        set_tip(self.slider, key)
        set_tip(self.spin, key)


# ---------------------------------------------------------------- strona Właściwości

class Ctx:
    """Co pokazuje panel: klip obrazu (albo None), klipy dźwięku (połączone / zaznaczone), zaznaczone przejście.
    ``group`` (etap 35) – kilka zaznaczonych klipów obrazu naraz (np. film + napisy): tylko zakładka Prędkość."""

    def __init__(self, visual=None, audio=None, trans: str | None = None, group=None):
        self.visual = visual
        self.audio = list(audio or [])
        self.trans = trans
        self.group = list(group or [])


class Page(QWidget):
    """Zakładka Właściwości: ``applies_to(ctx)`` – czy jest dla tego zaznaczenia, ``load(ctx)`` – wartości pól,
    ``refresh_time()`` – pola zależne od głowicy (klatki kluczowe), ``reset()`` – klucze tej zakładki do domyślnych
    jednym krokiem cofania („Resetuj: <zakładka>”)."""

    key = ""
    label = ""
    can_reset = True

    def __init__(self, ins, parent=None):
        super().__init__(parent)
        self.ins = ins
        self.ws = ins.ws
        self._loading = False

    # -- interfejs
    def applies_to(self, ctx: Ctx) -> bool:
        return ctx.visual is not None and ctx.trans is None

    def load(self, ctx: Ctx) -> None:
        pass

    def refresh_time(self) -> None:
        pass

    def reset_uids(self) -> list[str]:
        return [self.ins.uid] if self.ins.uid else []

    def reset_clip(self, c) -> None:
        pass

    def reset(self) -> bool:
        uids = self.reset_uids()
        if not self.can_reset or not uids or self.ws.doc is None:
            return False
        from studio_hd.video import edit

        def fn():
            for u in uids:
                c = edit.find_clip(self.ws.seq, u)[1]
                if c is not None:
                    self.reset_clip(c)
        self.ws.doc.edit(tr("Resetuj: {tab}").format(tab=tr(self.label)), fn)
        return True

    # -- pomocnicze
    def clip(self):
        return self.ins.clip()

    def _trel(self, c) -> int:
        """Czas głowicy względem początku klipu (w granicach klipu)."""
        return max(0, min(self.ws._t() - c.start, c.duration - 1))

    def _tol(self) -> int:
        from studio_hd.video.timeline import frame_ticks
        return int(frame_ticks(self.ws.seq.fps)) // 2

    def _edit(self, key: str, fn, text: str = "Właściwości klipu", merge: bool = True) -> None:
        """Zmiana klipu obrazu; pola liczbowe łączą się w jeden wpis cofania (klucz ``<uid>:<key>``)."""
        if self._loading or self.ins.uid is None or self.ws.doc is None:
            return
        from studio_hd.video import edit
        uid = self.ins.uid

        def run():
            c = edit.find_clip(self.ws.seq, uid)[1]
            if c is not None:
                fn(c)
        if merge:
            self.ws.doc.edit_merge(tr(text), f"{uid}:{key}", run)
        else:
            self.ws.doc.edit(tr(text), run)
