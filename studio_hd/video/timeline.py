"""Model montażu: pula mediów projektu oraz Sekwencja → Ścieżki → Klipy.

Czas zapisujemy w całkowitych „tickach” (flicks, 1/705 600 000 s). Ta jednostka dzieli się bez reszty
przez typowe fps (23,976 wyjątkiem – tam zaokrąglamy do klatki), 24, 25, 30, 48, 50, 60, 120 oraz
częstotliwości audio 8–192 kHz, więc cięcia nie „pływają” od błędów zaokrągleń float.

Pliki wideo nie są kopiowane do projektu – ``MediaRef`` pamięta ścieżkę bezwzględną, ścieżkę względną
do pliku projektu i sygnaturę (``media.file_signature``), dzięki czemu po przeniesieniu folderu
(projekt + nagrania) albo zmianie dysku pliki odnajdują się same albo przez „Odszukaj brakujące pliki”.
"""
from __future__ import annotations

import bisect
import copy
import os
import uuid
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from studio_hd.video.media import MediaInfo, file_signature, probe, voice_positions
from studio_hd.video.timemap import clip_duration

TICKS_PER_SECOND = 705_600_000
TRACK_KINDS = ("video", "overlay", "audio")
VISUAL_KINDS = ("video", "overlay")
# 2 (etap 14): kolejność warstw obrazu = kolejność ścieżek obrazu w ``tracks`` (wspólny stos, bez względu na rodzaj);
# w wersji 1 rysowane były najpierw wszystkie „video”, potem „overlay” – ``from_dict`` przestawia stare sekwencje
SEQUENCE_VERSION = 2
# etap 9: sekwencja zagnieżdżona – klip obrazu i klip dźwięku z ``media`` = uid innej sekwencji projektu
SEQ_VIDEO = "sequence"
SEQ_AUDIO = "seqaudio"
NESTED_STREAMS = (SEQ_VIDEO, SEQ_AUDIO)
MAX_NEST_DEPTH = 8


def new_uid() -> str:
    return uuid.uuid4().hex[:10]


def s_to_ticks(seconds: float) -> int:
    return int(round(seconds * TICKS_PER_SECOND))


def ticks_to_s(ticks: int) -> float:
    return ticks / TICKS_PER_SECOND


def frame_ticks(fps: Fraction) -> Fraction:
    """Długość jednej klatki w tickach (może być ułamkiem przy 29,97/59,94 fps)."""
    return Fraction(TICKS_PER_SECOND) / fps


def snap_to_frame(ticks: int, fps: Fraction) -> int:
    """Zaokrągla czas do granicy klatki sekwencji."""
    ft = frame_ticks(fps)
    return int(round(round(Fraction(ticks) / ft) * ft))


def ticks_to_timecode(ticks: int, fps: Fraction) -> str:
    """„GG:MM:SS:KK” (klatki liczone od 0)."""
    frames = int(Fraction(ticks) / frame_ticks(fps))
    per_s = max(1, round(float(fps)))
    s, f = divmod(frames, per_s)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}:{f:02d}"


def _opt_int(v) -> int | None:
    return None if v is None else int(v)


def jcopy(v):
    """Głęboka kopia danych w stylu JSON (dict / list / skalary) – kilka razy szybsza niż ``copy.deepcopy``.
    Inne typy zmienne (rzadkie) idą przez ``deepcopy``."""
    t = type(v)
    if t is dict:
        return {k: jcopy(x) for k, x in v.items()}
    if t is list:
        return [jcopy(x) for x in v]
    if t in (str, int, float, bool) or v is None:
        return v
    if t is tuple:
        return tuple(jcopy(x) for x in v)
    return copy.deepcopy(v)


# ---------------------------------------------------------------- media

