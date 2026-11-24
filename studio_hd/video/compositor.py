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
import time
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen

from studio_hd.i18n import tr
from studio_hd.video import audiofx as AFX
from studio_hd.video import keyframes as KF
from studio_hd.video import timemap as TM
from studio_hd.video.decoder import AudioReader, ReaderPool, VideoReader
from studio_hd.video.elements import ElementRenderer
from studio_hd.video.presets import anim_at
from studio_hd.video.timeline import TICKS_PER_SECOND, Clip, MediaPool, Sequence, Track, ticks_to_s
from studio_hd.video import transitions as TR
from studio_hd.video import vfilters as VF
from studio_hd.video import vfx as VFX
from studio_hd.video.transform import (Layer, clip_opacity, clip_rect, clip_rot, crop_of, is_element, is_identity,
                                       layers_at, vprop)

FADE_SAMPLES = 96          # 2 ms przy 48 kHz – bez trzasków na cięciach
SHADOW_CACHE = 16


def _qimage_array(img: QImage) -> np.ndarray:
    """Kopia pikseli QImage (32 bity) jako tablica H×W×4."""
    w, h = img.width(), img.height()
    ptr = img.constBits()
    arr = np.frombuffer(ptr, np.uint8, count=img.bytesPerLine() * h).reshape(h, img.bytesPerLine() // 4, 4)
    return np.ascontiguousarray(arr[:, :w])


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
            for layer in layers_at(seq, t):
                if layer.trans is not None:
                    self._draw_transition(p, seq, layer, t, w, h, sx, sy)
                else:
                    self._draw_clip(p, seq, layer.clip, layer.track, t, max(sx, sy), layer.slot)
        finally:
            p.end()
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
            return None
        track, c, slot = vis[0].track, vis[0].clip, vis[0].slot
        if not is_identity(seq, c, self.pool):
            return None
        ref = self.pool.get(c.media)
        if ref is None or ref.missing or not ref.info.has_video or ref.info.rotation % 360:
            return None
        if (ref.info.width, ref.info.height) != tuple(size) or ref.info.color_space != "bt709":
            return None
        reader = self.readers.get((c.media, track.uid, slot), ref.path, ref.info)
        if reader is None:
            return None
        fr = reader.av_frame(ticks_to_s(TM.src_time(c, t)))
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
                self._draw_video(p, c, track, t, rect, px, mods, slot, extend, tint, tg)
        finally:
            p.restore()

    def _draw_element(self, p: QPainter, c: Clip, rect: QRectF, px: float, mods: dict | None = None,
                      tint: list | None = None, tg: int | None = None) -> None:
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
        glitches = VFX.glitch_params(c, (tg if tg is not None else c.start) - c.start, TICKS_PER_SECOND) \
            if "fx" in c.props else []
        if glitches or tint:
            img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            for level, seed in glitches:
                arr = _qimage_array(img)
                g = VFX.glitch(arr, level, seed + VFX._seed(c))
                img = QImage(g.data, g.shape[1], g.shape[0], g.strides[0],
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

    def _draw_video(self, p: QPainter, c: Clip, track: Track, t: int, rect: QRectF, px: float,
                    mods: dict | None = None, slot: int = 0, extend: bool = False, tint: list | None = None,
                    tg: int | None = None) -> None:
        ref = self.pool.get(c.media)
        if ref is None or not ref.info.has_video:
            return
        tg = t if tg is None else tg
        mask, radius = str(vprop(c, "mask")), float(vprop(c, "radius"))
        if vprop(c, "shadow"):
            self._draw_shadow(p, c, rect, mask, radius, px)
        reader = None if ref.missing else self.readers.get((c.media, track.uid, slot), ref.path, ref.info)
        if reader is None:
            self._draw_missing(p, ref.display_name, rect)
            return
        l, tp, r, b = crop_of(c, tg)
        dw, dh = ref.info.display_size
        vis_w, vis_h = max(0.02, 1 - l - r), max(0.02, 1 - tp - b)
        # dekodujemy tylko tyle pikseli, ile widać (kamerka z rogu kadru nie potrzebuje powiększonego 1080p)
        need = max(rect.width() * px / vis_w / dw, rect.height() * px / vis_h / dh)
        # skala zaokrąglona w górę do 1/16 – animowana skala (shake, zoom) nie zmienia rozmiaru dekodowania co
        # klatkę (każdy nowy rozmiar to nowy kontekst skalowania w PyAV i chybienie bufora klatek)
        s = min(1.0, math.ceil(need * 1.05 * 16) / 16)
        # szerokość po zmniejszeniu – wielokrotność 8: swscale przy innych szerokościach daje niepowtarzalne
        # piksele na krawędzi (różnice do ~60 między dwoma dekoderami), a podgląd musi = eksport
        fw = int(dw) if s >= 1.0 else max(8, int(round(dw * s / 8)) * 8)
        fh = max(2, int(round(dh * s / 2)) * 2)
        arr = reader.frame(ticks_to_s(TM.src_time(c, t, extend)), fw, fh, backward=TM.is_reversed(c))
        ah, aw = arr.shape[:2]
        k_img = aw * vis_w / max(1e-6, rect.width())          # piksele klatki na piksel sekwencji
        vign: list = []
        if "color" in c.props:
            arr, vign = VF.apply(arr, VF.color_list(c), k_img)
        if "fx" in c.props:
            for level, seed in VFX.glitch_params(c, tg - c.start, TICKS_PER_SECOND):
                arr = VFX.glitch(arr, level, seed + VFX._seed(c))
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

    def close(self) -> None:
        self.readers.close()

    def ticks_per_sample(self) -> float:
        return TICKS_PER_SECOND / self.rate

    def mix(self, seq: Sequence, start: int, n: int, solo: set[str] | None = None, clip: bool = True) -> np.ndarray:
        """``n`` próbek od próbki ``start`` sekwencji (próbka 0 = początek osi). ``clip=False`` – bez obcinania do ±1
        (eksport z normalizacją obcina dopiero po ograniczniku)."""
        out = np.zeros((n, 2), np.float32)
        tracks = seq.tracks_of("audio")
        solo_set = set(solo or ()) | {t.uid for t in tracks if t.solo}
        levels: dict[str, tuple[float, float]] = {}
        duck = None
        for track in tracks:
            if track.muted or (solo_set and track.uid not in solo_set):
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
        for c in track.clips:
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
                                       head is not None, tail is not None)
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
        return self._xf

    def _clip_samples(self, c: Clip, track: Track, rel0: int, n: int, dur: int, tps: float, ns: str = "",
                      slot: int = 0, ext_head: bool = False, ext_tail: bool = False):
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
