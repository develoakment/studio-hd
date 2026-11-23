"""Elementy Studio-HD (tekst, obraz, kształt, zapisany element) jako klipy nakładek na osi czasu.

Klip elementu ma ``stream="element"`` i pusty ``media``; w ``props["element"]`` trzyma dane w tym samym
formacie co element biblioteki (``canvas.elements.build_element``): ``{"w", "h", "items": [...]}``.
Element jest rysowany tymi samymi klasami co płótno grafiki, więc wygląda identycznie jak w miniaturze.

Renderowanie działa w każdym wątku (QPainter na QImage, bez QGraphicsScene) – używa go wątek podglądu
i eksport. Wynik jest buforowany: element liczy się raz na rozmiar, animacja (etap 5) to przekształcenie
gotowego obrazu, a maszyna do pisania / słowo po słowie i rozmycie mają osobny bufor (``render_anim``):
pełny napis jest rysowany raz, niewidoczne znaki są wycinane – układ tekstu nie „skacze” przy wyśrodkowaniu.
"""
from __future__ import annotations

import copy
import json
import math
from collections import OrderedDict

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QImage, QPainter

ELEMENT_DURATION_S = 5.0          # domyślna długość wstawionego tekstu / obrazu (jak w Filmorze)
CACHE_LIMIT = 48
ANIM_CACHE_LIMIT = 256            # animowany tekst: każda liczba widocznych znaków to osobny obraz
BLUR_LEVELS = (2.0, 5.0, 10.0, 20.0, 36.0)   # promienie rozmycia (px obrazu) – wybierany najbliższy


def element_from_items(items) -> dict:
    """Dane elementu z obiektów płótna (pozycje względem lewego górnego rogu zestawu)."""
    from studio_hd.canvas.elements import build_element
    return build_element(list(items), group=False)


def text_element(text: str, style: dict | None = None, font_size: float = 96) -> dict:
    from studio_hd.canvas.items import TextItem
    props = {k: copy.deepcopy(v) for k, v in (style or {}).items() if k != "text"}
    props.update(text=text, font_size=font_size, align="center")
    return element_from_items([TextItem(props)])


def image_element(path: str, max_side: float = 1080) -> dict:
    from studio_hd.canvas.items import ImageItem
    return element_from_items([ImageItem.from_file(path, max_side, max_side)])


def shape_element(kind: str, size: float = 360, props: dict | None = None) -> dict:
    from studio_hd.canvas.items import ShapeItem
    w, h = (size * 1.6, size * 0.5) if kind in ("arrow", "double_arrow", "line") else (size, size)
    return element_from_items([ShapeItem({"kind": kind, **(props or {})}, w, h)])


def element_label(data: dict) -> str:
    items = data.get("items") or []
    if len(items) == 1:
        it = items[0]
        if it.get("type") == "text":
            t = str(it["props"].get("text", "")).replace("\n", " ").replace("[", "").replace("]", "")
            return (t[:30] + "…") if len(t) > 30 else (t or "Tekst")
        return {"image": "Obraz", "shape": "Kształt", "stroke": "Rysunek"}.get(it.get("type"), "Element")
    return "Element"


def element_kind(data: dict) -> str:
    items = data.get("items") or []
    return items[0].get("type", "element") if len(items) == 1 else "element"


def single_text(data: dict) -> dict | None:
    """Dane jedynego napisu elementu (do edycji w panelu właściwości) albo None."""
    items = data.get("items") or []
    return items[0] if len(items) == 1 and items[0].get("type") == "text" else None


def with_text(data: dict, text: str | None = None, style: dict | None = None, props: dict | None = None) -> dict:
    """Kopia elementu-napisu z nowym tekstem, stylem (jak „Styl tekstu” w grafice – bez gradientów, których
    styl nie ma) albo pojedynczymi właściwościami ``props``; rozmiar elementu liczony od nowa."""
    from studio_hd.canvas.items import TextItem
    from studio_hd.canvas.items.text import STYLE_GRAD_KEYS
    d = single_text(data)
    if d is None:
        return data
    p = copy.deepcopy(d["props"])
    if style is not None:
        size = p.get("font_size")
        for k in STYLE_GRAD_KEYS:
            p[k] = None
        p.update({k: copy.deepcopy(v) for k, v in style.items() if k not in ("text", "font_size")})
        p["font_size"] = size
    if props:
        p.update(copy.deepcopy(props))
    if text is not None:
        p["text"] = text
    return element_from_items([TextItem(p)])


