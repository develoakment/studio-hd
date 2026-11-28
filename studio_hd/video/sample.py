"""Próbnik koloru – pipeta na podglądzie (etap 21).

- **kolor klucza** (``clip_only`` + ``render_clip``): klatka **tylko tego klipu** w chwili t – z efektami, korekcją
  koloru, kadrem i geometrią, ale z **wyłączonym kluczowaniem** (inaczej po pierwszym kliknięciu pipeta trafiałaby w
  to, co prześwituje spod spodu). Geometrię (obrót, skala, kadr) liczy kompozytor – próbka jest w pikselach
  sekwencji, tak jak kliknięcie.
- **inne kolory** (obrys, cień, napis, błysk): klatka tak, jak widać ją na podglądzie (``ws.render_frame``).

Kolor to **mediana** kanałów z kwadratu ``(2r+1)²`` wokół punktu (szum kompresji H.264) albo z prostokąta
zaznaczonego przeciągnięciem pipety. Piksele przezroczyste (poza obrazem klipu) się nie liczą."""
from __future__ import annotations

import numpy as np
from PySide6.QtGui import QImage

from studio_hd.video import edit
from studio_hd.video.timeline import Clip, MediaPool, Sequence, Track
from studio_hd.video.transform import clip_rect, clip_rot, contains

RADIUS = 2                  # mediana 5×5
MIN_ALPHA = 128             # piksel słabiej kryjący nie należy do obrazu klipu
MAX_SAMPLES = 250_000       # duży prostokąt – co n-ty piksel (mediana i tak się nie zmienia)


def area(x: float, y: float, radius: int = RADIUS, rect=None) -> tuple[int, int, int, int]:
    """Obszar próbki [x0, y0, x1, y1) w pikselach: kwadrat wokół punktu albo prostokąt (dowolne rogi)."""
    if rect is not None:
        x0, y0, x1, y1 = rect
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        return int(np.floor(x0)), int(np.floor(y0)), max(int(np.floor(x0)) + 1, int(np.ceil(x1))), \
            max(int(np.floor(y0)) + 1, int(np.ceil(y1)))
    cx, cy = int(np.floor(x)), int(np.floor(y))
    return cx - radius, cy - radius, cx + radius + 1, cy + radius + 1


def pixels(img: QImage, box: tuple[int, int, int, int]) -> np.ndarray:
    """Piksele obszaru jako tablica N×4 (R, G, B, A, bez premultiplikacji); obszar przycięty do obrazu."""
    if img is None or img.isNull():
        return np.zeros((0, 4), np.uint8)
    x0, y0, x1, y1 = box
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(img.width(), x1), min(img.height(), y1)
    if x1 <= x0 or y1 <= y0:
        return np.zeros((0, 4), np.uint8)
    part = img.copy(x0, y0, x1 - x0, y1 - y0).convertToFormat(QImage.Format.Format_ARGB32)
    w, h = part.width(), part.height()
    arr = np.frombuffer(part.constBits(), np.uint8, count=part.bytesPerLine() * h)
    arr = arr.reshape(h, part.bytesPerLine() // 4, 4)[:, :w].reshape(-1, 4)       # BGRA
    return arr[:, [2, 1, 0, 3]].copy()


def median_color(img: QImage, box: tuple[int, int, int, int], min_alpha: int = MIN_ALPHA) -> str | None:
    """„#rrggbb” – mediana kanałów kryjących pikseli obszaru; ``None``, gdy żaden nie kryje."""
    px = pixels(img, box)
    px = px[px[:, 3] >= min_alpha]
    if not len(px):
        return None
    if len(px) > MAX_SAMPLES:
        px = px[:: len(px) // MAX_SAMPLES + 1]
    r, g, b = (int(round(float(v))) for v in np.median(px[:, :3], axis=0))
    return f"#{r:02x}{g:02x}{b:02x}"


def clip_only(seq: Sequence, uid: str) -> Sequence | None:
    """Kopia sekwencji (ten sam rozmiar i fps) z jedną ścieżką i kopią klipu ``uid`` – kluczowanie wyłączone,
    bez przejścia (druga strona cięcia nie należy do klipu)."""
    track, c = edit.find_clip(seq, uid)
    if c is None:
        return None
    k = Clip.from_dict(c.to_dict())
    k.props.pop("trans_in", None)
    fx = k.props.get("fx")
    if isinstance(fx, list):
        k.props["fx"] = [dict(f, on=False) if isinstance(f, dict) and f.get("kind") == "chroma" else f for f in fx]
    out = Sequence(seq.uid, seq.name, seq.width, seq.height, seq.fps_num, seq.fps_den, seq.sample_rate)
    out.tracks.append(Track(track.uid, track.kind if track.kind != "audio" else "video", track.name, [k]))
    return out


def render_clip(seq: Sequence, pool: MediaPool, uid: str, t: int, comp=None) -> QImage | None:
    """Klatka samego klipu ``uid`` w chwili ``t`` (przezroczyste tło, pełny rozmiar sekwencji, bez kluczowania)."""
    one = clip_only(seq, uid)
    if one is None:
        return None
    from studio_hd.video.compositor import Compositor
    own = comp is None
    comp = comp or Compositor(pool, export=True)
    try:
        return comp.render(one, t, size=(seq.width, seq.height), transparent=True)
    finally:
        if own:
            comp.close()


def on_clip(seq: Sequence, pool: MediaPool, uid: str, t: int, x: float, y: float) -> bool:
    """Czy punkt kadru leży na obrazie klipu ``uid`` w chwili ``t`` (prostokąt z obrotem)."""
    _track, c = edit.find_clip(seq, uid)
    if c is None or not c.enabled or not c.start <= t < c.end:
        return False
    return contains(clip_rect(seq, c, pool, t), clip_rot(c, t), x, y)


def sample_clip_color(seq: Sequence, pool: MediaPool, uid: str, t: int, x: float, y: float,
                      radius: int = RADIUS, rect=None, img: QImage | None = None) -> str | None:
    """Kolor klipu ``uid`` (bez kluczowania) w punkcie kadru – mediana ``(2r+1)²`` albo prostokąta ``rect``
    ``(x0, y0, x1, y1)``. ``None`` – punkt poza obrazem klipu. ``img`` – gotowa klatka z ``render_clip``."""
    _track, c = edit.find_clip(seq, uid)
    if c is None or not c.enabled or not c.start <= t < c.end:
        return None
    if rect is None and not on_clip(seq, pool, uid, t, x, y):
        return None
    if img is None:
        img = render_clip(seq, pool, uid, t)
    return median_color(img, area(x, y, radius, rect))


def sample_frame_color(img: QImage, x: float, y: float, radius: int = RADIUS, rect=None) -> str | None:
    """Kolor widocznej klatki (``ws.render_frame``) w punkcie / prostokącie; poza kadrem – ``None``."""
    return median_color(img, area(x, y, radius, rect), min_alpha=0)
