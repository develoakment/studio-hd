"""Layouty: predefiniowane szablony z placeholderami oraz layouty zapisane przez użytkownika."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from studio_hd.canvas.items import SectionItem, ShapeItem, TextItem
from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
from studio_hd.core.formats import get_format
from studio_hd.paths import layouts_dir


class _B:
    """Pomocnik budujący artboard z elementów."""

    def __init__(self, fmt_key: str, bg: str = "#16161d"):
        f = get_format(fmt_key)
        self.f = f
        self.items: list = []
        self.bg = bg

    def _add(self, it):
        it.setZValue(len(self.items) + 1)
        self.items.append(it)
        return it

    def section(self, role, x, y, w, h, label="", placeholder=True):
        s = SectionItem({"role": role, "placeholder": placeholder, "label": label}, w, h)
        s.set_geometry(x, y, w, h)
        return self._add(s)

    def shape(self, kind, x, y, w, h, rot=0, **props):
        s = ShapeItem({"kind": kind, **props}, w, h)
        s.set_geometry(x, y, w, h, rot)
        return self._add(s)

    def text(self, text, x, y, style="YouTube klasyk", size=110, anchor="tl", rot=0, **props):
        p = dict(BUILTIN_TEXT_STYLES.get(style, {}))
        p.update({"text": text, "font_size": size})
        p.update(props)
        t = TextItem(p)
        if anchor == "c":
            x -= t.w / 2
            y -= t.h / 2
        elif anchor == "tc":
            x -= t.w / 2
        t.set_geometry(x, y, t.w, t.h, rot)
        return self._add(t)

    def build(self, name: str, desc: str) -> dict:
        return {"name": name, "description": desc, "builtin": True, "format": self.f.key, "w": self.f.w,
                "h": self.f.h, "bg_color": self.bg, "items": [i.to_dict() for i in self.items]}


def builtin_layouts() -> list[dict]:
    out = []
    # 1. Twarz + duży tytuł (YT)
    b = _B("yt_thumb")
    b.section("background", 0, 0, 1280, 720, "Tło")
    b.section("subject", 640, 40, 640, 680, "Osoba / obiekt")
    b.text("TWÓJ\n[MOCNY] TYTUŁ", 60, 140, size=128)
    b.text("podtytuł albo liczba", 64, 560, style="Ramka", size=44, role="subtitle")
    out.append(b.build("Twarz + duży tytuł", "Klasyczna miniatura: osoba po prawej, tytuł po lewej"))

    # 2. Przed / Po
    b = _B("yt_thumb", "#000000")
    b.section("subject", 0, 0, 640, 720, "Przed")
    b.section("decor", 640, 0, 640, 720, "Po")
    b.shape("rect", 636, 0, 8, 720, fill="#ffffff")
    b.text("PRZED", 40, 40, style="Ramka", size=60, bg_color="#ff2d2d", color="#ffffff", role="title")
    b.text("PO", 1100, 40, style="Ramka", size=60, bg_color="#00c853", color="#ffffff", role="subtitle")
    b.shape("arrow", 560, 300, 160, 120, fill="#ffd400", stroke_color="#000000", stroke_width=6, role="decor")
    out.append(b.build("Przed / Po", "Porównanie dwóch zdjęć ze strzałką"))

    # 3. Top 3
    b = _B("yt_thumb", "#101018")
    b.section("background", 0, 0, 1280, 720, "Tło")
    for i in range(3):
        x = 70 + i * 390
        b.section("subject" if i == 1 else "decor", x, 250, 360, 360, f"Miejsce {i + 1}")
        b.shape("ellipse", x - 20, 230, 90, 90, fill="#ffd400", stroke_color="#000000", stroke_width=5)
        b.text(str(i + 1), x + 25, 275, style="YouTube klasyk", size=64, anchor="c", color="#000000",
               outline1_width=0, shadow=False)
    b.text("TOP 3 [NAJLEPSZE]", 640, 40, style="Żółty krzyk", size=110, anchor="tc", align="center")
    out.append(b.build("Top 3", "Ranking trzech rzeczy z numerkami"))

    # 4. Split 50/50 z blokiem koloru
    b = _B("yt_thumb")
    b.shape("rect", 0, 0, 640, 720, fill_type="linear", fill="#7c5cff", fill2="#ff3d8b", grad_angle=60, role="background")
    b.section("subject", 640, 0, 640, 720, "Zdjęcie")
    b.text("JAK TO\nZROBIĆ?", 60, 220, style="Minimal", size=120, font_family="Arial Black")
    out.append(b.build("Split 50/50", "Kolorowy blok z tytułem i zdjęcie"))

    # 5. Reaction
    b = _B("yt_thumb")
    b.section("background", 0, 0, 1280, 720, "Zrzut ekranu / tło")
    b.section("subject", 820, 300, 420, 420, "Twoja reakcja")
    b.text("NIE WIERZĘ!", 50, 50, style="Żółty krzyk", size=120, rot=-4)
    b.shape("arrow", 520, 360, 300, 110, rot=20, fill="#ff2d2d", stroke_color="#ffffff", stroke_width=6, role="decor")
    out.append(b.build("Reakcja", "Tło-zrzut, Twoja twarz w rogu i strzałka"))

    # 6. Rolka: tytuł + osoba
    b = _B("ig_reel")
    b.section("background", 0, 0, 1080, 1920, "Tło")
    b.section("subject", 0, 760, 1080, 920, "Osoba")
    b.text("3 TRIKI\nKTÓRYCH [NIE ZNASZ]", 540, 300, style="YouTube klasyk", size=110, anchor="tc", align="center")
    out.append(b.build("Rolka: tytuł + osoba", "Okładka rolki z tytułem w strefie bezpiecznej"))

    # 7. Rolka: tip / numer
    b = _B("ig_reel", "#0f0f14")
    b.shape("rect", 0, 0, 1080, 1920, fill_type="linear", fill="#1d1b4b", fill2="#7c5cff", grad_angle=90, role="background")
    b.text("#1", 540, 270, style="Neon", size=220, anchor="tc", align="center", role="logo")
    b.text("TIP DNIA", 540, 560, style="Ramka", size=80, anchor="tc", align="center", role="title")
    b.section("subject", 120, 760, 840, 760, "Zdjęcie")
    out.append(b.build("Rolka: tip dnia", "Duży numer, tytuł i zdjęcie w ramce"))

    # 8. Post: cytat
    b = _B("ig_post")
    b.shape("rect", 0, 0, 1080, 1080, fill_type="radial", fill="#2b2b45", fill2="#0d0d12", role="background")
    b.shape("rect", 80, 80, 920, 920, fill_type="none", stroke_color="#ffd400", stroke_width=4, radius=30)
    b.text("„Najlepszy moment\nna start jest\n[teraz].”", 540, 380, style="Minimal", size=72, anchor="tc",
           align="center", role="title")
    b.section("logo", 440, 840, 200, 120, "Logo")
    out.append(b.build("Post: cytat", "Cytat w ramce z miejscem na logo"))

    # 9. Pusty z sekcjami
    b = _B("yt_thumb", "#202028")
    b.section("background", 0, 0, 1280, 720, "Tło")
    b.section("subject", 760, 60, 480, 660, "Obiekt")
    b.section("title", 50, 60, 680, 400, "Tytuł", placeholder=False)
    b.section("logo", 50, 560, 180, 120, "Logo")
    out.append(b.build("Siatka sekcji", "Same strefy – wstawiaj własne elementy"))
    return out


def user_layouts() -> list[dict]:
    out = []
    for f in sorted(layouts_dir().glob("*.json"), key=lambda p: -p.stat().st_mtime):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            d["builtin"] = False
            d["file"] = str(f)
            out.append(d)
        except Exception:
            continue
    return out


def save_user_layout(name: str, artboard: dict, keep_assets: bool = False) -> str:
    items = []
    for it in artboard["items"]:
        if it["type"] == "image" and not keep_assets:
            continue
        items.append(it)
    if not keep_assets:
        # placeholdery tracą przypisane obrazy
        for it in items:
            if it["type"] == "section":
                it["props"]["content_uid"] = ""
    d = {"name": name, "description": "", "format": artboard["format"], "w": artboard["w"], "h": artboard["h"],
         "bg_color": artboard["bg_color"], "items": items, "created": time.time()}
    f = layouts_dir() / f"{uuid.uuid4().hex[:8]}.json"
    f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return str(f)


def delete_user_layout(path: str) -> None:
    Path(path).unlink(missing_ok=True)


def layout_to_artboard(layout: dict, name: str | None = None, master: bool = True) -> dict:
    import copy
    return {"uid": uuid.uuid4().hex[:10], "name": name or get_format(layout["format"], layout["w"], layout["h"]).name,
            "format": layout["format"], "w": layout["w"], "h": layout["h"],
            "bg_color": layout.get("bg_color", "#ffffff"), "bg_transparent": False, "is_master": master,
            "items": copy.deepcopy(layout["items"])}
