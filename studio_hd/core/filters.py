"""Nieniszczący pipeline filtrów obrazów (Pillow + numpy).

Filtr to słownik ``{"type": "brightness", "enabled": True, <parametry>}``.
Oryginalny plik nigdy nie jest modyfikowany – filtry nakładane są przy renderowaniu.
"""
from __future__ import annotations

import colorsys
from dataclasses import dataclass
from typing import Callable

import numpy as np
from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps


@dataclass(frozen=True)
class Param:
    key: str
    label: str
    kind: str = "float"  # float | color
    min: float = 0.0
    max: float = 100.0
    default: object = 0.0
    step: float = 1.0


@dataclass(frozen=True)
class FilterDef:
    key: str
    label: str
    params: tuple[Param, ...]
    fn: Callable[[Image.Image, dict], Image.Image]


# ---------------------------------------------------------------- helpers

def _split_alpha(img: Image.Image) -> tuple[Image.Image, Image.Image]:
    img = img.convert("RGBA")
    return img.convert("RGB"), img.getchannel("A")


def _merge_alpha(rgb: Image.Image, alpha: Image.Image) -> Image.Image:
    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    return out


def _hex_rgb(color: str) -> tuple[int, int, int]:
    c = str(color).lstrip("#")
    if len(c) >= 6:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return 255, 255, 255


def _rgb_to_hsv_np(arr: np.ndarray) -> np.ndarray:
    arr = arr.astype(np.float32) / 255.0
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    mx = np.max(arr[..., :3], axis=-1)
    mn = np.min(arr[..., :3], axis=-1)
    d = mx - mn
    h = np.zeros_like(mx)
    mask = d > 1e-6
    rc = np.where(mask, (mx - r) / np.where(mask, d, 1), 0)
    gc = np.where(mask, (mx - g) / np.where(mask, d, 1), 0)
    bc = np.where(mask, (mx - b) / np.where(mask, d, 1), 0)
    h = np.where(r == mx, bc - gc, h)
    h = np.where(g == mx, 2.0 + rc - bc, h)
    h = np.where(b == mx, 4.0 + gc - rc, h)
    h = np.where(mask, (h / 6.0) % 1.0, 0)
    s = np.where(mx > 1e-6, d / np.where(mx > 1e-6, mx, 1), 0)
    return np.stack([h, s, mx], axis=-1)


def _hsv_to_rgb_np(hsv: np.ndarray) -> np.ndarray:
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    i = np.floor(h * 6.0).astype(np.int32) % 6
    f = h * 6.0 - np.floor(h * 6.0)
    p = v * (1 - s)
    q = v * (1 - s * f)
    t = v * (1 - s * (1 - f))
    conds = [i == k for k in range(6)]
    r = np.select(conds, [v, q, p, p, t, v])
    g = np.select(conds, [t, v, v, q, p, p])
    b = np.select(conds, [p, p, t, v, v, q])
    out = np.stack([r, g, b], axis=-1)
    return np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- filters

def f_brightness(img, p):
    rgb, a = _split_alpha(img)
    return _merge_alpha(ImageEnhance.Brightness(rgb).enhance(1 + p["value"] / 100.0), a)


def f_contrast(img, p):
    rgb, a = _split_alpha(img)
    return _merge_alpha(ImageEnhance.Contrast(rgb).enhance(1 + p["value"] / 100.0), a)


def f_saturation(img, p):
    rgb, a = _split_alpha(img)
    return _merge_alpha(ImageEnhance.Color(rgb).enhance(max(0.0, 1 + p["value"] / 100.0)), a)


def f_exposure(img, p):
    rgb, a = _split_alpha(img)
    factor = 2.0 ** (p["value"] / 50.0)
    arr = np.asarray(rgb, dtype=np.float32) * factor
    return _merge_alpha(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), a)


def f_temperature(img, p):
    rgb, a = _split_alpha(img)
    v = p["value"] / 100.0
    arr = np.asarray(rgb, dtype=np.float32)
    arr[..., 0] *= 1 + 0.25 * v
    arr[..., 2] *= 1 - 0.25 * v
    return _merge_alpha(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), a)


