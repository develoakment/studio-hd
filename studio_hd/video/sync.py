"""Synchronizacja osobnego nagrania (kamerka, mikrofon) z nagraniem gry po dźwięku.

Porównujemy „obwiednię uderzeń” (nagłe wzrosty głośności – mowa, klawiatura, wystrzały) obu nagrań:
działa także wtedy, gdy mikrofony są różne i dźwięk jest inaczej zabarwiony. Korelacja liczona przez FFT,
rozdzielczość 1 ms (klatka 60 fps to 16,7 ms). Pewność to wysokość szczytu korelacji ponad tłem; dodatkowo
znormalizowana korelacja w szczycie musi przekroczyć ``MIN_SIMILARITY``, a szczyt musi być wyraźnie wyższy od
drugiego najlepszego (``MIN_UNIQUENESS``) – powtarzające się dźwięki gry (muzyka, efekty) dają kilka podobnych.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from studio_hd.video.timeline import TICKS_PER_SECOND, Clip, MediaPool, Sequence, s_to_ticks

SYNC_RATE = 8000            # Hz – wystarcza do obwiedni
ENV_RATE = 1000             # Hz – rozdzielczość wyniku 1 ms
PROBE_S = 60.0              # tyle sekund przesuwanego nagrania porównujemy
SEARCH_S = 90.0             # w oknie ± tyle sekund nagrania odniesienia
MIN_CONFIDENCE = 6.0
MIN_SIMILARITY = 0.05       # znormalizowana korelacja (0–1) fragmentu z oknem odniesienia
MIN_UNIQUENESS = 1.5        # szczyt / drugi szczyt (oddalony o ponad 0,5 s)


@dataclass
class SyncResult:
    offset_s: float          # o tyle sekund dalej w nagraniu odniesienia zaczyna się porównany fragment
    confidence: float
    shift: int = 0           # przesunięcie klipu na osi (ticki), gdy dotyczy
    similarity: float = 1.0
    uniqueness: float = 99.0

    @property
    def ok(self) -> bool:
        return (self.confidence >= MIN_CONFIDENCE and self.similarity >= MIN_SIMILARITY
                and self.uniqueness >= MIN_UNIQUENESS)


def onset_envelope(x: np.ndarray, rate: int = SYNC_RATE) -> np.ndarray:
    """Mono sygnał → obwiednia narastania głośności w ``ENV_RATE`` Hz."""
    if x.ndim > 1:
        x = x.mean(axis=1)
    step = rate // ENV_RATE
    n = len(x) // step
    if n < 4:
        return np.zeros(0, np.float32)
    env = np.abs(x[: n * step]).reshape(n, step).mean(axis=1)
    k = 5                                               # wygładzenie 5 ms
    env = np.convolve(env, np.ones(k) / k, mode="same")
    env = np.log1p(env * 1000)
    d = np.diff(env, prepend=env[0])
    d[d < 0] = 0                                        # cisza = 0 (także cisza za końcem nagrania)
    return d.astype(np.float32)


def find_offset(ref: np.ndarray, probe: np.ndarray) -> tuple[int, float, float, float]:
    """Położenie (w próbkach obwiedni) fragmentu ``probe`` w ``ref``, pewność i podobieństwo dopasowania.

    Dla każdego przesunięcia liczymy znormalizowaną korelację (Pearsona) z oknem ``ref`` – cisza na brzegach
    (nagrania zachodzą na siebie tylko częściowo) nie zawyża wyniku, a okna prawie bez dźwięku pomijamy.
    Pewność = wysokość szczytu ponad tłem w odchyleniach standardowych, podobieństwo = korelacja w szczycie,
    jednoznaczność = szczyt / najlepszy szczyt dalej niż 0,5 s.
    """
    L = len(probe)
    if L == 0 or len(ref) < L:
        return 0, 0.0, 0.0, 0.0
    q = probe.astype(np.float64) - float(probe.mean())
    qn = float(np.linalg.norm(q))
    if qn <= 0:
        return 0, 0.0, 0.0, 0.0
    r = ref.astype(np.float64)
    n = 1
    while n < len(r) + L:
        n *= 2
    lags = len(r) - L + 1
    corr = np.fft.irfft(np.fft.rfft(r, n) * np.conj(np.fft.rfft(q, n)), n)[:lags]
    c1 = np.concatenate(([0.0], np.cumsum(r)))
    c2 = np.concatenate(([0.0], np.cumsum(r * r)))
    s1 = c1[L:L + lags] - c1[:lags]
    var = np.maximum(c2[L:L + lags] - c2[:lags] - s1 * s1 / L, 0.0)
    valid = var > 0.25 * float(np.percentile(var, 90))
    ncc = np.zeros(lags)
    ncc[valid] = corr[valid] / (np.sqrt(var[valid]) * qn)
    if not valid.any():
        return 0, 0.0, 0.0, 0.0
    best = int(np.argmax(np.where(valid, ncc, -np.inf)))
    bg_mask = valid.copy()
    bg_mask[max(0, best - 20):best + 21] = False
    bg = ncc[bg_mask]
    peak = float(ncc[best])
    if len(bg) < 2:
        return best, 0.0, peak, 0.0
    far = np.where(valid, ncc, -np.inf)
    far[max(0, best - ENV_RATE // 2):best + ENV_RATE // 2 + 1] = -np.inf
    second = float(far.max()) if np.isfinite(far.max()) else 0.0
    uniq = peak / second if second > 1e-9 else 99.0
    std = float(bg.std()) or 1e-9
    return best, float((peak - np.median(bg)) / std), peak, min(99.0, uniq)


def _read(pool: MediaPool, c: Clip, start_s: float, seconds: float) -> np.ndarray:
    from studio_hd.video.decoder import AudioReader
    ref = pool.get(c.media)
    if ref is None or ref.missing or not ref.info.has_audio:
        return np.zeros((0, 2), np.float32)
    pos = c.audio_track if c.audio_track is not None else ref.info.audio[0].position
    r = AudioReader(ref.path, pos, SYNC_RATE)
    try:
        return r.read(int(round(start_s * SYNC_RATE)), int(seconds * SYNC_RATE))   # poza plikiem – cisza
    finally:
        r.close()


def audio_clip_for(seq: Sequence, c: Clip) -> Clip:
    """Klip dźwięku połączony z klipem obrazu (albo sam klip, gdy to dźwięk)."""
    if c.stream.startswith("audio:"):
        return c
    for t in seq.tracks_of("audio"):
        for o in t.clips:
            if c.link and o.link == c.link:
                return o
    return c


def sync_clips(seq: Sequence, pool: MediaPool, ref_clip: Clip, moving: Clip) -> SyncResult:
    """Przesunięcie ``moving`` (ticki), po którym jego dźwięk pokrywa się z dźwiękiem ``ref_clip``."""
    a, b = audio_clip_for(seq, ref_clip), audio_clip_for(seq, moving)
    tps = TICKS_PER_SECOND
    a_in, b_in = a.src_in / tps, b.src_in / tps
    probe_len = min(PROBE_S, b.duration / tps)
    probe = onset_envelope(_read(pool, b, b_in, probe_len))
    win0 = a_in - SEARCH_S                        # może być < 0: kamerka mogła ruszyć przed grą
    ref = onset_envelope(_read(pool, a, win0, probe_len + 2 * SEARCH_S))
    pos, conf, sim, uniq = find_offset(ref, probe)
    x = win0 + pos / ENV_RATE                     # czas w źródle A, w którym zaczyna się fragment B (od b_in)
    # na osi: moment b_in klipu B ma wypaść tam, gdzie leży moment x klipu A
    target_b_start = a.start + s_to_ticks(x - a_in)
    return SyncResult(x - b_in, conf, target_b_start - b.start, sim, uniq)
