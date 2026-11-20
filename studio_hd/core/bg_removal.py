"""Opcjonalne usuwanie tła AI (rembg). Moduł działa także, gdy rembg nie jest zainstalowane."""
from __future__ import annotations

import importlib.util

from PIL import Image

INSTALL_CMD = "pip install \"rembg[cpu]\""
_session = None


def is_available() -> bool:
    return importlib.util.find_spec("rembg") is not None


def remove_background(path: str, model: str = "isnet-general-use") -> Image.Image:
    """Zwraca obraz RGBA z przezroczystym tłem. Pierwsze wywołanie pobiera model (~170 MB)."""
    global _session
    from rembg import new_session, remove  # import leniwy – ciężka biblioteka

    if _session is None:
        try:
            _session = new_session(model)
        except Exception:
            _session = new_session("u2net")
    img = Image.open(path).convert("RGBA")
    out = remove(img, session=_session, post_process_mask=True)
    return out.convert("RGBA")
