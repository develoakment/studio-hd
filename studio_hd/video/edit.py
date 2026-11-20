"""Operacje montażowe na sekwencji (bez Qt – testowalne i używane przez oś czasu).

Zasady jak w Filmorze/Camtasii:
- klipy z tego samego wstawienia (obraz + ścieżki dźwięku) mają wspólny ``link`` i edytują się razem
  (chyba że wywołanie poda ``linked=False`` – w UI: Alt);
- klipy na jednej ścieżce nie nachodzą na siebie: przesunięcie/przycięcie, które by to spowodowało, jest
  ograniczane do najbliższej dozwolonej pozycji albo odrzucane;
- czasy są wyrównywane do klatek sekwencji.
"""
from __future__ import annotations

import copy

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
    ref = pool.get(c.media) if pool is not None else None
    return s_to_ticks(ref.info.duration) if ref is not None else None


def _min_len(seq: Sequence) -> int:
    return int(round(frame_ticks(seq.fps)))


# ---------------------------------------------------------------- cięcie

def split(seq: Sequence, t: int, uids=None) -> list[str]:
    """Tnie klipy w czasie ``t`` (zaznaczone + połączone albo – gdy brak zaznaczenia – wszystkie pod głowicą
    na odblokowanych ścieżkach). Zwraca uid nowych (prawych) części."""
    t = snap_to_frame(t, seq.fps)
    targets = with_linked(seq, uids) if uids else None
    new_links: dict[str, str] = {}
    created: list[str] = []
    for track in seq.tracks:
        if track.locked:
            continue
        for c in list(track.clips):
            if targets is not None and c.uid not in targets:
                continue
            if not (c.start < t < c.end):
                continue
            off = t - c.start
            right = Clip(new_uid(), c.media, t, c.src_in + off, c.src_out, c.stream,
                         new_links.setdefault(c.link, new_uid()) if c.link else "", c.name, c.enabled,
                         copy.deepcopy(c.props))
            c.src_out = c.src_in + off
            track.clips.append(right)
            created.append(right.uid)
    return created


# ---------------------------------------------------------------- usuwanie

def delete(seq: Sequence, uids, ripple: bool = False, linked: bool = True) -> int:
    """Usuwa klipy. ``ripple`` – kolejne klipy na tych ścieżkach przesuwają się w lewo i zamykają lukę."""
    targets = with_linked(seq, uids, linked)
    removed = 0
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
    for c in clips:
        if c.start >= nxt.start:
            c.start -= gap
    return gap


# ---------------------------------------------------------------- przesuwanie

def _tracks_of_kind(seq: Sequence, kind: str) -> list[Track]:
    kinds = ("video", "overlay") if kind in ("video", "overlay") else ("audio",)
    return [t for t in seq.tracks if t.kind in kinds]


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


def move(seq: Sequence, uids, dt: int, dtrack: int = 0, linked: bool = True, dtrack_kind: str | None = None) -> bool:
    """Przesuwa klipy o ``dt`` ticków i ``dtrack`` ścieżek (w obrębie ścieżek tego samego rodzaju).

    ``dtrack`` dotyczy klipów z ``uids`` na ścieżkach rodzaju ``dtrack_kind`` (domyślnie: obrazu);
    pozostałe (np. połączony dźwięk) zmieniają tylko czas.
    Zwraca False (bez zmian), gdy nowe położenie koliduje z innymi klipami.
    """
    targets = with_linked(seq, uids, linked)
    if not targets:
        return False
    starts = [find_clip(seq, u)[1].start for u in targets]
    dt = max(dt, -min(starts))
    dt = snap_to_frame(dt, seq.fps) if dt >= 0 else -snap_to_frame(-dt, seq.fps)
    placements: dict[str, tuple[Track, int]] = {}
    for uid in targets:
        track, c = find_clip(seq, uid)
        dest = track
        kind_ok = track.kind == dtrack_kind if dtrack_kind else track.kind != "audio"
        if dtrack and kind_ok and uid in set(uids):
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
    for uid, (dest, start) in placements.items():
        track, c = find_clip(seq, uid)
        c.start = start
        if dest is not track:
            track.clips.remove(c)
            dest.clips.append(c)
    return True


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
            if k.stream != "element":           # element (tekst, obraz) nie ma końca materiału – wydłuża się dowolnie
                delta = max(delta, -k.src_in)
            if not ripple:
                prev_end = max((o.end for o in t2.clips if o.uid != k.uid and o.end <= k.start), default=0)
                delta = max(delta, prev_end - k.start)
        if delta == 0:
            return False
        for u in group:
            t2, k = find_clip(seq, u)
            k.src_in += delta
            if ripple:
                _shift_after(t2, k, -delta)
            else:
                k.start += delta
        return True
    if edge == "end":
        delta = new_time - c.end                # >0 wydłuża
        for u in group:
            t2, k = find_clip(seq, u)
            delta = max(delta, minlen - k.duration)
            full = media_len(pool, k)
            if full is not None:
                delta = min(delta, full - k.src_out)
            if not ripple:
                next_start = min((o.start for o in t2.clips if o.uid != k.uid and o.start >= k.end), default=None)
                if next_start is not None:
                    delta = min(delta, next_start - k.end)
        if delta == 0:
            return False
        for u in group:
            t2, k = find_clip(seq, u)
            old_end = k.end
            k.src_out += delta
            if ripple:
                for o in t2.clips:
                    if o.uid != k.uid and o.start >= old_end:
                        o.start += delta
        return True
    raise ValueError(edge)


def _shift_after(track: Track, clip: Clip, delta: int) -> None:
    """Ripple przy przycinaniu początku: klip zostaje, jego koniec i następne klipy przesuwają się o ``delta``."""
    old_end = clip.end - delta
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
    return sorted(pts)


def snap(value: int, targets: list[int], tolerance: int) -> tuple[int, int | None]:
    """Najbliższy punkt przyciągania w zasięgu ``tolerance`` → (wartość, punkt albo None)."""
    best, hit = value, None
    for p in targets:
        if abs(p - value) <= tolerance and (hit is None or abs(p - value) < abs(hit - value)):
            best, hit = p, p
    return best, hit


# ---------------------------------------------------------------- znaczniki

def add_marker(seq: Sequence, t: int, name: str = "", color: str | None = None) -> dict:
    t = snap_to_frame(max(0, t), seq.fps)
    m = {"uid": new_uid(), "time": t, "name": name or f"Znacznik {len(seq.markers) + 1}",
         "color": color or MARKER_COLORS[0], "note": ""}
    seq.markers.append(m)
    seq.markers.sort(key=lambda x: x["time"])
    return m


def remove_marker(seq: Sequence, uid: str) -> None:
    seq.markers[:] = [m for m in seq.markers if m["uid"] != uid]


def update_marker(seq: Sequence, uid: str, **fields) -> None:
    for m in seq.markers:
        if m["uid"] == uid:
            m.update({k: v for k, v in fields.items() if k in ("time", "name", "color", "note")})
    seq.markers.sort(key=lambda x: x["time"])


# ---------------------------------------------------------------- ścieżki

def remove_track(seq: Sequence, track_uid: str) -> bool:
    """Usuwa pustą ścieżkę (ostatnia ścieżka wideo i ostatnia audio zostają; nakładki można usunąć wszystkie)."""
    t = next((x for x in seq.tracks if x.uid == track_uid), None)
    if t is None or t.clips:
        return False
    if t.kind != "overlay" and len([x for x in seq.tracks if x.kind == t.kind]) <= 1:
        return False
    seq.tracks.remove(t)
    return True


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
