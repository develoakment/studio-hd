"""Operacje montażowe na sekwencji (bez Qt – testowalne i używane przez oś czasu).

Zasady jak w Filmorze/Camtasii:
- klipy z tego samego wstawienia (obraz + ścieżki dźwięku) mają wspólny ``link`` i edytują się razem
  (chyba że wywołanie poda ``linked=False`` – w UI: Alt);
- klipy na jednej ścieżce nie nachodzą na siebie: przesunięcie/przycięcie, które by to spowodowało, jest
  ograniczane do najbliższej dozwolonej pozycji albo odrzucane;
- czasy są wyrównywane do klatek sekwencji;
- przejście (``props["trans_in"]`` klipu prawego, etap 7) żyje tylko, dopóki lewy sąsiad jest ten sam i przylega –
  każda operacja kończy się ``fix_transitions``.
"""
from __future__ import annotations

import copy

from fractions import Fraction

from studio_hd.video import keyframes as KF
from studio_hd.video import presets as P
from studio_hd.video import timemap as TM
from studio_hd.video import transitions as TR
from studio_hd.video.timeline import Clip, MediaPool, Sequence, Track, frame_ticks, new_uid, s_to_ticks, snap_to_frame

MARKER_COLORS = ["#ffd400", "#ff5c5c", "#4ad66d", "#4aa3ff", "#c77dff", "#ff9f43"]


# ---------------------------------------------------------------- wyszukiwanie

def find_clip(seq: Sequence, uid: str) -> tuple[Track, Clip] | tuple[None, None]:
    for t in seq.tracks:
        for c in t.clips:
            if c.uid == uid:
                return t, c
    return None, None


def all_clips(seq: Sequence):
    for t in seq.tracks:
        for c in t.clips:
            yield t, c


def clips_beside(seq: Sequence, t: int, forward: bool) -> list[str]:
    """Klipy wszystkich ścieżek w prawo (``forward``) albo w lewo od ``t`` – razem z klipem przeciętym głowicą."""
    return [c.uid for _t, c in all_clips(seq) if (c.end > t if forward else c.start < t)]


def with_linked(seq: Sequence, uids, linked: bool = True) -> set[str]:
    """Zaznaczenie rozszerzone o klipy połączone (obraz ↔ dźwięk)."""
    uids = set(uids)
    if not linked:
        return uids
    links = {c.link for _t, c in all_clips(seq) if c.uid in uids and c.link}
    return uids | {c.uid for _t, c in all_clips(seq) if c.link and c.link in links}


def clips_at(seq: Sequence, t: int) -> list[tuple[Track, Clip]]:
    return [(tr, c) for tr, c in all_clips(seq) if c.start <= t < c.end]


def edit_points(seq: Sequence) -> list[int]:
    pts = {0}
    for _t, c in all_clips(seq):
        pts.add(c.start)
        pts.add(c.end)
    return sorted(pts)


def media_len(pool: MediaPool | None, c: Clip) -> int | None:
    """Długość materiału źródłowego (plik albo sekwencja zagnieżdżona) w tickach; None – nieznana."""
    if c.nested:
        sub = pool.find_sequence(c.media) if pool is not None else None
        return sub.duration if sub is not None else None
    ref = pool.get(c.media) if pool is not None else None
    return s_to_ticks(ref.info.duration) if ref is not None else None


def _min_len(seq: Sequence) -> int:
    return int(round(frame_ticks(seq.fps)))


# ---------------------------------------------------------------- cięcie

def split(seq: Sequence, t: int, uids=None, linked: bool = True) -> list[str]:
    """Tnie klipy w czasie ``t`` (zaznaczone + połączone albo – gdy brak zaznaczenia – wszystkie pod głowicą
    na odblokowanych ścieżkach). Zwraca uid nowych (prawych) części. ``linked=False`` – tylko podane klipy."""
    t = snap_to_frame(t, seq.fps)
    targets = with_linked(seq, uids, linked) if uids else None
    new_links: dict[str, str] = {}
    created: list[str] = []
    before = trans_pairs(seq)
    renamed: dict[str, str] = {}
    for track in seq.tracks:
        if track.locked:
            continue
        for c in list(track.clips):
            if targets is not None and c.uid not in targets:
                continue
            if not (c.start < t < c.end):
                continue
            off = t - c.start
            total = c.duration
            right = Clip(new_uid(), c.media, t, c.src_in, c.src_out, c.stream,
                         new_links.setdefault(c.link, new_uid()) if c.link else "", c.name, c.enabled,
                         copy.deepcopy(c.props))
            TM.split_at(c, right, off)              # źródło obu części zgodne z prędkością / odwróceniem
            KF.split_kf(c, right, off, total)
            P.split_anims(c, right, off)
            c.props.pop("fade_out", None)           # wejście zostaje na lewej części, wyjście na prawej
            right.props.pop("fade_in", None)
            right.props.pop("trans_in", None)       # przejście zostaje na początku lewej części
            renamed[c.uid] = right.uid              # klip za cięciem ma teraz z lewej prawą część
            track.clips.append(right)
            created.append(right.uid)
    fix_transitions(seq, before, renamed)
    return created


# ---------------------------------------------------------------- usuwanie

def delete(seq: Sequence, uids, ripple: bool = False, linked: bool = True) -> int:
    """Usuwa klipy. ``ripple`` – kolejne klipy na tych ścieżkach przesuwają się w lewo i zamykają lukę."""
    targets = with_linked(seq, uids, linked)
    removed = 0
    before = trans_pairs(seq)
    ref = main_track(seq)
    for track in seq.tracks:
        if track.locked:
            continue
        gone = sorted((c for c in track.clips if c.uid in targets), key=lambda c: c.start)
        if not gone:
            continue
        track.clips = [c for c in track.clips if c.uid not in targets]
        removed += len(gone)
        if ripple:
            for c in track.clips:
                shift = sum(g.duration for g in gone if g.end <= c.start)
                c.start -= shift
            if track is ref:                     # znaczniki idą za materiałem głównej ścieżki (etap 8)
                _ripple_markers(seq, [(g.start, g.end) for g in gone])
    fix_transitions(seq, before)
    return removed


def close_gap(seq: Sequence, track_uid: str, t: int) -> int:
    """Usuwa przerwę na ścieżce w miejscu ``t`` (przesuwa kolejne klipy). Zwraca długość przerwy."""
    track = next((x for x in seq.tracks if x.uid == track_uid), None)
    if track is None or track.locked:
        return 0
    clips = track.sorted_clips()
    if any(c.start <= t < c.end for c in clips):
        return 0
    prev_end = max((c.end for c in clips if c.end <= t), default=0)
    nxt = next((c for c in clips if c.start > t), None)
    if nxt is None:
        return 0
    gap = nxt.start - prev_end
    if track is main_track(seq):
        _ripple_markers(seq, [(prev_end, nxt.start)])
    for c in clips:
        if c.start >= nxt.start:
            c.start -= gap
    fix_transitions(seq)
    return gap


# ---------------------------------------------------------------- przesuwanie

def _tracks_of_kind(seq: Sequence, kind: str) -> list[Track]:
    """Grupa ścieżek rodzaju ``kind``: obraz (stos od spodu, wszystkie rodzaje obrazu) albo dźwięk (od góry)."""
    return seq.audio_stack() if kind == "audio" else seq.visual_stack()


def same_group(a: str, b: str) -> bool:
    """Czy rodzaje ścieżek należą do tej samej grupy (obraz: video/overlay, dźwięk: audio)."""
    return (a == "audio") == (b == "audio")


