"""Eksport sekwencji do MP4 (H.264 + AAC) – ten sam kompozytor co podgląd, więc obraz jest identyczny.

Kodery w kolejności: NVIDIA NVENC → AMD AMF → Intel QSV → x264 (procesor) → Media Foundation (Windows).
Dostępność sprawdzamy krótkim zapisem próbnego MP4 w osobnym wątku (Media Foundation wymaga COM w trybie MTA).

Kolory: każdemu koderowi podajemy YUV (NV12/YUV420) przeliczone przez swscale macierzą BT.709 – NVENC
przy wejściu BGRA liczy BT.601 i przesuwa kolory (sprawdzone: błąd do 22 poziomów, po naszej konwersji 2).
Dźwięk jest kodowany na bieżąco razem z obrazem (przeplot), więc 20-minutowy film nie zbiera się w pamięci.

Potok (etap 9): składanie klatek, konwersja do YUV i kodowanie działają w trzech wątkach naraz (Qt, swscale
i koder zwalniają GIL) – czas klatki to najwolniejszy etap zamiast sumy.
"""
from __future__ import annotations

import math
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import numpy as np

from studio_hd.video import audiofx as AFX
from studio_hd.video.compositor import AudioMixer, Compositor
from studio_hd.video.snapshot import freeze
from studio_hd.video.timeline import (TICKS_PER_SECOND, MediaPool, Sequence, frame_ticks, snap_to_frame,
                                      ticks_to_s)

AUDIO_RATE = 48000
AUDIO_BITRATE = 192_000
MP3_BITRATE = 192_000
AAC_FRAME = 1024
MP3_FRAME = 1152
QUALITIES = ("high", "standard", "small")
QUALITY_LABELS = {"high": "Wysoka", "standard": "Standardowa", "small": "Mała"}
# orientacyjna przepływność dla 1080p60 (Mb/s) – do szacowania rozmiaru pliku; skalowana pikselami i klatkami
EST_MBPS_1080P60 = {"high": 16.0, "standard": 10.0, "small": 6.0}
PIPE_DEPTH = 4              # klatek w kolejce między etapami potoku eksportu


