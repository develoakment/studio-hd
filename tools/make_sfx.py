"""Generuje wbudowany pakiet efektów dźwiękowych Studio-HD (syntezowane od zera, licencja CC0).

Użycie: python tools/make_sfx.py  →  studio_hd/resources/sfx/*.wav (48 kHz, 16 bit)

Dźwięki są w całości wygenerowane tym skryptem (szum, sinusy, filtry), więc nie mają żadnych
praw osób trzecich – udostępniamy je jako CC0 (domena publiczna).
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 48_000
OUT = Path(__file__).resolve().parents[1] / "studio_hd" / "resources" / "sfx"
rng = np.random.default_rng(2026)


def t_axis(sec: float) -> np.ndarray:
    return np.arange(int(SR * sec)) / SR


def env_exp(n: int, tau: float) -> np.ndarray:
    return np.exp(-np.arange(n) / (SR * tau))


def sweep(f0: float, f1: float, sec: float, curve: str = "exp") -> np.ndarray:
    """Sinus o zmiennej częstotliwości (faza całkowana)."""
    n = int(SR * sec)
    x = np.linspace(0, 1, n)
    f = f0 * (f1 / f0) ** x if curve == "exp" else f0 + (f1 - f0) * x
    return np.sin(2 * np.pi * np.cumsum(f) / SR)


def lowpass(x: np.ndarray, cutoff) -> np.ndarray:
    """Filtr dolnoprzepustowy 1. rzędu; ``cutoff`` może zmieniać się w czasie (tablica)."""
    cut = np.broadcast_to(np.asarray(cutoff, dtype=float), x.shape)
    a = 1 - np.exp(-2 * np.pi * cut / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):
        acc += a[i] * (x[i] - acc)
        y[i] = acc
    return y


def bandpass(x: np.ndarray, center) -> np.ndarray:
    return lowpass(x, np.asarray(center) * 1.6) - lowpass(x, np.asarray(center) * 0.6)


def fade(x: np.ndarray, ms_in: float = 2, ms_out: float = 8) -> np.ndarray:
    x = x.copy()
    a, b = int(SR * ms_in / 1000), int(SR * ms_out / 1000)
    if a:
        x[:a] *= np.linspace(0, 1, a)[:, None] if x.ndim == 2 else np.linspace(0, 1, a)
    if b:
        x[-b:] *= np.linspace(1, 0, b)[:, None] if x.ndim == 2 else np.linspace(1, 0, b)
    return x


def normalize(x: np.ndarray, peak_db: float = -1.0) -> np.ndarray:
    return x / max(np.abs(x).max(), 1e-9) * 10 ** (peak_db / 20)


def save(name: str, x: np.ndarray) -> None:
    x = normalize(fade(x))
    ch = 1 if x.ndim == 1 else x.shape[1]
    data = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())
    print(f"{name:14s} {len(x) / SR:5.2f} s  {ch} ch")


def stereo_pan(x: np.ndarray, pan: np.ndarray) -> np.ndarray:
    """pan: -1 (lewo) … 1 (prawo), stała moc."""
    ang = (pan + 1) * np.pi / 4
    return np.stack([x * np.cos(ang), x * np.sin(ang)], axis=1)


# ---------------------------------------------------------------- dźwięki

def whoosh(sec=0.9, lo=300, hi=2600):
    n = int(SR * sec)
    x = np.linspace(0, 1, n)
    bell = np.sin(np.pi * x) ** 2
    center = lo + (hi - lo) * np.sin(np.pi * x)
    sig = bandpass(rng.standard_normal(n), center) * bell
    return stereo_pan(sig, np.linspace(-0.8, 0.8, n))


def pop():
    s = sweep(950, 180, 0.12) * env_exp(int(SR * 0.12), 0.025)
    return s + 0.15 * rng.standard_normal(len(s)) * env_exp(len(s), 0.003)


def click():
    n = int(SR * 0.045)
    tone = np.sin(2 * np.pi * 2200 * t_axis(0.045)) * env_exp(n, 0.004)
    return tone + 0.5 * lowpass(rng.standard_normal(n), 6000) * env_exp(n, 0.002)


def ding():
    t = t_axis(1.6)
    sig = sum(a * np.sin(2 * np.pi * 1320 * r * t) * env_exp(len(t), d)
              for r, a, d in ((1, 1.0, 0.55), (2.76, 0.45, 0.25), (5.40, 0.25, 0.12), (8.93, 0.1, 0.06)))
    return sig


def bass_drop():
    s = sweep(140, 32, 2.2) * env_exp(int(SR * 2.2), 0.9)
    return np.tanh(2.5 * s)


def riser():
    n = int(SR * 2.5)
    up = np.linspace(0, 1, n) ** 2
    noise = bandpass(rng.standard_normal(n), 400 + 5000 * up) * up
    tone = sweep(180, 1800, 2.5) * up * 0.5
    return stereo_pan(noise + tone, np.sin(np.linspace(0, 6 * np.pi, n)) * 0.5)


def impact():
    n = int(SR * 1.6)
    body = sweep(90, 38, 1.6) * env_exp(n, 0.45)
    crack = lowpass(rng.standard_normal(n), 1800) * env_exp(n, 0.06)
    return np.tanh(1.8 * (body + 0.8 * crack))


def glitch():
    out = []
    while sum(len(o) for o in out) < SR * 0.5:
        seg = int(SR * rng.uniform(0.012, 0.045))
        f = rng.choice([110, 220, 440, 880, 1760, 3520]) * rng.uniform(0.9, 1.1)
        sq = np.sign(np.sin(2 * np.pi * f * np.arange(seg) / SR))
        if rng.random() < 0.35:
            sq = rng.standard_normal(seg)
        out.append(np.round(sq * rng.uniform(0.3, 1.0) * 6) / 6)  # „bitcrush”
        if rng.random() < 0.25:
            out.append(np.zeros(int(SR * 0.01)))
    return np.concatenate(out)


def notification():
    a = np.sin(2 * np.pi * 1318.5 * t_axis(0.16)) * env_exp(int(SR * 0.16), 0.08)
    b = np.sin(2 * np.pi * 1760.0 * t_axis(0.45)) * env_exp(int(SR * 0.45), 0.15)
    return np.concatenate([a, b])


def shutter():
    def burst(sec, tau):
        n = int(SR * sec)
        return bandpass(rng.standard_normal(n), 3500) * env_exp(n, tau)
    return np.concatenate([burst(0.05, 0.008), np.zeros(int(SR * 0.06)), burst(0.08, 0.012)])


def error():
    one = np.sign(np.sin(2 * np.pi * 180 * t_axis(0.16))) * 0.6
    one = lowpass(one, 3000)
    return np.concatenate([one, np.zeros(int(SR * 0.06)), one])


def coin():
    a = np.sign(np.sin(2 * np.pi * 987.8 * t_axis(0.08)))
    b = np.sign(np.sin(2 * np.pi * 1318.5 * t_axis(0.38))) * env_exp(int(SR * 0.38), 0.12)
    return lowpass(np.concatenate([a * 0.7, b * 0.7]), 7000)


def level_up():
    notes = [523.25, 659.25, 783.99, 1046.5]
    parts = [np.sign(np.sin(2 * np.pi * f * t_axis(0.09))) * 0.6 for f in notes[:-1]]
    parts.append(np.sign(np.sin(2 * np.pi * notes[-1] * t_axis(0.5))) * 0.6 * env_exp(int(SR * 0.5), 0.2))
    return lowpass(np.concatenate(parts), 6500)


SOUNDS = {
    "whoosh": lambda: whoosh(),
    "swish": lambda: whoosh(0.35, 900, 5200),
    "pop": pop,
    "click": click,
    "ding": ding,
    "bass_drop": bass_drop,
    "riser": riser,
    "impact": impact,
    "glitch": glitch,
    "notification": notification,
    "shutter": shutter,
    "error": error,
    "coin": coin,
    "level_up": level_up,
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in SOUNDS.items():
        save(name, fn())
    (OUT / "LICENSE.txt").write_text(
        "Efekty dźwiękowe Studio-HD (pliki *.wav w tym folderze)\n"
        "Wygenerowane syntezą przez tools/make_sfx.py – nie zawierają nagrań ani próbek osób trzecich.\n\n"
        "CC0 1.0 Universal (domena publiczna): https://creativecommons.org/publicdomain/zero/1.0/\n"
        "Możesz ich używać w dowolnych filmach, także komercyjnych, bez podawania autora.\n",
        encoding="utf-8")


if __name__ == "__main__":
    main()