def can_place(seq: Sequence, placements: dict[str, tuple[Track, int]]) -> bool:
    """Czy klipy (uid → (ścieżka docelowa, nowy start)) zmieszczą się bez nachodzenia."""
    moving = set(placements)
    by_track: dict[str, list[tuple[int, int]]] = {}
    for uid, (track, start) in placements.items():
        if track.locked or start < 0:
            return False
        _t, c = find_clip(seq, uid)
        span = (start, start + c.duration)
        for other in by_track.get(track.uid, []):
            if span[0] < other[1] and other[0] < span[1]:
                return False
        by_track.setdefault(track.uid, []).append(span)
        if track.overlaps(span[0], span[1], ignore=moving):
            return False
    return True


def move(seq: Sequence, uids, dt: int, dtrack: int = 0, linked: bool = True, dtrack_kind: str | None = None,
         snap: bool = True) -> bool:
    """Przesuwa klipy o ``dt`` ticków i ``dtrack`` pięter w grupie ścieżek (obraz – wspólny stos ``visual_stack``
    bez względu na rodzaj, dźwięk – ``audio_stack``).

    ``dtrack`` dotyczy klipów z ``uids`` na ścieżkach grupy ``dtrack_kind`` (domyślnie: obrazu);
    pozostałe (np. połączony dźwięk) zmieniają tylko czas. ``snap=False`` – ``dt`` co do ticka (odstęp liczony
    z położenia innych klipów: zaokrąglenie do klatki przy 29,97 fps mogło dać kolizję o 1 tick).
    Zwraca False (bez zmian), gdy nowe położenie koliduje z innymi klipami.
    """
    targets = with_linked(seq, uids, linked)
    if not targets:
        return False
    starts = [find_clip(seq, u)[1].start for u in targets]
    dt = max(dt, -min(starts))
    if snap:
        dt = snap_to_frame(dt, seq.fps) if dt >= 0 else -snap_to_frame(-dt, seq.fps)
    placements: dict[str, tuple[Track, int]] = {}
    chosen = set(uids)
    for uid in targets:
        track, c = find_clip(seq, uid)
        dest = track
        kind_ok = same_group(track.kind, dtrack_kind or "video")
        if dtrack and kind_ok and uid in chosen:
            group = _tracks_of_kind(seq, track.kind)
            idx = group.index(track) + dtrack
            if not 0 <= idx < len(group):
                return False
            dest = group[idx]
        if track.locked:
            return False
        placements[uid] = (dest, c.start + dt)
    if not can_place(seq, placements):
        return False
    before = trans_pairs(seq)
    for uid, (dest, start) in placements.items():
        track, c = find_clip(seq, uid)
        c.start = start
        if dest is not track:
            track.clips.remove(c)
            dest.clips.append(c)
    fix_transitions(seq, before)
    return True


def floors(seq: Sequence, anchor_uid: str, dest_uid: str) -> tuple[int, str] | None:
    """O ile pięter (i w której grupie) przesunąć klip ``anchor_uid``, by trafił na ścieżkę ``dest_uid``.
    None – ścieżka z innej grupy (obraz ↔ dźwięk) albo jej brak."""
    track, _c = find_clip(seq, anchor_uid)
    dest = next((t for t in seq.tracks if t.uid == dest_uid), None)
    if track is None or dest is None or not same_group(track.kind, dest.kind):
        return None
    group = _tracks_of_kind(seq, track.kind)
    return group.index(dest) - group.index(track), track.kind


def move_to(seq: Sequence, uids, dt: int, dest: str | None = None, linked: bool = True,
            anchor: str | None = None) -> bool:
    """Jak ``move``, ale cel w pionie to **ścieżka** ``dest`` (uid): klip ``anchor`` (domyślnie pierwszy z ``uids``
    z tej samej grupy co ścieżka) trafia na nią, pozostałe klipy tej grupy przesuwają się o tyle samo pięter (układ
    zostaje). Klipy drugiej grupy (połączony dźwięk / obraz) zmieniają tylko czas. Wypadnięcie poza stos albo
    kolizja → False, bez zmian."""
    target = next((t for t in seq.tracks if t.uid == dest), None) if dest else None
    if target is None:
        return move(seq, uids, dt, 0, linked)
    ids = list(uids)
    if anchor is None or anchor not in ids:
        anchor = next((u for u in ids if find_clip(seq, u)[0] is not None
                       and same_group(find_clip(seq, u)[0].kind, target.kind)), None)
    fl = floors(seq, anchor, dest) if anchor is not None else None
    if fl is None:
        return move(seq, uids, dt, 0, linked)
    return move(seq, uids, dt, fl[0], linked, fl[1])


def clamp_move(seq: Sequence, uids, dt: int, linked: bool = True) -> int:
    """Największe przesunięcie w stronę ``dt`` bez kolizji (przy przeciąganiu do sąsiedniego klipu)."""
    targets = with_linked(seq, uids, linked)
    for uid in targets:
        track, c = find_clip(seq, uid)
        others = [o for o in track.clips if o.uid not in targets]
        if dt > 0:
            dt = min(dt, min((o.start - c.end for o in others if o.start >= c.end), default=dt))
        else:
            dt = max(dt, max((o.end - c.start for o in others if o.end <= c.start), default=dt), -c.start)
    return dt


def gap_to_neighbour(seq: Sequence, uids, forward: bool, linked: bool = True) -> int | None:
    """Przesunięcie (ze znakiem), po którym zaznaczenie – jedną grupą, z zachowaniem odstępów między klipami –
    dotknie najbliższego niezaznaczonego klipu **na tej samej ścieżce** (w lewo także początku osi). Zatrzymuje je
    pierwszy klip grupy, który dojdzie do sąsiada. 0 – już przylega; None – w prawo nie ma żadnego klipu."""
    targets = with_linked(seq, uids, linked)
    best: int | None = None
    for uid in targets:
        track, c = find_clip(seq, uid)
        if track is None:
            continue
        others = [o for o in track.clips if o.uid not in targets]
        if forward:        # przejście z sąsiadem (zakładka klipów) = już przylega
            gaps = [max(0, o.start - c.end) for o in others if o.end > c.end]
        else:
            gaps = [max(0, c.start - o.end) for o in others if o.start < c.start] + [c.start]
        if gaps:
            best = min(gaps) if best is None else min(best, min(gaps))
    if best is None:
        return None
    return best if forward else -best


# ---------------------------------------------------------------- przycinanie

