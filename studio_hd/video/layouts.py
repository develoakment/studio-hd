"""Szablony pionowe (Shorts / Rolki / TikTok) – z sekwencji 16:9 powstaje nowa sekwencja 9:16.

1. *Kamerka u góry / gra na dole* – ten sam plik użyty dwa razy: u góry kadr kamerki (prostokąt kamerki
   zapisany w medium – ustawiasz go raz), na dole gra przycięta do pozostałego miejsca.
2. *Napis u góry / gra na środku / napis na dole* – gra na całą szerokość, dwa napisy przez cały film.
   Opcja ``blur_bg`` (etap 7): zamiast czarnych pasów pod grą jej kopia na ścieżce „Tło” – wypełnia kadr,
   rozmyta i przyciemniona (``edit.blur_background_props``).

Dźwięk, znaczniki i zakres I/O są kopiowane; klipy dostają nowe uid (z zachowaniem połączeń obraz–dźwięk).
"""
from __future__ import annotations

import copy

from studio_hd.video import keyframes as KF
from studio_hd.video.elements import text_element
from studio_hd.video.timeline import Clip, MediaPool, Sequence, Track, new_uid
from studio_hd.video.transform import clip_rect, cover_crop, is_element, source_size

TEMPLATES = {
    "facecam": "Kamerka u góry / gra na dole",
    "titles": "Napis u góry / gra na środku / napis na dole",
}
DEFAULT_FACECAM = [0.70, 0.04, 0.27, 0.30]      # prawy górny róg – najczęstsze miejsce kamerki w OBS
FACECAM_SHARE = 0.40                            # część wysokości pionowego kadru na kamerkę
TITLE_STYLE = "YouTube klasyk"
VERTICAL_SIZE = (1080, 1920)
TITLES_TRACK = "Napisy"                         # ścieżki napisów szablonu (trwają cały film – etap 27 je wydłuża)


def _copy_clip(c: Clip, links: dict[str, str]) -> Clip:
    n = Clip.from_dict(copy.deepcopy(c.to_dict()))
    n.uid = new_uid()
    if c.link:
        n.link = links.setdefault(c.link, new_uid())
    return n


def _game_clips(seq: Sequence) -> list[tuple[Track, Clip]]:
    return [(t, c) for t in seq.tracks_of("video") for c in t.sorted_clips() if not is_element(c)]


def vertical_sequence(src: Sequence, pool: MediaPool, template: str, name: str = "",
                      size: tuple[int, int] = VERTICAL_SIZE, facecam_share: float = FACECAM_SHARE,
                      top_text: str = "TYTUŁ", bottom_text: str = "", title_style: dict | None = None,
                      blur_bg: bool = False) -> Sequence:
    """Nowa sekwencja pionowa z klipów sekwencji ``src`` według szablonu (``TEMPLATES``)."""
    if template not in TEMPLATES:
        raise ValueError(template)
    W, H = size
    out = Sequence.create(name or f"{src.name} – 9:16", W, H, src.fps, video_tracks=0, audio_tracks=0)
    out.markers = copy.deepcopy(src.markers)
    out.in_point, out.out_point = src.in_point, src.out_point
    links: dict[str, str] = {}
    bg = out.add_track("video", "Tło") if blur_bg and template == "titles" else None
    game = out.add_track("video", "Gra")
    cam = out.add_track("overlay", "Kamerka") if template == "facecam" else None
    top_h = round(H * facecam_share) if template == "facecam" else 0
    region = [0.0, float(top_h), float(W), float(H - top_h)]            # miejsce na grę
    if template == "titles":
        gh = W * src.height / src.width
        region = [0.0, (H - gh) / 2, float(W), gh]
    for _t, c in _game_clips(src):
        g = _copy_clip(c, links)
        sw, sh = source_size(c, pool)
        if template == "facecam":
            g.props["crop"] = cover_crop(sw, sh, [0, 0, 1, 1], region[2], region[3])
        else:
            g.props.pop("crop", None)
        g.props["rect"] = list(region)
        for k in ("rot",):
            g.props.pop(k, None)
        for k in ("rect", "rot", "crop"):                    # układ pionowy ustawia geometrię od nowa
            KF.clear_kf(g, k)
        game.clips.append(g)
        if bg is not None:
            from studio_hd.video.edit import blur_background_props
            b = _copy_clip(c, {})
            b.link = ""                                      # tło to osobny klip (bez dźwięku)
            b.name = (c.name or "") + " – tło"
            b.props = blur_background_props(out, c, pool)
            bg.clips.append(b)
        if cam is not None:
            ref = pool.get(c.media)
            fc = (ref.facecam if ref is not None and ref.facecam else None) or DEFAULT_FACECAM
            f = _copy_clip(c, {})
            f.link = ""                                      # kamerka to osobny klip (bez dźwięku)
            f.name = (c.name or "") + " – kamerka"
            f.props["crop"] = cover_crop(sw, sh, fc, W, top_h)
            f.props["rect"] = [0.0, 0.0, float(W), float(top_h)]
            for k in ("rect", "rot", "crop"):
                KF.clear_kf(f, k)
            cam.clips.append(f)
    # nakładki z 16:9: przeskalowane do miejsca gry
    sx = region[2] / src.width
    over = None
    for t in src.tracks_of("overlay"):
        for c in t.sorted_clips():
            n = _copy_clip(c, links)
            x, y, w, h = clip_rect(src, c, pool)
            n.props["rect"] = [region[0] + x * sx, region[1] + y * sx, w * sx, h * sx]
            for e in KF.kf_list(n, "rect"):                  # animowane położenie – przeskalowane tak samo
                ex, ey, ew, eh = e[1]
                e[1] = [region[0] + ex * sx, region[1] + ey * sx, ew * sx, eh * sx]
            if over is None or over.overlaps(n.start, n.end):
                over = out.add_track("overlay", "Nakładki")
            over.clips.append(n)
    for t in src.tracks_of("audio"):
        a = out.add_track("audio", t.name)
        a.muted, a.voice, a.locked = t.muted, t.voice, False
        a.music, a.solo, a.volume = t.music, t.solo, t.volume
        a.clips = [_copy_clip(c, links) for c in t.sorted_clips()]
    if not out.tracks_of("audio"):
        out.add_track("audio")
    if template == "titles":
        dur = out.duration
        band = (H - region[3]) / 2
        for text, cy in ((top_text, band / 2), (bottom_text, H - band / 2)):
            if not text or dur <= 0:
                continue
            data = text_element(text, title_style, font_size=round(W * 0.09))
            # każdy napis trwa całą sekwencję, więc ma własną ścieżkę
            c = out.insert_element(data, 0, dur, out.add_track("overlay", TITLES_TRACK), name=text)
            s = min(1.0, W * 0.9 / data["w"], band * 0.85 / data["h"])
            w, h = data["w"] * s, data["h"] * s
            c.props["rect"] = [(W - w) / 2, cy - h / 2, w, h]
    return out
