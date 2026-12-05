"""Rozpoznawanie mowy w tle (etap 29): ustawienia ``stt/…``, kolejka zadań (proces roboczy) i pobieranie modeli.

- ``DEFAULTS`` / ``stt_opt`` / ``configure(settings)`` – klucze Ustawień → Mowa i napisy (``stt/model``,
  ``stt/language``, ``stt/device``, ``stt/models_dir``, ``stt/glossary``, ``stt/words``),
- ``SttJobs`` – kolejka zadań (jedno na raz): każde w osobnym procesie ``Studio-HD.exe --stt-worker`` (wyniki –
  linie JSON w pliku), anulowanie = zabicie procesu; ``in_process`` – testy (``stt_worker.run`` w wątku),
- ``Downloads`` (``downloads()``) – pobieranie modeli / Pakietu NVIDIA w wątkach; żyje dłużej niż okno Ustawień,
- ``estimate`` – szacowany czas z pomiaru poprzednich zadań (``stt/rtf/<model>/<urządzenie>``) albo z tabeli.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
import uuid

from PySide6.QtCore import QCoreApplication, QObject, Signal
from PySide6.QtWidgets import QApplication

from studio_hd import paths
from studio_hd.video import stt
from studio_hd.video import stt_models as SM
from studio_hd.video import stt_whisper as W
from studio_hd.video import stt_worker as SW

DEFAULTS = {"stt/model": "", "stt/language": "pl", "stt/device": "auto", "stt/models_dir": "",
            "stt/glossary": "", "stt/words": True,
            "stt/auto_voice": True,      # ścieżka mikrofonu z OBS (po nazwie) → ścieżka z głosem przy wstawianiu
            # etap 30: tłumaczenie przez czat z AI (czat do otwarcia, polecenie – "" = domyślne, ostatni język)
            "translate/chat": "claude", "translate/prompt": "", "translate/lang": "en"}
DEVICES = {"auto": "Automatycznie", "cpu": "Procesor", "cuda": "Karta NVIDIA"}
# czas rozpoznawania / długość nagrania – pomiar etapu 29 (RTX 5060 Ti, procesor 14 rdzeni), gdy brak własnego
RTF = {"cpu": {"tiny": 0.04, "base": 0.06, "small": 0.12, "medium": 0.35, "large-v3-turbo": 0.31,
               "large-v3": 0.8},
       "cuda": {"tiny": 0.01, "base": 0.015, "small": 0.02, "medium": 0.04, "large-v3-turbo": 0.04,
                "large-v3": 0.08}}
LOAD_S = {"cpu": 3.0, "cuda": 8.0}           # wczytanie modelu


def _b(v) -> bool:
    return v in (True, "true", "True", "1", 1)


def stt_opt(settings, key: str):
    d = DEFAULTS[key]
    v = settings.value(key, d) if settings is not None else d
    if isinstance(d, bool):
        return _b(v)
    return str(v if v is not None else d)


def configure(settings) -> None:
    """Ustawienia → moduły bez Qt (folder modeli, model domyślny, urządzenie)."""
    SM.configure(stt_opt(settings, "stt/models_dir"))
    W.configure(stt_opt(settings, "stt/model"), stt_opt(settings, "stt/device"))


def glossary_prompt(text: str) -> str:
    """Słownik (nazwy gier, postaci, nicki – po przecinku albo w liniach) → podpowiedź dla modelu."""
    words = [w.strip() for w in str(text or "").replace("\n", ",").split(",") if w.strip()]
    return ", ".join(words)[:600]


def estimate(settings, model: str, device: str, audio_s: float) -> tuple[float, bool]:
    """(sekundy, czy z pomiaru na tym komputerze)."""
    v = settings.value(f"stt/rtf/{model}/{device}") if settings is not None else None
    try:
        rtf, measured = float(v), True
    except (TypeError, ValueError):
        rtf, measured = RTF.get(device, RTF["cpu"]).get(model, 0.3), False
    return LOAD_S.get(device, 3.0) + rtf * audio_s, measured


def record_bench(settings, done: dict) -> None:
    if done.get("passes"):                   # etap 30: każdy przebieg (model) osobno
        for p in done["passes"]:
            _record(settings, p)
        return
    _record(settings, done)


def _record(settings, done: dict) -> None:
    model, device = done.get("model"), done.get("device")
    a, s = float(done.get("audio_s") or 0), float(done.get("seconds") or 0)
    if settings is None or not model or not device or a < 20:
        return
    rtf = max(0.001, (s - LOAD_S.get(device, 3.0)) / a)
    old = settings.value(f"stt/rtf/{model}/{device}")
    try:
        rtf = 0.5 * rtf + 0.5 * float(old)
    except (TypeError, ValueError):
        pass
    settings.setValue(f"stt/rtf/{model}/{device}", round(rtf, 4))


# ---------------------------------------------------------------- kolejka zadań

class SttJobs(QObject):
    """Zadania rozpoznawania po kolei. Wynik ``finished(klucz, wynik)``: ``{"ok", "cancelled", "error",
    "items": {id: [Segment]}, "by_task": {"transcribe" | "translate": {id: [Segment]}}, "done": {...},
    "warnings": [...]}`` (``items`` – przebieg „transcribe”, etap 30)."""

    progress = Signal(str, float)
    info = Signal(str, dict)                 # status (loading / running), etap (audio / recognize), fragment, ostrzeżenia
    queued = Signal(str)                     # etap 33: zadanie w kolejce (bloczek „Zadania w tle”)
    started = Signal(str)
    finished = Signal(str, dict)

    in_process = False                       # testy: bez procesu roboczego (podstawiony silnik / atrapa)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.queue: list[tuple[str, dict]] = []
        self.running: str | None = None
        self.labels: dict[str, str] = {}
        self.fraction = 0.0
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self.finished.connect(self._next)

    @property
    def busy(self) -> bool:
        return self.running is not None or bool(self.queue)

    def add(self, job: dict, label: str = "") -> str:
        key = uuid.uuid4().hex[:10]
        self.labels[key] = label
        self.queue.append((key, dict(job)))
        self.queued.emit(key)
        if self.running is None:
            self._next()
        return key

    def cancel(self, key: str | None = None) -> None:
        """Anuluje zadanie (``None`` – bieżące). Zadanie w kolejce znika od razu."""
        if key is not None and key != self.running:
            before = len(self.queue)
            self.queue = [(k, j) for k, j in self.queue if k != key]
            if len(self.queue) != before:
                self.finished.emit(key, {"ok": False, "cancelled": True, "items": {}})
            return
        self._cancel.set()
        p = self._proc
        if p is not None and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass

    def cancel_all(self) -> None:
        for k, _j in list(self.queue):
            self.cancel(k)
        self.cancel()

    def _next(self, *_a) -> None:
        if self.running is not None and _a and _a[0] == self.running:
            self.running = None
        if self.running is not None or not self.queue:
            return
        key, job = self.queue.pop(0)
        self.running = key
        self.fraction = 0.0
        self._cancel = threading.Event()
        self.started.emit(key)
        self._thread = threading.Thread(target=self._run, args=(key, job, self._cancel), name="studiohd-stt",
                                        daemon=True)
        self._thread.start()

    def _handle(self, key: str, d: dict, res: dict) -> None:
        if "progress" in d:
            self.fraction = float(d["progress"])
            self.progress.emit(key, self.fraction)
        elif "item" in d:
            segs = [stt.Segment.from_json(s) for s in d.get("segments") or []]
            task = d.get("task") or "transcribe"
            res.setdefault("by_task", {}).setdefault(task, {})[d["item"]] = segs
            if task == "transcribe":
                res["items"][d["item"]] = segs
        elif "done" in d:
            res["done"] = d
            res["ok"] = True
        elif "error" in d:
            res["error"] = str(d["error"])
            res["kind"] = d.get("kind", "")
        elif "cancelled" in d:
            res["cancelled"] = True
        else:
            if "warning" in d:
                res["warnings"].append(d["warning"])
            self.info.emit(key, d)

    def _run(self, key: str, job: dict, cancel: threading.Event) -> None:
        res: dict = {"ok": False, "cancelled": False, "items": {}, "warnings": []}
        try:
            if self.in_process:
                SW.run(job, lambda d: self._handle(key, d, res), cancel)
            else:
                self._run_process(key, job, cancel, res)
        except Exception as e:  # noqa: BLE001 – np. nie da się uruchomić procesu
            res["error"] = str(e)
        if cancel.is_set():
            res["cancelled"], res["ok"] = True, False
        self.finished.emit(key, res)

    def _run_process(self, key: str, job: dict, cancel: threading.Event, res: dict) -> None:
        d = paths.work_dir() / "stt"
        d.mkdir(parents=True, exist_ok=True)
        jp, out, err = d / f"{key}.json", d / f"{key}.jsonl", d / f"{key}.log"
        job = dict(job, out=str(out))
        jp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with open(err, "wb") as ef:
            self._proc = p = subprocess.Popen(SM.worker_command() + [str(jp)], stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL, stderr=ef, creationflags=flags)
            pos = 0
            while True:
                rc = p.poll()
                events, pos = SW.read_lines(out, pos)
                for e in events:
                    self._handle(key, e, res)
                if rc is not None:
                    break
                if cancel.is_set():
                    p.kill()
                time.sleep(0.1)
        self._proc = None
        if not cancel.is_set() and not res.get("ok") and not res.get("error"):
            tail = ""
            try:
                tail = err.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1][:300]
            except (OSError, IndexError):
                pass
            res["error"] = f"Proces rozpoznawania zakończył się nieoczekiwanie (kod {rc})" + (f": {tail}" if tail
                                                                                              else "")
        for f in (jp, out, err):
            try:
                f.unlink()
            except OSError:
                pass

    def wait(self, timeout: float = 60.0) -> bool:
        """Do testów: czeka, aż kolejka się opróżni (przetwarzając zdarzenia)."""
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QApplication.processEvents()
            if not self.busy:
                return True
            time.sleep(0.01)
        return False

    def stop(self) -> None:
        queued = [k for k, _j in self.queue]
        self.queue.clear()
        for k in queued:                     # etap 33: zadania z kolejki też się kończą (bloczek „Zadania w tle”)
            self.finished.emit(k, {"ok": False, "cancelled": True, "items": {}})
        self.cancel()


# ---------------------------------------------------------------- pobieranie modeli

class Downloads(QObject):
    """Pobieranie modeli (i Pakietu NVIDIA) w tle. ``state[id] = (pobrane, razem)``."""

    progress = Signal(str, int, int)
    finished = Signal(str, str)              # id, błąd ("" = gotowe, "cancelled" = anulowane)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state: dict[str, tuple[int, int]] = {}
        self._cancel: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}
        self.opener = None                   # testy: atrapa ``urlopen``
        self.finished.connect(self._done)

    def active(self, iid: str | None = None) -> bool:
        return (iid in self.state) if iid else bool(self.state)

    def start(self, iid: str) -> bool:
        if iid in self.state:
            return False
        it = SM.item(iid)
        self.state[iid] = (SM.partial_bytes(iid), int(it["size_bytes"]))
        ev = threading.Event()
        self._cancel[iid] = ev
        base = SM.root()

        def run():
            err = ""
            try:
                kw = {"opener": self.opener} if self.opener is not None else {}
                SM.download(iid, lambda d, n: self._progress(iid, d, n), ev, base, **kw)
            except SM.Cancelled:
                err = "cancelled"
            except Exception as e:  # noqa: BLE001 – sieć, dysk, suma kontrolna
                err = str(e) or type(e).__name__
            self.finished.emit(iid, err)
        th = threading.Thread(target=run, name=f"studiohd-dl-{iid}", daemon=True)
        self._threads[iid] = th
        th.start()
        return True

    def _progress(self, iid: str, d: int, n: int) -> None:
        old = self.state.get(iid)
        self.state[iid] = (d, n)
        if old is None or d == n or d - old[0] >= (1 << 20) or d < old[0]:
            self.progress.emit(iid, d, n)

    def _done(self, iid: str, _err: str) -> None:
        self.state.pop(iid, None)
        self._cancel.pop(iid, None)
        self._threads.pop(iid, None)

    def cancel(self, iid: str) -> None:
        ev = self._cancel.get(iid)
        if ev is not None:
            ev.set()

    def cancel_all(self) -> None:
        for ev in self._cancel.values():
            ev.set()

    def wait(self, timeout: float = 30.0) -> bool:
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QApplication.processEvents()
            if not self.state:
                return True
            time.sleep(0.01)
        return False


_DOWNLOADS: Downloads | None = None


def downloads() -> Downloads:
    global _DOWNLOADS
    if _DOWNLOADS is None:
        _DOWNLOADS = Downloads(QCoreApplication.instance())
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(_DOWNLOADS.cancel_all)
    return _DOWNLOADS


def human_size(n: float) -> str:
    if n >= 1e9:
        return f"{n / 1e9:.1f} GB".replace(".", ",")
    if n >= 1e6:
        return f"{n / 1e6:.0f} MB"
    return f"{max(0.0, n) / 1e3:.0f} kB"


def human_time(seconds: float) -> str:
    if seconds < 60:
        return f"{max(1, round(seconds))} s"
    m = seconds / 60
    return f"{m:.0f} min" if m >= 10 else f"{m:.1f} min".replace(".", ",")
