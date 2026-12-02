"""Nagrywanie głosu z mikrofonu prosto na oś czasu (etap 28).

Części:
- ``input_devices`` / ``find_device`` – lista wejść audio (``QMediaDevices``),
- ``WavWriter`` – zapis porcji float32 do ``.part.wav`` (16- albo 24-bit), ``close`` → ``.wav``, ``abort`` → usunięcie,
- ``align_start`` – czysty wzór: zegar odtwarzacza + przesunięcie ``perf_counter`` + korekta opóźnienia → ticki,
- ``Capture`` – logika jednego nagrania bez Qt (wyrównanie do osi, zakres I/O, poziomy, cisza, LUFS) – testowalna
  porcjami ze sztucznym zegarem,
- ``Recorder`` – źródło (``QAudioSource`` albo ``source_factory`` w testach) w osobnym ``QThread``; porcje co ~10 ms
  trafiają do ``Capture``.

Zegarem podglądu jest dźwięk (``AudioWorker.clock``) – początek nagrania wyrównujemy do niego w chwili **pierwszej
porcji z mikrofonu** (nie kliknięcia): ``Player.clock_at(perf)``. ``Recorder`` nie steruje odtwarzaczem.
"""
from __future__ import annotations

import os
import threading
import time
import wave
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal, Slot

from studio_hd.video.timeline import TICKS_PER_SECOND

RATE = 48000
CHUNK_MS = 10                # co tyle wątek rejestratora czyta urządzenie
MIN_TAKE_S = 0.3             # krótsze nagranie = pomyłka (plik usunięty, nic na osi)
SILENT_S = 2.0               # tyle samych zer → ostrzeżenie o dostępie do mikrofonu
MONO_TO_STEREO = 0.70710678  # dekoder (FFmpeg) rozkłada mono na stereo z −3 dB – tak słychać plik w miksie
IO_SNAP_S = 0.02            # zakres I/O: pierwsza porcja tuż za In (drganie stempla) – początek równo na In
LEVEL_HOLD = 400             # ile ostatnich poziomów trzyma ``Capture.levels`` (fala na osi)


# ---------------------------------------------------------------- urządzenia

def _dev_id(dev) -> str:
    try:
        return bytes(dev.id()).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return str(dev.description())


def input_devices() -> list[tuple[str, str, bool]]:
    """Wejścia audio: ``[(id, nazwa, domyślne)]``. Bez Qt Multimedia / w testach (``STUDIOHD_NO_AUDIO``) – pusto."""
    if os.environ.get("STUDIOHD_NO_AUDIO") == "1":
        return []
    try:
        from PySide6.QtMultimedia import QMediaDevices
        default = _dev_id(QMediaDevices.defaultAudioInput())
        return [(_dev_id(d), d.description(), _dev_id(d) == default) for d in QMediaDevices.audioInputs()]
    except Exception:  # noqa: BLE001 – brak wtyczki multimediów nie może wywrócić programu
        return []


def find_device(dev_id: str | None):
    """``(QAudioDevice, zastępczy)`` – urządzenie o ``dev_id`` albo domyślne (``zastępczy`` = True, gdy żądanego
    nie ma). ``(None, False)`` – brak jakiegokolwiek wejścia."""
    from PySide6.QtMultimedia import QMediaDevices
    devs = QMediaDevices.audioInputs()
    if dev_id:
        for d in devs:
            if _dev_id(d) == dev_id:
                return d, False
    d = QMediaDevices.defaultAudioInput()
    if d.isNull():
        return (devs[0], bool(dev_id)) if devs else (None, False)
    return d, bool(dev_id)


# ---------------------------------------------------------------- zapis WAV

