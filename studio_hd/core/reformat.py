"""Automatyczne przekształcanie grafiki na inny format na podstawie sekcji i ról.

Każdy element ma rolę (jawną, z sekcji, w której leży, albo wywnioskowaną).
Elementy o tej samej roli tworzą blok, który przenoszony jest do odpowiedniego
"slotu" formatu docelowego. Tło zawsze wypełnia cały kadr (z punktem skupienia).
"""
from __future__ import annotations

import copy
import uuid

from PySide6.QtCore import QPointF, QRectF

from studio_hd.canvas.items import BaseItem, ImageItem, SectionItem, ShapeItem, TextItem, item_from_dict
from studio_hd.core.formats import Format, get_format

# sloty (x, y, w, h) – względem strefy bezpiecznej; "subject" względem całego kadru
SLOTS = {
    "landscape": {
        "title": (0.0, 0.04, 0.56, 0.62),
        "subtitle": (0.0, 0.70, 0.56, 0.26),
        "subject": (0.50, 0.04, 0.50, 0.96),
        "logo": (0.84, 0.0, 0.16, 0.18),
    },
    "portrait": {
        "title": (0.0, 0.02, 1.0, 0.30),
        "subtitle": (0.0, 0.33, 1.0, 0.12),
        "subject": (0.0, 0.44, 1.0, 0.46),
        "logo": (0.0, 0.92, 0.32, 0.08),
    },
    "square": {
        "title": (0.0, 0.0, 1.0, 0.34),
        "subtitle": (0.0, 0.36, 1.0, 0.12),
        "subject": (0.08, 0.44, 0.84, 0.56),
        "logo": (0.80, 0.88, 0.20, 0.12),
    },
}

BLOCK_ROLES = ("title", "subtitle", "subject", "logo")


def _orientation(w: float, h: float) -> str:
    a = w / h
    if a > 1.15:
        return "landscape"
    if a < 0.87:
        return "portrait"
    return "square"


def _area(r: QRectF) -> float:
    return max(0.0, r.width()) * max(0.0, r.height())


def assign_roles(items: list[BaseItem], W: float, H: float) -> dict[str, str]:
    """Zwraca mapę uid -> rola."""
    roles: dict[str, str] = {}
    sections = [i for i in items if isinstance(i, SectionItem)]
    canvas = W * H
    for it in items:
        if it.props.get("role"):
            roles[it.uid] = it.props["role"]
    for it in items:
        if it.uid in roles:
            continue
        c = it.scene_bounds().center()
        for s in sorted(sections, key=lambda s: _area(s.scene_bounds())):
            if s.props["role"] in ("background", "") or s is it:
                continue
            if s.scene_bounds().contains(c):
                roles[it.uid] = s.props["role"]
                break
    texts = [i for i in items if isinstance(i, TextItem) and i.uid not in roles]
    if texts and "title" not in roles.values():
        big = max(texts, key=lambda t: t.props["font_size"])
        roles[big.uid] = "title"
        texts.remove(big)
        if len(texts) == 1 and "subtitle" not in roles.values():
            roles[texts[0].uid] = "subtitle"
    for it in items:
        if it.uid in roles:
            continue
        a = _area(it.scene_bounds().intersected(QRectF(0, 0, W, H)))
        if isinstance(it, ImageItem) and a >= 0.7 * canvas:
            roles[it.uid] = "background"
        elif isinstance(it, ShapeItem) and a >= 0.85 * canvas:
            roles[it.uid] = "background"
    images = [i for i in items if isinstance(i, ImageItem) and i.uid not in roles]
    if images and "subject" not in roles.values():
        big = max(images, key=lambda i: _area(i.scene_bounds()))
        roles[big.uid] = "subject"
    for it in items:
        roles.setdefault(it.uid, "decor")
    return roles


def _place_item(it: BaseItem, s: float, tx: float, ty: float) -> None:
    """Skaluje element jednolicie względem (0,0) sceny i przesuwa o (tx, ty)."""
    c = it.mapToScene(QPointF(it.w / 2, it.h / 2))
    it.scale_uniform(s)
    nc = QPointF(c.x() * s + tx, c.y() * s + ty)
    it.setPos(nc.x() - it.w / 2, nc.y() - it.h / 2)


def _fit(src: QRectF, slot: QRectF, valign: str = "center", halign: str = "center") -> tuple[float, float, float]:
    s = min(slot.width() / max(1e-6, src.width()), slot.height() / max(1e-6, src.height()))
    nw, nh = src.width() * s, src.height() * s
    if halign == "left":
        x = slot.x()
    elif halign == "right":
        x = slot.right() - nw
    else:
        x = slot.x() + (slot.width() - nw) / 2
    if valign == "bottom":
        y = slot.bottom() - nh
    elif valign == "top":
        y = slot.y()
    else:
        y = slot.y() + (slot.height() - nh) / 2
    return s, x - src.x() * s, y - src.y() * s