def trim(seq: Sequence, uid: str, edge: str, new_time: int, pool: MediaPool | None = None, ripple: bool = False,
         linked: bool = True) -> bool:
    """Przycina początek (``edge="start"``) albo koniec (``"end"``) klipu do ``new_time`` na osi.

    Ograniczenia: długość ≥ 1 klatka, nie dalej niż materiał w pliku, bez nachodzenia na sąsiada.
    ``ripple`` – kolejne klipy na ścieżce (i ścieżkach klipów połączonych) przesuwają się o zmianę długości,
    a przy przycinaniu początku klip zostaje w miejscu.
    """
    track, c = find_clip(seq, uid)
    if c is None or track.locked:
        return False
    new_time = snap_to_frame(new_time, seq.fps)
    group = [u for u in with_linked(seq, [uid], linked)
             if (find_clip(seq, u)[1].start, find_clip(seq, u)[1].end) == (c.start, c.end)]
    minlen = _min_len(seq)
    if edge == "start":
        delta = new_time - c.start              # >0 skraca, <0 wydłuża
        for u in group:
            t2, k = find_clip(seq, u)
            delta = min(delta, k.duration - minlen)
            room = TM.media_room(k, media_len(pool, k), "start")   # element / stopklatka: bez limitu
            if room is not None:
                delta = max(delta, -room)
            if not ripple:
                prev_end = max((o.end for o in t2.clips if o.uid != k.uid and o.end <= k.start), default=0)
                delta = max(delta, prev_end - k.start)
        if delta == 0:
            return False
        before = trans_pairs(seq)
        for u in group:
            t2, k = find_clip(seq, u)
            old_end = k.end
            TM.grow_start(k, delta)
            KF.shift_kf(k, -delta)              # klatki zostają w tym samym miejscu obrazu
            P.shift_anims(k, delta)
            if ripple:
                _shift_after(t2, k, old_end, -delta)
            else:
                k.start += delta
        fix_transitions(seq, before)
        return True
    if edge == "end":
        delta = new_time - c.end                # >0 wydłuża
        for u in group:
            t2, k = find_clip(seq, u)
            delta = max(delta, minlen - k.duration)
            room = TM.media_room(k, media_len(pool, k), "end")
            if room is not None:
                delta = min(delta, room)
            if not ripple:
                next_start = min((o.start for o in t2.clips if o.uid != k.uid and o.start >= k.end), default=None)
                if next_start is not None:
                    delta = min(delta, next_start - k.end)
        if delta == 0:
            return False
        before = trans_pairs(seq)
        for u in group:
            t2, k = find_clip(seq, u)
            old_end = k.end
            TM.grow_end(k, delta)
            if ripple:
                for o in t2.clips:
                    if o.uid != k.uid and o.start >= old_end:
                        o.start += delta
        fix_transitions(seq, before)
        return True
    raise ValueError(edge)


def _shift_after(track: Track, clip: Clip, old_end: int, delta: int) -> None:
    """Ripple przy przycinaniu początku: klip zostaje, jego koniec i następne klipy przesuwają się o ``delta``."""
    for o in track.clips:
        if o.uid != clip.uid and o.start >= old_end:
            o.start += delta


def trim_to_playhead(seq: Sequence, uids, t: int, edge: str, pool: MediaPool | None = None) -> int:
    """Alt+[ / Alt+] w Filmorze: przytnij początek/koniec klipów pod głowicą do głowicy."""
    targets = set(uids) if uids else {c.uid for _t, c in clips_at(seq, t)}
    done = 0
    seen: set[str] = set()
    for uid in list(targets):
        if uid in seen:
            continue
        _t, c = find_clip(seq, uid)
        if c is None or not (c.start < t < c.end):
            continue
        seen |= with_linked(seq, [uid])
        done += trim(seq, uid, edge, t, pool)
    return done


# ---------------------------------------------------------------- przyciąganie

def snap_targets(seq: Sequence, exclude=(), playhead: int | None = None) -> list[int]:
    pts = {0}
    for _t, c in all_clips(seq):
        if c.uid in exclude:
            continue
        pts.add(c.start)
        pts.add(c.end)
    if playhead is not None:
        pts.add(playhead)
    pts.update(int(m["time"]) for m in seq.markers)
    pts.update(int(m["end"]) for m in seq.markers if is_range(m))
    return sorted(pts)


def snap(value: int, targets: list[int], tolerance: int) -> tuple[int, int | None]:
    """Najbliższy punkt przyciągania w zasięgu ``tolerance`` → (wartość, punkt albo None)."""
    best, hit = value, None
    for p in targets:
        if abs(p - value) <= tolerance and (hit is None or abs(p - value) < abs(hit - value)):
            best, hit = p, p
    return best, hit


# ---------------------------------------------------------------- znaczniki

MARKER_FIELDS = ("time", "end", "name", "color", "note", "short", "done", "chapter")
CHAPTER_COLOR = "#4aa3ff"                       # znacznik rozdziału YouTube (etap 9)
POINT_BEFORE_S, POINT_AFTER_S = 20.0, 10.0      # Short ze znacznika punktowego: 20 s przed, 10 s po
SHORT_WARN_S = 60.0                             # dłuższy zakres – ostrzeżenie (klasyczny Short ≤ 60 s)


def add_marker(seq: Sequence, t: int, name: str = "", color: str | None = None, end: int | None = None,
               note: str = "", chapter: bool = False) -> dict:
    """Znacznik punktowy albo – z ``end`` – zakres (highlight) [t, end). ``chapter`` – rozdział YouTube."""
    t = snap_to_frame(max(0, t), seq.fps)
    if chapter:
        n = sum(1 for m in seq.markers if m.get("chapter")) + 1
        name = name or f"Rozdział {n}"
    m = {"uid": new_uid(), "time": t, "name": name or f"Znacznik {len(seq.markers) + 1}",
         "color": color or (CHAPTER_COLOR if chapter else MARKER_COLORS[0]), "note": note}
    if chapter:
        m["chapter"] = True
    if end is not None:
        end = snap_to_frame(int(end), seq.fps)
        if end - t >= _min_len(seq):
            m["end"] = end
    seq.markers.append(m)
    seq.markers.sort(key=lambda x: x["time"])
    return m


def add_range(seq: Sequence, start: int, end: int, name: str = "", color: str | None = None,
              note: str = "") -> dict | None:
    """Highlight [start, end) (kolejność dowolna); krótszy niż klatka – None."""
    a, b = sorted((int(start), int(end)))
    a = snap_to_frame(max(0, a), seq.fps)
    b = snap_to_frame(b, seq.fps)
    if b - a < _min_len(seq):
        return None
    n = sum(1 for m in seq.markers if is_range(m)) + 1
    return add_marker(seq, a, name or f"Highlight {n}", color or MARKER_COLORS[1], b, note)


def add_recording_markers(seq: Sequence, clip: Clip, marks, names: dict[str, str] | None = None) -> int:
    """Znaczniki zapisane w trakcie nagrywania (``obs_bridge.ObsMarker``, sekundy pliku) na osi – w miejscach, w
    których leży wstawiony ``clip``. Pomija te spoza wstawionego fragmentu i już istniejące; zwraca liczbę dodanych.

    ``names`` – nazwy domyślne z ``{n}`` dla rodzajów ``marker`` / ``highlight`` / ``chapter``. Highlight bez końca
    (nagranie skończyło się wcześniej) zostaje punktem w swoim kolorze."""
    names = names or {}
    frame = int(frame_ticks(seq.fps))
    n = 0
    for m in marks:
        src = s_to_ticks(m.time)
        if not clip.src_in <= src < clip.src_out:
            continue
        t = snap_to_frame(clip.start + src - clip.src_in, seq.fps)
        end = min(clip.start + s_to_ticks(m.end) - clip.src_in, clip.end) if m.end is not None else None
        chapter, rng = m.kind == "chapter", m.kind == "highlight"
        if any(abs(int(x["time"]) - t) < frame and bool(x.get("chapter")) == chapter
               and is_range(x) == (end is not None) for x in seq.markers):
            continue
        same = sum(1 for x in seq.markers if (bool(x.get("chapter")) if chapter else is_range(x) if rng
                                              else not x.get("chapter") and not is_range(x)))
        name = m.name or (names[m.kind].format(n=same + 1) if m.kind in names else "")
        add_marker(seq, t, name, MARKER_COLORS[1] if rng else None, end, chapter=chapter)
        n += 1
    return n


