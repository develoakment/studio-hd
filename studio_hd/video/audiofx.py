"""Dźwięk trybu Wideo: decybele, wejście/wyjście (równa moc), panorama, obwiednia głośności, ściszanie muzyki
pod głosem, głośność wg ITU-R BS.1770-4 (LUFS), ogranicznik true-peak i odszumianie (bramkowanie widmowe).

Wszystko liczone wektorowo w numpy (bez scipy). Funkcje zależne od czasu biorą **bezwzględne** numery próbek
(względem początku klipu albo osi), więc wynik nie zależy od tego, jak miks jest pocięty na porcje – podgląd
(porcje 20 ms) i eksport (1024 próbki) dają te same próbki.
"""
from __future__ import annotations

import math
import threading
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import numpy as np

# ---------------------------------------------------------------- decybele

MIN_DB = -60.0              # najniższa wartość w UI; poniżej = „−∞” (cisza)
MAX_DB = 12.0
SILENT_DB = -61.0           # wartość pola w UI, która oznacza „−∞”


def db_to_gain(db: float | None) -> float:
    if db is None or db < MIN_DB - 0.25:
        return 0.0
    return float(10.0 ** (db / 20.0))


def gain_to_db(gain: float) -> float:
    """Mnożnik → dB; cisza (≤ −60,25 dB) = −inf."""
    if gain <= 0 or 20 * math.log10(gain) < MIN_DB - 0.25:
        return float("-inf")
    return 20.0 * math.log10(gain)


def ui_db(gain: float) -> float:
    """Wartość pola dB w interfejsie (−∞ → ``SILENT_DB``), zaokrąglona do 0,1 dB."""
    db = gain_to_db(gain)
    return SILENT_DB if db == float("-inf") else round(max(MIN_DB, min(MAX_DB, db)), 1)


def from_ui_db(db: float) -> float:
    return 0.0 if db <= SILENT_DB + 0.01 else db_to_gain(db)


def format_db(gain: float) -> str:
    db = gain_to_db(gain)
    if db == float("-inf"):
        return "−∞ dB"
    s = f"{db:+.1f}".replace(".", ",").replace("-", "−")
    return ("0,0" if s in ("+0,0", "−0,0") else s) + " dB"


def clip_gain(c) -> float:
    """Stała głośność klipu: ``volume`` × korekta z normalizacji (``gain_norm`` w dB)."""
    return float(c.props.get("volume", 1.0)) * db_to_gain(float(c.props.get("gain_norm", 0.0) or 0.0))


# ---------------------------------------------------------------- wejście / wyjście, panorama, obwiednia

def fade_ticks(c) -> tuple[int, int]:
    """Długości wejścia i wyjścia (ticki) przycięte do długości klipu."""
    dur = c.duration
    fi = max(0, int(c.props.get("fade_in", 0) or 0))
    fo = max(0, int(c.props.get("fade_out", 0) or 0))
    if fi + fo > dur and fi + fo > 0:
        k = dur / (fi + fo)
        fi, fo = int(fi * k), int(fo * k)
    return fi, fo


def fade_gain(rel: np.ndarray, dur: int, fade_in: int, fade_out: int) -> np.ndarray | None:
    """Krzywa równej mocy (sinus): pierwsza próbka 0, w połowie wejścia −3 dB. ``rel`` – próbki od początku klipu.

    Wszystkie argumenty w próbkach. None = bez zmian (poza wejściem i wyjściem).
    """
    g = None
    if fade_in > 0 and rel[0] < fade_in:
        x = np.clip(rel.astype(np.float64) / fade_in, 0.0, 1.0)
        g = np.sin(0.5 * np.pi * x)
    if fade_out > 0 and rel[-1] >= dur - fade_out:
        x = np.clip((dur - rel.astype(np.float64)) / fade_out, 0.0, 1.0)
        go = np.sin(0.5 * np.pi * x)
        g = go if g is None else g * go
    return None if g is None else g.astype(np.float32)


def pan_gains(pan: float) -> tuple[float, float]:
    """Panorama prawem równej mocy (cos/sin), środek = bez zmian: L² + R² = 2 dla każdej wartości."""
    pan = max(-1.0, min(1.0, float(pan)))
    if pan == 0.0:
        return 1.0, 1.0
    th = (pan + 1.0) * math.pi / 4.0
    return math.sqrt(2.0) * math.cos(th), math.sqrt(2.0) * math.sin(th)


