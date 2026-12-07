"""Sekwencje zagnieżdżone (etap 9): klip, którego źródłem jest inna sekwencja projektu.

Model: klip obrazu ``stream="sequence"`` i (połączony) klip dźwięku ``stream="seqaudio"`` z ``media`` = uid
sekwencji; ``src_in`` / ``src_out`` to czas tej sekwencji. Kompozytor renderuje ją do bufora z przezroczystym
tłem, mikser miksuje rekurencyjnie (``video/compositor.py``).

- ``nest`` – „Zagnieźdź zaznaczone” (jak „Group” w Camtasii): zaznaczone klipy przenoszą się do nowej sekwencji,
  a na osi zostaje jeden klip sekwencji (obraz na najniższej zaznaczonej ścieżce obrazu, dźwięk na pierwszej
  zaznaczonej ścieżce audio). Obraz i dźwięk się nie zmieniają.
- ``unnest`` – „Rozbij”: odwrotnie (fragment sekwencji kopiowany na oś, ścieżki nad / pod klipem).
- ``can_nest`` – bez cykli (A w B w A); ``users`` – kto używa sekwencji (blokada usuwania).
"""
from __future__ import annotations

import copy

from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video import timemap as TM
from studio_hd.video.timeline import (MAX_NEST_DEPTH, SEQ_AUDIO, SEQ_VIDEO, Clip, MediaPool, Sequence, Track,
                                      frame_ticks, new_uid, snap_to_frame)


class NestError(Exception):
    """Operacja niemożliwa – komunikat dla użytkownika (po polsku, UI tłumaczy)."""


# ---------------------------------------------------------------- zależności

def closure(seq: Sequence, pool: MediaPool | None) -> set[str]:
    """Wszystkie sekwencje używane (pośrednio też) przez ``seq``."""
    out: set[str] = set()
    todo = [(seq, 0)]
    while todo:
        s, depth = todo.pop()
        if depth > MAX_NEST_DEPTH:
            continue
        for uid in s.nested_uids():
            if uid in out:
                continue
            out.add(uid)
            sub = pool.find_sequence(uid) if pool is not None else None
            if sub is not None:
                todo.append((sub, depth + 1))
    return out


def can_nest(parent: Sequence, child: Sequence, pool: MediaPool | None) -> bool:
    """Czy ``child`` można wstawić do ``parent`` (bez cyklu i w limicie głębokości)."""
    if child.uid == parent.uid or parent.uid in closure(child, pool):
        return False
    return depth(child, pool) < MAX_NEST_DEPTH


def depth(seq: Sequence, pool: MediaPool | None, _seen: frozenset = frozenset()) -> int:
    """Głębokość zagnieżdżenia (0 – bez sekwencji w środku)."""
    if seq.uid in _seen or len(_seen) > MAX_NEST_DEPTH:
        return MAX_NEST_DEPTH
    best = 0
    for uid in seq.nested_uids():
        sub = pool.find_sequence(uid) if pool is not None else None
        if sub is not None:
            best = max(best, 1 + depth(sub, pool, _seen | {seq.uid}))
    return best


def users(sequences: list[Sequence], uid: str) -> list[Sequence]:
    """Sekwencje, które mają ``uid`` jako klip."""
    return [s for s in sequences if s.uid != uid and uid in s.nested_uids()]


def nested_clips(seq: Sequence, uids) -> list[tuple[Track, Clip]]:
    """Klipy sekwencji zagnieżdżonych wśród ``uids`` (z połączonymi)."""
    group = edit.with_linked(seq, uids)
    return [(t, c) for t, c in edit.all_clips(seq) if c.uid in group and c.nested]


# ---------------------------------------------------------------- zagnieżdżanie

def _visual_order(seq: Sequence) -> list[Track]:
    return seq.visual_stack()


