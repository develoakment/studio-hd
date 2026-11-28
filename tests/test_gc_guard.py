"""Poprawki 2.1: cykliczny gc tylko w wątku GUI (obiekt Qt zwolniony w wątku renderu psuł Qt – crash w testach)."""
from __future__ import annotations

import gc
import threading
import weakref

from PySide6.QtCore import QObject
from PySide6.QtTest import QTest


class _Cycle(QObject):
    def __init__(self):
        super().__init__()
        self.me = self                       # cykl – zwolni go tylko gc


def test_cyclic_qobject_dies_only_in_gui_thread(qapp):
    from studio_hd.app import create_app
    from studio_hd.gc_guard import install_gc_guard
    create_app([])
    guard = install_gc_guard(qapp)
    assert not gc.isenabled() and guard.timer.isActive()
    where = []

    def cb(phase, info):
        if phase == "stop" and info["collected"]:
            where.append(threading.current_thread() is threading.main_thread())

    ref = weakref.ref(_Cycle())
    gc.callbacks.append(cb)
    try:
        # wątek roboczy alokuje dużo obiektów (jak render klatek) – automat zebrałby śmieci właśnie tam. Obiekty
        # zostają (keep), żeby licznik gc był nad progiem niezależnie od poprzednich testów (gc.collect w conftest)
        keep: list = []
        t = threading.Thread(target=lambda: keep.extend([] for _ in range(3 * gc.get_threshold()[0])))
        t.start()
        t.join()
        assert ref() is not None
        for _ in range(100):
            if ref() is None:
                break
            QTest.qWait(20)
        assert ref() is None                 # zebrał zegar w wątku GUI
        assert where and all(where) and keep
    finally:
        gc.callbacks.remove(cb)


def test_check_uses_gc_thresholds(qapp):
    from studio_hd.gc_guard import MainThreadGC
    gc.collect()
    assert MainThreadGC.check() == -1        # poniżej progu nic nie robi
    keep = [[] for _ in range(gc.get_threshold()[0] + 100)]
    assert MainThreadGC.check() == 0 and keep
