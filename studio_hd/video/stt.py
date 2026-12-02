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

Etap 29: silnik Whisper (``stt_whisper.WhisperEngine``, offline, modele z ``stt_models``) – ``engine()`` zwraca go,
gdy jest zainstalowany model; inaczej ``NoEngine`` z powodem („Brak modelu – pobierz…”). Do tego: ``Segment.words``
(czasy słów – dzielenie długich napisów dokładnie między słowami), ``load_audio`` / ``audio_for_clip`` (próbki 16 kHz
mono widocznej części klipu, właściwy strumień nagrania wielościeżkowego), ``speech_regions`` (pomijanie długich cisz)
i ``is_hallucination`` (typowe „Dziękuję za obejrzenie” Whispera na ciszy).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Protocol

import numpy as np

from studio_hd.video import script as SC
from studio_hd.video import timemap as TM
from studio_hd.video.timeline import Clip, Sequence, Track, frame_ticks, new_uid, s_to_ticks, snap_to_frame

TRACK_NAME = "Napisy – Głos"
DEFAULT_STYLE = "story"         # „Narracja” ze scenariusza (decyzja 10)
MIN_S = 0.7                     # krótsze segmenty łączone z sąsiadem
MAX_LINES = 2                   # dłuższe napisy dzielone (zdanie / maks. 2 linie)
MERGE_GAP_S = 0.35              # krótki segment łączony tylko z bliskim sąsiadem
RATE = 16000                    # próbki dla silnika (Whisper: 16 kHz mono float32)
MARGIN_S = 0.5                  # margines dźwięku wokół widocznej części klipu
# wykrywanie mowy (pomijanie długich cisz przed modelem)
VAD_WIN_MS = 30
VAD_GAP_S = 1.0                 # krótsze przerwy – jeden fragment mowy
VAD_PAD_S = 0.4
VAD_MIN_S = 0.2
VAD_ABOVE_DB = 9.0              # głos = okno głośniejsze od szumu tła o tyle
VAD_RANGE_DB = (-62.0, -40.0)   # próg nigdy niższy / wyższy
# języki nagrania (kod Whisper, etykieta); "" = wykryj automatycznie
LANGUAGES = [("pl", "Polski"), ("", "Wykryj automatycznie"), ("en", "Angielski"), ("de", "Niemiecki"),
             ("es", "Hiszpański"), ("fr", "Francuski"), ("it", "Włoski"), ("cs", "Czeski"), ("uk", "Ukraiński"),
             ("ru", "Rosyjski"), ("pt", "Portugalski"), ("ja", "Japoński")]


@dataclass
class Segment:
    start_s: float
    end_s: float
    text: str
    words: list | None = None       # [(start_s, end_s, słowo)] – gdy silnik podał czasy słów (etap 29)

    def shifted(self, dt: float) -> "Segment":
        w = [(a + dt, b + dt, t) for a, b, t in self.words] if self.words else None
        return Segment(self.start_s + dt, self.end_s + dt, self.text, w)

    def to_json(self) -> list:
        return [round(self.start_s, 3), round(self.end_s, 3), self.text,
                [[round(a, 3), round(b, 3), t] for a, b, t in self.words] if self.words else None]

    @staticmethod
    def from_json(v) -> "Segment":
        w = [(float(a), float(b), str(t)) for a, b, t in v[3]] if len(v) > 3 and v[3] else None
        return Segment(float(v[0]), float(v[1]), str(v[2]), w)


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


NO_MODEL = "Brak modelu rozpoznawania mowy – pobierz go w Ustawieniach → Mowa i napisy"
NO_LIBRARY = "Brak biblioteki rozpoznawania mowy (faster-whisper) w tej instalacji"


@dataclass
class NoEngine:
    """Brak silnika rozpoznawania (brak modelu / biblioteki) – przyciski „Voice to text” wyszarzone z powodem."""
    name: str = "none"
    reason: str = NO_MODEL

    def available(self) -> bool:
        return False

    def transcribe(self, audio, track: int = 0, language: str | None = None, task: str = "transcribe",
                   progress: Callable | None = None, cancel=None) -> list[Segment]:
        raise RuntimeError(self.reason)


