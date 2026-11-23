"""Klatki kluczowe właściwości klipu (położenie/rozmiar, obrót, krycie, kadr, głośność).

Zapis w ``clip.props["kf"]``::

    {"rect": [[t, [x, y, w, h], "ease_in_out"], ...], "rot": [[t, 15.0, "linear"], ...], ...}

- ``t`` – ticki **względem początku klipu na osi** (przesunięcie klipu nie psuje animacji),
- krzywa zapisana w klatce **początkowej** odcinka (opisuje przejście do następnej klatki),
- przed pierwszą i po ostatniej klatce wartość jest stała.

Klatki mogą leżeć poza klipem (po przycięciu albo podziale) – dzięki temu obie części podzielonego klipu
wyglądają dokładnie jak przedtem także w połowie łagodnego przejścia. ``split_kf`` zostawia tylko klatki
potrzebne do interpolacji wewnątrz każdej części.
"""
from __future__ import annotations

import copy
import math

import numpy as np

KF_KEYS = ("rect", "rot", "opacity", "crop", "volume")
EASES = {
    "linear": "Liniowa",
    "ease_in": "Łagodny start (ease in)",
    "ease_out": "Łagodny koniec (ease out)",
    "ease_in_out": "Łagodnie (ease in-out)",
    "spring": "Sprężyna",
    "bounce": "Odbicie",
    "hold": "Skok (bez przejścia)",
}
DEFAULT_EASE = "ease_in_out"


# ---------------------------------------------------------------- krzywe

def _bounce_out(x: float) -> float:
    n, d = 7.5625, 2.75
    if x < 1 / d:
        return n * x * x
    if x < 2 / d:
        x -= 1.5 / d
        return n * x * x + 0.75
    if x < 2.5 / d:
        x -= 2.25 / d
        return n * x * x + 0.9375
    x -= 2.625 / d
    return n * x * x + 0.984375


def ease(name: str, x: float) -> float:
    """Postęp przejścia 0–1 → 0–1 (sprężyna i odbicie chwilowo wychodzą poza zakres)."""
    x = 0.0 if x <= 0 else 1.0 if x >= 1 else x
    if name == "linear":
        return x
    if name == "ease_in":
        return x ** 3
    if name == "ease_out":
        return 1 - (1 - x) ** 3
    if name == "ease_in_out":
        return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2
    if name == "spring":                      # tłumiona sinusoida, cos(4,5π) = 0 → dokładnie 1 na końcu
        return 1 - math.exp(-6 * x) * math.cos(4.5 * math.pi * x)
    if name == "bounce":
        return _bounce_out(x)
    if name == "hold":
        return 1.0 if x >= 1 else 0.0
    return x


def lerp(a, b, f: float):
    """Interpolacja liczb albo list liczb (po współrzędnych)."""
    if isinstance(a, (list, tuple)):
        return [float(x) + (float(y) - float(x)) * f for x, y in zip(a, b)]
    return float(a) + (float(b) - float(a)) * f


# ---------------------------------------------------------------- odczyt

def kf_list(c, key: str) -> list:
    return (c.props.get("kf") or {}).get(key) or []


def has_kf(c, key: str | None = None) -> bool:
    kf = c.props.get("kf") or {}
    if key is None:
        return any(kf.get(k) for k in kf)
    return bool(kf.get(key))


def value_at(c, key: str, t_rel: int, default=None):
    """Wartość właściwości w chwili ``t_rel`` (ticki od początku klipu); bez klatek – ``default``."""
    lst = kf_list(c, key)
    if not lst:
        return default
    return _interp_list(lst, t_rel)


def _interp_list(lst: list, t: float):
    if t <= lst[0][0]:
        return copy.copy(lst[0][1])
    if t >= lst[-1][0]:
        return copy.copy(lst[-1][1])
    for (t0, v0, e0), (t1, v1, _e1) in zip(lst, lst[1:]):
        if t0 <= t < t1:
            f = ease(e0, (t - t0) / (t1 - t0)) if t1 > t0 else 1.0
            return lerp(v0, v1, f)
    return copy.copy(lst[-1][1])