@dataclass
class MediaRef:
    """Plik źródłowy użyty w projekcie (wideo lub audio), linkowany – nie kopiowany."""
    uid: str
    path: str
    signature: str
    info: MediaInfo
    name: str = ""
    rel_path: str = ""          # względem folderu pliku projektu (ustawiane przy zapisie)
    facecam: list | None = None  # [x, y, w, h] kamerki w kadrze (ułamki) – ustawiane raz dla szablonów pionowych
    # etap 10: plik podglądowy (proxy) z cache – tylko w pamięci, nie trafia do projektu (``video/proxy.py``)
    proxy: str = field(default="", repr=False, compare=False)
    proxy_info: MediaInfo | None = field(default=None, repr=False, compare=False)

    @property
    def missing(self) -> bool:
        return not Path(self.path).is_file()

    @property
    def display_name(self) -> str:
        return self.name or Path(self.path).name

    def to_dict(self) -> dict:
        return {"uid": self.uid, "path": self.path, "rel_path": self.rel_path, "signature": self.signature,
                "name": self.name, "info": self.info.to_dict(), "facecam": self.facecam}

    @classmethod
    def from_dict(cls, d: dict) -> "MediaRef":
        return cls(d["uid"], d.get("path", ""), d.get("signature", ""), MediaInfo.from_dict(d["info"]),
                   d.get("name", ""), d.get("rel_path", ""),
                   [float(v) for v in d["facecam"]] if d.get("facecam") else None)


class MediaPool:
    """Media projektu (uid → MediaRef). Ten sam plik (sygnatura) dodany dwa razy to jedno medium."""

    def __init__(self, refs: list[MediaRef] | None = None):
        self.refs: dict[str, MediaRef] = {r.uid: r for r in refs or []}
        # etap 9: sekwencje projektu (zagnieżdżanie) – funkcja zwracająca listę; ustawia ją Project
        self.sequence_source = None

    def find_sequence(self, uid: str) -> "Sequence | None":
        src = self.sequence_source() if self.sequence_source is not None else []
        return next((s for s in src if s.uid == uid), None)

    def __iter__(self):
        return iter(self.refs.values())

    def __len__(self) -> int:
        return len(self.refs)

    def get(self, uid: str) -> MediaRef | None:
        return self.refs.get(uid)

    def by_signature(self, signature: str) -> MediaRef | None:
        return next((r for r in self.refs.values() if r.signature == signature), None)

    def add(self, path: str | Path, info: MediaInfo | None = None, signature: str | None = None) -> MediaRef:
        path = str(Path(path).resolve())
        sig = signature or file_signature(path)
        existing = self.by_signature(sig)
        if existing is not None:
            if existing.missing:
                existing.path = path
            return existing
        ref = MediaRef(new_uid(), path, sig, info or probe(path))
        self.refs[ref.uid] = ref
        return ref

    def remove(self, uid: str) -> None:
        self.refs.pop(uid, None)

    def missing(self) -> list[MediaRef]:
        return [r for r in self.refs.values() if r.missing]

    # --- ścieżki przy zapisie/odczycie projektu
    def make_relative(self, project_path: str | Path) -> None:
        base = Path(project_path).resolve().parent
        for r in self.refs.values():
            try:
                r.rel_path = Path(os.path.relpath(r.path, base)).as_posix()
            except ValueError:          # inny dysk w Windows
                r.rel_path = ""

    def resolve(self, project_path: str | Path | None) -> None:
        """Po wczytaniu: brakujący plik szukamy względem nowego położenia projektu (przeniesiony folder)."""
        if not project_path:
            return
        base = Path(project_path).resolve().parent
        for r in self.refs.values():
            if not r.missing or not r.rel_path:
                continue
            cand = (base / r.rel_path).resolve()
            if cand.is_file() and _same_file(cand, r):
                r.path = str(cand)

    # --- odszukiwanie brakujących plików
    def relink(self, uid: str, new_path: str | Path, force: bool = False) -> bool:
        """Wskazanie nowego położenia pliku. Zwraca False, gdy plik ma inną sygnaturę (chyba że ``force``)."""
        r = self.refs[uid]
        new_path = Path(new_path).resolve()
        if not force and not _same_file(new_path, r):
            return False
        if force:
            r.signature = file_signature(new_path)
            r.info = probe(new_path)
        r.path = str(new_path)
        return True

    def search_folder(self, folder: str | Path, max_files: int = 20000) -> list[MediaRef]:
        """Szuka brakujących plików w folderze (rekurencyjnie) po nazwie i sygnaturze. Zwraca odnalezione."""
        wanted: dict[str, list[MediaRef]] = {}
        for r in self.missing():
            wanted.setdefault(Path(r.path).name.lower(), []).append(r)
        found: list[MediaRef] = []
        if not wanted:
            return found
        n = 0
        for root, _dirs, files in os.walk(folder):
            for fn in files:
                n += 1
                if n > max_files:
                    return found
                refs = wanted.get(fn.lower())
                if not refs:
                    continue
                p = Path(root) / fn
                for r in list(refs):
                    if _same_file(p, r):
                        r.path = str(p.resolve())
                        found.append(r)
                        refs.remove(r)
        return found

    def to_list(self) -> list[dict]:
        return [r.to_dict() for r in self.refs.values()]

    @classmethod
    def from_list(cls, items: list[dict]) -> "MediaPool":
        return cls([MediaRef.from_dict(d) for d in items or []])