class WavWriter:
    """Porcje ``np.ndarray`` float32 ((n,) albo (n, kanały)) do ``<nazwa>.part.wav``; ``close`` zmienia nazwę na
    docelową, ``abort`` usuwa plik. 16-bit przez moduł ``wave``, 24-bit – próbki int32 cięte do 3 bajtów."""

    def __init__(self, path: str | Path, rate: int = RATE, channels: int = 1, bits: int = 16):
        if bits not in (16, 24):
            raise ValueError("bits: 16 albo 24")
        self.path = Path(path)
        self.part = self.path.with_name(self.path.stem + ".part" + self.path.suffix)
        self.rate, self.channels, self.bits = rate, channels, bits
        self.frames = 0
        self.part.parent.mkdir(parents=True, exist_ok=True)
        self._w = wave.open(str(self.part), "wb")
        self._w.setnchannels(channels)
        self._w.setsampwidth(bits // 8)
        self._w.setframerate(rate)

    def write(self, data: np.ndarray) -> None:
        a = np.asarray(data, np.float32)
        if a.ndim == 1:
            a = a[:, None]
        if a.shape[1] != self.channels:
            a = np.repeat(a.mean(axis=1, keepdims=True), self.channels, axis=1)
        a = np.clip(a, -1.0, 1.0)
        if self.bits == 16:
            raw = np.round(a * 32767.0).astype("<i2").tobytes()
        else:
            v = np.round(a * 8388607.0).astype("<i4").reshape(-1)
            raw = v.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
        self._w.writeframesraw(raw)
        self.frames += len(a)

    def close(self) -> Path:
        self._w.close()                          # nagłówek z długością dopisany przy zamknięciu
        _append_info(self.part, self.path.stem)
        if self.path.exists():
            self.path.unlink()
        os.replace(self.part, self.path)
        return self.path

    def abort(self) -> None:
        try:
            self._w.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.part.unlink()
        except OSError:
            pass


def _append_info(path: Path, title: str) -> None:
    """Blok ``LIST/INFO`` za danymi: nazwa nagrania, data z mikrosekundami, program. Każde nagranie ma przez to inną
    treść – dwa identyczne (np. dwie ciche próby tej samej długości) nie zleją się w jeden plik w mediach projektu
    (``MediaPool.add`` rozpoznaje pliki po sygnaturze treści)."""
    import datetime as _dt
    import struct
    import uuid

    def sub(tag: bytes, text: str) -> bytes:
        b = text.encode("utf-8") + b"\0"
        if len(b) % 2:
            b += b"\0"
        return tag + struct.pack("<I", len(b)) + b

    now = _dt.datetime.now().isoformat(timespec="microseconds")
    body = (b"INFO" + sub(b"INAM", title) + sub(b"ICRD", now) + sub(b"ISFT", "Studio-HD")
            + sub(b"ICMT", uuid.uuid4().hex))
    with open(path, "r+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell() % 2:                         # blok danych o nieparzystej długości (24-bit mono) – bajt dopełnienia
            f.write(b"\0")
        f.write(b"LIST" + struct.pack("<I", len(body)) + body)
        size = f.tell()
        f.seek(4)
        f.write(struct.pack("<I", size - 8))


def read_wav(path: str | Path) -> tuple[np.ndarray, int]:
    """WAV 16/24-bit → float32 (n, kanały), częstotliwość (testy, selftest)."""
    with wave.open(str(path), "rb") as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw == 2:
        a = np.frombuffer(raw, "<i2").astype(np.float32) / 32767.0
    elif sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v & 0x800000, v - 0x1000000, v)
        a = v.astype(np.float32) / 8388607.0
    else:
        raise ValueError(f"nieobsługiwana szerokość próbki: {sw}")
    return a.reshape(-1, ch), rate


def next_take_path(folder: str | Path, base: str = "Głos") -> Path:
    """Pierwsza wolna nazwa „Głos 001.wav”, „Głos 002.wav”… w ``folder`` (także bez kolizji z ``.part.wav``)."""
    folder = Path(folder)
    n = 1
    while True:
        p = folder / f"{base} {n:03d}.wav"
        if not p.exists() and not p.with_name(p.stem + ".part.wav").exists():
            return p
        n += 1


# ---------------------------------------------------------------- wyrównanie do osi

def align_start(play_sample: float, play_perf: float, rec_perf: float, latency_ms: float = 0.0,
                rate: int = RATE, speed: float = 1.0) -> int:
    """Chwila osi (ticki, bez wyrównania do klatki) odpowiadająca ``rec_perf``: zegar odtwarzacza mówi, że w
    ``play_perf`` grała próbka ``play_sample`` sekwencji; dźwięk płynie z prędkością ``speed``. ``latency_ms`` –
    korekta z Ustawień (dodatnia = mikrofon spóźnia się względem obrazu → klip wcześniej, ujemna = później).
    Wynik może być ujemny (początek nagrania przed 0 – wstawianie przycina)."""
    s = play_sample / rate + (rec_perf - play_perf) * speed - latency_ms / 1000.0
    return int(round(s * TICKS_PER_SECOND))


# ---------------------------------------------------------------- jedno nagranie (bez Qt)

@dataclass
class Take:
    path: str
    start: int | None            # ticki osi pierwszej próbki (None – bez zegara: wywołujący decyduje)
    samples: int
    rate: int = RATE
    device: str = ""
    peak: float = 0.0
    lufs: float = float("-inf")
    auto_stopped: bool = False   # koniec zakresu I/O

    @property
    def duration(self) -> int:
        return int(round(self.samples * TICKS_PER_SECOND / self.rate))


@dataclass
class Capture:
    """Logika nagrania: porcje mono float32 z czasem ``perf_counter`` **ostatniej** próbki.

    ``clock(perf) -> ticki | None`` – zegar odtwarzacza (None: odtwarzanie jeszcze nie ruszyło – porcja odrzucona).
    ``start_at`` – zapis od tej chwili osi (zakres I/O; pre-roll przed nią nie trafia do pliku), ``stop_at`` – koniec
    (``reached`` = True). Bez ``path`` – sam wskaźnik poziomu (test mikrofonu)."""
    path: str | None = None
    rate: int = RATE
    bits: int = 16
    clock: object = None
    latency_ms: float = 0.0
    start_at: int | None = None
    stop_at: int | None = None
    device: str = ""
    min_s: float = MIN_TAKE_S
    gain: float = 1.0
    writer: WavWriter | None = field(default=None, init=False)
    start: int | None = field(default=None, init=False)
    samples: int = field(default=0, init=False)
    captured: int = field(default=0, init=False)
    peak: float = field(default=0.0, init=False)
    heard: bool = field(default=False, init=False)       # jakakolwiek niezerowa próbka
    silent_warned: bool = field(default=False, init=False)
    reached: bool = field(default=False, init=False)
    no_clock: bool = field(default=False, init=False)
    levels: deque = field(default_factory=lambda: deque(maxlen=LEVEL_HOLD), init=False)

    def __post_init__(self):
        from studio_hd.video.audiofx import LoudnessMeter
        self.meter = LoudnessMeter(self.rate, 2)
        if self.path:
            self.writer = WavWriter(self.path, self.rate, 1, self.bits)

    @property
    def recording(self) -> bool:
        return self.writer is not None

    def feed(self, data: np.ndarray, t_end: float) -> tuple[float, float]:
        """Porcja ``data`` (n,) zakończona w chwili ``t_end``. Zwraca (szczyt, RMS) porcji (wskaźnik)."""
        x = np.asarray(data, np.float32).reshape(-1)
        if self.gain != 1.0:
            x = x * np.float32(self.gain)
        n = len(x)
        if n == 0:
            return 0.0, 0.0
        peak = float(np.max(np.abs(x)))
        rms = float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))
        self.captured += n
        if peak > 0:
            self.heard = True
        self.levels.append(peak)
        if self.writer is None or self.reached:
            return peak, rms
        if self.start is None:
            x = self._align(x, t_end - n / self.rate)
            if x is None or not len(x):
                return peak, rms
        if self.stop_at is not None and self.start is not None:
            room = int(round((self.stop_at - self.start) * self.rate / TICKS_PER_SECOND)) - self.samples
            if room <= len(x):
                x = x[:max(0, room)]
                self.reached = True
        if len(x):
            self.writer.write(x)
            self.meter.add(np.repeat(x[:, None] * MONO_TO_STEREO, 2, axis=1))
            self.samples += len(x)
            self.peak = max(self.peak, float(np.max(np.abs(x))))
        return peak, rms

    def _align(self, x: np.ndarray, t0: float) -> np.ndarray | None:
        """Pierwsza zapisywana porcja: czas osi z zegara odtwarzacza; zakres I/O odcina pre-roll."""
        if self.clock is None:
            self.start = 0 if self.start_at is None else self.start_at
            self.no_clock = True
            return x
        tl = self.clock(t0)
        if tl is None:
            return None                                  # odtwarzanie jeszcze nie ruszyło
        tl = int(tl) - int(round(self.latency_ms * TICKS_PER_SECOND / 1000.0))
        if self.start_at is not None:
            end = tl + int(round(len(x) * TICKS_PER_SECOND / self.rate))
            if end <= self.start_at:
                return None
            if tl < self.start_at:
                cut = int(round((self.start_at - tl) * self.rate / TICKS_PER_SECOND))
                x = x[cut:]
                tl = self.start_at
            elif tl - self.start_at <= IO_SNAP_S * TICKS_PER_SECOND:
                tl = self.start_at                       # drganie stempla porcji (< 20 ms) – klip od samego In
        self.start = tl
        return x

    def silent(self) -> bool:
        """Przez ``SILENT_S`` same zera – mikrofon zablokowany (prywatność Windows) albo wyciszony sprzętowo."""
        return not self.heard and self.captured >= SILENT_S * self.rate

    def finish(self) -> Take | None:
        """Koniec: za krótkie (< ``min_s``) albo bez początku → plik usunięty, None."""
        w, self.writer = self.writer, None
        if w is None:
            return None
        if self.samples < self.min_s * self.rate or self.start is None:
            w.abort()
            return None
        path = w.close()
        start = None if self.no_clock and self.start_at is None else self.start
        return Take(str(path), start, self.samples, self.rate, self.device, self.peak, self.meter.integrated(),
                    self.reached)

    def abort(self) -> None:
        w, self.writer = self.writer, None
        if w is not None:
            w.abort()


