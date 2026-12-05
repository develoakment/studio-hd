"""Pliki multimedialne: analiza (PyAV), sygnatura pliku, klatki, paski podglądu i fale dźwięku.

Wszystko działa bez okien Qt (Pillow + numpy), więc można to wywoływać w wątkach roboczych.
Wyniki kosztowne w liczeniu (plakat, pasek klatek, fala dźwięku) są cache'owane w
``media_cache_dir()/<sygnatura>/`` – ten sam plik w różnych projektach liczy się raz.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image

from studio_hd.i18n import tr
from studio_hd.paths import media_cache_dir

VIDEO_EXT = {".mp4", ".mkv", ".mov", ".m4v", ".webm", ".avi", ".flv", ".ts", ".mts", ".m2ts", ".wmv"}
AUDIO_EXT = {".mp3", ".wav", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".wma"}
MEDIA_EXT = VIDEO_EXT | AUDIO_EXT

SFX_MAX_SECONDS = 12.0          # krótsze audio traktujemy jako efekt dźwiękowy
WAVE_RATE = 100                 # punkty fali na sekundę
CACHE_VERSION = 1
STRIP_FRAMES = 10
STRIP_W = 208
THUMB_H = 54                    # miniatury na osi czasu (atlas klatek kluczowych)
THUMB_COLS = 32

_SIG_CHUNK = 1024 * 1024


class MediaError(Exception):
    """Pliku nie da się odczytać jako wideo/audio (komunikat dla użytkownika po polsku)."""


@dataclass
class AudioTrack:
    index: int              # indeks strumienia w pliku
    position: int           # numer ścieżki audio (0, 1, 2…) – tak jak w OBS „Ścieżka 1, 2…”
    codec: str
    channels: int
    sample_rate: int
    layout: str = ""
    title: str = ""
    language: str = ""

    def label(self) -> str:
        name = self.title or f"{tr('Ścieżka')} {self.position + 1}"
        return f"{name} ({self.channels} ch, {self.sample_rate // 1000} kHz)"

    @property
    def is_voice(self) -> bool:
        """Ścieżka mikrofonu – po nazwie nadanej w OBS („Mikrofon”, „Mikro”, „Mic/Aux”, „Głos”, „Komentarz”…)."""
        return is_voice_title(self.title)


# nazwy ścieżek audio z mikrofonem (słowa po małych literach, bez cyfr: „Mic1” → „mic”)
VOICE_WORDS = {"mic", "mics", "mik", "mikro", "micro", "mikrofon", "mikrofonu", "mikrofony", "microphone",
               "microphones", "voice", "voices", "vo", "voiceover", "głos", "glos", "głosu", "glosu", "głosy", "glosy",
               "komentarz", "komentarza", "commentary", "narracja", "narration", "narrator", "lektor", "mowa",
               "speech", "headset", "mikrofonowa"}
# słowa, które wykluczają ścieżkę głosu autora (Discord to głosy innych osób, dźwięk gry / pulpitu)
NOT_VOICE_WORDS = {"discord", "teamspeak", "desktop", "pulpit", "pulpitu", "gra", "gry", "game", "games", "gameplay",
                   "muzyka", "music", "system", "systemowy", "mix", "miks"}


def is_voice_title(title: str) -> bool:
    words = set(re.findall(r"[^\W\d_]+", (title or "").lower()))
    return bool(words & VOICE_WORDS) and not words & NOT_VOICE_WORDS


def voice_positions(tracks: list[AudioTrack]) -> list[int]:
    """Numery ścieżek audio pliku z mikrofonem (po nazwach). Plik z jedną ścieżką – nigdy (nie wiadomo, co w niej
    jest, a nazwy plików z jedną ścieżką bywają przypadkowe)."""
    if len(tracks) < 2:
        return []
    return [a.position for a in tracks if a.is_voice]


@dataclass
class MediaInfo:
    path: str
    size: int
    duration: float                     # sekundy
    container: str = ""
    has_video: bool = False
    width: int = 0
    height: int = 0
    fps_num: int = 0
    fps_den: int = 1
    video_codec: str = ""
    pix_fmt: str = ""
    color_space: str = ""               # "bt709" | "bt601" | ""
    rotation: int = 0                   # obrót do wyświetlania (stopnie)
    vfr: bool = False                   # zmienna liczba klatek na sekundę
    frames: int = 0
    bit_rate: int = 0
    encoder: str = ""
    audio: list[AudioTrack] = field(default_factory=list)

    @property
    def fps(self) -> float:
        return self.fps_num / self.fps_den if self.fps_num else 0.0

    @property
    def has_audio(self) -> bool:
        return bool(self.audio)

    @property
    def display_size(self) -> tuple[int, int]:
        if self.rotation % 180:
            return self.height, self.width
        return self.width, self.height

    def summary(self) -> str:
        """Krótki opis do podpowiedzi (np. „1920×1080 • 60 fps • H264 • 47:06 • 1 ścieżka audio”)."""
        parts = []
        if self.has_video:
            w, h = self.display_size
            parts += [f"{w}×{h}", f"{self.fps:g} fps" + (" (VFR)" if self.vfr else ""), self.video_codec.upper()]
        parts.append(format_duration(self.duration))
        n = len(self.audio)
        if n:
            parts.append(f"{n} " + tr("ścieżka audio" if n == 1 else "ścieżki audio" if n < 5 else "ścieżek audio"))
        elif self.has_video:
            parts.append(tr("bez dźwięku"))
        return " • ".join(parts)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "MediaInfo":
        d = dict(d)
        d["audio"] = [AudioTrack(**a) for a in d.get("audio", [])]
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in known})


def format_duration(seconds: float) -> str:
    """„47:06”, „1:02:03”; krótkie dźwięki z dziesiątymi częściami: „0,4 s”."""
    if seconds < 10:
        return f"{max(0.0, seconds):.1f} s".replace(".", ",")
    s = max(0, int(round(seconds)))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def is_media_path(path: str | Path) -> bool:
    return Path(path).suffix.lower() in MEDIA_EXT


def file_signature(path: str | Path) -> str:
    """Szybka sygnatura pliku: rozmiar + pierwszy i ostatni 1 MB (bez czytania kilku GB nagrania)."""
    p = Path(path)
    size = p.stat().st_size
    h = hashlib.sha1(str(size).encode())
    with open(p, "rb") as f:
        h.update(f.read(_SIG_CHUNK))
        if size > 2 * _SIG_CHUNK:
            f.seek(-_SIG_CHUNK, os.SEEK_END)
            h.update(f.read(_SIG_CHUNK))
    return "m" + h.hexdigest()[:24]


def _open(path: str | Path):
    import av
    try:
        return av.open(str(path))
    except Exception as e:  # noqa: BLE001 – PyAV zgłasza różne wyjątki zależnie od formatu
        raise MediaError("Nie można otworzyć pliku multimedialnego") from e


def _color_space(stream) -> str:
    cc = stream.codec_context
    cs = int(getattr(cc, "colorspace", 2) or 2)
    if cs == 1:
        return "bt709"
    if cs in (5, 6):
        return "bt601"
    return "bt709" if (cc.height or 0) >= 720 else "bt601"


def _detect_vfr(container, stream, packets: int = 300) -> bool:
    """VFR: odstępy między klatkami (po posortowaniu pts) wyraźnie różne od nominalnego."""
    pts = []
    try:
        for pkt in container.demux(stream):
            if pkt.pts is not None:
                pts.append(pkt.pts)
            if len(pts) >= packets:
                break
    except Exception:  # noqa: BLE001
        return False
    if len(pts) < 10:
        return False
    d = np.diff(np.unique(np.array(pts, dtype=np.int64)))
    if not len(d):
        return False
    med = float(np.median(d))
    if med <= 0:
        return False
    off = np.abs(d - med) > med * 0.5
    return bool(off.mean() > 0.05)


def _track_title(meta) -> str:
    """Nazwa ścieżki audio: MKV → ``title``, MP4 → ``name``. Pomijamy techniczne nazwy (np. OBS „simple_aac_recording0”)."""
    for key in ("title", "name"):
        v = str(meta.get(key, "") or "").strip()
        low = v.lower()
        if v and not low.startswith(("simple_", "adv_")) and "handler" not in low and "recording" not in low:
            return v
    return ""


def probe(path: str | Path) -> MediaInfo:
    """Analizuje plik: strumienie wideo i wszystkie ścieżki audio (np. osobne ścieżki z OBS)."""
    p = Path(path)
    if not p.is_file():
        raise MediaError("Plik nie istnieje")
    with _open(p) as c:
        info = MediaInfo(path=str(p), size=p.stat().st_size, duration=0.0, container=c.format.name.split(",")[0],
                         bit_rate=int(c.bit_rate or 0), encoder=str(c.metadata.get("encoder", "")))
        if c.duration:
            import av
            info.duration = float(c.duration / av.time_base)
        vs = next((s for s in c.streams.video if not (s.disposition & 1024)), None)  # 1024 = attached_pic (okładka)
        if vs is not None:
            cc = vs.codec_context
            rate = vs.average_rate or vs.guessed_rate or vs.base_rate or Fraction(0)
            rate = Fraction(rate).limit_denominator(1001)
            info.has_video = True
            info.width, info.height = int(cc.width or 0), int(cc.height or 0)
            info.fps_num, info.fps_den = rate.numerator, rate.denominator or 1
            info.video_codec = cc.name or ""
            info.pix_fmt = cc.pix_fmt or ""
            info.color_space = _color_space(vs)
            info.frames = int(vs.frames or 0)
            rot = vs.metadata.get("rotate")
            if rot:
                try:
                    info.rotation = int(float(rot)) % 360
                except ValueError:
                    pass
            if not info.duration and vs.duration:
                info.duration = float(vs.duration * vs.time_base)
        for n, a in enumerate(c.streams.audio):
            cc = a.codec_context
            info.audio.append(AudioTrack(index=a.index, position=n, codec=cc.name or "", channels=int(cc.channels or 0),
                                         sample_rate=int(a.rate or cc.sample_rate or 0),
                                         layout=getattr(a.layout, "name", "") or "",
                                         title=_track_title(a.metadata),
                                         language=a.language if a.language not in (None, "und") else ""))
        if vs is None and not info.audio:
            raise MediaError("Plik nie zawiera obrazu ani dźwięku")
        if vs is not None:
            if vs.metadata.get("rotate") is None:
                info.rotation = _frame_rotation(c, vs)
            c.seek(0)
            info.vfr = _detect_vfr(c, vs)
    if info.duration <= 0:
        raise MediaError("Nie można ustalić długości pliku")
    return info


def _frame_rotation(container, stream) -> int:
    """Obrót z macierzy wyświetlania (telefony zapisują pionowe nagrania jako obrócone)."""
    try:
        for fr in container.decode(stream):
            return int(round(getattr(fr, "rotation", 0) or 0)) % 360
    except Exception:  # noqa: BLE001
        pass
    return 0


def media_kind(info: MediaInfo) -> str:
    """Typ assetu w bibliotece: wideo, efekt dźwiękowy (krótki) albo muzyka."""
    if info.has_video:
        return "video"
    return "sfx" if info.duration <= SFX_MAX_SECONDS else "music"


# ---------------------------------------------------------------- klatki

def _colorspace_enum(info_cs: str):
    from av.video.reformatter import Colorspace
    return Colorspace.ITU709 if info_cs != "bt601" else Colorspace.ITU601


def _to_image(frame, cs: str, max_w: int, max_h: int, rotation: int) -> Image.Image:
    w, h = frame.width, frame.height
    if rotation % 180:
        max_w, max_h = max_h, max_w
    s = min(max_w / w, max_h / h, 1.0)
    tw, th = max(2, int(round(w * s / 2)) * 2), max(2, int(round(h * s / 2)) * 2)
    img = frame.reformat(width=tw, height=th, format="rgb24", src_colorspace=_colorspace_enum(cs),
                         interpolation="AREA").to_image()
    if rotation:
        img = img.rotate(rotation, expand=True)  # rotation w PyAV = obrót przeciwnie do ruchu wskazówek
    return img


def frames_at(path: str | Path, times: list[float], max_w: int = 640, max_h: int = 640,
              info: MediaInfo | None = None) -> list[Image.Image]:
    """Klatki w podanych chwilach (sekundy). Klatka = pierwsza, której czas >= t (dokładnie, nie klatka kluczowa)."""
    info = info or probe(path)
    if not info.has_video:
        raise MediaError("Plik nie zawiera obrazu")
    out: list[Image.Image] = []
    with _open(path) as c:
        vs = next(s for s in c.streams.video if not (s.disposition & 1024))
        vs.thread_type = "AUTO"
        half = 0.5 / (info.fps or 30.0)
        for t in times:
            t = min(max(0.0, t), max(0.0, info.duration - half * 2))
            c.seek(int(t / vs.time_base) if vs.time_base else 0, stream=vs, backward=True, any_frame=False)
            last = None
            for fr in c.decode(vs):
                last = fr
                if fr.time is None or fr.time >= t - half:
                    break
            if last is None:
                raise MediaError("Nie udało się zdekodować klatki")
            out.append(_to_image(last, info.color_space, max_w, max_h, info.rotation))
    return out


def frame_at(path: str | Path, t: float, max_w: int = 640, max_h: int = 640,
             info: MediaInfo | None = None) -> Image.Image:
    return frames_at(path, [t], max_w, max_h, info)[0]


def strip_times(duration: float, n: int = STRIP_FRAMES) -> list[float]:
    return [duration * (0.04 + 0.92 * i / max(1, n - 1)) for i in range(n)]


# ---------------------------------------------------------------- fala dźwięku

def waveform(path: str | Path, track: int = 0, rate: int = WAVE_RATE, progress=None) -> np.ndarray:
    """Szczyty głośności (0–1) ścieżki audio ``track`` – ``rate`` wartości na sekundę, float32.

    ``progress(fraction)`` – opcjonalnie; zwrócenie False przerywa (wynik częściowy).
    """
    import av
    with _open(path) as c:
        if track >= len(c.streams.audio):
            raise MediaError("Brak takiej ścieżki audio")
        a = c.streams.audio[track]
        dur = float(c.duration / av.time_base) if c.duration else 0.0
        sr = 8000
        per = max(1, sr // rate)
        res = av.AudioResampler(format="flt", layout="mono", rate=sr)
        peaks: list[np.ndarray] = []
        carry = np.zeros(0, np.float32)
        done = 0
        for fr in c.decode(a):
            for rf in res.resample(fr):
                buf = np.abs(rf.to_ndarray().reshape(-1))
                if carry.size:
                    buf = np.concatenate([carry, buf])
                n = buf.size // per
                if n:
                    peaks.append(buf[: n * per].reshape(n, per).max(axis=1))
                carry = buf[n * per:]
                done += n
            if progress is not None and dur and done % (rate * 30) < 5:
                if progress(min(1.0, done / (dur * rate))) is False:
                    break
        if carry.size:
            peaks.append(np.array([carry.max()], np.float32))
    out = np.concatenate(peaks) if peaks else np.zeros(0, np.float32)
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def waveform_image(peaks: np.ndarray, size=(208, 156), color=(124, 92, 255), bg=(44, 44, 54)) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size, bg)
    if not peaks.size:
        return img
    px = np.asarray(img).copy()
    peaks = peaks / max(float(peaks.max()), 1e-3)  # ciche nagrania też mają czytelny kształt
    if peaks.size < w:  # krótki dźwięk – rozciągamy na całą szerokość
        peaks = np.interp(np.linspace(0, peaks.size - 1, w), np.arange(peaks.size), peaks)
    cols = np.array_split(peaks, w)
    mid = h // 2
    for x, col in enumerate(cols):
        v = float(col.max()) if col.size else 0.0
        amp = int(max(1, math.sqrt(v) * (h * 0.42)))
        px[mid - amp: mid + amp, x] = color
    return Image.fromarray(px)


# ---------------------------------------------------------------- cache

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(key: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


class MediaCache:
    """Pliki pomocnicze jednego medium (po sygnaturze): info.json, poster.jpg, strip.jpg, wave_<n>.npy."""

    def __init__(self, signature: str, root: Path | None = None):
        self.signature = signature
        self.dir = (root or media_cache_dir()) / signature
        self.dir.mkdir(parents=True, exist_ok=True)

    # --- info
    def info(self, path: str | Path) -> MediaInfo:
        f = self.dir / "info.json"
        with _lock(str(f)):
            if f.exists():
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                    if d.get("v") == CACHE_VERSION:
                        info = MediaInfo.from_dict(d["info"])
                        info.path = str(path)
                        return info
                except (ValueError, KeyError, TypeError):
                    pass
            info = probe(path)
            f.write_text(json.dumps({"v": CACHE_VERSION, "info": info.to_dict()}, ensure_ascii=False), encoding="utf-8")
            return info

    # --- obrazy
    def poster(self, path: str | Path, info: MediaInfo | None = None) -> Path:
        f = self.dir / "poster.jpg"
        with _lock(str(f)):
            if not f.exists():
                info = info or self.info(path)
                if info.has_video:
                    img = frame_at(path, min(info.duration * 0.1, 30.0), 512, 512, info)
                else:
                    img = waveform_image(self.wave(path, 0), (512, 384))
                img.convert("RGB").save(f, "JPEG", quality=88)
        return f

    def strip(self, path: str | Path, info: MediaInfo | None = None) -> Path:
        """Pasek STRIP_FRAMES klatek obok siebie (podgląd po najechaniu w bibliotece)."""
        f = self.dir / "strip.jpg"
        with _lock(str(f)):
            if not f.exists():
                info = info or self.info(path)
                frames = frames_at(path, strip_times(info.duration), STRIP_W, STRIP_W, info)
                h = max(im.height for im in frames)
                out = Image.new("RGB", (STRIP_W * len(frames), h), (0, 0, 0))
                for i, im in enumerate(frames):
                    out.paste(im, (i * STRIP_W + (STRIP_W - im.width) // 2, (h - im.height) // 2))
                out.save(f, "JPEG", quality=85)
        return f

    def thumbs(self, path: str | Path, info: MediaInfo | None = None,
               progress=None) -> tuple[np.ndarray, Path, int, int]:
        """Miniatury do osi czasu: klatki kluczowe (OBS: co ~4 s) w jednym atlasie JPEG.

        Jeden przebieg po pliku bez dekodowania klatek pośrednich – ok. 7 s dla 47 min 1080p60.
        Zwraca (czasy klatek w sekundach, ścieżka atlasu, szerokość i wysokość miniatury).
        ``progress(ułamek)`` – opcjonalnie, co 16 miniatur (etap 33: bloczek „Zadania w tle”).
        """
        f, ft = self.dir / "thumbs.jpg", self.dir / "thumbs.npy"
        with _lock(str(f)):
            if f.exists() and ft.exists():
                try:
                    meta = np.load(ft)
                    return meta[2:], f, int(meta[0]), int(meta[1])
                except (OSError, ValueError):
                    pass
            info = info or self.info(path)
            if not info.has_video:
                raise MediaError("Plik nie zawiera obrazu")
            dw, dh = info.display_size
            th = THUMB_H
            tw = max(2, int(round(th * dw / max(1, dh) / 2)) * 2)
            times, tiles = [], []
            with _open(path) as c:
                vs = next(s for s in c.streams.video if not (s.disposition & 1024))
                vs.codec_context.skip_frame = "NONKEY"
                vs.thread_type = "AUTO"
                start = float(vs.start_time * vs.time_base) if vs.start_time is not None else 0.0
                try:
                    for fr in c.decode(vs):
                        tiles.append(_to_image(fr, info.color_space, tw, th, info.rotation).resize((tw, th)))
                        times.append(max(0.0, (fr.time or 0.0) - start))
                        if progress is not None and info.duration and len(tiles) % 16 == 0:
                            progress(min(1.0, times[-1] / info.duration))
                except Exception:  # noqa: BLE001 – uszkodzony koniec nagrania: zostaje to, co się udało
                    pass
            if not tiles:
                raise MediaError("Nie udało się zdekodować klatki")
            rows = (len(tiles) + THUMB_COLS - 1) // THUMB_COLS
            atlas = Image.new("RGB", (tw * min(THUMB_COLS, len(tiles)), th * rows), (0, 0, 0))
            for i, im in enumerate(tiles):
                atlas.paste(im, ((i % THUMB_COLS) * tw, (i // THUMB_COLS) * th))
            atlas.save(f, "JPEG", quality=80)
            meta = np.array([tw, th, *times], dtype=np.float64)
            np.save(ft, meta)
            return meta[2:], f, tw, th

    def wave(self, path: str | Path, track: int = 0, progress=None) -> np.ndarray:
        f = self.dir / f"wave_{track}.npy"
        with _lock(str(f)):
            if f.exists():
                try:
                    return np.load(f).astype(np.float32)
                except (OSError, ValueError):
                    pass
            peaks = waveform(path, track, progress=progress)
            np.save(f, peaks.astype(np.float16))
            return peaks


def load_strip(path: Path) -> list[Image.Image]:
    img = Image.open(path)
    n = max(1, img.width // STRIP_W)
    return [img.crop((i * STRIP_W, 0, (i + 1) * STRIP_W, img.height)) for i in range(n)]
