"""Efekty klipu (etap 7): potrząśnięcie (shake), błysk (flash), glitch i rozmycie; etap 16 – kluczowanie koloru
(chroma key, „green screen”).

Zapis: ``props["fx"] = [{"kind": "shake", "on": True, "amount": 50, ...}, ...]`` – kolejność listy = kolejność
stosowania. Parametry liczbowe mogą mieć klatki kluczowe pod kluczem ``"fx.<nr>.<parametr>"``
(``props["kf"]["fx.0.amount"]``) – ``param(c, i, key, t_rel)`` zwraca wartość w chwili.

- **shake** nie przetwarza pikseli: daje przesunięcie / obrót / lekkie powiększenie z szumu deterministycznego
  (seed = uid klipu), więc podgląd i eksport są identyczne,
- **flash** – kolorowa warstwa nad klipem z krótkim impulsem krycia,
- **glitch** – przesunięcie poziomych pasków i rozdzielenie kanałów RGB na klatce w rozdzielczości renderu,
- **blur** – szybkie rozmycie (pomniejszenie / powiększenie) – w kompozytorze razem z rozmyciem animacji,
- **chroma** – wycina kolor tła (zielone / niebieskie płótno): odległość barwy (Cb/Cr) od koloru klucza daje
  przezroczystość z miękką krawędzią, a „usuwanie poświaty” ścina nadmiar kanału klucza na krawędziach postaci.
"""
from __future__ import annotations

import copy
import zlib
from dataclasses import dataclass

import numpy as np

from studio_hd.core.filters import Param
from studio_hd.video import keyframes as KF
from studio_hd.video.presets import _hash, noise


@dataclass(frozen=True)
class FxDef:
    label: str
    params: tuple[Param, ...]


FX: dict[str, FxDef] = {
    "shake": FxDef("Potrząśnięcie", (Param("amount", "Siła", default=50),
                                       Param("speed", "Szybkość", min=1, max=30, default=10))),
    "flash": FxDef("Błysk", (Param("amount", "Siła", default=90),
                             Param("at", "Początek (s)", min=0, max=600, default=0, step=0.1),
                             Param("dur", "Czas (s)", min=0.05, max=5, default=0.4, step=0.05),
                             Param("every", "Powtarzaj co (s)", min=0, max=60, default=0, step=0.5),
                             Param("color", "Kolor", kind="color", default="#ffffff"))),
    "glitch": FxDef("Glitch", (Param("amount", "Siła", default=60),
                               Param("speed", "Szybkość", min=1, max=30, default=12))),
    "blur": FxDef("Rozmycie", (Param("amount", "Promień", min=0, max=100, default=20, step=0.5),)),
    "chroma": FxDef("Kluczowanie koloru", (Param("color", "Kolor tła", kind="color", default="#00b140"),
                                           Param("amount", "Tolerancja", default=40),
                                           Param("soft", "Miękkość krawędzi", default=20),
                                           Param("spill", "Usuwanie poświaty", default=50))),
}
FX_ORDER = ("shake", "flash", "glitch", "blur", "chroma")
PIXEL_FX = ("glitch", "chroma")              # działają na pikselach klatki


def default_fx(kind: str) -> dict:
    f = {"kind": kind, "on": True}
    for p in FX[kind].params:
        f[p.key] = p.default
    return f


def fx_list(c) -> list[dict]:
    v = c.props.get("fx")
    return v if isinstance(v, list) else []


def active(c) -> list[tuple[int, dict]]:
    """Włączone efekty znanych rodzajów: (numer na liście, opis)."""
    return [(i, f) for i, f in enumerate(fx_list(c)) if f.get("on", True) and f.get("kind") in FX]


def has_fx(c) -> bool:
    return bool(active(c))


def kf_key(i: int, key: str) -> str:
    return f"fx.{i}.{key}"


