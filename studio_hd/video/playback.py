"""Odtwarzanie sekwencji: wątek renderujący klatki, wątek dźwięku (QAudioSink) i zegar.

Zegarem jest dźwięk: pozycja = próbki zapisane do urządzenia − próbki jeszcze w buforze.
Bez urządzenia audio (albo przy prędkości powyżej ``STRETCH_MAX`` i przy odtwarzaniu wstecz) zegar liczy czas
rzeczywisty. Etap 18: prędkość podglądu ``Player.rate`` (``RATES``, 0,25×–10×) – do 2× dźwięk z zachowaną
wysokością (``stretch.Stretcher``), wyżej cisza; głowica może stać za końcem sekwencji (``PAST_END_S``).
Renderowanie: „wygrywa najnowsze żądanie” – gdy klatka liczy się za długo, starsze żądania przepadają.
"""
from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np
from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal, Slot

from studio_hd.video.compositor import AudioMixer, Compositor
from studio_hd.video.snapshot import Freezer, freeze
from studio_hd.video.stretch import Stretcher
from studio_hd.video.timeline import TICKS_PER_SECOND, MediaPool, Sequence, frame_ticks, snap_to_frame

AUDIO_BUFFER_S = 0.12        # bufor urządzenia (opóźnienie startu/zatrzymania)
AUDIO_CHUNK = 960            # próbek na porcję miksu (20 ms)
SHUTTLE_SPEEDS = (1, 2, 4, 8)
RATES = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 10.0)   # prędkości podglądu (etap 18)
STRETCH_MAX = 2.0            # do tej prędkości dźwięk gra (time-stretch), powyżej – cisza
FAST_FRAME_S = 1 / 30        # powyżej 2× klatki żądane najwyżej 30 razy na sekundę
PAST_END_S = 600             # jak daleko za koniec sekwencji może stanąć głowica


def nearest_rate(r) -> float:
    """Najbliższa prędkość z ``RATES`` (wartość z ustawień może być dowolna)."""
    try:
        r = float(r)
    except (TypeError, ValueError):
        return 1.0
    if r != r:                                   # NaN
        return 1.0
    return min(RATES, key=lambda x: abs(x - r))


def step_rate(r: float, direction: int) -> float:
    """Następna (``direction`` > 0) albo poprzednia prędkość z ``RATES``; na końcu listy bez zmian."""
    i = RATES.index(nearest_rate(r))
    return RATES[max(0, min(len(RATES) - 1, i + (1 if direction > 0 else -1)))]


def rate_label(r: float, comma: bool = True) -> str:
    """„1×”, „0,5×”, „1,25×” (``comma=False`` – „0.5×” dla angielskiego interfejsu)."""
    txt = f"{r:g}"
    return (txt.replace(".", ",") if comma else txt) + "×"


def snapshot(seq: Sequence, pool: MediaPool | None = None) -> Sequence:
    """Niezależna kopia sekwencji dla wątków (GUI może w tym czasie edytować oryginał)."""
    return freeze(seq, pool)


class RenderWorker(QThread):
    frame_ready = Signal(object, object)         # QImage, czas (ticki – nie mieszczą się w int32)

    def __init__(self, pool: MediaPool, parent=None):
        super().__init__(parent)
        self.pool = pool
        self._cond = threading.Condition()
        self._req: tuple | None = None
        self._quit = False
        self._reset = False
        self.reset_done = threading.Event()
        self.rendered = 0

    def request(self, seq: Sequence, t: int, scale: float, ahead: bool = False) -> None:
        """``ahead`` – odtwarzanie: czytniki następnych ujęć przygotowywane w tle (przy przewijaniu nie)."""
        with self._cond:
            self._req = (seq, t, scale, ahead)
            self._cond.notify()

    def stop(self) -> None:
        with self._cond:
            self._quit = True
            self._cond.notify()
        self.wait(3000)

    def reset(self, wait: float = 2.0) -> bool:
        """Zamyka wszystkie czytniki kompozytora (etap 10: czyszczenie cache proxy – Windows nie usunie otwartego
        pliku). Czeka do ``wait`` s na wątek renderu."""
        self.reset_done.clear()
        with self._cond:
            self._reset = True
            self._cond.notify()
        if not self.isRunning():
            return True
        return self.reset_done.wait(wait)

    def run(self) -> None:
        comp = Compositor(self.pool)
        try:
            while True:
                with self._cond:
                    while self._req is None and not self._quit and not self._reset:
                        self._cond.wait()
                    if self._quit:
                        return
                    if self._reset:
                        self._reset = False
                        comp.close()
                        comp = Compositor(self.pool)
                        self.reset_done.set()
                        continue
                    seq, t, scale, ahead = self._req
                    self._req = None
                comp.look_ahead = ahead
                try:
                    img = comp.render(seq, t, scale)
                except Exception:  # noqa: BLE001 – uszkodzony plik nie może zatrzymać podglądu
                    continue
                self.rendered += 1
                self.frame_ready.emit(img, t)
        finally:
            comp.close()


