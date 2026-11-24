"""Formaty sekwencji Trybu Wideo (presety, liczby klatek) – lekki moduł bez PyAV i widżetów.

Używa go okno startowe (``ui/dialogs.StartDialog``) i ``ui/video/workspace.SequenceDialog``.
"""
from __future__ import annotations

from fractions import Fraction

SEQ_PRESETS = [
    ("YouTube 16:9 – 1080p 60 kl/s", 1920, 1080, Fraction(60)),
    ("Shorts / TikTok / Reels 9:16 – 1080×1920 60 kl/s", 1080, 1920, Fraction(60)),
    ("YouTube 16:9 – 1440p 60 kl/s", 2560, 1440, Fraction(60)),
    ("YouTube 16:9 – 1080p 30 kl/s", 1920, 1080, Fraction(30)),
    ("Kwadrat 1:1 – 1080×1080 30 kl/s", 1080, 1080, Fraction(30)),
]
FPS_CHOICES = [("23,976", Fraction(24000, 1001)), ("24", Fraction(24)), ("25", Fraction(25)),
               ("29,97", Fraction(30000, 1001)), ("30", Fraction(30)), ("50", Fraction(50)),
               ("59,94", Fraction(60000, 1001)), ("60", Fraction(60))]


def fps_label(fps: Fraction) -> str:
    for label, v in FPS_CHOICES:
        if v == fps:
            return label
    return f"{float(fps):.3f}".rstrip("0").rstrip(".").replace(".", ",")


def fps_text(fps: Fraction) -> str:
    """Zapis liczby klatek w wyniku okna startowego: ``"60/1"``, ``"30000/1001"``."""
    fps = Fraction(fps)
    return f"{fps.numerator}/{fps.denominator}"


def parse_fps(text) -> Fraction:
    """Odwrotność ``fps_text`` (przyjmuje też liczbę i ``Fraction``)."""
    return Fraction(str(text)) if not isinstance(text, Fraction) else text
