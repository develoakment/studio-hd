"""Schowek klipów Trybu Wideo (etap 20): kopiuj / wytnij / wklej / duplikuj / wklej atrybuty – bez Qt.

Dane schowka to zwykły słownik JSON (``copy_clips``), w schowku systemowym pod typem ``MIME`` – działa między
sekwencjami, projektami i oknami programu. Klipy niosą wszystko z ``props`` (efekty, kolor, animacje, klatki
kluczowe, prędkość), a słownik – opisy użytych mediów (``MediaRef.to_dict``), dzięki czemu wklejenie do innego
projektu dopisuje pliki do jego puli (po sygnaturze – bez duplikatów).

Układ: każdy klip pamięta grupę ścieżek (obraz / dźwięk) i ``row`` – numer piętra w grupie liczony od najniższego
(obraz) / najwyższego (dźwięk) kopiowanego piętra. Wklejenie kładzie piętro 0 na ścieżce docelowej, kolejne nad nią
(dźwięk – pod nią); gdy miejsce jest zajęte – na nowe ścieżki tuż nad (dźwięk: pod) ścieżką docelową.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from studio_hd.video import edit
from studio_hd.video import nesting
from studio_hd.video import timemap as TM
from studio_hd.video.timeline import (Clip, MediaPool, MediaRef, Sequence, Track, frame_ticks, jcopy, new_uid,
                                      snap_to_frame)
from studio_hd.video.transform import VISUAL_KEYS

MIME = "application/x-studiohd-clips"
VERSION = 1

# grupy „Wklej atrybuty” (Ctrl+Alt+V): klucz → (etykieta, klucze props, klucze / przedrostki klatek kluczowych)
ATTR_GROUPS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "transform": ("Położenie, skala i kadr", VISUAL_KEYS, ("rect", "rot", "opacity", "crop")),
    "effects": ("Efekty klipu", ("fx",), ("fx.",)),
    "color": ("Kolor klipu", ("color", "dim"), ("dim",)),
    "anim": ("Animacje klipu", ("anim_in", "anim_out", "anim_loop"), ()),
    "speed": ("Prędkość i odwrócenie", TM.TIME_KEYS, ()),
    "audio": ("Dźwięk klipu", ("volume", "muted", "pan", "fade_in", "fade_out", "denoise", "gain_norm"), ("volume",)),
}
VISUAL_ATTRS = ("transform", "effects", "color", "anim")


def _group(track: Track) -> str:
    return "audio" if track.kind == "audio" else "visual"


def _stack(seq: Sequence, group: str) -> list[Track]:
    return seq.audio_stack() if group == "audio" else seq.visual_stack()


def is_clip_data(data) -> bool:
    return isinstance(data, dict) and data.get("app") == "Studio-HD" and isinstance(data.get("clips"), list) \
        and int(data.get("version", 0) or 0) <= VERSION


# ---------------------------------------------------------------- kopiowanie

def copy_clips(seq: Sequence, uids, pool: MediaPool | None = None, linked: bool = True, anchor: str | None = None,
               markers: bool = True, source: dict | None = None) -> dict | None:
    """Zaznaczone klipy (+ połączone) jako dane schowka; brak klipów – None.

    Przejście (``trans_in``) zostaje tylko, gdy lewy klip cięcia też jest kopiowany. ``markers`` – znaczniki
    i highlighty leżące w całości w kopiowanym fragmencie, gdy kopia obejmuje materiał głównej ścieżki
    (``edit.main_track``) – znacznik należy do materiału, nie do napisu nad nim."""
    targets = edit.with_linked(seq, uids, linked)
    found = [(t, c) for t, c in edit.all_clips(seq) if c.uid in targets]
    if not found:
        return None
    pairs = edit.trans_pairs(seq)
    rows: dict[str, int] = {}
    for g in ("visual", "audio"):
        idx = [_stack(seq, g).index(t) for t, _c in found if _group(t) == g]
        if idx:
            rows[g] = min(idx)
    t0 = min(c.start for _t, c in found)
    t1 = max(c.end for _t, c in found)
    order = sorted(found, key=lambda tc: (_group(tc[0]) == "audio", _stack(seq, _group(tc[0])).index(tc[0]),
                                          tc[1].start))
    items, media, nested = [], {}, {}
    anchor_i = None
    for t, c in order:
        d = c.to_dict()
        tr_ = d["props"].get("trans_in")
        if tr_ is not None and pairs.get(c.uid) not in targets:
            d["props"].pop("trans_in", None)
        g = _group(t)
        if c.uid == anchor:
            anchor_i = len(items)
        items.append({"group": g, "row": _stack(seq, g).index(t) - rows[g], "track": t.uid, "clip": d})
        if c.nested:
            sub = pool.find_sequence(c.media) if pool is not None else None
            nested[c.media] = sub.name if sub is not None else c.name
        elif c.media and pool is not None and pool.get(c.media) is not None:
            media[c.media] = pool.get(c.media).to_dict()
    mk = []
    main = edit.main_track(seq)
    if markers and main is not None and any(t is main for t, _c in found):
        for m in seq.markers:
            a, b = edit.marker_span(m)
            if t0 <= a and b <= t1 and (a < t1 or edit.is_range(m)):
                mk.append(dict(m))
    return {"app": "Studio-HD", "version": VERSION, "fps": [seq.fps_num, seq.fps_den], "t0": t0, "t1": t1,
            "source": dict(source or {}, seq=seq.uid), "anchor": anchor_i, "clips": items,
            "media": list(media.values()), "sequences": [{"uid": k, "name": v} for k, v in nested.items()],
            "markers": mk, "script_styles": _script_styles(seq, [c for _t, c in found])}


def _script_styles(seq: Sequence, clips) -> list[dict]:
    from studio_hd.video.script import used_styles
    return used_styles(seq, clips)


def copied_marker_uids(data: dict) -> set[str]:
    return {m["uid"] for m in (data or {}).get("markers", []) if m.get("uid")}


# ---------------------------------------------------------------- wklejanie

@dataclass
class Pasted:
    uids: list[str] = field(default_factory=list)       # nowe klipy
    end: int = 0                                        # koniec wklejonego fragmentu (nowe miejsce głowicy)
    skipped: list[str] = field(default_factory=list)    # nazwy pominiętych klipów (sekwencja: cykl / brak)
    missing: list[str] = field(default_factory=list)    # pominięte – brak medium w schowku
    new_tracks: int = 0
    markers: int = 0
    new_media: list[MediaRef] = field(default_factory=list)
    src_uids: list[str] = field(default_factory=list)   # uid klipów źródła, które wklejono (przenoszenie, etap 26)
    start: int = 0                                      # chwila wklejenia (wyrównana do klatki)


def merge_media(pool: MediaPool, refs: list[dict]) -> tuple[dict[str, str], list[MediaRef]]:
    """Media ze schowka w puli projektu: uid ze schowka → uid w puli (ten sam plik po sygnaturze nie jest
    dodawany drugi raz). Zwraca też nowe pozycje puli."""
    mapping: dict[str, str] = {}
    added: list[MediaRef] = []
    for d in refs or []:
        uid, sig = d.get("uid", ""), d.get("signature", "")
        ex = pool.get(uid)
        if ex is not None and (not sig or ex.signature == sig):
            mapping[uid] = ex.uid
            continue
        ex = pool.by_signature(sig) if sig else None
        if ex is not None:
            if ex.missing and d.get("path"):
                ref = MediaRef.from_dict(d)
                if not ref.missing:
                    ex.path = ref.path
            mapping[uid] = ex.uid
            continue
        try:
            ref = MediaRef.from_dict(d)
        except (KeyError, TypeError, ValueError):
            continue
        if not ref.uid or ref.uid in pool.refs:
            ref.uid = new_uid()
        pool.refs[ref.uid] = ref
        mapping[uid] = ref.uid
        added.append(ref)
    return mapping, added


def _refit(c: Clip, fps: Fraction) -> None:
    """Inne fps sekwencji: długość na osi wyrównana do klatki docelowej."""
    one = int(round(frame_ticks(fps)))
    if c.stream == "element" or not TM.is_retimed(c):
        span = max(one, snap_to_frame(c.src_out - c.src_in, fps))
        if TM.is_reversed(c):
            c.src_in = c.src_out - span
        else:
            c.src_out = c.src_in + span
        return
    for key in ("len", "hold"):
        if c.props.get(key):
            c.props[key] = max(one, snap_to_frame(int(c.props[key]), fps))


def _base_index(seq: Sequence, group: str, target: str | None, entries: list[dict]) -> int | None:
    """Piętro (indeks w stosie grupy) dla ``row`` 0: ścieżka docelowa tej grupy, inaczej ścieżka, z której
    skopiowano; ścieżka zablokowana – następna odblokowana (obraz w górę, dźwięk w dół). None – brak ścieżek."""
    stack = _stack(seq, group)
    if not stack:
        return None
    uid_to_i = {t.uid: i for i, t in enumerate(stack)}
    base = uid_to_i.get(target) if target else None
    if base is None:
        first = [e for e in entries if e["row"] == 0]
        base = next((uid_to_i[e["track"]] for e in first if e.get("track") in uid_to_i), None)
    if base is None:
        base = 0
    while base < len(stack) and stack[base].locked:
        base += 1
    return base


def _fits(stack: list[Track], base: int, placed: list[tuple[int, Clip]]) -> bool:
    for row, c in placed:
        i = base + row
        if i >= len(stack):
            continue                                    # ścieżki jeszcze nie ma – powstanie pusta
        t = stack[i]
        if t.locked or t.overlaps(c.start, c.end):
            return False
    return True


def _rows_for(seq: Sequence, group: str, base: int, n: int, fresh: bool) -> tuple[list[Track], int]:
    """Ścieżki dla pięter 0…n-1. ``fresh`` – nowy blok ścieżek tuż nad (dźwięk: pod) ścieżką ``base``."""
    stack = _stack(seq, group)
    created = 0
    if fresh:
        ref = stack[min(base, len(stack) - 1)].uid if stack else None
        if base >= len(stack):                          # zablokowane do samego końca stosu – na wierzch / dół
            ref = None
        out = []
        for _r in range(n):
            t = edit.insert_track(seq, ref, "below" if group == "audio" else "above", group) if ref else \
                seq.add_track("audio" if group == "audio" else "overlay")
            out.append(t)
            ref = t.uid
            created += 1
        return out, created
    out = []
    for r in range(n):
        stack = _stack(seq, group)
        if base + r < len(stack):
            out.append(stack[base + r])
        else:
            out.append(seq.add_track("audio" if group == "audio" else "overlay"))
            created += 1
    return out, created


def open_gap(seq: Sequence, t: int, length: int, track_uids) -> None:
    """Wstawienie z rozsunięciem: klipy ścieżek ``track_uids`` przecięte w ``t`` są dzielone (z połączonymi),
    a wszystko od ``t`` na odblokowanych ścieżkach przesuwa się o ``length`` w prawo; znaczniki też."""
    if length <= 0:
        return
    recv = {u for u in track_uids}
    crossing = [c.uid for tr_ in seq.tracks if tr_.uid in recv and not tr_.locked
                for c in tr_.clips if c.start < t < c.end]
    if crossing:
        edit.split(seq, t, crossing)
    before = edit.trans_pairs(seq)
    for tr_ in seq.tracks:
        if tr_.locked:
            continue
        for c in tr_.clips:
            if c.start >= t:
                c.start += length
    for m in seq.markers:
        a, b = edit.marker_span(m)
        if a >= t:
            m["time"] = a + length
            if edit.is_range(m):
                m["end"] = b + length
        elif edit.is_range(m) and b > t:
            m["end"] = b + length
    seq.markers.sort(key=lambda x: x["time"])
    edit.fix_transitions(seq, before)


def paste_clips(seq: Sequence, data: dict, t: int, pool: MediaPool, target: str | None = None,
                insert: bool = False, markers: bool = True) -> Pasted:
    """Wkleja dane schowka od chwili ``t`` (wyrównanej do klatki). ``target`` – uid ścieżki docelowej (piętro 0
    swojej grupy; druga grupa trafia na ścieżki, z których skopiowano). ``insert`` – z rozsunięciem (klipy od
    ``t`` na ścieżkach docelowych idą w prawo o długość wklejki). Nowe uid i nowe połączenia (pary z kopii
    połączone ze sobą, nie z oryginałem)."""
    res = Pasted()
    t = snap_to_frame(max(0, int(t)), seq.fps)
    res.end = res.start = t
    if not is_clip_data(data):
        return res
    src_fps = Fraction(*data.get("fps", [seq.fps_num, seq.fps_den]))
    same_fps = src_fps == seq.fps
    t0 = int(data.get("t0", 0))
    mapping, res.new_media = merge_media(pool, data.get("media", []))
    entries: list[tuple[dict, Clip]] = []
    for e in data["clips"]:
        try:
            c = Clip.from_dict(e["clip"])
        except (KeyError, TypeError, ValueError):
            continue
        if c.nested:
            sub = pool.find_sequence(c.media)
            if sub is None or not nesting.can_nest(seq, sub, pool):
                res.skipped.append(c.name or "Sekwencja")
                continue
        elif c.stream != "element":
            c.media = mapping.get(c.media, c.media)
            if pool.get(c.media) is None:
                res.missing.append(c.name or "Klip")
                continue
        c.uid = new_uid()
        c.start = snap_to_frame(t + (c.start - t0), seq.fps)
        if not same_fps:
            _refit(c, seq.fps)
        entries.append((e, c))
    if not entries:
        return res
    links: dict[str, list[Clip]] = {}
    for _e, c in entries:
        if c.link:
            links.setdefault(c.link, []).append(c)
    for old, group_clips in links.items():
        new = new_uid() if len(group_clips) > 1 else ""
        for c in group_clips:
            c.link = new
    length = max(c.end for _e, c in entries) - t
    by_group: dict[str, list[tuple[dict, Clip]]] = {}
    for e, c in entries:
        by_group.setdefault("audio" if e.get("group") == "audio" else "visual", []).append((e, c))
    tgt_track = next((x for x in seq.tracks if x.uid == target), None) if target else None
    bases: dict[str, int | None] = {}
    for g, items in by_group.items():
        tg = target if tgt_track is not None and _group(tgt_track) == g else None
        bases[g] = _base_index(seq, g, tg, [e for e, _c in items])
    if insert:
        recv = []
        for g, items in by_group.items():
            stack, base = _stack(seq, g), bases[g]
            if base is None:
                continue
            recv += [stack[base + int(e.get("row", 0))].uid for e, _c in items
                     if base + int(e.get("row", 0)) < len(stack)]
        open_gap(seq, t, length, recv)
    before = edit.trans_pairs(seq)
    for g in ("visual", "audio"):
        items = by_group.get(g)
        if not items:
            continue
        base = bases[g]
        placed = [(max(0, int(e.get("row", 0))), c) for e, c in items]
        n = max(r for r, _c in placed) + 1
        if base is None:
            base = 0
            fresh = False
        else:
            fresh = not _fits(_stack(seq, g), base, placed)
        rows, made = _rows_for(seq, g, base, n, fresh)
        res.new_tracks += made
        for (r, c), (e, _c) in zip(placed, items):
            rows[r].clips.append(c)
            res.uids.append(c.uid)
            res.src_uids.append(str((e.get("clip") or {}).get("uid", "")))
    edit.fix_transitions(seq, before)
    if data.get("script_styles"):              # style napisów scenariusza, których tu nie ma (etap 24)
        from studio_hd.video.script import merge_styles
        merge_styles(seq, data["script_styles"])
    res.end = max(c.end for _e, c in entries)
    if markers:
        res.markers = _paste_markers(seq, data, t, t0)
    return res


def _paste_markers(seq: Sequence, data: dict, t: int, t0: int) -> int:
    n = 0
    for m in data.get("markers", []) or []:
        try:
            a = snap_to_frame(t + (int(m["time"]) - t0), seq.fps)
        except (KeyError, TypeError, ValueError):
            continue
        new = {k: v for k, v in m.items() if k not in ("short", "done")}
        new["uid"] = new_uid()
        new["time"] = a
        if m.get("end") is not None:
            new["end"] = snap_to_frame(t + (int(m["end"]) - t0), seq.fps)
            if new["end"] - a < int(round(frame_ticks(seq.fps))):
                new.pop("end", None)
        seq.markers.append(new)
        n += 1
    if n:
        seq.markers.sort(key=lambda x: x["time"])
    return n


def duplicate(seq: Sequence, uids, pool: MediaPool, linked: bool = True) -> Pasted:
    """„Duplikuj” (Ctrl+D): kopia zaraz za zaznaczeniem na tych samych ścieżkach (zajęte – nowe nad / pod)."""
    data = copy_clips(seq, uids, pool, linked, markers=False)
    if data is None:
        return Pasted()
    return paste_clips(seq, data, int(data["t1"]), pool, markers=False)


# ---------------------------------------------------------------- między sekwencjami (etap 26)

WHERE = ("end", "playhead")


def dest_time(dst: Sequence, where: str = "end", t: int | None = None) -> int:
    """Chwila wklejenia w sekwencji docelowej: koniec (pusta – 0) albo zapamiętana głowica (wyrównana do klatki)."""
    if where == "playhead" and t is not None:
        return snap_to_frame(max(0, int(t)), dst.fps)
    return snap_to_frame(dst.duration, dst.fps)


def base_track(dst: Sequence) -> str | None:
    """Ścieżka bazowa wklejki w innej sekwencji: najniższa ścieżka obrazu (resztę układu robią kolizje)."""
    stack = dst.visual_stack()
    return stack[0].uid if stack else None


def copy_range(seq: Sequence, a: int, b: int, pool: MediaPool | None = None, skip_marker=None) -> dict | None:
    """Dane schowka z zakresu [a, b) wszystkich ścieżek (highlight → „Kopiuj do sekwencji”): klipy przecięte na
    granicach jak przy Shorcie (``subseq.extract_range``), czas liczony od ``a`` – luka na początku zakresu zostaje."""
    from studio_hd.video.subseq import extract_range
    part = extract_range(seq, a, b, seq.name, skip_marker=skip_marker)
    uids = [c.uid for _t, c in edit.all_clips(part)]
    data = copy_clips(part, uids, pool, linked=True, markers=True, source={"seq_name": seq.name})
    if data is None:
        return None
    data["t0"], data["t1"] = 0, max(int(data["t1"]), part.duration)
    data["source"]["seq"] = seq.uid
    return data


def remove_copied(src: Sequence, uids, marker_uids=()) -> int:
    """Przenoszenie / Wytnij: usuwa z ``src`` dokładnie te klipy (bez dobierania połączonych – kopia już je
    objęła) i skopiowane znaczniki. Luka zostaje (jak „Usuń klip”). Zwraca liczbę usuniętych klipów."""
    n = edit.delete(src, list(uids), False, False)
    for uid in marker_uids:
        edit.remove_marker(src, uid)
    return n


def movable(src: Sequence, uids, linked: bool = True) -> list[str]:
    """Klipy, które da się przenieść: z połączonymi, bez klipów na zablokowanych ścieżkach (tych „Usuń” nie rusza)."""
    targets = edit.with_linked(src, uids, linked)
    return [c.uid for t, c in edit.all_clips(src) if c.uid in targets and not t.locked]


def transfer(src: Sequence, uids, dst: Sequence, pool: MediaPool, where: str = "end", t: int | None = None,
             move: bool = False, markers: bool = True, linked: bool = True) -> Pasted:
    """Kopiuj / Przenieś zaznaczone klipy (z połączonymi) do innej sekwencji projektu – na koniec albo w chwili
    ``t`` (``where="playhead"``), od najniższej ścieżki obrazu; kolizje → nowe ścieżki (jak Ctrl+V). Inne fps –
    cięcia wyrównane do klatek celu, rozmiar kadru bez zmian. ``move`` – wklejone klipy (i skopiowane znaczniki)
    znikają ze źródła, luka zostaje; pominięte (pętla sekwencji zagnieżdżonych) zostają w źródle."""
    if move:
        uids = movable(src, uids, linked)
    data = copy_clips(src, uids, pool, linked, markers=markers)
    if data is None or src is dst:
        return Pasted()
    res = paste_clips(dst, data, dest_time(dst, where, t), pool, base_track(dst), markers=markers)
    if move and res.uids:
        remove_copied(src, res.src_uids, copied_marker_uids(data) if res.markers else ())
    return res


# ---------------------------------------------------------------- wklej atrybuty

def attr_sources(data: dict) -> dict[str, dict]:
    """Klip-źródło atrybutów: „visual” (zakotwiczony albo pierwszy klip obrazu) i „audio” (pierwszy dźwięk)."""
    out: dict[str, dict] = {}
    if not is_clip_data(data):
        return out
    clips = data["clips"]
    a = data.get("anchor")
    order = ([clips[a]] if isinstance(a, int) and 0 <= a < len(clips) else []) + clips
    for e in order:
        g = "audio" if e.get("group") == "audio" else "visual"
        c = e.get("clip") or {}
        if g == "visual" and c.get("stream") not in ("video", "element", "sequence"):
            continue
        out.setdefault(g, c)
    return out


def _retimable_dict(c: dict) -> bool:
    return c.get("stream") not in ("element", "sequence", "seqaudio")


def available_attrs(data: dict) -> dict[str, bool]:
    """Grupy atrybutów do wyboru → czy źródło ma w nich coś innego niż domyślne (zaznaczone na starcie)."""
    src = attr_sources(data)
    out: dict[str, bool] = {}
    for key, (_label, keys, kf_keys) in ATTR_GROUPS.items():
        c = src.get("audio" if key == "audio" else "visual") or (src.get("audio") if key == "speed" else None)
        if c is None or (key == "speed" and not _retimable_dict(c)):
            continue
        props = c.get("props") or {}
        has_kf = any(_kf_match(k, kf_keys) for k in (props.get("kf") or {}))
        out[key] = any(k in props for k in keys) or has_kf
    return out


def _kf_match(key: str, kf_keys: tuple[str, ...]) -> bool:
    return any(key == k or (k.endswith(".") and key.startswith(k)) for k in kf_keys)


def _copy_group(dst: Clip, src_props: dict, keys: tuple[str, ...], kf_keys: tuple[str, ...]) -> None:
    for k in keys:
        if k in src_props:
            dst.props[k] = jcopy(src_props[k])
        else:
            dst.props.pop(k, None)
    if not kf_keys:
        return
    kf = {k: v for k, v in (dst.props.get("kf") or {}).items() if not _kf_match(k, kf_keys)}
    for k, v in (src_props.get("kf") or {}).items():
        if _kf_match(k, kf_keys):
            kf[k] = jcopy(v)
    if kf:
        dst.props["kf"] = kf
    else:
        dst.props.pop("kf", None)


def paste_attributes(seq: Sequence, data: dict, uids, groups, pool: MediaPool | None = None) -> tuple[int, bool]:
    """Wkleja wybrane grupy atrybutów (``ATTR_GROUPS``) z klipu w schowku na zaznaczone klipy (obraz – grupy
    obrazu, dźwięk – „audio”, prędkość – klipy z pliku przez ``edit.set_speed``). Zwraca (liczba zmienionych
    klipów, czy prędkość się zmieściła – False: wydłużony klip nachodziłby na następny)."""
    src = attr_sources(data)
    groups = [g for g in groups if g in ATTR_GROUPS]
    sel = edit.with_linked(seq, uids)
    touched: set[str] = set()
    speed_ok = True
    before = edit.trans_pairs(seq)
    vis = src.get("visual")
    aud = src.get("audio")
    for track, c in list(edit.all_clips(seq)):
        if c.uid not in sel or track.locked:
            continue
        audio = track.kind == "audio"
        for g in groups:
            if g == "speed":
                continue
            s = aud if g == "audio" else vis
            if s is None or (g == "audio") != audio:
                continue
            if g in VISUAL_ATTRS and c.stream not in ("video", "element", "sequence"):
                continue
            _label, keys, kf_keys = ATTR_GROUPS[g]
            if g == "transform" and c.stream == "element":
                keys = tuple(k for k in keys if k != "crop")
            old = jcopy(c.props)
            _copy_group(c, s.get("props") or {}, keys, kf_keys)
            if g == "audio":
                edit.set_fades(c, int(c.props.get("fade_in", 0) or 0), int(c.props.get("fade_out", 0) or 0))
            if c.props != old:
                touched.add(c.uid)
    if "speed" in groups:
        s = vis if vis is not None and _retimable_dict(vis) else aud
        if s is not None and _retimable_dict(s):
            p = s.get("props") or {}
            sp = p.get("speed")
            targets = [c.uid for _t, c in edit.retimable(seq, [u for u in sel])]
            if targets and not (sp is not None and float(sp) == 0.0):
                old = {u: (edit.find_clip(seq, u)[1].duration, TM.is_reversed(edit.find_clip(seq, u)[1]))
                       for u in targets}
                ok = edit.set_speed(seq, targets, 1.0 if sp is None else float(sp), pool)
                edit.set_reverse(seq, targets, bool(p.get("reverse")))
                for u in targets:
                    c = edit.find_clip(seq, u)[1]
                    if (c.duration, TM.is_reversed(c)) != old[u]:
                        touched.add(u)
                speed_ok = ok
    edit.fix_transitions(seq, before)
    return len(touched), speed_ok