def is_range(m: dict) -> bool:
    return m.get("end") is not None and int(m["end"]) > int(m["time"])


def marker_span(m: dict) -> tuple[int, int]:
    """(początek, koniec) zakresu; dla punktu – (czas, czas)."""
    t = int(m["time"])
    return (t, int(m["end"])) if is_range(m) else (t, t)


def find_marker(seq: Sequence, uid: str) -> dict | None:
    return next((m for m in seq.markers if m["uid"] == uid), None)


def short_span(seq: Sequence, m: dict, before: float = POINT_BEFORE_S, after: float = POINT_AFTER_S) -> tuple[int, int]:
    """Zakres Shorta dla znacznika: zakres jak jest, punkt – ``before`` s przed i ``after`` s po (w granicach filmu)."""
    if is_range(m):
        a, b = marker_span(m)
    else:
        t = int(m["time"])
        a, b = t - s_to_ticks(before), t + s_to_ticks(after)
    dur = seq.duration
    a = snap_to_frame(max(0, a), seq.fps)
    b = snap_to_frame(min(b, dur) if dur > 0 else b, seq.fps)
    return a, max(a, b)


def remove_marker(seq: Sequence, uid: str) -> None:
    seq.markers[:] = [m for m in seq.markers if m["uid"] != uid]


def update_marker(seq: Sequence, uid: str, **fields) -> None:
    """Zmiana pól znacznika. ``end=None`` zamienia zakres w punkt, ``short=None`` / ``done=False`` usuwa pole."""
    for m in seq.markers:
        if m["uid"] != uid:
            continue
        for k, v in fields.items():
            if k not in MARKER_FIELDS:
                continue
            if k in ("end", "short") and v is None or k in ("done", "chapter") and not v:
                m.pop(k, None)
            elif k in ("done", "chapter"):
                m[k] = True
            else:
                m[k] = int(v) if k in ("time", "end") else v
        if "end" in m and int(m["end"]) - int(m["time"]) < _min_len(seq):
            m.pop("end", None)
    seq.markers.sort(key=lambda x: x["time"])


def set_marker_edge(seq: Sequence, uid: str, edge: str, t: int) -> None:
    """Przeciąganie krawędzi zakresu (``edge`` = "start" | "end"); zakres ma co najmniej jedną klatkę."""
    m = find_marker(seq, uid)
    if m is None or not is_range(m):
        return
    a, b = marker_span(m)
    t = snap_to_frame(max(0, int(t)), seq.fps)
    ml = _min_len(seq)
    if edge == "start":
        m["time"] = min(t, b - ml)
    else:
        m["end"] = max(t, a + ml)
    seq.markers.sort(key=lambda x: x["time"])


def move_marker(seq: Sequence, uid: str, t: int) -> None:
    """Przesuwa znacznik (zakres w całości – długość bez zmian) tak, by zaczynał się w ``t``."""
    m = find_marker(seq, uid)
    if m is None:
        return
    a, b = marker_span(m)
    rng = is_range(m)
    t = snap_to_frame(max(0, int(t)), seq.fps)
    m["time"] = t
    if rng:
        m["end"] = t + (b - a)
    seq.markers.sort(key=lambda x: x["time"])


def _ripple_markers(seq: Sequence, spans: list[tuple[int, int]]) -> None:
    """Po usunięciu fragmentów ``spans`` (z zamknięciem luki) znaczniki za nimi idą w lewo razem z materiałem;
    znacznik w środku usuniętego fragmentu trafia na miejsce cięcia, zakres się skraca."""
    spans = sorted(spans)
    if not spans:
        return

    def mp(t: int) -> int:
        shift = 0
        for a, b in spans:
            if t >= b:
                shift += b - a
            elif t > a:
                return a - shift
        return t - shift
    for m in seq.markers:
        a, b = marker_span(m)
        m["time"] = mp(a)
        if is_range(m):
            m["end"] = mp(b)
            if m["end"] - m["time"] < _min_len(seq):
                m.pop("end", None)
    seq.markers.sort(key=lambda x: x["time"])


def main_track(seq: Sequence) -> Track | None:
    """Ścieżka „materiału”, za którą idą znaczniki: pierwsza ścieżka wideo z klipami, inaczej pierwsza z klipami."""
    return next((t for t in seq.tracks_of("video") if t.clips), None) or next((t for t in seq.tracks if t.clips), None)


# ---------------------------------------------------------------- ścieżki

def can_remove_track(seq: Sequence, t: Track | None) -> bool:
    """Pustą ścieżkę można usunąć – poza ostatnią ścieżką „video” (podstawa stosu) i ostatnią „audio”."""
    if t is None or t.clips:
        return False
    return t.kind == "overlay" or len([x for x in seq.tracks if x.kind == t.kind]) > 1


def remove_track(seq: Sequence, track_uid: str) -> bool:
    """Usuwa pustą ścieżkę (ostatnia ścieżka wideo i ostatnia audio zostają; nakładki można usunąć wszystkie)."""
    t = next((x for x in seq.tracks if x.uid == track_uid), None)
    if not can_remove_track(seq, t):
        return False
    seq.tracks.remove(t)
    return True


def remove_empty_tracks(seq: Sequence) -> int:
    """Usuwa wszystkie puste ścieżki (zostaje minimum – jedna „video”, jedna „audio”). Zwraca liczbę usuniętych."""
    return sum(remove_track(seq, t.uid) for t in list(reversed(seq.tracks)))


def prune_emptied(seq: Sequence, had_clips: set[str]) -> int:
    """Etap 14: ścieżki, które w tej zmianie straciły ostatni klip (uid w ``had_clips``), znikają same (poza
    minimum z ``remove_track``). Puste ścieżki dodane ręcznie zostają."""
    return sum(remove_track(seq, t.uid) for t in list(reversed(seq.tracks)) if t.uid in had_clips and not t.clips)


def ensure_free_track(seq: Sequence, group: str, ignore=frozenset(), uid: str | None = None) -> Track:
    """Reguła „najwyżej jedna pusta”: najwyższa ścieżka obrazu (``group`` "visual") / najniższa dźwięku ("audio"),
    gdy jest pusta (klipy z ``ignore`` – przeciągane – się nie liczą) i niezablokowana; inaczej nowa ścieżka –
    „overlay” na wierzch obrazu albo „audio” na dół. ``uid`` – uid nowej ścieżki (stały „duch” przy przeciąganiu)."""
    audio = group == "audio"
    stack = seq.audio_stack() if audio else seq.visual_stack()
    if stack and all(c.uid in ignore for c in stack[-1].clips) and not stack[-1].locked:
        return stack[-1]
    return seq.add_track("audio" if audio else "overlay", uid=uid)


def insert_track(seq: Sequence, ref_uid: str | None, where: str = "above", group: str = "visual") -> Track:
    """Nowa ścieżka powyżej / poniżej ścieżki ``ref_uid`` (na ekranie). Bez ``ref_uid`` – obraz na wierzch,
    dźwięk na dół (``group`` "visual"/"audio"). Ścieżka obrazu dostaje rodzaj sąsiada – kolejność warstw zależy
    tylko od miejsca w stosie."""
    ref = next((t for t in seq.tracks if t.uid == ref_uid), None) if ref_uid else None
    if ref is None:
        return seq.add_track("audio" if group == "audio" else "overlay")
    i = seq.tracks.index(ref)
    if ref.kind == "audio":                        # dźwięk: od góry do dołu razem z indeksem
        return seq.add_track("audio", index=i if where == "above" else i + 1)
    return seq.add_track(ref.kind, index=i + 1 if where == "above" else i)


