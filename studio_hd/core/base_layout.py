"""Layout bazowy nowych grafik (Ustawienia → Grafika) – osobno dla formatów poziomych, pionowych i kwadratowych."""
from __future__ import annotations

from pathlib import Path

from studio_hd.core.formats import get_format
from studio_hd.core.layouts import builtin_layouts, layout_to_artboard, user_layouts

ORIENTATIONS = {"landscape": "Poziome (YouTube…)", "portrait": "Pionowe (Rolki, Shorts…)", "square": "Kwadratowe"}


def key(orientation: str) -> str:
    return f"graphics/base_layout/{orientation}"


def layout_id(layout: dict) -> str:
    """Stały identyfikator: wbudowany po nazwie, własny po nazwie pliku."""
    return f"user:{Path(layout['file']).name}" if layout.get("file") else f"builtin:{layout['name']}"


def find(lid: str) -> dict | None:
    """Layout o identyfikatorze (None – brak albo usunięty)."""
    kind, _, _name = (lid or "").partition(":")
    pool = user_layouts() if kind == "user" else builtin_layouts() if kind == "builtin" else []
    return next((lt for lt in pool if layout_id(lt) == lid), None)


def base_layout(settings, orientation: str) -> dict | None:
    return find(str(settings.value(key(orientation), "") or "")) if settings is not None else None


def any_set(settings) -> bool:
    return settings is not None and any(settings.value(key(o), "") for o in ORIENTATIONS)


def base_artboard(settings, fmt_key: str, w: int | None = None, h: int | None = None, name: str | None = None,
                  master: bool = False) -> dict | None:
    """Nowa grafika w tym formacie z layoutu bazowego jego orientacji (inny rozmiar – przeskalowany); None – brak."""
    from studio_hd.core.reformat import reformat_artboard
    fmt = get_format(fmt_key, w, h)
    lt = base_layout(settings, fmt.orientation)
    if lt is None:
        return None
    ab = layout_to_artboard(lt, name=name, master=master)
    if (ab["w"], ab["h"]) != (fmt.w, fmt.h):
        ab = reformat_artboard(ab, fmt)
        ab.pop("source_uid", None)                # to nie jest wariant innej grafiki projektu
    ab.update({"format": fmt.key, "name": name or fmt.name, "is_master": master})
    return ab
