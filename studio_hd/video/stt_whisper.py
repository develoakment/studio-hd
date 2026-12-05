"""Silnik rozpoznawania mowy Whisper offline (etap 29): faster-whisper (CTranslate2), licencja MIT.

- ``WhisperEngine`` – protokół ``stt.Engine``: ``available()`` = biblioteka w paczce + zainstalowany model,
  ``transcribe(audio, …)`` – próbki ``stt.Audio`` 16 kHz (albo ścieżka pliku) → ``stt.Segment`` (czasy względem
  początku próbek, ze słowami przy ``words=True``),
- urządzenie: ``auto`` → karta NVIDIA (``float16``), gdy jest i ma biblioteki CUDA (Pakiet NVIDIA), inaczej procesor
  ``int8``; brak pamięci karty / błąd CUDA → ponownie na procesorze z ostrzeżeniem (``on_info``),
- długie cisze pomijane (``stt.speech_regions`` → ``clip_timestamps``), filtr halucynacji (``stt.is_hallucination``),
- ``task="translate"`` (etap 30) z modelem bez tłumaczenia (large-v3-turbo) → ``TranslateNotSupported``.

Uruchamiany w **procesie roboczym** (``stt_worker``) – awaria CTranslate2 nie wywraca programu. Import
``faster_whisper`` jest leniwy (ciężkie DLL), ``available()`` tylko szuka modułów.
"""
from __future__ import annotations

import bisect
from pathlib import Path
from typing import Callable

import numpy as np

from studio_hd.video import stt
from studio_hd.video import stt_models as SM

BEAM = 5
GPU_ERRORS = ("out of memory", "cuda", "cublas", "cudnn", "cudaerror")

_CONFIG = {"model": "", "device": "auto"}


class TranslateNotSupported(ValueError):
    pass


def configure(model: str = "", device: str = "auto") -> None:
    """Model domyślny (``stt/model``; pusty = automatycznie) i urządzenie (``stt/device``: auto / cpu / cuda)."""
    _CONFIG["model"] = str(model or "")
    _CONFIG["device"] = str(device or "auto")


def effective_model(model: str = "", base: Path | None = None) -> str:
    """Model do użycia: wybrany (gdy zainstalowany), inaczej domyślny dla sprzętu, inaczej pierwszy zainstalowany
    (od najlepszego)."""
    inst = SM.installed(base)
    want = model or _CONFIG["model"]
    if want and want in inst:
        return want
    gpu = SM.cuda_ready(base) and _CONFIG["device"] != "cpu"
    d = SM.default_model(gpu)
    if d in inst:
        return d
    return next(reversed(list(inst)), "") if inst else ""


def translates(mid: str) -> bool:
    """Model umie ``task="translate"`` (flaga ``translate`` manifestu; large-v3-turbo – nie)."""
    return bool((SM.model(mid) or {}).get("translate", True))


def translate_model(model: str = "", base: Path | None = None) -> str:
    """Etap 30: model do tłumaczenia na angielski – wybrany, gdy tłumaczy, inaczej najlepszy zainstalowany, który
    tłumaczy (jakość, potem szybkość); brak – ""."""
    chosen = effective_model(model, base)
    if chosen and translates(chosen):
        return chosen
    cands = [m for m in SM.installed(base) if translates(m)]
    if not cands:
        return ""
    rank = {m: ((SM.model(m) or {}).get("quality", 0), (SM.model(m) or {}).get("speed", 0)) for m in cands}
    return max(cands, key=lambda m: rank[m])


def resolve_device(pref: str = "auto", base: Path | None = None) -> tuple[str, str]:
    """(``cuda`` | ``cpu``, typ obliczeń)."""
    pref = pref or "auto"
    if pref != "cpu" and SM.cuda_ready(base):
        return "cuda", "float16"
    return "cpu", "int8"