class _Pipe:
    """Kolejki potoku eksportu z zatrzymaniem: ``put``/``get`` nie wiszą, gdy inny etap padł albo anulowano."""

    def __init__(self, cancel: threading.Event | None):
        self.stop = threading.Event()
        self.cancel = cancel

    def _stopped(self) -> bool:
        return self.stop.is_set() or (self.cancel is not None and self.cancel.is_set())

    def put(self, q: queue.Queue, item) -> bool:
        while not self._stopped():
            try:
                q.put(item, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def get(self, q: queue.Queue):
        while not self._stopped():
            try:
                return q.get(timeout=0.1)
            except queue.Empty:
                continue
        raise ExportCancelled()


@dataclass(frozen=True)
class Encoder:
    name: str           # nazwa kodera FFmpeg
    label: str          # nazwa dla użytkownika
    pix_fmt: str
    hardware: bool


ENCODERS = [
    Encoder("h264_nvenc", "NVIDIA NVENC", "nv12", True),
    Encoder("h264_amf", "AMD AMF", "nv12", True),
    Encoder("h264_qsv", "Intel Quick Sync", "nv12", True),
    Encoder("libx264", "x264 (procesor)", "yuv420p", False),
    Encoder("h264_mf", "Windows Media Foundation", "nv12", True),
]
ENCODER_BY_NAME = {e.name: e for e in ENCODERS}


class ExportError(Exception):
    pass


class ExportCancelled(Exception):
    pass


GOP_S = 2.0                 # klatka kluczowa co 2 s (zalecenie YouTube; szybsze przewijanie gotowego pliku)


def encoder_options(name: str, quality: str, bitrate: int | None = None, fps: float | None = None,
                    hw: bool = True) -> dict[str, str]:
    """Opcje kodera: jakość stała (domyślnie) albo przepływność (gdy ustawiono limit rozmiaru pliku).

    Sprawdzone z opcjami koderów FFmpeg w PyAV 19 (libavcodec 63): AMF – ``usage``, ``profile``, ``quality``,
    ``rc`` cqp/vbr_peak, ``qp_i/p/b``; QSV – ``preset``, ``profile``, ``global_quality`` (ICQ, bez look-ahead),
    ``b:v``/``maxrate`` (VBR). B-klatek AMF nie wymuszamy – starsze karty (Polaris/Vega) nie mają ich w H.264.
    ``fps`` – długość GOP (``g``) = ``GOP_S`` sekund. ``hw`` – Media Foundation: sprzętowy MFT (``hw_encoding``)
    albo programowy koder Microsoftu (etap 11: MFT NVIDII w procesie z Qt odrzuca tryb jakości – EINVAL)."""
    q = QUALITIES.index(quality) if quality in QUALITIES else 1
    if bitrate:
        b, mx, buf = str(bitrate), str(int(bitrate * 1.5)), str(int(bitrate * 2))
        opts = {
            "h264_nvenc": {"preset": "p5", "rc": "vbr", "b:v": b, "maxrate": mx, "bufsize": buf, "profile": "high"},
            "h264_amf": {"usage": "transcoding", "profile": "high", "quality": "quality", "rc": "vbr_peak",
                         "b:v": b, "maxrate": mx, "bufsize": buf},
            "h264_qsv": {"preset": "slow", "profile": "high", "b:v": b, "maxrate": mx, "bufsize": buf},
            "libx264": {"preset": "veryfast", "b:v": b, "maxrate": mx, "bufsize": buf},
            "h264_mf": {"rate_control": "cbr", "b:v": b, "hw_encoding": "1"},
        }[name]
    else:
        opts = {
            "h264_nvenc": {"preset": "p5", "rc": "vbr", "cq": ("19", "23", "27")[q], "b:v": "0", "profile": "high"},
            "h264_amf": {"usage": "transcoding", "profile": "high", "quality": "quality", "rc": "cqp",
                         "qp_i": ("18", "22", "26")[q], "qp_p": ("20", "24", "28")[q], "qp_b": ("22", "26", "30")[q]},
            "h264_qsv": {"preset": "slow", "profile": "high", "global_quality": ("20", "24", "28")[q],
                         "look_ahead": "0"},
            "libx264": {"preset": "veryfast", "crf": ("18", "21", "25")[q]},
            "h264_mf": {"rate_control": "quality", "quality": ("85", "72", "58")[q], "hw_encoding": "1"},
        }[name]
    opts = dict(opts)
    if name == "h264_mf" and not hw:
        opts["hw_encoding"] = "0"
    if fps:
        opts["g"] = str(max(1, int(round(GOP_S * float(fps)))))
    return opts


class EncoderError(ExportError):
    """Błąd samego kodera (sterownik, brak sprzętu, odrzucone ustawienia) – można spróbować następnego."""


def _encode(vs, frame):
    """Kodowanie jednej klatki (None = opróżnienie kodera). Osobna funkcja – testy psują przez nią koder."""
    try:
        return vs.encode(frame)
    except Exception as e:  # noqa: BLE001 – każdy błąd kodera FFmpeg/PyAV
        raise EncoderError(str(e)) from e


# ---------------------------------------------------------------- stan koderów (etap 10)
# Koder, który choć raz wyeksportował film, jest „sprawdzony”; ten, który zawiódł w prawdziwym eksporcie –
# „zawodny” (automatyczny wybór go pomija). Zapis w danych programu, żeby nie próbować go przy każdym filmie.
_state_lock = threading.Lock()


def _state_path(create: bool = False) -> Path:
    """Plik stanu koderów; odczyt nie tworzy katalogu danych (eksport nie zostawia śladów, gdy nic nie zapisuje)."""
    from studio_hd.paths import data_dir, data_root
    return (data_dir() if create else data_root()) / "encoders.json"


def encoder_state() -> dict:
    import json
    try:
        d = json.loads(_state_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def mark_encoder(name: str, ok: bool, error: str = "") -> None:
    import json
    with _state_lock:
        d = encoder_state()
        d[name] = {"ok": bool(ok), "error": str(error)[:300], "when": time.strftime("%Y-%m-%d %H:%M")}
        try:
            _state_path(create=True).write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass


def reset_encoder_state() -> None:
    with _state_lock:
        try:
            _state_path().unlink()
        except OSError:
            pass


def is_verified(name: str) -> bool:
    return bool(encoder_state().get(name, {}).get("ok"))


def failed_encoders() -> set[str]:
    return {k for k, v in encoder_state().items() if isinstance(v, dict) and v.get("ok") is False}


_available: list[str] | None = None
_probe_lock = threading.Lock()


def _try_encoder(name: str) -> bool:
    if name == "h264_mf":                        # MFT sprzętowy albo programowy koder Microsoftu
        return _try_encoder_opts(name, True) or _try_encoder_opts(name, False)
    return _try_encoder_opts(name, True)


def _try_encoder_opts(name: str, hw: bool) -> bool:
    import av
    enc = ENCODER_BY_NAME[name]
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".mp4", prefix="studiohd_enc_")
    os.close(fd)
    try:
        with av.open(tmp, "w", format="mp4") as out:
            s = out.add_stream(name, rate=30, options=encoder_options(name, "standard", hw=hw))
            s.width, s.height, s.pix_fmt = 640, 360, enc.pix_fmt
            f = av.VideoFrame(640, 360, enc.pix_fmt)
            f.pts = 0
            for pkt in s.encode(f):
                out.mux(pkt)
            for pkt in s.encode(None):
                out.mux(pkt)
        return os.path.getsize(tmp) > 0
    except Exception:  # noqa: BLE001 – brak karty / sterownika / kodera w buildzie
        return False
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def available_encoders(refresh: bool = False) -> list[str]:
    """Nazwy koderów, które działają na tym komputerze (sprawdzane raz na uruchomienie)."""
    global _available
    with _probe_lock:
        if _available is None or refresh:
            forced = os.environ.get("STUDIOHD_ENCODERS")      # testy/diagnostyka: „libx264,h264_mf”
            names = [n for n in forced.split(",") if n in ENCODER_BY_NAME] if forced else [e.name for e in ENCODERS]
            # osobny wątek: w głównym wątku Qt ustawia COM jako STA, a Media Foundation potrzebuje MTA
            found: list[str] = []
            th = threading.Thread(target=lambda: found.extend(n for n in names if _try_encoder(n)), daemon=True)
            th.start()
            th.join(60)
            _available = [n for n in names if n in found]
        return list(_available)


def best_encoder() -> str | None:
    """Pierwszy działający koder z listy, z pominięciem tych, które zawiodły w prawdziwym eksporcie."""
    av_ = available_encoders()
    bad = failed_encoders()
    good = [n for n in av_ if n not in bad]
    return (good or av_ or [None])[0]


def fallback_order(first: str | None) -> list[str]:
    """Kolejność prób eksportu: wybrany (albo najlepszy) koder, potem pozostałe działające (zawodne na końcu)."""
    av_ = available_encoders()
    bad = failed_encoders()
    first = first or best_encoder()
    rest = [n for n in av_ if n != first]
    rest = [n for n in rest if n not in bad] + [n for n in rest if n in bad]
    return ([first] if first else []) + rest


def output_size(seq: Sequence, height: int | None) -> tuple[int, int]:
    """Rozdzielczość pliku: jak sekwencja albo przeskalowana tak, by krótszy bok miał ``height`` px."""
    w, h = seq.width, seq.height
    if height and height != min(w, h):
        s = height / min(w, h)
        w, h = int(round(w * s / 2)) * 2, int(round(h * s / 2)) * 2
    return max(2, w - w % 2), max(2, h - h % 2)


def estimate_bytes(w: int, h: int, fps: float, seconds: float, quality: str, limit_mb: float = 0) -> int:
    """Szacunek rozmiaru pliku (przybliżony – przy jakości stałej zależy od treści)."""
    if limit_mb:
        return int(limit_mb * 1_000_000)
    mbps = EST_MBPS_1080P60.get(quality, 10.0) * (w * h) / (1920 * 1080) * (0.55 + 0.45 * fps / 60)
    return int((mbps * 1e6 + AUDIO_BITRATE) / 8 * seconds)


def limit_bitrate(limit_mb: float, seconds: float) -> int:
    """Przepływność obrazu, przy której plik zmieści się w limicie (3% zapasu na kontener)."""
    total = limit_mb * 1_000_000 * 8 * 0.97 / max(seconds, 0.1)
    return max(200_000, int(total - AUDIO_BITRATE))


@dataclass
class ExportJob:
    seq: Sequence
    pool: MediaPool
    path: str
    start: int = 0                          # ticki (włącznie)
    end: int | None = None                  # ticki (wyłącznie); None = koniec sekwencji
    height: int | None = None               # krótszy bok pliku; None = jak sekwencja
    quality: str = "standard"
    encoder: str | None = None              # None = najlepszy dostępny
    limit_mb: float = 0.0                   # 0 = bez limitu rozmiaru
    audio: bool = True
    direct: bool = True                     # szybka ścieżka bez składania, gdy to możliwe
    normalize: bool = False                 # głośność −14 LUFS (YouTube) + ogranicznik −1 dBTP
    hw: bool = True                         # h264_mf: sprzętowy MFT karty; False = programowy koder Microsoftu


@dataclass
class ExportResult:
    path: str
    encoder: str
    frames: int
    seconds: float                          # czas eksportu
    duration: float                         # długość filmu
    size: int
    width: int
    height: int
    stats: dict = field(default_factory=dict)
    lufs_in: float | None = None            # głośność przed normalizacją (gdy włączona)
    gain_db: float = 0.0
    fallback: list = field(default_factory=list)   # [(koder, błąd)] – kodery, które zawiodły wcześniej (etap 10)


def frame_span(seq: Sequence, start: int = 0, end: int | None = None) -> tuple[int, int, int]:
    """Zakres eksportu wyrównany do klatek i liczba klatek: (początek, koniec, klatek) – 0 klatek = nic do zrobienia."""
    a = max(0, snap_to_frame(start, seq.fps))
    b = snap_to_frame(seq.duration if end is None else min(end, seq.duration), seq.fps)
    return a, b, int(math.ceil((b - a) / frame_ticks(seq.fps))) if b > a else 0


def job_weight(job: ExportJob) -> float:
    """Ile pracy jest w pliku: klatki × piksele. Czas klatki rośnie z rozdzielczością, więc film 4K waży więcej
    niż Short 1080p o tej samej długości."""
    w, h = output_size(job.seq, job.height)
    return float(frame_span(job.seq, job.start, job.end)[2] * w * h)


def prepare_denoise(seq: Sequence, pool: MediaPool, stage=None, cancel: threading.Event | None = None) -> None:
    """Odszumione ścieżki, których jeszcze nie ma w cache (eksport nie może użyć oryginału zamiast nich)."""
    jobs = AFX.denoise_jobs(seq, pool)
    for i, (ref, track) in enumerate(jobs):
        def prog(done, total, i=i):
            if stage is not None:
                stage("Odszumianie dźwięku…", (i + done / max(1, total)) / len(jobs))
        try:
            AFX.build_denoised(ref, track, prog, cancel)
        except InterruptedError:
            raise ExportCancelled() from None


def measure_mix(seq: Sequence, mixer: AudioMixer, a_start: int, a_total: int, stage=None,
                cancel: threading.Event | None = None) -> float:
    """Pierwsze przejście normalizacji: głośność zintegrowana (LUFS) miksu w zakresie."""
    meter = AFX.LoudnessMeter(mixer.rate)
    done = 0
    while done < a_total:
        if cancel is not None and cancel.is_set():
            raise ExportCancelled()
        n = min(mixer.rate, a_total - done)
        meter.add(mixer.mix(seq, a_start + done, n, clip=False))
        done += n
        if stage is not None:
            stage("Pomiar głośności…", done / a_total)
    return meter.integrated()


def export_sequence(job: ExportJob, progress=None, cancel: threading.Event | None = None,
                    stage=None) -> ExportResult:
    """Eksportuje sekwencję. ``progress(frame, total, eta_s, fps)`` wołane co kilka klatek (szybkość liczona od
    pierwszej gotowej klatki – bez etapów przygotowania), ``stage(tekst, ułamek)`` – etapy przed obrazem
    (odszumianie, pomiar głośności).

    Plik powstaje jako ``nazwa.part.mp4`` i dopiero po udanym końcu dostaje właściwą nazwę.
    """
    import av
    from av.video.reformatter import Colorspace

    seq = freeze(job.seq, job.pool)          # kopia dla wątku eksportu (indeks czasu, sekwencje zagnieżdżone)
    ft = frame_ticks(seq.fps)
    start, end, total = frame_span(seq, job.start, job.end)
    if total <= 0:
        raise ExportError("Sekwencja jest pusta – nie ma czego eksportować.")
    enc_name = job.encoder or best_encoder()
    if enc_name is None or enc_name not in ENCODER_BY_NAME:
        raise ExportError("Nie znaleziono działającego kodera H.264.")
    enc = ENCODER_BY_NAME[enc_name]
    w, h = output_size(seq, job.height)
    duration = ticks_to_s(end - start)
    bitrate = limit_bitrate(job.limit_mb, duration) if job.limit_mb else None

    final = Path(job.path)
    final.parent.mkdir(parents=True, exist_ok=True)
    part = final.with_name(final.stem + ".part" + final.suffix)
    comp = Compositor(job.pool, export=True)
    mixer = AudioMixer(job.pool, AUDIO_RATE) if job.audio else None
    if mixer is not None:
        mixer.meter = False
    t_begin = time.perf_counter()
    stats = {"render": 0.0, "convert": 0.0, "encode": 0.0, "audio": 0.0}
    pipe: _Pipe | None = None
    workers: list[threading.Thread] = []
    counts = {"direct": 0}
    lufs_in, gain_db = None, 0.0
    try:
        a_start = int(round(start * AUDIO_RATE / TICKS_PER_SECOND))
        a_total = int(round((end - start) * AUDIO_RATE / TICKS_PER_SECOND))
        source = None
        if mixer is not None:
            prepare_denoise(seq, job.pool, stage, cancel)
            if job.normalize:
                lufs_in = measure_mix(seq, mixer, a_start, a_total, stage, cancel)
                gain_db = AFX.norm_gain_db(lufs_in)
                source = AFX.NormalizedSource(lambda s0, k: mixer.mix(seq, s0, k, clip=False), a_start, gain_db)
        with av.open(str(part), "w", format="mp4", options={"movflags": "+faststart"}) as out:
            try:
                vs = out.add_stream(enc.name, rate=Fraction(seq.fps_num, seq.fps_den),
                                    options=encoder_options(enc.name, job.quality, bitrate, float(seq.fps), job.hw))
                vs.width, vs.height, vs.pix_fmt = w, h, enc.pix_fmt
                cc = vs.codec_context
                cc.color_primaries, cc.color_trc, cc.colorspace, cc.color_range = 1, 1, 1, 1   # BT.709, zakres TV
                if bitrate:
                    cc.bit_rate = bitrate
            except Exception as e:  # noqa: BLE001 – koder nie istnieje / nie ruszył na tym sprzęcie
                raise EncoderError(str(e)) from e
            as_ = None
            if mixer is not None:
                as_ = out.add_stream("aac", rate=AUDIO_RATE)
                as_.layout = "stereo"
                as_.bit_rate = AUDIO_BITRATE
            tb = Fraction(seq.fps_den, seq.fps_num)
            a_done = 0
            t_first = last_report = 0.0
            pipe = _Pipe(cancel)
            q_img: queue.Queue = queue.Queue(PIPE_DEPTH)
            q_vf: queue.Queue = queue.Queue(PIPE_DEPTH)

            def render_stage():
                """Wątek 1: klatki z kompozytora (albo prosto z pliku – szybka ścieżka)."""
                try:
                    for k in range(total):
                        t = start + int(round(k * ft))
                        t0 = time.perf_counter()
                        src = comp.direct_frame(seq, t, (w, h)) if job.direct else None
                        item = ("direct", src) if src is not None else ("img", comp.render(seq, t, size=(w, h)))
                        counts["direct"] += src is not None
                        stats["render"] += time.perf_counter() - t0
                        if not pipe.put(q_img, item):
                            return
                    pipe.put(q_img, None)
                except BaseException as e:  # noqa: BLE001 – błąd przekazujemy do wątku głównego
                    pipe.put(q_img, e)

            def convert_stage():
                """Wątek 2: BGRA → YUV (BT.709) dla kodera."""
                try:
                    while True:
                        item = pipe.get(q_img)
                        if item is None or isinstance(item, BaseException):
                            pipe.put(q_vf, item)
                            return
                        kind, obj = item
                        t0 = time.perf_counter()
                        if kind == "direct":
                            vf = obj.reformat(format=enc.pix_fmt)
                        else:
                            bpl = obj.bytesPerLine()
                            view = np.frombuffer(obj.constBits(), np.uint8, count=bpl * h).reshape(h, bpl // 4, 4)
                            vf = av.VideoFrame.from_ndarray(np.ascontiguousarray(view[:, :w]), format="bgra")
                            vf = vf.reformat(format=enc.pix_fmt, dst_colorspace=Colorspace.ITU709)
                        stats["convert"] += time.perf_counter() - t0
                        if not pipe.put(q_vf, vf):
                            return
                except ExportCancelled:
                    return
                except BaseException as e:  # noqa: BLE001
                    pipe.put(q_vf, e)

            workers = [threading.Thread(target=render_stage, name="studiohd-export-render", daemon=True),
                       threading.Thread(target=convert_stage, name="studiohd-export-convert", daemon=True)]
            for th in workers:
                th.start()
            for i in range(total):
                if cancel is not None and cancel.is_set():
                    raise ExportCancelled()
                vf = pipe.get(q_vf)
                if isinstance(vf, BaseException):
                    raise vf
                if vf is None:
                    raise ExportError("Potok eksportu skończył się przed czasem.")
                vf.pts = i                                # tu, nie w wątku – ta sama klatka z pliku może wrócić 2×
                vf.time_base = tb                         # klatka z pliku ma podstawę czasu strumienia źródłowego
                vf.pict_type = 0                          # typ klatki z pliku nie wymusza klatki kluczowej
                t2 = time.perf_counter()
                for pkt in _encode(vs, vf):
                    out.mux(pkt)
                t3 = time.perf_counter()
                stats["encode"] += t3 - t2
                # dźwięk do tej samej chwili co obraz (przeplot w pliku)
                if as_ is not None:
                    want = min(a_total, int(round((i + 1) * ft * AUDIO_RATE / TICKS_PER_SECOND)))
                    while a_done + AAC_FRAME <= want or (i == total - 1 and a_done < a_total):
                        n = AAC_FRAME
                        data = source.read(n) if source is not None else mixer.mix(seq, a_start + a_done, n)
                        if a_done + n > a_total:          # ostatnia ramka: cisza po końcu zakresu
                            data[a_total - a_done:] = 0
                        af = av.AudioFrame.from_ndarray(np.ascontiguousarray(data.T), format="fltp", layout="stereo")
                        af.sample_rate = AUDIO_RATE
                        af.pts = a_done
                        af.time_base = Fraction(1, AUDIO_RATE)
                        for pkt in as_.encode(af):
                            out.mux(pkt)
                        a_done += n
                    stats["audio"] += time.perf_counter() - t3
                now = time.perf_counter()
                if i == 0:                                # od tej chwili liczymy szybkość i czas do końca
                    t_first = last_report = now
                if progress is not None and (now - last_report > 0.2 or i == total - 1):
                    last_report = now
                    el = now - t_first
                    fps = i / el if el > 0 else 0.0
                    progress(i + 1, total, (total - i - 1) / fps if fps else 0.0, fps)
            if cancel is not None and cancel.is_set():   # anulowano przy ostatniej klatce
                raise ExportCancelled()
            for pkt in _encode(vs, None):
                out.mux(pkt)
            if as_ is not None:
                for pkt in as_.encode(None):
                    out.mux(pkt)
        if final.exists():
            final.unlink()
        part.replace(final)
    except ExportCancelled:
        part.unlink(missing_ok=True)
        raise
    except EncoderError as e:
        part.unlink(missing_ok=True)
        raise EncoderError(f"Błąd kodowania ({enc.label}): {e}") from e
    except ExportError:
        part.unlink(missing_ok=True)
        raise
    except OSError as e:
        part.unlink(missing_ok=True)
        raise ExportError(f"Błąd zapisu pliku: {e.strerror or e}") from e
    except Exception as e:  # noqa: BLE001 – błędy kodera/PyAV
        part.unlink(missing_ok=True)
        raise ExportError(f"Błąd kodowania ({enc.label}): {e}") from e
    finally:
        if pipe is not None:
            pipe.stop.set()
            for th in workers:
                th.join(timeout=10)                       # kompozytor zamykamy dopiero po wątku składania
        comp.close()
        if mixer is not None:
            mixer.close()
    secs = time.perf_counter() - t_begin
    st = {k: round(1000 * v / total, 2) for k, v in stats.items()}
    st["direct"] = counts["direct"]
    return ExportResult(str(final), enc.name, total, secs, duration, final.stat().st_size, w, h, st, lufs_in, gain_db)


def export_with_fallback(job: ExportJob, progress=None, cancel: threading.Event | None = None, stage=None,
                         notice=None) -> ExportResult:
    """Eksport z koderem zapasowym (etap 10): gdy koder automatyczny albo jeszcze niesprawdzony (np. AMF / Quick
    Sync pierwszy raz) zawiedzie, eksport zaczyna się od nowa na następnym koderze z listy.

    ``notice(zawiódł, następny)`` – nazwy koderów do komunikatu. Koder, który zawiódł, jest zapamiętywany jako
    zawodny (automatyczny wybór go pomija), udany – jako sprawdzony. Koder wybrany ręcznie i już sprawdzony nie
    jest zamieniany – błąd trafia do użytkownika."""
    order = fallback_order(job.encoder)
    if not order:
        raise ExportError("Nie znaleziono działającego kodera H.264.")
    tried: list[tuple[str, str]] = []
    for i, name in enumerate(order):
        job_i = job if name == job.encoder else ExportJob(**{**job.__dict__, "encoder": name})
        verified = is_verified(name)
        try:
            try:
                res = export_sequence(job_i, progress, cancel, stage)
            except EncoderError:
                if name != "h264_mf" or not job_i.hw:
                    raise
                # sprzętowy MFT bywa odrzucany (sterownik, ustawienia) – programowy koder Microsoftu, ta sama nazwa
                job_i = ExportJob(**{**job_i.__dict__, "hw": False})
                res = export_sequence(job_i, progress, cancel, stage)
        except EncoderError as e:
            mark_encoder(name, False, str(e))
            tried.append((name, str(e)))
            may_retry = job.encoder is None or i > 0 or not verified
            if not may_retry or i + 1 >= len(order):
                raise
            if notice is not None:
                notice(name, order[i + 1])
            continue
        mark_encoder(name, True)
        res.fallback = tried
        return res
    raise ExportError("Nie znaleziono działającego kodera H.264.")


def export_audio(seq: Sequence, pool: MediaPool, path: str, tracks: set[str] | None = None,
                 start: int = 0, end: int | None = None, cancel: threading.Event | None = None,
                 progress=None, stage=None) -> str:
    """Miks wybranych ścieżek audio (np. tylko „głos”) do WAV 48 kHz 16 bit albo MP3 192 kb/s (po rozszerzeniu)."""
    import wave
    end = seq.duration if end is None else min(end, seq.duration)
    a0 = int(round(start * AUDIO_RATE / TICKS_PER_SECOND))
    n_total = int(round((end - start) * AUDIO_RATE / TICKS_PER_SECOND))
    if n_total <= 0:
        raise ExportError("Sekwencja jest pusta – nie ma czego eksportować.")
    if tracks:                                   # wybrane ścieżki (np. głos) – także gdy są wyciszone w podglądzie
        seq = Sequence.from_dict(seq.to_dict())
        for t in seq.tracks:
            if t.uid in tracks:
                t.muted = False
                t.solo = False
    seq = freeze(seq, pool)
    mp3 = str(path).lower().endswith(".mp3")
    prepare_denoise(seq, pool, stage, cancel)
    mixer = AudioMixer(pool, AUDIO_RATE)
    mixer.meter = False
    final = Path(path)
    final.parent.mkdir(parents=True, exist_ok=True)
    part = final.with_name(final.stem + ".part" + final.suffix)
    chunk = MP3_FRAME * 40 if mp3 else AUDIO_RATE   # ok. 1 s
    try:
        if mp3:
            import av
            with av.open(str(part), "w", format="mp3") as out:
                st = out.add_stream("libmp3lame", rate=AUDIO_RATE)
                st.layout = "stereo"
                st.bit_rate = MP3_BITRATE
                done = 0
                while done < n_total:
                    if cancel is not None and cancel.is_set():
                        raise ExportCancelled()
                    n = min(chunk, n_total - done)
                    data = mixer.mix(seq, a0 + done, n, tracks or None)
                    for i in range(0, n, MP3_FRAME):
                        part_ = np.ascontiguousarray(data[i:i + MP3_FRAME].T)
                        af = av.AudioFrame.from_ndarray(part_, format="fltp", layout="stereo")
                        af.sample_rate = AUDIO_RATE
                        af.pts = done + i
                        af.time_base = Fraction(1, AUDIO_RATE)
                        for pkt in st.encode(af):
                            out.mux(pkt)
                    done += n
                    if progress is not None:
                        progress(done, n_total, 0.0, 0.0)
                for pkt in st.encode(None):
                    out.mux(pkt)
        else:
            with wave.open(str(part), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(AUDIO_RATE)
                done = 0
                while done < n_total:
                    if cancel is not None and cancel.is_set():
                        raise ExportCancelled()
                    n = min(chunk, n_total - done)
                    data = mixer.mix(seq, a0 + done, n, tracks or None)
                    wf.writeframes((np.clip(data, -1, 1) * 32767).astype("<i2").tobytes())
                    done += n
                    if progress is not None:
                        progress(done, n_total, 0.0, 0.0)
        if final.exists():
            final.unlink()
        part.replace(final)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    finally:
        mixer.close()
    return str(final)


def export_audio_wav(seq: Sequence, pool: MediaPool, path: str, tracks: set[str] | None = None,
                     start: int = 0, end: int | None = None, cancel: threading.Event | None = None,
                     progress=None) -> str:
    """Zgodność z etapem 3: eksport do WAV."""
    return export_audio(seq, pool, path, tracks, start, end, cancel, progress)


# ---------------------------------------------------------------- eksport seryjny (etap 8)

def unique_path(path: str | Path, taken: set[str] | None = None) -> str:
    """Ścieżka bez nadpisywania: „nazwa.mp4”, „nazwa (2).mp4”, … (zajęte na dysku albo w ``taken``)."""
    p = Path(path)
    taken = {str(Path(t)).lower() for t in (taken or ())}
    cand, n = p, 1
    while cand.exists() or str(cand).lower() in taken:
        n += 1
        cand = p.with_name(f"{p.stem} ({n}){p.suffix}")
    return str(cand)


class _AnyEvent:
    """``is_set`` prawdziwe, gdy ustawiono którekolwiek ze zdarzeń (anuluj bieżący / anuluj wszystko)."""

    def __init__(self, *events):
        self.events = [e for e in events if e is not None]

    def is_set(self) -> bool:
        return any(e.is_set() for e in self.events)


@dataclass
class BatchItem:
    job: ExportJob
    status: str = "pending"                 # pending | ok | failed | cancelled | skipped
    result: ExportResult | None = None
    error: str = ""

    @property
    def name(self) -> str:
        return Path(self.job.path).name


@dataclass
class BatchResult:
    items: list[BatchItem]
    cancelled: bool = False                 # przerwane „Anuluj wszystko”
    seconds: float = 0.0

    def of(self, status: str) -> list[BatchItem]:
        return [i for i in self.items if i.status == status]


class BatchProgress:
    """Postęp całej serii liczony pracą (``job_weight``), nie liczbą plików: 22-minutowy film i minutowy Short nie
    zajmują po połowie paska. Bez Qt i bez zegara – dane przychodzą z ``progress`` / ``started`` serii."""

    def __init__(self, jobs: list[ExportJob]):
        self.weights = [job_weight(j) for j in jobs]
        self.total = sum(self.weights)
        self._done = [0.0] * len(jobs)          # praca wykonana w pliku (do pomiaru szybkości)
        self._secs = [0.0] * len(jobs)          # czas tej pracy

    def fraction(self, i: int, frac: float = 0.0) -> float:
        """Ułamek całości, gdy plik ``i`` jest zrobiony w ``frac``; wcześniejsze pliki (także pominięte) są za nami."""
        if self.total <= 0:
            return 0.0
        return min(1.0, (sum(self.weights[:i]) + self.weights[i] * frac) / self.total)

    def eta(self, i: int, frame: int, frames: int, eta: float, fps: float) -> float:
        """Sekundy do końca całej serii: reszta bieżącego pliku (``eta``) + następne pliki w dotychczasowym tempie."""
        self._done[i] = self.weights[i] * frame / max(1, frames)
        self._secs[i] = frame / fps if fps > 0 else 0.0
        done = sum(self._done)
        return eta + (sum(self.weights[i + 1:]) * sum(self._secs) / done if done > 0 else 0.0)


def export_many(jobs: list[ExportJob], progress=None, cancel: threading.Event | None = None,
                skip: threading.Event | None = None, stage=None, started=None) -> BatchResult:
    """Eksport wielu sekwencji po kolei (koder sprzętowy i tak jest jeden).

    ``progress(i, n, klatka, wszystkie, eta_s, kl/s)`` i ``stage(i, n, tekst, ułamek)`` – postęp bieżącego pliku,
    ``started(i, n, ścieżka)`` – początek pliku. ``skip`` – anuluje bieżący plik i przechodzi do następnego,
    ``cancel`` – przerywa całość (pozostałe dostają status „skipped”). Pliki nie są nadpisywane – kolizja nazwy
    (na dysku albo w kolejce) dopisuje „ (2)”. Niedokończony plik jest usuwany. Błąd jednego pliku nie przerywa
    pozostałych – powód trafia do raportu.
    """
    t0 = time.perf_counter()
    items = [BatchItem(j) for j in jobs]
    out = BatchResult(items)
    taken: set[str] = set()
    n = len(items)
    for i, it in enumerate(items):
        if cancel is not None and cancel.is_set():
            out.cancelled = True
            for rest in items[i:]:
                rest.status = "skipped"
            break
        if skip is not None:
            skip.clear()
        it.job.path = unique_path(it.job.path, taken)
        taken.add(it.job.path)
        if started is not None:
            started(i, n, it.job.path)
        prog = (lambda *a, i=i: progress(i, n, *a)) if progress is not None else None
        stg = (lambda text, frac, i=i: stage(i, n, text, frac)) if stage is not None else None
        try:
            it.result = export_with_fallback(it.job, prog, _AnyEvent(cancel, skip), stg)
            it.status = "ok"
        except ExportCancelled:
            it.status = "cancelled"
            if cancel is not None and cancel.is_set():
                out.cancelled = True
                for rest in items[i + 1:]:
                    rest.status = "skipped"
                break
        except ExportError as e:
            it.status, it.error = "failed", str(e)
        except Exception as e:  # noqa: BLE001 – raport zamiast przerwania serii
            it.status, it.error = "failed", f"{type(e).__name__}: {e}"
    out.seconds = time.perf_counter() - t0
    return out