ENV_STEP = 240              # obwiednia: wartość z klatek co 5 ms (48 kHz), między nimi liniowo


def envelope(c, rel0: int, n: int, tps: float, default: float) -> np.ndarray:
    """Obwiednia głośności (klatki ``kf["volume"]``) dla próbek [rel0, rel0+n) liczonych od początku klipu.

    Siatka 5 ms jest liczona od początku klipu – wynik nie zależy od podziału na porcje.
    """
    from studio_hd.video import keyframes as KF
    g0 = rel0 // ENV_STEP
    g1 = (rel0 + n - 1) // ENV_STEP + 1
    xs = np.arange(g0, g1 + 1, dtype=np.int64) * ENV_STEP
    ys = np.array([float(KF.value_at(c, "volume", int(round(x * tps)), default)) for x in xs], np.float64)
    pos = np.arange(rel0, rel0 + n, dtype=np.float64)
    return np.interp(pos, xs.astype(np.float64), ys).astype(np.float32)


# ---------------------------------------------------------------- ściszanie muzyki pod głosem

DUCK_DB = -12.0
DUCK_ATTACK_S = 0.2         # muzyka cichnie przez 0,2 s przed głosem (analiza z wyprzedzeniem)
DUCK_RELEASE_S = 0.6        # i wraca przez 0,6 s po nim
VAD_WIN = 480               # okno wykrywania głosu: 10 ms przy 48 kHz
VAD_DB = -40.0              # próg bramki (RMS sumy ścieżek głosu)


def vad_windows(rate: int) -> tuple[int, int, int]:
    """(próbki okna, okna ataku, okna zwolnienia) dla częstotliwości ``rate``."""
    w = max(1, int(round(VAD_WIN * rate / 48000)))
    return w, max(1, int(round(DUCK_ATTACK_S * rate / w))), max(1, int(round(DUCK_RELEASE_S * rate / w)))


def voice_activity(x: np.ndarray, win: int) -> np.ndarray:
    """1.0 dla okien, w których RMS (obu kanałów) przekracza próg, inaczej 0.0. ``len(x)`` = wielokrotność ``win``."""
    k = len(x) // win
    if k <= 0:
        return np.zeros(0, np.float32)
    ms = np.mean(np.square(x[:k * win].astype(np.float64)).reshape(k, -1), axis=1)
    return (ms > 10.0 ** (VAD_DB / 10.0)).astype(np.float32)


def duck_envelope(act: np.ndarray, attack: int, release: int) -> np.ndarray:
    """Stopień ściszenia (0–1) dla okien ``act[release:len-attack]``.

    Okno k jest ściszone w pełni, gdy jest w nim głos; ``release`` okien po głosie wraca liniowo, ``attack`` okien
    przed głosem ścisza się liniowo. Pamięć skończona (bez rekurencji) → ten sam wynik od dowolnego miejsca.
    """
    n = len(act) - attack - release
    if n <= 0:
        return np.zeros(0, np.float32)
    # waga okna odległego o d: przed głosem (d < 0) narasta przez ``attack``, po głosie opada przez ``release``
    d = np.arange(-release, attack + 1)
    w = np.where(d <= 0, 1.0 + d / (release + 1), 1.0 - d / (attack + 1)).astype(np.float32)
    win = np.lib.stride_tricks.sliding_window_view(act.astype(np.float32), release + attack + 1)
    return np.max(win * w[None, :], axis=1).astype(np.float32)


def duck_gain(e: np.ndarray, depth_db: float = DUCK_DB) -> np.ndarray:
    return (10.0 ** (depth_db * e.astype(np.float64) / 20.0)).astype(np.float32)


# ---------------------------------------------------------------- głośność ITU-R BS.1770-4

TARGET_LUFS = -14.0
LIMIT_DBTP = -1.0
K_IR_LEN = 8192             # filtr K jako odpowiedź impulsowa (biegun HPF 38 Hz wygasa do 1e-18)


