"""Filtry kolorów z trybu Grafika na klipach wideo (etap 7) – szybka implementacja na klatce w rozdzielczości renderu.

Zapis: ``props["color"]`` = lista filtrów w formacie Grafiki (``{"type": "contrast", "enabled": True, "value": 20}``,
nazwy i zakresy z ``core.filters.FILTERS``). Kolejność listy = kolejność stosowania, z wyjątkiem winiety, która
jest zawsze na końcu (mnożenie w Qt przy rysowaniu – najtańsze).

Jak liczymy (cel: kilka ms na klatkę 960×540):

- jasność, kontrast, ekspozycja, temperatura – działają na każdy kanał osobno → **jedna tablica LUT 3×256**
  (``Image.point`` w C) złożona dokładnie jak w Grafice (z obcięciem po każdym kroku),
- nasycenie, odcień, czarno-biały, sepia – mieszają kanały → gdy występują, cały odcinek koloru jest składany
  w **jedną macierz 3×4** (``Image.convert("RGB", macierz)``),
- wyostrzenie i rozmycie – na obrazie (pomniejszenie / powiększenie zamiast Gaussa),
- winieta – maska liczona raz (``vignette_mask``), rysowana trybem Multiply.

Różnice wobec Grafiki: kontrast ma stały punkt środkowy 128 (Grafika – średnią jasność obrazu; w wideo to by
„pompowało” jasność przy zmianie sceny), odcień to obrót koloru macierzą (Grafika – HSV).
"""
from __future__ import annotations

import math
from collections import OrderedDict

import numpy as np

from studio_hd.core.filters import FILTERS, default_filter

VIDEO_FILTERS = ("brightness", "contrast", "saturation", "exposure", "temperature", "hue", "grayscale", "sepia",
                 "vignette", "sharpen", "blur")
CHANNEL_OPS = ("brightness", "contrast", "exposure", "temperature")
MIX_OPS = ("saturation", "hue", "grayscale", "sepia")
CONTRAST_PIVOT = 128.0
LUMA = np.array([0.299, 0.587, 0.114])
SEPIA = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]])


def _f(key: str, **kw) -> dict:
    return dict(default_filter(key), **kw)


PRESETS: dict[str, list[dict]] = {
    "Ciepły": [_f("temperature", value=30), _f("saturation", value=10)],
    "Chłodny": [_f("temperature", value=-30), _f("saturation", value=-5), _f("contrast", value=5)],
    "Kino": [_f("temperature", value=-12), _f("contrast", value=18), _f("saturation", value=-12),
             _f("vignette", amount=40, size=55)],
    "Wyblakły": [_f("contrast", value=-25), _f("brightness", value=8), _f("saturation", value=-30)],
    "Żywy": [_f("contrast", value=15), _f("saturation", value=40)],
    "Noc": [_f("exposure", value=-35), _f("temperature", value=-40), _f("saturation", value=-30)],
    "Retro": [_f("contrast", value=-10), _f("sepia", amount=45), _f("vignette", amount=35, size=60)],
    "Czarno-biały kontrast": [_f("grayscale", amount=100), _f("contrast", value=40)],
}


def defs():
    """Opisy filtrów dostępnych na wideo (z Grafiki)."""
    return {k: FILTERS[k] for k in VIDEO_FILTERS}


def color_list(c) -> list[dict]:
    v = c.props.get("color")
    return v if isinstance(v, list) else []


def _params(f: dict) -> dict:
    d = FILTERS[f["type"]]
    return {p.key: f.get(p.key, p.default) for p in d.params}


def active(filters) -> list[tuple[str, dict]]:
    """Włączone filtry wideo: [(typ, parametry)]; filtry bez działania (wartość 0) są pomijane."""
    out = []
    for f in filters or []:
        t = f.get("type")
        if t not in VIDEO_FILTERS or not f.get("enabled", True):
            continue
        p = _params(f)
        if t in ("brightness", "contrast", "saturation", "exposure", "temperature", "hue") and not p["value"]:
            continue
        if t in ("grayscale", "sepia", "vignette", "sharpen") and not p["amount"]:
            continue
        if t == "blur" and p["radius"] <= 0:
            continue
        out.append((t, p))
    return out


def has_color(c) -> bool:
    return bool(active(color_list(c)))


# ---------------------------------------------------------------- tablice LUT i macierze

def _lut_step(lut: np.ndarray, t: str, p: dict) -> np.ndarray:
    """Jeden filtr kanałowy na tablicy 3×256 (kolejność R, G, B) – obcięcie i zaokrąglenie jak w Grafice."""
    v = float(p["value"])
    x = lut.astype(np.float64)
    if t == "brightness":
        x = x * (1 + v / 100.0)
        return np.clip(np.floor(x + 0.5), 0, 255).astype(np.uint8)
    if t == "contrast":
        f = 1 + v / 100.0
        x = CONTRAST_PIVOT + f * (x - CONTRAST_PIVOT)
        return np.clip(np.floor(x + 0.5), 0, 255).astype(np.uint8)
    if t == "exposure":
        return np.clip(x * 2.0 ** (v / 50.0), 0, 255).astype(np.uint8)
    if t == "temperature":
        k = v / 100.0
        x[0] *= 1 + 0.25 * k
        x[2] *= 1 - 0.25 * k
        return np.clip(x, 0, 255).astype(np.uint8)
    return lut