# ---------------------------------------------------------------- źródła

def _resample_linear(x: np.ndarray, src: int, dst: int, state: dict) -> np.ndarray:
    """Przepróbkowanie liniowe strumienia (mono). ``state`` – pozycja ułamkowa i ostatnia próbka poprzedniej porcji."""
    if src == dst or not len(x):
        return x
    prev = state.get("last")
    buf = x if prev is None else np.concatenate([[prev], x])
    pos = state.get("pos", 0.0 if prev is None else 1.0)
    step = src / dst
    idx = np.arange(pos, len(buf) - 1, step)
    i = idx.astype(np.int64)
    frac = (idx - i).astype(np.float32)
    out = buf[i] * (1 - frac) + buf[np.minimum(i + 1, len(buf) - 1)] * frac
    nxt = (idx[-1] + step) if len(idx) else pos
    state["pos"] = nxt - (len(buf) - 1) + 1.0      # względem nowej „poprzedniej” próbki (indeks 0 następnego bufora)
    state["last"] = buf[-1]
    return out.astype(np.float32)


class QtSource:
    """``QAudioSource`` (tryb „pull”: ``readAll`` z wątku rejestratora). Format 48 kHz mono float; nieobsługiwany →
    format preferowany urządzenia (int16 / int32 / float, dowolne kanały) z przeliczeniem do mono i 48 kHz."""

    def __init__(self, device_id: str | None = None, rate: int = RATE):
        from PySide6.QtMultimedia import QAudioFormat, QAudioSource
        dev, self.fallback = find_device(device_id)
        if dev is None:
            raise OSError("Brak mikrofonu")
        self.device_name = dev.description()
        fmt = QAudioFormat()
        fmt.setSampleRate(rate)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
        if not dev.isFormatSupported(fmt):
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if not dev.isFormatSupported(fmt):
                fmt = dev.preferredFormat()
        self.fmt = fmt
        self.rate = rate
        self.src_rate = fmt.sampleRate()
        self.channels = max(1, fmt.channelCount())
        SF = QAudioFormat.SampleFormat
        self.dtype = {SF.Float: np.float32, SF.Int16: np.int16, SF.Int32: np.int32, SF.UInt8: np.uint8}.get(
            fmt.sampleFormat(), np.int16)
        self._rs: dict = {}
        self.source = QAudioSource(dev, fmt)
        self.source.setBufferSize(int(self.src_rate * 0.2) * self.channels * np.dtype(self.dtype).itemsize)
        self.io = self.source.start()
        if self.io is None:
            raise OSError(f"Mikrofon nie działa: {self.source.error()}")

    def read(self) -> np.ndarray | None:
        raw = self.io.readAll().data() if self.io is not None else b""
        if not raw:
            return None
        size = np.dtype(self.dtype).itemsize * self.channels
        raw = raw[:len(raw) - len(raw) % size]
        a = np.frombuffer(raw, self.dtype).reshape(-1, self.channels)
        if self.dtype == np.int16:
            a = a.astype(np.float32) / 32768.0
        elif self.dtype == np.int32:
            a = a.astype(np.float32) / 2147483648.0
        elif self.dtype == np.uint8:
            a = (a.astype(np.float32) - 128.0) / 128.0
        x = a.mean(axis=1).astype(np.float32) if self.channels > 1 else a[:, 0].astype(np.float32)
        return _resample_linear(x, self.src_rate, self.rate, self._rs)

    def close(self) -> None:
        try:
            self.source.stop()
        except Exception:  # noqa: BLE001
            pass
        self.io = None