def f_hue(img, p):
    rgb, a = _split_alpha(img)
    hsv = _rgb_to_hsv_np(np.asarray(rgb))
    hsv[..., 0] = (hsv[..., 0] + p["value"] / 360.0) % 1.0
    return _merge_alpha(Image.fromarray(_hsv_to_rgb_np(hsv)), a)


def f_grayscale(img, p):
    rgb, a = _split_alpha(img)
    gray = ImageOps.grayscale(rgb).convert("RGB")
    return _merge_alpha(Image.blend(rgb, gray, p["amount"] / 100.0), a)


def f_sepia(img, p):
    rgb, a = _split_alpha(img)
    arr = np.asarray(rgb, dtype=np.float32)
    m = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]], dtype=np.float32)
    sep = np.clip(arr @ m.T, 0, 255).astype(np.uint8)
    return _merge_alpha(Image.blend(rgb, Image.fromarray(sep), p["amount"] / 100.0), a)


def f_invert(img, p):
    rgb, a = _split_alpha(img)
    return _merge_alpha(ImageOps.invert(rgb), a)


def f_blur(img, p):
    r = float(p["radius"])
    if r <= 0:
        return img
    # premultiplied blur, by przezroczyste krawędzie nie ciemniały
    return img.convert("RGBa").filter(ImageFilter.GaussianBlur(r)).convert("RGBA")


def f_sharpen(img, p):
    rgb, a = _split_alpha(img)
    amt = int(p["amount"] * 2.5)
    return _merge_alpha(rgb.filter(ImageFilter.UnsharpMask(radius=2, percent=amt, threshold=2)), a)


def f_vignette(img, p):
    rgb, a = _split_alpha(img)
    w, h = rgb.size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = (xx - w / 2) / (w / 2)
    ny = (yy - h / 2) / (h / 2)
    dist = np.sqrt(nx * nx + ny * ny) / 1.4142
    size = max(0.05, p["size"] / 100.0)
    mask = np.clip((dist - (1 - size)) / size, 0, 1) ** 1.5
    factor = 1 - mask * (p["amount"] / 100.0)
    arr = np.asarray(rgb, dtype=np.float32) * factor[..., None]
    return _merge_alpha(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), a)


def f_posterize(img, p):
    rgb, a = _split_alpha(img)
    levels = int(max(2, min(32, p["levels"])))
    arr = np.asarray(rgb, dtype=np.float32)
    step = 255.0 / (levels - 1)
    arr = np.round(arr / step) * step
    return _merge_alpha(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), a)


def f_duotone(img, p):
    rgb, a = _split_alpha(img)
    gray = np.asarray(ImageOps.grayscale(rgb), dtype=np.float32)[..., None] / 255.0
    dark = np.array(_hex_rgb(p["dark"]), dtype=np.float32)
    light = np.array(_hex_rgb(p["light"]), dtype=np.float32)
    out = dark * (1 - gray) + light * gray
    duo = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
    return _merge_alpha(Image.blend(rgb, duo, p["amount"] / 100.0), a)


def f_tint(img, p):
    """Przebarwienie: zachowuje jasność, nadaje kolor."""
    rgb, a = _split_alpha(img)
    gray = np.asarray(ImageOps.grayscale(rgb), dtype=np.float32)[..., None] / 255.0
    col = np.array(_hex_rgb(p["color"]), dtype=np.float32)
    tinted = np.clip(gray * col * 1.6, 0, 255).astype(np.uint8)
    return _merge_alpha(Image.blend(rgb, Image.fromarray(tinted), p["amount"] / 100.0), a)


def f_replace_color(img, p):
    """Zamiana koloru: piksele z zakresu odcienia przesuwane do nowego odcienia."""
    rgb, a = _split_alpha(img)
    hsv = _rgb_to_hsv_np(np.asarray(rgb))
    src_h, _, _ = colorsys.rgb_to_hsv(*[c / 255 for c in _hex_rgb(p["source"])])
    dst_h, dst_s, _ = colorsys.rgb_to_hsv(*[c / 255 for c in _hex_rgb(p["target"])])
    tol = max(1.0, p["tolerance"]) / 360.0
    diff = np.abs(((hsv[..., 0] - src_h) + 0.5) % 1.0 - 0.5)
    weight = np.clip(1 - diff / tol, 0, 1) * (hsv[..., 1] > 0.12)
    weight = weight ** 0.6
    hsv[..., 0] = np.where(weight > 0, (hsv[..., 0] + (dst_h - src_h)) % 1.0, hsv[..., 0])
    hsv[..., 1] = hsv[..., 1] * (1 - weight) + np.clip(dst_s * 1.0, 0, 1) * weight * 0.5 + hsv[..., 1] * weight * 0.5
    out = _hsv_to_rgb_np(hsv)
    orig = np.asarray(rgb, dtype=np.float32)
    blended = orig * (1 - weight[..., None]) + out.astype(np.float32) * weight[..., None]
    return _merge_alpha(Image.fromarray(np.clip(blended, 0, 255).astype(np.uint8)), a)


