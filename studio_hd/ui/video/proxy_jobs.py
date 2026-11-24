"""Zadania w tle trybu Wideo (etap 10): pliki podglądowe (proxy) i ocena sprzętu.

Oba działają w zwykłych wątkach Pythona (dekodowanie i koder zwalniają GIL), wyniki wracają sygnałami Qt do
wątku GUI. Ustawienia (QSettings): ``video/proxy_mode`` (auto/always/never), ``video/proxy_cache_gb``,
``video/hwcheck`` (JSON wyniku oceny), ``video/hw_warned`` (komunikat o słabym sprzęcie już pokazany).
"""
from __future__ import annotations

import json
import os
import threading
import time

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtWidgets import QApplication

from studio_hd.video import hwcheck as HW
from studio_hd.video import proxy as P


# ---------------------------------------------------------------- ustawienia
def proxy_mode(settings: QSettings) -> str:
    m = str(settings.value("video/proxy_mode", "auto") or "auto")
    return m if m in P.MODES else "auto"


def proxy_limit_gb(settings: QSettings) -> float:
    try:
        return max(1.0, float(settings.value("video/proxy_cache_gb", P.DEFAULT_LIMIT_GB) or P.DEFAULT_LIMIT_GB))
    except (TypeError, ValueError):
        return float(P.DEFAULT_LIMIT_GB)


def hw_result(settings: QSettings) -> dict | None:
    raw = settings.value("video/hwcheck", "") or ""
    try:
        d = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("version") == HW.VERSION else None


def save_hw_result(settings: QSettings, res: dict) -> None:
    settings.setValue("video/hwcheck", json.dumps(res, ensure_ascii=False))
    settings.sync()


