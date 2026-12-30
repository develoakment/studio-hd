"""Schowek systemowy dla danych programu (obiekty z Grafiki, klipy z osi): zapis z potwierdzeniem, odczyt bez awarii.

Windows ma jeden schowek dla wszystkich programów i tylko jeden może go otworzyć naraz (menedżer schowka, pulpit
zdalny, inny edytor). Qt próbuje wtedy ok. 0,3 s, zapisuje ostrzeżenie w logu i rezygnuje – bez błędu dla programu.
Po poprzedniej kopii zostaje sama zapowiedź: ``hasFormat`` mówi „jest”, a danych już nie ma (SHD-E-95DEF8)."""
from __future__ import annotations

import json
import time

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication, QImage

PUT_TRIES = 3               # każda próba to do ok. 0,3 s czekania w Qt
READ_TRIES = 5
READ_WAIT_S = 0.08


def has(mime: str) -> bool:
    md = QGuiApplication.clipboard().mimeData()
    return md is not None and md.hasFormat(mime)


def _data(mime: str) -> bytes:
    md = QGuiApplication.clipboard().mimeData()
    return bytes(md.data(mime)) if md is not None and md.hasFormat(mime) else b""


def put(mime: str, payload: bytes, image: QImage | None = None) -> bool:
    """Kopiuje dane (i ewentualnie obraz dla innych programów). False – schowek zajęty, dane w nim się nie znalazły."""
    for _i in range(PUT_TRIES):
        md = QMimeData()                        # nowy przy każdej próbie – nieudaną Qt usuwa razem z danymi
        md.setData(mime, payload)
        if image is not None:
            md.setImageData(image)
        QGuiApplication.clipboard().setMimeData(md)
        if _data(mime) == payload:
            return True
    return False


def read(mime: str) -> bytes:
    """Dane formatu; puste, gdy go nie ma albo mimo kilku prób nie da się ich odczytać."""
    for i in range(READ_TRIES):
        if i:
            time.sleep(READ_WAIT_S)
        raw = _data(mime)
        if raw or not has(mime):
            return raw
    return b""


def read_json(mime: str):
    """Dane JSON ze schowka; None – brak formatu, puste albo uszkodzone."""
    try:
        return json.loads(read(mime).decode("utf-8"))
    except ValueError:                          # także UnicodeDecodeError i JSONDecodeError
        return None
