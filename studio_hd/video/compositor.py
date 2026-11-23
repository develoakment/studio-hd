"""Składanie klatki podglądu i miks dźwięku sekwencji w danej chwili.

Kolejność obrazu: ścieżki wideo od „Wideo 1” (spód) w górę, potem ścieżki nakładek.
Każdy klip ma prostokąt w kadrze, obrót, kadr źródła, krycie, maskę, obrys i cień (``video/transform.py``);
bez ustawień klip wideo jest wpisany w kadr (czarne pasy), a element ma swój naturalny rozmiar.
Etap 5: wartości z klatek kluczowych w chwili t (``keyframes``), animacje wejścia/wyjścia (``presets``)
i czas źródła z prędkością / stopklatką / odwróceniem (``timemap``).
"""
from __future__ import annotations

import math
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen

from studio_hd.i18n import tr
from studio_hd.video import keyframes as KF
from studio_hd.video import timemap as TM
from studio_hd.video.decoder import AudioReader, ReaderPool, VideoReader
from studio_hd.video.elements import ElementRenderer
from studio_hd.video.presets import anim_at
from studio_hd.video.timeline import TICKS_PER_SECOND, Clip, MediaPool, Sequence, Track, ticks_to_s
from studio_hd.video.transform import (clip_opacity, clip_rect, clip_rot, crop_of, is_element, is_identity,
                                       visible_at, vprop)

FADE_SAMPLES = 96          # 2 ms przy 48 kHz – bez trzasków na cięciach
SHADOW_CACHE = 16


def visual_tracks(seq: Sequence) -> list[Track]:
    """Ścieżki obrazu od spodu do wierzchu."""
    return seq.tracks_of("video") + seq.tracks_of("overlay")


