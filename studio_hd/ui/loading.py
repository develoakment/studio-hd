"""Okno „Wczytywanie projektu” (etap 34): widać, że program działa, kiedy okna głównego jeszcze nie ma.

Po wyborze projektu w oknie powitalnym okno powitalne się zamyka, a okno główne pokazuje się dopiero po wczytaniu
pliku, zbudowaniu Trybu Wideo i pierwszym narysowaniu – kilka sekund bez żadnego okna wyglądało jak zamknięcie
programu. To okno pojawia się od razu (własny przycisk na pasku zadań), pokazuje nazwę projektu, bieżący etap i pasek
postępu, a znika dopiero, gdy okno główne jest narysowane.

Użycie::

    with loading(self, tr("Otwieranie projektu"), "Isaac 23.shd") as lw:
        lw.stage(tr("Wczytywanie pliku projektu…"), 0.1)
        ...
        lw.keep_until_shown(self)      # okno główne jeszcze ukryte – zostań do jego pokazania

``report(tekst, ułamek)`` – etap z dowolnego miejsca (np. budowa Trybu Wideo); bez otwartego okna nic nie robi.
Zagnieżdżone ``loading`` dzielą jedno okno – zamyka je najbardziej zewnętrzne.

Praca idzie w wątku interfejsu (jak dotąd), więc okno odświeża się między etapami: ``repaint()`` (od razu na
ekranie) i – w bezpiecznych miejscach – obsługa zdarzeń bez wejścia użytkownika.
"""
from __future__ import annotations

import time
from contextlib import contextmanager

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from studio_hd.i18n import tr

PUMP_MIN_S = 0.03                # obsługa zdarzeń najwyżej co 30 ms (wywołania z pętli rozpakowywania obrazów)
CLOSE_AFTER_SHOW_MS = 150        # okno główne zdąży się narysować pod spodem

_CURRENT: "LoadingWindow | None" = None


