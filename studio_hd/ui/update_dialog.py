"""Aktualizacje: sprawdzanie w wątku tła i okno „Dostępna jest nowa wersja”.

``UpdateChecker`` – jeden na okno programu (``MainWindow.updates``): ``check(manual)`` pyta GitHuba w wątku tła
(``update_check.fetch_latest``), wynik przychodzi sygnałem w wątku GUI. ``UpdateDialog`` pokazuje numer wersji,
opis zmian i przyciski „Pobierz instalator” / „Pomiń tę wersję” / „Później”.
"""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout

from studio_hd import APP_NAME, __version__
from studio_hd import update_check as U
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip

log = logging.getLogger("studio_hd.update")


class UpdateChecker(QObject):
    """Sprawdzanie w tle. Sygnały (wątek GUI): ``found(Release, manual)``, ``up_to_date(Release, manual)``,
    ``failed(opis, manual)``. Drugie wywołanie w trakcie sprawdzania tylko dołącza się do bieżącego."""

    found = Signal(object, bool)
    up_to_date = Signal(object, bool)
    failed = Signal(str, bool)
    _done = Signal(object, str)

    def __init__(self, parent=None, fetch=None):
        super().__init__(parent)
        self._fetch = fetch or U.fetch_latest
        self._thread: threading.Thread | None = None
        self._manual = False
        self._done.connect(self._finished)

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def check(self, manual: bool = False) -> None:
        self._manual = self._manual or manual
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._work, name="update-check", daemon=True)
        self._thread.start()

    def _work(self) -> None:
        rel, err = None, ""
        try:
            rel = self._fetch()
        except U.UpdateError as e:
            err = str(e) or "error"
        except Exception as e:  # noqa: BLE001 – sprawdzanie aktualizacji nigdy nie przerywa pracy
            log.exception("Sprawdzanie aktualizacji")
            err = str(e) or type(e).__name__
        try:
            self._done.emit(rel, err)
        except RuntimeError:                       # obiekt usunięty (zamykanie programu)
            pass

    def _finished(self, rel, err: str) -> None:
        self._thread = None
        manual, self._manual = self._manual, False
        if rel is None:
            log.info("Sprawdzanie aktualizacji nie powiodło się: %s", err)
            self.failed.emit(err, manual)
        elif U.is_newer(rel.version):
            log.info("Dostępna nowa wersja %s (bieżąca %s)", rel.version, __version__)
            self.found.emit(rel, manual)
        else:
            self.up_to_date.emit(rel, manual)


def _size_mb(n: int) -> str:
    return f"{n / 1_000_000:.0f} MB" if n else ""


class UpdateDialog(QDialog):
    """Okno nowej wersji. ``choice`` po zamknięciu: ``"download"``, ``"skip"`` albo ``"later"``."""

    def __init__(self, rel: U.Release, parent=None):
        super().__init__(parent)
        self.rel = rel
        self.choice = "later"
        self.setWindowTitle(tr("Aktualizacja {app}").format(app=APP_NAME))
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        self.title = QLabel(tr("Dostępna jest nowa wersja {app} {v}").format(app=APP_NAME, v=rel.version))
        self.title.setStyleSheet("font-size: 15px; font-weight: 600;")
        lay.addWidget(self.title)
        info = tr("Masz wersję {cur}.").format(cur=__version__)
        if rel.published:
            info += " " + tr("Nowa wersja została wydana {date}.").format(date=rel.published)
        self.info = QLabel(info)
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        if rel.notes:
            lay.addWidget(QLabel(tr("Co nowego:")))
            self.notes = QTextBrowser()
            self.notes.setOpenExternalLinks(True)
            self.notes.setMarkdown(rel.notes)
            self.notes.setMinimumHeight(220)
            lay.addWidget(self.notes, 1)
        else:
            self.notes = None
        hint = tr("Pobierz instalator i uruchom go – zaktualizuje program w miejscu. Projekty, biblioteka, "
                  "ustawienia i pobrane modele mowy zostają.")
        self.hint = QLabel(hint)
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)

        row = QHBoxLayout()
        self.b_skip = QPushButton(tr("Pomiń tę wersję"))
        set_tip(self.b_skip, "Pomiń tę wersję")
        self.b_skip.clicked.connect(lambda: self._close("skip"))
        row.addWidget(self.b_skip)
        self.b_page = QPushButton(tr("Strona wydania"))
        set_tip(self.b_page, "Strona wydania")
        self.b_page.clicked.connect(lambda: self._open(self.rel.page_url))
        row.addWidget(self.b_page)
        row.addStretch(1)
        self.b_later = QPushButton(tr("Później"))
        set_tip(self.b_later, "Przypomnij później")
        self.b_later.clicked.connect(lambda: self._close("later"))
        row.addWidget(self.b_later)
        label = tr("Pobierz instalator")
        if rel.installer_size:
            label += f" ({_size_mb(rel.installer_size)})"
        self.b_download = QPushButton(icon("export"), label)
        set_tip(self.b_download, "Pobierz instalator")
        self.b_download.setDefault(True)
        self.b_download.clicked.connect(self._download)
        row.addWidget(self.b_download)
        lay.addLayout(row)

    def _open(self, url: str) -> bool:
        if QDesktopServices.openUrl(QUrl(url)):
            return True
        QGuiApplication.clipboard().setText(url)
        self.hint.setText(tr("Nie udało się otworzyć przeglądarki – link skopiowano do schowka: {url}").format(url=url))
        self.hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return False

    def _download(self) -> None:
        if self._open(self.rel.download_url):
            self._close("download")

    def _close(self, choice: str) -> None:
        self.choice = choice
        self.accept() if choice == "download" else self.reject()