AUTO_NAMES = ("Wideo", "Nakładki", "Audio", "Ścieżka", "Video", "Overlay", "Track")


def is_auto_name(name: str) -> bool:
    """Nazwa nadana automatycznie („Wideo 2”, „Nakładki 1”, „Audio 3”, „Ścieżka 4”) albo pusta."""
    head, _sp, num = (name or "").strip().rpartition(" ")
    return not (name or "").strip() or (head in AUTO_NAMES and num.isdigit())


def track_number(seq: Sequence, track: Track) -> int:
    """Numer jak w Filmorze: ścieżki obrazu 1, 2, 3… od dołu, dźwięku 1, 2… od góry."""
    stack = seq.audio_stack() if track.kind == "audio" else seq.visual_stack()
    return stack.index(track) + 1 if track in stack else 0


def match_media(seq: Sequence, ref) -> bool:
    """Pusta sekwencja przyjmuje rozdzielczość i fps pierwszego klipu (jak „Dopasuj do mediów” w Filmorze)."""
    if any(t.clips for t in seq.tracks) or not ref.info.has_video:
        return False
    w, h = ref.info.display_size
    from fractions import Fraction
    fps = Fraction(ref.info.fps_num, ref.info.fps_den or 1) if ref.info.fps_num else seq.fps
    changed = (w, h, fps) != (seq.width, seq.height, seq.fps)
    seq.width, seq.height = w - w % 2, h - h % 2
    seq.fps_num, seq.fps_den = fps.numerator, fps.denominator
    return changed


# ---------------------------------------------------------------- prędkość, stopklatka, odwrócenie (etap 5)

def retimable(seq: Sequence, uids) -> list[tuple[Track, Clip]]:
    """Klipy z pliku i klipy sekwencji zagnieżdżonych (obraz i dźwięk, bez elementów i stopklatek) z zaznaczenia
    + połączone."""
    out = []
    for u in with_linked(seq, uids):
        t, c = find_clip(seq, u)
        if c is not None and c.stream != "element" and not TM.is_freeze(c) and not t.locked:
            out.append((t, c))
    return out


def reversible(seq: Sequence, uids) -> list[tuple[Track, Clip]]:
    """Jak ``retimable``, ale bez sekwencji zagnieżdżonych (tych nie da się odtwarzać od końca)."""
    return [(t, c) for t, c in retimable(seq, uids) if not c.nested]


def followers(seq: Sequence, uids) -> list[tuple[Track, Clip]]:
    """Elementy (napisy, teksty, naklejki) z zaznaczenia na odblokowanych ścieżkach – przy zmianie prędkości
    jadą za klipem pod sobą (etap 35)."""
    out = []
    for u in uids:
        t, c = find_clip(seq, u)
        if c is not None and c.stream == "element" and not t.locked:
            out.append((t, c))
    return out


def _host_of(e: Clip, hosts: list[tuple[Track, Clip]], visual: set[str]) -> Clip | None:
    """Klip, za którym jedzie element: obejmuje jego początek (inaczej – nachodzi na element); obraz ma
    pierwszeństwo przed dźwiękiem, potem dłuższe nakładanie."""
    best, key = None, None
    for t, c in hosts:
        ov = min(e.end, c.end) - max(e.start, c.start)
        covers = c.start <= e.start < c.end
        if ov <= 0 and not covers:
            continue
        k = (covers, t.uid in visual, ov)
        if key is None or k > key:
            best, key = c, k
    return best


def _next_start(track: Track, uid: str, end: int, ranges: dict[str, tuple[int, int]] | None = None) -> int | None:
    """Początek najbliższego klipu ścieżki od ``end`` (``ranges`` – nowe położenia klipów w trakcie zmiany)."""
    ranges = ranges or {}
    starts = (ranges.get(o.uid, (o.start, o.end))[0] for o in track.clips if o.uid != uid)
    return min((s for s in starts if s >= end), default=None)


def set_speed(seq: Sequence, uids, sp: float, pool: MediaPool | None = None, stretch: bool = False) -> bool:
    """Nowa prędkość klipów (z połączonym dźwiękiem): początek zostaje, długość na osi = materiał / prędkość.

    Etap 33: elementy z zaznaczenia (napisy, teksty, naklejki) jadą za klipem pod sobą – zostają w tych samych
    chwilach nagrania (początek i długość przeliczone jak czas klipu, klatki kluczowe też). ``stretch``
    („Rozciągnij górne bloczki do następnego”): każdy z nich wydłuża się do początku następnego klipu na swojej
    ścieżce, najdalej do końca klipu pod spodem (animacje wejścia / wyjścia bez zmian).

    Zwraca False (bez zmian), gdy klip po zmianie nachodziłby na inny na swojej ścieżce.
    """
    sp = max(TM.MIN_SPEED, min(TM.MAX_SPEED, float(sp)))
    items = retimable(seq, uids)
    if not items:
        return False
    minlen = _min_len(seq)
    lens: dict[str, int] = {}
    ranges: dict[str, tuple[int, int]] = {}
    for _track, c in items:
        span = c.src_out - c.src_in
        lens[c.uid] = new_len = max(minlen, snap_to_frame(int(round(span / sp)), seq.fps))
        ranges[c.uid] = (c.start, c.start + new_len)
    visual = {t.uid for t in seq.visual_stack()}
    follow: list[tuple[Track, Clip, Clip, float]] = []
    for t, e in followers(seq, uids):
        host = _host_of(e, items, visual)
        if host is None:                                   # nie leży nad żadnym zmienianym klipem – zostaje
            continue
        k = lens[host.uid] / host.duration if host.duration else 1.0
        a = host.start + snap_to_frame(int(round((e.start - host.start) * k)), seq.fps)
        b = host.start + snap_to_frame(int(round((e.end - host.start) * k)), seq.fps)
        ranges[e.uid] = (a, max(b, a + minlen))
        follow.append((t, e, host, k))
    if stretch:
        for t, e, host, _k in follow:
            a, b = ranges[e.uid]
            limit = ranges[host.uid][1]
            nxt = _next_start(t, e.uid, b, ranges)
            if nxt is not None:
                limit = min(limit, nxt)
            if limit > b:
                ranges[e.uid] = (a, limit)
    tracks = {c.uid: t for t, c in all_clips(seq)}
    for uid, (a, b) in ranges.items():                    # po zmianie nic nie nachodzi na siebie
        for o in tracks[uid].clips:
            if o.uid != uid:
                oa, ob = ranges.get(o.uid, (o.start, o.end))
                if oa < b and a < ob:
                    return False
    before = trans_pairs(seq)
    for _track, c in items:
        old_len = c.duration
        TM.apply_speed(c, sp, lens[c.uid])
        full = media_len(pool, c)
        if full is not None and c.src_out > full:       # zaokrąglenie nie może wyjść poza plik
            c.src_out = full
        KF.scale_kf(c, lens[c.uid] / old_len if old_len else 1.0)
    for _t, e, _host, k in follow:
        a, b = ranges[e.uid]
        KF.scale_kf(e, k)                                 # animacja na tym samym fragmencie nagrania
        e.start = a
        e.src_out = e.src_in + (b - a)
    fix_transitions(seq, before)
    return True


