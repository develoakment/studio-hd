"""Dekodowanie do podglądu: trwałe czytniki obrazu i dźwięku (PyAV) z dekodowaniem sekwencyjnym.

Odtwarzanie czyta klatki po kolei – czytnik trzyma otwarty plik i dekoduje dalej bez seek.
Seek (ok. 70 ms dla nagrań z OBS) jest robiony tylko przy skoku: przewinięciu, cofnięciu albo
przeskoku dalej niż ``FORWARD_DECODE_S``.
"""
from __future__ import annotations

import queue
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np

from studio_hd.video.lru import LRU
from studio_hd.video.media import MediaError, MediaInfo, _colorspace_enum, _open

FORWARD_DECODE_S = 2.5      # do przodu do tylu sekund dekodujemy zamiast seek (klatki kluczowe OBS co ~4 s)
FRAME_CACHE = 12            # przekonwertowane klatki na czytnik (przewijanie tam i z powrotem)
FRAME_CACHE_MB = 48         # … ale najwyżej tyle pamięci (≈ 6 klatek 1080p; podgląd w ½ mieści wszystkie 12)
EXPORT_CACHE = 2            # eksport czyta po kolei – bufor prawie niepotrzebny
IDLE_RENDERS = 300          # czytnik nieużywany przez tyle klatek jest zamykany (≈ 10 s filmu)
PREFETCH_READY = 3          # czytników przygotowanych w tle (każdy to otwarty dekoder)
PREFETCH_GAP_S = 0.3        # dalszy skok do przodu niż tyle – lepiej przygotowany czytnik niż dekodowanie na cięciu
MAX_READERS = 16            # otwartych plików na pulę
BACK_BUFFER_MB = 320        # bufor klatek przy odtwarzaniu wstecz (klip odwrócony)
BACK_MAX_FRAMES = 120


