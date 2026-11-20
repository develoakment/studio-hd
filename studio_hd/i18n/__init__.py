"""Prosty system tłumaczeń: teksty w kodzie są po polsku i służą jako klucze.

Dla języka angielskiego tłumaczenie pobierane jest z ``en.json``. Brak wpisu
oznacza powrót do tekstu polskiego, więc aplikacja nigdy nie pokaże pustego napisu.
"""
from __future__ import annotations

import json
from pathlib import Path

_LANG = "pl"
_TABLE: dict[str, str] = {}
_DIR = Path(__file__).resolve().parent

LANGUAGES = {"pl": "Polski", "en": "English"}


def set_language(lang: str) -> None:
    global _LANG, _TABLE
    _LANG = lang if lang in LANGUAGES else "pl"
    _TABLE = {}
    if _LANG != "pl":
        f = _DIR / f"{_LANG}.json"
        if f.exists():
            _TABLE = json.loads(f.read_text(encoding="utf-8"))


def language() -> str:
    return _LANG


def tr(text: str) -> str:
    if _LANG == "pl":
        return text
    return _TABLE.get(text, text)
