"""Model montażu: pula mediów projektu oraz Sekwencja → Ścieżki → Klipy.

Czas zapisujemy w całkowitych „tickach” (flicks, 1/705 600 000 s). Ta jednostka dzieli się bez reszty
przez typowe fps (23,976 wyjątkiem – tam zaokrąglamy do klatki), 24, 25, 30, 48, 50, 60, 120 oraz
częstotliwości audio 8–192 kHz, więc cięcia nie „pływają” od błędów zaokrągleń float.

Pliki wideo nie są kopiowane do projektu – ``MediaRef`` pamięta ścieżkę bezwzględną, ścieżkę względną
do pliku projektu i sygnaturę (``media.file_signature``), dzięki czemu po przeniesieniu folderu
(projekt + nagrania) albo zmianie dysku pliki odnajdują się same albo przez „Odszukaj brakujące pliki”.
"""
from __future__ import annotations

import copy
import os
import uuid
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from studio_hd.video.media import MediaInfo, file_signature, probe
from studio_hd.video.timemap import clip_duration

TICKS_PER_SECOND = 705_600_000
TRACK_KINDS = ("video", "overlay", "audio")
SEQUENCE_VERSION = 1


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
        return int(self.stream.split(":", 1)[1]) if self.stream.startswith("audio:") else None

    def to_dict(self) -> dict:
        return {"uid": self.uid, "media": self.media, "start": self.start, "src_in": self.src_in,
                "src_out": self.src_out, "stream": self.stream, "link": self.link, "name": self.name,
                "enabled": self.enabled, "props": copy.deepcopy(self.props)}   # migawki cofania nie mogą się
                                                                                 # zmieniać razem z klipem

    @classmethod
    def from_dict(cls, d: dict) -> "Clip":
        return cls(d["uid"], d["media"], int(d["start"]), int(d["src_in"]), int(d["src_out"]),
                   d.get("stream", "video"), d.get("link", ""), d.get("name", ""), bool(d.get("enabled", True)),
                   copy.deepcopy(d.get("props", {})))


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

    def add_track(self, kind: str, name: str | None = None) -> Track:
        n = len(self.tracks_of(kind)) + 1
        label = {"video": "Wideo", "overlay": "Nakładki", "audio": "Audio"}[kind]
        t = Track(new_uid(), kind, name or f"{label} {n}")
        self.tracks.append(t)
        return t

    def media_uids(self) -> set[str]:
        return {c.media for t in self.tracks for c in t.clips if c.media}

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

    def _free_track(self, kind: str, start: int, end: int, after: Track | None = None) -> Track:
        tracks = self.tracks_of(kind)
        if after is not None and after in tracks:     # tylko ścieżki poniżej ``after`` (kolejne ścieżki audio)
            tracks = tracks[tracks.index(after) + 1:]
        for t in tracks:
            if not t.locked and not t.overlaps(start, end):
                return t
        return self.add_track(kind)

    def insert_media(self, ref: MediaRef, at: int | None = None, src_in: int = 0, src_out: int | None = None,
                     audio: bool = True) -> list[Clip]:
        """Wstawia medium: klip obrazu na wolną ścieżkę wideo i każdą ścieżkę audio pliku na osobną ścieżkę audio.

        Plik z OBS z 3 ścieżkami (gra, mikrofon, Discord) daje 1 klip wideo + 3 klipy audio ze wspólnym ``link``.
        Czasy są wyrównywane do klatek sekwencji.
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
            prev: Track | None = None
            for a in info.audio:
                t = self._free_track("audio", start, start + dur, after=prev)
                c = Clip(new_uid(), ref.uid, start, src_in, src_out, f"audio:{a.position}", link,
                         a.title or ref.display_name)
                t.clips.append(c)
                clips.append(c)
                prev = t
        return clips

    def to_dict(self) -> dict:
        return {"v": SEQUENCE_VERSION, "uid": self.uid, "name": self.name, "width": self.width, "height": self.height,
                "fps_num": self.fps_num, "fps_den": self.fps_den, "sample_rate": self.sample_rate,
                "tracks": [t.to_dict() for t in self.tracks], "markers": copy.deepcopy(self.markers),
                "in": self.in_point, "out": self.out_point, "origin": copy.deepcopy(self.origin)}

    @classmethod
    def from_dict(cls, d: dict) -> "Sequence":
        return cls(d["uid"], d.get("name", "Sekwencja"), int(d.get("width", 1920)), int(d.get("height", 1080)),
                   int(d.get("fps_num", 60)), int(d.get("fps_den", 1)), int(d.get("sample_rate", 48000)),
                   [Track.from_dict(t) for t in d.get("tracks", [])], copy.deepcopy(list(d.get("markers", []))),
                   _opt_int(d.get("in")), _opt_int(d.get("out")),
                   dict(d["origin"]) if isinstance(d.get("origin"), dict) else None)