def nest(parent: Sequence, uids, pool: MediaPool | None = None, name: str = "Zagnieżdżona") -> tuple[Sequence, list[Clip]]:
    """Przenosi zaznaczone klipy (z połączonymi) do nowej sekwencji i wstawia ją w ich miejsce.

    Zwraca (nowa sekwencja – wywołujący dopisuje ją do projektu, klipy sekwencji na osi). ``NestError`` – gdy się nie
    da (zablokowana ścieżka, inne klipy w zakresie na ścieżce docelowej)."""
    targets = edit.with_linked(parent, uids)
    picked = [(t, c) for t, c in edit.all_clips(parent) if c.uid in targets]
    if not picked:
        raise NestError("Zaznacz klipy do zagnieżdżenia.")
    if any(t.locked for t, _c in picked):
        raise NestError("Zaznaczone klipy leżą na zablokowanej ścieżce.")
    t0 = snap_to_frame(min(c.start for _t, c in picked), parent.fps)
    t1 = snap_to_frame(max(c.end for _t, c in picked), parent.fps)
    if t1 <= t0:
        raise NestError("Zaznacz klipy do zagnieżdżenia.")
    used = {t.uid for t, _c in picked}
    vis_tracks = [t for t in _visual_order(parent) if t.uid in used]
    aud_tracks = [t for t in parent.tracks_of("audio") if t.uid in used]
    # ścieżka docelowa obrazu: najniższa zaznaczona (widoczna), na której po przeniesieniu jest miejsce
    host_v = next((t for t in sorted(vis_tracks, key=lambda x: x.hidden)
                   if not t.overlaps(t0, t1, ignore=targets)), None)
    host_a = next((t for t in aud_tracks if not t.overlaps(t0, t1, ignore=targets)), None)
    if vis_tracks and host_v is None or aud_tracks and host_a is None:
        raise NestError("W zakresie zaznaczenia na ścieżce leżą inne klipy – zaznacz je też albo przesuń.")
    sub = Sequence(new_uid(), name, parent.width, parent.height, parent.fps_num, parent.fps_den, parent.sample_rate)
    sub.script_styles = copy.deepcopy(parent.script_styles)     # napisy scenariusza zachowują style (etap 24)
    host_vol = host_a.volume if host_a is not None else 1.0
    for t in parent.tracks:
        if t.uid not in used:
            continue
        nt = Track(new_uid(), t.kind, t.name, [], t.muted, False, t.hidden, t.voice, t.music, False,
                   t.volume / host_vol if t.kind == "audio" and host_vol > 0 else
                   (t.volume if t.kind == "audio" else 1.0))
        for c in t.clips:
            if c.uid in targets:
                k = Clip.from_dict(c.to_dict())
                k.uid = new_uid()
                k.start -= t0
                nt.clips.append(k)
        sub.tracks.append(nt)
    if not sub.tracks_of("video") and not sub.tracks_of("overlay"):
        sub.tracks.insert(0, Track(new_uid(), "video", "Wideo 1"))
    if not sub.tracks_of("audio"):
        sub.tracks.append(Track(new_uid(), "audio", "Audio 1"))
    sub.tracks.sort(key=lambda x: x.kind == "audio")      # obraz w kolejności stosu (etap 14), potem dźwięk
    edit.fix_transitions(sub)
    before = edit.trans_pairs(parent)
    for t in parent.tracks:
        t.clips = [c for c in t.clips if c.uid not in targets]
    link = new_uid() if host_v is not None and host_a is not None else ""
    out: list[Clip] = []
    if host_v is not None:
        c = Clip(new_uid(), sub.uid, t0, 0, t1 - t0, SEQ_VIDEO, link, name)
        host_v.clips.append(c)
        out.append(c)
    if host_a is not None:
        c = Clip(new_uid(), sub.uid, t0, 0, t1 - t0, SEQ_AUDIO, link, name)
        host_a.clips.append(c)
        out.append(c)
    edit.fix_transitions(parent, before)
    return sub, out


# ---------------------------------------------------------------- rozbijanie

def _place(parent: Sequence, host: Track, sub_tracks: list[Track], at: int, span: tuple[int, int],
           order: list[Track]) -> list[str]:
    """Klipy ścieżek ``sub_tracks`` na ścieżkę ``host`` i kolejne nad nią (``order`` – kolejność rysowania /
    ścieżek audio); zajęta albo brak – nowa ścieżka wstawiona tuż za poprzednią."""
    created: list[str] = []
    cur = host
    first = True
    for st in sub_tracks:
        if not st.clips:
            continue
        if first:
            dest = host
            first = False
        else:
            nxt = None
            if cur in order:
                i = order.index(cur)
                if i + 1 < len(order):
                    cand = order[i + 1]
                    if not cand.locked and (cand.kind == "audio") == (cur.kind == "audio") and not cand.overlaps(at + span[0], at + span[1]):
                        nxt = cand
            if nxt is None:
                label = {"video": "Wideo", "overlay": "Nakładki", "audio": "Audio"}[cur.kind]
                nxt = Track(new_uid(), cur.kind, f"{label} {len(parent.tracks_of(cur.kind)) + 1}",
                            volume=st.volume * host.volume if cur.kind == "audio" else 1.0,
                            muted=st.muted if cur.kind == "audio" else False, voice=st.voice, music=st.music,
                            hidden=st.hidden if cur.kind != "audio" else False)
                parent.tracks.insert(parent.tracks.index(cur) + 1, nxt)
                order.insert(order.index(cur) + 1 if cur in order else len(order), nxt)
            dest = nxt
        if dest is host and dest.kind == "audio" and st.volume != 1.0:
            for c in st.clips:                       # głośność ścieżki zagnieżdżonej przechodzi na klipy
                c.props["volume"] = float(c.props.get("volume", 1.0)) * st.volume
        for c in st.clips:
            c.start += at
            dest.clips.append(c)
            created.append(c.uid)
        cur = dest
    return created


