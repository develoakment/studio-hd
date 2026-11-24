"""Ścieżki danych użytkownika (biblioteka, layouty, autosave)."""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
RESOURCES_DIR = PACKAGE_DIR / "resources"


def data_root() -> Path:
    """Katalog danych programu – bez tworzenia (odczyt, który nie powinien zostawiać śladów)."""
    override = os.environ.get("STUDIOHD_DATA")
    if override:
        return Path(override)
    return Path(os.environ.get("APPDATA", Path.home() / ".config")) / "StudioHD"


def data_dir() -> Path:
    base = data_root()
    base.mkdir(parents=True, exist_ok=True)
    return base


def sub_dir(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def library_dir() -> Path:
    return sub_dir("library")


def thumbs_dir() -> Path:
    return sub_dir("library/thumbs")


def layouts_dir() -> Path:
    return sub_dir("layouts")


def autosave_dir() -> Path:
    return sub_dir("autosave")


def work_dir() -> Path:
    """Katalog roboczy na rozpakowane projekty i pliki tymczasowe."""
    return sub_dir("work")


def media_cache_dir() -> Path:
    """Cache trybu Wideo: miniatury klatek, paski podglądu, fale dźwięku (klucz = sygnatura pliku)."""
    return sub_dir("cache/media")