def param(c, i: int, key: str, t_rel: int | None = None):
    f = fx_list(c)[i]
    d = next((p for p in FX[f["kind"]].params if p.key == key), None)
    static = f.get(key, d.default if d else 0)
    if t_rel is None or d is None or d.kind != "float":
        return static
    return KF.value_at(c, kf_key(i, key), t_rel, static)


def _seed(c) -> int:
    return zlib.crc32(c.uid.encode()) & 0x7FFFFFFF


# ---------------------------------------------------------------- transformacja (shake) i rozmycie

def transform_mods(c, t_rel: int, seq_w: int, seq_h: int, tps: int) -> dict:
    """Przesunięcie / obrót / skala z potrząśnięcia i promień rozmycia (piksele sekwencji)."""
    out: dict = {}
    s = t_rel / tps
    for i, f in active(c):
        kind = f["kind"]
        if kind == "shake":
            a = max(0.0, float(param(c, i, "amount", t_rel))) / 100.0
            sp = max(0.1, float(param(c, i, "speed", t_rel)))
            if a <= 0:
                continue
            seed = _seed(c) + i * 7
            amp = 0.025 * min(seq_w, seq_h) * a
            out["dx"] = out.get("dx", 0.0) + noise(s * sp, seed) * amp
            out["dy"] = out.get("dy", 0.0) + noise(s * sp, seed + 1) * amp
            out["rot"] = out.get("rot", 0.0) + noise(s * sp * 0.8, seed + 2) * 1.6 * a
            out["scale"] = out.get("scale", 1.0) * (1.0 + 0.06 * a)        # krawędzie nie odsłaniają tła
        elif kind == "blur":
            r = max(0.0, float(param(c, i, "amount", t_rel)))
            if r > 0:
                out["blur"] = out.get("blur", 0.0) + r
    return out


def flash_layers(c, t_rel: int, tps: int) -> list[tuple[str, float]]:
    """Warstwy błysku w chwili: [(kolor, krycie 0–1)]."""
    out = []
    s = t_rel / tps
    for i, f in active(c):
        if f["kind"] != "flash":
            continue
        a = max(0.0, min(1.0, float(param(c, i, "amount", t_rel)) / 100.0))
        at, dur = float(param(c, i, "at", t_rel)), max(0.01, float(param(c, i, "dur", t_rel)))
        every = float(param(c, i, "every", t_rel))
        x = s - at
        if x < 0:
            continue
        if every > 0:
            x %= max(every, dur)
        x /= dur
        if x >= 1 or a <= 0:
            continue
        env = x / 0.15 if x < 0.15 else (1 - (x - 0.15) / 0.85) ** 2     # szybki błysk, łagodne wygaszenie
        out.append((str(f.get("color", "#ffffff")), a * env))
    return out


# ---------------------------------------------------------------- glitch

def glitch_params(c, t_rel: int, tps: int) -> list[tuple[float, int]]:
    """[(siła 0–1, numer „kroku” glitcha)] włączonych glitchy w chwili."""
    out = []
    for i, f in active(c):
        if f["kind"] != "glitch":
            continue
        a = max(0.0, min(1.0, float(param(c, i, "amount", t_rel)) / 100.0))
        sp = max(0.1, float(param(c, i, "speed", t_rel)))
        step = int(t_rel / tps * sp)
        burst = _hash(step, _seed(c) + 11 * i)
        level = a * (0.25 + 0.75 * burst) if burst > 0.35 else a * 0.12      # mocne serie i spokojniejsze chwile
        if level > 0.01:
            out.append((level, step * 31 + i))
    return out