class ElementRenderer:
    """Rysuje elementy do obrazów ARGB w zadanym rozmiarze (z marginesem na cień/poświatę). Jeden na wątek."""

    def __init__(self):
        self._cache: OrderedDict = OrderedDict()
        self._anim: OrderedDict = OrderedDict()
        self._units: OrderedDict = OrderedDict()
        self.renders = 0

    def render(self, data: dict, w: float, h: float) -> tuple[QImage, float, float]:
        """Obraz elementu rozciągniętego do ``w``×``h`` px oraz margines (mx, my) w px wokół prostokąta."""
        w, h = max(1, int(round(w))), max(1, int(round(h)))
        key = (json.dumps(data, sort_keys=True, default=str), w, h)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        out = self._render(data, w, h)
        self.renders += 1
        self._cache[key] = out
        while len(self._cache) > CACHE_LIMIT:
            self._cache.popitem(last=False)
        return out

    def render_anim(self, data: dict, w: float, h: float, reveal: float | None = None, mode: str = "chars",
                    blur: float = 0.0) -> tuple[QImage, float, float]:
        """Jak ``render``, ale z częściowo odsłoniętym tekstem (``reveal`` 0–1 znaków albo słów) i rozmyciem
        (``blur`` – promień w px obrazu, zaokrąglany do jednego z ``BLUR_LEVELS``)."""
        w, h = max(1, int(round(w))), max(1, int(round(h)))
        jkey = json.dumps(data, sort_keys=True, default=str)
        units = self._text_units(jkey, data) if reveal is not None else None
        n = None
        if units is not None:
            seq = units["words"] if mode == "words" else units["chars"]
            n = int(math.floor(max(0.0, min(1.0, reveal)) * len(seq) + 1e-6))
            if n >= len(seq):
                n = None
        level = 0.0
        if blur >= 0.5:
            level = min(BLUR_LEVELS, key=lambda v: abs(v - blur))
        if n is None and level == 0.0:
            return self.render(data, w, h)
        key = (jkey, w, h, mode if n is not None else "", n, level)
        hit = self._anim.get(key)
        if hit is not None:
            self._anim.move_to_end(key)
            return hit
        img, mx, my = self.render(data, w, h)
        if n is not None:
            img = self._cut(img, mx, my, w, h, data, units, mode, n)
        if level:
            pad = int(math.ceil(level * 2))           # rozmycie wychodzi poza margines elementu
            img = _blurred(img, level, pad)
            mx, my = mx + pad, my + pad
        out = (img, mx, my)
        self._anim[key] = out
        while len(self._anim) > ANIM_CACHE_LIMIT:
            self._anim.popitem(last=False)
        return out

    def _text_units(self, jkey: str, data: dict) -> dict | None:
        """Położenia końców znaków i słów jedynego napisu (współrzędne elementu) – raz na element."""
        if jkey in self._units:
            self._units.move_to_end(jkey)
            return self._units[jkey]
        res = None
        d = single_text(data)
        if d is not None:
            res = _text_units(d)
        self._units[jkey] = res
        while len(self._units) > CACHE_LIMIT:
            self._units.popitem(last=False)
        return res

    @staticmethod
    def _cut(img: QImage, mx: float, my: float, w: int, h: int, data: dict, units: dict, mode: str,
             n: int) -> QImage:
        """Kopia obrazu napisu z wyciętymi (przezroczystymi) znakami od ``n``-tej jednostki."""
        ew, eh = float(data.get("w") or 1), float(data.get("h") or 1)
        sx, sy = w / ew, h / eh
        seq = units["words"] if mode == "words" else units["chars"]
        reach = [None] * units["lines"]             # do którego x odsłonięta jest każda linia
        for li, xr in seq[:n]:
            reach[li] = xr if reach[li] is None else max(reach[li], xr)
        out = img.copy()
        p = QPainter(out)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        width, height = out.width(), out.height()
        for li, (top, bot) in enumerate(units["bands"]):
            y0 = 0.0 if top < -1e8 else my + top * sy
            y1 = float(height) if bot > 1e8 else my + bot * sy
            x0 = 0.0 if reach[li] is None else mx + reach[li] * sx
            if x0 < width and y1 > y0:
                p.fillRect(QRectF(x0, y0, width - x0, y1 - y0), Qt.GlobalColor.transparent)
        p.end()
        return out

    @staticmethod
    def _render(data: dict, w: int, h: int) -> tuple[QImage, float, float]:
        from studio_hd.canvas.items import item_from_dict
        ew, eh = float(data.get("w") or 1), float(data.get("h") or 1)
        sx, sy = w / ew, h / eh
        items = []
        for d in sorted(data.get("items") or [], key=lambda d: d.get("z", 0)):
            try:
                items.append(item_from_dict(copy.deepcopy(d)))
            except Exception:  # noqa: BLE001 – uszkodzony wpis nie psuje całego klipu
                continue
        m = max((it.content_margin() + it.effect_margin() for it in items), default=0.0) + 2
        mx, my = math.ceil(m * sx), math.ceil(m * sy)
        img = QImage(w + 2 * mx, h + 2 * my, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(mx, my)
        p.scale(sx, sy)
        for it in items:
            if not it.isVisible():
                continue
            p.save()
            p.translate(it.pos())
            o = it.transformOriginPoint()
            p.translate(o)
            p.rotate(it.rotation())
            p.translate(QPointF(-o.x(), -o.y()))
            p.setOpacity(it.opacity())
            it.paint(p, None)
            p.restore()
        p.end()
        return img, float(mx), float(my)


def _text_units(d: dict) -> dict:
    """Końce znaków i słów napisu ``d`` (wpis elementu) w układzie elementu oraz pasy linii (góra, dół)."""
    from studio_hd.canvas.items import item_from_dict
    from studio_hd.canvas.items.text import layout_text
    it = item_from_dict(copy.deepcopy(d))
    lay = layout_text(it.props)
    fm = QFontMetricsF(lay.font)
    ox, oy = float(d.get("x", 0)), float(d.get("y", 0))
    baselines = sorted({round(r.baseline, 2) for r in lay.runs})
    line_of = {b: i for i, b in enumerate(baselines)}
    bands = []
    for i, b in enumerate(baselines):
        top = -1e9 if i == 0 else oy + (baselines[i - 1] + b) / 2
        bot = 1e9 if i == len(baselines) - 1 else oy + (b + baselines[i + 1]) / 2
        bands.append((top, bot))
    # znaki po kolei w każdej linii (ciągi z wyróżnieniem [..] i bez leżą obok siebie)
    flat: list[tuple[int, str, float]] = []
    for r in lay.runs:
        li = line_of[round(r.baseline, 2)]
        for k, ch in enumerate(r.text):
            flat.append((li, ch, ox + r.x + fm.horizontalAdvance(r.text[:k + 1])))
    chars = [(li, xr) for li, ch, xr in flat if not ch.isspace()]
    words = []
    for i, (li, ch, xr) in enumerate(flat):
        if ch.isspace():
            continue
        nxt = flat[i + 1] if i + 1 < len(flat) else None
        if nxt is None or nxt[0] != li or nxt[1].isspace():
            words.append((li, xr))
    return {"bands": bands, "chars": chars, "words": words, "lines": max(1, len(bands))}


def _blurred(img: QImage, radius: float, pad: int = 0) -> QImage:
    """Rozmycie Gaussa obrazu z przezroczystością (PIL na kanałach przemnożonych przez alfę – bez ciemnych
    obwódek); ``pad`` – dodatkowy pusty margines z każdej strony."""
    from PIL import Image, ImageFilter
    from studio_hd.core.imaging import pil_to_qimage, qimage_to_pil
    src = qimage_to_pil(img).convert("RGBa")
    if pad:
        big = Image.new("RGBa", (src.width + 2 * pad, src.height + 2 * pad), (0, 0, 0, 0))
        big.paste(src, (pad, pad))
        src = big
    pil = src.filter(ImageFilter.GaussianBlur(radius)).convert("RGBA")
    return pil_to_qimage(pil).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
