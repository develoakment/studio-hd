"""Aktualizacje: sprawdzanie w wątku tła i okno „Dostępna jest nowa wersja”.

``UpdateChecker`` – jeden na okno programu (``MainWindow.updates``): ``check(manual)`` pyta GitHuba w wątku tła
(``update_check.fetch_update``), wynik przychodzi sygnałem w wątku GUI. ``UpdateDialog`` pokazuje numer wersji,
zmiany od zainstalowanej wersji i przyciski „Aktualizuj” / „Pomiń tę wersję” / „Później”. „Aktualizuj” pobiera
instalator (pasek postępu w oknie); instalację zleca okno główne (``MainWindow._install_update``). Program nie
z instalatora (źródła, kopia folderu) ma w tym miejscu „Pobierz instalator” – pobieranie w przeglądarce.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QTextBrowser,
                               QVBoxLayout)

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
        self._fetch = fetch or U.fetch_update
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
    """Okno nowej wersji. ``choice`` po zamknięciu: ``"install"`` (pobrany instalator w ``installer``),
    ``"download"`` (pobieranie w przeglądarce), ``"skip"`` albo ``"later"``."""

    _progress = Signal(int)
    _done = Signal(object, str)

    def __init__(self, rel: U.Release, parent=None, download=None):
        super().__init__(parent)
        self.rel = rel
        self.choice = "later"
        self.installer: Path | None = None
        self.can_install = U.can_install(rel)
        self._download_fn = download or U.download_installer
        self._cancel: threading.Event | None = None         # trwa pobieranie
        self._progress.connect(self._show_progress)
        self._done.connect(self._downloaded)
        self.setWindowTitle(tr("Aktualizacja {app}").format(app=APP_NAME))
        self.setMinimumWidth(520)
        if rel.notes:
            self.resize(620, 560)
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
        if self.can_install:
            hint = tr("„Aktualizuj” pobierze nową wersję, zamknie program, zainstaluje ją i uruchomi program ponownie. "
                      "O niezapisany projekt najpierw zapyta. Projekty, biblioteka, ustawienia i pobrane modele mowy "
                      "zostają.")
        else:
            hint = tr("Pobierz instalator i uruchom go – zaktualizuje program w miejscu. Projekty, biblioteka, "
                      "ustawienia i pobrane modele mowy zostają.")
        self._hint_text = hint
        self.hint = QLabel(hint)
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        lay.addWidget(self.bar)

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
        self.b_later.clicked.connect(self.reject)
        row.addWidget(self.b_later)
        label = tr("Aktualizuj") if self.can_install else tr("Pobierz instalator")
        if rel.installer_size:
            label += f" ({_size_mb(rel.installer_size)})"
        self.b_download = QPushButton(icon("refresh" if self.can_install else "export"), label)
        set_tip(self.b_download, "Aktualizuj" if self.can_install else "Pobierz instalator")
        self.b_download.setDefault(True)
        self.b_download.clicked.connect(self._start_download if self.can_install else self._download)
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
        self.reject() if choice == "skip" else self.accept()

    # ------------------------------------------------------------ „Aktualizuj”: pobieranie w tle
    def _start_download(self) -> None:
        if self._cancel is not None:
            return
        self._cancel = cancel = threading.Event()
        self.hint.setText(self._hint_text)
        self._set_downloading(True)
        self._show_progress(0)
        threading.Thread(target=self._work, args=(cancel,), name="update-download", daemon=True).start()

    def _work(self, cancel: threading.Event) -> None:
        path, err = None, ""
        try:
            path = self._download_fn(self.rel, self._progress.emit, cancel)
        except Exception as e:  # noqa: BLE001 – błąd pobierania pokazuje okno
            if not cancel.is_set():
                log.warning("Pobieranie aktualizacji nie powiodło się: %s", e)
                err = str(e) or type(e).__name__
        try:
            self._done.emit(path, err)
        except RuntimeError:                       # okno już usunięte
            pass

    def _show_progress(self, done: int) -> None:
        total = max(1, self.rel.installer_size)
        self.bar.setValue(int(1000 * done / total))
        self.bar.setFormat(tr("Pobieranie… {done} z {total}").format(done=f"{done / 1_000_000:.0f}",
                                                                      total=_size_mb(total)))

    def _downloaded(self, path, err: str) -> None:
        cancelled = self._cancel is None or self._cancel.is_set()
        self._cancel = None
        self._set_downloading(False)
        if cancelled:
            return
        if path is None:
            self.hint.setText(tr("Nie udało się pobrać aktualizacji ({err}). Spróbuj ponownie albo pobierz instalator "
                                 "ze strony wydania.").format(err=err))
            return
        self.installer = path
        self._close("install")

    def _set_downloading(self, on: bool) -> None:
        self.hint.setVisible(not on)                # pasek w miejscu podpowiedzi – razem nie mieszczą się w oknie
        self.bar.setVisible(on)
        self.b_skip.setEnabled(not on)
        self.b_download.setEnabled(not on)
        self.b_later.setEnabled(True)
        self.b_later.setText(tr("Anuluj") if on else tr("Później"))
        set_tip(self.b_later, "Przerwij pobieranie aktualizacji" if on else "Przypomnij później")

    def reject(self) -> None:
        """„Później”, Esc i X. W trakcie pobierania tylko je przerywa (pobrana część zostaje do wznowienia)."""
        if self._cancel is not None:
            self._cancel.set()
            self.b_later.setEnabled(False)
            return
        super().reject()
