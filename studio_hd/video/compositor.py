"""Składanie klatki podglądu i miks dźwięku sekwencji w danej chwili.

Kolejność obrazu: ścieżki wideo od „Wideo 1” (spód) w górę, potem ścieżki nakładek.
Na etapie 2 klip jest dopasowany do kadru z zachowaniem proporcji (czarne pasy); kadrowanie,
pozycja i skala klipu dochodzą w etapie 4 (``clip.props``).
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter

from studio_hd.i18n import tr
from studio_hd.video.decoder import AudioReader, ReaderPool, VideoReader
from studio_hd.video.timeline import TICKS_PER_SECOND, Clip, MediaPool, Sequence, Track, ticks_to_s

FADE_SAMPLES = 96          # 2 ms przy 48 kHz – bez trzasków na cięciach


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


class Compositor:
    """Renderuje klatki sekwencji. Jeden obiekt na wątek (czytniki nie są współdzielone)."""

    def __init__(self, pool: MediaPool, export: bool = False):
        self.pool = pool
        interp = "BICUBIC" if export else "BILINEAR"       # eksport: ostrzejsze skalowanie, podgląd: szybsze
        self.readers = ReaderPool(lambda path, info: VideoReader(path, info, interp))

    def close(self) -> None:
        self.readers.close()

    def render(self, seq: Sequence, t: int, scale: float = 1.0, size: tuple[int, int] | None = None) -> QImage:
        w, h = size or preview_size(seq, scale)
        img = QImage(w, h, QImage.Format.Format_RGB32)
        img.fill(QColor(0, 0, 0))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        try:
            for track in visual_tracks(seq):
                if track.hidden:
                    continue
                c = clip_at(track, t)
                if c is None:
                    continue
                self._draw_clip(p, seq, c, track, t, w, h)
        finally:
            p.end()
        return img

    def direct_frame(self, seq: Sequence, t: int, size: tuple[int, int]):
        """Klatka z pliku bez składania – gdy jedyny widoczny klip wypełnia kadr 1:1 (zwykły film z gry z cięciami).

        Eksport pomija wtedy konwersję YUV→RGB→YUV (ok. 8 ms na klatkę 1080p). None = trzeba składać.
        """
        found = None
        for track in visual_tracks(seq):
            if track.hidden:
                continue
            c = clip_at(track, t)
            if c is None:
                continue
            if found is not None:
                return None
            found = (c, track)
        if found is None:
            return None
        c, track = found
        if any(k != "volume" for k in c.props):          # kadr, efekty, przejścia (etapy 4–6) – składanie
            return None
        ref = self.pool.get(c.media)
        if ref is None or ref.missing or not ref.info.has_video or ref.info.rotation % 360:
            return None
        if (ref.info.width, ref.info.height) != tuple(size) or ref.info.color_space != "bt709":
            return None
        reader = self.readers.get((c.media, track.uid), ref.path, ref.info)
        if reader is None:
            return None
        fr = reader.av_frame(ticks_to_s(c.src_in + (t - c.start)))
        if int(getattr(fr, "color_range", 1) or 1) == 2 or fr.format.name not in ("yuv420p", "nv12", "yuvj420p"):
            return None                                   # pełny zakres / inny format – bezpieczniej przez RGB
        return fr

    def _draw_clip(self, p: QPainter, seq: Sequence, c: Clip, track: Track, t: int, w: int, h: int) -> None:
        ref = self.pool.get(c.media)
        if ref is None or not ref.info.has_video:
            return
        dw, dh = ref.info.display_size
        x, y, fw, fh = fit_rect(dw, dh, w, h)
        if ref.missing:
            self._draw_missing(p, ref.display_name, x, y, fw, fh)
            return
        reader = self.readers.get((c.media, track.uid), ref.path, ref.info)
        if reader is None:
            self._draw_missing(p, ref.display_name, x, y, fw, fh)
            return
        src_t = ticks_to_s(c.src_in + (t - c.start))
        rot = ref.info.rotation % 180
        arr = reader.frame(src_t, fh if rot else fw, fw if rot else fh)
        fh_, fw_ = arr.shape[:2]
        qimg = QImage(arr.data, fw_, fh_, arr.strides[0], QImage.Format.Format_ARGB32)
        p.drawImage(QRectF(x, y, fw, fh), qimg)

    @staticmethod
    def _draw_missing(p: QPainter, name: str, x: int, y: int, w: int, h: int) -> None:
        p.fillRect(x, y, w, h, QColor(40, 20, 24))
        p.setPen(QColor(255, 120, 120))
        f = QFont()
        f.setPixelSize(max(10, h // 18))
        p.setFont(f)
        p.drawText(QRectF(x, y, w, h), Qt.AlignmentFlag.AlignCenter, tr("Brak pliku") + "\n" + name)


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
                ref = self.pool.get(c.media)
                if ref is None or ref.missing or not ref.info.has_audio:
                    continue
                reader = self.readers.get((c.media, c.audio_track, track.uid), ref.path, c.audio_track, self.rate)
                if reader is None:
                    continue
                src = int(round(c.src_in / tps)) + (lo - cs)
                chunk = reader.read(src, hi - lo)
                gain = float(c.props.get("volume", 1.0))
                if gain != 1.0:
                    chunk = chunk * gain
                _edge_fades(chunk, lo - cs, ce - hi)
                out[lo - start:hi - start] += chunk
        np.clip(out, -1.0, 1.0, out=out)
        return out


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