def k_filter_coeffs(rate: int) -> list[tuple[list[float], list[float]]]:
    """Dwa biquady filtra K (półka wysokich tonów + górnoprzepustowy) dla dowolnej częstotliwości
    (wzory jak w libebur128; dla 48 kHz dają współczynniki z tabeli standardu)."""
    f0, g, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = math.tan(math.pi * f0 / rate)
    vh = 10.0 ** (g / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q + k * k
    shelf = ([(vh + vb * k / q + k * k) / a0, 2.0 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0],
             [1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0])
    f0, q = 38.13547087602444, 0.5003270373238773
    k = math.tan(math.pi * f0 / rate)
    a0 = 1.0 + k / q + k * k
    hp = ([1.0, -2.0, 1.0], [1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0])
    return [shelf, hp]


@lru_cache(maxsize=4)
def k_impulse(rate: int, n: int = K_IR_LEN) -> np.ndarray:
    """Odpowiedź impulsowa filtra K (rekurencja raz, potem splot FFT – bez pętli po próbkach sygnału)."""
    x = np.zeros(n)
    x[0] = 1.0
    for b, a in k_filter_coeffs(rate):
        y = np.zeros(n)
        x1 = x2 = y1 = y2 = 0.0
        for i in range(n):
            xi = x[i]
            yi = b[0] * xi + b[1] * x1 + b[2] * x2 - a[1] * y1 - a[2] * y2
            y[i] = yi
            x2, x1, y2, y1 = x1, xi, y1, yi
        x = y
    return x


class _OverlapAdd:
    """Splot strumieniowy z długą odpowiedzią impulsową (FFT, ogon przenoszony między porcjami)."""

    def __init__(self, ir: np.ndarray, channels: int = 2):
        self.ir = ir
        self.tail = np.zeros((len(ir) - 1, channels))
        self._fft: dict[int, np.ndarray] = {}

    def process(self, x: np.ndarray) -> np.ndarray:
        n, m = len(x), len(self.ir)
        if n == 0:
            return np.zeros((0, self.tail.shape[1]))
        size = 1 << int(math.ceil(math.log2(n + m - 1)))
        H = self._fft.get(size)
        if H is None:
            H = self._fft[size] = np.fft.rfft(self.ir, size)
        y = np.fft.irfft(np.fft.rfft(x.astype(np.float64), size, axis=0) * H[:, None], size, axis=0)[:n + m - 1]
        y[:m - 1] += self.tail                         # ogon poprzednich porcji
        self.tail = y[n:].copy()                       # zawsze m − 1 próbek
        return y[:n]


class LoudnessMeter:
    """Głośność zintegrowana (LUFS) – dane podawane porcjami dowolnej długości."""

    def __init__(self, rate: int = 48000, channels: int = 2):
        self.rate = rate
        self.conv = _OverlapAdd(k_impulse(rate), channels)
        self.sub = max(1, int(round(rate * 0.1)))      # podbloki 100 ms (bloki 400 ms co 100 ms = 75 %)
        self._acc = np.zeros(channels)
        self._acc_n = 0
        self.energies: list[np.ndarray] = []           # średni kwadrat na kanał dla każdego podbloku

    def add(self, x: np.ndarray) -> None:
        y = self.conv.process(np.asarray(x, np.float64))
        i = 0
        n = len(y)
        while i < n:
            take = min(self.sub - self._acc_n, n - i)
            self._acc += np.sum(np.square(y[i:i + take]), axis=0)
            self._acc_n += take
            i += take
            if self._acc_n == self.sub:
                self.energies.append(self._acc / self.sub)
                self._acc = np.zeros_like(self._acc)
                self._acc_n = 0

    def integrated(self) -> float:
        """LUFS z bramką bezwzględną −70 LUFS i względną −10 LU; −inf dla ciszy albo < 400 ms."""
        if len(self.energies) < 4:
            return float("-inf")
        e = np.array(self.energies)                    # (podbloki, kanały)
        z = (e[:-3] + e[1:-2] + e[2:-1] + e[3:]) / 4.0  # bloki 400 ms
        power = np.sum(z, axis=1)                      # wagi kanałów L/R = 1
        with np.errstate(divide="ignore"):
            lk = -0.691 + 10.0 * np.log10(power)
        gated = power[lk > -70.0]
        if not len(gated):
            return float("-inf")
        rel = -0.691 + 10.0 * np.log10(np.mean(gated)) - 10.0
        final = power[(lk > -70.0) & (lk > rel)]
        if not len(final):
            return float("-inf")
        return float(-0.691 + 10.0 * np.log10(np.mean(final)))


def loudness(x: np.ndarray, rate: int = 48000) -> float:
    if x.ndim == 1:
        x = x[:, None]
    m = LoudnessMeter(rate, x.shape[1])
    m.add(x)
    return m.integrated()


def norm_gain_db(lufs: float, target: float = TARGET_LUFS, limit: float = 30.0) -> float:
    """Korekta (dB) do docelowej głośności; cisza → 0."""
    if not math.isfinite(lufs):
        return 0.0
    return max(-limit, min(limit, target - lufs))


# ---------------------------------------------------------------- true peak i ogranicznik

TP_OVERSAMPLE = 4
TP_TAPS = 12                # na fazę
LIM_BLOCK = 48              # 1 ms przy 48 kHz
LIM_ATTACK = 5              # bloki: wyprzedzenie i narastanie ściszenia (5 ms)
LIM_HOLD = 30               # bloki: trzymanie po szczycie (30 ms)


@lru_cache(maxsize=1)
def _tp_phases() -> np.ndarray:
    """Filtr interpolacji ×4 (okienkowany sinc), rozbity na fazy (TP_OVERSAMPLE × TP_TAPS)."""
    L, T = TP_OVERSAMPLE, TP_TAPS
    n = np.arange(L * T) - (L * T - 1) / 2.0
    h = np.sinc(n / L) * np.kaiser(L * T, 6.0)
    phases = h.reshape(T, L).T.copy()                  # faza p: h[p::L]
    phases /= phases.sum(axis=1, keepdims=True)        # każda faza przenosi stałą bez zmian
    return phases


def true_peak(x: np.ndarray) -> np.ndarray:
    """Wartość szczytowa po nadpróbkowaniu ×4 dla każdej próbki (maksimum z kanałów)."""
    if x.ndim == 1:
        x = x[:, None]
    a = np.max(np.abs(x), axis=1).astype(np.float64)
    for ch in range(x.shape[1]):
        s = x[:, ch].astype(np.float64)
        for ph in _tp_phases():
            y = np.convolve(s, ph, mode="same")
            np.maximum(a, np.abs(y), out=a)
    return a


def dbtp(x: np.ndarray) -> float:
    p = float(np.max(true_peak(x))) if len(x) else 0.0
    return 20 * math.log10(p) if p > 0 else float("-inf")


def _sliding(a: np.ndarray, before: int, after: int, fn, pad: float | None) -> np.ndarray:
    """fn (min / mean) w oknie [i-before, i+after] dla każdego i; ``pad`` None = powielenie skrajnych wartości."""
    lo = np.full(before, a[0] if pad is None else pad)
    hi = np.full(after, a[-1] if pad is None else pad)
    p = np.concatenate([lo, a, hi])
    win = np.lib.stride_tricks.sliding_window_view(p, before + after + 1)
    return fn(win, axis=1)


def limiter_gains(block_peaks: np.ndarray, ceiling: float) -> np.ndarray:
    """Wzmocnienie na blok (≤ 1) takie, że ``gain × szczyt ≤ ceiling`` w każdym bloku.

    Minimum w oknie [−trzymanie, +atak], potem średnia w oknie [−atak, +atak] – gwarantuje, że wygładzone
    wzmocnienie w bloku nie przekracza wymaganego (rampa zaczyna się przed szczytem).
    """
    with np.errstate(divide="ignore"):
        g = np.where(block_peaks > ceiling, ceiling / np.maximum(block_peaks, 1e-12), 1.0)
    m = _sliding(g, LIM_HOLD, LIM_ATTACK, np.min, 1.0)
    return _sliding(m, LIM_ATTACK, LIM_ATTACK, np.mean, None)


def apply_block_gains(x: np.ndarray, s: np.ndarray, block: int = LIM_BLOCK) -> np.ndarray:
    """Wzmocnienia bloków → próbki: liniowo między granicami bloków, granica = min sąsiednich bloków
    (każda próbka bloku ma wzmocnienie ≤ wzmocnieniu tego bloku)."""
    nb = len(s)
    bounds = np.empty(nb + 1)
    bounds[0], bounds[-1] = s[0], s[-1]
    bounds[1:-1] = np.minimum(s[:-1], s[1:])
    pos = np.arange(nb * block, dtype=np.float64) / block
    g = np.interp(pos, np.arange(nb + 1, dtype=np.float64), bounds)
    return (x[:nb * block] * g[:, None]).astype(np.float32)


def limit(x: np.ndarray, ceiling_db: float = LIMIT_DBTP) -> np.ndarray:
    """Ogranicznik true-peak dla całego fragmentu (testy, krótkie pliki)."""
    n = len(x)
    pad = (-n) % LIM_BLOCK
    xx = np.vstack([x, np.zeros((pad, x.shape[1]), x.dtype)]) if pad else x
    tp = true_peak(xx).reshape(-1, LIM_BLOCK).max(axis=1)
    tp = np.maximum(tp, np.maximum(np.roll(tp, 1), np.roll(tp, -1)))   # szczyt na granicy bloku
    out = apply_block_gains(xx, limiter_gains(tp, 10 ** (ceiling_db / 20) * 0.995))
    return out[:n]


class NormalizedSource:
    """Strumień eksportu: miks × stała korekta → ogranicznik true-peak. Czytany po kolei (``read``).

    Przetwarza bloki 1 s z marginesem 60 ms z obu stron (ogranicznik patrzy 5 ms w przód i 30 ms wstecz),
    więc wynik jest taki sam, jakby cały plik był liczony naraz.
    """

    BLOCK = 48000
    MARGIN = 60 * LIM_BLOCK

    def __init__(self, mix_fn, start: int, gain_db: float, ceiling_db: float = LIMIT_DBTP):
        self.mix_fn = mix_fn                           # (start, n) → float32 (n, 2) bez obcinania do ±1
        self.pos = start
        self.gain = db_to_gain(gain_db) if gain_db > MIN_DB else 0.0
        self.ceiling = 10 ** (ceiling_db / 20) * 0.995  # zapas na interpolację w odtwarzaczu
        self._buf = np.zeros((0, 2), np.float32)

    def _block(self) -> np.ndarray:
        m, b = self.MARGIN, self.BLOCK
        x = self.mix_fn(self.pos - m, b + 2 * m).astype(np.float64) * self.gain
        tp = true_peak(x).reshape(-1, LIM_BLOCK).max(axis=1)
        tp[1:-1] = np.maximum(tp[1:-1], np.maximum(tp[:-2], tp[2:]))
        y = apply_block_gains(x, limiter_gains(tp, self.ceiling))
        self.pos += b
        return np.clip(y[m:m + b], -1.0, 1.0)

    def read(self, n: int) -> np.ndarray:
        while len(self._buf) < n:
            self._buf = np.concatenate([self._buf, self._block()])
        out, self._buf = self._buf[:n], self._buf[n:]
        return out


# ---------------------------------------------------------------- odszumianie (bramkowanie widmowe)

DN_N = 1024
DN_HOP = 256
DN_FLOOR = 0.03             # przy sile 100 % szum ściszony o ok. 30 dB
DN_OVER = 4.0             # nadodejmowanie: próg ≈ +6 dB nad medianą widma szumu
DN_PROFILE_S = 0.5
DN_VERSION = 1


@lru_cache(maxsize=1)
def _dn_window() -> np.ndarray:
    return np.hanning(DN_N + 1)[:-1]                   # okresowe Hanna: suma kwadratów przy hop N/4 = 1,5


def _stft(x: np.ndarray, f0: int, nf: int) -> np.ndarray:
    """Ramki o początkach (f0+i)·HOP względem początku ``x`` (``x`` zaczyna się w próbce f0·HOP)."""
    w = _dn_window()
    idx = np.arange(nf)[:, None] * DN_HOP + np.arange(DN_N)[None, :]
    return np.fft.rfft(x[idx] * w, axis=1)


def noise_profile(x: np.ndarray) -> np.ndarray:
    """Mediana widma amplitudowego (mono) fragmentu z samym szumem."""
    mono = np.mean(x, axis=1) if x.ndim == 2 else x
    nf = max(1, (len(mono) - DN_N) // DN_HOP + 1)
    if len(mono) < DN_N:
        mono = np.concatenate([mono, np.zeros(DN_N - len(mono))])
    return np.median(np.abs(_stft(mono.astype(np.float64), 0, nf)), axis=0)


def quietest_start(rms: np.ndarray, per_s: float, seconds: float = DN_PROFILE_S, eps: float = 1e-4) -> float:
    """Początek (s) najcichszego fragmentu ``seconds`` na podstawie poziomów co 1/``per_s`` s.

    Cyfrowa cisza (np. początek nagrania OBS) jest pomijana – nie mówi nic o szumie mikrofonu.
    """
    w = max(1, int(round(seconds * per_s)))
    if len(rms) <= w:
        return 0.0
    win = np.lib.stride_tricks.sliding_window_view(rms, w)
    level = win.max(axis=1)
    level = np.where(win.min(axis=1) < eps, np.inf, level)
    if not np.isfinite(level).any():
        return 0.0
    return float(np.argmin(level)) / per_s


class Denoiser:
    """Bramkowanie widmowe pełnej siły. ``process(x, a)``: próbki od ``a`` (wielokrotność HOP) z marginesem
    ``MARGIN`` po obu stronach w ``x``; zwraca środek (bez marginesów). Ramki na stałej siatce → wynik nie zależy
    od podziału na bloki."""

    MARGIN = DN_N + 2 * DN_HOP

    def __init__(self, profile: np.ndarray):
        self.noise2 = np.square(profile.astype(np.float64))

    def process(self, x: np.ndarray, a: int) -> np.ndarray:
        m = self.MARGIN
        n = len(x) - 2 * m
        if n <= 0:
            return np.zeros((0, x.shape[1]), np.float32)
        x = x.astype(np.float64)
        base = a - m                                   # numer próbki pierwszej próbki ``x``
        f_lo = -(-(base) // DN_HOP)                    # pierwsza ramka zaczynająca się w ``x``
        f_hi = (base + len(x) - DN_N) // DN_HOP         # ostatnia mieszcząca się w ``x``
        nf = f_hi - f_lo + 1
        off = f_lo * DN_HOP - base
        sub = x[off:]
        mono = np.mean(sub, axis=1)
        M = _stft(mono, f_lo, nf)
        P = np.square(np.abs(M))
        G = np.sqrt(np.clip(1.0 - DN_OVER * self.noise2[None, :] / np.maximum(P, 1e-20), 0.0, 1.0))
        Gp = np.pad(G, ((1, 1), (1, 1)), mode="edge")   # wygładzenie 3×3 (mniej „muzycznego szumu”)
        G = (Gp[:-2, :-2] + Gp[:-2, 1:-1] + Gp[:-2, 2:] + Gp[1:-1, :-2] + Gp[1:-1, 1:-1] + Gp[1:-1, 2:]
             + Gp[2:, :-2] + Gp[2:, 1:-1] + Gp[2:, 2:]) / 9.0
        G = np.maximum(G, DN_FLOOR)
        w = _dn_window()
        out = np.zeros_like(sub)
        for ch in range(x.shape[1]):
            S = _stft(sub[:, ch], f_lo, nf) * G
            frames = np.fft.irfft(S, DN_N, axis=1) * w / 1.5
            _ola(out[:, ch], frames)
        res = out[m - off:m - off + n]
        return res.astype(np.float32)


def _ola(dst: np.ndarray, frames: np.ndarray) -> None:
    """Sklejanie ramek co HOP (4 przesunięte sumy zamiast pętli po ramkach)."""
    k = DN_N // DN_HOP
    nf = len(frames)
    for j in range(k):
        seg = frames[:, j * DN_HOP:(j + 1) * DN_HOP].reshape(-1)
        dst[j * DN_HOP:j * DN_HOP + nf * DN_HOP] += seg


def denoise_array(x: np.ndarray, profile: np.ndarray | None = None, rate: int = 48000) -> np.ndarray:
    """Odszumia cały fragment (testy). Profil – z najcichszego fragmentu, gdy nie podano."""
    if x.ndim == 1:
        x = x[:, None]
    if profile is None:
        hop = rate // 50
        k = len(x) // hop
        rms = np.sqrt(np.mean(np.square(x[:k * hop]).reshape(k, -1), axis=1)) if k else np.zeros(1)
        s = int(quietest_start(rms, 50.0) * rate)
        profile = noise_profile(x[s:s + int(DN_PROFILE_S * rate)])
    d = Denoiser(profile)
    m = Denoiser.MARGIN
    pad = (-len(x)) % DN_HOP
    xx = np.vstack([np.zeros((m, x.shape[1])), x, np.zeros((m + pad, x.shape[1]))])
    return d.process(xx, 0)[:len(x)]


def denoise_path(signature: str, track: int) -> Path:
    from studio_hd.video.media import MediaCache
    return MediaCache(signature).dir / f"denoise_v{DN_VERSION}_{track}.flac"


_dn_locks: dict[str, threading.Lock] = {}
_dn_guard = threading.Lock()


def _dn_lock(key: str) -> threading.Lock:
    with _dn_guard:
        return _dn_locks.setdefault(key, threading.Lock())


def build_denoised(ref, track: int, progress=None, cancel: threading.Event | None = None,
                   rate: int = 48000) -> Path:
    """Odszumiona (pełna siła) ścieżka audio ``track`` medium ``ref`` do FLAC w cache medium.

    Profil szumu: najcichsze 0,5 s ścieżki (z fali dźwięku z cache). Bloki 4 s, ``progress(done, total)``.
    Gdy plik już jest – zwraca od razu (dwa wątki dla tego samego pliku czekają na siebie).
    """
    import av
    from studio_hd.video.decoder import AudioReader
    from studio_hd.video.media import WAVE_RATE, MediaCache

    out = denoise_path(ref.signature, track)
    with _dn_lock(str(out)):
        if out.exists():
            return out
        peaks = MediaCache(ref.signature).wave(ref.path, track)
        start = quietest_start(np.asarray(peaks, np.float64), float(WAVE_RATE))
        total = int(ref.info.duration * rate)
        reader = AudioReader(ref.path, track, rate)
        part = out.with_name(out.stem + ".part.flac")
        try:
            prof = noise_profile(reader.read(int(start * rate), int(DN_PROFILE_S * rate)))
            dn = Denoiser(prof)
            m = Denoiser.MARGIN
            block = DN_HOP * 750
            with av.open(str(part), "w", format="flac") as c:
                st = c.add_stream("flac", rate=rate)
                st.layout = "stereo"
                st.format = "s16"
                pos = 0
                while pos < total:
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError
                    n = min(block, total - pos)
                    x = reader.read(pos - m, n + 2 * m) if pos >= m else \
                        np.vstack([np.zeros((m - pos, 2), np.float32), reader.read(0, n + m + pos)])
                    y = dn.process(x, pos)[:n]
                    pcm = (np.clip(y, -1.0, 1.0) * 32767.0).round().astype(np.int16).reshape(1, -1)
                    fr = av.AudioFrame.from_ndarray(pcm, format="s16", layout="stereo")
                    fr.sample_rate = rate
                    fr.pts = pos
                    fr.time_base = Fraction(1, rate)
                    for pkt in st.encode(fr):
                        c.mux(pkt)
                    pos += n
                    if progress is not None:
                        progress(pos, total)
                for pkt in st.encode(None):
                    c.mux(pkt)
            part.replace(out)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        finally:
            reader.close()
    return out


def denoise_jobs(seq, pool) -> list[tuple]:
    """(medium, numer ścieżki) z klipów z odszumianiem, dla których nie ma jeszcze pliku w cache."""
    out, seen = [], set()
    for t in seq.tracks_of("audio"):
        for c in t.clips:
            if float(c.props.get("denoise", 0) or 0) <= 0 or c.audio_track is None:
                continue
            ref = pool.get(c.media)
            key = (c.media, c.audio_track)
            if ref is None or ref.missing or key in seen:
                continue
            seen.add(key)
            if not denoise_path(ref.signature, c.audio_track).exists():
                out.append((ref, c.audio_track))
    return out


# ---------------------------------------------------------------- pomiar klipu

def measure_clip(c, ref, rate: int = 48000, progress=None, cancel: threading.Event | None = None) -> float:
    """LUFS fragmentu pliku użytego przez klip (bez głośności klipu i efektów)."""
    from studio_hd.video.decoder import AudioReader
    from studio_hd.video.timeline import TICKS_PER_SECOND
    a = int(round(c.src_in * rate / TICKS_PER_SECOND))
    b = int(round(c.src_out * rate / TICKS_PER_SECOND))
    meter = LoudnessMeter(rate)
    reader = AudioReader(ref.path, c.audio_track or 0, rate)
    try:
        pos = a
        while pos < b:
            if cancel is not None and cancel.is_set():
                raise InterruptedError
            n = min(rate * 2, b - pos)
            meter.add(reader.read(pos, n))
            pos += n
            if progress is not None:
                progress(pos - a, b - a)
    finally:
        reader.close()
    return meter.integrated()