_ENGINE: Engine | None = None


def engine() -> Engine:
    """Bieżący silnik: Whisper, gdy jest biblioteka i zainstalowany model, inaczej ``NoEngine`` z powodem.
    Testy mogą podmienić ``set_engine``."""
    if _ENGINE is not None:
        return _ENGINE
    from studio_hd.video.stt_whisper import WhisperEngine
    w = WhisperEngine()
    return w if w.available() else NoEngine(reason=w.reason)


def set_engine(e: Engine | None) -> None:
    global _ENGINE
    _ENGINE = e


# ---------------------------------------------------------------- dźwięk dla silnika

def load_audio(path: str, stream: int = 0, start_s: float = 0.0, end_s: float | None = None,
               cancel=None) -> Audio:
    """Próbki 16 kHz mono float32 strumienia ``stream`` pliku z zakresu ``[start_s, end_s)`` (sekundy pliku, jak
    ``AudioReader`` – od początku strumienia). ``Audio.offset_s`` = czas pierwszej próbki."""
    import av
    from studio_hd.video.media import MediaError, _open
    start_s = max(0.0, float(start_s))
    with _open(path) as c:
        streams = list(c.streams.audio)
        if not streams:
            raise MediaError("Plik nie zawiera dźwięku")
        st = streams[min(max(0, int(stream)), len(streams) - 1)]
        tb = st.time_base
        first = float(st.start_time * tb) if (st.start_time is not None and tb) else 0.0
        if start_s > 1.0 and tb:
            c.seek(int((start_s - 0.5 + first) / tb), stream=st, backward=True)
        res = av.AudioResampler(format="flt", layout="mono", rate=RATE)
        chunks: list[np.ndarray] = []
        pos: int | None = None                       # numer próbki (16 kHz) początku bufora
        lo = int(round(start_s * RATE))
        hi = None if end_s is None else int(round(float(end_s) * RATE))
        n = 0
        for fr in c.decode(st):
            if cancel is not None and cancel.is_set():
                break
            if pos is None:
                t = (fr.time - first) if fr.time is not None else 0.0
                pos = max(0, int(round(t * RATE)))
            fr.pts = None
            for rf in res.resample(fr):
                a = rf.to_ndarray().reshape(-1).astype(np.float32, copy=False)
                chunks.append(a)
                n += len(a)
            if hi is not None and pos + n >= hi:
                break
        for rf in res.resample(None):
            a = rf.to_ndarray().reshape(-1).astype(np.float32, copy=False)
            chunks.append(a)
            n += len(a)
    buf = np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
    pos = pos or 0
    a0 = max(0, lo - pos)
    b0 = len(buf) if hi is None else max(a0, hi - pos)
    out = buf[a0:b0]
    if pos > lo:                                     # seek wylądował za późno – początek ciszą
        out = np.concatenate([np.zeros(pos - lo, np.float32), out])
    return Audio(np.ascontiguousarray(out, np.float32), RATE, lo / RATE)


def clip_range(clip: Clip, margin: float = MARGIN_S) -> tuple[float, float]:
    """Zakres pliku (sekundy) potrzebny do napisów klipu: widoczna część + margines."""
    from studio_hd.video.timeline import ticks_to_s
    a, b = ticks_to_s(clip.src_in), ticks_to_s(clip.src_out)
    return max(0.0, a - margin), b + margin


def clip_item(clip: Clip, ref, span: tuple[int, int] | None = None) -> dict:
    """Pozycja zadania rozpoznawania (proces roboczy): plik, strumień, zakres pliku. ``span`` – zakres osi (I/O),
    do którego zawęzić klip."""
    a, b = clip_range(clip)
    if span is not None:
        from studio_hd.video.timeline import ticks_to_s
        lo, hi = max(clip.start, span[0]), min(clip.end, span[1])
        sa = ticks_to_s(TM.src_time(clip, lo, extend=True))
        sb = ticks_to_s(TM.src_time(clip, hi, extend=True))
        a, b = max(0.0, min(sa, sb) - MARGIN_S), max(sa, sb) + MARGIN_S
    return {"id": clip.uid, "path": ref.path, "stream": int(clip.audio_track or 0),
            "start_s": round(a, 4), "end_s": round(b, 4)}


