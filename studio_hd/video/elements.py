"""Elementy Studio-HD (tekst, obraz, kształt, zapisany element) jako klipy nakładek na osi czasu.

Klip elementu ma ``stream="element"`` i pusty ``media``; w ``props["element"]`` trzyma dane w tym samym
formacie co element biblioteki (``canvas.elements.build_element``): ``{"w", "h", "items": [...]}``.
Element jest rysowany tymi samymi klasami co płótno grafiki, więc wygląda identycznie jak w miniaturze.

Renderowanie działa w każdym wątku (QPainter na QImage, bez QGraphicsScene) – używa go wątek podglądu
i eksport. Wynik jest buforowany: element liczy się raz na rozmiar, animacja (etap 5) to tylko przekształcenie.
"""
from __future__ import annotations

import copy
import json
import math
from collections import OrderedDict

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter

ELEMENT_DURATION_S = 5.0          # domyślna długość wstawionego tekstu / obrazu (jak w Filmorze)
CACHE_LIMIT = 48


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
