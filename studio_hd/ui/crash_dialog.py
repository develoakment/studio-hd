"""Okno z informacją o błędzie: kod, opis, raport do skopiowania i dostęp do logów."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout)

from studio_hd import APP_NAME
from studio_hd.diagnostics import open_folder
from studio_hd.i18n import tr

# rodzaje okna
STARTUP = "startup"    # program nie mógł się uruchomić
CRASH = "runtime"      # program został zamknięty przez awarię
PREVIOUS = "previous"  # awaria poprzedniego uruchomienia wykryta przy starcie
ERROR = "error"        # błąd, po którym można pracować dalej


class CrashDialog(QDialog):
    def __init__(self, mode: str, code: str, message: str, report: str, folder: str, parent=None):
        super().__init__(parent)
        self.choice = "close"
        self._report = report
        self._folder = folder
        titles = {
            STARTUP: tr("Nie można uruchomić programu"),
            CRASH: tr("Program uległ awarii"),
            PREVIOUS: tr("Poprzednie uruchomienie zakończyło się awarią"),
            ERROR: tr("Wystąpił nieoczekiwany błąd"),
        }
        intros = {
            STARTUP: tr("Studio-HD nie mogło się uruchomić z powodu poniższego błędu."),
            CRASH: tr("Studio-HD zostało nieoczekiwanie zamknięte z powodu poniższego błędu. "
                      "Ostatni autozapis projektu zostanie zaproponowany do odzyskania po ponownym uruchomieniu."),
            PREVIOUS: tr("Przy poprzednim uruchomieniu Studio-HD zostało nieoczekiwanie zamknięte. "
                         "Jeśli projekt miał autozapis, możesz go odzyskać z ekranu startowego."),
            ERROR: tr("Operacja nie powiodła się z powodu błędu w programie. Możesz kontynuować pracę, "
                      "ale zalecamy zapisać projekt."),
        }
        self.setWindowTitle(f"{APP_NAME} – {titles[mode]}")
        self.setMinimumWidth(640)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        head = QLabel(f"<h3 style='margin:0'>{titles[mode]}</h3>")
        lay.addWidget(head)
        intro = QLabel(intros[mode])
        intro.setWordWrap(True)
        lay.addWidget(intro)

        box = QLabel(f"{tr('Kod błędu')}: <b style='font-size:15px'>{code}</b><br>{_esc(message)}")
        box.setWordWrap(True)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.setStyleSheet("background: rgba(255,90,90,0.12); border: 1px solid rgba(255,90,90,0.45);"
                          "border-radius: 8px; padding: 10px;")
        box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        lay.addWidget(box)

        logs = QLabel(f"{tr('Logi i raport')}:<br><a href='#' style='color:#9db4ff'>{_esc(folder)}</a>")
        logs.setToolTip(tr("Otwórz folder z logami"))
        logs.linkActivated.connect(lambda _l: open_folder(self._folder))
        lay.addWidget(logs)
        hint = QLabel(tr("Zgłaszając problem, dołącz kod błędu i raport (przycisk „Kopiuj raport”)."))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #9a9aab;")
        lay.addWidget(hint)

        self.details = QPlainTextEdit(report)
        self.details.setReadOnly(True)
        self.details.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.details.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.details.setMinimumHeight(260)
        self.details.setVisible(False)
        lay.addWidget(self.details, 1)

        row = QHBoxLayout()
        self.b_details = QPushButton(tr("Pokaż szczegóły"))
        self.b_details.clicked.connect(self._toggle_details)
        row.addWidget(self.b_details)
        b_copy = QPushButton(tr("Kopiuj raport"))
        b_copy.clicked.connect(lambda: self._copy(b_copy))
        row.addWidget(b_copy)
        b_folder = QPushButton(tr("Otwórz folder z logami"))
        b_folder.clicked.connect(lambda: open_folder(self._folder))
        row.addWidget(b_folder)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addStretch(1)
        if mode in (STARTUP, CRASH):
            b_restart = QPushButton(tr("Spróbuj ponownie") if mode == STARTUP else tr("Uruchom ponownie"))
            b_restart.setObjectName("Primary")
            b_restart.clicked.connect(lambda: self._done("restart"))
            row.addWidget(b_restart)
        b_close = QPushButton(tr("Kontynuuj") if mode in (ERROR, PREVIOUS) else tr("Zamknij"))
        if mode in (ERROR, PREVIOUS):
            b_close.setObjectName("Primary")
        b_close.clicked.connect(lambda: self._done("close"))
        row.addWidget(b_close)
        b_close.setDefault(True)
        lay.addLayout(row)
        for b in self.findChildren(QPushButton):
            b.setMinimumWidth(b.fontMetrics().horizontalAdvance(b.text()) + 40)

    def _toggle_details(self):
        on = not self.details.isVisible()
        self.details.setVisible(on)
        self.b_details.setText(tr("Ukryj szczegóły") if on else tr("Pokaż szczegóły"))
        self.adjustSize()

    def _copy(self, btn: QPushButton):
        QGuiApplication.clipboard().setText(self._report)
        btn.setText(tr("Skopiowano ✓"))

    def _done(self, choice: str):
        self.choice = choice
        self.accept()


def _esc(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("\n", "<br>"))


def show_crash_dialog(mode: str, crash: dict, report: str, parent=None) -> str:
    dlg = CrashDialog(mode, crash["code"], crash["message"], report, str(Path(crash["dir"])), parent)
    dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, parent is None)
    dlg.raise_()
    dlg.activateWindow()
    dlg.exec()
    return dlg.choice