def clip_at(track: Track, t: int) -> Clip | None:
    for c in track.clips:
        if c.enabled and c.start <= t < c.end:
            return c
    return None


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
        self.readers = ReaderPool(lambda path, info: VideoReader(path, info, interp))
        self.elements = ElementRenderer()
        self._shadows: OrderedDict = OrderedDict()

    def close(self) -> None:
        self.readers.close()

    def render(self, seq: Sequence, t: int, scale: float = 1.0, size: tuple[int, int] | None = None) -> QImage:
        w, h = size or preview_size(seq, scale)
        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(QColor(0, 0, 0))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sx, sy = w / seq.width, h / seq.height
        p.scale(sx, sy)
        try:
            for track, c in visible_at(seq, t):
                self._draw_clip(p, seq, c, track, t, max(sx, sy))
        finally:
            p.end()
        return img

    def direct_frame(self, seq: Sequence, t: int, size: tuple[int, int]):
        """Klatka z pliku bez składania – gdy jedyny widoczny klip wypełnia kadr 1:1 (zwykły film z gry z cięciami).

        Eksport pomija wtedy konwersję YUV→RGB→YUV (ok. 8 ms na klatkę 1080p). None = trzeba składać.
        """
        vis = visible_at(seq, t)
        if len(vis) != 1:
            return None
        track, c = vis[0]
        if not is_identity(seq, c, self.pool):
            return None
        ref = self.pool.get(c.media)
        if ref is None or ref.missing or not ref.info.has_video or ref.info.rotation % 360:
            return None
        if (ref.info.width, ref.info.height) != tuple(size) or ref.info.color_space != "bt709":
            return None
        reader = self.readers.get((c.media, track.uid), ref.path, ref.info)
        if reader is None:
            return None
        fr = reader.av_frame(ticks_to_s(TM.src_time(c, t)))
        if int(getattr(fr, "color_range", 1) or 1) == 2 or fr.format.name not in ("yuv420p", "nv12", "yuvj420p"):
            return None                                   # pełny zakres / inny format – bezpieczniej przez RGB
        return fr

    # ------------------------------------------------------------------ klip
    def _draw_clip(self, p: QPainter, seq: Sequence, c: Clip, track: Track, t: int, px: float) -> None:
        x, y, rw, rh = clip_rect(seq, c, self.pool, t)
        opacity = clip_opacity(c, t) / 100.0
        rot = clip_rot(c, t)
        mods = anim_at(c, t - c.start, {"w": seq.width, "h": seq.height, "rect": [x, y, rw, rh]})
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
        p.save()
        if rot:
            cx, cy = x + rw / 2, y + rh / 2
            p.translate(cx, cy)
            p.rotate(rot)
            p.translate(-cx, -cy)
        p.setOpacity(opacity)
        try:
            if is_element(c):
                self._draw_element(p, c, rect, px, mods)
            else:
                self._draw_video(p, c, track, t, rect, px, mods)
        finally:
            p.restore()

    def _draw_element(self, p: QPainter, c: Clip, rect: QRectF, px: float, mods: dict | None = None) -> None:
        data = c.props.get("element") or {}
        mods = mods or {}
        w, h = rect.width() * px, rect.height() * px
        reveal = mods.get("reveal")
        blur = float(mods.get("blur", 0.0)) * px
        glow = float(mods.get("glow", 0.0))
        if glow > 0:                                  # poświata: rozmyta kopia pod napisem (neon)
            gimg, gx, gy = self.elements.render_anim(data, w, h, reveal, mods.get("reveal_mode", "chars"),
                                                     max(6.0, 0.06 * h))
            p.save()
            p.setOpacity(p.opacity() * min(1.0, glow))
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            p.drawImage(rect.adjusted(-gx / px, -gy / px, gx / px, gy / px), gimg)
            p.restore()
        if reveal is None and blur < 0.5:
            img, mx, my = self.elements.render(data, w, h)
        else:
            img, mx, my = self.elements.render_anim(data, w, h, reveal, mods.get("reveal_mode", "chars"), blur)
        p.drawImage(rect.adjusted(-mx / px, -my / px, mx / px, my / px), img)

    def _draw_video(self, p: QPainter, c: Clip, track: Track, t: int, rect: QRectF, px: float,
                    mods: dict | None = None) -> None:
        ref = self.pool.get(c.media)
        if ref is None or not ref.info.has_video:
            return
        mask, radius = str(vprop(c, "mask")), float(vprop(c, "radius"))
        if vprop(c, "shadow"):
            self._draw_shadow(p, c, rect, mask, radius, px)
        reader = None if ref.missing else self.readers.get((c.media, track.uid), ref.path, ref.info)
        if reader is None:
            self._draw_missing(p, ref.display_name, rect)
            return
        l, tp, r, b = crop_of(c, t)
        dw, dh = ref.info.display_size
        vis_w, vis_h = max(0.02, 1 - l - r), max(0.02, 1 - tp - b)
        # dekodujemy tylko tyle pikseli, ile widać (kamerka z rogu kadru nie potrzebuje powiększonego 1080p)
        need = max(rect.width() * px / vis_w / dw, rect.height() * px / vis_h / dh)
        s = min(1.0, need * 1.05)
        fw, fh = max(2, int(round(dw * s / 2)) * 2), max(2, int(round(dh * s / 2)) * 2)
        arr = reader.frame(ticks_to_s(TM.src_time(c, t)), fw, fh, backward=TM.is_reversed(c))
        ah, aw = arr.shape[:2]
        qimg = QImage(arr.data, aw, ah, arr.strides[0], QImage.Format.Format_ARGB32)
        blur = float((mods or {}).get("blur", 0.0)) * px
        if blur >= 1.0:                               # tanie rozmycie: pomniejszenie i powiększenie przy rysowaniu
            k = 1.0 / (1.0 + blur / 3.0)
            qimg = qimg.scaled(max(2, int(aw * k)), max(2, int(ah * k)), Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            ah, aw = qimg.height(), qimg.width()
        src = QRectF(l * aw, tp * ah, vis_w * aw, vis_h * ah)
        if mask == "none":
            p.drawImage(rect, qimg, src)
        else:
            # maska z wygładzoną krawędzią: obraz w buforze, potem DestinationIn z kształtem maski
            dev_w, dev_h = max(1, math.ceil(rect.width() * px)), max(1, math.ceil(rect.height() * px))
            tmp = QImage(dev_w, dev_h, QImage.Format.Format_ARGB32_Premultiplied)
            tmp.fill(Qt.GlobalColor.transparent)
            q = QPainter(tmp)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            q.drawImage(QRectF(0, 0, dev_w, dev_h), qimg, src)
            # DestinationIn działa tylko tam, gdzie się rysuje – dlatego cała maska jako obraz (poza kształtem 0)
            m = QImage(dev_w, dev_h, QImage.Format.Format_ARGB32_Premultiplied)
            m.fill(Qt.GlobalColor.transparent)
            mp = QPainter(m)
            mp.setRenderHint(QPainter.RenderHint.Antialiasing)
            mp.fillPath(mask_path(QRectF(0, 0, dev_w, dev_h), mask, radius * px), QColor(0, 0, 0))
            mp.end()
            q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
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
            self._shadows[key] = img
            while len(self._shadows) > SHADOW_CACHE:
                self._shadows.popitem(last=False)
        else:
            self._shadows.move_to_end(key)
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
    """Miks wszystkich niewyciszonych ścieżek audio do float32 stereo. Jeden obiekt na wątek."""

    def __init__(self, pool: MediaPool, rate: int = 48000):
        self.pool = pool
        self.rate = rate
        self.readers = ReaderPool(lambda path, pos, r: AudioReader(path, pos, r))

    def close(self) -> None:
        self.readers.close()

    def ticks_per_sample(self) -> float:
        return TICKS_PER_SECOND / self.rate

    def mix(self, seq: Sequence, start: int, n: int, solo: set[str] | None = None) -> np.ndarray:
        """``n`` próbek od próbki ``start`` sekwencji (próbka 0 = początek osi)."""
        out = np.zeros((n, 2), np.float32)
        tps = self.ticks_per_sample()
        end = start + n
        for track in seq.tracks_of("audio"):
            if track.muted or (solo and track.uid not in solo):
                continue
            for c in track.clips:
                if not c.enabled or c.audio_track is None:
                    continue
                cs, ce = int(round(c.start / tps)), int(round(c.end / tps))
                lo, hi = max(start, cs), min(end, ce)
                if lo >= hi:
                    continue
                if c.props.get("muted") or TM.is_freeze(c):      # stopklatka: cisza
                    continue
                ref = self.pool.get(c.media)
                if ref is None or ref.missing or not ref.info.has_audio:
                    continue
                reader = self.readers.get((c.media, c.audio_track, track.uid), ref.path, c.audio_track, self.rate)
                if reader is None:
                    continue
                if TM.is_retimed(c):
                    chunk = self._retimed(reader, c, lo - cs, hi - lo, tps)
                else:
                    src = int(round(c.src_in / tps)) + (lo - cs)
                    chunk = reader.read(src, hi - lo)
                gain = float(c.props.get("volume", 1.0))
                if KF.has_kf(c, "volume"):
                    rel = (np.arange(lo - cs, hi - cs, dtype=np.float64) * tps)
                    chunk = chunk * (KF.values_at(c, "volume", rel, gain)[:, None])
                elif gain != 1.0:
                    chunk = chunk * gain
                _edge_fades(chunk, lo - cs, ce - hi)
                out[lo - start:hi - start] += chunk
        np.clip(out, -1.0, 1.0, out=out)
        return out

    def _retimed(self, reader, c: Clip, rel0: int, n: int, tps: float) -> np.ndarray:
        """Próbki klipu z prędkością ≠ 1 / odwróconego: przepróbkowanie liniowe (wysokość zmienia się jak
        przy przyspieszonej taśmie), przy przyspieszaniu z wygładzeniem."""
        sp = TM.speed(c)
        pos = (rel0 + np.arange(n, dtype=np.float64)) * sp
        if TM.is_reversed(c):
            src = (c.src_out / tps - 1.0) - pos
        else:
            src = c.src_in / tps + pos
        a = int(np.floor(src.min())) - 1
        b = int(np.ceil(src.max())) + 2
        if TM.is_reversed(c):
            a2 = max(0, a - self.rate // 4)           # zapas wstecz: następny blok trafi do bufora czytnika
            raw = reader.read(a2, b - a2)[a - a2:] if a >= 0 else reader.read(a, b - a)
        else:
            raw = reader.read(a, b - a)
        if sp > 1.25:
            raw = _smooth(raw, int(round(sp)))
        idx = src - a
        xs = np.arange(len(raw), dtype=np.float64)
        outp = np.empty((n, 2), np.float32)
        outp[:, 0] = np.interp(idx, xs, raw[:, 0])
        outp[:, 1] = np.interp(idx, xs, raw[:, 1])
        return outp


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
