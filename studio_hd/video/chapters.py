"""Rozdziały YouTube ze znaczników sekwencji (lista „0:00 Intro / 3:12 Boss…” do opisu filmu).

Źródło: znaczniki oznaczone jako rozdział (``marker["chapter"] = True``); gdy żaden nie jest oznaczony –
wszystkie znaczniki (zakres = jego początek). Zasady YouTube sprawdzane przez ``validate``: pierwszy rozdział
0:00, co najmniej 3 rozdziały, każdy co najmniej 10 s. Brak znacznika na samym początku – dopisujemy „Intro”
w 0:00 (YouTube bez tego nie pokaże rozdziałów).

Czas: ``M:SS`` (np. „3:12”), od godziny ``H:MM:SS`` („1:02:05”); sekundy obcinane (YouTube czyta całe sekundy).
Bez Qt – okno jest w ``ui/video/chapters_dialog.py``.
"""
from __future__ import annotations

from dataclasses import dataclass

from studio_hd.video.timeline import TICKS_PER_SECOND, Sequence

MIN_CHAPTERS = 3
MIN_LEN_S = 10
START_SNAP_S = 1.0          # znacznik w pierwszej sekundzie = rozdział od 0:00


@dataclass
class Chapter:
    seconds: int            # początek (całe sekundy względem początku filmu / zakresu)
    title: str
    marker: str = ""        # uid znacznika ("" – dopisany „Intro”)

    @property
    def stamp(self) -> str:
        return format_time(self.seconds)

    def line(self) -> str:
        return f"{self.stamp} {self.title}"


def format_time(seconds: float) -> str:
    """„M:SS”, od godziny „H:MM:SS”."""
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_time(text: str) -> int | None:
    """Odwrotność ``format_time`` („3:12” → 192); None – zły zapis."""
    parts = text.strip().split(":")
    if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        return None
    v = 0
    for p in parts:
        v = v * 60 + int(p)
    return v


def is_chapter(m: dict) -> bool:
    return bool(m.get("chapter"))


def source_markers(seq: Sequence) -> tuple[list[dict], bool]:
    """(znaczniki – źródło rozdziałów, czy to oznaczone rozdziały). Brak oznaczonych – wszystkie znaczniki."""
    marked = [m for m in seq.markers if is_chapter(m)]
    return (marked, True) if marked else (list(seq.markers), False)


def build(seq: Sequence, start: int = 0, end: int | None = None, intro: str = "Intro",
          unnamed: str = "Rozdział {n}") -> list[Chapter]:
    """Rozdziały w zakresie [start, end) (ticki; np. eksport zakresu I/O) – czasy względem ``start``."""
    end = seq.duration if end is None else end
    markers, _marked = source_markers(seq)
    out: list[Chapter] = []
    for m in sorted(markers, key=lambda x: int(x["time"])):
        t = int(m["time"])
        if t < start or t >= end:
            continue
        sec = int((t - start) // TICKS_PER_SECOND)
        if (t - start) < START_SNAP_S * TICKS_PER_SECOND:
            sec = 0
        title = str(m.get("name") or "").strip() or unnamed.format(n=len(out) + 1)
        if out and out[-1].seconds == sec:          # dwa znaczniki w tej samej sekundzie – zostaje pierwszy
            continue
        out.append(Chapter(sec, title, m["uid"]))
    if out and out[0].seconds != 0 or not out and markers:
        out.insert(0, Chapter(0, intro))
    return out


def lengths(chapters: list[Chapter], duration_s: float) -> list[float]:
    """Długość każdego rozdziału (do następnego albo do końca filmu)."""
    nxt = [c.seconds for c in chapters[1:]] + [duration_s]
    return [max(0.0, b - c.seconds) for c, b in zip(chapters, nxt)]


@dataclass
class Problem:
    code: str               # first | count | short
    text: str               # opis po polsku (UI tłumaczy przez tr z parametrami)
    params: dict
    chapter: int = -1       # numer rozdziału (dla „short”)


def validate(chapters: list[Chapter], duration_s: float) -> list[Problem]:
    """Zasady YouTube: pierwszy 0:00, co najmniej 3 rozdziały, każdy ≥ 10 s."""
    out: list[Problem] = []
    if chapters and chapters[0].seconds != 0:
        out.append(Problem("first", "Pierwszy rozdział musi zaczynać się od 0:00.", {}))
    if len(chapters) < MIN_CHAPTERS:
        out.append(Problem("count", "YouTube wymaga co najmniej {n} rozdziałów (jest {k}).",
                           {"n": MIN_CHAPTERS, "k": len(chapters)}))
    for i, (c, ln) in enumerate(zip(chapters, lengths(chapters, duration_s))):
        if ln < MIN_LEN_S:
            out.append(Problem("short", "Rozdział „{name}” ({at}) trwa {s} s – YouTube wymaga co najmniej {n} s.",
                               {"name": c.title, "at": c.stamp, "s": int(ln), "n": MIN_LEN_S}, i))
    return out


def text(chapters: list[Chapter]) -> str:
    return "\n".join(c.line() for c in chapters) + ("\n" if chapters else "")


def chapters_text(seq: Sequence, start: int = 0, end: int | None = None, **kw) -> str:
    return text(build(seq, start, end, **kw))