class AudioWorker(QObject):
    """Żyje w osobnym wątku. Miksuje sekwencję i pcha próbki do QAudioSink."""

    started = Signal(bool, int)                  # True = urządzenie działa; numer sesji odtwarzania

    def __init__(self, pool: MediaPool, rate: int = 48000):
        super().__init__()
        self.pool, self.rate = pool, rate
        self.seq: Sequence | None = None
        self.sink = None
        self.io = None
        self.mixer: AudioMixer | None = None
        self.timer: QTimer | None = None
        self.solo: set[str] = set()
        self.mute: set[str] = set()              # etap 28: ścieżki wyciszone na czas nagrywania głosu
        self.mute_all = False                    # … albo cały dźwięk (nagrywanie bez słuchawek)
        self._fmt_float = True
        self._start_sample = 0
        self._written = 0
        self._gen = 0
        self._tempo = 1.0
        self._stretch: Stretcher | None = None
        # (pozycja w próbkach, perf_counter, sesja) – czytane z wątku GUI; przypisanie krotki jest atomowe
        self.clock: tuple[float, float, int] | None = None
        # poziomy porcji dla wskaźników: (koniec porcji w próbkach, sesja, {uid ścieżki: (szczyt, RMS)})
        self.levels: deque = deque(maxlen=64)
        self.levels_lock = threading.Lock()

    @Slot(object, object, int, float)
    def play(self, seq: Sequence, sample: int, gen: int, tempo: float = 1.0) -> None:
        """``tempo`` ≠ 1 – miks przepuszczany przez time-stretch (wysokość dźwięku bez zmian)."""
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
        self.halt()
        self.seq = seq
        self._gen = gen
        self._tempo = float(tempo)
        if self.mixer is None:
            self.mixer = AudioMixer(self.pool, self.rate)
            self.timer = QTimer(self)
            self.timer.setTimerType(Qt.TimerType.PreciseTimer)
            self.timer.timeout.connect(self._fill)
        dev = QMediaDevices.defaultAudioOutput()
        if dev.isNull():
            self.started.emit(False, gen)
            return
        fmt = QAudioFormat()
        fmt.setSampleRate(self.rate)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
        self._fmt_float = dev.isFormatSupported(fmt)
        if not self._fmt_float:
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if not dev.isFormatSupported(fmt):
                self.started.emit(False, gen)
                return
        self.sink = QAudioSink(dev, fmt, self)
        self.sink.setBufferSize(int(self.rate * AUDIO_BUFFER_S) * self._frame_bytes())
        self.io = self.sink.start()
        if self.io is None:
            self.sink = None
            self.started.emit(False, gen)
            return
        self._start_sample, self._written = sample, 0
        self._stretch = self.make_stretcher(sample)
        self.clock = (float(sample), time.perf_counter(), gen)
        self._fill()
        self.timer.start(5)
        self.started.emit(True, gen)

    def make_stretcher(self, sample: int) -> Stretcher | None:
        if self._tempo == 1.0:
            return None
        return Stretcher(lambda a, n: self.mixer.mix(self.seq, a, n, self.solo or None, mute=self.mute or None),
                         sample, self._tempo, self.rate)

    @Slot(object)
    def set_seq(self, seq: Sequence) -> None:
        self.seq = seq

    @Slot(object)
    def set_solo(self, solo: set) -> None:
        self.solo = set(solo)

    @Slot(object, bool)
    def set_mute(self, mute: set, everything: bool) -> None:
        self.mute = set(mute or ())
        self.mute_all = bool(everything)

    @Slot()
    def halt(self) -> None:
        if self.timer is not None:
            self.timer.stop()
        if self.sink is not None:
            self.sink.stop()
            self.sink.deleteLater()
        self.sink = self.io = None
        self.clock = None
        self._stretch = None

    @Slot()
    def shutdown(self) -> None:
        self.halt()
        if self.mixer is not None:
            self.mixer.close()
            self.mixer = None

    def _frame_bytes(self) -> int:
        return 8 if self._fmt_float else 4

    def _fill(self) -> None:
        if self.sink is None or self.io is None or self.seq is None:
            return
        fb = self._frame_bytes()
        free = self.sink.bytesFree() // fb
        while free >= AUDIO_CHUNK // 4:
            n = min(free, AUDIO_CHUNK)
            if self._stretch is not None:
                data = self._stretch.read(n)
                end = self._start_sample + (self._written + n) * self._tempo
            else:
                pos = self._start_sample + self._written
                data = self.mixer.mix(self.seq, pos, n, self.solo or None, mute=self.mute or None)
                end = pos + n
            with self.levels_lock:
                self.levels.append((end, self._gen, self.mixer.levels))
            if self.mute_all:
                data = np.zeros_like(data)
            if not self._fmt_float:
                data = (data * 32767).astype(np.int16)
            written = self.io.write(data.tobytes())
            if written <= 0:
                break
            self._written += written // fb
            free -= written // fb
        queued = (self.sink.bufferSize() - self.sink.bytesFree()) / fb
        # zegar w próbkach sekwencji: zagrane próbki wyjścia × tempo
        self.clock = (self._start_sample + (self._written - queued) * self._tempo, time.perf_counter(), self._gen)


