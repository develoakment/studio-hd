"""Wycinanie fragmentu sekwencji (etap 8): zakres highlightu → nowa sekwencja → Short 9:16.

``concat_ranges`` / ``short_from_markers`` – kilka highlightów sklejonych w jednego Shorta (kolejność na osi).

Etap 27 – **przepis Shorta**: ``origin["recipe"]`` (szablon i jego opcje) pozwala dołożyć highlight na końcu
(``append_highlight``) albo odtworzyć Shorta od nowa po poprawkach w filmie (``rebuild_short``).

``extract_range`` robi kopię sekwencji, tnie ją w początku i końcu zakresu tą samą operacją co „Podziel”
(``edit.split`` – czas źródła, prędkość, klatki kluczowe, animacje i przejścia liczone w jednym miejscu),
wyrzuca klipy spoza zakresu i przesuwa resztę do zera. Klipy dostają nowe uid, połączenia obraz–dźwięk zostają
(z nowymi kluczami). Short jest **kopią** klipów w chwili utworzenia – późniejsze zmiany źródła go nie zmieniają.
"""
from __future__ import annotations

import copy

from studio_hd.video import edit
from studio_hd.video.layouts import FACECAM_SHARE, TEMPLATES, TITLES_TRACK, vertical_sequence
from studio_hd.video.timeline import MediaPool, Sequence, new_uid, snap_to_frame


def extract_range(seq: Sequence, start: int, end: int, name: str = "", skip_marker=None) -> Sequence:
    """Nowa sekwencja z fragmentu [start, end) sekwencji ``seq`` (wszystkie ścieżki), przesunięta do 0.

    Znaczniki z zakresu są przesunięte (zakresy przycięte do granic); ``skip_marker`` – uid albo zbiór uid
    pomijanych (highlighty, z których powstaje Short). Zakres I/O nie jest kopiowany.
    """
    skip = {skip_marker} if isinstance(skip_marker, str) else set(skip_marker or ())
    a = snap_to_frame(max(0, int(start)), seq.fps)
    b = snap_to_frame(min(int(end), seq.duration), seq.fps)
    out = Sequence.from_dict(copy.deepcopy(seq.to_dict()))
    out.uid = new_uid()
    out.name = name or f"{seq.name} – fragment"
    out.in_point = out.out_point = None
    out.origin = None
    out.done = False
    locks = {t.uid: t.locked for t in out.tracks}
    for t in out.tracks:                     # cięcie działa tylko na odblokowanych ścieżkach
        t.locked = False
    if b > a:
        edit.split(out, a)
        edit.split(out, b)
    for t in out.tracks:
        t.clips = [c for c in t.clips if b > a and c.start >= a and c.end <= b]
        for c in t.clips:
            c.start -= a
    for t in out.tracks:
        t.locked = locks.get(t.uid, False)
    renew_ids(out)
    edit.fix_transitions(out)
    # znaczniki z zakresu
    marks = []
    for m in seq.markers:
        if m["uid"] in skip:
            continue
        s0, s1 = edit.marker_span(m)
        if edit.is_range(m):
            if s1 <= a or s0 >= b:
                continue
        elif not a <= s0 < b:
            continue
        n = {k: copy.deepcopy(v) for k, v in m.items() if k not in ("short", "done")}
        n["uid"] = new_uid()
        n["time"] = max(s0, a) - a
        if edit.is_range(m):
            n["end"] = min(s1, b) - a
        marks.append(n)
    out.markers = []
    for n in marks:
        out.markers.append(n)
        if "end" in n:                       # zakres przycięty do krótszego niż klatka – punkt
            edit.update_marker(out, n["uid"], end=n["end"])
    out.markers.sort(key=lambda x: x["time"])
    return out


def renew_ids(out: Sequence) -> None:
    """Nowe uid ścieżek i klipów oraz nowe klucze połączeń obraz–dźwięk – kopia nie może dzielić tożsamości ze
    źródłem (``trans_in`` siedzi na klipie, więc przejścia jadą razem z nim)."""
    links: dict[str, str] = {}
    for t in out.tracks:
        t.uid = new_uid()
        for c in t.clips:
            c.uid = new_uid()
            if c.link:
                c.link = links.setdefault(c.link, new_uid())