# ---------------------------------------------------------------- wątek rejestratora

class _Worker(QObject):
    """Żyje w wątku rejestratora: otwiera źródło (otwarcie urządzenia nie zatrzymuje podglądu), co ``CHUNK_MS``
    czyta porcję i podaje ją do ``Capture``."""

    level = Signal(float, float)
    failed = Signal(str)
    reached = Signal()
    opened = Signal(str, bool)                   # nazwa urządzenia, zastępcze (wybranego nie ma)

    def __init__(self, factory):
        super().__init__()
        self.factory = factory
        self.source = None
        self.capture: Capture | None = None
        self.timer: QTimer | None = None
        self.lock = threading.Lock()
        self._reached_sent = False
        self._silent_sent = False

    @Slot(object, object)
    def begin(self, device_id, capture) -> None:
        self.end_source()
        with self.lock:
            self.capture = capture
        self._reached_sent = self._silent_sent = False
        try:
            self.source = self.factory(device_id, capture.rate)
        except Exception as e:  # noqa: BLE001
            with self.lock:
                self.capture = None
            capture.abort()
            self.failed.emit(f"open:{e}")
            return
        capture.device = getattr(self.source, "device_name", "") or ""
        self.opened.emit(capture.device, bool(getattr(self.source, "fallback", False)))
        if self.timer is None:
            self.timer = QTimer(self)
            self.timer.setTimerType(Qt.TimerType.PreciseTimer)
            self.timer.timeout.connect(self.pump)
        self.timer.start(CHUNK_MS)

    @Slot()
    def pump(self) -> None:
        src = self.source
        if src is None:
            return
        for _i in range(16):                         # QAudioSource oddaje wszystko naraz; pętla – zabezpieczenie
            x = src.read()
            if x is None or not len(x):
                break
            t = time.perf_counter()
            if isinstance(x, tuple):                 # sztuczne źródło może podać własny czas porcji
                x, t = x
            with self.lock:
                cap = self.capture
                if cap is None:
                    return
                pk, rms = cap.feed(x, t)
                reached, silent = cap.reached, cap.silent()
            self.level.emit(pk, rms)
            if reached and not self._reached_sent:
                self._reached_sent = True
                self.reached.emit()
            if silent and not self._silent_sent:
                self._silent_sent = True
                self.failed.emit("silent")

    @Slot(float)
    def set_gain(self, g: float) -> None:
        with self.lock:
            if self.capture is not None:
                self.capture.gain = g

    @Slot(bool)
    def end(self, keep: bool) -> None:
        """Koniec nagrania: dobiera resztę z urządzenia, zamyka źródło; wynik w ``self.result``."""
        if keep:
            self.pump()
        self.end_source()
        with self.lock:
            cap, self.capture = self.capture, None
        self.result = (cap.finish() if keep else (cap.abort() or None)) if cap is not None else None

    def end_source(self) -> None:
        if self.timer is not None:
            self.timer.stop()
        if self.source is not None:
            try:
                self.source.close()
            except Exception:  # noqa: BLE001
                pass
        self.source = None


