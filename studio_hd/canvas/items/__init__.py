"""Rejestr typów elementów płótna."""
from __future__ import annotations

from studio_hd.canvas.items.base import BaseItem, ROLES, BLEND_MODES, new_uid
from studio_hd.canvas.items.image import ImageItem
from studio_hd.canvas.items.section import SectionItem
from studio_hd.canvas.items.shape import ShapeItem
from studio_hd.canvas.items.stroke import StrokeItem
from studio_hd.canvas.items.text import TextItem

ITEM_TYPES: dict[str, type[BaseItem]] = {
    cls.TYPE: cls for cls in (ShapeItem, TextItem, ImageItem, StrokeItem, SectionItem)
}


def item_from_dict(d: dict, new_ids: bool = False) -> BaseItem:
    cls = ITEM_TYPES[d["type"]]
    item = cls(d.get("props", {}), d.get("w", 100), d.get("h", 100), uid=None if new_ids else d.get("uid"))
    if isinstance(item, TextItem):
        item.relayout(anchor=False)
    else:
        item._set_size_raw(d.get("w", 100), d.get("h", 100))
    item.setTransformOriginPoint(item.w / 2, item.h / 2)
    item.setRotation(d.get("rotation", 0))
    item.setPos(d.get("x", 0), d.get("y", 0))
    item.setZValue(d.get("z", 0))
    return item


__all__ = ["BaseItem", "ImageItem", "SectionItem", "ShapeItem", "StrokeItem", "TextItem", "ITEM_TYPES",
           "item_from_dict", "ROLES", "BLEND_MODES", "new_uid"]