# ---------------------------------------------------------------- proxy
class ProxyJobs(QObject):
    """Kolejka plików podglądowych (jeden na raz). Najpierw sprawdzenie, czy plik ich potrzebuje (tryb
    Automatycznie: 4K, HEVC/AV1 10-bit, rzadkie klatki kluczowe, słaby komputer), potem transkodowanie."""

    progress = Signal(str, float)            # sygnatura, ułamek
    finished = Signal(str, bool, str)        # sygnatura, czy powstał plik, komunikat / powód
    changed = Signal()                       # przypięto / odpięto proxy (odśwież oś i podgląd)
    _result = Signal(str, bool, str, str)    # z wątku: sygnatura, ok, komunikat, ścieżka

    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.pool = None
        self.queue: list[tuple] = []         # (ref, force)
        self.running: str | None = None
        self.state: dict[str, float] = {}    # sygnatura → postęp (−1 = sprawdzanie / w kolejce)
        self.cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.disabled = os.environ.get("STUDIOHD_NO_PROXY") == "1"
        self._forced: set[str] = set()      # utworzone na żądanie (menu klipu) – także w trybie Nigdy
        self._result.connect(self._on_result)
        self.progress.connect(self._on_progress)

    # ---------------------------------------------------------- konfiguracja
    @property
    def mode(self) -> str:
        return proxy_mode(self.settings)

    @property
    def slow_pc(self) -> bool:
        return HW.is_slow(hw_result(self.settings))

    def set_pool(self, pool) -> None:
        self.stop()
        self.cancel = threading.Event()
        self.pool = pool
        self.state.clear()
        if pool is not None:
            P.attach_existing(pool)
            self.evaluate()

    def evaluate(self, refs=None) -> None:
        """Ustawienia albo media się zmieniły: tryb Nigdy odpina proxy, inne – kolejka sprawdzeń."""
        if self.pool is None:
            return
        refs = list(self.pool) if refs is None else list(refs)
        if self.mode == "never":
            for r, f in self.queue:
                if not f:
                    self.state.pop(r.signature, None)
            self.queue = [(r, f) for r, f in self.queue if f]
            for r in refs:
                if r.proxy:
                    P.attach(r, None)
            self.changed.emit()
            return
        for r in refs:
            if not r.proxy:
                p = P.find(r) if r.info.has_video and not r.missing else None
                if p is not None:
                    P.attach(r, p)
                    self.changed.emit()
                elif not self.disabled:
                    self.request(r)

    def request(self, ref, force: bool = False) -> None:
        if ref is None or not ref.info.has_video or ref.missing or ref.proxy:
            return
        sig = ref.signature
        if sig in self.state:
            return
        self.state[sig] = -1.0
        if force:
            self._forced.add(sig)
        self.queue.append((ref, force))
        if self.running is None:
            self._next()

    def status(self, ref) -> float | None:
        """Postęp tworzenia (0–1), ``-1`` – w kolejce, ``None`` – nic się nie dzieje."""
        return self.state.get(ref.signature) if ref is not None else None

    def busy(self, ref) -> bool:
        v = self.status(ref)
        return v is not None and v >= 0

    # ---------------------------------------------------------- praca
    def _next(self) -> None:
        self.running = None
        if not self.queue or self.cancel.is_set():
            return
        ref, force = self.queue.pop(0)
        sig = ref.signature
        self.running = sig
        mode = "always" if force else self.mode
        slow = self.slow_pc
        cancel = self.cancel

        def run():
            try:
                existing = P.find(ref)
                if existing is not None:
                    self._result.emit(sig, True, "", str(existing))
                    return
                gop = None if force else P.cached_gop(ref)
                reason = P.wanted(ref, mode, slow, gop)
                if not reason:
                    self._result.emit(sig, False, "", "")
                    return
                self.progress.emit(sig, 0.0)
                path = P.build(ref, lambda f: self.progress.emit(sig, float(f)), cancel)
                self._result.emit(sig, True, reason, str(path))
            except InterruptedError:
                self._result.emit(sig, False, "cancelled", "")
            except Exception as e:  # noqa: BLE001 – uszkodzony plik: podgląd zostaje na oryginale
                self._result.emit(sig, False, f"{type(e).__name__}: {e}", "")
        self._thread = threading.Thread(target=run, name="studiohd-proxy", daemon=True)
        self._thread.start()

    def _on_progress(self, sig: str, frac: float) -> None:
        if sig in self.state:
            self.state[sig] = frac

    def _on_result(self, sig: str, ok: bool, msg: str, path: str) -> None:
        self.state.pop(sig, None)
        forced = sig in self._forced
        self._forced.discard(sig)
        if ok and path and self.pool is not None and (self.mode != "never" or forced):
            for r in self.pool or []:
                if r.signature == sig:
                    P.attach(r, path)
            keep = {r.proxy for r in self.pool or [] if r.proxy}
            P.cleanup(P.limit_bytes(proxy_limit_gb(self.settings)), keep)
            self.changed.emit()
        self.finished.emit(sig, bool(ok and path), msg)
        self._next()

    def in_use(self) -> set[str]:
        return {r.proxy for r in self.pool or [] if r.proxy}

    def detach_all(self) -> None:
        for r in self.pool or []:
            if r.proxy:
                P.attach(r, None)
        self.changed.emit()

    def wait(self, timeout: float = 60.0) -> bool:
        """Do testów: czeka, aż kolejka się opróżni (przetwarzając zdarzenia)."""
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QApplication.processEvents()
            if self.running is None and not self.queue:
                return True
            time.sleep(0.01)
        return False

    def stop(self) -> None:
        self.cancel.set()
        self.queue.clear()
        if self._thread is not None:
            self._thread.join(5)
            self._thread = None
        self.running = None
        self.state.clear()


# ---------------------------------------------------------------- ocena sprzętu
class HwCheckJob(QObject):
    """``hwcheck.measure`` w wątku tła; wynik zapisany w ustawieniach i ogłoszony sygnałem ``finished``."""

    finished = Signal(object)                # dict wyniku albo None (błąd / anulowanie)
    stage = Signal(str, float)

    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.result: dict | None = None
        self.finished.connect(self._store)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, **kw) -> bool:
        if self.running:
            return False
        self.cancel.clear()

        def run():
            try:
                res = HW.measure(lambda t, f: self.stage.emit(t, float(f)), self.cancel, **kw)
            except Exception:  # noqa: BLE001 – ocena jest pomocnicza: brak wyniku = ustawienia domyślne
                res = None
            self.finished.emit(res)
        self._thread = threading.Thread(target=run, name="studiohd-hwcheck", daemon=True)
        self._thread.start()
        return True

    def _store(self, res) -> None:
        self.result = res
        if res:
            save_hw_result(self.settings, res)

    def stop(self) -> None:
        self.cancel.set()
        if self._thread is not None:
            self._thread.join(10)

    def wait(self, timeout: float = 60.0) -> bool:
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QApplication.processEvents()
            if not self.running:
                QApplication.processEvents()
                return True
            time.sleep(0.01)
        return False