def values_at(c, key: str, t_rel: np.ndarray, default: float = 1.0) -> np.ndarray:
    """Wartości liczbowe dla wielu chwil (np. obwiednia głośności dla próbek)."""
    lst = kf_list(c, key)
    if not lst:
        return np.full(len(t_rel), float(default), np.float32)
    if len(t_rel) > 64:                       # gęsto: liczymy co ~64 próbki i interpolujemy liniowo
        xs = np.linspace(float(t_rel[0]), float(t_rel[-1]), max(2, len(t_rel) // 64 + 2))
        ys = np.array([float(_interp_list(lst, x)) for x in xs], np.float32)
        return np.interp(t_rel.astype(np.float64), xs, ys).astype(np.float32)
    return np.array([float(_interp_list(lst, float(x))) for x in t_rel], np.float32)


def kf_times(c, keys=None) -> list[int]:
    kf = c.props.get("kf") or {}
    out = set()
    for k, lst in kf.items():
        if keys is None or k in keys:
            out.update(int(e[0]) for e in lst or [])
    return sorted(out)


def kf_index(c, key: str, t_rel: int, tol: int = 0) -> int | None:
    for i, e in enumerate(kf_list(c, key)):
        if abs(int(e[0]) - t_rel) <= tol:
            return i
    return None


def ease_at(c, t_rel: int, tol: int = 0) -> str | None:
    for k in KF_KEYS:
        i = kf_index(c, k, t_rel, tol)
        if i is not None:
            return kf_list(c, k)[i][2]
    return None


# ---------------------------------------------------------------- zmiany

def _store(c, key: str, lst: list) -> None:
    kf = c.props.setdefault("kf", {})
    if lst:
        lst.sort(key=lambda e: e[0])
        kf[key] = lst
    else:
        kf.pop(key, None)
    if not kf:
        c.props.pop("kf", None)


def clear_kf(c, key: str) -> None:
    _store(c, key, [])


def _plain(value):
    if isinstance(value, (list, tuple)):
        return [round(float(v), 4) for v in value]
    return round(float(value), 4)


def set_kf(c, key: str, t_rel: int, value, ease_name: str | None = None, tol: int = 0) -> None:
    """Dodaje klatkę albo aktualizuje istniejącą w ``t_rel`` (± ``tol``)."""
    lst = [list(e) for e in kf_list(c, key)]
    i = next((i for i, e in enumerate(lst) if abs(int(e[0]) - t_rel) <= tol), None)
    if i is not None:
        lst[i][1] = _plain(value)
        if ease_name:
            lst[i][2] = ease_name
    else:
        lst.append([int(t_rel), _plain(value), ease_name or DEFAULT_EASE])
    _store(c, key, lst)


def remove_kf(c, t_rel: int, keys=None, tol: int = 0) -> int:
    """Usuwa klatki w chwili ``t_rel`` (wszystkich właściwości albo ``keys``). Zwraca liczbę usuniętych."""
    n = 0
    for k in list((c.props.get("kf") or {}).keys()):
        if keys is not None and k not in keys:
            continue
        lst = kf_list(c, k)
        keep = [list(e) for e in lst if abs(int(e[0]) - t_rel) > tol]
        n += len(lst) - len(keep)
        _store(c, k, keep)
    return n


def move_kf(c, t_from: int, t_to: int, tol: int = 0) -> None:
    """Przesuwa klatki ze chwili ``t_from`` (wszystkich właściwości) do ``t_to``; zastępuje klatki w ``t_to``."""
    for k in list((c.props.get("kf") or {}).keys()):
        lst = [list(e) for e in kf_list(c, k)]
        moving = [e for e in lst if abs(int(e[0]) - t_from) <= tol]
        if not moving:
            continue
        rest = [e for e in lst if abs(int(e[0]) - t_from) > tol and int(e[0]) != t_to]
        for e in moving[:1]:
            e[0] = int(t_to)
        _store(c, k, rest + moving[:1])


def set_ease(c, t_rel: int, ease_name: str, tol: int = 0) -> None:
    for k in list((c.props.get("kf") or {}).keys()):
        lst = [list(e) for e in kf_list(c, k)]
        for e in lst:
            if abs(int(e[0]) - t_rel) <= tol:
                e[2] = ease_name
        _store(c, k, lst)


def shift_kf(c, dt: int) -> None:
    """Wszystkie klatki o ``dt`` ticków (przycięcie początku: klatki zostają w tym samym miejscu obrazu)."""
    kf = c.props.get("kf")
    if not kf or not dt:
        return
    for k, lst in kf.items():
        kf[k] = [[int(e[0]) + dt, e[1], e[2]] for e in lst]


def scale_kf(c, factor: float) -> None:
    """Czasy klatek × ``factor`` (zmiana prędkości: animacja zostaje na tym samym fragmencie nagrania)."""
    kf = c.props.get("kf")
    if not kf or factor == 1:
        return
    for k, lst in kf.items():
        kf[k] = [[int(round(int(e[0]) * factor)), e[1], e[2]] for e in lst]


def _prune(lst: list, lo: int, hi: int) -> list:
    """Klatki potrzebne do interpolacji w [lo, hi]: wewnątrz + najbliższa przed i za przedziałem."""
    before = [e for e in lst if e[0] < lo]
    inside = [e for e in lst if lo <= e[0] <= hi]
    after = [e for e in lst if e[0] > hi]
    return before[-1:] + inside + after[:1]


def split_kf(left, right, off: int, total: int) -> None:
    """Po podziale klipu w ``off``: lewa część zachowuje czasy, prawa ma je przesunięte o ``-off``."""
    kf = left.props.get("kf")
    if not kf:
        right.props.pop("kf", None)
        return
    lkf, rkf = {}, {}
    for k, lst in kf.items():
        lst = [[int(e[0]), copy.deepcopy(e[1]), e[2]] for e in lst]
        a = _prune(lst, 0, off)
        b = _prune([[e[0] - off, e[1], e[2]] for e in lst], 0, total - off)
        if a:
            lkf[k] = a
        if b:
            rkf[k] = b
    if lkf:
        left.props["kf"] = lkf
    else:
        left.props.pop("kf", None)
    if rkf:
        right.props["kf"] = rkf
    else:
        right.props.pop("kf", None)


def apply_value(c, key: str, value, t_rel: int | None, tol: int = 0) -> None:
    """Auto-klucz: gdy właściwość ma klatki – tworzy/aktualizuje klatkę w głowicy, w przeciwnym razie
    zmienia wartość stałą."""
    if t_rel is not None and has_kf(c, key):
        set_kf(c, key, t_rel, value, tol=tol)
    else:
        c.props[key] = _plain(value) if not isinstance(value, (bool, str)) else value