def _same_file(path: Path, ref: MediaRef) -> bool:
    try:
        return file_signature(path) == ref.signature
    except OSError:
        return False


# ---------------------------------------------------------------- oś czasu

@dataclass
class Clip:
    """Fragment medium na ścieżce: [src_in, src_out) z pliku, położony od ``start`` na osi."""
    uid: str
    media: str                  # uid MediaRef
    start: int                  # ticki na osi sekwencji
    src_in: int                 # ticki w pliku źródłowym
    src_out: int
    stream: str = "video"       # "video" albo "audio:<numer ścieżki audio>"
    link: str = ""              # klipy z tego samego wstawienia (obraz + dźwięk) mają wspólny link
    name: str = ""
    enabled: bool = True
    props: dict = field(default_factory=dict)   # na etapy 4–7: kadr, głośność, prędkość, efekty…

    @property
    def duration(self) -> int:
        """Długość na osi (z prędkością / stopklatką – ``video/timemap.py``); długość źródła to ``src_out - src_in``."""
        return clip_duration(self)

    @property
    def end(self) -> int:
        return self.start + self.duration

    @property
    def audio_track(self) -> int | None:
        """Numer ścieżki audio pliku (klip dźwięku); klip dźwięku sekwencji zagnieżdżonej – 0."""
        if self.stream.startswith("audio:"):
            return int(self.stream.split(":", 1)[1])
        return 0 if self.stream == SEQ_AUDIO else None

    @property
    def nested(self) -> bool:
        """Klip sekwencji zagnieżdżonej (obraz albo dźwięk) – ``media`` to uid sekwencji, nie pliku."""
        return self.stream in NESTED_STREAMS

    def to_dict(self) -> dict:
        return {"uid": self.uid, "media": self.media, "start": self.start, "src_in": self.src_in,
                "src_out": self.src_out, "stream": self.stream, "link": self.link, "name": self.name,
                "enabled": self.enabled, "props": jcopy(self.props)}   # migawki cofania nie mogą się
                                                                         # zmieniać razem z klipem

    @classmethod
    def from_dict(cls, d: dict) -> "Clip":
        return cls(d["uid"], d["media"], int(d["start"]), int(d["src_in"]), int(d["src_out"]),
                   d.get("stream", "video"), d.get("link", ""), d.get("name", ""), bool(d.get("enabled", True)),
                   jcopy(d.get("props", {})))


