"""Położenie klipów obrazu w kadrze: prostokąt, obrót, kadr źródła, krycie, maska, obrys, cień.

Wszystko w ``clip.props`` (brak klucza = wartość domyślna, więc stare projekty działają bez zmian):

- ``rect``  – [x, y, w, h] w pikselach sekwencji (prostokąt przed obrotem); brak = dopasowanie do kadru,
- ``rot``   – obrót w stopniach wokół środka prostokąta,
- ``crop``  – [lewo, góra, prawo, dół] – ułamki źródła odcięte z każdej strony (tylko klipy wideo),
- ``opacity``, ``mask`` (none / rounded / ellipse), ``radius``, ``border_width``, ``border_color``,
  ``shadow`` + ``shadow_*``.

Właściwości ``rect``, ``rot``, ``opacity`` i ``crop`` mogą mieć klatki kluczowe (``video/keyframes.py``) –
funkcje z parametrem ``t`` (czas osi) zwracają wtedy wartość w tej chwili.

Funkcje są bez Qt-owych obiektów graficznych – używa ich kompozytor, podgląd (uchwyty) i szablony.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from studio_hd.video import keyframes as KF
from studio_hd.video.timeline import SEQ_VIDEO, Clip, MediaPool, Sequence, Track
from studio_hd.video.timemap import is_retimed

VISUAL_DEFAULTS = {
    "rot": 0.0,
    "opacity": 100.0,
    "crop": [0.0, 0.0, 0.0, 0.0],
    "mask": "none",
    "radius": 32.0,
    "border_width": 0.0,
    "border_color": "#ffffff",
    "shadow": False,
    "shadow_color": "#000000",
    "shadow_opacity": 60.0,
    "shadow_blur": 18.0,
    "shadow_dx": 0.0,
    "shadow_dy": 10.0,
}
VISUAL_KEYS = ("rect",) + tuple(VISUAL_DEFAULTS)
MASKS = {"none": "Prostokąt", "rounded": "Zaokrąglona", "ellipse": "Elipsa / koło"}
MIN_SIZE = 8.0              # najmniejszy bok prostokąta (px sekwencji)
MAX_CROP = 0.98             # łączny kadr z dwóch stron nie może zjeść całego obrazu


def vprop(c: Clip, key: str):
    v = c.props.get(key)
    return VISUAL_DEFAULTS[key] if v is None else v


def is_element(c: Clip) -> bool:
    return c.stream == "element"


def is_nested(c: Clip) -> bool:
    """Klip obrazu sekwencji zagnieżdżonej (etap 9)."""
    return c.stream == SEQ_VIDEO


def is_visual(c: Clip, track: Track | None = None) -> bool:
    if track is not None and track.kind == "audio":
        return False
    return c.stream in ("video", "element", SEQ_VIDEO)


# ---------------------------------------------------------------- rozmiary

def source_size(c: Clip, pool: MediaPool | None) -> tuple[float, float]:
    """Naturalny rozmiar treści klipu (obraz pliku po obrocie albo prostokąt elementu)."""
    if is_element(c):
        el = c.props.get("element") or {}
        return float(el.get("w") or 100), float(el.get("h") or 100)
    if is_nested(c):
        sub = pool.find_sequence(c.media) if pool is not None else None
        return (float(sub.width), float(sub.height)) if sub is not None else (1920.0, 1080.0)
    ref = pool.get(c.media) if pool is not None else None
    if ref is None or not ref.info.has_video:
        return 1920.0, 1080.0
    w, h = ref.info.display_size
    return float(w), float(h)


def crop_of(c: Clip, t: int | None = None) -> list[float]:
    if is_element(c):
        return [0.0, 0.0, 0.0, 0.0]
    static = [float(x) for x in vprop(c, "crop")]
    if t is None:
        return static
    return [float(x) for x in KF.value_at(c, "crop", t - c.start, static)]


def clip_rot(c: Clip, t: int | None = None) -> float:
    static = float(vprop(c, "rot"))
    return static if t is None else float(KF.value_at(c, "rot", t - c.start, static))


def clip_opacity(c: Clip, t: int | None = None) -> float:
    static = float(vprop(c, "opacity"))
    return static if t is None else float(KF.value_at(c, "opacity", t - c.start, static))


def cropped_size(c: Clip, pool: MediaPool | None) -> tuple[float, float]:
    w, h = source_size(c, pool)
    l, t, r, b = crop_of(c)
    return max(1.0, w * (1 - l - r)), max(1.0, h * (1 - t - b))


def fit_into(w: float, h: float, box_w: float, box_h: float, cover: bool = False) -> list[float]:
    """Prostokąt [x, y, w, h] o proporcjach w×h wpisany w (albo pokrywający) prostokąt 0,0,box_w,box_h."""
    s = (max if cover else min)(box_w / w, box_h / h)
    rw, rh = w * s, h * s
    return [(box_w - rw) / 2, (box_h - rh) / 2, rw, rh]


def default_rect(seq: Sequence, c: Clip, pool: MediaPool | None) -> list[float]:
    """Wideo: wpisane w kadr (czarne pasy jak dotąd). Element: naturalny rozmiar, na środku, najwyżej 90% kadru."""
    w, h = cropped_size(c, pool)
    if is_element(c):
        s = min(1.0, seq.width * 0.9 / w, seq.height * 0.9 / h)
        rw, rh = w * s, h * s
        return [(seq.width - rw) / 2, (seq.height - rh) / 2, rw, rh]
    return fit_into(w, h, seq.width, seq.height)


def static_rect(seq: Sequence, c: Clip, pool: MediaPool | None) -> list[float]:
    r = c.props.get("rect")
    if r and len(r) == 4 and r[2] > 0 and r[3] > 0:
        return [float(v) for v in r]
    return default_rect(seq, c, pool)


def clip_rect(seq: Sequence, c: Clip, pool: MediaPool | None, t: int | None = None) -> list[float]:
    """Prostokąt klipu; z ``t`` (czas osi) – w tej chwili według klatek kluczowych."""
    if t is not None and KF.has_kf(c, "rect"):
        r = KF.value_at(c, "rect", t - c.start)
        if r and len(r) == 4 and r[2] > 0 and r[3] > 0:
            return [float(v) for v in r]
    return static_rect(seq, c, pool)


def is_identity(seq: Sequence, c: Clip, pool: MediaPool | None) -> bool:
    """Klip wypełnia kadr 1:1 bez żadnych zmian (warunek szybkiego eksportu bez składania)."""
    if is_element(c) or is_nested(c) or is_retimed(c) or KF.has_kf(c):
        return False
    for k, v in c.props.items():
        # przejście (trans_in) zmienia obraz tylko w swoim oknie – to sprawdza kompozytor (layers_at)
        if k in ("volume", "rect", "muted", "trans_in") or v is None or v == {} or v == [] or \
                (k == "speed" and float(v) == 1.0):
            continue
        if k in ("fx", "color") and not any(f.get("on", f.get("enabled", True)) for f in v):
            continue
        if k == "dim" and not float(v):
            continue
        if k in VISUAL_DEFAULTS and (v == VISUAL_DEFAULTS[k] or _inactive(c, k)):
            continue
        return False
    return all(abs(a - b) < 0.01 for a, b in zip(clip_rect(seq, c, pool), (0, 0, seq.width, seq.height)))


def _inactive(c: Clip, key: str) -> bool:
    """Ustawienie bez znaczenia, bo jego „włącznik” jest wyłączony (np. kolor obrysu przy grubości 0)."""
    if key == "radius":
        return vprop(c, "mask") != "rounded"
    if key == "mask":
        return False
    if key == "border_color":
        return float(vprop(c, "border_width")) <= 0
    if key.startswith("shadow_"):
        return not vprop(c, "shadow")
    return False


# ---------------------------------------------------------------- operacje na prostokącie

def rect_center(r) -> tuple[float, float]:
    return r[0] + r[2] / 2, r[1] + r[3] / 2


def scaled_about_center(r, s: float) -> list[float]:
    cx, cy = rect_center(r)
    w, h = max(MIN_SIZE, r[2] * s), max(MIN_SIZE, r[3] * s)
    return [cx - w / 2, cy - h / 2, w, h]


def to_local(r, rot: float, x: float, y: float) -> tuple[float, float]:
    """Punkt kadru → układ prostokąta przed obrotem (obrót wokół środka)."""
    cx, cy = rect_center(r)
    a = math.radians(-rot)
    dx, dy = x - cx, y - cy
    return cx + dx * math.cos(a) - dy * math.sin(a), cy + dx * math.sin(a) + dy * math.cos(a)


def contains(r, rot: float, x: float, y: float) -> bool:
    lx, ly = to_local(r, rot, x, y)
    return r[0] <= lx <= r[0] + r[2] and r[1] <= ly <= r[1] + r[3]


HANDLE_POS = {"tl": (0, 0), "t": (0.5, 0), "tr": (1, 0), "r": (1, 0.5),
              "br": (1, 1), "b": (0.5, 1), "bl": (0, 1), "l": (0, 0.5)}


def resize_rect(r, handle: str, lx: float, ly: float, keep_aspect: bool = True) -> list[float]:
    """Nowy prostokąt po przeciągnięciu uchwytu do punktu (lx, ly) w układzie prostokąta (bez obrotu).

    Narożniki: skalowanie od przeciwległego narożnika (z zachowaniem proporcji, gdy ``keep_aspect``).
    Krawędzie: zmiana jednego wymiaru.
    """
    x0, y0, w, h = r
    x1, y1 = x0 + w, y0 + h
    fx, fy = HANDLE_POS[handle]
    nx0, ny0, nx1, ny1 = x0, y0, x1, y1
    if fx == 0:
        nx0 = min(lx, x1 - MIN_SIZE)
    elif fx == 1:
        nx1 = max(lx, x0 + MIN_SIZE)
    if fy == 0:
        ny0 = min(ly, y1 - MIN_SIZE)
    elif fy == 1:
        ny1 = max(ly, y0 + MIN_SIZE)
    if keep_aspect and handle in ("tl", "tr", "bl", "br") and w > 0 and h > 0:
        s = max((nx1 - nx0) / w, (ny1 - ny0) / h)
        nw, nh = w * s, h * s
        if fx == 0:
            nx0 = x1 - nw
        else:
            nx1 = x0 + nw
        if fy == 0:
            ny0 = y1 - nh
        else:
            ny1 = y0 + nh
    return [nx0, ny0, nx1 - nx0, ny1 - ny0]


def keep_rotated_anchor(old, new, rot: float, handle: str) -> list[float]:
    """Po zmianie rozmiaru obróconego prostokąta przesuwa go tak, by przeciwległy punkt został w miejscu kadru."""
    if not rot:
        return new
    fx, fy = HANDLE_POS[handle]
    ax, ay = 1 - fx, 1 - fy

    def world(r, u, v):
        cx, cy = rect_center(r)
        px, py = r[0] + u * r[2] - cx, r[1] + v * r[3] - cy
        a = math.radians(rot)
        return cx + px * math.cos(a) - py * math.sin(a), cy + px * math.sin(a) + py * math.cos(a)
    ox, oy = world(old, ax, ay)
    nx, ny = world(new, ax, ay)
    return [new[0] + ox - nx, new[1] + oy - ny, new[2], new[3]]


def crop_edge(r, crop, handle: str, lx: float, ly: float, src_w: float, src_h: float) -> tuple[list, list]:
    """Kadrowanie krawędzią (jak w Camtasii z Alt): obraz zostaje w miejscu, a krawędź prostokąta odsłania
    albo zakrywa fragment źródła. Zwraca (nowy prostokąt, nowy kadr)."""
    l, t, rr, b = crop
    x0, y0, w, h = r
    vis_w, vis_h = 1 - l - rr, 1 - t - b
    px_per_src_x = w / (src_w * vis_w) if vis_w > 0 else 1
    px_per_src_y = h / (src_h * vis_h) if vis_h > 0 else 1
    full_w, full_h = src_w * px_per_src_x, src_h * px_per_src_y        # całe źródło w pikselach kadru
    img_x0, img_y0 = x0 - l * full_w, y0 - t * full_h                  # lewy górny róg całego źródła
    nx0, ny0, nx1, ny1 = x0, y0, x0 + w, y0 + h
    if "l" in handle:
        nx0 = min(max(lx, img_x0), nx1 - MIN_SIZE)
    if "r" in handle:
        nx1 = max(min(lx, img_x0 + full_w), nx0 + MIN_SIZE)
    if handle.startswith("t"):
        ny0 = min(max(ly, img_y0), ny1 - MIN_SIZE)
    if handle.startswith("b"):
        ny1 = max(min(ly, img_y0 + full_h), ny0 + MIN_SIZE)
    nl = (nx0 - img_x0) / full_w
    nr = (img_x0 + full_w - nx1) / full_w
    nt = (ny0 - img_y0) / full_h
    nb = (img_y0 + full_h - ny1) / full_h
    return [nx0, ny0, nx1 - nx0, ny1 - ny0], [max(0.0, nl), max(0.0, nt), max(0.0, nr), max(0.0, nb)]


def cover_crop(src_w: float, src_h: float, region: list[float], target_w: float, target_h: float) -> list[float]:
    """Kadr źródła o proporcjach celu, możliwie największy wewnątrz ``region`` ([x, y, w, h] w ułamkach źródła),
    wyśrodkowany na środku regionu. Zwraca [lewo, góra, prawo, dół]."""
    rx, ry, rw, rh = region
    want = target_w / target_h
    pw, ph = rw * src_w, rh * src_h                      # region w pikselach źródła
    if pw / ph > want:
        pw = ph * want
    else:
        ph = pw / want
    cx, cy = (rx + rw / 2) * src_w, (ry + rh / 2) * src_h
    x0 = min(max(0.0, cx - pw / 2), src_w - pw)
    y0 = min(max(0.0, cy - ph / 2), src_h - ph)
    return [x0 / src_w, y0 / src_h, 1 - (x0 + pw) / src_w, 1 - (y0 + ph) / src_h]


def normalized_crop(crop) -> list[float]:
    l, t, r, b = (max(0.0, min(MAX_CROP, float(v))) for v in crop)
    if l + r > MAX_CROP:
        r = MAX_CROP - l
    if t + b > MAX_CROP:
        b = MAX_CROP - t
    return [l, t, r, b]


def fit_clip(seq: Sequence, c: Clip, pool: MediaPool | None, mode: str) -> None:
    """„Dopasuj” (cały obraz w kadrze), „Wypełnij” (bez pasów, z przycięciem) albo „Reset”.
    Klatki kluczowe położenia, obrotu i kadru są usuwane (wartość staje się stała)."""
    for k in ("rect", "rot", "crop"):
        KF.clear_kf(c, k)
    if mode == "reset":
        for k in ("rect", "rot", "crop"):
            c.props.pop(k, None)
        return
    if mode == "fill" and not is_element(c):
        sw, sh = source_size(c, pool)
        c.props["crop"] = cover_crop(sw, sh, [0, 0, 1, 1], seq.width, seq.height)
        c.props["rect"] = [0.0, 0.0, float(seq.width), float(seq.height)]
    else:
        w, h = cropped_size(c, pool)
        c.props["rect"] = fit_into(w, h, seq.width, seq.height, cover=(mode == "fill"))
    c.props["rot"] = 0.0


@dataclass
class Layer:
    """Warstwa obrazu w chwili t: zwykły klip albo przejście (``clip`` = lewy, ``other`` = prawy, ``prog`` 0–1).
    ``slot`` / ``other_slot`` – numer czytnika (dwa klipy z jednego pliku nie dzielą dekodera)."""
    track: Track
    clip: Clip
    slot: int = 0
    other: Clip | None = None
    other_slot: int = 0
    prog: float = 0.0
    trans: dict | None = None


def _candidates(track: Track, t: int) -> list[Clip]:
    """Klipy ścieżki, które mogą obejmować ``t``: z indeksu czasu (kopia zamrożona) albo wszystkie."""
    ix = track.index()
    return track.clips if ix is None else ix.at(t)


def _track_trans(track: Track):
    """(czy ścieżka ma przejścia, pary przejść, sloty czytników) – w kopii zamrożonej liczone raz."""
    from studio_hd.video import transitions as TR
    ix = track.index()
    if ix is not None and "tr" in ix.cache:
        return ix.cache["tr"]
    has_tr = any("trans_in" in c.props for c in track.clips)
    res = (has_tr, TR.pairs(track) if has_tr else [], TR.slots(track) if has_tr else {})
    if ix is not None:
        ix.cache["tr"] = res
    return res


def layers_at(seq: Sequence, t: int) -> list[Layer]:
    """Jak ``visible_at``, ale z aktywnymi przejściami (dwa klipy jednej ścieżki) i numerami czytników."""
    from studio_hd.video import transitions as TR
    out: list[Layer] = []
    for track in seq.tracks_of("video") + seq.tracks_of("overlay"):
        if track.hidden:
            continue
        has_tr, prs, sl = _track_trans(track)
        act = TR.active_at(track, t, prs) if has_tr else None
        if act is not None:
            lft, rgt, tr, prog = act
            if is_visual(lft, track) and is_visual(rgt, track):
                out.append(Layer(track, lft, sl.get(lft.uid, 0), rgt, sl.get(rgt.uid, 0), prog, tr))
                continue
        for c in _candidates(track, t):
            if c.enabled and c.start <= t < c.end and is_visual(c, track):
                out.append(Layer(track, c, sl.get(c.uid, 0) if has_tr else 0))
                break
    return out


def visible_at(seq: Sequence, t: int) -> list[tuple[Track, Clip]]:
    """Widoczne klipy obrazu w chwili ``t`` od spodu do wierzchu."""
    out = []
    for track in seq.tracks_of("video") + seq.tracks_of("overlay"):
        if track.hidden:
            continue
        for c in _candidates(track, t):
            if c.enabled and c.start <= t < c.end and is_visual(c, track):
                out.append((track, c))
                break
    return out


def hit_test(seq: Sequence, pool: MediaPool | None, t: int, x: float, y: float) -> Clip | None:
    """Najwyższy widoczny klip pod punktem kadru (prostokąty w chwili ``t``)."""
    for _track, c in reversed(visible_at(seq, t)):
        if contains(clip_rect(seq, c, pool, t), clip_rot(c, t), x, y):
            return c
    return None
