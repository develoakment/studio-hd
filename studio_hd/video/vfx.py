"""Efekty klipu (etap 7): potrząśnięcie (shake), błysk (flash), glitch i rozmycie.

Zapis: ``props["fx"] = [{"kind": "shake", "on": True, "amount": 50, ...}, ...]`` – kolejność listy = kolejność
stosowania. Parametry liczbowe mogą mieć klatki kluczowe pod kluczem ``"fx.<nr>.<parametr>"``
(``props["kf"]["fx.0.amount"]``) – ``param(c, i, key, t_rel)`` zwraca wartość w chwili.

- **shake** nie przetwarza pikseli: daje przesunięcie / obrót / lekkie powiększenie z szumu deterministycznego
  (seed = uid klipu), więc podgląd i eksport są identyczne,
- **flash** – kolorowa warstwa nad klipem z krótkim impulsem krycia,
- **glitch** – przesunięcie poziomych pasków i rozdzielenie kanałów RGB na klatce w rozdzielczości renderu,
- **blur** – szybkie rozmycie (pomniejszenie / powiększenie) – w kompozytorze razem z rozmyciem animacji.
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
}
FX_ORDER = ("shake", "flash", "glitch", "blur")
PIXEL_FX = ("glitch",)                       # działają na pikselach klatki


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
