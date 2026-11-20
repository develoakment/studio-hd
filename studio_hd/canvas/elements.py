"""Operacje na wielu elementach naraz: skalowanie zaznaczenia/grupy oraz zapisane elementy (assety).

Zapisany element („element” w bibliotece) to zestaw obiektów z płótna – np. zgrupowany napis z tłem
i ikoną – przechowywany jako JSON z pozycjami względem lewego górnego rogu zestawu. Obrazy użyte
w elemencie są kopiowane do biblioteki, więc element działa w każdym projekcie.
"""
from __future__ import annotations

import copy

from PySide6.QtCore import QPointF, QRectF

from studio_hd.canvas.items import BaseItem, item_from_dict, new_uid

ELEMENT_VERSION = 1
_FILE_KEYS = ("src", "original_src")


def selection_bounds(items: list[BaseItem]) -> QRectF:
    r = QRectF()
    for it in items:
        r = r.united(it.scene_bounds())
    return r


def _center(it: BaseItem) -> QPointF:
    return it.mapToScene(QPointF(it.w / 2, it.h / 2))


def scale_items_about(items: list[BaseItem], s: float, anchor: QPointF) -> None:
    """Skaluje elementy proporcjonalnie względem punktu (zachowuje wzajemne położenie i obrót)."""
    if abs(s - 1.0) < 1e-6:
        return
    for it in items:
        c0 = _center(it)
        it.scale_uniform(s)
        it.setTransformOriginPoint(it.w / 2, it.h / 2)
        c1 = _center(it)
        target = anchor + (c0 - anchor) * s
        it.moveBy(target.x() - c1.x(), target.y() - c1.y())


def build_element(items: list[BaseItem], store_file=None, group: bool = True) -> dict:
    """Serializuje elementy do danych assetu.

    ``store_file(path) -> str`` kopiuje plik obrazu do biblioteki i zwraca nową ścieżkę.
    Przy ``group=True`` kilka obiektów zapisuje się jako jedna grupa (wstawiają się razem).
    """
    items = sorted(items, key=lambda i: i.zValue())
    r = selection_bounds(items)
    gid = new_uid() if group and len(items) > 1 else None
    out, files = [], []
    for n, it in enumerate(items):
        d = copy.deepcopy(it.to_dict())
        d["x"] -= r.x()
        d["y"] -= r.y()
        d["z"] = n
        d["props"]["locked"] = False
        if gid:
            d["props"]["group"] = gid
        if store_file is not None:
            for k in _FILE_KEYS:
                src = d["props"].get(k)
                if src:
                    new = store_file(src)
                    if new:
                        d["props"][k] = new
                        files.append(new)
        out.append(d)
    return {"version": ELEMENT_VERSION, "w": r.width(), "h": r.height(), "items": out,
            "files": sorted(set(files))}


def instantiate_element(data: dict, center: QPointF, max_w: float | None = None, max_h: float | None = None,
                        z0: float = 0) -> list[BaseItem]:
    """Tworzy nowe obiekty z danych elementu, wyśrodkowane w ``center``.

    Gdy element jest większy niż ``max_w`` × ``max_h``, zostaje proporcjonalnie pomniejszony.
    """
    w, h = float(data.get("w") or 1), float(data.get("h") or 1)
    ox, oy = center.x() - w / 2, center.y() - h / 2
    groups: dict[str, str] = {}
    items: list[BaseItem] = []
    for n, d in enumerate(data.get("items", [])):
        d = copy.deepcopy(d)
        d["x"] += ox
        d["y"] += oy
        d["z"] = z0 + n
        g = d["props"].get("group")
        if g:
            d["props"]["group"] = groups.setdefault(g, new_uid())
        items.append(item_from_dict(d, new_ids=True))
    s = 1.0
    if max_w and max_h:
        s = min(1.0, max_w / w, max_h / h)
    scale_items_about(items, s, center)
    if items:  # tekst nie skaluje się idealnie liniowo – dosuwamy całość dokładnie na środek
        d = center - selection_bounds(items).center()
        for it in items:
            it.moveBy(d.x(), d.y())
    return items


def element_files(data: dict) -> list[str]:
    return list(data.get("files", [])) if isinstance(data, dict) else []