def stretch_to_next(seq: Sequence, uids) -> int:
    """„Rozciągnij do następnego”: elementy z zaznaczenia wydłużają się do początku następnego klipu na swojej
    ścieżce, najdalej do końca klipu obrazu pod spodem (bez klipu pod spodem – do następnego). Zwraca liczbę
    zmienionych."""
    stack = seq.visual_stack()
    n = 0
    before = trans_pairs(seq)
    for t, e in followers(seq, uids):
        below = stack[:stack.index(t)] if t in stack else []
        under = [c for tb in reversed(below) for c in tb.clips
                 if c.stream != "element" and c.start <= e.start < c.end]
        limit = under[0].end if under else None           # najwyższy klip obrazu pod elementem
        nxt = _next_start(t, e.uid, e.end)
        if nxt is not None:
            limit = nxt if limit is None else min(limit, nxt)
        if limit is not None and limit > e.end:
            e.src_out += limit - e.end
            n += 1
    if n:
        fix_transitions(seq, before)
    return n


def set_reverse(seq: Sequence, uids, on: bool) -> int:
    n = 0
    for _t, c in reversible(seq, uids):
        if on:
            c.props["reverse"] = True
        else:
            c.props.pop("reverse", None)
        n += 1
    return n


def set_audio_muted(seq: Sequence, uids, on: bool) -> int:
    """„Wycisz dźwięk klipu” – na połączonych klipach dźwięku."""
    n = 0
    for u in with_linked(seq, uids):
        _t, c = find_clip(seq, u)
        if c is not None and c.audio_track is not None:
            if on:
                c.props["muted"] = True
            else:
                c.props.pop("muted", None)
            n += 1
    return n


def freeze_frame(seq: Sequence, t: int, uids=None, pool: MediaPool | None = None,
                 hold: int | None = None) -> str | None:
    """Stopklatka: dzieli klip wideo w ``t`` i wstawia ``hold`` (domyślnie 2 s) tej samej klatki, odpychając
    resztę ścieżki i połączonego dźwięku (ripple; dźwięk w stopklatce – cisza). Zwraca uid stopklatki."""
    from studio_hd.video.transform import clip_opacity, clip_rect, clip_rot, crop_of
    t = snap_to_frame(t, seq.fps)
    hold = snap_to_frame(hold if hold is not None else s_to_ticks(TM.FREEZE_S), seq.fps)
    wanted = with_linked(seq, uids) if uids else None
    cand = [(tr_, c) for tr_, c in clips_at(seq, t)
            if c.stream == "video" and not tr_.locked and c.enabled and (wanted is None or c.uid in wanted)]
    if not cand or hold <= 0:
        return None
    order = {x.uid: i for i, x in enumerate(seq.tracks)}
    track, c = max(cand, key=lambda tc: order[tc[0].uid])          # najwyższa ścieżka wideo
    if TM.is_freeze(c):
        return None
    ref = pool.get(c.media) if pool is not None else None
    src = TM.src_time(c, t)
    fr = frame_ticks(Fraction(ref.info.fps_num, ref.info.fps_den or 1)) if (ref and ref.info.fps_num) else \
        frame_ticks(seq.fps)
    src0 = int(int(Fraction(src) / fr) * fr)
    src1 = src0 + max(1, int(round(fr)))
    props = {k: copy.deepcopy(v) for k, v in c.props.items()
             if k not in TM.TIME_KEYS and k not in P.ANIM_KEYS and k not in ("kf", "trans_in")}
    props.update(rect=clip_rect(seq, c, pool, t), rot=clip_rot(c, t), opacity=clip_opacity(c, t),
                 crop=crop_of(c, t), speed=0.0, hold=hold)
    linked_tracks = {track.uid}
    if c.link:
        linked_tracks |= {tr_.uid for tr_, o in all_clips(seq) if o.link == c.link}
    if t > c.start:
        split(seq, t, [c.uid])
    for tr_ in seq.tracks:
        if tr_.uid in linked_tracks:
            for o in tr_.clips:
                if o.start >= t:
                    o.start += hold
    f = Clip(new_uid(), c.media, t, src0, src1, "video", "", c.name, True, props)
    track.clips.append(f)
    fix_transitions(seq)
    return f.uid


# ---------------------------------------------------------------- zoom na fragment (Zoom-n-Pan)

ZOOM_IN_S, ZOOM_HOLD_S, ZOOM_OUT_S = 0.5, 2.0, 0.5


def add_zoom(seq: Sequence, uid: str, t: int, region: list[float], pool: MediaPool | None = None,
             times: tuple[float, float, float] = (ZOOM_IN_S, ZOOM_HOLD_S, ZOOM_OUT_S)) -> bool:
    """Zoom na fragment klipu wideo od chwili ``t``: klatki kadru pełny → ``region`` → trzymaj → powrót.

    ``region`` – [x, y, w, h] w ułamkach **widocznego** obrazu klipu w tej chwili. Krzywa ease in-out.
    Gdy klip kończy się wcześniej, czasy są proporcjonalnie skracane.
    """
    from studio_hd.video.transform import crop_of
    _tr, c = find_clip(seq, uid)
    if c is None or c.stream != "video":
        return False
    rel = snap_to_frame(t, seq.fps) - c.start
    total = c.duration
    a, h, b = (s_to_ticks(x) for x in times)
    room = total - rel - 1
    if room <= 3 * _min_len(seq):
        return False
    if a + h + b > room:
        k = room / (a + h + b)
        a, h, b = int(a * k), int(h * k), int(b * k)
    base = crop_of(c, c.start + rel)
    l, tp, r, bt = base
    vw, vh = 1 - l - r, 1 - tp - bt
    rx, ry, rw, rh = region
    zl, zt = l + rx * vw, tp + ry * vh
    zr, zb = 1 - (zl + rw * vw), 1 - (zt + rh * vh)
    zoom = [max(0.0, zl), max(0.0, zt), max(0.0, zr), max(0.0, zb)]
    tol = int(frame_ticks(seq.fps)) // 2
    if not KF.has_kf(c, "crop"):
        c.props["crop"] = base
    for tt, v in ((rel, base), (rel + a, zoom), (rel + a + h, zoom), (rel + a + h + b, base)):
        KF.set_kf(c, "crop", tt, v, KF.DEFAULT_EASE, tol)
    return True


# ---------------------------------------------------------------- dźwięk (etap 6)

def audio_clips(seq: Sequence, uids, linked: bool = True) -> list[Clip]:
    """Klipy dźwięku wśród ``uids`` (z połączonymi – np. dźwięk klipu wideo)."""
    group = with_linked(seq, uids, linked)
    return [c for _t, c in all_clips(seq) if c.uid in group and c.audio_track is not None]


def unlink(seq: Sequence, uids) -> int:
    """„Odłącz dźwięk od obrazu”: klipy przestają się razem zaznaczać i przesuwać."""
    n = 0
    for u in with_linked(seq, uids):
        _t, c = find_clip(seq, u)
        if c is not None and c.link:
            c.link = ""
            n += 1
    return n


def link(seq: Sequence, uids) -> str:
    """„Połącz obraz i dźwięk”: wspólny link dla zaznaczonych klipów (co najmniej dwóch)."""
    clips = [find_clip(seq, u)[1] for u in uids]
    clips = [c for c in clips if c is not None and c.stream != "element"]
    if len(clips) < 2:
        return ""
    key = new_uid()
    for c in clips:
        c.link = key
    return key