class VideoReader:
    """Klatki jednego pliku jako tablice BGRA (H×W×4, uint8), przeskalowane w swscale."""

    def __init__(self, path: str | Path, info: MediaInfo, interpolation: str = "BILINEAR",
                 cache: int = FRAME_CACHE):
        if not info.has_video:
            raise MediaError("Plik nie zawiera obrazu")
        self.path, self.info = str(path), info
        self.interpolation = interpolation
        self.c = _open(path)
        self.vs = next(s for s in self.c.streams.video if not (s.disposition & 1024))
        self.vs.thread_type = "AUTO"
        self.fps = info.fps or 30.0
        tb = self.vs.time_base
        self.offset = float(self.vs.start_time * tb) if (self.vs.start_time is not None and tb) else 0.0
        self.cs = _colorspace_enum(info.color_space)
        self._it = None              # bieżący iterator dekodera
        self._last = None            # ostatnia zdekodowana klatka av.VideoFrame
        self._last_t = -1.0          # jej czas od początku pliku (s)
        self._next_t = -1.0          # czas klatki, która zostanie zdekodowana jako następna (≈)
        self._cache = LRU(cache, FRAME_CACHE_MB)
        self._back: dict = {}        # klatki zdekodowane „wstecz” (klip odwrócony)
        self.seeks = 0               # do testów/statystyk
        self.decoded = 0

    def close(self) -> None:
        self._it = None
        self._last = None
        try:
            self.c.close()
        except Exception:  # noqa: BLE001
            pass

    def index_of(self, t: float) -> int:
        return int(t * self.fps + 1e-6)

    def _seek(self, t: float) -> None:
        self.seeks += 1
        target = t + self.offset
        self.c.seek(int(target / self.vs.time_base) if self.vs.time_base else 0, stream=self.vs,
                    backward=True, any_frame=False)
        self._it = self.c.decode(self.vs)
        self._last, self._last_t = None, -1.0

    def _advance(self):
        try:
            fr = next(self._it)
        except StopIteration:
            return None
        except Exception as e:  # noqa: BLE001 – uszkodzony pakiet: traktujemy jak koniec
            raise MediaError("Nie udało się zdekodować klatki") from e
        self.decoded += 1
        self._last = fr
        self._last_t = (fr.time - self.offset) if fr.time is not None else self._last_t + 1 / self.fps
        return fr

    def gap(self, t: float) -> float:
        """Ile sekund materiału trzeba zdekodować, żeby dojść do ``t`` (s); ``inf`` – potrzebny seek."""
        half = 0.5 / self.fps
        t = min(max(0.0, t), max(0.0, self.info.duration - 1 / self.fps))
        if self._last is not None and self._last_t - half <= t < self._last_t + half:
            return 0.0
        if self._it is None or self._last is None or t < self._last_t - half or t > self._last_t + FORWARD_DECODE_S:
            return float("inf")
        return t - self._last_t

    def needs_seek(self, t: float) -> bool:
        return self.gap(t) == float("inf")

    def _decode_to(self, t: float):
        """Zdekodowana klatka, która jest widoczna w chwili ``t`` (ostatnia o czasie <= t)."""
        half = 0.5 / self.fps
        t = min(max(0.0, t), max(0.0, self.info.duration - 1 / self.fps))
        if self._last is not None and self._last_t - half <= t < self._last_t + half:
            return self._last
        if self._it is None or self._last is None or t < self._last_t or t > self._last_t + FORWARD_DECODE_S:
            self._seek(t)
        prev = self._last
        while True:
            fr = self._advance()
            if fr is None:                       # koniec pliku – zostaje ostatnia klatka
                return self._last or prev
            if self._last_t + half > t:
                # pierwsza klatka „po” t: jeżeli zaczyna się dopiero za t, pokazujemy poprzednią (gdy jest)
                if self._last_t - half > t and prev is not None:
                    return prev
                return fr
            prev = fr

    def av_frame(self, t: float):
        """Zdekodowana klatka (av.VideoFrame, YUV z pliku) widoczna w chwili ``t`` – do eksportu bez składania."""
        fr = self._decode_to(t)
        if fr is None:
            raise MediaError("Nie udało się zdekodować klatki")
        return fr

    def frame(self, t: float, width: int, height: int, backward: bool = False) -> np.ndarray:
        """Klatka w chwili ``t`` (sekundy od początku pliku) przeskalowana do ``width``×``height`` (przed obrotem).

        ``backward`` – odtwarzanie wstecz (klip odwrócony): klatki są dekodowane grupami od klatki kluczowej
        i trzymane w osobnym buforze, zamiast seek przy każdej klatce."""
        idx = self.index_of(t)
        key = (idx, width, height)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        if backward:
            hit = self._back.get(key)
            if hit is None:
                self._fill_back(t, width, height)
                hit = self._back.get(key)
            if hit is not None:
                return hit
        elif self._back:                           # koniec odtwarzania wstecz – bufor (do 320 MB) zwalniamy
            self._back.clear()
        fr = self._decode_to(t)
        if fr is None:
            raise MediaError("Nie udało się zdekodować klatki")
        return self._convert(fr, key, width, height)

    def _fill_back(self, t: float, width: int, height: int) -> None:
        """Bufor „wstecz”: seek do klatki kluczowej ≤ t i dekodowanie do t; zostaje najwyżej
        ``BACK_BUFFER_MB`` ostatnich klatek (w docelowej rozdzielczości – 1 GOP 1080p w pełni byłby za duży)."""
        from collections import deque
        self._back.clear()
        per = max(1, width * height * 4)
        n = max(8, min(BACK_MAX_FRAMES, BACK_BUFFER_MB * 1024 * 1024 // per))
        half = 0.5 / self.fps
        t = min(max(0.0, t), max(0.0, self.info.duration - 1 / self.fps))
        self._seek(max(0.0, t - (n - 1) / self.fps))
        keep: deque = deque(maxlen=n)
        while True:
            fr = self._advance()
            if fr is None:
                break
            keep.append((self.index_of(max(0.0, self._last_t + 1e-6)), fr))
            if self._last_t + half > t:
                break
        self._it, self._last = None, None          # następne dekodowanie do przodu zacznie od seek
        for i, fr in keep:
            k = (i, width, height)
            self._back[k] = self._convert(fr, None, width, height)

    def _convert(self, fr, key, width: int, height: int) -> np.ndarray:
        rot = self.info.rotation % 360
        w, h = (height, width) if rot % 180 else (width, height)
        arr = fr.reformat(width=max(2, w), height=max(2, h), format="bgra", src_colorspace=self.cs,
                          interpolation=self.interpolation).to_ndarray()
        if rot:
            arr = np.rot90(arr, rot // 90)
        arr = np.ascontiguousarray(arr)          # wiersze z wyrównaniem → ciągła pamięć dla QImage i cache
        if key is None:
            return arr
        self._cache.put(key, arr)
        return arr


class Prefetcher:
    """Czytniki przygotowane w tle przed cięciem: plik otwarty i zdekodowany do pierwszej klatki następnego ujęcia.

    Przy odtwarzaniu długiego filmu każde cięcie w tym samym nagraniu to skok czytnika: seek do klatki kluczowej
    i dekodowanie do celu (OBS: klatki kluczowe co ~4 s, do ~300 ms). Wątek tła robi to wcześniej na drugim
    czytniku, a kompozytor podmienia go w chwili cięcia."""

    def __init__(self, factory, ready: int = PREFETCH_READY):
        self._factory = factory
        self._limit = ready
        self._jobs: queue.Queue = queue.Queue()
        self._ready: list = []             # (klucz, czas s, czytnik) – najstarsze pierwsze
        self._pending: set = set()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._closed = False
        self.hits = 0
        self.made = 0

    def request(self, key, path: str, info, t: float) -> None:
        tag = (key, round(t, 2))
        with self._lock:
            if self._closed or tag in self._pending:
                return
            if any(k == key and abs(tt - t) < 0.02 for k, tt, _r in self._ready):
                return
            self._pending.add(tag)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="studiohd-prefetch", daemon=True)
                self._thread.start()
        self._jobs.put((key, path, info, t, tag))

    def _run(self) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                return
            key, path, info, t, tag = job
            r = None
            try:
                r = self._factory(path, info)
                r._decode_to(t)
            except Exception:  # noqa: BLE001 – nieudane przygotowanie: zwykły seek przy cięciu
                if r is not None:
                    r.close()
                r = None
            drop = []
            with self._lock:
                self._pending.discard(tag)
                if self._closed:
                    drop.append(r)
                elif r is not None:
                    self.made += 1
                    self._ready.append((key, t, r))
                    while len(self._ready) > self._limit:
                        drop.append(self._ready.pop(0)[2])
            for d in drop:
                if d is not None:
                    d.close()

    def take(self, key, t: float):
        """Przygotowany czytnik, który dojdzie do ``t`` bez seek – albo None."""
        with self._lock:
            for i, (k, _tt, r) in enumerate(self._ready):
                if k == key and r.gap(t) <= PREFETCH_GAP_S:
                    self._ready.pop(i)
                    self.hits += 1
                    return r
        return None

    def close(self) -> None:
        with self._lock:
            self._closed = True
            ready, self._ready = self._ready, []
        self._jobs.put(None)
        for _k, _t, r in ready:
            r.close()


class AudioReader:
    """Dźwięk jednej ścieżki pliku jako float32 stereo w częstotliwości sekwencji."""

    def __init__(self, path: str | Path, position: int = 0, rate: int = 48000):
        import av
        self.path, self.rate = str(path), rate
        self.c = _open(path)
        streams = list(self.c.streams.audio)
        if not streams:
            raise MediaError("Plik nie zawiera dźwięku")
        self.st = streams[min(position, len(streams) - 1)]
        self.st.thread_type = "AUTO"
        tb = self.st.time_base
        self.offset = float(self.st.start_time * tb) if (self.st.start_time is not None and tb) else 0.0
        self._av = av
        self._it = None
        self._res = None
        self._buf = np.zeros((0, 2), np.float32)
        self._buf_start = 0          # numer próbki (w ``rate``) pierwszej próbki bufora
        self._eof = False
        self.seeks = 0

    def close(self) -> None:
        self._it = None
        try:
            self.c.close()
        except Exception:  # noqa: BLE001
            pass

    def _seek(self, sample: int) -> None:
        self.seeks += 1
        t = max(0.0, sample / self.rate - 0.05) + self.offset
        self.c.seek(int(t / self.st.time_base) if self.st.time_base else 0, stream=self.st, backward=True)
        self._it = self.c.decode(self.st)
        self._res = self._av.AudioResampler(format="flt", layout="stereo", rate=self.rate)
        self._buf = np.zeros((0, 2), np.float32)
        self._buf_start = None
        self._eof = False

    def _pull(self) -> bool:
        """Dekoduje kolejną ramkę do bufora. False = koniec pliku."""
        try:
            fr = next(self._it)
        except StopIteration:
            self._eof = True
            return False
        except Exception:  # noqa: BLE001 – uszkodzony pakiet audio: pomijamy
            return True
        if self._buf_start is None:
            t = (fr.time - self.offset) if fr.time is not None else 0.0
            self._buf_start = max(0, int(round(t * self.rate)))
        fr.pts = None                                # resampler liczy własny czas – nie zgłasza luk
        for out in self._res.resample(fr):
            a = out.to_ndarray().reshape(-1, 2)      # „flt” stereo = przeplatane L,R w jednym wierszu
            self._buf = np.concatenate([self._buf, a.astype(np.float32, copy=False)])
        return True

    def read(self, start: int, n: int) -> np.ndarray:
        """``n`` próbek stereo od próbki ``start`` (liczonej od początku pliku). Poza plikiem – cisza."""
        out = np.zeros((n, 2), np.float32)
        if n <= 0 or start + n <= 0:
            return out
        if start < 0:
            out[-start:] = self.read(0, n + start)
            return out
        bs = self._buf_start
        if self._it is None or bs is None or start < bs or start > bs + len(self._buf) + self.rate * 2:
            self._seek(start)
        # dekodujemy, aż bufor pokryje [start, start+n)
        while (self._buf_start is None or self._buf_start + len(self._buf) < start + n) and not self._eof:
            if not self._pull():
                break
        bs = self._buf_start or 0
        lo, hi = start - bs, start - bs + n
        if lo < 0:                                    # seek wylądował za późno (rzadkie) – początek zostaje ciszą
            avail = self._buf[0:max(0, hi)]
            out[-lo:-lo + len(avail)] = avail
        else:
            avail = self._buf[lo:hi]
            out[:len(avail)] = avail
        # bufor: zostawiamy krótki ogon (przewijanie wstecz o ułamek sekundy bez seek)
        keep_from = max(0, lo - self.rate // 2)
        if keep_from > self.rate:
            self._buf = self._buf[keep_from:]
            self._buf_start = bs + keep_from
        return out


class ReaderPool:
    """Otwarte czytniki według klucza (np. medium + ścieżka osi). Najdawniej używany jest zamykany."""

    def __init__(self, factory, limit: int = MAX_READERS):
        self._factory = factory
        self._limit = limit
        self._items: OrderedDict = OrderedDict()
        self._used: dict = {}              # klucz → numer klatki (``tick``) ostatniego użycia
        self._failed: set = set()
        self.lock = threading.Lock()
        self.ticks = 0

    def get(self, key, *args):
        r = self._items.get(key)
        self._used[key] = self.ticks
        if r is not None:
            self._items.move_to_end(key)
            return r
        if key in self._failed:
            return None
        try:
            r = self._factory(*args)
        except (MediaError, OSError, StopIteration):
            self._failed.add(key)
            return None
        self._items[key] = r
        while len(self._items) > self._limit:
            k, old = self._items.popitem(last=False)
            self._used.pop(k, None)
            old.close()
        return r

    def peek(self, key):
        return self._items.get(key)

    def replace(self, key, reader) -> None:
        """Czytnik przygotowany w tle zastępuje bieżący (np. ustawiony już na pierwszej klatce następnego ujęcia)."""
        old = self._items.pop(key, None)
        if old is not None and old is not reader:
            old.close()
        self._items[key] = reader
        self._used[key] = self.ticks
        self._failed.discard(key)
        while len(self._items) > self._limit:
            k, o = self._items.popitem(last=False)
            self._used.pop(k, None)
            o.close()

    def tick(self, idle: int = IDLE_RENDERS) -> None:
        """Kolejna klatka; co 30 klatek zamyka czytniki nieużywane od ``idle`` klatek (długie filmy: dziesiątki
        nagrań i ujęć – każdy otwarty dekoder to bufory rzędu 100 MB)."""
        self.ticks += 1
        if self.ticks % 30:
            return
        for k in [k for k in self._items if self.ticks - self._used.get(k, 0) > idle]:
            self._items.pop(k).close()
            self._used.pop(k, None)

    def __len__(self) -> int:
        return len(self._items)

    def forget_failures(self) -> None:
        self._failed.clear()

    def close(self) -> None:
        for r in self._items.values():
            r.close()
        self._items.clear()
        self._used.clear()