def audio_for_clip(clip: Clip, ref, cancel=None) -> Audio:
    """Próbki 16 kHz widocznej części klipu (+0,5 s marginesu) z właściwego strumienia; ``offset_s`` – czas pliku."""
    it = clip_item(clip, ref)
    return load_audio(it["path"], it["stream"], it["start_s"], it["end_s"], cancel)


def speech_regions(samples: np.ndarray, rate: int = RATE) -> list[tuple[float, float]]:
    """Fragmenty z głosem (sekundy od początku próbek): bramka RMS ``audiofx.voice_activity``, przerwy krótsze niż
    ``VAD_GAP_S`` sklejone, margines ``VAD_PAD_S``. Długie cisze nie trafiają do modelu (szybciej, bez halucynacji)."""
    win = max(1, int(rate * VAD_WIN_MS / 1000))
    x = np.asarray(samples, np.float32).reshape(-1)
    k = len(x) // win
    total = len(samples) / rate
    if k <= 0:
        return []
    db = 10.0 * np.log10(np.mean(np.square(x[:k * win].astype(np.float64)).reshape(k, -1), axis=1) + 1e-12)
    on = np.flatnonzero(db > vad_threshold(db))
    if on.size == 0:
        return []
    regions: list[list[float]] = []
    start = prev = int(on[0])
    for k in on[1:]:
        k = int(k)
        if (k - prev - 1) * win / rate > VAD_GAP_S:
            regions.append([start * win / rate, (prev + 1) * win / rate])
            start = k
        prev = k
    regions.append([start * win / rate, (prev + 1) * win / rate])
    out: list[tuple[float, float]] = []
    for a, b in regions:
        if b - a < VAD_MIN_S:
            continue
        a, b = max(0.0, a - VAD_PAD_S), min(total, b + VAD_PAD_S)
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def vad_threshold(db: np.ndarray) -> float:
    """Próg głosu (dB RMS okna) dopasowany do nagrania: szum tła (15. percentyl okien bez cyfrowej ciszy)
    + ``VAD_ABOVE_DB``, w granicach ``VAD_RANGE_DB`` – ciche nagranie z OBS (szczyty −40 dB) też ma mowę."""
    live = db[db > -100.0]
    if live.size == 0:
        return VAD_RANGE_DB[1]
    floor = float(np.percentile(live, 15))
    return float(min(max(floor + VAD_ABOVE_DB, VAD_RANGE_DB[0]), VAD_RANGE_DB[1]))


def speech_fraction(regions: list[tuple[float, float]], a: float, b: float) -> float:
    if b <= a:
        return 0.0
    got = sum(max(0.0, min(b, e) - max(a, s)) for s, e in regions)
    return got / (b - a)


# Typowe „halucynacje” Whispera – teksty z napisów filmów, na których był uczony. Na nagraniu gry bez mowy
# (2026-11-17, 24 min) turbo wypisał kilkadziesiąt „Dzięki za oglądanie!” i „KONIEC” ze średnią pewnością słów
# 0,51–0,73 (prawdziwa mowa: ≥ 0,86) i ``no_speech_prob`` = 0 – stąd filtr po pewności słów, nie po no_speech.
HALLUCINATIONS_ALWAYS = ("amara.org", "napisy stworzone przez społeczność", "napisy wykonane przez społeczność",
                         "subtitles by the amara", "wszystkie prawa zastrzeżone")
KNOWN_PHRASES = ("dzięki za oglądanie", "dziękuję za oglądanie", "dziękuje za oglądanie", "dziękuję za obejrzenie",
                 "dzięki za obejrzenie",
                 "dziękuję za uwagę", "dziękuje za uwagę", "koniec", "thank you for watching", "thanks for watching",
                 "subskrybuj", "zasubskrybuj", "nie zapomnij zasubskrybować", "please subscribe", "do zobaczenia",
                 "dziękuję", "dzięki", "thank you", "napisy")