@dataclass
class Track:
    uid: str
    kind: str                   # "video" | "overlay" | "audio"
    name: str = ""
    clips: list[Clip] = field(default_factory=list)
    muted: bool = False
    locked: bool = False
    hidden: bool = False
    voice: bool = False         # ścieżka z głosem (pod napisy i eksport głosu do tłumaczenia)
    music: bool = False         # muzyka – ściszana automatycznie, gdy na ścieżce głosu ktoś mówi (etap 6)
    solo: bool = False          # słychać tylko ścieżki z solo (wyciszenie ma pierwszeństwo)
    volume: float = 1.0         # głośność ścieżki (mnożnik; w UI w dB)
    # etap 9: ścieżka kopii „zamrożonej” (wątki podglądu / eksportu – nikt jej nie zmienia) ma indeks czasu
    frozen: bool = field(default=False, compare=False, repr=False)

    def index(self) -> "TrackIndex | None":
        """Indeks czasu – tylko dla ścieżek zamrożonych (zwykła ścieżka zmienia się w miejscu)."""
        if not self.frozen:
            return None
        ix = self.__dict__.get("_index")
        if ix is None:
            ix = self.__dict__["_index"] = TrackIndex(self.clips)
        return ix

    def sorted_clips(self) -> list[Clip]:
        return sorted(self.clips, key=lambda c: c.start)

    def overlaps(self, start: int, end: int, ignore: set[str] = frozenset()) -> bool:
        return any(c.start < end and start < c.end for c in self.clips if c.uid not in ignore)

    @property
    def end(self) -> int:
        return max((c.end for c in self.clips), default=0)

    def to_dict(self) -> dict:
        return {"uid": self.uid, "kind": self.kind, "name": self.name, "muted": self.muted, "locked": self.locked,
                "hidden": self.hidden, "voice": self.voice, "music": self.music, "solo": self.solo,
                "volume": self.volume, "clips": [c.to_dict() for c in self.sorted_clips()]}

    @classmethod
    def from_dict(cls, d: dict) -> "Track":
        kind = d.get("kind", "video")
        if kind not in TRACK_KINDS:
            kind = "video"
        return cls(d["uid"], kind, d.get("name", ""), [Clip.from_dict(c) for c in d.get("clips", [])],
                   bool(d.get("muted")), bool(d.get("locked")), bool(d.get("hidden")), bool(d.get("voice")),
                   bool(d.get("music")), bool(d.get("solo")), float(d.get("volume", 1.0)))


class TrackIndex:
    """Klipy ścieżki posortowane po początku + największy koniec do danego miejsca → zapytania o chwilę / przedział
    w O(log n + trafienia). Wynik w kolejności listy ``track.clips`` (jak pełne przejście)."""

    def __init__(self, clips: list[Clip]):
        order = sorted(range(len(clips)), key=lambda i: clips[i].start)
        self.clips = [clips[i] for i in order]
        self.pos = order                                  # miejsce klipu na oryginalnej liście
        self.starts = [c.start for c in self.clips]
        self.ends = [c.end for c in self.clips]
        self.max_end: list[int] = []
        m = -1
        for e in self.ends:
            m = max(m, e)
            self.max_end.append(m)
        self.cache: dict = {}                             # dane pochodne (przejścia, sloty) – liczone raz

    def overlapping(self, lo: int, hi: int) -> list[Clip]:
        """Klipy z ``start < hi`` i ``end > lo``, w kolejności oryginalnej listy."""
        j = bisect.bisect_left(self.starts, hi) - 1
        hits = []
        while j >= 0 and self.max_end[j] > lo:
            if self.ends[j] > lo:
                hits.append(j)
            j -= 1
        hits.sort(key=lambda k: self.pos[k])
        return [self.clips[k] for k in hits]

    def at(self, t: int) -> list[Clip]:
        """Klipy obejmujące chwilę ``t`` (``start <= t < end``)."""
        return self.overlapping(t, t + 1)


def _voice_slot(t: Track) -> bool:
    """Miejsce na ścieżkę mikrofonu: ścieżka z głosem albo pusta (nie muzyki) – nie ścieżka z dźwiękiem gry."""
    return t.voice or (not t.clips and not t.music)


