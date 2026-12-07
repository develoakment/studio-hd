"""Składanie klatki podglądu i miks dźwięku sekwencji w danej chwili.

Kolejność obrazu: ścieżki wideo od „Wideo 1” (spód) w górę, potem ścieżki nakładek.
Każdy klip ma prostokąt w kadrze, obrót, kadr źródła, krycie, maskę, obrys i cień (``video/transform.py``);
bez ustawień klip wideo jest wpisany w kadr (czarne pasy), a element ma swój naturalny rozmiar.
Etap 5: wartości z klatek kluczowych w chwili t (``keyframes``), animacje wejścia/wyjścia (``presets``)
i czas źródła z prędkością / stopklatką / odwróceniem (``timemap``).
Etap 7: przejścia (dwie strony w osobnych buforach ARGB składane przez ``transitions.compose``), efekty klipu
(``vfx``: shake, flash, glitch, rozmycie), filtry kolorów (``vfilters``) i przyciemnienie (``props["dim"]``).
"""
from __future__ import annotations

import math
import os
import time

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen

from studio_hd.i18n import tr
from studio_hd.video import audiofx as AFX
from studio_hd.video import keyframes as KF
from studio_hd.video import timemap as TM
from studio_hd.video.decoder import EXPORT_CACHE, FRAME_CACHE, PREFETCH_GAP_S, AudioReader, Prefetcher, ReaderPool, VideoReader
from studio_hd.video.lru import LRU
from studio_hd.video.cta import CtaRenderer
from studio_hd.video.elements import ElementRenderer
from studio_hd.video.presets import anim_at
from studio_hd.video.timeline import (MAX_NEST_DEPTH, SEQ_AUDIO, TICKS_PER_SECOND, Clip, MediaPool, Sequence, Track,
                                      frame_ticks, ticks_to_s)
from studio_hd.video import transitions as TR
from studio_hd.video import vfilters as VF
from studio_hd.video import vfx as VFX
from studio_hd.video.transform import (Layer, clip_opacity, clip_rect, clip_rot, crop_of, is_element, is_identity,
                                       is_nested, layers_at, vprop)

FADE_SAMPLES = 96          # 2 ms przy 48 kHz – bez trzasków na cięciach
SHADOW_CACHE = 16
LOOKAHEAD_S = 0.8           # tyle przed cięciem czytnik następnego ujęcia jest przygotowywany w tle