def set_fades(c: Clip, fade_in: int | None = None, fade_out: int | None = None) -> None:
    """Wejście / wyjście głośności (ticki); razem nie dłuższe niż klip, 0 usuwa."""
    for key, v in (("fade_in", fade_in), ("fade_out", fade_out)):
        if v is None:
            continue
        other = int(c.props.get("fade_out" if key == "fade_in" else "fade_in", 0) or 0)
        v = max(0, min(int(v), c.duration - other))
        if v:
            c.props[key] = v
        else:
            c.props.pop(key, None)


# ---------------------------------------------------------------- przejścia (etap 7)

def trans_pairs(seq: Sequence) -> dict[str, str]:
    """Ważne przejścia: uid klipu prawego → uid lewego sąsiada."""
    return {r.uid: lft.uid for t in seq.tracks if t.kind != "audio" for lft, r, _tr in TR.pairs(t)}


def fix_transitions(seq: Sequence, before: dict[str, str] | None = None,
                    renamed: dict[str, str] | None = None) -> int:
    """Usuwa przejścia bez sensu: brak przylegającego lewego klipu albo inny sąsiad niż przed operacją
    (``before`` z ``trans_pairs``; ``renamed`` – lewy klip podzielony, sąsiadem jest jego prawa część).
    Długość przycina do ``transitions.max_dur``. Zwraca liczbę usuniętych."""
    renamed = renamed or {}
    removed = 0
    for track in seq.tracks:
        ends: dict[int, Clip] = {}
        for c in track.clips:
            ends.setdefault(c.end, c)
        for c in track.clips:
            tr = c.props.get("trans_in")
            if tr is None:
                continue
            lft = ends.get(c.start)
            ok = track.kind != "audio" and TR.trans_of(c) is not None and lft is not None and lft is not c
            if ok and before is not None and c.uid in before:
                ok = renamed.get(before[c.uid], before[c.uid]) == lft.uid
            if not ok:
                c.props.pop("trans_in", None)
                removed += 1
                continue
            mx = TR.max_dur(lft, c)
            if int(tr["dur"]) > mx:
                if mx < 2:
                    c.props.pop("trans_in", None)
                    removed += 1
                else:
                    c.props["trans_in"] = dict(tr, dur=int(mx))
    return removed


def cuts(track: Track) -> list[tuple[Clip, Clip]]:
    """Cięcia ścieżki obrazu: pary (lewy, prawy) przylegających klipów."""
    if track.kind == "audio":
        return []
    starts = {c.start: c for c in track.clips}
    return sorted(((c, starts[c.end]) for c in track.clips if c.end in starts and starts[c.end] is not c),
                  key=lambda lr: lr[1].start)


def cut_near(seq: Sequence, t: int, tolerance: int, track_uid: str | None = None):
    """Najbliższe cięcie (ścieżka, lewy, prawy) w zasięgu ``tolerance`` od ``t`` (odblokowane ścieżki obrazu)."""
    best = None
    for track in seq.tracks:
        if track.kind == "audio" or track.locked or (track_uid and track.uid != track_uid):
            continue
        for lft, rgt in cuts(track):
            d = abs(rgt.start - t)
            if d <= tolerance and (best is None or d < best[0]):
                best = (d, track, lft, rgt)
    return best[1:] if best else None


def add_transition(seq: Sequence, track_uid: str, cut: int, kind: str = TR.DEFAULT_KIND, dur: int | None = None,
                   direction: str = "") -> str | None:
    """Przejście na cięciu ``cut`` ścieżki (zastępuje istniejące). Zwraca uid klipu prawego albo None."""
    track = next((t for t in seq.tracks if t.uid == track_uid), None)
    if track is None or track.locked or kind not in TR.KINDS:
        return None
    pair = next(((lft, r) for lft, r in cuts(track) if r.start == cut), None)
    if pair is None:
        return None
    lft, rgt = pair
    d = s_to_ticks(TR.DEFAULT_DUR_S) if dur is None else int(dur)
    d = min(snap_to_frame(d, seq.fps), TR.max_dur(lft, rgt))
    if d < 2 * _min_len(seq):
        return None
    tr = {"kind": kind, "dur": int(d)}
    if TR.KINDS[kind].dirs:
        tr["dir"] = direction if direction in TR.DIRS else TR.DEFAULT_DIR
    rgt.props["trans_in"] = tr
    return rgt.uid


def set_transition(seq: Sequence, right_uid: str, **fields) -> bool:
    """Zmiana rodzaju / długości (ticki, przycięte do dozwolonej) / kierunku istniejącego przejścia."""
    track, c = find_clip(seq, right_uid)
    if c is None or TR.trans_of(c) is None or track.locked:
        return False
    tr = dict(c.props["trans_in"])
    if fields.get("kind") in TR.KINDS:
        tr["kind"] = fields["kind"]
    if fields.get("dur") is not None:
        lft = TR.left_of(track, c)
        mx = TR.max_dur(lft, c) if lft is not None else int(tr["dur"])
        tr["dur"] = int(max(2 * _min_len(seq), min(snap_to_frame(int(fields["dur"]), seq.fps), mx)))
    if fields.get("dir") in TR.DIRS:
        tr["dir"] = fields["dir"]
    if TR.KINDS[tr["kind"]].dirs:
        tr.setdefault("dir", TR.DEFAULT_DIR)
    else:
        tr.pop("dir", None)
    c.props["trans_in"] = tr
    return True


def remove_transition(seq: Sequence, right_uid: str) -> bool:
    track, c = find_clip(seq, right_uid)
    if c is None or "trans_in" not in c.props or (track is not None and track.locked):
        return False
    c.props.pop("trans_in", None)
    return True


def default_transitions(seq: Sequence, uids, t: int, tolerance: int, kind: str = TR.DEFAULT_KIND,
                        dur: int | None = None) -> list[str]:
    """„Dodaj domyślne przejście”: na cięciach na początku i końcu zaznaczonych klipów obrazu, a bez zaznaczenia –
    na cięciu najbliższym głowicy. Zwraca uid klipów prawych."""
    done: list[str] = []
    sel = set(uids or ())
    targets: list[tuple[Track, int]] = []
    if sel:
        for track in seq.tracks:
            if track.kind == "audio" or track.locked:
                continue
            for lft, rgt in cuts(track):
                if lft.uid in sel or rgt.uid in sel:
                    targets.append((track, rgt.start))
    if not targets:
        hit = cut_near(seq, t, tolerance)
        if hit is not None:
            targets.append((hit[0], hit[2].start))
    for track, cut in targets:
        r = add_transition(seq, track.uid, cut, kind, dur)
        if r and r not in done:
            done.append(r)
    return done


# ---------------------------------------------------------------- efekty, kolor, rozmyte tło (etap 7)

def visual_clips(seq: Sequence, uids) -> list[Clip]:
    """Zaznaczone klipy obrazu (bez połączonych dźwięków) na odblokowanych ścieżkach."""
    sel = set(uids or ())
    return [c for t, c in all_clips(seq) if c.uid in sel and t.kind != "audio" and not t.locked
            and c.stream in ("video", "element")]


def add_effect(seq: Sequence, uids, kind: str) -> int:
    from studio_hd.video import vfx as VFX
    if kind not in VFX.FX:
        return 0
    n = 0
    for c in visual_clips(seq, uids):
        VFX.add_fx(c, kind)
        n += 1
    return n


def apply_color_preset(seq: Sequence, uids, name: str) -> int:
    from studio_hd.video import vfilters as VF
    n = 0
    for c in visual_clips(seq, uids):
        if c.stream == "video":
            VF.apply_preset(c, name)
            n += 1
    return n