SURE_WORDS = 0.8                # średnia pewność słów, od której znana fraza zostaje (powiedziana naprawdę)
WEAK_WORDS = 0.45               # poniżej – każdy segment odrzucony
REPEAT_MAX = 3                  # tyle samych krótkich, niepewnych segmentów = pętla halucynacji


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _bare(text: str) -> str:
    return re.sub(r"[^\w' ]+", "", _norm(text)).strip()


def is_hallucination(text: str, start: float, end: float, regions: list[tuple[float, float]] | None = None,
                     no_speech_prob: float = 0.0, avg_logprob: float = 0.0, compression_ratio: float = 1.0,
                     word_prob: float | None = None) -> bool:
    """Segment do odrzucenia: pusty, „Napisy stworzone przez społeczność Amara.org”, zapętlony tekst
    (``compression_ratio``), bardzo niepewny (``word_prob`` – średnia pewność słów), niepewna mowa na ciszy, znana
    fraza („Dzięki za oglądanie!”, „KONIEC”) bez pewności, że padła naprawdę."""
    t = _norm(text)
    if not re.search(r"\w", t):
        return True
    if any(h in t for h in HALLUCINATIONS_ALWAYS):
        return True
    if compression_ratio > 2.4:
        return True
    if word_prob is not None and word_prob < WEAK_WORDS:
        return True
    quiet = regions is not None and speech_fraction(regions, start, end) < 0.3
    if no_speech_prob > 0.6 and (avg_logprob < -1.0 or quiet):
        return True
    if _bare(text) in KNOWN_PHRASES:
        sure = (word_prob is None or word_prob >= SURE_WORDS) and avg_logprob >= -0.3
        if quiet or not sure:
            return True
    return False


def drop_repeats(items: list[tuple[Segment, float | None]]) -> list[Segment]:
    """Krótki (≤ 6 słów), niepewny tekst powtórzony ``REPEAT_MAX`` razy – wszystkie wystąpienia odrzucone."""
    count: dict[str, int] = {}
    for s, wp in items:
        if (wp is None or wp < SURE_WORDS) and len(s.text.split()) <= 6:
            k = _bare(s.text)
            count[k] = count.get(k, 0) + 1
    bad = {k for k, n in count.items() if n >= REPEAT_MAX}
    return [s for s, wp in items if not ((wp is None or wp < SURE_WORDS) and _bare(s.text) in bad)]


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
            w = (p.words or []) + (s.words or []) if (p.words and s.words) else None
            out[-1] = Segment(p.start_s, max(p.end_s, s.end_s), (p.text.strip() + " " + s.text.strip()).strip(), w)
        else:
            out.append(Segment(s.start_s, s.end_s, s.text.strip(), s.words))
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
    """Napis dłuższy niż ``MAX_LINES`` linii przy szerokości stylu – dzielony po słowach; czas z czasów słów
    (``Segment.words``, etap 29), a bez nich – proporcjonalnie do liczby znaków."""
    words = s.text.split()
    if len(words) < 2 or _lines(seq, st, s.text) <= MAX_LINES:
        return [s]
    if s.words and len(s.words) >= 2:
        return _split_by_words(seq, st, s)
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


def _split_by_words(seq: Sequence, st: dict, s: Segment) -> list[Segment]:
    """Podział po słowach z ich czasami: część kończy się tam, gdzie zaczyna następna (przy krótkiej przerwie),
    albo na końcu swojego ostatniego słowa."""
    groups: list[list[tuple[float, float, str]]] = []
    cur: list[tuple[float, float, str]] = []
    for w in s.words:
        if not w[2].strip():
            continue
        trial = "".join(x[2] for x in cur + [w]).strip()
        if cur and _lines(seq, st, trial) > MAX_LINES:
            groups.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        groups.append(cur)
    out: list[Segment] = []
    for i, g in enumerate(groups):
        a = s.start_s if i == 0 else g[0][0]
        b = g[-1][1]
        if i + 1 < len(groups):
            nxt = groups[i + 1][0][0]
            if nxt - b <= MERGE_GAP_S:
                b = nxt
        elif s.end_s - b < 1.0:
            b = max(b, s.end_s)
        out.append(Segment(a, max(b, a + 0.01), "".join(x[2] for x in g).strip(), g))
    return out