def _not_voice(t: Track) -> bool:
    return not t.voice


@dataclass
class Sequence:
    """Jeden film (np. „Odcinek 12” 16:9 albo „Short – boss” 9:16)."""
    uid: str
    name: str
    width: int = 1920
    height: int = 1080
    fps_num: int = 60
    fps_den: int = 1
    sample_rate: int = 48000
    tracks: list[Track] = field(default_factory=list)
    markers: list[dict] = field(default_factory=list)   # {"uid", "time", "name", "color", "note"} + etap 8:
                                                        # "end" (zakres/highlight), "short" (uid sekwencji), "done"
    in_point: int | None = None     # zakres I/O (eksport zakresu) – ticki
    out_point: int | None = None
    origin: dict | None = None      # Short z highlightu (etap 8): {"seq", "seq_name", "marker", "name"}
                                    # + etap 27: "recipe" (szablon i opcje), "appended" (doklejone highlighty)
    script_styles: list[dict] | None = None   # style napisów scenariusza (etap 24, ``video/script.py``); None = domyślne
    done: bool = False              # opublikowany ✓ (etap 27) – w historii cofania, jak nazwa
    # etap 9 (bez zapisu): kopia zamrożona dla wątków + jej sekwencje zagnieżdżone (uid → kopia zamrożona)
    frozen: bool = field(default=False, compare=False, repr=False)
    nested: dict | None = field(default=None, compare=False, repr=False)

    @classmethod
    def create(cls, name: str = "Sekwencja 1", width: int = 1920, height: int = 1080, fps: Fraction | int = 60,
               video_tracks: int = 1, audio_tracks: int = 1) -> "Sequence":
        fps = Fraction(fps)
        seq = cls(new_uid(), name, width, height, fps.numerator, fps.denominator)
        for i in range(video_tracks):
            seq.tracks.append(Track(new_uid(), "video", f"Wideo {i + 1}"))
        for i in range(audio_tracks):
            seq.tracks.append(Track(new_uid(), "audio", f"Audio {i + 1}"))
        return seq

    @property
    def fps(self) -> Fraction:
        return Fraction(self.fps_num, self.fps_den)

    @property
    def duration(self) -> int:
        return max((t.end for t in self.tracks), default=0)

    def tracks_of(self, kind: str) -> list[Track]:
        return [t for t in self.tracks if t.kind == kind]

    def visual_stack(self) -> list[Track]:
        """Ścieżki obrazu od spodu do wierzchu – kolejność rysowania (kompozytor) i wierszy osi (od dołu)."""
        return [t for t in self.tracks if t.kind != "audio"]

    def audio_stack(self) -> list[Track]:
        """Ścieżki dźwięku od góry do dołu (jak na osi)."""
        return [t for t in self.tracks if t.kind == "audio"]

    def add_track(self, kind: str, name: str | None = None, index: int | None = None, uid: str | None = None) -> Track:
        """Nowa ścieżka. ``index`` – miejsce w ``tracks`` (stos obrazu rośnie w górę z indeksem, dźwięk w dół).

        Bez ``index``: „overlay” – na wierzch obrazu, „audio” – na dół, „video” – nad ostatnią ścieżką „video”
        (pod nakładkami; tak jak rysowała wersja 1). Nazwa domyślna z kolejnym wolnym numerem."""
        if name is None:
            label = "Audio" if kind == "audio" else "Ścieżka"
            used = {t.name for t in self.tracks}
            n = len(self.audio_stack() if kind == "audio" else self.visual_stack()) + 1
            while f"{label} {n}" in used:
                n += 1
            name = f"{label} {n}"
        t = Track(uid or new_uid(), kind, name)
        if index is None and kind == "video":
            vids = [i for i, x in enumerate(self.tracks) if x.kind == "video"]
            vis = [i for i, x in enumerate(self.tracks) if x.kind != "audio"]
            index = vids[-1] + 1 if vids else (vis[0] if vis else None)
        if index is None:
            self.tracks.append(t)
        else:
            self.tracks.insert(max(0, min(index, len(self.tracks))), t)
        return t

    def media_uids(self) -> set[str]:
        """Pliki użyte w sekwencji (bez sekwencji zagnieżdżonych)."""
        return {c.media for t in self.tracks for c in t.clips if c.media and not c.nested}

    def nested_uids(self) -> set[str]:
        """Sekwencje wstawione bezpośrednio jako klipy."""
        return {c.media for t in self.tracks for c in t.clips if c.nested and c.media}

    def insert_sequence(self, other: "Sequence", at: int | None = None, audio: bool = True) -> list[Clip]:
        """Sekwencja ``other`` jako klip obrazu (i połączony klip dźwięku z jej miksem) na wolnych ścieżkach.
        Sprawdzenie cyklu – ``nesting.can_nest`` (wywołujący)."""
        dur = other.duration
        if dur <= 0:
            return []
        start = snap_to_frame(self.duration if at is None else max(0, at), self.fps)
        dur = snap_to_frame(dur, self.fps) or dur
        link = new_uid()
        out: list[Clip] = []
        has_video = any(t.clips for t in other.tracks if t.kind != "audio")
        has_audio = any(t.clips for t in other.tracks if t.kind == "audio")
        if has_video or not has_audio:
            t = self._free_track("video", start, start + dur)
            c = Clip(new_uid(), other.uid, start, 0, dur, SEQ_VIDEO, link, other.name)
            t.clips.append(c)
            out.append(c)
        if audio and has_audio:
            t = self._free_track("audio", start, start + dur)
            c = Clip(new_uid(), other.uid, start, 0, dur, SEQ_AUDIO, link, other.name)
            t.clips.append(c)
            out.append(c)
        if len(out) == 1:
            out[0].link = ""
        return out

    def insert_element(self, data: dict, at: int, duration: int, track: Track | None = None,
                       name: str = "") -> Clip:
        """Element Studio-HD (tekst, obraz, kształt) jako klip na wolnej ścieżce nakładek."""
        start = snap_to_frame(max(0, at), self.fps)
        dur = max(snap_to_frame(duration, self.fps), int(round(frame_ticks(self.fps))))
        if track is None or track.kind == "audio" or track.locked or track.overlaps(start, start + dur):
            track = self._free_track("overlay", start, start + dur)
        c = Clip(new_uid(), "", start, 0, dur, "element", "", name, props={"element": data})
        track.clips.append(c)
        return c

    def _find_free(self, kind: str, start: int, end: int, after: Track | None = None, accept=None) -> Track | None:
        """Pierwsza odblokowana ścieżka wolna w [start, end) (``accept(track)`` – dodatkowy warunek) albo None."""
        tracks = self.tracks_of(kind)
        if after is not None and after in tracks:     # tylko ścieżki poniżej ``after`` (kolejne ścieżki audio)
            tracks = tracks[tracks.index(after) + 1:]
        for t in tracks:
            if not t.locked and not t.overlaps(start, end) and (accept is None or accept(t)):
                return t
        return None

    def _free_track(self, kind: str, start: int, end: int, after: Track | None = None, accept=None) -> Track:
        """Jak ``_find_free``, a bez wolnej – nowa ścieżka."""
        return self._find_free(kind, start, end, after, accept) or self.add_track(kind)

    def insert_media(self, ref: MediaRef, at: int | None = None, src_in: int = 0, src_out: int | None = None,
                     audio: bool = True, voice: bool = False) -> list[Clip]:
        """Wstawia medium: klip obrazu na wolną ścieżkę wideo i każdą ścieżkę audio pliku na osobną ścieżkę audio.

        Plik z OBS z 3 ścieżkami (gra, mikrofon, Discord) daje 1 klip wideo + 3 klipy audio ze wspólnym ``link``.
        Czasy są wyrównywane do klatek sekwencji.

        ``voice`` – ścieżka mikrofonu (po nazwie z OBS – ``media.voice_positions``) trafia na ścieżkę z głosem albo
        na pustą ścieżkę, która zostaje ścieżką z głosem (napisy z głosu, ściszanie muzyki); pozostałe ścieżki tego
        pliku omijają ścieżki z głosem.
        """
        info = ref.info
        full = s_to_ticks(info.duration)
        src_out = full if src_out is None else min(src_out, full)
        src_in = max(0, min(src_in, src_out))
        start = self.duration if at is None else max(0, at)
        start = snap_to_frame(start, self.fps)
        dur = snap_to_frame(src_out - src_in, self.fps) or (src_out - src_in)
        src_out = src_in + dur
        link = new_uid()
        clips: list[Clip] = []
        if info.has_video:
            t = self._free_track("video", start, start + dur)
            c = Clip(new_uid(), ref.uid, start, src_in, src_out, "video", link, ref.display_name)
            t.clips.append(c)
            clips.append(c)
        if audio:
            mics = set(voice_positions(info.audio)) if voice else set()
            prev: Track | None = None
            for a in info.audio:
                mic = a.position in mics
                if mic:
                    accept = _voice_slot
                else:
                    accept = _not_voice if mics else None
                if mics:            # kolejność ścieżek pliku ustępuje podziałowi głos / reszta (bez zbędnych ścieżek)
                    t = (self._find_free("audio", start, start + dur, after=prev, accept=accept)
                         or self._free_track("audio", start, start + dur, accept=accept))
                else:
                    t = self._free_track("audio", start, start + dur, after=prev)
                if mic:
                    t.voice, t.music = True, False
                c = Clip(new_uid(), ref.uid, start, src_in, src_out, f"audio:{a.position}", link,
                         a.title or ref.display_name)
                t.clips.append(c)
                clips.append(c)
                prev = t
        return clips

    def header_dict(self) -> dict:
        """Pola sekwencji bez ścieżek (migawki różnicowe – ``video/snapshot.py``)."""
        return {"v": SEQUENCE_VERSION, "uid": self.uid, "name": self.name, "width": self.width, "height": self.height,
                "fps_num": self.fps_num, "fps_den": self.fps_den, "sample_rate": self.sample_rate,
                "tracks": [], "markers": jcopy(self.markers),
                "in": self.in_point, "out": self.out_point, "origin": jcopy(self.origin),
                "script_styles": jcopy(self.script_styles), "done": bool(self.done)}

    def to_dict(self) -> dict:
        d = self.header_dict()
        d["tracks"] = [t.to_dict() for t in self.tracks]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Sequence":
        tracks = [Track.from_dict(t) for t in d.get("tracks", [])]
        if int(d.get("v", 1) or 1) < 2:
            tracks = _v1_order(tracks)
        return cls(d["uid"], d.get("name", "Sekwencja"), int(d.get("width", 1920)), int(d.get("height", 1080)),
                   int(d.get("fps_num", 60)), int(d.get("fps_den", 1)), int(d.get("sample_rate", 48000)),
                   tracks, jcopy(list(d.get("markers", []))),
                   _opt_int(d.get("in")), _opt_int(d.get("out")),
                   jcopy(d["origin"]) if isinstance(d.get("origin"), dict) else None,
                   jcopy(d["script_styles"]) if isinstance(d.get("script_styles"), list) else None,
                   bool(d.get("done", False)))


def _v1_order(tracks: list[Track]) -> list[Track]:
    """Sekwencja z wersji 1: ścieżki obrazu w miejscach ścieżek obrazu ustawione „video” pod „overlay” (tak jak
    rysował stary kompozytor) – obraz po wczytaniu się nie zmienia. Ścieżki dźwięku zostają na swoich miejscach."""
    visual = [t for t in tracks if t.kind == "video"] + [t for t in tracks if t.kind == "overlay"]
    it = iter(visual)
    return [t if t.kind == "audio" else next(it) for t in tracks]