def duplicate_sequence(seq: Sequence, name: str = "") -> Sequence:
    """Pełna, niezależna kopia sekwencji (etap 25 – „Duplikuj sekwencję”): nowe uid sekwencji, ścieżek, klipów,
    połączeń i znaczników. Znaczniki tracą ``short`` (Short należy do oryginału); ``origin`` i zakres I/O zostają."""
    out = Sequence.from_dict(copy.deepcopy(seq.to_dict()))
    out.uid = new_uid()
    out.name = name or f"{seq.name} (kopia)"
    out.done = False                         # kopia to nowy film – jeszcze nieopublikowany
    renew_ids(out)
    for m in out.markers:
        m["uid"] = new_uid()
        m.pop("short", None)
    return out


def merge_spans(spans) -> list[tuple[int, int]]:
    """Zakresy w kolejności na osi; nachodzące / stykające się – połączone (ten sam materiał nie powtórzy się)."""
    out: list[list[int]] = []
    for a, b in sorted((int(a), int(b)) for a, b in spans if b > a):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def concat_ranges(seq: Sequence, spans, name: str = "", skip_markers=()) -> Sequence:
    """Nowa sekwencja z kilku fragmentów ``seq`` sklejonych jeden za drugim (kolejność na osi, cięcia na styk).

    Każdy fragment to ``extract_range`` (ta sama struktura ścieżek co źródło), więc ścieżka *j* fragmentu trafia
    na ścieżkę *j* wyniku, przesunięta o łączną długość poprzednich. Znaczniki jadą razem z materiałem.
    """
    fps, dur = seq.fps, seq.duration
    spans = merge_spans((snap_to_frame(max(0, int(a)), fps), snap_to_frame(min(int(b), dur), fps)) for a, b in spans)
    skip = set(skip_markers)
    if not spans:
        return extract_range(seq, 0, 0, name, skip)
    parts = [extract_range(seq, a, b, name, skip) for a, b in spans]
    out = parts[0]
    offset = spans[0][1] - spans[0][0]
    for (a, b), part in zip(spans[1:], parts[1:]):
        for dst, src in zip(out.tracks, part.tracks):
            for c in src.sorted_clips():
                c.start += offset
                dst.clips.append(c)
        for m in part.markers:
            m["time"] += offset
            if "end" in m:
                m["end"] += offset
            out.markers.append(m)
        offset += b - a
    out.markers.sort(key=lambda x: x["time"])
    edit.fix_transitions(out)
    return out


def short_from_marker(seq: Sequence, pool: MediaPool, marker: dict, template: str, span: tuple[int, int] | None = None,
                      top_text: str | None = None, **kw) -> Sequence:
    """Short 9:16 z highlightu (zakres) albo znacznika punktowego (``edit.short_span``).

    Nazwa sekwencji i – w szablonie z napisami – napis u góry = nazwa highlightu (chyba że podano ``top_text``).
    ``origin`` zapamiętuje sekwencję źródłową i highlight (nazwy plików przy eksporcie seryjnym).
    """
    a, b = span if span is not None else edit.short_span(seq, marker)
    hname = (marker.get("name") or "").strip()
    name = kw.pop("name", "")
    recipe = make_recipe(template, top_text, **kw)
    part = extract_range(seq, a, b, hname, skip_marker=marker.get("uid"))
    out = vertical_sequence(part, pool, template, name or hname or f"{seq.name} – Short",
                            top_text=hname if top_text is None else top_text, **recipe_kw(recipe))
    out.origin = {"seq": seq.uid, "seq_name": seq.name, "marker": marker.get("uid", ""), "name": hname,
                  "start": int(a), "end": int(b), "recipe": recipe}
    return out


