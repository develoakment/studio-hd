"""Podgląd sekwencji i pasek transportu (odtwórz, klatka, czas, jakość, pełny ekran)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QMenu, QToolButton, QWidget

from studio_hd.i18n import language, tr
from studio_hd.ui import theme as _theme
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.video.playback import RATES, nearest_rate, rate_label
from studio_hd.video.timeline import ticks_to_timecode

QUALITIES = [("Pełna", 1.0), ("½", 0.5), ("¼", 0.25)]
PLAY_RATE_KEY = "video/play_rate"            # etap 18: pamiętana prędkość podglądu


def play_rate(settings) -> float:
    """Zapamiętana prędkość podglądu (najbliższa z ``RATES``; brak / zła wartość = 1×)."""
    return nearest_rate(settings.value(PLAY_RATE_KEY, 1.0) if settings is not None else 1.0)


class PreviewWidget(QWidget):
    """Wyświetla ostatnią klatkę w proporcjach sekwencji (czarne tło wokół)."""

    double_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(240, 135)
        self.image: QImage | None = None
        self.aspect = 16 / 9
        self.overlay = None                      # funkcja(painter) – uchwyty edycji klipów (PreviewEditor)
        self.rec_badge: str | None = None        # etap 28: „● REC 0:12” w rogu kadru (nie trafia do eksportu)
        self.countdown: int | None = None        # etap 28: odliczanie 3-2-1 przed nagraniem
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        _theme.notifier.changed.connect(self.update)

    def set_aspect(self, w: int, h: int) -> None:
        self.aspect = w / max(1, h)
        self.update()

    def set_image(self, img: QImage | None) -> None:
        self.image = img
        self.update()

    def set_rec_badge(self, text: str | None) -> None:
        if text != self.rec_badge:
            self.rec_badge = text
            self.update()

    def set_countdown(self, n: int | None) -> None:
        if n != self.countdown:
            self.countdown = n
            self.update()

    def _paint_rec(self, p: QPainter, r: QRectF) -> None:
        """Nagrywanie głosu: dioda REC w lewym górnym rogu kadru i duża cyfra odliczania."""
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.rec_badge:
            f = QFont(self.font())
            f.setBold(True)
            f.setPixelSize(max(11, int(r.height() * 0.045)))
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(self.rec_badge) + 16
            box = QRectF(r.left() + 10, r.top() + 10, tw, p.fontMetrics().height() + 8)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(QColor("#ff4d4f"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.rec_badge)
        if self.countdown:
            d = min(r.width(), r.height()) * 0.38
            c = QRectF(r.center().x() - d / 2, r.center().y() - d / 2, d, d)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 160))
            p.drawEllipse(c)
            f = QFont(self.font())
            f.setBold(True)
            f.setPixelSize(max(16, int(d * 0.6)))
            p.setFont(f)
            p.setPen(QColor("white"))
            p.drawText(c, Qt.AlignmentFlag.AlignCenter, str(self.countdown))
        p.restore()

    def frame_rect(self) -> QRectF:
        w, h = self.width(), self.height()
        fw = min(w, h * self.aspect)
        fh = fw / self.aspect
        return QRectF((w - fw) / 2, (h - fh) / 2, fw, fh)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(_theme.current().preview_bg))
        r = self.frame_rect()
        p.fillRect(r, QColor("black"))
        if self.image is not None and not self.image.isNull():
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawImage(r, self.image)
        if self.overlay is not None:
            self.overlay(p)
        if self.rec_badge or self.countdown:
            self._paint_rec(p, r)

    def mouseDoubleClickEvent(self, _e):
        self.double_clicked.emit()


class FullscreenPreview(PreviewWidget):
    """Podgląd na cały ekran. Klawisze wracają do obszaru roboczego (Spacja, J/K/L, strzałki działają dalej)."""

    key_pressed = Signal(object)
    closed = Signal()

    def __init__(self):
        super().__init__(None)
        self.setWindowTitle(tr("Podgląd"))
        self.setCursor(Qt.CursorShape.BlankCursor)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape or (e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                                             and e.modifiers() & Qt.KeyboardModifier.AltModifier):
            self.close()
            return
        self.key_pressed.emit(e)

    def mouseDoubleClickEvent(self, _e):
        self.close()

    def closeEvent(self, e):
        self.closed.emit()
        super().closeEvent(e)


class TransportBar(QWidget):
    play_toggled = Signal()
    step = Signal(int)
    go_start = Signal()
    go_end = Signal()
    quality_changed = Signal(float)
    rate_changed = Signal(float)                 # etap 18: wybór z menu prędkości
    fullscreen = Signal()
    record_toggled = Signal()                    # etap 28: ● nagraj głos / zatrzymaj

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(4)
        self.time_label = QLabel("00:00:00:00")
        self.time_label.setObjectName("TimeLabel")             # wygląd w theme.qss (etap 17)
        self.dur_label = QLabel("/ 00:00:00:00")
        self.dur_label.setObjectName("DurLabel")
        lay.addWidget(self.time_label)
        lay.addWidget(self.dur_label)
        lay.addStretch(1)

        def btn(ic: str, tip: str, sig) -> QToolButton:
            b = QToolButton()
            b.setIcon(icon(ic))
            b.setAutoRaise(True)
            set_tip(b, tip)
            b.clicked.connect(sig)
            lay.addWidget(b)
            return b
        self.b_start = btn("to_start", "Na początek", self.go_start.emit)
        self.b_back = btn("step_back", "Poprzednia klatka", lambda: self.step.emit(-1))
        self.b_play = btn("play", "Odtwórz / pauza", self.play_toggled.emit)
        self.b_play.setIconSize(self.b_play.iconSize() * 1.3)
        self.b_fwd = btn("step_fwd", "Następna klatka", lambda: self.step.emit(1))
        self.b_end = btn("to_end", "Na koniec", self.go_end.emit)
        self.b_rec = btn("record", "Nagraj głos", self.record_toggled.emit)      # etap 28
        self.b_rec.setIcon(icon("record", "#ff4d4f"))
        self.rec_label = QLabel("")
        _theme.set_role(self.rec_label, "Warn")
        self.rec_label.setVisible(False)
        lay.addWidget(self.rec_label)
        self.recording = False
        lay.addStretch(1)
        # etap 18: prędkość podglądu (Spacja / Odtwórz) – „1×” z menu RATES
        self.rate = 1.0
        self.b_rate = QToolButton()
        self.b_rate.setObjectName("RateBtn")
        self.b_rate.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.b_rate.setAutoRaise(True)
        set_tip(self.b_rate, "Prędkość odtwarzania")
        self.rate_menu = QMenu(self.b_rate)
        self.rate_group = QActionGroup(self.rate_menu)
        self.rate_actions: dict[float, QAction] = {}
        for r in RATES:
            a = QAction(self.rate_menu)
            a.setCheckable(True)
            a.setData(r)
            a.triggered.connect(lambda _on=False, r=r: self.rate_changed.emit(r))
            self.rate_group.addAction(a)
            self.rate_menu.addAction(a)
            self.rate_actions[r] = a
        self.rate_menu.aboutToShow.connect(self._label_rates)
        self.b_rate.setMenu(self.rate_menu)
        lay.addWidget(self.b_rate)
        self.set_rate(1.0)
        self.quality = QComboBox()
        for label, v in QUALITIES:
            self.quality.addItem(tr(label), v)
        self.quality.setCurrentIndex(1)
        set_tip(self.quality, "Jakość podglądu")
        self.quality.currentIndexChanged.connect(lambda i: self.quality_changed.emit(self.quality.itemData(i)))
        lay.addWidget(self.quality)
        self.b_full = btn("fullscreen", "Pełny ekran", self.fullscreen.emit)

    def _label_rates(self) -> None:
        comma = language() == "pl"
        for r, a in self.rate_actions.items():
            a.setText(rate_label(r, comma) + ("   " + tr("(normalna)") if r == 1.0 else ""))

    def set_rate(self, rate: float) -> None:
        """Pokazuje wybraną prędkość (bez sygnału); ≠ 1× – wyróżniona kolorem akcentu."""
        self.rate = nearest_rate(rate)
        self.b_rate.setText(rate_label(self.rate, language() == "pl"))
        self.rate_actions[self.rate].setChecked(True)
        self._label_rates()
        _theme.set_role(self.b_rate, "RateBtn" if self.rate == 1.0 else "RateBtnOn")

    def set_recording(self, on: bool, countdown: bool = False, text: str = "") -> None:
        """● czerwony w spoczynku, ■ w trakcie nagrywania (i odliczania) z czasem obok."""
        busy = on or countdown
        if busy != self.recording:
            self.recording = busy
            self.b_rec.setIcon(icon("stop" if busy else "record", "#ff4d4f"))
            set_tip(self.b_rec, "Zatrzymaj nagrywanie" if busy else "Nagraj głos")
        self.rec_label.setText(("● " + text) if on and text else (tr("Odliczanie…") if countdown else ""))
        self.rec_label.setVisible(busy)

    def set_playing(self, playing: bool) -> None:
        self.b_play.setIcon(icon("pause" if playing else "play"))

    def set_time(self, t: int, duration: int, fps) -> None:
        self.time_label.setText(ticks_to_timecode(t, fps))
        self.dur_label.setText("/ " + ticks_to_timecode(duration, fps))
