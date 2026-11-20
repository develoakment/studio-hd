"""Konwersje PIL <-> Qt oraz cache przetworzonych obrazów."""
from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps
from PySide6.QtGui import QColor, QImage

from studio_hd.core.filters import apply_filters, sticker_outline

MAX_WORK_SIZE = 2600


def pil_to_qimage(img: Image.Image) -> QImage:
    img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qimg = QImage(data, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888)
    return qimg.copy()  # odłącz od bufora Pythona


def qimage_to_pil(qimg: QImage) -> Image.Image:
    q = qimg.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = q.width(), q.height()
    ptr = q.constBits()
    data = bytes(ptr)[: q.bytesPerLine() * h]
    img = Image.frombuffer("RGBA", (w, h), data, "raw", "RGBA", q.bytesPerLine(), 1)
    return img.copy()


class _LRU(OrderedDict):
    def __init__(self, limit: int):
        super().__init__()
        self.limit = limit

    def get_item(self, key):
        if key in self:
            self.move_to_end(key)
            return self[key]
        return None

    def put(self, key, value):
        self[key] = value
        self.move_to_end(key)
        while len(self) > self.limit:
            self.popitem(last=False)


_source_cache = _LRU(24)
_processed_cache = _LRU(48)


def load_source(path: str) -> Image.Image:
    key = (path, Path(path).stat().st_mtime if Path(path).exists() else 0)
    img = _source_cache.get_item(key)
    if img is None:
        try:
            img = Image.open(path)
            img = ImageOps.exif_transpose(img).convert("RGBA")
        except Exception:
            img = Image.new("RGBA", (400, 300), (90, 30, 40, 255))
        if max(img.size) > MAX_WORK_SIZE:
            img.thumbnail((MAX_WORK_SIZE, MAX_WORK_SIZE), Image.Resampling.LANCZOS)
        _source_cache.put(key, img)
    return img


def source_size(path: str) -> tuple[int, int]:
    return load_source(path).size


def processed_qimage(path: str, filters: list, flip_h: bool, flip_v: bool,
                     outline_w: float, outline_color: str, outline_scale: float = 1.0,
                     outline_grad: dict | None = None) -> tuple[QImage, float]:
    """Zwraca przetworzony obraz i margines obrysu jako ułamek szerokości."""
    key = hashlib.sha1(json.dumps([path, filters, flip_h, flip_v, outline_w, outline_color,
                                   round(outline_scale, 3), outline_grad], sort_keys=True).encode()).hexdigest()
    cached = _processed_cache.get_item(key)
    if cached is not None:
        return cached
    img = load_source(path)
    img = apply_filters(img, filters)
    if flip_h:
        img = ImageOps.mirror(img)
    if flip_v:
        img = ImageOps.flip(img)
    pad_ratio = 0.0
    if outline_w > 0:
        w0 = img.width
        img, pad = sticker_outline(img, outline_w * outline_scale, outline_color, outline_grad)
        pad_ratio = pad / w0
    res = (pil_to_qimage(img), pad_ratio)
    _processed_cache.put(key, res)
    return res


def blurred_shadow(alpha_img: QImage, radius: float, color: QColor, fill: QImage | None = None) -> QImage:
    """Z obrazu (używany jest tylko kanał alfa) tworzy rozmyty cień w danym kolorze.

    ``fill`` (obraz tej samej wielkości, np. gradient) zastępuje kolor jednolity."""
    pil = qimage_to_pil(alpha_img)
    a = pil.getchannel("A")
    if radius > 0:
        a = a.filter(ImageFilter.GaussianBlur(radius))
    if color.alphaF() < 1:
        a = a.point(lambda v: int(v * color.alphaF()))
    if fill is not None:
        out = qimage_to_pil(fill).convert("RGB").resize(pil.size).convert("RGBA")
    else:
        out = Image.new("RGBA", pil.size, (color.red(), color.green(), color.blue(), 255))
    out.putalpha(a)
    return pil_to_qimage(out)


def file_sha1(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
