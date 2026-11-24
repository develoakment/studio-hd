"""Wycinanie fragmentu sekwencji (etap 8): zakres highlightu → nowa sekwencja → Short 9:16.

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


def extract_range(seq: Sequence, start: int, end: int, name: str = "", skip_marker: str | None = None) -> Sequence:
    """Nowa sekwencja z fragmentu [start, end) sekwencji ``seq`` (wszystkie ścieżki), przesunięta do 0.

    Znaczniki z zakresu są przesunięte (zakresy przycięte do granic); ``skip_marker`` – pomijany (highlight,
    z którego powstaje Short). Zakres I/O nie jest kopiowany.
    """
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
    # nowe uid klipów i nowe klucze połączeń (kopia nie może dzielić tożsamości ze źródłem)
    links: dict[str, str] = {}
    for t in out.tracks:
        t.locked = locks.get(t.uid, False)
        t.uid = new_uid()
        for c in t.clips:
            c.uid = new_uid()
            if c.link:
                c.link = links.setdefault(c.link, new_uid())
    edit.fix_transitions(out)
    # znaczniki z zakresu
    marks = []
    for m in seq.markers:
        if m["uid"] == skip_marker:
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
