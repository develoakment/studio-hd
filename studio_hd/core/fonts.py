"""Obsługiwane formaty czcionek i konwersja WOFF → TTF/OTF.

Qt (``QFontDatabase.addApplicationFont``) ładuje TrueType, OpenType oraz ich kolekcje.
WOFF 1.0 to te same tabele sfnt skompresowane zlib-em – rozpakowujemy go przy imporcie.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

# rozszerzenie -> opis formatu (teksty po polsku = klucze tłumaczeń)
FONT_FORMATS: dict[str, str] = {
    ".ttf": "TrueType",
    ".otf": "OpenType",
    ".ttc": "Kolekcja TrueType (kilka krojów w jednym pliku)",
    ".otc": "Kolekcja OpenType",
    ".woff": "Web Open Font Format 1.0 (konwertowany do TTF/OTF przy imporcie)",
}

# znane, ale nieobsługiwane formaty -> powód
UNSUPPORTED_FONTS: dict[str, str] = {
    ".woff2": "WOFF2 nie jest obsługiwany – przekonwertuj czcionkę do TTF lub OTF (np. w narzędziu online).",
    ".eot": "EOT to przestarzały format przeglądarek – użyj wersji TTF lub OTF.",
    ".fon": "Czcionki bitmapowe .fon nie skalują się – użyj wersji TTF lub OTF.",
    ".fnt": "Czcionki bitmapowe .fnt nie skalują się – użyj wersji TTF lub OTF.",
    ".pfb": "PostScript Type 1 nie jest obsługiwany – użyj wersji OTF.",
    ".pfm": "PostScript Type 1 nie jest obsługiwany – użyj wersji OTF.",
    ".afm": "Plik .afm zawiera tylko metryki, nie kształty liter.",
}

FONT_EXT = set(FONT_FORMATS)


class FontFormatError(ValueError):
    pass


def font_filter_string() -> str:
    """Wzorzec dla QFileDialog, np. ``*.ttf *.otf …``."""
    return " ".join("*" + e for e in FONT_FORMATS)


def woff_to_sfnt(data: bytes) -> tuple[bytes, str]:
    """Rozpakowuje WOFF 1.0 do zwykłego pliku sfnt. Zwraca (dane, rozszerzenie .ttf/.otf)."""
    if len(data) < 44 or data[:4] != b"wOFF":
        raise FontFormatError("To nie jest poprawny plik WOFF")
    flavor, _length, num, _res, total_sfnt = struct.unpack(">IIHHI", data[4:20])
    entries = []
    for i in range(num):
        off = 44 + 20 * i
        tag, t_off, comp_len, orig_len, checksum = struct.unpack(">4sIIII", data[off:off + 20])
        raw = data[t_off:t_off + comp_len]
        if comp_len < orig_len:
            try:
                raw = zlib.decompress(raw)
            except zlib.error as e:
                raise FontFormatError(f"Uszkodzona tabela {tag!r}: {e}") from e
        if len(raw) != orig_len:
            raise FontFormatError(f"Nieprawidłowa długość tabeli {tag!r}")
        entries.append((tag, checksum, raw))
    entries.sort(key=lambda e: e[0])
    # nagłówek sfnt
    max_pow2 = 1
    while max_pow2 * 2 <= num:
        max_pow2 *= 2
    search_range = max_pow2 * 16
    entry_selector = max_pow2.bit_length() - 1
    range_shift = num * 16 - search_range
    out = bytearray(struct.pack(">IHHHH", flavor, num, search_range, entry_selector, range_shift))
    offset = 12 + 16 * num
    directory = bytearray()
    body = bytearray()
    for tag, checksum, raw in entries:
        directory += struct.pack(">4sIII", tag, checksum, offset + len(body), len(raw))
        body += raw + b"\0" * ((4 - len(raw) % 4) % 4)
    out += directory + body
    ext = ".otf" if flavor == 0x4F54544F else ".ttf"  # 'OTTO' = OpenType/CFF
    return bytes(out), ext


def check_font_path(path: str | Path) -> str | None:
    """Zwraca powód odrzucenia pliku czcionki albo None, gdy format jest obsługiwany."""
    ext = Path(path).suffix.lower()
    if ext in UNSUPPORTED_FONTS:
        return UNSUPPORTED_FONTS[ext]
    if ext not in FONT_FORMATS:
        return "Nieobsługiwany format pliku"
    return None