class Recorder(QObject):
    """Rejestrator w osobnym wątku (jak ``AudioWorker``). ``start`` nie czeka na urządzenie; ``stop`` / ``cancel``
    czekają na wątek (``BlockingQueuedConnection``) i zwracają ``Take`` / nic.

    Testy: ``Recorder.source_factory`` (klasa albo instancja) – funkcja ``(device_id, rate) -> źródło`` z metodami
    ``read() -> np.ndarray | (np.ndarray, perf) | None`` i ``close()``; bez urządzenia audio."""

    source_factory = None                        # hak do testów (sztuczne źródło porcji)

    level = Signal(float, float)                 # szczyt, RMS ostatniej porcji (0–1)
    failed = Signal(str)                         # "silent", "open:<opis>"
    reached = Signal()                           # nagranie doszło do ``stop_at`` (koniec zakresu I/O)
    opened = Signal(str, bool)
    _begin = Signal(object, object)
    _end = Signal(bool)
    _gain = Signal(float)

    def __init__(self, parent=None, factory=None):
        super().__init__(parent)
        self.factory = factory or type(self).source_factory or QtSource
        self.capture: Capture | None = None
        self._thread = QThread(self)
        self._worker = _Worker(self.factory)
        self._worker.moveToThread(self._thread)
        self._begin.connect(self._worker.begin)
        self._end.connect(self._worker.end, Qt.ConnectionType.BlockingQueuedConnection)
        self._gain.connect(self._worker.set_gain)
        self._worker.level.connect(self.level)
        self._worker.failed.connect(self._on_failed)
        self._worker.reached.connect(self.reached)
        self._worker.opened.connect(self.opened)
        self._thread.start()

    @property
    def active(self) -> bool:
        return self.capture is not None

    @property
    def recording(self) -> bool:
        return self.capture is not None and self.capture.path is not None

    def start(self, path: str | None = None, device_id: str | None = None, clock=None, latency_ms: float = 0.0,
              start_at: int | None = None, stop_at: int | None = None, bits: int = 16, gain: float = 1.0,
              rate: int = RATE) -> Capture:
        """Nowe nagranie (``path`` None – sam wskaźnik: „Test mikrofonu”). Poprzednie jest odrzucane."""
        if self.capture is not None:
            self.cancel()
        cap = Capture(str(path) if path else None, rate, bits, clock, latency_ms, start_at, stop_at, gain=gain)
        self.capture = cap
        self._begin.emit(device_id, cap)
        return cap

    def set_gain(self, g: float) -> None:
        self._gain.emit(float(g))

    def stop(self) -> Take | None:
        if self.capture is None:
            return None
        self._worker.result = None
        self._end.emit(True)
        self.capture = None
        return self._worker.result

    def cancel(self) -> None:
        if self.capture is None:
            return
        self._end.emit(False)
        self.capture = None

    def _on_failed(self, why: str) -> None:
        if why.startswith("open:"):
            self.capture = None
        self.failed.emit(why)

    def close(self) -> None:
        self.cancel()
        self._thread.quit()
        self._thread.wait(3000)