def f_noise(img, p):
    rgb, a = _split_alpha(img)
    rng = np.random.default_rng(1234)  # deterministycznie – ten sam wynik przy każdym renderze
    arr = np.asarray(rgb, dtype=np.float32)
    noise = rng.normal(0, p["amount"] * 0.6, arr.shape[:2])[..., None]
    return _merge_alpha(Image.fromarray(np.clip(arr + noise, 0, 255).astype(np.uint8)), a)


def f_threshold(img, p):
    rgb, a = _split_alpha(img)
    g = ImageOps.grayscale(rgb).point(lambda v: 255 if v >= p["level"] * 2.55 else 0)
    return _merge_alpha(g.convert("RGB"), a)


FILTERS: dict[str, FilterDef] = {
    d.key: d
    for d in [
        FilterDef("brightness", "Jasność", (Param("value", "Wartość", min=-100, max=100, default=0),), f_brightness),
        FilterDef("contrast", "Kontrast", (Param("value", "Wartość", min=-100, max=100, default=0),), f_contrast),
        FilterDef("saturation", "Nasycenie", (Param("value", "Wartość", min=-100, max=100, default=0),), f_saturation),
        FilterDef("exposure", "Ekspozycja", (Param("value", "Wartość", min=-100, max=100, default=0),), f_exposure),
        FilterDef("temperature", "Temperatura", (Param("value", "Zimno ↔ ciepło", min=-100, max=100, default=0),), f_temperature),
        FilterDef("hue", "Odcień", (Param("value", "Przesunięcie (°)", min=-180, max=180, default=0),), f_hue),
        FilterDef("grayscale", "Wyszarzenie", (Param("amount", "Siła", default=100),), f_grayscale),
        FilterDef("sepia", "Sepia", (Param("amount", "Siła", default=80),), f_sepia),
        FilterDef("invert", "Negatyw", (), f_invert),
        FilterDef("blur", "Rozmycie", (Param("radius", "Promień", min=0, max=60, default=6, step=0.5),), f_blur),
        FilterDef("sharpen", "Wyostrzenie", (Param("amount", "Siła", default=50),), f_sharpen),
        FilterDef("vignette", "Winieta", (Param("amount", "Siła", default=50), Param("size", "Rozmiar", default=60)), f_vignette),
        FilterDef("posterize", "Posteryzacja", (Param("levels", "Poziomy", min=2, max=32, default=5),), f_posterize),
        FilterDef("threshold", "Próg (czarno-białe)", (Param("level", "Próg", default=50),), f_threshold),
        FilterDef("duotone", "Duotone", (Param("dark", "Ciemny", kind="color", default="#1b1464"),
                                         Param("light", "Jasny", kind="color", default="#ff4fd8"),
                                         Param("amount", "Siła", default=100)), f_duotone),
        FilterDef("tint", "Przebarwienie", (Param("color", "Kolor", kind="color", default="#ff3b3b"),
                                            Param("amount", "Siła", default=60)), f_tint),
        FilterDef("replace_color", "Zamiana koloru", (Param("source", "Kolor źródłowy", kind="color", default="#ff0000"),
                                                       Param("target", "Nowy kolor", kind="color", default="#0080ff"),
                                                       Param("tolerance", "Tolerancja (°)", min=1, max=180, default=30)),
                  f_replace_color),
        FilterDef("noise", "Ziarno", (Param("amount", "Siła", default=20),), f_noise),
    ]
}


def default_filter(key: str) -> dict:
    d = FILTERS[key]
    f = {"type": key, "enabled": True}
    for p in d.params:
        f[p.key] = p.default
    return f


