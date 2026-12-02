"""Test Trybu Wideo dla ``--selftest`` (wersja spakowana): próbka → sekwencja z napisem i przejściem → eksport 2 s.

Nie zależy od ``tests/`` – próbkę generuje PyAV z buildu (sprawdza przy okazji biblioteki FFmpeg z instalatora).
Wymaga działającej ``QApplication`` (napis rysuje Qt).
"""
from __future__ import annotations

import os
from fractions import Fraction
from pathlib import Path

import numpy as np

FPS = 30
SAMPLE_S = 3.0
EXPORT_S = 2.0
SAMPLE_SIZE = (320, 180)
COLORS = [(220, 30, 30), (30, 60, 220), (30, 200, 60)]   # kolejne sekundy próbki


class SelftestError(RuntimeError):
    pass


def make_sample(path: str | Path, seconds: float = SAMPLE_S, fps: int = FPS,
                size: tuple[int, int] = SAMPLE_SIZE) -> Path:
    """MP4 (MPEG-4 Part 2 + AAC) z kolorowymi sekundami i tonem 440 Hz."""
    import av
    w, h = size
    path = Path(path)
    with av.open(str(path), "w", format="mp4") as out:
        vs = out.add_stream("mpeg4", rate=fps)
        vs.width, vs.height, vs.pix_fmt = w, h, "yuv420p"
        vs.codec_context.colorspace = 1           # BT.709
        vs.options = {"qscale": "3", "g": str(fps)}
        a = out.add_stream("aac", rate=48000)
        a.layout = "stereo"
        a.metadata["title"] = "Gra"
        for i in range(int(seconds * fps)):
            arr = np.zeros((h, w, 3), np.uint8)
            arr[:] = COLORS[int(i / fps) % len(COLORS)]
            x = (i * 4) % (w - 20)
            arr[h // 2 - 10:h // 2 + 10, x:x + 20] = 255     # ruch – kolejne klatki się różnią
            fr = av.VideoFrame.from_ndarray(arr, format="rgb24").reformat(format="yuv420p", dst_colorspace="ITU709")
            fr.pts = i
            for pkt in vs.encode(fr):
                out.mux(pkt)
        for pkt in vs.encode(None):
            out.mux(pkt)
        total, pos = int(seconds * 48000), 0
        while pos < total:
            k = min(1024, total - pos)
            s = (0.3 * np.sin(2 * np.pi * 440.0 * (np.arange(k) + pos) / 48000)).astype(np.float32)
            af = av.AudioFrame.from_ndarray(np.stack([s, s]), format="fltp", layout="stereo")
            af.sample_rate, af.pts, af.time_base = 48000, pos, Fraction(1, 48000)
            pos += k
            for pkt in a.encode(af):
                out.mux(pkt)
        for pkt in a.encode(None):
            out.mux(pkt)
    return path


def count_frames(path: str | Path) -> tuple[int, bool]:
    """(liczba zdekodowanych klatek obrazu, czy plik ma dźwięk)."""
    import av
    with av.open(str(path)) as c:
        has_audio = bool(c.streams.audio)
        n = sum(1 for _ in c.decode(video=0))
    return n, has_audio


def build_project(sample: str | Path):
    """Projekt z sekwencją 640×360 @30 (2 s): sekunda 1 i 3 próbki z przenikaniem na cięciu, napis na górze."""
    from studio_hd.core.project import Project
    from studio_hd.video import edit
    from studio_hd.video.elements import text_element
    from studio_hd.video.timeline import Sequence, s_to_ticks
    project = Project("selftest")
    ref = project.media.add(sample)
    seq = Sequence.create("Selftest", 640, 360, fps=FPS)
    project.sequences.append(seq)
    cut = s_to_ticks(1.0)
    seq.insert_media(ref, at=0, src_in=0, src_out=cut)                    # czerwona (za cięciem: niebieska)
    seq.insert_media(ref, at=cut, src_in=s_to_ticks(2.0))                 # zielona sekunda
    video = seq.tracks_of("video")[0]
    if len(video.clips) != 2:
        raise SelftestError(f"Oczekiwano 2 klipów na ścieżce wideo, jest {len(video.clips)}")
    if edit.add_transition(seq, video.uid, cut) is None:
        raise SelftestError("Nie udało się dodać przejścia na cięciu")
    seq.insert_element(text_element("Studio-HD", font_size=48), at=0, duration=s_to_ticks(EXPORT_S), name="Napis")
    return project, seq


def run(out_dir: str | Path, encoders: list[str] | None = None) -> dict:
    """Pełny test. ``encoders`` – lista koderów do sprawdzenia (``None`` = automatyczny wybór z zapasowymi).
    Zwraca raport; błąd = wyjątek ``SelftestError``."""
    from studio_hd.core.project import Project
    from studio_hd.video import export as E
    from studio_hd.video.compositor import Compositor
    from studio_hd.video.timeline import s_to_ticks
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sample = make_sample(out / "selftest_sample.mp4")
    project, seq = build_project(sample)
    # podgląd: klatka w połowie przenikania – mieszanka niebieskiej (lewy klip) i zielonej (prawy) sekundy
    comp = Compositor(project.media)
    try:
        img = comp.render(seq, s_to_ticks(1.0), size=(320, 180))
    finally:
        comp.close()
    if img.isNull():
        raise SelftestError("Kompozytor zwrócił pustą klatkę")
    img.save(str(out / "selftest_frame.png"))
    px = img.pixelColor(16, 16)
    if not (px.green() > 80 and px.blue() > 80 and px.red() < 80):
        raise SelftestError(f"Przejście nie miesza obrazu: piksel {px.name()}")
    report = {"ffmpeg": _ffmpeg_version(), "available": E.available_encoders(), "exports": []}
    want = int(round(EXPORT_S * FPS))
    for name in (encoders or [None]):
        if name is not None and name not in E.ENCODER_BY_NAME:
            raise SelftestError(f"Nieznany koder: {name}")
        tag = name or "auto"
        job = E.ExportJob(seq, project.media, str(out / f"selftest_{tag}.mp4"), start=0, end=s_to_ticks(EXPORT_S),
                          encoder=name)
        res = E.export_with_fallback(job)
        frames, has_audio = count_frames(res.path)
        if res.frames != want or frames != want:
            raise SelftestError(f"{tag}: oczekiwano {want} klatek, eksport {res.frames}, w pliku {frames}")
        if not has_audio:
            raise SelftestError(f"{tag}: plik bez dźwięku")
        if name is not None and res.encoder != name:          # wybrany koder zawiódł, zadziałał zapasowy
            raise SelftestError(f"{tag}: koder nie działa ({res.fallback}), eksport przez {res.encoder}")
        report["exports"].append({"encoder": res.encoder, "frames": frames, "size": res.size})
    report["audio_out"] = check_audio_output()
    report["audio_in"] = check_audio_input()             # etap 28: nagrywanie głosu (QAudioSource)
    report["stt"] = check_stt(out, sample)               # etap 29: rozpoznawanie mowy (CTranslate2 w paczce)
    # zapis i odczyt projektu z sekwencją
    path = project.save(str(out / "selftest_video.shd"))
    back = Project.load(path)
    seq2 = back.sequences[0] if back.sequences else None
    if seq2 is None or not any(c.props.get("trans_in") for t in seq2.tracks for c in t.clips):
        raise SelftestError("Projekt po odczycie nie ma sekwencji z przejściem")
    if seq2.duration != seq.duration:
        raise SelftestError("Projekt po odczycie ma inną długość sekwencji")
    return report


def check_audio_output(seconds: float = 0.3) -> str:
    """Wyjście dźwięku Qt (QAudioSink – odtwarzanie w Trybie Wideo): 0,3 s ciszy na domyślne urządzenie.
    Sprawdza wtyczkę ``multimedia/`` w buildzie. Brak urządzenia (np. Windows Sandbox) to nie błąd."""
    import os
    import time
    if os.environ.get("STUDIOHD_NO_AUDIO"):                  # testy nie grają dźwięku
        return "pominięte (STUDIOHD_NO_AUDIO)"
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
    dev = QMediaDevices.defaultAudioOutput()
    if dev.isNull():
        return "brak urządzenia"
    fmt = QAudioFormat()
    fmt.setSampleRate(48000)
    fmt.setChannelCount(2)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    sink = QAudioSink(dev, fmt)
    io = sink.start()
    if io is None or sink.error().name != "NoError":       # QtAudio.Error (Qt ≥ 6.7) / QAudio.Error
        raise SelftestError(f"Wyjście dźwięku nie działa: {sink.error()}")
    io.write(bytes(int(48000 * seconds) * 4))
    end = time.perf_counter() + 3.0
    while sink.processedUSecs() <= 0 and time.perf_counter() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)
    played, err = sink.processedUSecs(), sink.error()
    sink.stop()
    if played <= 0 or err.name not in ("NoError", "UnderrunError"):
        raise SelftestError(f"Wyjście dźwięku nie odtwarza: {err}, {played} µs")
    return f"OK {dev.description()}"