class LoadingWindow(QWidget):
    """Mała karta: ikona i nazwa programu, nagłówek („Otwieranie projektu”), plik, etap, pasek postępu."""

    def __init__(self, parent: QWidget | None = None):
        flags = Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        super().__init__(parent, flags)
        self.setObjectName("LoadingWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        if parent is not None:
            self.setWindowModality(Qt.WindowModality.ApplicationModal)   # okno główne czeka (i tak jest zajęte)
            # okno główne zostaje aktywne – inaczej po zamknięciu karty jego skróty (QAction) nie działały
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedWidth(460)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("LoadingCard")
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 18, 22, 20)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.logo = QLabel()
        ic = QApplication.windowIcon()
        if not ic.isNull():
            self.logo.setPixmap(ic.pixmap(28, 28))
        head.addWidget(self.logo)
        from studio_hd import __version__
        app = QLabel(f"Studio-HD  <span style='font-weight:400'>{__version__}</span>")
        app.setObjectName("LoadingApp")
        head.addWidget(app, 1)
        lay.addLayout(head)
        lay.addSpacing(4)
        self.headline = QLabel()
        self.headline.setObjectName("LoadingHeadline")
        lay.addWidget(self.headline)
        self.name = QLabel()
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.name)
        self.stage_label = QLabel()
        self.stage_label.setObjectName("Dim")
        self.stage_label.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.stage_label)
        lay.addSpacing(2)
        self.bar = QProgressBar()
        self.bar.setObjectName("TaskBar")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setRange(0, 1000)
        lay.addWidget(self.bar)
        self.history: list[tuple[str, float | None]] = []      # etapy po kolei (testy, dziennik)
        self._t_pump = 0.0
        self._suspended = False
        self._closer: _CloseOnShow | None = None

    # ------------------------------------------------------------ API
    def set_title(self, headline: str, name: str = "") -> None:
        self.headline.setText(headline)
        self.setWindowTitle(f"{headline} – Studio-HD")
        fm = self.name.fontMetrics()
        self.name.setText(fm.elidedText(name, Qt.TextElideMode.ElideMiddle, self.width() - 44) if name else "")
        self.name.setVisible(bool(name))

    def stage(self, text: str, frac: float | None = None, pump: bool = True) -> None:
        """Bieżący etap. ``pump=False`` – tylko przerysowanie (wywołujący jest w środku budowy widżetów)."""
        if not self.history or self.history[-1][0] != text:
            self.history.append((text, frac))
        self.stage_label.setText(text)
        if frac is not None:
            self.bar.setValue(max(self.bar.value(), int(1000 * max(0.0, min(1.0, frac)))))   # pasek nie cofa się
        self._suspended = False
        self._show(pump)

    def suspend(self) -> None:
        """Chowa okno na czas pytania / komunikatu (następny etap pokaże je znowu)."""
        self._suspended = True
        self.hide()

    def keep_until_shown(self, owner: QWidget) -> None:
        """Po wyjściu z ``loading``: zostań, dopóki ``owner`` (okno główne) się nie pokaże i nie narysuje."""
        if owner.isVisible():
            return
        self._closer = _CloseOnShow(self, owner)

    # ------------------------------------------------------------ wewnętrzne
    def hideEvent(self, e) -> None:  # noqa: N802 – Qt
        super().hideEvent(e)
        p = self.parentWidget()
        if p is not None and p.isVisible() and QApplication.activeWindow() in (self, None):
            p.activateWindow()                    # aktywność wraca do okna głównego (skróty, fokus)

    def _center(self) -> None:
        self.adjustSize()
        p = self.parentWidget()
        if p is not None and p.isVisible():
            c = p.frameGeometry().center()
        else:
            scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            c = scr.availableGeometry().center() if scr is not None else self.geometry().center()
        self.move(c.x() - self.width() // 2, c.y() - self.height() // 2)

    def _show(self, pump: bool) -> None:
        first = self.isHidden()
        if first:
            self._center()
            self.show()
            self.raise_()
            if self.parentWidget() is None:
                self.activateWindow()             # jedyne okno programu (okno powitalne właśnie zniknęło)
        if first or pump:
            now = time.monotonic()
            if first or now - self._t_pump >= PUMP_MIN_S:
                self._t_pump = now
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        self.repaint()


class _CloseOnShow(QObject):
    """Zamyka okno wczytywania po pokazaniu okna głównego (z małym opóźnieniem – najpierw jego pierwsze rysowanie)."""

    def __init__(self, win: LoadingWindow, owner: QWidget):
        super().__init__(win)
        self.win, self.owner = win, owner
        owner.installEventFilter(self)
        owner.destroyed.connect(win.close)          # okno główne usunięte bez pokazania – nie zostawiaj karty

    def eventFilter(self, obj, e) -> bool:  # noqa: N802 – Qt
        if obj is self.owner and e.type() == QEvent.Type.Show:
            self.owner.removeEventFilter(self)
            QTimer.singleShot(CLOSE_AFTER_SHOW_MS, self.win.close)
        return False


@contextmanager
def loading(parent: QWidget | None, headline: str, name: str = ""):
    """Okno wczytywania na czas bloku. Zagnieżdżone – to samo okno (nagłówek zmienia tylko zewnętrzne)."""
    global _CURRENT
    outer = _CURRENT is None
    if outer:
        _CURRENT = LoadingWindow(parent if parent is not None and parent.isVisible() else None)
        _CURRENT.set_title(headline, name)
    win = _CURRENT
    try:
        yield win
    finally:
        if outer:
            _CURRENT = None
            if win._closer is None or win._suspended:
                if win._closer is not None:
                    win._closer.owner.removeEventFilter(win._closer)
                win.close()


def current() -> LoadingWindow | None:
    return _CURRENT


def report(text: str, frac: float | None = None, pump: bool = True) -> None:
    """Etap dla otwartego okna wczytywania (bez okna – nic)."""
    if _CURRENT is not None:
        _CURRENT.stage(text, frac, pump)


def suspend() -> None:
    if _CURRENT is not None:
        _CURRENT.suspend()