def _qimage_array(img: QImage) -> np.ndarray:
    """Kopia pikseli QImage (32 bity) jako tablica H×W×4."""
    w, h = img.width(), img.height()
    ptr = img.constBits()
    arr = np.frombuffer(ptr, np.uint8, count=img.bytesPerLine() * h).reshape(h, img.bytesPerLine() // 4, 4)
    return np.array(arr[:, :w], copy=True, order="C")


def visual_tracks(seq: Sequence) -> list[Track]:
    """Ścieżki obrazu od spodu do wierzchu."""
    return seq.visual_stack()


def clip_at(track: Track, t: int) -> Clip | None:
    for c in track.clips:
        if c.enabled and c.start <= t < c.end:
            return c
    return None


def nested_seq(seq: Sequence, uid: str, pool: MediaPool | None) -> Sequence | None:
    """Sekwencja zagnieżdżona: z kopii zamrożonej (``seq.nested``) albo z projektu (przez pulę mediów)."""
    if seq.nested is not None and uid in seq.nested:
        return seq.nested[uid]
    return pool.find_sequence(uid) if pool is not None else None


def fit_rect(src_w: int, src_h: int, dst_w: int, dst_h: int) -> tuple[int, int, int, int]:
    """Prostokąt (x, y, w, h) wpisany w kadr z zachowaniem proporcji (parzyste wymiary)."""
    if src_w <= 0 or src_h <= 0:
        return 0, 0, dst_w, dst_h
    s = min(dst_w / src_w, dst_h / src_h)
    w, h = max(2, int(round(src_w * s / 2)) * 2), max(2, int(round(src_h * s / 2)) * 2)
    return (dst_w - w) // 2, (dst_h - h) // 2, w, h


def preview_size(seq: Sequence, scale: float) -> tuple[int, int]:
    return max(2, int(round(seq.width * scale / 2)) * 2), max(2, int(round(seq.height * scale / 2)) * 2)


def mask_path(rect: QRectF, mask: str, radius: float) -> QPainterPath:
    path = QPainterPath()
    if mask == "ellipse":
        path.addEllipse(rect)
    elif mask == "rounded":
        r = min(radius, rect.width() / 2, rect.height() / 2)
        path.addRoundedRect(rect, r, r)
    else:
        path.addRect(rect)
    return path


class Compositor:
    """Renderuje klatki sekwencji. Jeden obiekt na wątek (czytniki nie są współdzielone)."""

    def __init__(self, pool: MediaPool, export: bool = False):
        self.pool = pool
        interp = "BICUBIC" if export else "BILINEAR"       # eksport: ostrzejsze skalowanie, podgląd: szybsze
        cache = EXPORT_CACHE if export else FRAME_CACHE
        self.readers = ReaderPool(lambda path, info: VideoReader(path, info, interp, cache))
        # czytniki przygotowane przed cięciem (odtwarzanie i eksport; przewijanie – bez, ``look_ahead`` = False)
        self.prefetch = Prefetcher(lambda path, info: VideoReader(path, info, interp, cache))
        self.look_ahead = export
        # etap 10: podgląd czyta plik podglądowy (proxy), gdy medium go ma; eksport i zapis klatki – zawsze oryginał
        self.use_proxy = not export
        self._la: tuple | None = None
        self.elements = ElementRenderer()
        self.cta = CtaRenderer()         # animacje Subskrybuj / Like / Dzwonek – klatka po klatce
        self._shadows = LRU(SHADOW_CACHE, 96)
        self._ns = ""                    # przestrzeń nazw czytników w sekwencji zagnieżdżonej (ścieżka uid klipów)
        self._stack: list[str] = []      # sekwencje w trakcie renderu (ochrona przed cyklem)

    def close(self) -> None:
        self.prefetch.close()
        self.readers.close()

    def source(self, ref) -> tuple[str, object, str]:
        """(ścieżka, MediaInfo, znacznik) pliku do czytania: proxy w podglądzie (gdy jest), inaczej oryginał."""
        if self.use_proxy and ref.proxy and ref.proxy_info is not None and os.path.isfile(ref.proxy):
            return ref.proxy, ref.proxy_info, "proxy"
        return ref.path, ref.info, ""

    def _reader(self, c: Clip, track: Track, slot: int, ref, t_s: float, backward: bool = False):
        """Czytnik klipu; gdy bieżący musiałby skakać (cięcie), a w tle czeka przygotowany – podmiana."""
        path, info, tag = self.source(ref)
        key = (self._ns, c.media, track.uid, slot, tag)
        if not backward:
            cur = self.readers.peek(key)
            if cur is None or cur.gap(t_s) > PREFETCH_GAP_S:
                pr = self.prefetch.take(key, t_s)
                if pr is not None:
                    self.readers.replace(key, pr)
                    return pr
        return self.readers.get(key, path, info)

    def _look_ahead(self, seq: Sequence, t: int) -> None:
        """Co kilka klatek: ujęcia, które pojawią się w ciągu ``LOOKAHEAD_S``, dostają czytnik przygotowany w tle
        (także wewnątrz sekwencji zagnieżdżonych – klucze z ich przestrzenią nazw)."""
        if not self.look_ahead or self._ns:
            return
        ft = frame_ticks(seq.fps)
        if self._la is not None and self._la[0] == seq.uid and 0 <= t - self._la[1] < 4 * ft:
            return
        self._la = (seq.uid, t)
        self._plan_ahead(seq, t, "", 0)

    def _plan_ahead(self, seq: Sequence, t: int, ns: str, depth: int, fresh: bool = False) -> None:
        """``fresh`` – sekwencja zagnieżdżona, która dopiero się pojawi: czytniki dla klipów widocznych w ``t``."""
        if depth > MAX_NEST_DEPTH:
            return
        ft = frame_ticks(seq.fps)
        cur_layers = layers_at(seq, t)
        now: set = set()
        if not fresh:
            now = {(L.clip.uid, L.slot) for L in cur_layers} | {
                (L.other.uid, L.other_slot) for L in cur_layers if L.other is not None}
            for L in cur_layers:                          # bieżące sekwencje zagnieżdżone – cięcia w ich środku
                for c in (L.clip, L.other):
                    sub = nested_seq(seq, c.media, self.pool) if c is not None and c.nested else None
                    if sub is not None:
                        self._plan_ahead(sub, TM.src_time(c, t, L.trans is not None), f"{ns}/{c.uid}", depth + 1)
        ta = t if fresh else t + int(LOOKAHEAD_S * TICKS_PER_SECOND)
        for L in (cur_layers if fresh else layers_at(seq, ta)):
            items = [(L.clip, L.slot, L.trans is not None)]
            if L.other is not None:
                items.append((L.other, L.other_slot, True))
            for c, slot, ext in items:
                if (c.uid, slot) in now or TM.is_reversed(c):
                    continue
                tv = t if fresh else max(t + ft, c.start)
                if ext and not fresh:                     # w przejściu ujęcie widać wcześniej – szukamy pierwszej klatki
                    tv = ta
                    while tv - ft > t and any(c is x for M in layers_at(seq, tv - ft) for x in (M.clip, M.other)):
                        tv -= ft
                if c.nested:
                    sub = nested_seq(seq, c.media, self.pool)
                    if sub is not None:
                        self._plan_ahead(sub, TM.src_time(c, tv, ext), f"{ns}/{c.uid}", depth + 1, fresh=True)
                    continue
                if c.stream != "video":
                    continue
                ref = self.pool.get(c.media)
                if ref is None or ref.missing or not ref.info.has_video:
                    continue
                path, info, tag = self.source(ref)
                key = (ns, c.media, L.track.uid, slot, tag)
                cur = self.readers.peek(key)
                t_s = ticks_to_s(TM.src_time(c, tv, ext))
                if cur is not None and cur.gap(t_s) <= PREFETCH_GAP_S + LOOKAHEAD_S:
                    continue                              # bieżący czytnik dojdzie tam sam (ciągłe ujęcie)
                self.prefetch.request(key, path, info, t_s)

    def render(self, seq: Sequence, t: int, scale: float = 1.0, size: tuple[int, int] | None = None,
               transparent: bool = False) -> QImage:
        """Klatka sekwencji w chwili ``t``. ``transparent`` – tło przezroczyste (sekwencja zagnieżdżona)."""
        w, h = size or preview_size(seq, scale)
        if transparent:
            img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
        else:
            img = QImage(w, h, QImage.Format.Format_RGB32)
            img.fill(QColor(0, 0, 0))
        if len(self._stack) > MAX_NEST_DEPTH or seq.uid in self._stack:
            return img
        if not self._stack:
            self.readers.tick()                      # nieużywane czytniki (dawne ujęcia) są zamykane
            self._look_ahead(seq, t)
        self._stack.append(seq.uid)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sx, sy = w / seq.width, h / seq.height
        p.scale(sx, sy)
        try:
            for layer in layers_at(seq, t):
                if layer.trans is not None:
                    self._draw_transition(p, seq, layer, t, w, h, sx, sy)
                else:
                    self._draw_clip(p, seq, layer.clip, layer.track, t, max(sx, sy), layer.slot)
        finally:
            p.end()
            self._stack.pop()
        return img

    def _draw_transition(self, p: QPainter, seq: Sequence, layer: Layer, t: int, w: int, h: int,
                         sx: float, sy: float) -> None:
        """Obie strony przejścia do buforów w rozmiarze kadru, potem złożenie według rodzaju."""
        bufs = []
        for c, slot in ((layer.clip, layer.slot), (layer.other, layer.other_slot)):
            img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            q = QPainter(img)
            q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            q.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            q.scale(sx, sy)
            try:
                self._draw_clip(q, seq, c, layer.track, t, max(sx, sy), slot, extend=True)
            finally:
                q.end()
            bufs.append(img)
        tr = layer.trans or {}
        p.save()
        p.resetTransform()
        try:
            TR.compose(p, bufs[0], bufs[1], layer.prog, str(tr.get("kind", TR.DEFAULT_KIND)), str(tr.get("dir", "")),
                       w, h)
        finally:
            p.restore()

    def direct_frame(self, seq: Sequence, t: int, size: tuple[int, int]):
        """Klatka z pliku bez składania – gdy jedyny widoczny klip wypełnia kadr 1:1 (zwykły film z gry z cięciami).

        Eksport pomija wtedy konwersję YUV→RGB→YUV (ok. 8 ms na klatkę 1080p). None = trzeba składać.
        """
        vis = layers_at(seq, t)
        if len(vis) != 1 or vis[0].trans is not None:
            return None                                   # render() policzy tę klatkę (tick)
        track, c, slot = vis[0].track, vis[0].clip, vis[0].slot
        if not is_identity(seq, c, self.pool):
            return None
        ref = self.pool.get(c.media)
        if ref is None or ref.missing or not ref.info.has_video or ref.info.rotation % 360:
            return None
        if (ref.info.width, ref.info.height) != tuple(size) or ref.info.color_space != "bt709":
            return None
        self.readers.tick()
        self._look_ahead(seq, t)
        t_s = ticks_to_s(TM.src_time(c, t))
        reader = self._reader(c, track, slot, ref, t_s)
        if reader is None:
            return None
        fr = reader.av_frame(t_s)
        if int(getattr(fr, "color_range", 1) or 1) == 2 or fr.format.name not in ("yuv420p", "nv12", "yuvj420p"):
            return None                                   # pełny zakres / inny format – bezpieczniej przez RGB
        return fr

    # ------------------------------------------------------------------ klip
    def _draw_clip(self, p: QPainter, seq: Sequence, c: Clip, track: Track, t: int, px: float, slot: int = 0,
                   extend: bool = False) -> None:
        """Klip w chwili ``t``. ``extend`` – strona przejścia: obraz z materiału za / przed klipem, a geometria,
        animacje i efekty z najbliższej chwili wewnątrz klipu."""
        tg = min(max(t, c.start), max(c.start, c.end - 1)) if extend else t
        x, y, rw, rh = clip_rect(seq, c, self.pool, tg)
        opacity = clip_opacity(c, tg) / 100.0
        rot = clip_rot(c, tg)
        mods = dict(anim_at(c, tg - c.start, {"w": seq.width, "h": seq.height, "rect": [x, y, rw, rh]}) or {})
        if "fx" in c.props:
            for k, v in VFX.transform_mods(c, tg - c.start, seq.width, seq.height, TICKS_PER_SECOND).items():
                mods[k] = mods.get(k, 1.0) * v if k == "scale" else mods.get(k, 0.0) + v
        if mods:
            s = float(mods.get("scale", 1.0))
            cx, cy = x + rw / 2 + mods.get("dx", 0.0), y + rh / 2 + mods.get("dy", 0.0)
            rw, rh = rw * s, rh * s
            x, y = cx - rw / 2, cy - rh / 2
            rot += float(mods.get("rot", 0.0))
            opacity *= max(0.0, min(1.0, float(mods.get("opacity", 1.0))))
        rect = QRectF(x, y, rw, rh)
        if opacity <= 0 or rw <= 0.5 or rh <= 0.5:
            return
        tint = VFX.flash_layers(c, tg - c.start, TICKS_PER_SECOND) if "fx" in c.props else []
        dim = float(c.props.get("dim", 0) or 0)
        if dim > 0:
            tint.append(("#000000", min(1.0, dim / 100.0)))
        p.save()
        if rot:
            cx, cy = x + rw / 2, y + rh / 2
            p.translate(cx, cy)
            p.rotate(rot)
            p.translate(-cx, -cy)
        p.setOpacity(opacity)
        try:
            if is_element(c):
                self._draw_element(p, c, rect, px, mods, tint, tg)
            else:
                self._draw_video(p, seq, c, track, t, rect, px, mods, slot, extend, tint, tg)
        finally:
            p.restore()

    def _draw_element(self, p: QPainter, c: Clip, rect: QRectF, px: float, mods: dict | None = None,
                      tint: list | None = None, tg: int | None = None) -> None:
        data = c.props.get("element") or {}
        mods = mods or {}
        w, h = rect.width() * px, rect.height() * px
        cta = c.props.get("cta")
        reveal = None if cta else mods.get("reveal")
        blur = float(mods.get("blur", 0.0)) * px
        glow = 0.0 if cta else float(mods.get("glow", 0.0))
        if glow > 0:                                  # poświata: rozmyta kopia pod napisem (neon)
            gimg, gx, gy = self.elements.render_anim(data, w, h, reveal, mods.get("reveal_mode", "chars"),
                                                     max(6.0, 0.06 * h))
            p.save()
            p.setOpacity(p.opacity() * min(1.0, glow))
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            p.drawImage(rect.adjusted(-gx / px, -gy / px, gx / px, gy / px), gimg)
            p.restore()
        if isinstance(cta, dict):                     # CTA: klatka animacji w chwili klipu (podgląd = eksport)
            tl = (tg if tg is not None else c.start) - c.start
            img, mx, my = self.cta.render(cta, tl / TICKS_PER_SECOND, (c.end - c.start) / TICKS_PER_SECOND, w, h)
            if blur >= 0.5:
                from studio_hd.video.elements import _blurred
                pad = int(math.ceil(blur * 2))
                img, mx, my = _blurred(img, blur, pad), mx + pad, my + pad
        elif reveal is None and blur < 0.5:
            img, mx, my = self.elements.render(data, w, h)
        else:
            img, mx, my = self.elements.render_anim(data, w, h, reveal, mods.get("reveal_mode", "chars"), blur)
        glitches = VFX.glitch_params(c, (tg if tg is not None else c.start) - c.start, TICKS_PER_SECOND) \
            if "fx" in c.props else []
        keyed = VFX.chroma_params(c, (tg if tg is not None else c.start) - c.start) if "fx" in c.props else []
        if glitches or tint or keyed:
            img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            for level, seed in glitches:
                arr = _qimage_array(img)
                g = VFX.glitch(arr, level, seed + VFX._seed(c))
                img = QImage(g.data, g.shape[1], g.shape[0], g.strides[0],
                             QImage.Format.Format_ARGB32_Premultiplied).copy()
            if keyed:                                 # kluczowanie obrazu (premultiplied – wszystkie kanały × alfa)
                arr, alpha = VFX.apply_chroma(c, _qimage_array(img), (tg if tg is not None else c.start) - c.start)
                if alpha is not None:
                    arr = (arr.astype(np.uint16) * alpha[..., None] // 255).astype(np.uint8)
                    img = QImage(arr.data, arr.shape[1], arr.shape[0], arr.strides[0],
                                 QImage.Format.Format_ARGB32_Premultiplied).copy()
            if tint:                                  # błysk / przyciemnienie tylko na pikselach napisu
                q = QPainter(img)
                q.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
                for color, alpha in tint:
                    col = QColor(color)
                    col.setAlphaF(max(0.0, min(1.0, alpha)))
                    q.fillRect(img.rect(), col)
                q.end()
        p.drawImage(rect.adjusted(-mx / px, -my / px, mx / px, my / px), img)

    def _draw_video(self, p: QPainter, seq: Sequence, c: Clip, track: Track, t: int, rect: QRectF, px: float,
                    mods: dict | None = None, slot: int = 0, extend: bool = False, tint: list | None = None,
                    tg: int | None = None) -> None:
        """Klip z pliku albo sekwencji zagnieżdżonej (etap 9 – ta sama geometria, kadr, maska, kolor i efekty)."""
        sub = ref = None
        if is_nested(c):
            sub = nested_seq(seq, c.media, self.pool)
            if sub is None:
                self._draw_missing(p, c.name or "?", rect)
                return
            dw, dh = sub.width, sub.height
        else:
            ref = self.pool.get(c.media)
            if ref is None or not ref.info.has_video:
                return
            dw, dh = ref.info.display_size
        tg = t if tg is None else tg
        mask, radius = str(vprop(c, "mask")), float(vprop(c, "radius"))
        if vprop(c, "shadow"):
            self._draw_shadow(p, c, rect, mask, radius, px)
        reader = None
        if sub is None:
            reader = None if ref.missing else self._reader(c, track, slot, ref,
                                                           ticks_to_s(TM.src_time(c, t, extend)), TM.is_reversed(c))
            if reader is None:
                self._draw_missing(p, ref.display_name, rect)
                return
        l, tp, r, b = crop_of(c, tg)
        vis_w, vis_h = max(0.02, 1 - l - r), max(0.02, 1 - tp - b)
        # dekodujemy tylko tyle pikseli, ile widać (kamerka z rogu kadru nie potrzebuje powiększonego 1080p)
        need = max(rect.width() * px / vis_w / dw, rect.height() * px / vis_h / dh)
        # skala zaokrąglona w górę do 1/16 – animowana skala (shake, zoom) nie zmienia rozmiaru dekodowania co
        # klatkę (każdy nowy rozmiar to nowy kontekst skalowania w PyAV i chybienie bufora klatek)
        s = min(1.0, math.ceil(need * 1.05 * 16) / 16)
        # szerokość po zmniejszeniu – wielokrotność 8: swscale przy innych szerokościach daje niepowtarzalne
        # piksele na krawędzi (różnice do ~60 między dwoma dekoderami), a podgląd musi = eksport
        if reader is not None and reader.info is not ref.info:
            # proxy: nie powiększamy go w swscale – dekodujemy najwyżej w jego rozmiarze, resztę skaluje malarz
            s = min(s, reader.info.display_size[0] / max(1, dw))
        fw = int(dw) if s >= 1.0 else max(8, int(round(dw * s / 8)) * 8)
        fh = max(2, int(round(dh * s / 2)) * 2)
        if sub is not None:
            # sekwencja zagnieżdżona: dokładnie w pikselach wyjścia – sama dobiera rozdzielczość dekodowania,
            # więc zapas (×1,05, 1/16) dałby drugie skalowanie i rozmyty obraz
            fit = min(1.0, need)
            fw, fh = max(2, int(round(dw * fit))), max(2, int(round(dh * fit)))
            arr = self._nested_frame(c, sub, TM.src_time(c, t, extend), fw, fh)
        else:
            arr = reader.frame(ticks_to_s(TM.src_time(c, t, extend)), fw, fh, backward=TM.is_reversed(c))
        ah, aw = arr.shape[:2]
        k_img = aw * vis_w / max(1e-6, rect.width())          # piksele klatki na piksel sekwencji
        vign: list = []
        if "color" in c.props:
            alpha = arr[..., 3].copy() if sub is not None else None
            arr, vign = VF.apply(arr, VF.color_list(c), k_img)
            if alpha is not None:                     # filtr ustawia alfę 255 – zagnieżdżona ma przezroczyste tło
                arr = np.ascontiguousarray(arr)
                arr[..., 3] = alpha
                np.minimum(arr[..., :3], alpha[..., None], out=arr[..., :3])   # spójność premultiplied
        key_alpha = None                              # kluczowanie koloru: alfa nakładana na końcu (po winiecie)
        if "fx" in c.props:
            for level, seed in VFX.glitch_params(c, tg - c.start, TICKS_PER_SECOND):
                arr = VFX.glitch(arr, level, seed + VFX._seed(c))
            arr, key_alpha = VFX.apply_chroma(c, arr, tg - c.start)
        fmt = QImage.Format.Format_ARGB32_Premultiplied if sub is not None else QImage.Format.Format_ARGB32
        qimg = QImage(arr.data, aw, ah, arr.strides[0], fmt)
        blur = float((mods or {}).get("blur", 0.0)) * px
        if blur >= 1.0:                               # tanie rozmycie: pomniejszenie i powiększenie przy rysowaniu
            k = 1.0 / (1.0 + blur / 3.0)
            qimg = qimg.scaled(max(2, int(aw * k)), max(2, int(ah * k)), Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            ah, aw = qimg.height(), qimg.width()
        src = QRectF(l * aw, tp * ah, vis_w * aw, vis_h * ah)
        aimg = None
        if key_alpha is not None:
            aimg = QImage(key_alpha.data, key_alpha.shape[1], key_alpha.shape[0], key_alpha.strides[0],
                          QImage.Format.Format_Alpha8)
            if blur >= 1.0:
                aimg = aimg.scaled(aw, ah, Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            asrc = QRectF(l * aimg.width(), tp * aimg.height(), vis_w * aimg.width(), vis_h * aimg.height())
        if mask == "none" and aimg is None:
            p.drawImage(rect, qimg, src)
            if vign or tint:
                self._overlay(p, rect, vign, tint)
        else:
            # maska z wygładzoną krawędzią: obraz w buforze, potem DestinationIn z kształtem maski
            dev_w, dev_h = max(1, math.ceil(rect.width() * px)), max(1, math.ceil(rect.height() * px))
            tmp = QImage(dev_w, dev_h, QImage.Format.Format_ARGB32_Premultiplied)
            tmp.fill(Qt.GlobalColor.transparent)
            q = QPainter(tmp)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            q.drawImage(QRectF(0, 0, dev_w, dev_h), qimg, src)
            if vign or tint:
                self._overlay(q, QRectF(0, 0, dev_w, dev_h), vign, tint)
            q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            if aimg is not None:                      # kluczowanie: alfa z odległości od koloru tła
                q.drawImage(QRectF(0, 0, dev_w, dev_h), aimg, asrc)
            if mask != "none":
                # DestinationIn działa tylko tam, gdzie się rysuje – dlatego cała maska jako obraz (poza kształtem 0)
                m = QImage(dev_w, dev_h, QImage.Format.Format_ARGB32_Premultiplied)
                m.fill(Qt.GlobalColor.transparent)
                mp = QPainter(m)
                mp.setRenderHint(QPainter.RenderHint.Antialiasing)
                mp.fillPath(mask_path(QRectF(0, 0, dev_w, dev_h), mask, radius * px), QColor(0, 0, 0))
                mp.end()
                q.drawImage(0, 0, m)
            q.end()
            p.drawImage(rect, tmp)
        bw = float(vprop(c, "border_width"))
        if bw > 0:
            pen = QPen(QColor(str(vprop(c, "border_color"))), bw)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(mask_path(rect, mask, radius))

    def _nested_frame(self, c: Clip, sub: Sequence, ts: int, fw: int, fh: int) -> np.ndarray:
        """Klatka sekwencji zagnieżdżonej w chwili ``ts`` (jej czas) jako tablica BGRA (premultiplied)."""
        ns = self._ns
        self._ns = f"{ns}/{c.uid}"
        try:
            img = self.render(sub, ts, size=(fw, fh), transparent=True)
        finally:
            self._ns = ns
        return _qimage_array(img)

    @staticmethod
    def _overlay(p: QPainter, rect: QRectF, vign: list, tint: list) -> None:
        """Winieta (mnożenie przez maskę) i warstwy koloru (błysk, przyciemnienie) na prostokącie obrazu."""
        p.save()
        if vign:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
            for amount, size in vign:
                p.drawImage(rect, VF.vignette_mask(amount, size))
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        for color, alpha in tint:
            col = QColor(color)
            col.setAlphaF(max(0.0, min(1.0, alpha)))
            p.fillRect(rect, col)
        p.restore()

    def _draw_shadow(self, p: QPainter, c: Clip, rect: QRectF, mask: str, radius: float, px: float) -> None:
        blur = float(vprop(c, "shadow_blur"))
        color = QColor(str(vprop(c, "shadow_color")))
        color.setAlphaF(max(0.0, min(1.0, float(vprop(c, "shadow_opacity")) / 100)))
        dev_w, dev_h = max(1, int(round(rect.width() * px))), max(1, int(round(rect.height() * px)))
        m = math.ceil(blur * px * 2.5) + 2
        key = (mask, dev_w, dev_h, round(radius * px, 1), round(blur * px, 1), color.rgba())
        img = self._shadows.get(key)
        if img is None:
            from studio_hd.core.imaging import blurred_shadow
            base = QImage(dev_w + 2 * m, dev_h + 2 * m, QImage.Format.Format_ARGB32_Premultiplied)
            base.fill(Qt.GlobalColor.transparent)
            q = QPainter(base)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            q.fillPath(mask_path(QRectF(m, m, dev_w, dev_h), mask, radius * px), QColor(0, 0, 0))
            q.end()
            img = blurred_shadow(base, blur * px / 2.0, color)
            self._shadows.put(key, img)
        dx, dy = float(vprop(c, "shadow_dx")), float(vprop(c, "shadow_dy"))
        p.drawImage(rect.adjusted(-m / px, -m / px, m / px, m / px).translated(dx, dy), img)

    @staticmethod
    def _draw_missing(p: QPainter, name: str, rect: QRectF) -> None:
        p.fillRect(rect, QColor(40, 20, 24))
        p.setPen(QColor(255, 120, 120))
        f = QFont()
        f.setPixelSize(max(10, int(rect.height() // 18)))
        p.setFont(f)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, tr("Brak pliku") + "\n" + name)


class AudioMixer:
    """Miks ścieżek audio do float32 stereo. Jeden obiekt na wątek.

    Kolejność dla klipu: odczyt (z prędkością) → odszumianie (gotowy plik z cache, mieszany z oryginałem wg siły)
    → głośność × obwiednia × wejście/wyjście → panorama → suma ścieżki → głośność ścieżki → ściszanie muzyki pod
    głosem → suma. Wszystko liczone od bezwzględnych numerów próbek, więc wynik nie zależy od podziału na porcje.
    """

    def __init__(self, pool: MediaPool, rate: int = 48000):
        self.pool = pool
        self.rate = rate
        self.readers = ReaderPool(lambda path, pos, r: AudioReader(path, pos, r))
        self.levels: dict[str, tuple[float, float]] = {}    # uid ścieżki / "master" → (szczyt, RMS) ostatniej porcji
        self._vad: dict[int, float] = {}                     # okno 10 ms → głos (1/0) – cache dla ściszania muzyki
        self._vad_seq: Sequence | None = None
        self._dn_ready: dict[tuple, float | str] = {}        # (sygnatura, ścieżka) → plik albo czas sprawdzenia
        self._missing: dict[str, tuple[bool, float]] = {}    # uid medium → (brak pliku, czas sprawdzenia)
        self.meter = True                                    # poziomy dla wskaźników (eksport ich nie potrzebuje)
        self._xf: dict = {}                                  # okna przenikania dźwięku (przejścia obrazu)
        self._xf_seq: Sequence | None = None
        self._xf_margin = 0
        self._children: dict[str, "AudioMixer"] = {}         # miksery sekwencji zagnieżdżonych (uid klipu)
        self._depth = 0

    def close(self) -> None:
        self.readers.close()
        for m in self._children.values():
            m.close()
        self._children.clear()

    def ticks_per_sample(self) -> float:
        return TICKS_PER_SECOND / self.rate

    def mix(self, seq: Sequence, start: int, n: int, solo: set[str] | None = None, clip: bool = True,
            mute: set[str] | None = None) -> np.ndarray:
        """``n`` próbek od próbki ``start`` sekwencji (próbka 0 = początek osi). ``clip=False`` – bez obcinania do ±1
        (eksport z normalizacją obcina dopiero po ograniczniku). ``mute`` – ścieżki wyciszone tylko w tym miksie
        (podgląd w trakcie nagrywania głosu, etap 28)."""
        out = np.zeros((n, 2), np.float32)
        tracks = seq.tracks_of("audio")
        solo_set = set(solo or ()) | {t.uid for t in tracks if t.solo}
        levels: dict[str, tuple[float, float]] = {}
        duck = None
        for track in tracks:
            if track.muted or (mute and track.uid in mute) or (solo_set and track.uid not in solo_set):
                continue
            buf = self._track_mix(seq, track, start, n)
            if buf is None:
                continue
            if track.music and not track.voice:
                if duck is None:
                    duck = self._duck(seq, start, n)
                if duck is not False:
                    buf *= duck[:, None]
            if self.meter:
                levels[track.uid] = _level(buf)
            out += buf
        if self.meter:
            levels["master"] = _level(out)
            self.levels = levels
        if clip:
            np.clip(out, -1.0, 1.0, out=out)
        return out

    # ------------------------------------------------------------------ ścieżka i klip
    def _track_mix(self, seq: Sequence, track: Track, start: int, n: int, ns: str = "") -> np.ndarray | None:
        """Suma klipów jednej ścieżki (z głośnością ścieżki); None – nic nie gra w tym fragmencie."""
        tps = self.ticks_per_sample()
        end = start + n
        buf = None
        xf = self._xfades(seq)
        ix = track.index()                        # kopia zamrożona: tylko klipy w pobliżu porcji (indeks czasu)
        pad = self._xf_margin + 2 * int(tps)
        clips = track.clips if ix is None else ix.overlapping(int(start * tps) - pad, int(end * tps) + pad)
        for c in clips:
            if not c.enabled or c.audio_track is None:
                continue
            cs, ce = int(round(c.start / tps)), int(round(c.end / tps))
            win = xf.get(c.link) if c.link else None
            head = tail = None
            if win:                                   # przejście obrazu: dźwięk gra dalej / wcześniej i się przenika
                if "head" in win:
                    head = (int(round(win["head"][0] / tps)), int(round(win["head"][1] / tps)))
                if "tail" in win:
                    tail = (int(round(win["tail"][0] / tps)), int(round(win["tail"][1] / tps)))
            es = min(cs, head[0]) if head else cs
            ee = max(ce, tail[1]) if tail else ce
            lo, hi = max(start, es), min(end, ee)
            if lo >= hi or c.props.get("muted") or TM.is_freeze(c):      # stopklatka: cisza
                continue
            slot = int(win.get("slot", 0)) if win else 0
            chunk = self._clip_samples(c, track, lo - cs, hi - lo, ce - cs, tps, ns, slot,
                                       head is not None, tail is not None, seq)
            if chunk is None:
                continue
            if head or tail:
                pos = np.arange(lo, hi, dtype=np.float64)
                g = np.ones(hi - lo, np.float64)
                if head and head[1] > head[0]:
                    x = np.clip((pos - head[0]) / (head[1] - head[0]), 0.0, 1.0)
                    g *= np.sin(0.5 * np.pi * x)
                if tail and tail[1] > tail[0]:
                    x = np.clip((pos - tail[0]) / (tail[1] - tail[0]), 0.0, 1.0)
                    g *= np.cos(0.5 * np.pi * x)
                chunk = chunk * g.astype(np.float32)[:, None]
            if buf is None:
                buf = np.zeros((n, 2), np.float32)
            buf[lo - start:hi - start] += chunk
        if buf is not None and track.volume != 1.0:
            buf *= np.float32(track.volume)
        return buf

    def _xfades(self, seq: Sequence) -> dict:
        """Okna przenikania dźwięku z przejść obrazu (``transitions.xfade_windows``) – liczone raz na kopię
        sekwencji."""
        if seq is not self._xf_seq:
            self._xf, self._xf_seq = TR.xfade_windows(seq), seq
            # o ile okno przejścia wydłuża klip dźwięku poza jego brzeg (zapas zapytania do indeksu czasu)
            self._xf_margin = max((b - a for w in self._xf.values() for k in ("head", "tail") if k in w
                                   for a, b in [w[k]]), default=0)
        return self._xf

    def _nested_samples(self, seq: Sequence, c: Clip, rel0: int, n: int, tps: float, ns: str):
        """Miks sekwencji zagnieżdżonej dla klipu dźwięku sekwencji (bez obcinania – robi to miks główny)."""
        sub = nested_seq(seq, c.media, self.pool)
        if sub is None or self._depth >= MAX_NEST_DEPTH or sub.uid == seq.uid:
            return None
        key = ns + "/" + c.uid
        child = self._children.get(key)
        if child is None:
            child = self._children[key] = AudioMixer(self.pool, self.rate)
            child.meter = False
            child._depth = self._depth + 1
        if TM.is_retimed(c):                         # etap 35: prędkość klipu sekwencji – jak klip z pliku
            return self._retimed(_MixReader(child, sub), c, rel0, n, tps)
        return child.mix(sub, int(round(c.src_in / tps)) + rel0, n, clip=False)

    def _clip_samples(self, c: Clip, track: Track, rel0: int, n: int, dur: int, tps: float, ns: str = "",
                      slot: int = 0, ext_head: bool = False, ext_tail: bool = False, seq: Sequence | None = None):
        if c.stream == SEQ_AUDIO:
            chunk = self._nested_samples(seq, c, rel0, n, tps, ns) if seq is not None else None
            if chunk is None:
                return None
            # brzeg klipu = brzeg sekwencji: jej klipy mają już własne wygaszenia (bez podwójnego)
            sub = nested_seq(seq, c.media, self.pool)
            return self._clip_gain(c, chunk, rel0, n, dur, tps, ext_head or c.src_in <= 0,
                                   ext_tail or (sub is not None and c.src_out >= sub.duration))
        ref = self.pool.get(c.media)
        if ref is None or not ref.info.has_audio or self._is_missing(ref):
            return None
        reader = self.readers.get((ns, c.media, c.audio_track, track.uid, slot), ref.path, c.audio_track, self.rate)
        if reader is None:
            return None
        chunk = self._read(reader, c, rel0, n, tps)
        strength = float(c.props.get("denoise", 0) or 0)
        if strength > 0:
            dn_path = self._denoised(ref, c.audio_track)
            if dn_path:
                dr = self.readers.get((ns + "dn", c.media, c.audio_track, track.uid, slot), dn_path, 0, self.rate)
                if dr is not None:
                    dn = self._read(dr, c, rel0, n, tps)
                    chunk = chunk + np.float32(min(1.0, strength)) * (dn - chunk)
        return self._clip_gain(c, chunk, rel0, n, dur, tps, ext_head, ext_tail)

    def _clip_gain(self, c: Clip, chunk: np.ndarray, rel0: int, n: int, dur: int, tps: float, ext_head: bool,
                   ext_tail: bool) -> np.ndarray:
        """Głośność × obwiednia × wejście/wyjście × panorama + krótkie wygaszenia brzegów."""
        vol = float(c.props.get("volume", 1.0))
        norm = AFX.db_to_gain(float(c.props.get("gain_norm", 0.0) or 0.0))
        if KF.has_kf(c, "volume"):
            g = AFX.envelope(c, rel0, n, tps, vol)
            if norm != 1.0:
                g = g * np.float32(norm)
            chunk = chunk * g[:, None]
        elif vol * norm != 1.0:
            chunk = chunk * np.float32(vol * norm)
        fi, fo = AFX.fade_ticks(c)
        if fi or fo:
            rel = np.arange(rel0, rel0 + n, dtype=np.int64)
            fg = AFX.fade_gain(rel, dur, int(round(fi / tps)), int(round(fo / tps)))
            if fg is not None:
                chunk = chunk * fg[:, None]
        pan = float(c.props.get("pan", 0.0) or 0.0)
        if pan:
            gl, gr = AFX.pan_gains(pan)
            chunk = chunk * np.array([gl, gr], np.float32)[None, :]
        chunk = np.ascontiguousarray(chunk, np.float32)
        # brzeg z przejściem nie dostaje krótkiego wyciszenia – zastępuje je przenikanie
        _edge_fades(chunk, 1 << 40 if ext_head else rel0, 1 << 40 if ext_tail else dur - (rel0 + n))
        return chunk

    def _read(self, reader, c: Clip, rel0: int, n: int, tps: float) -> np.ndarray:
        if TM.is_retimed(c):
            return self._retimed(reader, c, rel0, n, tps)
        return reader.read(int(round(c.src_in / tps)) + rel0, n)

    def _is_missing(self, ref) -> bool:
        """Brak pliku – sprawdzany najwyżej raz na sekundę (stat na dysku przy każdej porcji 20 ms kosztuje)."""
        now = time.perf_counter()
        v = self._missing.get(ref.uid)
        if v is None or now - v[1] > 1.0:
            v = self._missing[ref.uid] = (ref.missing, now)
        return v[0]

    def _denoised(self, ref, track: int) -> str | None:
        """Plik odszumiony z cache, gdy już gotowy (sprawdzany najwyżej co 0,5 s – wątek dźwięku nie czeka)."""
        key = (ref.signature, track)
        v = self._dn_ready.get(key)
        if isinstance(v, str):
            return v
        now = time.perf_counter()
        if v is not None and now - v < 0.5:
            return None
        p = AFX.denoise_path(ref.signature, track)
        if p.exists():
            self._dn_ready[key] = str(p)
            return str(p)
        self._dn_ready[key] = now
        return None

    # ------------------------------------------------------------------ ściszanie muzyki pod głosem
    def _duck(self, seq: Sequence, start: int, n: int):
        """Wzmocnienie ścieżek muzyki dla próbek porcji (False – brak ścieżek głosu)."""
        voices = [t for t in seq.tracks_of("audio") if t.voice and not t.muted and not t.music]
        if not voices:
            return False
        if seq is not self._vad_seq:                  # nowa kopia sekwencji (edycja) – głos liczony od nowa
            self._vad, self._vad_seq = {}, seq
        win, att, rel = AFX.vad_windows(self.rate)
        k_lo = start // win - 1                        # okna, których środki obejmują porcję
        k_hi = (start + n - 1) // win + 1
        need = range(k_lo - rel, k_hi + att + 1)
        missing = [k for k in need if k not in self._vad]
        if missing:
            a, b = missing[0], missing[-1] + 1
            v = np.zeros(((b - a) * win, 2), np.float32)
            for t in voices:
                buf = self._track_mix(seq, t, a * win, (b - a) * win, ns="vad")
                if buf is not None:
                    v += buf
            for k, on in zip(range(a, b), AFX.voice_activity(v, win)):
                self._vad[k] = float(on)
            if len(self._vad) > 200_000:               # ok. 30 min – stare okna precz
                self._vad = {k: x for k, x in self._vad.items() if k_lo - 6000 <= k <= k_hi + 6000}
        act = np.array([self._vad[k] for k in need], np.float32)
        g = AFX.duck_gain(AFX.duck_envelope(act, att, rel))      # okna k_lo..k_hi
        centers = (np.arange(k_lo, k_hi + 1, dtype=np.float64) + 0.5) * win
        pos = np.arange(start, start + n, dtype=np.float64)
        return np.interp(pos, centers, g.astype(np.float64)).astype(np.float32)

    def _retimed(self, reader, c: Clip, rel0: int, n: int, tps: float) -> np.ndarray:
        """Próbki klipu z prędkością ≠ 1 / odwróconego: przepróbkowanie liniowe (wysokość zmienia się jak
        przy przyspieszonej taśmie), przy przyspieszaniu z wygładzeniem."""
        sp = TM.speed(c)
        pos = (rel0 + np.arange(n, dtype=np.float64)) * sp
        if TM.is_reversed(c):
            src = (c.src_out / tps - 1.0) - pos
        else:
            src = c.src_in / tps + pos
        width = int(round(sp)) if sp > 1.25 else 1
        a = int(np.floor(src.min())) - 1 - width       # zapas na wygładzenie – wynik nie zależy od porcji
        b = int(np.ceil(src.max())) + 2 + width
        if TM.is_reversed(c):
            a2 = max(0, a - self.rate // 4)           # zapas wstecz: następny blok trafi do bufora czytnika
            raw = reader.read(a2, b - a2)[a - a2:] if a >= 0 else reader.read(a, b - a)
        else:
            raw = reader.read(a, b - a)
        if width > 1:
            raw = _smooth(raw, width)
        idx = src - a
        xs = np.arange(len(raw), dtype=np.float64)
        outp = np.empty((n, 2), np.float32)
        outp[:, 0] = np.interp(idx, xs, raw[:, 0])
        outp[:, 1] = np.interp(idx, xs, raw[:, 1])
        return outp


class _MixReader:
    """Miks sekwencji zagnieżdżonej jako „czytnik” próbek (``read(start, n)``) – do przepróbkowania przy
    prędkości ≠ 1 (``AudioMixer._retimed``). Przed początkiem sekwencji – cisza."""

    def __init__(self, mixer: "AudioMixer", seq: Sequence):
        self.mixer, self.seq = mixer, seq

    def read(self, start: int, n: int) -> np.ndarray:
        out = np.zeros((max(0, n), 2), np.float32)
        lead = min(n, max(0, -start))
        if n - lead > 0:
            out[lead:] = self.mixer.mix(self.seq, start + lead, n - lead, clip=False)
        return out


def _level(buf: np.ndarray) -> tuple[float, float]:
    """(szczyt, RMS) porcji – do wskaźników poziomu."""
    if not len(buf):
        return 0.0, 0.0
    return float(np.max(np.abs(buf))), float(np.sqrt(np.mean(np.square(buf, dtype=np.float32))))


def _smooth(x: np.ndarray, width: int) -> np.ndarray:
    """Średnia ruchoma (filtr przed zmniejszeniem częstotliwości przy przyspieszeniu – mniej zgrzytów)."""
    if width <= 1 or len(x) < width:
        return x
    cs = np.cumsum(np.vstack([np.zeros((1, x.shape[1]), np.float64), x.astype(np.float64)]), axis=0)
    y = (cs[width:] - cs[:-width]) / width
    pad_l = (width - 1) // 2
    return np.vstack([np.repeat(y[:1], pad_l, 0), y, np.repeat(y[-1:], width - 1 - pad_l, 0)]).astype(np.float32)


def _edge_fades(chunk: np.ndarray, from_clip_start: int, to_clip_end: int) -> None:
    """Krótkie wejście/wyjście głośności na krawędziach klipu (w miejscu)."""
    n = len(chunk)
    if from_clip_start < FADE_SAMPLES:
        k = min(n, FADE_SAMPLES - from_clip_start)
        ramp = (np.arange(from_clip_start, from_clip_start + k, dtype=np.float32) / FADE_SAMPLES)[:, None]
        chunk[:k] *= ramp
    if to_clip_end < FADE_SAMPLES:
        k = min(n, FADE_SAMPLES - to_clip_end)
        ramp = (np.arange(to_clip_end + k - 1, to_clip_end - 1, -1, dtype=np.float32) / FADE_SAMPLES)[:, None]
        chunk[n - k:] *= ramp