def _affine(t: str, p: dict) -> tuple[np.ndarray, np.ndarray]:
    """Filtr jako przekształcenie afiniczne RGB: (macierz 3×3, przesunięcie 3)."""
    eye = np.eye(3)
    zero = np.zeros(3)
    if t == "brightness":
        return eye * (1 + p["value"] / 100.0), zero
    if t == "contrast":
        f = 1 + p["value"] / 100.0
        return eye * f, np.full(3, CONTRAST_PIVOT * (1 - f))
    if t == "exposure":
        return eye * 2.0 ** (p["value"] / 50.0), zero
    if t == "temperature":
        k = p["value"] / 100.0
        return np.diag([1 + 0.25 * k, 1.0, 1 - 0.25 * k]), zero
    gray = np.tile(LUMA, (3, 1))
    if t == "saturation":
        f = max(0.0, 1 + p["value"] / 100.0)
        return f * eye + (1 - f) * gray, zero
    if t == "grayscale":
        a = p["amount"] / 100.0
        return (1 - a) * eye + a * gray, zero
    if t == "sepia":
        a = p["amount"] / 100.0
        return (1 - a) * eye + a * SEPIA, zero
    if t == "hue":                                    # obrót odcienia z zachowaniem jasności (jak hue-rotate w CSS)
        th = math.radians(p["value"])
        cs, sn = math.cos(th), math.sin(th)
        m = np.array([[0.213 + cs * 0.787 - sn * 0.213, 0.715 - cs * 0.715 - sn * 0.715, 0.072 - cs * 0.072 + sn * 0.928],
                      [0.213 - cs * 0.213 + sn * 0.143, 0.715 + cs * 0.285 + sn * 0.140, 0.072 - cs * 0.072 - sn * 0.283],
                      [0.213 - cs * 0.213 - sn * 0.787, 0.715 - cs * 0.715 + sn * 0.715, 0.072 + cs * 0.928 + sn * 0.072]])
        return m, zero
    return eye, zero


_PLAN_CACHE: OrderedDict = OrderedDict()


def plan(filters) -> tuple[list, list]:
    """Etapy przetwarzania: [("lut", 768 wartości) | ("mat", 12 liczb) | ("sharpen", siła) | ("blur", promień)]
    i lista winiet [(siła, rozmiar)]. Kanały w kolejności pamięci klatki: **B, G, R** (BGRA)."""
    act = active(filters)
    key = repr(act)
    hit = _PLAN_CACHE.get(key)
    if hit is not None:
        _PLAN_CACHE.move_to_end(key)
        return hit
    stages: list = []
    vign: list = []
    seg: list = []

    def flush():
        if not seg:
            return
        if all(t in CHANNEL_OPS for t, _p in seg):
            lut = np.tile(np.arange(256, dtype=np.uint8), (3, 1))
            for t, p in seg:
                lut = _lut_step(lut, t, p)
            stages.append(("lut", lut[2].tolist() + lut[1].tolist() + lut[0].tolist()))     # B, G, R
        else:
            m, o = np.eye(3), np.zeros(3)
            for t, p in seg:
                m2, o2 = _affine(t, p)
                m, o = m2 @ m, m2 @ o + o2
            perm = [2, 1, 0]                                  # RGB → BGR (pamięć klatki)
            mb, ob = m[np.ix_(perm, perm)], o[perm]
            stages.append(("mat", tuple(float(v) for row in np.hstack([mb, ob[:, None]]) for v in row)))
        seg.clear()

    for t, p in act:
        if t == "vignette":
            vign.append((float(p["amount"]), float(p["size"])))
        elif t in ("sharpen", "blur"):
            flush()
            stages.append((t, float(p["amount"] if t == "sharpen" else p["radius"])))
        else:
            seg.append((t, p))
    flush()
    res = (stages, vign)
    _PLAN_CACHE[key] = res
    while len(_PLAN_CACHE) > 64:
        _PLAN_CACHE.popitem(last=False)
    return res


# ---------------------------------------------------------------- stosowanie na klatce

