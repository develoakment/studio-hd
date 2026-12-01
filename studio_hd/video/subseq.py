"""Wycinanie fragmentu sekwencji (etap 8): zakres highlightu → nowa sekwencja → Short 9:16.

``concat_ranges`` / ``short_from_markers`` – kilka highlightów sklejonych w jednego Shorta (kolejność na osi).

``extract_range`` robi kopię sekwencji, tnie ją w początku i końcu zakresu tą samą operacją co „Podziel”
(``edit.split`` – czas źródła, prędkość, klatki kluczowe, animacje i przejścia liczone w jednym miejscu),
wyrzuca klipy spoza zakresu i przesuwa resztę do zera. Klipy dostają nowe uid, połączenia obraz–dźwięk zostają
(z nowymi kluczami). Short jest **kopią** klipów w chwili utworzenia – późniejsze zmiany źródła go nie zmieniają.
"""
from __future__ import annotations

import copy

from studio_hd.video import edit
from studio_hd.video.layouts import vertical_sequence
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
    part = extract_range(seq, a, b, hname, skip_marker=marker.get("uid"))
    out = vertical_sequence(part, pool, template, kw.pop("name", "") or hname or f"{seq.name} – Short",
                            top_text=hname if top_text is None else top_text, **kw)
    out.origin = {"seq": seq.uid, "seq_name": seq.name, "marker": marker.get("uid", ""), "name": hname,
                  "start": int(a), "end": int(b)}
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
    part = concat_ranges(seq, spans, hname, skip_markers=[m.get("uid") for m in markers])
    out = vertical_sequence(part, pool, template, hname or f"{seq.name} – Short",
                            top_text=hname if top_text is None else top_text, **kw)
    out.origin = {"seq": seq.uid, "seq_name": seq.name, "marker": markers[0].get("uid", "") if markers else "",
                  "markers": [m.get("uid", "") for m in markers], "name": hname,
                  "start": int(min((a for a, _b in spans), default=0)), "end": int(max((b for _a, b in spans), default=0))}
    return out
