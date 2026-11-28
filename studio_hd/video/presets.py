"""Gotowe animacje klipów: wejście, wyjście i „w trakcie” (jak Behaviors w Camtasii) – 10 presetów tekstu.

Zapis w ``clip.props``::

    "anim_in":   {"preset": "pop", "dur": ticki}
    "anim_out":  {"preset": "slide", "dur": ticki}
    "anim_loop": {"preset": "shake", "amount": 1.0}

Animacje są liczone **proceduralnie** przy renderze (nie są zapisywane jako klatki kluczowe), więc po zmianie
długości klipu same się dopasowują. Funkcja presetu dostaje postęp ``p`` (0 = ukryty, 1 = w pełni widoczny;
wyjście to wejście odtworzone od końca) albo czas (animacje „w trakcie”) i zwraca zmiany:

- ``dx``, ``dy`` – przesunięcie (px sekwencji), ``scale`` – mnożnik rozmiaru, ``rot`` – dodatkowy obrót (°),
- ``opacity`` – mnożnik krycia, ``blur`` – rozmycie (px sekwencji), ``glow`` – poświata 0–1,
- ``reveal`` – ułamek widocznych znaków (``reveal_mode`` = ``chars``) albo słów (``words``).

Wszystko jest deterministyczne (pseudolos z czasu), więc podgląd i eksport wyglądają tak samo.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from studio_hd.video.keyframes import ease
from studio_hd.video.timeline import TICKS_PER_SECOND, s_to_ticks


@dataclass(frozen=True)
class Preset:
    label: str
    kinds: tuple[str, ...]          # "in", "out", "loop"
    fn: object                      # (p | czas, ctx) -> dict
    dur_s: float = 0.5              # domyślny czas wejścia/wyjścia


def _back_out(x: float, s: float = 1.9) -> float:
    x -= 1
    return 1 + x * x * ((s + 1) * x + s)


def _hash(n: int, seed: int) -> float:
    """Pseudolos 0–1 z liczby całkowitej (stały między uruchomieniami)."""
    h = (n * 374761393 + seed * 668265263) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFFFF) / float(0xFFFFFF)


def noise(x: float, seed: int = 1) -> float:
    """Gładki szum -1…1 (interpolacja wartości losowych w punktach całkowitych)."""
    i = math.floor(x)
    f = x - i
    a, b = _hash(i, seed), _hash(i + 1, seed)
    f = f * f * (3 - 2 * f)
    return (a + (b - a) * f) * 2 - 1


# ---------------------------------------------------------------- presety

def _pop(p, ctx):
    return {"scale": max(0.0, _back_out(min(1.0, p))) if p < 1 else 1.0, "opacity": min(1.0, p * 3)}


def _slide(p, ctx):
    x, _y, w, _h = ctx["rect"]
    dist = x + w + 0.02 * ctx["w"]                      # od lewej krawędzi kadru
    return {"dx": -dist * (1 - ease("ease_out", p)), "opacity": min(1.0, p * 2)}


def _typewriter(p, ctx):
    return {"reveal": p, "reveal_mode": "chars"}


def _words(p, ctx):
    return {"reveal": p, "reveal_mode": "words", "opacity": min(1.0, p * 6)}


def _jump(p, ctx):
    h = ctx["rect"][3]
    return {"dy": h * 0.9 * (1 - _back_out(p, 2.6)), "opacity": min(1.0, p * 2.5),
            "scale": 0.85 + 0.15 * ease("ease_out", p)}


def _shake(t_s, ctx):
    a = float(ctx.get("amount", 1.0))
    f = 14.0
    return {"dx": noise(t_s * f, 3) * 10 * a * ctx["w"] / 1920,
            "dy": noise(t_s * f, 7) * 7 * a * ctx["w"] / 1920,
            "rot": noise(t_s * f, 11) * 2.2 * a}


def _fade_blur(p, ctx):
    e = ease("ease_out", p)
    return {"opacity": e, "blur": (1 - e) * 18 * ctx["w"] / 1920}


def _zoom_spin(p, ctx):
    e = ease("ease_out", p)
    return {"scale": max(0.0, e), "rot": (1 - e) * -200, "opacity": min(1.0, p * 2)}


def _neon(t_s, ctx):
    a = float(ctx.get("amount", 1.0))
    n = int(t_s * 12)
    off = _hash(n, 5) < 0.12 * a or (_hash(n // 3, 9) < 0.05 * a and n % 2)   # krótkie przygaśnięcia
    glow = 0.65 + 0.35 * math.sin(t_s * 2 * math.pi * 1.3)
    return {"opacity": 0.35 if off else 1.0, "glow": 0.2 if off else glow}


def _bounce(p, ctx):
    _x, y, _w, h = ctx["rect"]
    dist = y + h + 0.02 * ctx["h"]                      # spada z góry kadru i odbija się
    return {"dy": -dist * (1 - ease("bounce", p)), "opacity": min(1.0, p * 4)}


PRESETS: dict[str, Preset] = {
    "pop": Preset("Pop (wyskok)", ("in", "out"), _pop, 0.45),
    "slide": Preset("Wjazd z boku", ("in", "out"), _slide, 0.6),
    "typewriter": Preset("Maszyna do pisania", ("in", "out"), _typewriter, 1.5),
    "words": Preset("Słowo po słowie", ("in", "out"), _words, 1.2),
    "jump": Preset("Podskok", ("in", "out"), _jump, 0.6),
    "shake": Preset("Potrząśnięcie", ("loop",), _shake),
    "fade_blur": Preset("Zanikanie z rozmyciem", ("in", "out"), _fade_blur, 0.7),
    "zoom_spin": Preset("Zoom z obrotem", ("in", "out"), _zoom_spin, 0.7),
    "neon": Preset("Neon (migotanie)", ("loop",), _neon),
    "bounce": Preset("Odbicie", ("in", "out"), _bounce, 0.9),
}
ANIM_KEYS = ("anim_in", "anim_out", "anim_loop")


def apply_anims(c, anims: dict | None) -> None:
    """Animacje wejścia / wyjścia ``{"in": (preset, ticki), "out": (…)}`` na klipie (domyślne dla nowych napisów).
    Za długie razem przycina ``anim_spans`` przy odtwarzaniu."""
    for kind, (pid, dur) in (anims or {}).items():
        if kind in ("in", "out") and pid in PRESETS and kind in PRESETS[pid].kinds:
            c.props["anim_" + kind] = {"preset": pid, "dur": int(dur) if dur else default_dur(pid)}


def presets_for(kind: str) -> list[str]:
    return [k for k, p in PRESETS.items() if kind in p.kinds]


def default_dur(preset: str) -> int:
    p = PRESETS.get(preset)
    return s_to_ticks(p.dur_s if p else 0.5)


def has_anim(c) -> bool:
    return any((c.props.get(k) or {}).get("preset") in PRESETS for k in ANIM_KEYS)


def anim_spans(c) -> tuple[int, int]:
    """Faktyczne długości wejścia i wyjścia (ticki) – razem nie dłuższe niż klip."""
    total = c.duration
    a_in = c.props.get("anim_in") or {}
    a_out = c.props.get("anim_out") or {}
    di = int(a_in.get("dur") or default_dur(a_in.get("preset", ""))) if a_in.get("preset") in PRESETS else 0
    do = int(a_out.get("dur") or default_dur(a_out.get("preset", ""))) if a_out.get("preset") in PRESETS else 0
    if di + do > total > 0:
        k = total / (di + do)
        di, do = int(di * k), int(do * k)
    return max(0, di), max(0, do)


def _merge(acc: dict, m: dict) -> None:
    for k, v in m.items():
        if k in ("dx", "dy", "rot"):
            acc[k] = acc.get(k, 0.0) + v
        elif k in ("scale", "opacity"):
            acc[k] = acc.get(k, 1.0) * v
        elif k in ("blur", "glow"):
            acc[k] = max(acc.get(k, 0.0), v)
        elif k == "reveal":
            acc[k] = min(acc.get(k, 1.0), v)
        else:
            acc[k] = v


def anim_at(c, t_rel: int, ctx: dict) -> dict:
    """Łączne zmiany z animacji klipu w chwili ``t_rel`` (pusty słownik = bez animacji).

    ``ctx``: ``w``, ``h`` (rozmiar sekwencji), ``rect`` (prostokąt klipu w tej chwili).
    """
    if not has_anim(c):
        return {}
    acc: dict = {}
    di, do = anim_spans(c)
    total = c.duration
    a_in, a_out = c.props.get("anim_in") or {}, c.props.get("anim_out") or {}
    if di > 0 and t_rel < di:
        _merge(acc, PRESETS[a_in["preset"]].fn(max(0.0, t_rel / di), ctx))
    if do > 0 and t_rel >= total - do:
        _merge(acc, PRESETS[a_out["preset"]].fn(max(0.0, (total - t_rel) / do), ctx))
    loop = c.props.get("anim_loop") or {}
    if loop.get("preset") in PRESETS:
        lctx = dict(ctx, amount=float(loop.get("amount", 1.0)))
        phase = int(loop.get("phase", 0))
        _merge(acc, PRESETS[loop["preset"]].fn((t_rel + phase) / TICKS_PER_SECOND, lctx))
    return acc


def split_anims(left, right, off: int) -> None:
    """Po podziale: wejście zostaje na lewej części, wyjście na prawej, „w trakcie” na obu (prawa część
    kontynuuje ruch od miejsca cięcia – ``phase``)."""
    left.props.pop("anim_out", None)
    right.props.pop("anim_in", None)
    loop = right.props.get("anim_loop")
    if loop:
        loop["phase"] = int(loop.get("phase", 0)) + int(off)


def shift_anims(c, delta: int) -> None:
    """Przycięcie początku o ``delta``: animacja „w trakcie” zostaje w tym samym miejscu obrazu."""
    loop = c.props.get("anim_loop")
    if loop and delta:
        loop["phase"] = int(loop.get("phase", 0)) + int(delta)
