"""Domyślne ustawienia Shortsów: szablon, napisy i wzór nazwy okna „Szablon pionowy” (Ustawienia → Tryb Wideo → Shortsy)."""
from __future__ import annotations

from studio_hd.core import folder_templates as FT
from studio_hd.i18n import tr
from studio_hd.video.layouts import FACECAM_SHARE, TEMPLATES, TITLE_STYLE

NAME_PATTERN = "{highlight}"
NAME_VARS = {"highlight": "highlight", "źródło": "źródło", "zrodlo": "źródło", "source": "źródło",
             "projekt": "projekt", "project": "projekt", "nr": "nr", "no": "nr"}
KEYS = ("template", "top_from_name", "top_text", "bottom_text", "style", "blur_bg", "facecam_share", "name_pattern")


def defaults() -> dict:
    """Szablon bazowy: napis u góry / gra na środku / napis na dole; napis u góry to własny tekst."""
    return {"template": "titles", "top_from_name": False, "top_text": tr("TYTUŁ"), "bottom_text": tr("Subskrybuj!"),
            "style": TITLE_STYLE, "blur_bg": True, "facecam_share": round(FACECAM_SHARE * 100),
            "name_pattern": NAME_PATTERN}


def load(settings) -> dict:
    out = defaults()
    if settings is None:
        return out
    for k, dfl in list(out.items()):
        v = settings.value(f"shorts/{k}", None)
        if v is None:
            continue
        if isinstance(dfl, bool):
            out[k] = v in (True, "true", "True", "1", 1)
        elif isinstance(dfl, int):
            try:
                out[k] = min(60, max(20, int(v)))
            except (TypeError, ValueError):
                pass
        else:
            out[k] = str(v).strip()
    if out["template"] not in TEMPLATES:
        out["template"] = "titles"
    out["name_pattern"] = out["name_pattern"] or NAME_PATTERN
    return out


def save(settings, values: dict) -> None:
    """Zapis; wartość równa domyślnej usuwa klucz (teksty domyślne idą za językiem interfejsu)."""
    dfl = defaults()
    for k in KEYS:
        v = values.get(k, dfl[k])
        if v == dfl[k]:
            settings.remove(f"shorts/{k}")
        else:
            settings.setValue(f"shorts/{k}", v)


def short_name(pattern: str, highlight: str, source: str = "", project: str = "", nr: int = 1) -> str:
    """Nazwa Shorta z wzoru. Pusta zmienna znika razem z separatorem; pusty wynik – nazwa highlightu."""
    return FT.render((pattern or "").strip() or NAME_PATTERN,
                     {"highlight": highlight, "źródło": source, "projekt": project, "nr": str(nr)},
                     NAME_VARS, safe=False) or highlight