class Player(QObject):
    """Transport podglądu dla jednej sekwencji (odtwórz/pauza/przewijanie/J-K-L)."""

    position_changed = Signal(object)            # ticki (wyrównane do klatki; > int32)
    playing_changed = Signal(bool)
    rate_changed = Signal(float)                 # etap 18: wybrana prędkość podglądu
    frame_ready = Signal(object)                 # QImage
    audio_available = Signal(bool)
    _audio_play = Signal(object, object, int, float)
    _audio_halt = Signal()
    _audio_seq = Signal(object)
    _audio_solo = Signal(object)
    _audio_mute = Signal(object, bool)
    _audio_shutdown = Signal()

    def __init__(self, pool: MediaPool, parent=None, audio: bool = True):
        super().__init__(parent)
        self.pool = pool
        self.seq: Sequence | None = None
        self._snap: Sequence | None = None
        self._freezer = Freezer()                # kopie dla wątków: niezmienione klipy współdzielone (etap 9)
        self.scale = 0.5
        self.position = 0
        self.speed = 0.0                         # 0 = pauza, ujemne = do tyłu (prędkość bieżącej sesji)
        self.rate = 1.0                          # prędkość wybrana dla Spacji / Odtwórz (etap 18)
        self._shuttling = False                  # sesja z J/L (prędkości SHUTTLE_SPEEDS, niezależne od rate)
        self._last_tick = 0.0
        self.loop_range: tuple[int, int] | None = None
        self._play_from = 0
        self._wall0 = 0.0
        self._audio_ok = False
        self._audio_wait = False             # czekamy, aż urządzenie audio ruszy (obraz stoi)
        self._gen = 0
        self._last_req = -1
        self._shown = -1
        # etap 28 (nagrywanie głosu): ``free_run`` – odtwarzanie nie staje na końcu sekwencji (nagranie ją wydłuża),
        # ``jump_guard`` – wołane przed każdym skokiem głowicy (komentarz kończy się przed skokiem)
        self.free_run = False
        self.jump_guard = None

        self.render = RenderWorker(pool, self)
        self.render.frame_ready.connect(self._on_frame, Qt.ConnectionType.QueuedConnection)
        self.render.start()

        self.audio_enabled = audio
        self._athread: QThread | None = None
        self._aworker: AudioWorker | None = None
        if audio:
            self._athread = QThread(self)
            self._aworker = AudioWorker(pool)
            self._aworker.moveToThread(self._athread)
            self._audio_play.connect(self._aworker.play)
            self._audio_halt.connect(self._aworker.halt)
            self._audio_seq.connect(self._aworker.set_seq)
            self._audio_solo.connect(self._aworker.set_solo)
            self._audio_mute.connect(self._aworker.set_mute)
            self._audio_shutdown.connect(self._aworker.shutdown, Qt.ConnectionType.BlockingQueuedConnection)
            self._aworker.started.connect(self._on_audio_started)
            self._athread.start()

        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(4)
        self.timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------ stan
    def set_sequence(self, seq: Sequence | None, position: int = 0) -> None:
        """Nowa sekwencja; ``position`` – głowica zapamiętana w zakładce (etap 25), od razu ta klatka."""
        self.pause()
        self.seq = seq
        self.position = 0
        if seq is not None and position:
            self.position = max(0, min(snap_to_frame(int(position), seq.fps), self.max_position()))
        self.refresh()

    def refresh(self) -> None:
        """Sekwencja się zmieniła (edycja) – nowa kopia dla wątków i ponowne narysowanie klatki."""
        if self.seq is None:
            self._snap = None
            return
        self._snap = self._freezer.freeze(self.seq, self.pool)
        if self._aworker is not None:
            self._audio_seq.emit(self._snap)
        self._last_req = -1
        self._request(self.position)

    def reset_readers(self) -> bool:
        """Czytniki podglądu zamknięte (pliki proxy można usunąć); następna klatka otworzy je od nowa."""
        ok = self.render.reset()
        self._last_req = -1
        self._request(self.position)
        return ok

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self._last_req = -1
        self._request(self.position)

    def set_solo(self, uids: set[str]) -> None:
        if self._aworker is not None:
            self._audio_solo.emit(set(uids))

    def set_mute(self, uids=None, everything: bool = False) -> None:
        """Etap 28: ścieżki wyciszone w podglądzie (albo cały dźwięk) – zegar dźwięku biegnie dalej."""
        if self._aworker is not None:
            self._audio_mute.emit(set(uids or ()), bool(everything))

    def _guard(self) -> None:
        """Etap 28: przed skokiem głowicy (przewijanie, J/L, pętla I/O) – ``jump_guard`` kończy nagrywany komentarz."""
        g = self.jump_guard
        if g is not None:
            g()

    @property
    def playing(self) -> bool:
        return self.speed != 0

    @property
    def duration(self) -> int:
        return self.seq.duration if self.seq else 0

    def _ft(self) -> int:
        return frame_ticks(self.seq.fps) if self.seq else 1

    def _rate(self) -> int:
        return self.seq.sample_rate if self.seq else 48000

    def max_position(self) -> int:
        """Najdalsza pozycja głowicy: ``PAST_END_S`` za końcem sekwencji (etap 18 – wstawianie za końcem)."""
        if self.seq is None:
            return 0
        return snap_to_frame(self.duration + PAST_END_S * TICKS_PER_SECOND, self.seq.fps)

    def last_frame(self) -> int:
        """Ostatnia klatka sekwencji (koniec odtwarzania, „Na koniec”)."""
        return max(0, self.duration - self._ft())

    # ------------------------------------------------------------------ transport
    def seek(self, t: int) -> None:
        if self.seq is None:
            return
        self._guard()
        t = max(0, min(snap_to_frame(t, self.seq.fps), self.max_position()))
        self.position = t
        if self.playing:
            self._start(self.speed)
        self._request(t)
        self.position_changed.emit(t)

    def peek(self, t: int | None) -> None:
        """Pokazuje klatkę ``t`` bez ruszania głowicy (podgląd krawędzi przy przycinaniu); None = powrót."""
        if self.seq is None or self.playing:
            return
        if t is None:
            self._last_req = -1
            self._request(self.position)
        else:
            self._request(snap_to_frame(t, self.seq.fps))

    def step(self, frames: int) -> None:
        self.pause()
        self.seek(self.position + frames * self._ft())

    def play(self, keep: bool = False) -> None:
        """``keep`` (etap 28 – nagrywanie głosu za końcem): odtwarzanie od głowicy także na końcu / za końcem."""
        if self.seq is None or (self.duration <= 0 and not keep):
            return
        if not keep and self.position >= self.last_frame():    # na końcu albo za końcem – od początku
            self.position = 0
        if self.loop_range and not (self.loop_range[0] <= self.position < self.loop_range[1]):
            self.position = self.loop_range[0]
        self._shuttling = False
        self._start(self.rate)

    def set_rate(self, rate: float) -> None:
        """Prędkość podglądu (Spacja / Odtwórz). W trakcie odtwarzania – od bieżącej pozycji, bez skoku."""
        rate = nearest_rate(rate)
        if rate == self.rate:
            return
        self.rate = rate
        if self.playing and not self._shuttling and self.seq is not None:
            now = min(snap_to_frame(self.clock(), self.seq.fps), self.last_frame())
            self.position = max(self.position, now)
            self._start(rate)
        self.rate_changed.emit(rate)

    def pause(self) -> None:
        if not self.playing:
            return
        self.speed = 0.0
        self.timer.stop()
        if self._aworker is not None:
            self._audio_halt.emit()
        self._audio_ok = False
        self.playing_changed.emit(False)
        self._request(self.position)

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def shuttle(self, direction: int) -> None:
        """J/L: kolejne naciśnięcia przyspieszają (1×, 2×, 4×, 8×); K zatrzymuje (``direction`` 0).
        Niezależne od ``rate``; przy odtwarzaniu Spacją L przechodzi na następną szybszą prędkość J/L."""
        if direction == 0 or self.seq is None:
            self.pause()
            return
        self._guard()
        if self.speed and (self.speed > 0) == (direction > 0):
            mag = next((s for s in SHUTTLE_SPEEDS if s > abs(self.speed)), SHUTTLE_SPEEDS[-1])
        else:
            mag = 1
        if direction > 0 and self.position >= self.last_frame():
            self.position = 0
        if direction < 0 and self.position > self.last_frame():    # wstecz zza końca – od ostatniej klatki
            self.position = self.last_frame()
        self._shuttling = True
        self._start(float(mag if direction > 0 else -mag))

    def _start(self, speed: float) -> None:
        was = self.playing
        self.speed = float(speed)
        self._play_from = self.position
        self._wall0 = time.perf_counter()
        self._last_tick = 0.0
        self._audio_ok = False
        self._gen += 1
        sound = 0 < self.speed <= STRETCH_MAX
        self._audio_wait = self._aworker is not None and sound
        if self._aworker is not None:
            if sound:
                sample = int(round(self.position * self._rate() / TICKS_PER_SECOND))
                self._audio_play.emit(self._snap, sample, self._gen, self.speed)
            else:
                self._audio_halt.emit()
        self.timer.start()
        if not was:
            self.playing_changed.emit(True)

    @Slot(bool, int)
    def _on_audio_started(self, ok: bool, gen: int) -> None:
        if gen != self._gen:
            return
        self._audio_ok = ok and 0 < self.speed <= STRETCH_MAX
        if self._audio_wait and not ok:          # brak urządzenia – zegar ścienny od tej chwili
            self._play_from, self._wall0 = self.position, time.perf_counter()
        self._audio_wait = False
        self.audio_available.emit(ok)

    def clock(self) -> int:
        """Bieżący czas odtwarzania (ticki, niewyrównane)."""
        if not self.playing:
            return self.position
        if self._audio_wait:
            if time.perf_counter() - self._wall0 < 0.4:
                return self._play_from               # obraz rusza razem z dźwiękiem
            self._audio_wait = False                 # urządzenie milczy – zegar ścienny
            self._play_from, self._wall0 = self.position, time.perf_counter()
        if self._audio_ok and 0 < self.speed <= STRETCH_MAX and self._aworker is not None:
            c = self._aworker.clock
            if c is not None and c[2] == self._gen:
                pos, stamp, _g = c
                ahead = min(time.perf_counter() - stamp, 0.05) * self.speed
                return max(self._play_from, int((pos / self._rate() + ahead) * TICKS_PER_SECOND))
        return self._play_from + int((time.perf_counter() - self._wall0) * self.speed * TICKS_PER_SECOND)

    def clock_at(self, perf: float) -> int | None:
        """Etap 28: chwila osi (ticki, niewyrównane) grana w chwili ``perf`` (``time.perf_counter``) – wyrównanie
        nagrania głosu do zegara podglądu (dźwięku). None – odtwarzanie stoi albo jeszcze nie ruszyło.
        Czytane z wątku rejestratora (same odczyty atrybutów)."""
        from studio_hd.video.recorder import align_start
        speed = self.speed
        if speed <= 0 or self.seq is None or self._audio_wait:
            return None
        rate = self._rate()
        w = self._aworker
        if self._audio_ok and speed <= STRETCH_MAX and w is not None:
            c = w.clock
            if c is not None and c[2] == self._gen:
                pos, stamp, _g = c
                return align_start(pos, stamp, perf, 0.0, rate, speed)
        return self._play_from + int((perf - self._wall0) * speed * TICKS_PER_SECOND)

    def current_levels(self) -> dict | None:
        """Poziomy porcji, która właśnie gra (zgodnie z zegarem dźwięku); None – brak odtwarzania z dźwiękiem."""
        w = self._aworker
        if w is None or not self._audio_ok or not self.playing:
            return None
        now = self.clock() * self._rate() / TICKS_PER_SECOND
        with w.levels_lock:
            items = list(w.levels)
        best = None
        for end, gen, lv in items:
            if gen != self._gen:
                continue
            if end - AUDIO_CHUNK <= now or best is None:
                best = lv
            if end > now:
                break
        return best

    def _tick(self) -> None:
        if self.seq is None:
            return
        t = snap_to_frame(self.clock(), self.seq.fps)
        end = self.duration
        lo, hi = self.loop_range or (0, end)
        if self.free_run and not self.loop_range:        # nagrywanie głosu za końcem – oś rośnie
            hi = self.max_position()
        if self.speed > 0 and t >= hi - self._ft() // 2:
            if self.loop_range:
                self._guard()
                self.position = lo
                self._start(self.speed)
                return
            self.position = self.last_frame()
            self.pause()
            self.position_changed.emit(self.position)
            return
        if self.speed < 0 and t <= 0:
            self.position = 0
            self.pause()
            self.position_changed.emit(0)
            return
        if self.speed > 0 and t < self.position:     # zegar audio nie cofa obrazu
            return
        if abs(self.speed) > STRETCH_MAX:            # szybko: najwyżej ~30 klatek na sekundę (dekoder i GUI)
            now = time.perf_counter()
            if now - self._last_tick < FAST_FRAME_S:
                return
            self._last_tick = now
        if t != self.position:
            self.position = t
            self._request(t)
            self.position_changed.emit(t)

    # ------------------------------------------------------------------ obraz
    def _request(self, t: int) -> None:
        if self._snap is None or t == self._last_req:
            return
        self._last_req = t
        self.render.request(self._snap, t, self.scale, self.speed > 0)

    @Slot(object, object)
    def _on_frame(self, img, t: int) -> None:
        self._shown = t
        self.frame_ready.emit(img)

    def close(self) -> None:
        self.timer.stop()
        self.speed = 0.0
        self.render.stop()
        if self._athread is not None:
            self._audio_shutdown.emit()
            self._athread.quit()
            self._athread.wait(3000)