def _clamp_block(items: list[BaseItem], area: QRectF) -> None:
    b = QRectF()
    for it in items:
        b = b.united(it.scene_bounds())
    if b.isEmpty():
        return
    if b.width() > area.width() or b.height() > area.height():
        s = min(area.width() / b.width(), area.height() / b.height())
        cx, cy = b.center().x(), b.center().y()
        for it in items:
            _place_item(it, s, cx - cx * s, cy - cy * s)
        b = QRectF()
        for it in items:
            b = b.united(it.scene_bounds())
    dx = dy = 0.0
    if b.left() < area.left():
        dx = area.left() - b.left()
    elif b.right() > area.right():
        dx = area.right() - b.right()
    if b.top() < area.top():
        dy = area.top() - b.top()
    elif b.bottom() > area.bottom():
        dy = area.bottom() - b.bottom()
    if dx or dy:
        for it in items:
            it.moveBy(dx, dy)


def _slot_rect(orient: str, role: str, fmt: Format) -> QRectF:
    x, y, w, h = SLOTS[orient][role]
    if role == "subject":
        return QRectF(x * fmt.w, y * fmt.h, w * fmt.w, h * fmt.h)
    sx, sy, sw, sh = fmt.safe
    return QRectF(sx + x * sw, sy + y * sh, w * sw, h * sh)


def reformat_artboard(src: dict, fmt: Format | str, keep_uid: bool = False) -> dict:
    if isinstance(fmt, str):
        fmt = get_format(fmt)
    W, H = float(src["w"]), float(src["h"])
    W2, H2 = float(fmt.w), float(fmt.h)
    items = [item_from_dict(copy.deepcopy(d)) for d in sorted(src["items"], key=lambda d: d.get("z", 0))]
    roles = assign_roles(items, W, H)
    by_uid = {i.uid: i for i in items}
    groups: dict[str, list[BaseItem]] = {}
    for it in items:
        groups.setdefault(roles[it.uid], []).append(it)

    # dekoracje mocno zachodzące na blok dołączają do niego (np. ramka pod tytułem)
    for deco in list(groups.get("decor", [])):
        db = deco.scene_bounds()
        best, best_ratio = None, 0.0
        for role in BLOCK_ROLES:
            members = [m for m in groups.get(role, []) if m is not deco]
            if not members:
                continue
            gb = QRectF()
            for m in members:
                gb = gb.united(m.scene_bounds())
            ratio = _area(db.intersected(gb)) / max(1.0, _area(db))
            if ratio > best_ratio:
                best, best_ratio = role, ratio
        if best and best_ratio >= 0.5:
            groups["decor"].remove(deco)
            groups[best].append(deco)

    same = _orientation(W, H) == fmt.orientation
    orient = fmt.orientation
    safe = QRectF(*fmt.safe)
    canvas2 = QRectF(0, 0, W2, H2)
    rel_s = min(W2 / W, H2 / H)
    rel_tx, rel_ty = (W2 - W * rel_s) / 2, (H2 - H * rel_s) / 2

    # tło – wypełnia cały kadr
    for it in groups.get("background", []):
        if isinstance(it, ImageItem):
            it.set_geometry(0, 0, W2, H2, 0)
            it.fit_cover()
        elif isinstance(it, (ShapeItem, SectionItem)):
            it.set_geometry(0, 0, W2, H2, 0)
        else:
            _place_item(it, rel_s, rel_tx, rel_ty)

    for role in BLOCK_ROLES:
        members = groups.get(role, [])
        if not members:
            continue
        sec = [m for m in members if isinstance(m, SectionItem)]
        src_rect = QRectF()
        for m in (sec or members):
            src_rect = src_rect.united(m.scene_bounds())
        if src_rect.isEmpty():
            continue
        if same:
            for m in members:
                _place_item(m, rel_s, rel_tx, rel_ty)
        else:
            slot = _slot_rect(orient, role, fmt)
            texts = [m for m in members if isinstance(m, TextItem)]
            if len(members) == 1 and len(texts) == 1:
                t = texts[0]
                ref = min(W2, H2) / min(W, H)
                t.scale_props(ref)
                if orient != "landscape":
                    t.props["align"] = "center"
                t.fit_into(slot.width(), slot.height())
                x = slot.x() + (slot.width() - t.w) / 2 if t.props["align"] == "center" else slot.x()
                y = slot.y() + (slot.height() - t.h) / 2
                t.setRotation(t.rotation())
                t.setPos(x, y)
            else:
                valign = "bottom" if role == "subject" else "center"
                s, tx, ty = _fit(src_rect, slot, valign)
                for m in members:
                    _place_item(m, s, tx, ty)
        _clamp_block(members, canvas2 if role == "subject" else safe)

    for it in groups.get("decor", []):
        _place_item(it, rel_s, rel_tx, rel_ty)
        _clamp_block([it], canvas2)

    # elementy, które wypadły poza kadr (np. dekoracje), zostają – użytkownik może je poprawić
    out_items = []
    for it in items:
        d = it.to_dict()
        out_items.append(d)
    _ = by_uid
    return {
        "uid": src["uid"] if keep_uid else uuid.uuid4().hex[:10],
        "name": fmt.name,
        "format": fmt.key,
        "w": fmt.w,
        "h": fmt.h,
        "bg_color": src.get("bg_color", "#ffffff"),
        "bg_transparent": src.get("bg_transparent", False),
        "is_master": False,
        "source_uid": src.get("uid", ""),
        "items": out_items,
    }