def apply(arr: np.ndarray, filters, k: float = 1.0) -> tuple[np.ndarray, list]:
    """Klatka BGRA (H×W×4 uint8) po filtrach → (nowa tablica albo ta sama, winiety do narysowania).

    ``k`` – piksele klatki na piksel sekwencji (promienie wyostrzenia/rozmycia są w pikselach sekwencji, więc
    podgląd ½ wygląda jak eksport)."""
    stages, vign = plan(filters)
    if not stages:
        return arr, vign
    from PIL import Image, ImageFilter
    h, w = arr.shape[:2]
    arr = np.ascontiguousarray(arr)
    im = Image.frombuffer("RGBX", (w, h), arr, "raw", "RGBX", 0, 1)
    for kind, v in stages:
        if kind == "lut":
            im = im.point(v + list(range(256))) if im.mode == "RGBX" else im.point(v)
        elif kind == "mat":
            im = im.convert("RGB", v) if im.mode == "RGB" else im.convert("RGB").convert("RGB", v)
        elif kind == "sharpen":
            rgb = im if im.mode == "RGB" else im.convert("RGB")
            f = 2 if min(w, h) >= 64 else 1
            soft = rgb.reduce(f).resize((w, h), Image.Resampling.BILINEAR) if f > 1 else \
                rgb.filter(ImageFilter.BoxBlur(1))
            im = Image.blend(soft, rgb, 1.0 + 2.5 * v / 100.0)
        elif kind == "blur":
            r = v * k
            if r < 0.5:
                continue
            rgb = im if im.mode == "RGB" else im.convert("RGB")
            f = max(1, min(int(r // 2), max(1, min(w, h) // 8)))
            small = rgb.reduce(f) if f > 1 else rgb
            small = small.filter(ImageFilter.BoxBlur(max(0.5, r / f)))
            im = small.resize((w, h), Image.Resampling.BILINEAR) if f > 1 else small
    data = im.tobytes("raw", "RGBX")
    if im.mode == "RGBX":
        return np.frombuffer(data, np.uint8).reshape(h, w, 4), vign
    # obraz RGB Pillow trzyma w 4 bajtach, a convert(macierz) zostawia w czwartym 0 – bez tego klatka byłaby
    # w pełni przezroczysta (czarna na tle, biała/czarna w przejściu)
    out = np.frombuffer(bytearray(data), np.uint8).reshape(h, w, 4)
    out[..., 3] = 255
    return out, vign


_MASKS: OrderedDict = OrderedDict()
MASK_W, MASK_H = 320, 180


def vignette_mask(amount: float, size: float):
    """Maska winiety (QImage szarości: 255 = bez zmian) w układzie znormalizowanym – skalowana do prostokąta klipu.
    Wzór jak w Grafice (``core.filters.f_vignette``)."""
    from PySide6.QtGui import QImage
    key = (round(amount, 2), round(size, 2))
    hit = _MASKS.get(key)
    if hit is not None:
        _MASKS.move_to_end(key)
        return hit
    yy, xx = np.mgrid[0:MASK_H, 0:MASK_W].astype(np.float32)
    nx = (xx + 0.5 - MASK_W / 2) / (MASK_W / 2)
    ny = (yy + 0.5 - MASK_H / 2) / (MASK_H / 2)
    dist = np.sqrt(nx * nx + ny * ny) / 1.4142
    s = max(0.05, size / 100.0)
    m = np.clip((dist - (1 - s)) / s, 0, 1) ** 1.5
    factor = np.clip((1 - m * (amount / 100.0)) * 255 + 0.5, 0, 255).astype(np.uint8)
    rgba = np.empty((MASK_H, MASK_W, 4), np.uint8)
    rgba[..., 0] = rgba[..., 1] = rgba[..., 2] = factor
    rgba[..., 3] = 255
    img = QImage(rgba.data, MASK_W, MASK_H, MASK_W * 4, QImage.Format.Format_RGB32).copy()
    _MASKS[key] = img
    while len(_MASKS) > 16:
        _MASKS.popitem(last=False)
    return img


# ---------------------------------------------------------------- edycja (panel „Kolor”)

def set_value(c, ftype: str, key: str, value) -> None:
    """Ustawia parametr filtru klipu: istniejący wpis albo nowy (na końcu listy); wartość domyślna bez działania
    usuwa wpis."""
    lst = [dict(f) for f in color_list(c)]
    f = next((x for x in lst if x.get("type") == ftype), None)
    if f is None:
        f = default_filter(ftype)
        f[key] = value
        lst.append(f)
    else:
        f[key] = value
        f["enabled"] = True
    lst = [x for x in lst if x.get("type") not in VIDEO_FILTERS or active([x])]
    if lst:
        c.props["color"] = lst
    else:
        c.props.pop("color", None)


def apply_preset(c, name: str) -> None:
    if name in PRESETS:
        c.props["color"] = [dict(f) for f in PRESETS[name]]
    else:
        c.props.pop("color", None)


def preset_of(c) -> str:
    """Nazwa presetu, jeśli filtry klipu dokładnie mu odpowiadają (inaczej "")."""
    cur = active(color_list(c))
    for name, lst in PRESETS.items():
        if active(lst) == cur:
            return name
    return ""