def check_audio_input(seconds: float = 0.5) -> str:
    """Wejście dźwięku Qt (QAudioSource – nagrywanie głosu, etap 28): lista mikrofonów i 0,5 s nagrania
    z domyślnego. Sprawdza, że build bez wtyczki ffmpegmediaplugin nadal nagrywa. Brak mikrofonu to nie błąd."""
    import os
    import time
    if os.environ.get("STUDIOHD_NO_AUDIO"):
        return "pominięte (STUDIOHD_NO_AUDIO)"
    from PySide6.QtCore import QCoreApplication
    from studio_hd.video import recorder as R
    devs = R.input_devices()
    if not devs:
        return "brak mikrofonu"
    try:
        src = R.QtSource(None)
    except OSError as e:
        raise SelftestError(f"Wejście dźwięku nie działa: {e}") from None
    got = 0
    end = time.perf_counter() + seconds
    limit = end + 3.0
    try:
        while time.perf_counter() < (end if got else limit):
            QCoreApplication.processEvents()
            x = src.read()
            got += 0 if x is None else len(x)
            time.sleep(0.01)
    finally:
        name = src.device_name
        src.close()
    if got <= 0:
        raise SelftestError(f"Mikrofon nie zwraca próbek ({name})")
    return f"OK {name}, {len(devs)} wejść, {got / R.RATE:.2f} s"


