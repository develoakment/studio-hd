"""Presety formatów social media wraz ze strefami bezpiecznymi."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Format:
    key: str
    name: str
    platform: str
    w: int
    h: int
    # bezpieczny obszar (x, y, w, h) w pikselach – tu trzymamy treść
    safe: tuple[int, int, int, int]
    # obszary zasłaniane przez interfejs platformy (do podglądu)
    covered: tuple[tuple[int, int, int, int, str], ...] = field(default_factory=tuple)
    # dodatkowe przycięcia (np. siatka profilu IG) (x, y, w, h, opis)
    crops: tuple[tuple[int, int, int, int, str], ...] = field(default_factory=tuple)
    max_bytes: int = 0  # limit rozmiaru pliku (0 = brak)

    @property
    def aspect(self) -> float:
        return self.w / self.h

    @property
    def orientation(self) -> str:
        a = self.aspect
        if a > 1.15:
            return "landscape"
        if a < 0.87:
            return "portrait"
        return "square"


_VERTICAL_COVERED = (
    (0, 0, 1080, 220, "Nagłówek aplikacji"),
    (0, 1500, 1080, 420, "Opis i dźwięk"),
    (940, 860, 140, 640, "Przyciski akcji"),
)

FORMATS: dict[str, Format] = {
    f.key: f
    for f in [
        Format("yt_thumb", "Miniatura YouTube", "YouTube", 1280, 720, (48, 40, 1184, 640),
               covered=((1130, 650, 130, 50, "Czas trwania"),), max_bytes=2 * 1024 * 1024),
        Format("ig_reel", "Okładka rolki Instagram", "Instagram", 1080, 1920, (60, 250, 860, 1250),
               covered=_VERTICAL_COVERED, crops=((0, 240, 1080, 1440, "Siatka profilu 3:4"),
                                                  (0, 420, 1080, 1080, "Kadr 1:1"))),
        Format("ig_post", "Post Instagram 1:1", "Instagram", 1080, 1080, (60, 60, 960, 960)),
        Format("ig_portrait", "Post Instagram 4:5", "Instagram", 1080, 1350, (60, 60, 960, 1230),
               crops=((0, 0, 1080, 1350, "Siatka profilu"),)),
        Format("ig_story", "Story Instagram", "Instagram", 1080, 1920, (60, 250, 960, 1340),
               covered=((0, 0, 1080, 220, "Pasek postępu i profil"), (0, 1640, 1080, 280, "Odpowiedź"))),
        Format("yt_short", "Okładka YouTube Shorts", "YouTube", 1080, 1920, (60, 250, 860, 1250),
               covered=_VERTICAL_COVERED),
        Format("tiktok", "Okładka TikTok", "TikTok", 1080, 1920, (60, 250, 860, 1200),
               covered=((0, 0, 1080, 200, "Zakładki"), (0, 1450, 1080, 470, "Opis"),
                        (940, 800, 140, 700, "Przyciski")),
               crops=((0, 240, 1080, 1440, "Siatka profilu 3:4"), (0, 420, 1080, 1080, "Kadr 1:1"))),
        Format("fb_post", "Post Facebook", "Facebook", 1200, 630, (40, 40, 1120, 550)),
        Format("x_post", "Post X / Twitter", "X", 1600, 900, (50, 50, 1500, 800)),
        Format("yt_banner", "Baner kanału YouTube", "YouTube", 2560, 1440, (507, 508, 1546, 423),
               covered=((0, 0, 2560, 508, "Widoczne tylko na TV"), (0, 931, 2560, 509, "Widoczne tylko na TV"))),
    ]
}

DEFAULT_FORMAT = "yt_thumb"


def custom_format(w: int, h: int) -> Format:
    m = round(min(w, h) * 0.05)
    return Format("custom", f"Własny {w}×{h}", "Własny", w, h, (m, m, w - 2 * m, h - 2 * m))


def get_format(key: str, w: int | None = None, h: int | None = None) -> Format:
    if key in FORMATS:
        return FORMATS[key]
    return custom_format(w or 1280, h or 720)