PRESETS: dict[str, list[dict]] = {
    "Mocny YT": [dict(default_filter("contrast"), value=25), dict(default_filter("saturation"), value=35),
                 dict(default_filter("sharpen"), amount=45)],
    "Cinematic": [dict(default_filter("temperature"), value=-15), dict(default_filter("contrast"), value=18),
                  dict(default_filter("saturation"), value=-12), dict(default_filter("vignette"), amount=45, size=55)],
    "B&W pop": [dict(default_filter("grayscale"), amount=100), dict(default_filter("contrast"), value=40)],
    "Ciepły": [dict(default_filter("temperature"), value=35), dict(default_filter("saturation"), value=10)],
    "Vintage": [dict(default_filter("sepia"), amount=45), dict(default_filter("noise"), amount=18),
                dict(default_filter("vignette"), amount=35, size=60)],
    "Neon duotone": [dict(default_filter("duotone"), dark="#120046", light="#00f0ff"),
                     dict(default_filter("contrast"), value=15)],
    "Rozmyte tło": [dict(default_filter("blur"), radius=12), dict(default_filter("brightness"), value=-20)],
}


def apply_filters(img: Image.Image, filters: list[dict]) -> Image.Image:
    out = img.convert("RGBA")
    for f in filters or []:
        if not f.get("enabled", True):
            continue
        d = FILTERS.get(f.get("type"))
        if not d:
            continue
        params = {p.key: f.get(p.key, p.default) for p in d.params}
        out = d.fn(out, params)
    return out


def sticker_outline(img: Image.Image, width: float, color: str, grad: dict | None = None) -> tuple[Image.Image, int]:
    """Obrys wokół nieprzezroczystych pikseli (efekt naklejki dla wyciętych PNG).

    ``grad`` – opcjonalny gradient / tęcza (patrz ``core.paint``) zamiast koloru jednolitego.

    Zwraca (obraz powiększony o margines, margines w pikselach)."""
    if width <= 0:
        return img, 0
    img = img.convert("RGBA")
    pad = int(width) + 2
    w, h = img.size
    canvas = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    canvas.paste(img, (pad, pad))
    alpha = canvas.getchannel("A")
    grown = alpha.filter(ImageFilter.GaussianBlur(width / 2.0)).point(lambda v: 255 if v > 8 else 0)
    grown = grown.filter(ImageFilter.GaussianBlur(0.8))
    outline = None
    if grad:
        from studio_hd.core.paint import gradient_qimage, is_gradient
        if is_gradient(grad):
            from studio_hd.core.imaging import qimage_to_pil
            outline = qimage_to_pil(gradient_qimage(canvas.width, canvas.height, grad)).convert("RGB").convert("RGBA")
    if outline is None:
        r, g, b = _hex_rgb(color)
        outline = Image.new("RGBA", canvas.size, (r, g, b, 255))
    outline.putalpha(grown)
    outline.alpha_composite(canvas)
    return outline, pad


def extract_palette(img: Image.Image, count: int = 6) -> list[str]:
    small = img.convert("RGBA")
    small.thumbnail((160, 160))
    bg = Image.new("RGB", small.size, (0, 0, 0))
    alpha = small.getchannel("A")
    bg.paste(small.convert("RGB"), mask=alpha)
    q = bg.quantize(colors=count, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()[: count * 3]
    counts = sorted(q.getcolors(), reverse=True)
    out = []
    for _, idx in counts:
        r, g, b = pal[idx * 3: idx * 3 + 3]
        out.append(f"#{r:02x}{g:02x}{b:02x}")
    return out[:count]


def dominant_color(img: Image.Image) -> str:
    pal = extract_palette(img, 3)
    return pal[0] if pal else "#808080"


def hex_distance(a: str, b: str) -> float:
    ra, ga, ba = _hex_rgb(a)
    rb, gb, bb = _hex_rgb(b)
    return ((ra - rb) ** 2 + (ga - gb) ** 2 + (ba - bb) ** 2) ** 0.5


def trim_transparent(img: Image.Image) -> Image.Image:
    bbox = img.convert("RGBA").getchannel("A").getbbox()
    return img.crop(bbox) if bbox else img


__all__ = ["FILTERS", "PRESETS", "apply_filters", "default_filter", "sticker_outline", "extract_palette",
           "dominant_color", "hex_distance", "trim_transparent", "ImageChops"]