def short_from_markers(seq: Sequence, pool: MediaPool, markers: list[dict], template: str, name: str = "",
                       top_text: str | None = None, **kw) -> Sequence:
    """Jeden Short 9:16 z kilku highlightów sklejonych w kolejności na osi (``concat_ranges``).

    Nazwa domyślnie „H1 + H2…”; ``origin`` jak przy jednym highlighcie (pierwszy w ``marker``), a ``markers``
    – wszystkie użyte, ``start`` / ``end`` – granice całości w źródle.
    """
    markers = sorted(markers, key=lambda m: edit.short_span(seq, m)[0])
    spans = [edit.short_span(seq, m) for m in markers]
    names = [(m.get("name") or "").strip() for m in markers]
    hname = (name or "").strip() or " + ".join(n for n in names if n)
    recipe = make_recipe(template, top_text, **kw)
    part = concat_ranges(seq, spans, hname, skip_markers=[m.get("uid") for m in markers])
    out = vertical_sequence(part, pool, template, hname or f"{seq.name} – Short",
                            top_text=hname if top_text is None else top_text, **recipe_kw(recipe))
    out.origin = {"seq": seq.uid, "seq_name": seq.name, "marker": markers[0].get("uid", "") if markers else "",
                  "markers": [m.get("uid", "") for m in markers], "name": hname,
                  "start": int(min((a for a, _b in spans), default=0)), "end": int(max((b for _a, b in spans), default=0)),
                  "recipe": recipe}
    return out


# ================================================================ przepis Shorta (etap 27)

def style_name(style) -> str | None:
    """Nazwa stylu napisów z ``BUILTIN_TEXT_STYLES`` (przepis trzyma nazwę, nie słownik); nieznany – ``None``."""
    if style is None or isinstance(style, str):
        return style or None
    from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
    return next((k for k, v in BUILTIN_TEXT_STYLES.items() if v == style), None)


def style_of(name) -> dict | None:
    """Nazwa stylu z przepisu → słownik stylu (``vertical_sequence``)."""
    if isinstance(name, dict):
        return name
    if not name:
        return None
    from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
    return BUILTIN_TEXT_STYLES.get(name)


def make_recipe(template: str, top_text: str | None = None, facecam_share: float = FACECAM_SHARE,
                bottom_text: str = "", title_style=None, blur_bg: bool = False, size=None) -> dict:
    """Przepis Shorta: szablon i opcje okna „Szablon pionowy” (``top_text`` None = napis z nazwy highlightu)."""
    r = {"template": template, "facecam_share": float(facecam_share), "bottom_text": bottom_text or "",
         "title_style": style_name(title_style), "blur_bg": bool(blur_bg), "top_text": top_text}
    if size is not None:
        r["size"] = [int(size[0]), int(size[1])]
    return r


def recipe_kw(recipe: dict) -> dict:
    """Opcje przepisu → argumenty ``vertical_sequence`` (bez szablonu i napisu u góry)."""
    return {"facecam_share": float(recipe.get("facecam_share", FACECAM_SHARE)),
            "bottom_text": recipe.get("bottom_text") or "", "title_style": style_of(recipe.get("title_style")),
            "blur_bg": bool(recipe.get("blur_bg")),
            **({"size": (int(recipe["size"][0]), int(recipe["size"][1]))} if recipe.get("size") else {})}


def recipe_of(seq: Sequence) -> dict | None:
    """Przepis Shorta (``None`` – stary Short albo zwykła sekwencja)."""
    o = seq.origin if isinstance(seq.origin, dict) else None
    r = o.get("recipe") if o else None
    return r if isinstance(r, dict) and r.get("template") in TEMPLATES else None


def origin_markers(seq: Sequence) -> list[str]:
    """uid highlightów, z których powstał Short (kolejność: pierwotne, potem doklejone)."""
    o = seq.origin if isinstance(seq.origin, dict) else {}
    if isinstance(o.get("markers"), list):
        return [u for u in o["markers"] if isinstance(u, str) and u]
    return [o["marker"]] if isinstance(o.get("marker"), str) and o["marker"] else []


def vertical_origin(src: Sequence, template: str, top_text: str = "", **kw) -> dict:
    """``origin`` sekwencji pionowej z całego filmu (``make_vertical``) – bez highlightu, z przepisem."""
    return {"seq": src.uid, "seq_name": src.name, "name": "", "whole": True,
            "recipe": make_recipe(template, top_text, **kw)}


def _short_part(src: Sequence, pool: MediaPool, marker: dict, recipe: dict) -> Sequence:
    """Fragment do doklejenia: highlight przerobiony szablonem Shorta, bez napisów szablonu."""
    kw = recipe_kw(recipe)
    kw["bottom_text"] = ""
    return short_from_marker(src, pool, marker, recipe["template"], top_text="", **kw)


