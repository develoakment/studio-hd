"""Animacje social media co X minut: wzór (które animacje, platforma, język, odstęp, pierwsza po…) rozkłada klipy CTA
na osobnej ścieżce „Social” przez cały film – bez wstawiania ich ręcznie.

Wzór siedzi w samych klipach (``props["cta_auto"]``), więc jedzie w projekcie, działa z cofaniem i kopią
zapasową, a „Wstaw ponownie” (np. po dograniu materiału) zastępuje poprzednio rozłożone animacje nowymi.
Ręcznie wstawione animacje (bez znacznika) nigdy nie są ruszane.
"""
from __future__ import annotations

import copy
from typing import Callable

from studio_hd.video import cta as C
from studio_hd.video import edit as E
from studio_hd.video.timeline import Clip, Sequence, Track, s_to_ticks, ticks_to_s

AUTO_KEY = "cta_auto"
TRACK_NAME = "Social"
MIN_EVERY_S = 15.0

DEFAULT_PATTERN = {"templates": ["button"], "platform": C.DEFAULT_PLATFORM, "lang": "", "every_s": 300.0,
                   "first_s": 60.0, "end_gap_s": 20.0}


def norm_pattern(p: dict | None) -> dict:
    """Wzór z poprawnymi polami (nieznane szablony odpadają, odstęp co najmniej ``MIN_EVERY_S``)."""
    p = dict(p or {})
    out = copy.deepcopy(DEFAULT_PATTERN)
    tpls = [t for t in (p.get("templates") or []) if t in C.TEMPLATES]
    out["templates"] = tpls or list(DEFAULT_PATTERN["templates"])
    out["platform"] = p.get("platform") if p.get("platform") in C.PLATFORMS else C.DEFAULT_PLATFORM
    out["lang"] = p.get("lang") if p.get("lang") in C.LANGS else C.default_lang()
    for k, lo in (("every_s", MIN_EVERY_S), ("first_s", 0.0), ("end_gap_s", 0.0)):
        try:
            v = float(p.get(k, out[k]))
        except (TypeError, ValueError):
            v = float(out[k])
        out[k] = max(lo, v)
    return out


def is_auto(c: Clip) -> bool:
    return C.is_cta(c) and isinstance(c.props.get(AUTO_KEY), dict)


def auto_clips(seq: Sequence) -> list[tuple[Track, Clip]]:
    return [(t, c) for t, c in E.all_clips(seq) if is_auto(c)]


def current_pattern(seq: Sequence) -> dict | None:
    """Wzór użyty ostatnio w tej sekwencji (z pierwszej rozłożonej animacji)."""
    found = sorted(auto_clips(seq), key=lambda tc: tc[1].start)
    return norm_pattern(found[0][1].props[AUTO_KEY]) if found else None


def content_end(seq: Sequence) -> int:
    """Koniec filmu bez rozłożonych animacji (ticki) – wzór nie wydłuża materiału."""
    return max((c.end for _t, c in E.all_clips(seq) if not is_auto(c)), default=0)


def plan(pattern: dict, end_s: float) -> list[tuple[float, str]]:
    """Chwile (s) i szablony: pierwsza po ``first_s``, potem co ``every_s``; szablony po kolei w kółko. Ostatnia
    animacja kończy się najpóźniej ``end_gap_s`` przed końcem filmu."""
    p = norm_pattern(pattern)
    out: list[tuple[float, str]] = []
    limit = end_s - p["end_gap_s"]
    t, i = p["first_s"], 0
    while len(out) < 10_000:
        tpl = p["templates"][i % len(p["templates"])]
        if t + C.TEMPLATES[tpl].dur > limit + 1e-9:
            break
        out.append((t, tpl))
        t += p["every_s"]
        i += 1
    return out


def remove_auto(seq: Sequence) -> int:
    """Usuwa rozłożone animacje; pusta ścieżka „Social” znika razem z nimi. Zwraca liczbę usuniętych."""
    found = auto_clips(seq)
    tracks = {t.uid for t, _c in found}
    for t, c in found:
        t.clips.remove(c)
    for uid in tracks:
        t = next((x for x in seq.tracks if x.uid == uid), None)
        if t is not None and not t.clips:
            E.remove_track(seq, uid)
    return len(found)


def _social_track(seq: Sequence, prefer: str | None) -> Track:
    t = next((x for x in seq.tracks if x.uid == prefer), None) if prefer else None
    if t is not None and t.kind != "audio" and not t.locked:
        return t
    return seq.add_track("overlay", TRACK_NAME)


Specs = Callable[[str, str, str], dict]     # (szablon, platforma, język) -> specyfikacja CTA
Rects = Callable[[str, float, float], list]  # (szablon, szerokość, wysokość sekwencji) -> prostokąt


def apply(seq: Sequence, pattern: dict, spec_fn: Specs | None = None, rect_fn: Rects | None = None) -> list[Clip]:
    """Rozkłada animacje według wzoru na ścieżce „Social” (poprzednio rozłożone – zastąpione). ``spec_fn`` daje
    specyfikację z Ustawień tego komputera (profil, wersja językowa, zapisane domyślne), ``rect_fn`` – miejsce
    bazowe z Ustawień (bez niego ``initial_rect``)."""
    p = norm_pattern(pattern)
    spec_fn = spec_fn or (lambda t, pl, lang: C.make_spec(t, pl, None, lang))
    rect_fn = rect_fn or C.initial_rect
    old = auto_clips(seq)
    prefer = old[0][0].uid if old else None
    for t, c in old:                                  # ścieżkę zostawiamy – nowe animacje trafią na nią
        t.clips.remove(c)
    times = plan(p, ticks_to_s(content_end(seq)))
    if not times:
        if prefer:
            t = next((x for x in seq.tracks if x.uid == prefer), None)
            if t is not None and not t.clips:
                E.remove_track(seq, prefer)
        return []
    track = _social_track(seq, prefer)
    out = []
    for t_s, tpl in times:
        spec = spec_fn(tpl, p["platform"], p["lang"])
        c = seq.insert_element(C.element_data(tpl), s_to_ticks(t_s), s_to_ticks(C.TEMPLATES[tpl].dur), track,
                               C.label(spec))
        c.props.update({"cta": spec, "rect": rect_fn(tpl, seq.width, seq.height),
                        AUTO_KEY: copy.deepcopy(p)})
        out.append(c)
    return out


def format_time(s: float) -> str:
    s = int(round(s))
    h, m, sec = s // 3600, (s // 60) % 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"