def check_stt(out_dir: Path, sample: Path) -> dict:
    """Rozpoznawanie mowy (etap 29): import ``ctranslate2`` + ``faster_whisper`` w paczce, liczba kart CUDA, proces
    roboczy ``--stt-worker`` (atrapa silnika – sprawdza wejście procesu i protokół), a gdy jest model
    (``STUDIOHD_STT_MODELS`` albo folder modeli) – prawdziwe rozpoznawanie 3 s próbki (ton = pusty wynik bez błędu)."""
    import json
    import subprocess
    from studio_hd.video import stt_models as SM
    from studio_hd.video import stt_worker as SW
    try:
        import ctranslate2
        import faster_whisper
    except Exception as e:  # noqa: BLE001
        raise SelftestError(f"Brak silnika rozpoznawania mowy w paczce: {e}") from None
    rep: dict = {"ctranslate2": ctranslate2.__version__, "faster_whisper": faster_whisper.__version__}
    try:
        rep["cuda_devices"] = int(ctranslate2.get_cuda_device_count())
    except Exception as e:  # noqa: BLE001 – brak sterownika NVIDIA to nie błąd
        rep["cuda_devices"] = f"? ({e})"
    root = os.environ.get("STUDIOHD_STT_MODELS", "")
    base = Path(root) if root else SM.root()
    have = [m for m in ("tiny", "base", "small") if SM.is_installed(m, base)]

    def worker(job: dict, name: str) -> list[dict]:
        jp, res = out_dir / f"stt_{name}.json", out_dir / f"stt_{name}.jsonl"
        res.unlink(missing_ok=True)
        jp.write_text(json.dumps(dict(job, out=str(res))), encoding="utf-8")
        try:
            rc = subprocess.run(SM.worker_command() + [str(jp)], timeout=300,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
        except subprocess.TimeoutExpired:
            raise SelftestError(f"Proces rozpoznawania ({name}) nie skończył w 5 min") from None
        events, _pos = SW.read_lines(res, 0)
        if rc != 0 or not events or "done" not in events[-1]:
            raise SelftestError(f"Proces rozpoznawania ({name}) – kod {rc}: {events[-1:] if events else 'brak wyników'}")
        return events
    item = {"id": "s", "path": str(sample), "stream": 0, "start_s": 0.0, "end_s": 3.0}
    worker({"fake": True, "items": [item], "words": True}, "fake")
    rep["worker"] = "OK"
    if have:
        ev = worker({"root": str(base), "model": have[0], "device": "auto", "language": "pl", "items": [item]},
                    have[0])
        rep["model"] = f"{have[0]}: {ev[-1].get('device')} {ev[-1].get('seconds')} s"
    else:
        rep["model"] = "brak zainstalowanego modelu (pominięte)"
    return rep


def _ffmpeg_version() -> str:
    try:
        import av
        return f"PyAV {av.__version__}, FFmpeg {av.ffmpeg_version_info}"
    except Exception:  # noqa: BLE001
        return "?"