def voice_caption_name(seq: Sequence, voice_track: Track | None = None) -> str:
    """Nazwa ścieżki napisów ścieżki głosu: „Napisy – Głos”, dla drugiej ścieżki głosu „Napisy – Głos 2”…"""
    voices = [t for t in seq.audio_stack() if t.voice]
    if voice_track is not None and voice_track in voices and voices.index(voice_track) > 0:
        return f"{TRACK_NAME} {voices.index(voice_track) + 1}"
    return TRACK_NAME


def voice_caption_track(seq: Sequence, voice_track: Track | None = None, lang: str = "",
                        hidden: bool = False) -> Track:
    """Ścieżka „Napisy – Głos” (dla drugiej ścieżki głosu „Napisy – Głos 2”) – nakładka na wierzchu obrazu.
    ``lang`` (etap 30, tłumaczenie Whispera) – „Napisy – Głos (EN)” nad ścieżką oryginału (gdy jest); ``hidden`` –
    nowa ścieżka z wyłączonym okiem."""
    base = voice_caption_name(seq, voice_track)
    name = f"{base} ({SC.lang_tag(lang)})" if lang else base
    for t in seq.visual_stack():
        if t.name == name:
            return t
    orig = next((t for t in seq.visual_stack() if t.name == base), None) if lang else None
    t = seq.add_track("overlay", name, index=seq.tracks.index(orig) + 1 if orig is not None else None)
    t.hidden = hidden
    return t


def captions_from_segments(seq: Sequence, clip: Clip, segments: list[Segment], style_id: str | None = DEFAULT_STYLE,
                           track_name: str | None = None, anims: dict | None = None, task: str = "transcribe",
                           lang: str = "", hidden: bool = False) -> list[Clip]:
    """Napisy scenariusza z segmentów rozpoznanej mowy klipu głosu ``clip`` (wywołujący – w jednym ``doc.edit``).

    Czas segmentu (sekundy pliku) → czas osi przez ``timemap.timeline_time`` (przycięcie, prędkość, przesunięcie
    klipu); części poza widoczną częścią klipu są przycinane, całe poza nim – pomijane. Poprzednie nieedytowane
    napisy tego klipu znikają; ręcznie poprawione zostają (nowe w ich miejscu są pomijane).

    Etap 30: ``task="translate"`` – tłumaczenie Whispera na angielski na osobnej ścieżce „… (EN)” (``lang`` = "en",
    ``hidden`` – nowa ścieżka bez oka, gdy obok powstaje oryginał); ``lang`` trafia do ``props["script"]["lang"]``
    (oryginał – język nagrania, gdy znany). Przebieg zastępuje tylko napisy swojego rodzaju (oryginał /
    tłumaczenie)."""
    from studio_hd.video import edit
    st = SC.style(seq, style_id)
    fr = int(round(frame_ticks(seq.fps)))
    vt = edit.find_clip(seq, clip.uid)[0]
    translated = task == "translate"
    if track_name:
        track = next((t for t in seq.visual_stack() if t.name == track_name), None) or \
            seq.add_track("overlay", track_name)
    else:
        track = voice_caption_track(seq, vt, lang if translated else "", hidden)
    kept: list[Clip] = []
    for t in seq.visual_stack():                 # poprzednie napisy tego klipu (tego samego rodzaju)
        for c in list(t.clips):
            sc = c.props.get("script") if isinstance(c.props.get("script"), dict) else None
            if sc and sc.get("from") == clip.uid and (sc.get("task") == "translate") == translated:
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
        meta = {"style": st["id"], "from": clip.uid}
        if lang:
            meta["lang"] = lang
        if translated:
            meta["task"] = "translate"
        c = Clip(new_uid(), "", a, 0, b - a, "element", "", SC._name(s.text),
                 props={"element": data, "script": meta, "rect": SC.place(seq, st, data["w"], data["h"])})
        if anims:
            from studio_hd.video.presets import apply_anims
            apply_anims(c, anims)
        track.clips.append(c)
        out.append(c)
    if not track.clips:
        edit.remove_track(seq, track.uid)
    return out