def glitch(arr: np.ndarray, level: float, seed: int) -> np.ndarray:
    """Nowa klatka BGRA: przesunięte paski poziome i rozdzielone kanały R/B (deterministycznie z ``seed``)."""
    h, w = arr.shape[:2]
    out = np.array(arr, copy=True)
    rng = np.random.default_rng(seed & 0x7FFFFFFF)
    shift = max(1, int(round(w * 0.012 * level)))           # rozdzielenie kanałów
    out[:, shift:, 2] = arr[:, :-shift, 2]                   # czerwony w prawo
    out[:, :-shift, 0] = arr[:, shift:, 0]                   # niebieski w lewo
    bands = int(2 + 10 * level)
    for _ in range(bands):
        y0 = int(rng.integers(0, h))
        bh = int(rng.integers(max(1, h // 120), max(2, int(h * (0.02 + 0.08 * level)))))
        dx = int(rng.integers(-1, 2) * rng.random() * w * 0.08 * level)
        if dx == 0:
            continue
        y1 = min(h, y0 + bh)
        out[y0:y1] = np.roll(out[y0:y1], dx, axis=1)
    return out


# ---------------------------------------------------------------- kluczowanie koloru (green screen)

def _hex_rgb(color: str) -> tuple[int, int, int]:
    c = str(color or "").lstrip("#")
    try:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except (ValueError, IndexError):
        return 0, 177, 64


def chroma_params(c, t_rel: int) -> list[tuple[tuple[int, int, int], float, float, float]]:
    """[(kolor klucza RGB, tolerancja, miękkość, poświata – 0–1)] włączonych kluczowań w chwili."""
    out = []
    for i, f in active(c):
        if f["kind"] != "chroma":
            continue
        tol = max(0.0, min(1.0, float(param(c, i, "amount", t_rel)) / 100.0))
        soft = max(0.0, min(1.0, float(param(c, i, "soft", t_rel)) / 100.0))
        spill = max(0.0, min(1.0, float(param(c, i, "spill", t_rel)) / 100.0))
        out.append((_hex_rgb(f.get("color", "#00b140")), tol, soft, spill))
    return out


def _cbcr(r, g, b):
    return -0.168736 * r - 0.331264 * g + 0.5 * b, 0.5 * r - 0.418688 * g - 0.081312 * b


# B, G, R → Cb, Cr (BT.601) – macierz dla tablicy pikseli BGRA
_CBCR = np.array([[0.5, -0.081312], [-0.331264, -0.418688], [-0.168736, 0.5]], np.float32)
_POOL = None
_BAND_PX = 260_000                                 # od tylu pikseli klatka liczy się pasami w kilku wątkach


def _pool():
    global _POOL
    if _POOL is None:
        import os
        from concurrent.futures import ThreadPoolExecutor
        _POOL = ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) - 1)), thread_name_prefix="studiohd-chroma")
    return _POOL


def _key_band(src: np.ndarray, out: np.ndarray, alpha: np.ndarray, k: np.ndarray, thr: float, gain: float,
              dom: int, others: tuple[int, int], spill_q: int) -> None:
    """Jeden pas klatki: alfa z odległości Cb/Cr od klucza i usunięcie poświaty kanału ``dom``."""
    h, w = src.shape[:2]
    cc = src[..., :3].reshape(-1, 3).astype(np.float32) @ _CBCR
    cc -= k
    d = np.sqrt(np.einsum("ij,ij->i", cc, cc))
    d -= thr
    d *= gain
    np.clip(d, 0.0, 255.0, out=d)
    np.rint(d, out=d)
    alpha[...] = d.reshape(h, w)
    out[...] = src
    if spill_q > 0:
        v = src[..., dom].astype(np.int16)
        excess = v - np.maximum(src[..., others[0]], src[..., others[1]])
        np.maximum(excess, 0, out=excess)
        v -= (excess * spill_q) >> 8
        out[..., dom] = v