def _glue(short: Sequence, part: Sequence) -> None:
    """Dokleja ścieżki ``part`` na końcu ``short`` (ścieżka o tym samym rodzaju i nazwie – kolejno; brak – nowa),
    napisy szablonu trwające cały film wydłuża o długość fragmentu."""
    from studio_hd.video import timemap
    from studio_hd.video.transform import is_element
    off, add = short.duration, part.duration
    if add <= 0:
        return
    for t in short.tracks:
        if t.kind == "overlay" and t.name == TITLES_TRACK:
            for c in t.clips:
                if is_element(c) and c.start == 0 and c.end == off:
                    timemap.grow_end(c, add)
    used: set[str] = set()
    for pt in part.tracks:
        if not pt.clips:
            continue
        dst = next((t for t in short.tracks if t.kind == pt.kind and t.name == pt.name and t.uid not in used), None)
        if dst is None:
            dst = short.add_track(pt.kind, pt.name)
        used.add(dst.uid)
        for c in pt.sorted_clips():
            c.start += off
            dst.clips.append(c)
    for m in part.markers:
        m["time"] += off
        if "end" in m:
            m["end"] += off
        short.markers.append(m)
    short.markers.sort(key=lambda x: x["time"])
    edit.fix_transitions(short)


def append_highlight(short: Sequence, src: Sequence, pool: MediaPool, marker: dict) -> int:
    """Highlight ``marker`` z ``src`` przerobiony przepisem Shorta i doklejony **na końcu** (napis u góry zostaje
    z pierwszego, napisy szablonu się wydłużają). Zmienia ``short`` w miejscu; zwraca długość doklejonego."""
    recipe = recipe_of(short)
    if recipe is None:
        raise ValueError("no recipe")
    part = _short_part(src, pool, marker, recipe)
    n = part.duration
    if n <= 0:
        return 0
    _glue(short, part)
    o = short.origin
    uid = marker.get("uid", "")
    o["markers"] = origin_markers(short) + [uid]
    o["appended"] = [u for u in o.get("appended") or [] if isinstance(u, str)] + [uid]
    a, b = part.origin["start"], part.origin["end"]
    o["start"] = 0 if o.get("whole") else min(int(o.get("start", a)), a)
    o["end"] = max(int(o.get("end", b)), b)
    o["seq"], o["seq_name"] = src.uid, src.name
    if not o.get("marker"):
        o["marker"] = uid
    return n


def rebuild_short(short: Sequence, src: Sequence, pool: MediaPool) -> tuple[int, int]:
    """Nowa zawartość Shorta z przepisu i **aktualnych** zakresów highlightów w ``src`` (ręczne zmiany w Shorcie
    giną). uid sekwencji, nazwa, status ✓ i style scenariusza zostają. Highlight, którego już nie ma – pominięty;
    wszystkich brak – ``ValueError``. Zmienia ``short`` w miejscu; zwraca (użyte, pominięte)."""
    recipe = recipe_of(short)
    if recipe is None:
        raise ValueError("no recipe")
    o = short.origin
    appended = [u for u in o.get("appended") or [] if isinstance(u, str)]
    base_uids = [u for u in origin_markers(short) if u not in appended]
    base = [m for m in (edit.find_marker(src, u) for u in base_uids) if m is not None]
    extra = [m for m in (edit.find_marker(src, u) for u in appended) if m is not None]
    missing = len(base_uids) + len(appended) - len(base) - len(extra)
    template, top = recipe["template"], recipe.get("top_text")
    kw = recipe_kw(recipe)
    if o.get("whole"):
        new = vertical_sequence(src, pool, template, short.name, top_text=top or "", **kw)
        new.origin = {"seq": src.uid, "seq_name": src.name, "name": "", "whole": True}
    else:
        if not base:
            if not extra:
                raise ValueError("no highlights")
            base, extra = extra[:1], extra[1:]
        if len(base) == 1:
            new = short_from_marker(src, pool, base[0], template, top_text=top, **kw)
        else:
            new = short_from_markers(src, pool, base, template, name=o.get("name") or "", top_text=top, **kw)
    new.origin["recipe"] = dict(recipe)
    used = len(base) + len(extra) if not o.get("whole") else 1 + len(extra)
    for m in extra:
        append_highlight(new, src, pool, m)
    short.tracks[:] = new.tracks
    short.markers = new.markers
    short.in_point, short.out_point = new.in_point, new.out_point
    short.origin = new.origin
    return used, missing
