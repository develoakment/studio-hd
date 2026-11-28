"""Przycisk pipety przy polu koloru Trybu Wideo (etap 21): kolor z podglądu.

``PickButton`` włącza tryb pipety na podglądzie (``ws.start_color_pick``); wciśnięty, dopóki tryb trwa. Kolor
klucza (``clip_uid``) próbkuje sam klip bez kluczowania, pozostałe pola – widoczną klatkę."""
from __future__ import annotations

from PySide6.QtWidgets import QToolButton
from shiboken6 import isValid

from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip


class PickButton(QToolButton):
    def __init__(self, ws, on_pick, clip_uid=None, tip: str = "Pobierz kolor z podglądu", parent=None):
        """``on_pick(hex)`` – zapis koloru (jeden krok cofania); ``clip_uid`` – funkcja zwracająca uid klipu
        (pipeta koloru klucza) albo ``None``."""
        super().__init__(parent)
        self.ws, self._on_pick, self._uid = ws, on_pick, clip_uid
        self.setIcon(icon("eyedropper"))
        self.setCheckable(True)
        self.setAutoRaise(True)
        set_tip(self, tip)
        self.clicked.connect(self._clicked)

    def _clicked(self, on: bool) -> None:
        if not on:
            self.ws.cancel_color_pick()
            return
        uid = self._uid() if callable(self._uid) else self._uid
        if not self.ws.start_color_pick(self._on_pick, uid, on_end=self._ended):
            self.setChecked(False)

    def _ended(self) -> None:
        if isValid(self):                            # zakładka Efekty przebudowuje pola po każdej zmianie
            self.setChecked(False)
