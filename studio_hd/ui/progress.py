"""Modalne okno postępu dla dłuższych operacji (import, eksport, zapis, usuwanie…).

Użycie::

    with Progress(self, tr("Import do biblioteki"), len(files)) as pr:
        for f in files:
            if not pr.step(Path(f).name):
                break          # użytkownik kliknął „Anuluj”
            ...

Praca odbywa się w wątku interfejsu, a okno odświeża się między krokami, więc nie
trzeba przenosić obiektów Qt do innych wątków. Krótkie operacje (jeden mały plik)
nie migają oknem – pojawia się ono dopiero po ``delay_ms``.
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QProgressDialog, QWidget

from studio_hd.i18n import tr


class Progress:
    def __init__(self, parent: QWidget | None, title: str, total: int = 0, cancellable: bool = True,
                 show_now: bool | None = None, delay_ms: int = 350):
        self.total = max(0, int(total))
        self.n = 0
        self.title = title
        self._cancelled = False
        self._shown = False
        self._t0 = time.monotonic()
        self._delay = delay_ms / 1000
        self.dlg = QProgressDialog(parent)
        self.dlg.setWindowTitle(title)
        self.dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.dlg.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.dlg.setAutoClose(False)
        self.dlg.setAutoReset(False)
        self.dlg.setMinimumWidth(460)
        self.dlg.setMinimumDuration(10_000_000)  # pokazujemy sami (_show), bez wewnętrznego zegara Qt
        self.dlg.setRange(0, self.total)        # total == 0 -> pasek „nieokreślony”
        if cancellable:
            self.dlg.setCancelButtonText(tr("Anuluj"))
        else:
            self.dlg.setCancelButton(None)
        self.dlg.canceled.connect(self._on_cancel)
        self.dlg.setLabelText(title)
        self.dlg.hide()
        if show_now if show_now is not None else self.total >= 2:
            self._show()

    # ------------------------------------------------------------ API
    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def step(self, label: str = "") -> bool:
        """Zgłasza rozpoczęcie kolejnego kroku. Zwraca False, jeśli użytkownik anulował."""
        if self._cancelled:
            return False
        self.n += 1
        if self.total:
            self.dlg.setValue(min(self.n - 1, self.total))
            text = f"{label}\n{tr('Krok')} {self.n} / {self.total}" if label else f"{self.n} / {self.total}"
        else:
            text = label or self.title
        self.dlg.setLabelText(text)
        self._pump()
        return not self._cancelled

    def set_value(self, value: int, label: str = "") -> bool:
        """Postęp ciągły (np. bajty kopiowania przeskalowane do ``total``). Zwraca False po anulowaniu."""
        if self.total:
            self.dlg.setValue(max(0, min(int(value), self.total)))
        if label:
            self.dlg.setLabelText(label)
        self._pump()
        return not self._cancelled

    def set_label(self, label: str) -> None:
        self.dlg.setLabelText(label)
        self._pump()

    def callback(self, label_fn=None):
        """Zwraca funkcję ``(i, total[, name])`` dla kodu w ``core`` (bez zależności od Qt)."""
        def cb(i, total, name=""):
            if total and total != self.total:
                self.total = total
                self.dlg.setRange(0, total)
            self.n = i
            return self.step(label_fn(name) if label_fn else str(name))
        return cb

    def close(self) -> None:
        if self.total:
            self.dlg.setValue(self.total)
        self.dlg.hide()
        self.dlg.deleteLater()

    def __enter__(self) -> "Progress":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------ internals
    def _on_cancel(self) -> None:
        self._cancelled = True

    def _show(self) -> None:
        if not self._shown:
            self._shown = True
            self.dlg.show()
            self.dlg.raise_()
            QApplication.processEvents()

    def _pump(self) -> None:
        if not self._shown and time.monotonic() - self._t0 >= self._delay:
            self._show()
        if self._shown:
            QApplication.processEvents()
