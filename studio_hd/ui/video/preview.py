"""Podgląd sekwencji i pasek transportu (odtwórz, klatka, czas, jakość, pełny ekran)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QToolButton, QWidget

from studio_hd.i18n import tr
from studio_hd.ui import theme as _theme
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.video.timeline import ticks_to_timecode

QUALITIES = [("Pełna", 1.0), ("½", 0.5), ("¼", 0.25)]


class PreviewWidget(QWidget):
    """Wyświetla ostatnią klatkę w proporcjach sekwencji (czarne tło wokół)."""

    double_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(240, 135)
        self.image: QImage | None = None
        self.aspect = 16 / 9
        self.overlay = None                      # funkcja(painter) – uchwyty edycji klipów (PreviewEditor)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        _theme.notifier.changed.connect(self.update)

    def set_aspect(self, w: int, h: int) -> None:
        self.aspect = w / max(1, h)
        self.update()

    def set_image(self, img: QImage | None) -> None:
        self.image = img
        self.update()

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
    fullscreen = Signal()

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
        lay.addStretch(1)
        self.quality = QComboBox()
        for label, v in QUALITIES:
            self.quality.addItem(tr(label), v)
        self.quality.setCurrentIndex(1)
        set_tip(self.quality, "Jakość podglądu")
        self.quality.currentIndexChanged.connect(lambda i: self.quality_changed.emit(self.quality.itemData(i)))
        lay.addWidget(self.quality)
        self.b_full = btn("fullscreen", "Pełny ekran", self.fullscreen.emit)

    def set_playing(self, playing: bool) -> None:
        self.b_play.setIcon(icon("pause" if playing else "play"))

    def set_time(self, t: int, duration: int, fps) -> None:
        self.time_label.setText(ticks_to_timecode(t, fps))
        self.dur_label.setText("/ " + ticks_to_timecode(duration, fps))