class WhisperEngine:
    name = "whisper"

    def __init__(self, model: str = "", device: str = "", base: Path | None = None):
        self.base = Path(base) if base else None
        self.model = model
        self.device = device or _CONFIG["device"]
        self._loaded = None                  # (model, device, compute, WhisperModel)
        self.used_device = ""

    # ------------------------------------------------------------ dostępność
    @property
    def reason(self) -> str:
        if not SM.engine_importable():
            return stt.NO_LIBRARY
        if not SM.installed(self.base):
            return stt.NO_MODEL
        return ""

    def available(self) -> bool:
        return not self.reason

    def model_id(self) -> str:
        return effective_model(self.model, self.base)

    # ------------------------------------------------------------ model
    def _load(self, device: str, compute: str):
        mid = self.model_id()
        if not mid:
            raise RuntimeError(stt.NO_MODEL)
        if self._loaded and self._loaded[:3] == (mid, device, compute):
            return self._loaded[3]
        if device == "cuda":
            SM.prepare_cuda(self.base)
        from faster_whisper import WhisperModel
        kw = {"cpu_threads": max(1, SM.physical_cores() - 1)} if device == "cpu" else {}
        m = WhisperModel(str(SM.item_dir(mid, self.base)), device=device, compute_type=compute,
                         local_files_only=True, **kw)
        self._loaded = (mid, device, compute, m)
        self.used_device = device
        return m

    def check_task(self, task: str) -> None:
        mid = self.model_id()
        info = SM.model(mid) or {}
        if task == "translate" and not info.get("translate", True):
            raise TranslateNotSupported(
                f"Model {info.get('name', mid)} nie tłumaczy na angielski – wybierz medium albo large-v3")

    # ------------------------------------------------------------ rozpoznawanie
    def transcribe(self, audio, track: int = 0, language: str | None = None, task: str = "transcribe",
                   progress: Callable | None = None, cancel=None, words: bool = True, prompt: str = "",
                   on_info: Callable[[dict], None] | None = None) -> list[stt.Segment]:
        self.check_task(task)
        if not isinstance(audio, stt.Audio):
            audio = stt.load_audio(str(audio), track)
        samples = np.asarray(audio.samples, np.float32)
        regions = stt.speech_regions(samples, audio.rate)
        if not regions:
            if progress:
                progress(1, 1)
            return []
        device, compute = resolve_device(self.device, self.base)
        try:
            return self._run(samples, audio.rate, regions, language, task, words, prompt, device, compute,
                             progress, cancel, on_info)
        except Exception as e:  # noqa: BLE001 – CTranslate2 zgłasza RuntimeError z tekstem CUDA
            if device != "cuda" or not any(k in str(e).lower() for k in GPU_ERRORS):
                raise
            if on_info:
                on_info({"warning": "Karta graficzna nie dała rady (" + str(e).splitlines()[0][:120] +
                                    ") – rozpoznawanie na procesorze"})
            self._loaded = None
            return self._run(samples, audio.rate, regions, language, task, words, prompt, "cpu", "int8",
                             progress, cancel, on_info)

    def _run(self, samples, rate, regions, language, task, words, prompt, device, compute, progress, cancel,
             on_info) -> list[stt.Segment]:
        loaded = self._loaded is not None and self._loaded[:3] == (self.model_id(), device, compute)
        if on_info and not loaded:                       # model w pamięci procesu – bez „wczytywania” przy klipie 2+
            on_info({"status": "loading", "device": device, "compute": compute, "model": self.model_id()})
        model = self._load(device, compute)
        if on_info:
            on_info({"status": "running", "device": device, "compute": compute, "model": self.model_id()})
            on_info({"block": 0, "blocks": len(regions)})    # etap 33: fragmenty mowy do bloczka zadań
        starts = [float(r[0]) for r in regions]
        total = len(samples) / rate
        clips = [round(x, 3) for r in regions for x in r]
        segs, _info = model.transcribe(
            samples, language=language or None, task=task, beam_size=BEAM, word_timestamps=bool(words),
            initial_prompt=prompt or None, vad_filter=False, clip_timestamps=clips,
            condition_on_previous_text=False,
            hallucination_silence_threshold=2.0 if words else None)
        out: list[tuple[stt.Segment, float | None]] = []
        for s in segs:
            if cancel is not None and cancel.is_set():
                raise SM.Cancelled()
            if progress:
                progress(min(total, float(s.end)), total)
            wp = (sum(x.probability for x in s.words) / len(s.words)) if s.words else None
            bad = stt.is_hallucination(s.text, s.start, s.end, regions, s.no_speech_prob, s.avg_logprob,
                                       s.compression_ratio, wp)
            if on_info:
                on_info({"block": max(1, bisect.bisect_right(starts, float(s.start) + 1e-3)),
                         "blocks": len(regions), "text": "" if bad else s.text.strip()[:160]})
            if bad:
                continue
            w = [(float(x.start), float(x.end), x.word) for x in (s.words or [])] or None
            out.append((stt.Segment(float(s.start), float(s.end), s.text.strip(), w), wp))
        if progress:
            progress(total, total)
        return stt.drop_repeats(out)


class FakeEngine:
    """Atrapa do testów procesu roboczego (``job["fake"]``): każdy fragment mowy = segment „mowa N”.
    ``delay`` – sekundy na fragment (test anulowania zabiciem procesu)."""
    name = "fake"
    reason = ""
    used_device = "cpu"

    def __init__(self, delay: float = 0.0):
        self.delay = delay

    def available(self) -> bool:
        return True

    def transcribe(self, audio, track: int = 0, language: str | None = None, task: str = "transcribe",
                   progress=None, cancel=None, words: bool = True, prompt: str = "", on_info=None):
        import time
        regions = stt.speech_regions(np.asarray(audio.samples, np.float32), audio.rate)
        total = len(audio.samples) / audio.rate
        out = []
        word = "speech" if task == "translate" else "mowa"      # etap 30: przebieg „angielski” rozpoznawalny
        self.tasks = getattr(self, "tasks", []) + [task]
        if on_info:
            on_info({"status": "running", "device": "cpu", "model": "fake"})
            on_info({"block": 0, "blocks": len(regions)})
        for i, (a, b) in enumerate(regions):
            if self.delay:
                time.sleep(self.delay)
            if cancel is not None and cancel.is_set():
                raise SM.Cancelled()
            out.append(stt.Segment(a, b, f"{word} {i + 1}", [(a, b, f" {word} {i + 1}")] if words else None))
            if on_info:
                on_info({"block": i + 1, "blocks": len(regions), "text": f"{word} {i + 1}"})
            if progress:
                progress(b, total)
        return out