# ---------------------------------------------------------------- sztuczne źródło (testy, selftest)

class FakeSource:
    """Generator porcji: sinus ``freq`` (0 = cisza) w porcjach ``sizes`` (po kolei, w kółko). ``realtime`` – porcja
    dopiero, gdy minęło tyle czasu, ile już „nagrano” (jak prawdziwy mikrofon). ``times`` – własne chwile
    ``perf_counter`` porcji (``(dane, perf)``), inaczej rejestrator stempluje sam. ``limit`` – ile porcji w ogóle."""

    def __init__(self, freq: float = 440.0, sizes=(480,), amp: float = 0.5, rate: int = RATE, times=None,
                 limit: int | None = None, per_read: int = 1, realtime: bool = True):
        self.freq, self.sizes, self.amp, self.rate = freq, list(sizes), amp, rate
        self.times = list(times) if times is not None else None
        self.limit, self.per_read, self.realtime = limit, per_read, realtime
        self.t0: float | None = None
        self.pos = 0
        self.count = 0
        self.closed = False
        self.device_name = "Sztuczny mikrofon"
        self.fallback = False

    def chunk(self) -> np.ndarray | None:
        if self.limit is not None and self.count >= self.limit:
            return None
        n = self.sizes[self.count % len(self.sizes)]
        i = np.arange(self.pos, self.pos + n)
        x = (self.amp * np.sin(2 * np.pi * self.freq * i / self.rate)).astype(np.float32) if self.freq else \
            np.zeros(n, np.float32)
        self.pos += n
        self.count += 1
        return x

    def read(self):
        if self.realtime:
            now = time.perf_counter()
            if self.t0 is None:
                self.t0 = now
            if self.pos >= (now - self.t0) * self.rate:
                return None
        parts = []
        for _ in range(self.per_read):
            x = self.chunk()
            if x is None:
                break
            parts.append(x)
        if not parts:
            return None
        x = np.concatenate(parts)
        if self.times is not None and self.times:
            return x, self.times.pop(0)
        return x

    def close(self) -> None:
        self.closed = True
