"""Nowości, etap 29: silnik Whisper (atrapa ``faster_whisper``), wykrywanie mowy, filtr halucynacji, dźwięk klipu,
proces roboczy ``--stt-worker`` (protokół linii JSON, zabicie procesu) i kolejka ``SttJobs``."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import types
import wave
from pathlib import Path

import numpy as np
import pytest

from studio_hd.video import stt
from studio_hd.video import stt_models as SM
from studio_hd.video import stt_whisper as W
from studio_hd.video import stt_worker as SW
from studio_hd.video.timeline import Clip, s_to_ticks, ticks_to_s
from tests.test_video_stt_models import fake  # noqa: F401 – fixture: sztuczny manifest + serwer

ROOT = Path(__file__).resolve().parents[1]
BURSTS = [(1.0, 2.5), (6.0, 7.0)]            # „mowa” w próbce (sekundy)


def make_speech(path: Path, seconds: float = 9.0, rate: int = 48000, level_db: float = -20.0,
                floor_db: float = -70.0, bursts=BURSTS) -> Path:
    """WAV mono: szum tła ``floor_db`` + „głos” (300 Hz z harmonicznymi) ``level_db`` w ``bursts``."""
    rng = np.random.default_rng(7)
    n = int(seconds * rate)
    t = np.arange(n) / rate
    x = rng.normal(0, 10 ** (floor_db / 20), n)
    v = sum(np.sin(2 * np.pi * f * t) / k for k, f in enumerate((300, 600, 900), 1))
    v = v / np.sqrt(np.mean(v ** 2)) * 10 ** (level_db / 20)
    for a, b in bursts:
        m = (t >= a) & (t < b)
        x[m] += v[m]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return path


@pytest.fixture(scope="module")
def speech(tmp_path_factory) -> Path:
    return make_speech(tmp_path_factory.mktemp("stt") / "glos.wav")


# ---------------------------------------------------------------- dźwięk i wykrywanie mowy

def test_load_audio_range_and_offset(speech):
    a = stt.load_audio(str(speech), 0, 5.0, 8.0)
    assert a.rate == 16000 and a.offset_s == 5.0 and abs(len(a.samples) - 3 * 16000) <= 2
    rms = lambda x: float(np.sqrt(np.mean(np.square(x))))           # noqa: E731
    assert rms(a.samples[int(1.2 * 16000):int(1.8 * 16000)]) > 20 * rms(a.samples[:int(0.8 * 16000)])  # głos od 6 s
    full = stt.load_audio(str(speech))
    assert abs(len(full.samples) - 9 * 16000) <= 2 and full.offset_s == 0.0


def test_speech_regions_adaptive(speech, tmp_path):
    r = stt.speech_regions(stt.load_audio(str(speech)).samples)
    assert len(r) == 2
    assert r[0][0] == pytest.approx(0.6, abs=0.06) and r[0][1] == pytest.approx(2.9, abs=0.06)
    assert r[1][0] == pytest.approx(5.6, abs=0.06) and r[1][1] == pytest.approx(7.4, abs=0.06)
    # bardzo ciche nagranie (głos −45 dB, jak mikrofon w OBS) – próg dopasowany do szumu tła
    quiet = make_speech(tmp_path / "cichy.wav", level_db=-45.0, floor_db=-75.0)
    assert len(stt.speech_regions(stt.load_audio(str(quiet)).samples)) == 2
    assert stt.speech_regions(np.zeros(16000 * 3, np.float32)) == []
    assert stt.speech_fraction([(0.0, 1.0)], 0.5, 1.5) == pytest.approx(0.5)


def test_clip_item_trim_speed_and_span():
    S = s_to_ticks(1)
    c = Clip("v", "m", 10 * S, 2 * S, 8 * S, "audio:1", "", "Głos")
    ref = types.SimpleNamespace(path="g.wav")
    it = stt.clip_item(c, ref)
    assert it == {"id": "v", "path": "g.wav", "stream": 1, "start_s": 1.5, "end_s": 8.5}
    span = stt.clip_item(c, ref, (12 * S, 14 * S))              # zakres I/O: 2–4 s klipu → plik 4–6 s
    assert span["start_s"] == pytest.approx(3.5) and span["end_s"] == pytest.approx(6.5)
    c.props["speed"] = 2.0                                      # 2×, 3 s na osi (10–13 s): zakres 12–13 s = plik 6–8 s
    c.props["len"] = 3 * S
    span = stt.clip_item(c, ref, (12 * S, 14 * S))
    assert span["start_s"] == pytest.approx(5.5) and span["end_s"] == pytest.approx(8.5)


def test_hallucination_filter():
    H = stt.is_hallucination
    assert H("Dzięki za oglądanie!", 1, 2, word_prob=0.6, avg_logprob=-0.5)          # nagranie gry bez mowy
    assert H("KONIEC", 1, 2, word_prob=0.7, avg_logprob=-0.6)
    assert not H("Dzięki za oglądanie!", 1, 2, [(0, 3)], word_prob=0.95, avg_logprob=-0.1)   # powiedziane naprawdę
    assert H("Dzięki za oglądanie!", 10, 12, [(0, 3)], word_prob=0.95, avg_logprob=-0.1)     # ale nie w ciszy
    assert H("Napisy stworzone przez społeczność Amara.org", 1, 2, word_prob=0.99)
    assert H("...", 1, 2) and H("cokolwiek", 1, 2, word_prob=0.3)
    assert H("bla bla bla", 1, 2, compression_ratio=3.1)
    assert not H("Rzucam ognistą kulę na tych goblinów", 1, 4, [(0, 5)], word_prob=0.9, avg_logprob=-0.2)
    seg = lambda t: stt.Segment(0, 1, t)                        # noqa: E731
    kept = stt.drop_repeats([(seg("No dalej"), 0.6)] * 3 + [(seg("No dalej"), 0.95), (seg("Idziemy"), 0.7)])
    assert [s.text for s in kept] == ["No dalej", "Idziemy"]    # pewny zostaje, pętla niepewnych – nie


def test_split_long_by_word_times(qapp):
    from tests.test_video_stt import _voice
    seq, _pool, c = _voice()
    words, t = [], 6.0
    for i in range(30):
        words.append((t, t + 0.3, f" słowo{i}"))
        t += 0.4
    s = stt.Segment(6.0, t, "".join(w[2] for w in words).strip(), words)
    parts = stt._split_long(seq, stt.SC.style(seq, "story"), s)
    assert len(parts) >= 2
    for p in parts[1:]:
        first = p.words[0]
        assert p.start_s == pytest.approx(first[0])            # cięcie dokładnie na początku słowa
    assert parts[0].end_s == pytest.approx(parts[1].start_s)    # bez przerwy między częściami (krótka pauza)
    assert stt.Segment.from_json(s.to_json()).words[3][:2] == pytest.approx(words[3][:2])


# ---------------------------------------------------------------- silnik z atrapą faster_whisper

class _Word:
    def __init__(self, a, b, w, p=0.95):
        self.start, self.end, self.word, self.probability = a, b, w, p


class _Seg:
    def __init__(self, a, b, text, words, nsp=0.0, lp=-0.1, cr=1.2):
        self.start, self.end, self.text, self.words = a, b, text, words
        self.no_speech_prob, self.avg_logprob, self.compression_ratio = nsp, lp, cr


class _Model:
    made: list = []
    calls: list = []
    fail_on_cuda = False
    segments: list = []

    def __init__(self, path, device="auto", compute_type="default", local_files_only=False, **kw):
        _Model.made.append((Path(path).name, device, compute_type, kw))
        self.device = device

    def transcribe(self, audio, **kw):
        _Model.calls.append(kw)
        dev = self.device

        def gen():
            if dev == "cuda" and _Model.fail_on_cuda:
                raise RuntimeError("CUDA failed with error out of memory")
            yield from _Model.segments
        return gen(), types.SimpleNamespace(duration=len(audio) / 16000, language="pl")


@pytest.fixture
def fw(monkeypatch, fake):  # noqa: F811
    mod = types.ModuleType("faster_whisper")
    mod.WhisperModel = _Model
    monkeypatch.setitem(sys.modules, "faster_whisper", mod)
    monkeypatch.setattr(SM, "engine_importable", lambda: True)
    monkeypatch.setattr(SM, "cuda_ready", lambda base=None: False)
    _Model.made, _Model.calls, _Model.fail_on_cuda = [], [], False
    _Model.segments = [
        _Seg(0.7, 2.4, " Cześć, gramy dalej.", [_Word(0.7, 1.2, " Cześć,"), _Word(1.3, 1.8, " gramy"),
                                                _Word(1.9, 2.4, " dalej.")]),
        _Seg(3.0, 4.0, " Dzięki za oglądanie!", [_Word(3.0, 4.0, " Dzięki za oglądanie!", 0.5)], lp=-0.6),
        _Seg(5.7, 7.2, " Uwaga, pułapka.", [_Word(5.7, 6.4, " Uwaga,"), _Word(6.5, 7.2, " pułapka.")])]
    SM.download("small")
    SM.download("large-v3-turbo")
    W.configure("", "auto")
    yield _Model
    W.configure("", "auto")


def test_engine_available_and_model_choice(fw, monkeypatch):
    e = stt.engine()
    assert isinstance(e, W.WhisperEngine) and e.available() and e.reason == ""
    assert e.model_id() == "small"                              # bez karty NVIDIA – small
    monkeypatch.setattr(SM, "cuda_ready", lambda base=None: True)
    assert W.WhisperEngine().model_id() == "large-v3-turbo"     # z kartą – turbo
    assert W.WhisperEngine("small").model_id() == "small"       # wybrany zainstalowany
    SM.remove("small")
    SM.remove("large-v3-turbo")
    e = stt.engine()
    assert isinstance(e, stt.NoEngine) and e.reason == stt.NO_MODEL
    monkeypatch.setattr(SM, "engine_importable", lambda: False)
    assert stt.engine().reason == stt.NO_LIBRARY


def test_engine_transcribe_maps_segments_words_and_filters(fw, speech):
    audio = stt.load_audio(str(speech))
    prog, info = [], []
    out = W.WhisperEngine().transcribe(audio, language="pl", words=True, prompt="Elden Ring, Astarion",
                                       progress=lambda d, n: prog.append((d, n)), on_info=info.append)
    assert [s.text for s in out] == ["Cześć, gramy dalej.", "Uwaga, pułapka."]   # halucynacja odrzucona
    assert out[0].words[1] == (1.3, 1.8, " gramy") and out[1].start_s == 5.7
    kw = fw.calls[0]
    assert kw["language"] == "pl" and kw["task"] == "transcribe" and kw["word_timestamps"] is True
    assert kw["initial_prompt"] == "Elden Ring, Astarion" and kw["vad_filter"] is False
    clips = kw["clip_timestamps"]                               # tylko fragmenty z mową (cisza pominięta)
    assert len(clips) == 4 and clips[0] == pytest.approx(0.6, abs=0.06) and clips[3] == pytest.approx(7.4, abs=0.06)
    assert fw.made[0][:3] == ("small", "cpu", "int8") and fw.made[0][3]["cpu_threads"] >= 1
    assert prog[-1][0] == prog[-1][1] and [d["status"] for d in info if "status" in d] == ["loading", "running"]
    # etap 33: fragmenty mowy dla bloczka „Zadania w tle” – numer fragmentu i tekst (halucynacja bez tekstu)
    blocks = [d for d in info if "blocks" in d]
    assert blocks[0] == {"block": 0, "blocks": 2} and {d["blocks"] for d in blocks} == {2}
    assert [d["block"] for d in blocks[1:]] == sorted(d["block"] for d in blocks[1:])
    assert [d["text"] for d in blocks[1:] if d["text"]] == ["Cześć, gramy dalej.", "Uwaga, pułapka."]
    silent = stt.Audio(np.zeros(16000 * 2, np.float32))
    assert W.WhisperEngine().transcribe(silent) == [] and len(fw.calls) == 1        # cisza – bez modelu
    eng = W.WhisperEngine()
    eng.transcribe(audio)
    info.clear()
    eng.transcribe(audio, on_info=info.append)                   # model już w pamięci – bez „wczytywania”
    assert [d["status"] for d in info if "status" in d] == ["running"]


def test_engine_cancel_translate_and_devices(fw, speech, monkeypatch):
    import threading
    audio = stt.load_audio(str(speech))
    ev = threading.Event()
    ev.set()
    with pytest.raises(SM.Cancelled):
        W.WhisperEngine().transcribe(audio, cancel=ev)
    with pytest.raises(W.TranslateNotSupported, match="nie tłumaczy"):
        W.WhisperEngine("large-v3-turbo").transcribe(audio, task="translate")
    W.WhisperEngine("small").transcribe(audio, task="translate")            # small tłumaczy
    assert fw.calls[-1]["task"] == "translate"
    # karta NVIDIA: float16; brak pamięci → ponownie na procesorze z ostrzeżeniem
    monkeypatch.setattr(SM, "cuda_ready", lambda base=None: True)
    monkeypatch.setattr(SM, "prepare_cuda", lambda base=None: True)
    assert W.resolve_device("auto") == ("cuda", "float16") and W.resolve_device("cpu") == ("cpu", "int8")
    fw.fail_on_cuda = True
    info = []
    e = W.WhisperEngine("large-v3-turbo")
    out = e.transcribe(audio, on_info=info.append)
    assert len(out) == 2 and e.used_device == "cpu"
    assert [m[1:3] for m in fw.made[-2:]] == [("cuda", "float16"), ("cpu", "int8")]
    assert any("procesorze" in d.get("warning", "") for d in info)


# ---------------------------------------------------------------- proces roboczy

def _job(path: Path, tmp: Path, **kw) -> dict:
    return dict({"root": str(SM.root()), "model": "", "device": "cpu", "language": "pl", "task": "transcribe",
                 "words": True, "prompt": "", "fake": True,
                 "items": [{"id": "k1", "path": str(path), "stream": 0, "start_s": 4.0, "end_s": 9.0}],
                 "out": str(tmp / "out.jsonl")}, **kw)


def test_worker_protocol_in_process(speech, tmp_path):
    ev = []
    rc = SW.run(_job(speech, tmp_path), ev.append)
    assert rc == 0 and ev[0] == {"progress": 0.0} and "done" in ev[-1]
    item = next(e for e in ev if "item" in e)
    segs = [stt.Segment.from_json(s) for s in item["segments"]]
    assert item["item"] == "k1"
    assert len(segs) == 1 and segs[0].text == "mowa 1"
    assert segs[0].start_s == pytest.approx(5.6, abs=0.06)      # czas pliku (offset 4 s dodany)
    assert segs[0].words[0][0] == pytest.approx(segs[0].start_s)
    prog = [e["progress"] for e in ev if "progress" in e]
    assert prog == sorted(prog) and prog[-1] == pytest.approx(1.0)
    ev = []
    assert SW.run(_job(speech, tmp_path, items=[dict(_job(speech, tmp_path)["items"][0], path="brak.wav")]),
                  ev.append) == 1
    assert "error" in ev[-1]


def _worker(job_path: Path) -> subprocess.Popen:
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8")
    return subprocess.Popen([sys.executable, "-m", "studio_hd", "--stt-worker", str(job_path)], cwd=str(ROOT),
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def test_worker_subprocess_lines_and_kill(speech, tmp_path):
    job = _job(speech, tmp_path)
    jp = tmp_path / "job.json"
    jp.write_text(json.dumps(job), encoding="utf-8")
    p = _worker(jp)
    assert p.wait(60) == 0, p.stderr.read().decode("utf-8", "replace")
    events, _pos = SW.read_lines(Path(job["out"]), 0)
    assert "done" in events[-1] and any(e.get("item") == "k1" for e in events)
    # zabicie procesu = anulowanie: bez „done”, program zostaje
    job2 = _job(speech, tmp_path, fake_delay=3.0, out=str(tmp_path / "out2.jsonl"),
                items=[dict(job["items"][0], start_s=0.0)])
    jp.write_text(json.dumps(job2), encoding="utf-8")
    p = _worker(jp)
    end = time.perf_counter() + 30
    while time.perf_counter() < end and not SW.read_lines(Path(job2["out"]), 0)[0]:
        time.sleep(0.05)
    p.kill()
    p.wait(10)
    events, _ = SW.read_lines(Path(job2["out"]), 0)
    assert events and not any("done" in e for e in events)


def test_stt_jobs_process_queue_and_cancel(qapp, speech, tmp_path):
    from studio_hd.ui.video.stt_jobs import SttJobs
    jobs = SttJobs()
    done = {}
    jobs.finished.connect(lambda k, r: done.__setitem__(k, r))
    k1 = jobs.add(_job(speech, tmp_path))
    k2 = jobs.add(_job(speech, tmp_path, fake_delay=5.0))         # w kolejce – po pierwszym
    assert jobs.running == k1 and jobs.queue[0][0] == k2
    end = time.perf_counter() + 60
    while time.perf_counter() < end and k1 not in done:
        qapp.processEvents()
        time.sleep(0.02)
    assert done[k1]["ok"] and [s.text for s in done[k1]["items"]["k1"]] == ["mowa 1"]
    assert done[k1]["done"]["device"] == "cpu"
    while time.perf_counter() < end and jobs._proc is None:
        qapp.processEvents()
        time.sleep(0.02)
    jobs.cancel()                                                  # zabija proces
    assert jobs.wait(30)
    assert done[k2]["cancelled"] and not done[k2]["ok"]


# ---------------------------------------------------------------- prawdziwy model (ręcznie / STUDIOHD_SLOW=1)

@pytest.mark.slow
def test_real_tiny_model():
    """``STUDIOHD_STT_MODELS`` = folder modeli z pobranym ``tiny``, ``STUDIOHD_STT_SAMPLE`` = WAV z mową."""
    root, sample = os.environ.get("STUDIOHD_STT_MODELS"), os.environ.get("STUDIOHD_STT_SAMPLE")
    if not root or not sample or not SM.is_installed("tiny", Path(root)):
        pytest.skip("brak modelu tiny / próbki mowy")
    pytest.importorskip("faster_whisper")
    out = W.WhisperEngine("tiny", "cpu", Path(root)).transcribe(stt.load_audio(sample), language="pl")
    assert out and any(s.text.strip() for s in out)
