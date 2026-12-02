"""Voice to text – napisy z nagranego głosu (etap 28: przygotowanie bez rozpoznawania mowy).

Silnik rozpoznawania (Whisper offline – etap 29) dostaje dźwięk i zwraca ``Segment``-y; reszta – zamiana segmentów
na napisy scenariusza w nowej linii na osi – jest tutaj i działa już teraz (testy na sztucznych segmentach).

- ``Segment(start_s, end_s, text)`` – czas względem początku **materiału** podanego silnikowi (pliku albo próbek),
- ``Engine`` (Protocol) – ``name``, ``available()``, ``reason``, ``transcribe(audio, ...)``; ``audio`` to ścieżka
  pliku **albo** ``Audio`` (próbki 16 kHz mono z widocznej części klipu – etap 29), ``task`` = "transcribe" |
  "translate" (etap 30 – tłumaczenie na angielski),
- ``NoEngine`` – dziś jedyny silnik: ``available()`` = False, powód „Rozpoznawanie mowy nie jest jeszcze dostępne”,
- ``captions_from_segments`` – segmenty → napisy scenariusza (styl „Narracja”) na ścieżce „Napisy – Głos”
  (nakładka nad obrazem, jedna na ścieżkę głosu); ponowne wygenerowanie dla tego samego klipu zastępuje jego napisy
  (``props["script"]["from"]`` = uid klipu głosu), ręcznie poprawione (``"edited": True``) zostają.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol

from studio_hd.video import script as SC
from studio_hd.video import timemap as TM
from studio_hd.video.timeline import Clip, Sequence, Track, frame_ticks, new_uid, s_to_ticks, snap_to_frame

TRACK_NAME = "Napisy – Głos"
DEFAULT_STYLE = "story"         # „Narracja” ze scenariusza (decyzja 10)
MIN_S = 0.7                     # krótsze segmenty łączone z sąsiadem
MAX_LINES = 2                   # dłuższe napisy dzielone (zdanie / maks. 2 linie)
MERGE_GAP_S = 0.35              # krótki segment łączony tylko z bliskim sąsiadem


@dataclass
class Segment:
    start_s: float
    end_s: float
    text: str


@dataclass
class Audio:
    """Próbki dla silnika (etap 29): mono float32, ``offset_s`` – czas pierwszej próbki w pliku klipu."""
    samples: object
    rate: int = 16000
    offset_s: float = 0.0


class Engine(Protocol):
    name: str
    reason: str

    def available(self) -> bool: ...

    def transcribe(self, audio, track: int = 0, language: str | None = None, task: str = "transcribe",
                   progress: Callable | None = None, cancel=None) -> list[Segment]: ...


@dataclass
class NoEngine:
    """Brak silnika rozpoznawania – przyciski „Voice to text” wyszarzone z podpowiedzią „wkrótce”."""
    name: str = "none"
    reason: str = "Rozpoznawanie mowy nie jest jeszcze dostępne"

    def available(self) -> bool:
        return False

    def transcribe(self, audio, track: int = 0, language: str | None = None, task: str = "transcribe",
                   progress: Callable | None = None, cancel=None) -> list[Segment]:
        raise RuntimeError(self.reason)


_ENGINE: Engine | None = None


def engine() -> Engine:
    """Bieżący silnik (dziś zawsze ``NoEngine``; etap 29 podstawi Whisper). Testy mogą podmienić ``set_engine``."""
    return _ENGINE if _ENGINE is not None else NoEngine()


def set_engine(e: Engine | None) -> None:
    global _ENGINE
    _ENGINE = e


# ---------------------------------------------------------------- segmenty → napisy

def _merge_short(segs: list[Segment]) -> list[Segment]:
    """Segmenty krótsze niż ``MIN_S`` doklejone do sąsiada (najpierw poprzedniego, gdy blisko)."""
    out: list[Segment] = []
    for s in segs:
        if not s.text.strip():
            continue
        if out and (s.end_s - s.start_s < MIN_S or out[-1].end_s - out[-1].start_s < MIN_S) \
                and s.start_s - out[-1].end_s <= MERGE_GAP_S:
            p = out[-1]
            out[-1] = Segment(p.start_s, max(p.end_s, s.end_s), (p.text.strip() + " " + s.text.strip()).strip())
        else:
            out.append(Segment(s.start_s, s.end_s, s.text.strip()))
    return out


def _lines(seq: Sequence, st: dict, text: str) -> int:
    from studio_hd.video import elements as E
    data = SC.make_element(seq, st, text)
    d = E.single_text(data)
    if d is None:
        return 1
    from studio_hd.canvas.items.text import TEXT_DEFAULTS, layout_text
    lay = layout_text(dict(TEXT_DEFAULTS, **d["props"]))
    return max(1, len({round(r.baseline, 2) for r in lay.runs}))


def _split_long(seq: Sequence, st: dict, s: Segment) -> list[Segment]:
    """Napis dłuższy niż ``MAX_LINES`` linii przy szerokości stylu – dzielony po słowach, czas proporcjonalnie do
    liczby znaków."""
    words = s.text.split()
    if len(words) < 2 or _lines(seq, st, s.text) <= MAX_LINES:
        return [s]
    parts: list[str] = []
    cur: list[str] = []
    for w in words:
        trial = " ".join(cur + [w])
        if cur and _lines(seq, st, trial) > MAX_LINES:
            parts.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        parts.append(" ".join(cur))
    total = sum(len(p) for p in parts) or 1
    out, t = [], s.start_s
    for i, p in enumerate(parts):
        e = s.end_s if i == len(parts) - 1 else t + (s.end_s - s.start_s) * len(p) / total
        out.append(Segment(t, e, p))
        t = e
    return out


def voice_caption_track(seq: Sequence, voice_track: Track | None = None) -> Track:
    """Ścieżka „Napisy – Głos” (dla drugiej ścieżki głosu „Napisy – Głos 2”) – nakładka na wierzchu obrazu."""
    name = TRACK_NAME
    voices = [t for t in seq.audio_stack() if t.voice]
    if voice_track is not None and voice_track in voices and voices.index(voice_track) > 0:
        name = f"{TRACK_NAME} {voices.index(voice_track) + 1}"
    for t in seq.visual_stack():
        if t.name == name:
            return t
    return seq.add_track("overlay", name)


def captions_from_segments(seq: Sequence, clip: Clip, segments: list[Segment], style_id: str | None = DEFAULT_STYLE,
                           track_name: str | None = None, anims: dict | None = None) -> list[Clip]:
    """Napisy scenariusza z segmentów rozpoznanej mowy klipu głosu ``clip`` (wywołujący – w jednym ``doc.edit``).

    Czas segmentu (sekundy pliku) → czas osi przez ``timemap.timeline_time`` (przycięcie, prędkość, przesunięcie
    klipu); części poza widoczną częścią klipu są przycinane, całe poza nim – pomijane. Poprzednie nieedytowane
    napisy tego klipu znikają; ręcznie poprawione zostają (nowe w ich miejscu są pomijane)."""
    from studio_hd.video import edit
    st = SC.style(seq, style_id)
    fr = int(round(frame_ticks(seq.fps)))
    vt = edit.find_clip(seq, clip.uid)[0]
    if track_name:
        track = next((t for t in seq.visual_stack() if t.name == track_name), None) or \
            seq.add_track("overlay", track_name)
    else:
        track = voice_caption_track(seq, vt)
    kept: list[Clip] = []
    for t in seq.visual_stack():                 # poprzednie napisy tego klipu
        for c in list(t.clips):
            sc = c.props.get("script") if isinstance(c.props.get("script"), dict) else None
            if sc and sc.get("from") == clip.uid:
                if sc.get("edited"):
                    kept.append(c)
                else:
                    t.clips.remove(c)
    lo, hi = clip.start, clip.end
    segs = _merge_short(sorted(segments, key=lambda s: s.start_s))
    segs = [p for s in segs for p in _split_long(seq, st, s)]
    out: list[Clip] = []
    for s in segs:
        a = TM.timeline_time(clip, s_to_ticks(s.start_s))
        b = TM.timeline_time(clip, s_to_ticks(s.end_s))
        a, b = sorted((a, b))
        a, b = max(a, lo), min(b, hi)
        a, b = snap_to_frame(a, seq.fps), snap_to_frame(b, seq.fps)
        if out:
            a = max(a, out[-1].end)                  # segmenty silnika mogą na siebie nachodzić
        if b - a < fr:
            continue
        if any(k.start < b and a < k.end for k in kept) or any(k.start < b and a < k.end for k in track.clips):
            continue                                 # poprawiony ręcznie albo napis innego klipu
        data = SC.make_element(seq, st, s.text)
        c = Clip(new_uid(), "", a, 0, b - a, "element", "", SC._name(s.text),
                 props={"element": data, "script": {"style": st["id"], "from": clip.uid},
                        "rect": SC.place(seq, st, data["w"], data["h"])})
        if anims:
            from studio_hd.video.presets import apply_anims
            apply_anims(c, anims)
        track.clips.append(c)
        out.append(c)
    if not track.clips:
        edit.remove_track(seq, track.uid)
    return out