def _retime_part(part: Sequence, sp: float, pool: MediaPool | None) -> bool:
    """Klipy fragmentu odtwarzane ``sp`` razy szybciej: położenia i długości / ``sp``, klipy z pliku i sekwencji –
    prędkość × ``sp``, stopklatki krótsze, elementy jadą za czasem (klatki kluczowe też). Zwraca True, gdy prędkość
    któregoś klipu trzeba było przyciąć do zakresu 0,1–10× (obraz nie będzie identyczny)."""
    minlen = max(1, int(round(frame_ticks(part.fps))))
    clipped = False
    for t in part.tracks:
        for c in t.clips:
            old_len = c.duration
            a = snap_to_frame(int(round(c.start / sp)), part.fps)
            b = snap_to_frame(int(round(c.end / sp)), part.fps)
            n = max(minlen, b - a)
            c.start = a
            if c.stream == "element":
                c.src_out = c.src_in + n
            elif TM.is_freeze(c):
                c.props["hold"] = n
            else:
                want = TM.speed(c) * sp
                new_sp = max(TM.MIN_SPEED, min(TM.MAX_SPEED, want))
                clipped = clipped or abs(new_sp - want) > 1e-6
                TM.apply_speed(c, new_sp, n)
                full = edit.media_len(pool, c)
                if full is not None and c.src_out > full:
                    c.src_out = full
            KF.scale_kf(c, n / old_len if old_len else 1.0)
    edit.fix_transitions(part)
    return clipped


def unnest(parent: Sequence, uid: str, pool: MediaPool | None) -> tuple[list[str], bool]:
    """„Rozbij”: klip sekwencji (z połączonym) zastępują kopie jej klipów z użytego fragmentu.

    Zwraca (uid nowych klipów, czy pominięto ustawienia klipu sekwencji – położenie, efekty, głośność…)."""
    from studio_hd.video.subseq import extract_range
    group = nested_clips(parent, [uid])
    if not group:
        raise NestError("Zaznacz klip sekwencji zagnieżdżonej.")
    if any(t.locked for t, _c in group):
        raise NestError("Klip leży na zablokowanej ścieżce.")
    ref = group[0][1]
    sub = pool.find_sequence(ref.media) if pool is not None else None
    if sub is None:
        raise NestError("Nie znaleziono sekwencji zagnieżdżonej.")
    lossy = any(k not in TM.TIME_KEYS for _t, c in group for k in c.props)
    part = extract_range(sub, ref.src_in, ref.src_out, sub.name)
    if sub.script_styles:                      # style napisów scenariusza idą razem z napisami (etap 24)
        from studio_hd.video.script import merge_styles
        merge_styles(parent, sub.script_styles)
    span = (0, ref.src_out - ref.src_in)
    sp = TM.speed(ref)
    if sp != 1.0:                              # etap 35: przyspieszony klocek – kopie z tą samą prędkością
        span = (0, ref.duration)
        lossy = _retime_part(part, sp, pool) or lossy
    before = edit.trans_pairs(parent)
    gone = {c.uid for _t, c in group}
    hosts = {}
    for t, c in group:
        hosts.setdefault(c.stream, (t, c))
    for t in parent.tracks:
        t.clips = [c for c in t.clips if c.uid not in gone]
    created: list[str] = []
    if SEQ_VIDEO in hosts:
        host, c = hosts[SEQ_VIDEO]
        created += _place(parent, host, part.visual_stack(), c.start, span,
                          _visual_order(parent))
    if SEQ_AUDIO in hosts:
        host, c = hosts[SEQ_AUDIO]
        created += _place(parent, host, part.tracks_of("audio"), c.start, span, parent.audio_stack())
    edit.fix_transitions(parent, before)
    return created, lossy