def chroma_key(arr: np.ndarray, color: tuple[int, int, int], tol: float, soft: float,
               spill: float) -> tuple[np.ndarray, np.ndarray]:
    """Klatka BGRA → (nowa klatka BGRA z usuniętą poświatą, alfa H×W uint8: 0 = tło, 255 = obraz).

    Odległość liczona w płaszczyźnie Cb/Cr (bez jasności – cień na płótnie też znika). Skala to nasycenie koloru
    klucza (najmniej 40), więc tolerancja 100 % sięga szarości, a ta sama wartość działa dla czystej i „brudnej”
    zieleni. Duża klatka liczy się pasami w kilku wątkach – każdy piksel tymi samymi działaniami, więc wynik zależy
    tylko od pikseli i parametrów (podgląd = eksport)."""
    kr, kg, kb = (float(x) for x in color)
    kcb, kcr = _cbcr(kr, kg, kb)
    scale = max(40.0, float(np.hypot(kcb, kcr)))
    k = np.array([kcb, kcr], np.float32)
    thr = tol * scale
    gain = 255.0 / max(1.5, soft * scale)
    dom = (2, 1, 0)[int(np.argmax((kr, kg, kb)))]           # kanał dominujący klucza (zielony / niebieski…)
    others = tuple(c for c in (0, 1, 2) if c != dom)
    spill_q = int(round(max(0.0, min(1.0, spill)) * 256))
    h, w = arr.shape[:2]
    out = np.empty_like(arr)
    alpha = np.empty((h, w), np.uint8)
    args = (k, thr, gain, dom, others, spill_q)
    if h * w < _BAND_PX or h < 8:
        _key_band(arr, out, alpha, *args)
    else:
        n = min(8, max(2, h * w // _BAND_PX))
        rows = [h * i // n for i in range(n + 1)]
        jobs = [_pool().submit(_key_band, arr[a:b], out[a:b], alpha[a:b], *args) for a, b in zip(rows, rows[1:])]
        for j in jobs:
            j.result()
    return out, alpha


def apply_chroma(c, arr: np.ndarray, t_rel: int) -> tuple[np.ndarray, np.ndarray | None]:
    """Wszystkie kluczowania klipu po kolei: (klatka, łączna alfa albo None – brak kluczowania)."""
    alpha = None
    for color, tol, soft, spill in chroma_params(c, t_rel):
        arr, a = chroma_key(arr, color, tol, soft, spill)
        alpha = a if alpha is None else np.minimum(alpha, a)
    return arr, alpha


def clear_fx(c) -> None:
    """Usuwa wszystkie efekty klipu razem z ich klatkami kluczowymi (``fx.*``)."""
    remap_kf(c, {i: None for i in range(len(fx_list(c)))})
    c.props.pop("fx", None)


# ---------------------------------------------------------------- edycja listy efektów

def remap_kf(c, mapping: dict[int, int | None]) -> None:
    """Po zmianie kolejności / usunięciu efektu: klatki ``fx.<i>.*`` przechodzą na nowe numery (None = usuń)."""
    kf = c.props.get("kf")
    if not kf:
        return
    new = {}
    for k, v in kf.items():
        if k.startswith("fx."):
            _fx, i, key = k.split(".", 2)
            j = mapping.get(int(i), int(i))
            if j is None:
                continue
            new[kf_key(j, key)] = v
        else:
            new[k] = v
    if new:
        c.props["kf"] = new
    else:
        c.props.pop("kf", None)


def add_fx(c, kind: str) -> int:
    lst = copy.deepcopy(fx_list(c))
    lst.append(default_fx(kind))
    c.props["fx"] = lst
    return len(lst) - 1


def remove_fx(c, i: int) -> None:
    lst = copy.deepcopy(fx_list(c))
    if not 0 <= i < len(lst):
        return
    del lst[i]
    remap_kf(c, {i: None, **{j: j - 1 for j in range(i + 1, len(lst) + 1)}})
    if lst:
        c.props["fx"] = lst
    else:
        c.props.pop("fx", None)


def move_fx(c, i: int, j: int) -> None:
    lst = copy.deepcopy(fx_list(c))
    if not (0 <= i < len(lst) and 0 <= j < len(lst)) or i == j:
        return
    order = list(range(len(lst)))
    order.insert(j, order.pop(i))
    c.props["fx"] = [lst[k] for k in order]
    remap_kf(c, {old: new for new, old in enumerate(order)})