BLUR_BG_AMOUNT = 40.0       # promień rozmycia tła (px sekwencji)
BLUR_BG_DIM = 30.0          # przyciemnienie tła (%)


def blur_background_props(seq: Sequence, c: Clip, pool: MediaPool | None) -> dict:
    """Ustawienia kopii klipu jako rozmytego tła: wypełnia kadr (cover), rozmyte i przyciemnione."""
    from studio_hd.video.transform import cover_crop, source_size
    props = {k: copy.deepcopy(v) for k, v in c.props.items() if k in TM.TIME_KEYS or k == "trans_in"}
    sw, sh = source_size(c, pool)
    props["crop"] = cover_crop(sw, sh, [0, 0, 1, 1], seq.width, seq.height)
    props["rect"] = [0.0, 0.0, float(seq.width), float(seq.height)]
    props["fx"] = [{"kind": "blur", "on": True, "amount": BLUR_BG_AMOUNT}]
    props["dim"] = BLUR_BG_DIM
    return props


def add_blur_background(seq: Sequence, uids, pool: MediaPool | None = None) -> list[str]:
    """Pod zaznaczonymi klipami wideo – ich kopia jako rozmyte tło (zamiast czarnych pasów) na ścieżce wideo
    poniżej (wolnej albo nowej „Tło”). Zwraca uid nowych klipów."""
    out = []
    for c in visual_clips(seq, uids):
        if c.stream != "video":
            continue
        track, _c = find_clip(seq, c.uid)
        vids = seq.tracks_of("video")
        below = vids[:vids.index(track)] if track in vids else vids
        dest = next((t for t in reversed(below) if not t.locked and not t.overlaps(c.start, c.end)), None)
        if dest is None:
            dest = Track(new_uid(), "video", "Tło")
            first = track if track.kind == "video" else vids[0]
            seq.tracks.insert(seq.tracks.index(first), dest)
        bg = Clip(new_uid(), c.media, c.start, c.src_in, c.src_out, "video", "", (c.name or "") + " – tło", True,
                  blur_background_props(seq, c, pool))
        dest.clips.append(bg)
        out.append(bg.uid)
    fix_transitions(seq)
    return out


# ---------------------------------------------------------------- nagrywanie głosu (etap 28)

VOICE_TRACK = "Głos"
REC_MODES = ("new", "replace")


def voice_tracks(seq: Sequence) -> list[Track]:
    """Ścieżki z głosem (ikona mikrofonu), od góry."""
    return [t for t in seq.audio_stack() if t.voice]


def _voice_name(seq: Sequence) -> str:
    used = {t.name for t in seq.tracks}
    name, n = VOICE_TRACK, 2
    while name in used:
        name, n = f"{VOICE_TRACK} {n}", n + 1
    return name


def _new_voice_track(seq: Sequence) -> Track:
    """Nowa ścieżka „Głos N” pod ostatnią ścieżką głosu (bez ścieżek głosu: pusta ścieżka dźwięku z nazwą
    automatyczną zostaje przejęta, inaczej nowa na dole)."""
    voices = voice_tracks(seq)
    if voices:
        t = seq.add_track("audio", _voice_name(seq), index=seq.tracks.index(voices[-1]) + 1)
    else:
        spare = next((t for t in reversed(seq.audio_stack())
                      if not t.clips and not t.locked and not t.music and is_auto_name(t.name)), None)
        if spare is not None:
            spare.name = _voice_name(seq)
            spare.voice = True
            return spare
        t = seq.add_track("audio", _voice_name(seq))
    t.voice = True
    return t


def settle_voice(seq: Sequence, clips: list[Clip], mics, before: set[str]) -> None:
    """Po wstawieniu nagrania z mikrofonem i przeniesieniu klipu na upuszczoną ścieżkę (``_prefer_track``):
    ścieżka, na którą trafił klip mikrofonu i która ma tylko klipy tego wstawienia, zostaje ścieżką z głosem;
    ścieżka oznaczona przy wstawianiu, a teraz pusta, wraca do zwykłej. ``mics`` – numery ścieżek audio pliku
    z mikrofonem, ``before`` – uid ścieżek z głosem sprzed wstawienia."""
    mics = set(mics)
    mine = {c.uid for c in clips}
    for c in clips:
        if c.audio_track not in mics or c.nested:
            continue
        t, _c = find_clip(seq, c.uid)
        if t is not None and not t.voice and all(x.uid in mine for x in t.clips):
            t.voice, t.music = True, False
    for t in seq.tracks_of("audio"):
        if t.voice and t.uid not in before and not t.clips:
            t.voice = False


def voice_track(seq: Sequence, start: int, end: int, mode: str = "new") -> Track:
    """Ścieżka na nagranie głosu w [start, end).

    ``"new"`` (duble nie niszczą poprzednich) – pierwsza odblokowana ścieżka głosu wolna w tym zakresie, inaczej nowa
    „Głos N” pod ostatnią ścieżką głosu. ``"replace"`` – pierwsza odblokowana ścieżka głosu; klipy w zakresie
    przycięte / podzielone (bez rozsuwania, bez ruszania połączonych klipów obrazu)."""
    voices = [t for t in voice_tracks(seq) if not t.locked]
    if mode == "replace" and voices:
        t = voices[0]
        for x in (start, end):
            hit = [c.uid for c in t.clips if c.start < x < c.end]
            if hit:
                split(seq, x, hit, linked=False)
        inside = [c.uid for c in t.clips if c.start >= start and c.end <= end]
        if inside:
            delete(seq, inside, ripple=False, linked=False)
        return t
    for t in voices:
        if not t.overlaps(start, end):
            return t
    return _new_voice_track(seq)


def take_span(seq: Sequence, ref, start: int) -> tuple[int, int] | None:
    """Zakres osi ``(początek, koniec)``, który zajmie klip nagrania z ``place_take`` (wyrównany do klatek) – ten sam
    zakres czyści tryb „Nadpisz fragment” w ``voice_track``. None – nagranie w całości przed zerem."""
    full = s_to_ticks(ref.info.duration)
    at = snap_to_frame(max(0, start), seq.fps)
    if at < start:                                   # wyrównanie w dół – klip zaczynałby się przed głosem
        at = snap_to_frame(at + int(round(frame_ticks(seq.fps))), seq.fps)
    src_in = max(0, at - start)
    if src_in >= full:
        return None
    dur = snap_to_frame(full - src_in, seq.fps)
    return (at, at + dur) if dur > 0 else None


def place_take(seq: Sequence, ref, start: int, track: Track, name: str = "") -> Clip | None:
    """Klip nagrania (plik ``ref`` od początku) od chwili osi ``start`` (ticki, niewyrównane) na ``track``.

    Początek wyrównany do klatki, a ``src_in`` przesunięty o resztę – głos zostaje dokładnie tam, gdzie padł (nie
    „pływa” o pół klatki). Początek przed 0 – obcięty. Bez ``link`` (nagranie nie jest połączone z obrazem)."""
    span = take_span(seq, ref, start)
    if span is None:
        return None
    at, end = span
    src_in = max(0, at - start)
    dur = end - at
    pos = ref.info.audio[0].position if ref.info.audio else 0
    c = Clip(new_uid(), ref.uid, at, src_in, src_in + dur, f"audio:{pos}", "", name or ref.display_name)
    track.clips.append(c)
    return c
