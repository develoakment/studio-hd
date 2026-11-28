"""Zmiana tempa dźwięku z zachowaną wysokością (etap 18) – WSOLA na numpy, jakość podglądu.

Ramka 40 ms, nakładka 50 % (okno Hanna sumuje się do 1), przesunięcie ramki szukane korelacją w oknie ±10 ms
tak, żeby ramka jak najlepiej przedłużała poprzednią. Wejście czytane z funkcji ``read(start, n)`` na
bezwzględnej siatce próbek (``AudioMixer.mix``) – ten sam punkt startu daje zawsze ten sam wynik.
Próbka wyjścia ``j`` odpowiada mniej więcej próbce wejścia ``start + j * rate``.
"""
from __future__ import annotations

from typing import Callable

import numpy as np

FRAME_S = 0.040
SEEK_S = 0.010
DECIM = 2                    # korelacja liczona na co drugiej próbce (mono) – 4× mniej mnożeń

Reader = Callable[[int, int], np.ndarray]


class Stretcher:
    """Strumieniowy WSOLA: ``read(n)`` zwraca ``n`` próbek (n × 2, float32) zagranych w tempie ``rate``."""

    def __init__(self, read: Reader, start: int, rate: float, sample_rate: int = 48000):
        self._src = read
        self.start, self.rate = int(start), float(rate)
        w = int(round(sample_rate * FRAME_S))
        self.W = w - (w % (2 * DECIM))                   # parzysta, podzielna przez decymację
        self.Hs = self.W // 2                            # krok wyjścia
        self.Ha = self.Hs * self.rate                    # krok wejścia
        self.delta = int(round(sample_rate * SEEK_S))
        n = np.arange(self.W)
        self.win = (0.5 - 0.5 * np.cos(2 * np.pi * n / self.W)).astype(np.float32)[:, None]   # Hann okresowy
        self._k = 0                                      # numer następnej ramki
        self._prev: int | None = None                    # początek (wejście) poprzedniej ramki
        self._ola = np.zeros((self.W, 2), np.float32)    # ogon nakładania: [k*Hs - Hs, k*Hs + Hs) wyjścia
        self._out = np.zeros((0, 2), np.float32)         # gotowe próbki, jeszcze nieoddane
        self._buf = np.zeros((0, 2), np.float32)         # bufor wejścia od próbki ``_base``
        self._base = int(start)

    # ------------------------------------------------------------------ wejście
    def _get(self, a: int, b: int) -> np.ndarray:
        """Próbki wejścia [a, b) – z bufora, brakujące dociągane z ``read`` (przed zerem cisza)."""
        if a < self._base:                               # nie powinno się zdarzyć – czytamy bez bufora
            return self._read(a, b - a)
        end = self._base + len(self._buf)
        if b > end:
            more = self._read(end, max(b - end, self.Hs))
            self._buf = np.concatenate([self._buf, more]) if len(self._buf) else more
        return self._buf[a - self._base:b - self._base]

    def _read(self, a: int, n: int) -> np.ndarray:
        if n <= 0:
            return np.zeros((0, 2), np.float32)
        if a >= 0:
            return np.asarray(self._src(a, n), np.float32).reshape(n, 2)
        out = np.zeros((n, 2), np.float32)
        if a + n > 0:
            out[-a:] = np.asarray(self._src(0, a + n), np.float32).reshape(a + n, 2)
        return out

    def _trim(self, keep_from: int) -> None:
        cut = keep_from - self._base
        if cut > 4 * self.W:
            self._buf = self._buf[cut:]
            self._base = keep_from

    # ------------------------------------------------------------------ ramki
    def _nominal(self, k: int) -> int:
        # ramka 0 leży pół ramki przed startem – pierwsze oddane próbki mają już pełną sumę okien
        return self.start + int(round((k - 1) * self.Ha))

    def _frame(self) -> None:
        k, W, Hs, d = self._k, self.W, self.Hs, self.delta
        nom = self._nominal(k)
        if self._prev is None:
            p = nom
        else:
            nat = self._prev + Hs                        # naturalne przedłużenie poprzedniej ramki
            if abs(nat - nom) <= d // 4:
                p = nat                                  # ~1× albo blisko – bez szukania
            else:
                tmpl = self._get(nat, nat + W).sum(axis=1)[::DECIM]
                reg = self._get(nom - d, nom + d + W).sum(axis=1)[::DECIM]
                corr = np.correlate(reg, tmpl, mode="valid")
                e = np.cumsum(np.concatenate([[0.0], reg.astype(np.float64) ** 2]))
                m = len(tmpl)
                energy = np.sqrt(np.maximum(e[m:m + len(corr)] - e[:len(corr)], 1e-9))
                best = int(np.argmax(corr / energy))
                p = nom - d + best * DECIM
        seg = self._get(p, p + W) * self.win
        self._ola += seg
        if k >= 1:                                       # ramka 0 wypełnia tylko część „przed startem”
            self._out = np.concatenate([self._out, self._ola[:Hs]]) if len(self._out) else self._ola[:Hs].copy()
        self._ola = np.concatenate([self._ola[Hs:], np.zeros((Hs, 2), np.float32)])
        self._prev = p
        self._k = k + 1
        self._trim(min(p + Hs, self._nominal(k + 1) - d) - W)

    def read(self, n: int) -> np.ndarray:
        while len(self._out) < n:
            self._frame()
        out, self._out = self._out[:n], self._out[n:]
        return np.clip(out, -1.0, 1.0)


def stretch(read: Reader, start: int, rate: float, n: int, sample_rate: int = 48000) -> np.ndarray:
    """``n`` próbek od ``start`` zagranych w tempie ``rate`` (do testów i jednorazowych porcji)."""
    return Stretcher(read, start, rate, sample_rate).read(n)
