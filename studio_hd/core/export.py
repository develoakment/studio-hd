"""Eksport artboardów do PNG / JPG / WebP z opcjonalnym limitem rozmiaru pliku."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from studio_hd.core.imaging import qimage_to_pil

FORMATS = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP"}


@dataclass
class ExportResult:
    path: str
    size: int
    quality: int | None
    note: str = ""


def _encode(img: Image.Image, fmt: str, quality: int) -> bytes:
    buf = io.BytesIO()
    if fmt == "png":
        img.save(buf, "PNG", optimize=True)
    elif fmt == "jpg":
        rgb = Image.new("RGB", img.size, (255, 255, 255))
        rgb.paste(img, mask=img.getchannel("A") if img.mode == "RGBA" else None)
        rgb.save(buf, "JPEG", quality=quality, optimize=True, progressive=True, subsampling=0 if quality >= 90 else 2)
    else:
        img.save(buf, "WEBP", quality=quality, method=5)
    return buf.getvalue()


def encode_limited(img: Image.Image, fmt: str, quality: int = 92, max_bytes: int = 0) -> tuple[bytes, str, int | None, str]:
    """Koduje obraz; przy limicie dobiera jakość (wyszukiwanie binarne). Zwraca (dane, format, jakość, uwaga)."""
    data = _encode(img, fmt, quality)
    if not max_bytes or len(data) <= max_bytes:
        return data, fmt, (None if fmt == "png" else quality), ""
    note = ""
    if fmt == "png":
        fmt = "jpg"
        note = "PNG przekroczył limit – zapisano jako JPG"
    lo, hi = 30, min(quality, 95)
    best = None
    while lo <= hi:
        mid = (lo + hi) // 2
        d = _encode(img, fmt, mid)
        if len(d) <= max_bytes:
            best = (d, mid)
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None:
        # ostateczność: zmniejszenie rozdzielczości
        scale = 0.85
        cur = img
        while best is None and scale > 0.3:
            cur = img.resize((int(img.width * scale), int(img.height * scale)), Image.Resampling.LANCZOS)
            d = _encode(cur, fmt, 70)
            if len(d) <= max_bytes:
                best = (d, 70)
                note = (note + "; " if note else "") + f"zmniejszono rozdzielczość do {cur.width}×{cur.height}"
            scale -= 0.1
        if best is None:
            best = (_encode(cur, fmt, 30), 30)
    return best[0], fmt, best[1], note


def safe_filename(name: str) -> str:
    name = re.sub(r"[<>:\"/\\|?*]+", "_", name).strip(" .")
    return name or "grafika"


def build_name(pattern: str, project: str, artboard: str, fmt_key: str, w: int, h: int, index: int) -> str:
    try:
        name = pattern.format(project=project, artboard=artboard, format=fmt_key, w=w, h=h, n=index)
    except (KeyError, IndexError, ValueError):
        name = f"{project}_{artboard}"
    return safe_filename(name)


def export_scene(scene, out_path: str, fmt: str = "png", quality: int = 92, scale: float = 1.0,
                 max_bytes: int = 0) -> ExportResult:
    qimg = scene.render_image(scale)
    img = qimage_to_pil(qimg)
    data, real_fmt, q, note = encode_limited(img, fmt, quality, max_bytes)
    p = Path(out_path)
    if real_fmt != fmt:
        p = p.with_suffix("." + real_fmt)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return ExportResult(str(p), len(data), q, note)
