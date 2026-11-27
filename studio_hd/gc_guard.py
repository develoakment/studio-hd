"""Cykliczny odśmiecacz Pythona tylko w wątku GUI.

Automatyczny ``gc`` uruchamia się w tym wątku, który akurat przekroczy próg alokacji – często w wątku renderu
podglądu, eksportu, dźwięku albo proxy (tam dzieje się najwięcej Pythona). Jeśli w śmieciach jest obiekt Qt
z cyklem referencji (np. ``ArtboardScene`` porzuconego projektu – scena trzyma własny ``QUndoStack``), jego
destruktor C++ wykonuje się wtedy w obcym wątku, równolegle z pętlą zdarzeń GUI. Psuje to wewnętrzne struktury
Qt i kończy się losowym „access violation” chwilę później (testy od etapu 12, poprawki 2.1).

Dlatego automatyczny ``gc`` jest wyłączony, a te same progi sprawdza zegar w wątku GUI – śmieci z cyklami
zawsze giną w wątku, który jest właścicielem okien i scen. Zwykłe zwalnianie (licznik referencji) bez zmian.
"""
from __future__ import annotations

import gc

from PySide6.QtCore import QObject, QTimer

INTERVAL_MS = 250


class MainThreadGC(QObject):
    def __init__(self, parent: QObject | None = None, interval_ms: int = INTERVAL_MS):
        super().__init__(parent)
        gc.disable()
        self.timer = QTimer(self)
        self.timer.setInterval(interval_ms)
        self.timer.timeout.connect(self.check)
        self.timer.start()

    @staticmethod
    def check() -> int:
        """Pokolenie do zebrania wg zwykłych progów ``gc`` (jak automat, tylko tutaj); −1 = nic."""
        c0, c1, c2 = gc.get_count()
        t0, t1, t2 = gc.get_threshold()
        if c0 <= t0:
            return -1
        gen = 2 if c1 > t1 and c2 > t2 else 1 if c1 > t1 else 0
        gc.collect(gen)
        return gen


_guard: MainThreadGC | None = None


def install_gc_guard(app: QObject) -> MainThreadGC:
    """Raz na aplikację; wywołać w wątku GUI."""
    global _guard
    if _guard is None:
        _guard = MainThreadGC(app)
    return _guard
