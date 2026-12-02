"""Nowości, etap 28: nagrywanie głosu – zapis WAV, rejestrator (sztuczne źródło), wyrównanie do osi, wstawianie."""
from __future__ import annotations

import time

import numpy as np
import pytest

from studio_hd.video import edit
from studio_hd.video import recorder as R
from studio_hd.video.decoder import AudioReader
from studio_hd.video.media import AudioTrack, MediaInfo, probe
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, TICKS_PER_SECOND, frame_ticks, s_to_ticks, \
    snap_to_frame

S = TICKS_PER_SECOND


def _wait(cond, ms=5000):
    from PySide6.QtWidgets import QApplication
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def _sine(n, freq=440.0, amp=0.5, start=0):
    i = np.arange(start, start + n)
    return (amp * np.sin(2 * np.pi * freq * i / 48000)).astype(np.float32)


# ---------------------------------------------------------------- WavWriter

@pytest.mark.parametrize("bits", [16, 24])
def test_wav_writer_roundtrip(tmp_path, bits):
    path = tmp_path / "Głos 001.wav"
    w = R.WavWriter(path, 48000, 1, bits)
    x = _sine(48000 * 2)
    for a in range(0, len(x), 777):                       # porcje różnej wielkości
        w.write(x[a:a + 777])
    assert w.part.exists() and not path.exists()          # w trakcie – tylko .part.wav
    assert w.close() == path and path.exists() and not w.part.exists()
    got, rate = R.read_wav(path)
    assert rate == 48000 and got.shape == (len(x), 1)
    lsb = 1 / 32767 if bits == 16 else 1 / 8388607
    assert np.max(np.abs(got[:, 0] - x)) <= lsb * 1.01
    info = probe(path)                                     # PyAV czyta plik jak każdy inny
    assert abs(info.duration - 2.0) < 0.01 and info.audio and not info.has_video
    rd = AudioReader(path, 0, 48000)
    try:
        st = rd.read(0, 48000)
    finally:
        rd.close()
    assert np.max(np.abs(st[:, 0] - x[:48000] * R.MONO_TO_STEREO)) < 2e-3   # mono → stereo L = R (−3 dB)
    assert np.array_equal(st[:, 0], st[:, 1])


def test_wav_writer_abort_and_names(tmp_path):
    w = R.WavWriter(tmp_path / "a.wav")
    w.write(np.zeros(100, np.float32))
    w.abort()
    assert list(tmp_path.iterdir()) == []
    assert R.next_take_path(tmp_path).name == "Głos 001.wav"
    (tmp_path / "Głos 001.wav").write_bytes(b"x")
    (tmp_path / "Głos 002.part.wav").write_bytes(b"x")
    assert R.next_take_path(tmp_path).name == "Głos 003.wav"


# ---------------------------------------------------------------- wyrównanie

def test_align_start():
    # zegar: w chwili 100,0 s perf grała próbka 12 s; pierwsza porcja z mikrofonu w 100,5 s perf
    assert R.align_start(12 * 48000, 100.0, 100.5) == int(12.5 * S)
    assert R.align_start(12 * 48000, 100.0, 100.5, latency_ms=40) == int(12.46 * S)
    assert R.align_start(12 * 48000, 100.0, 100.5, latency_ms=-40) == int(12.54 * S)
    assert R.align_start(0, 50.0, 50.0) == 0
    assert R.align_start(0, 50.0, 50.0, latency_ms=100) == -int(0.1 * S)     # przed 0 – wstawianie przycina
    assert R.align_start(48000, 10.0, 11.0, speed=2.0) == 3 * S


# ---------------------------------------------------------------- Capture (bez Qt)

def test_capture_aligns_to_player_clock(tmp_path):
    # sztuczny zegar odtwarzacza: 1× od chwili perf 1000 s = 10 s osi
    clock = lambda perf: int((10.0 + (perf - 1000.0)) * S)
    cap = R.Capture(str(tmp_path / "g.wav"), clock=clock, latency_ms=20)
    t = 1002.5 + 960 / 48000                          # pierwsza porcja kończy się 20 ms po 1002,5 s
    for i in range(100):
        cap.feed(_sine(960, start=i * 960), t + i * 0.02)
    take = cap.finish()
    assert take is not None and take.samples == 96000 and take.duration == 2 * S
    assert abs(take.start - int(12.48 * S)) < S // 1000           # 12,5 s − 20 ms korekty
    assert take.peak == pytest.approx(0.5, abs=1e-3)
    assert -10 < take.lufs < 0


def test_capture_waits_for_playback_and_io_range(tmp_path):
    state = {"on": False}
    clock = lambda perf: int(perf * S) if state["on"] else None
    cap = R.Capture(str(tmp_path / "g.wav"), clock=clock, start_at=2 * S, stop_at=3 * S)
    cap.feed(_sine(4800), 0.1)                         # odtwarzanie nie ruszyło – odrzucone
    assert cap.samples == 0 and cap.start is None
    state["on"] = True
    ends = [0.15 + k * 0.1 for k in range(40)]         # porcje 0,1 s: …, [1,95; 2,05], …
    for t in ends:
        if t < 2.0:
            cap.feed(_sine(4800), t)                   # pre-roll przed punktem In
            assert cap.start is None and cap.samples == 0
            continue
        cap.feed(_sine(4800), t)
        if cap.reached:
            break
    take = cap.finish()
    assert take.start == 2 * S                         # zapis od punktu In (pre-roll nie trafia do pliku)
    assert take.samples == 48000 and take.auto_stopped # dokładnie do Out
    got, _r = R.read_wav(take.path)
    assert len(got) == 48000


def test_capture_short_take_deleted_and_silence(tmp_path):
    cap = R.Capture(str(tmp_path / "k.wav"), clock=lambda p: 0)
    cap.feed(_sine(4800), 1.0)                         # 0,1 s
    assert cap.finish() is None and list(tmp_path.iterdir()) == []
    cap = R.Capture(None)                              # test mikrofonu – bez pliku
    for i in range(int(R.SILENT_S * 10) + 1):
        cap.feed(np.zeros(4800, np.float32), i * 0.1)
    assert cap.silent() and cap.finish() is None
    cap = R.Capture(None)
    cap.feed(np.zeros(4800, np.float32), 0.0)
    cap.feed(_sine(10, amp=0.001), 0.1)
    for i in range(30):
        cap.feed(np.zeros(4800, np.float32), i * 0.1)
    assert not cap.silent()


def test_capture_lufs_matches_measure_clip(tmp_path):
    from studio_hd.video import audiofx as AFX
    from studio_hd.video.timeline import Clip
    cap = R.Capture(str(tmp_path / "l.wav"), clock=lambda p: 0)
    x = _sine(48000 * 3, freq=300, amp=0.2)
    for a in range(0, len(x), 960):
        cap.feed(x[a:a + 960], 1.0)
    take = cap.finish()
    info = probe(take.path)
    ref = MediaRef("r", take.path, "s", info)
    c = Clip("c", "r", 0, 0, s_to_ticks(info.duration), "audio:0")
    assert take.lufs == pytest.approx(AFX.measure_clip(c, ref), abs=0.3)


# ---------------------------------------------------------------- Recorder (wątek + sztuczne źródło)

def test_recorder_thread_with_fake_source(qapp, tmp_path):
    srcs = []

    def factory(dev, rate):
        s = R.FakeSource(440.0, sizes=(480, 960, 300))
        srcs.append(s)
        return s
    rec = R.Recorder(factory=factory)
    levels = []
    rec.level.connect(lambda pk, rms: levels.append(pk))
    try:
        rec.start(tmp_path / "a.wav", clock=lambda p: int(p * S))
        assert _wait(lambda: rec.capture is not None and rec.capture.samples >= 48000 * 0.6)
        take = rec.stop()
        assert take is not None and take.samples >= 48000 * 0.6 and srcs[0].closed
        got, _r = R.read_wav(take.path)
        assert len(got) == take.samples
        assert levels and max(levels) == pytest.approx(0.5, abs=0.01)
        rec.start(tmp_path / "b.wav", clock=lambda p: int(p * S))       # anulowanie usuwa plik
        assert _wait(lambda: rec.capture is not None and rec.capture.samples > 0)
        rec.cancel()
        assert not (tmp_path / "b.wav").exists() and not (tmp_path / "b.part.wav").exists()
        rec.start(tmp_path / "c.wav", clock=lambda p: int(p * S))       # za krótkie – nic
        time.sleep(0.05)
        assert rec.stop() is None and not (tmp_path / "c.wav").exists()
    finally:
        rec.close()


def test_recorder_silence_warning_and_open_error(qapp, tmp_path):
    rec = R.Recorder(factory=lambda d, r: R.FakeSource(0.0, sizes=(9600,), realtime=False, limit=12))
    fails = []
    rec.failed.connect(fails.append)
    try:
        rec.start(None)
        assert _wait(lambda: "silent" in fails)
        rec.cancel()
    finally:
        rec.close()

    def bad(d, r):
        raise OSError("brak")
    rec = R.Recorder(factory=bad)
    rec.failed.connect(fails.append)
    try:
        rec.start(tmp_path / "x.wav")
        assert _wait(lambda: any(f.startswith("open:") for f in fails))
        assert not rec.active and list(tmp_path.iterdir()) == []
    finally:
        rec.close()


# ---------------------------------------------------------------- ścieżka głosu i klip

def _ref(path="C:/nie-ma/g.wav", seconds=4.0, uid="g"):
    info = MediaInfo(path=path, size=1, duration=seconds, has_video=False,
                     audio=[AudioTrack(0, 0, "pcm_s16le", 1, 48000)])
    return MediaRef(uid, path, "sig-" + uid, info)


def test_voice_track_modes():
    seq = Sequence.create(fps=60)
    t = edit.voice_track(seq, 0, 4 * S)
    assert t.voice and t.name == "Głos" and len(seq.audio_stack()) == 1      # pusta „Audio 1” przejęta
    c1 = edit.place_take(seq, _ref(), 0, t)
    t2 = edit.voice_track(seq, S, 3 * S)                                    # dubel – nowa ścieżka pod spodem
    assert t2 is not t and t2.voice and t2.name == "Głos 2"
    assert seq.audio_stack().index(t2) == seq.audio_stack().index(t) + 1
    assert edit.voice_track(seq, 10 * S, 12 * S) is t                       # wolne miejsce na pierwszej
    t3 = edit.voice_track(seq, S, 3 * S, "replace")                         # nadpisanie: stary klip podzielony
    assert t3 is t
    parts = sorted(t.clips, key=lambda c: c.start)
    assert [(c.start, c.end) for c in parts] == [(0, S), (3 * S, 4 * S)] and parts[0] is c1
    seq2 = Sequence.create(fps=60)
    seq2.tracks_of("audio")[0].clips.append(edit.Clip("x", "m", 0, 0, S, "audio:0"))
    t4 = edit.voice_track(seq2, 0, S)
    assert t4.name == "Głos" and len(seq2.audio_stack()) == 2              # zajęta – nowa na dole


def test_place_take_frame_alignment():
    seq = Sequence.create(fps=60)
    t = edit.voice_track(seq, 0, S)
    fr = int(round(frame_ticks(seq.fps)))
    start = int(12.5 * S) + 3 * S // 1000                                   # 12,503 s – między klatkami
    c = edit.place_take(seq, _ref(), start, t)
    assert c.start == snap_to_frame(c.start, seq.fps) and start <= c.start < start + fr
    assert c.start - c.src_in == start                                      # głos dokładnie w miejscu mowy
    assert c.link == "" and c.stream == "audio:0"
    c0 = edit.place_take(seq, _ref(uid="h"), -int(0.1 * S), edit.voice_track(seq, 0, S))   # przed 0 – obcięty
    assert c0.start == 0 and c0.src_in == int(0.1 * S)


def test_identical_takes_are_distinct_files(tmp_path):
    """Dwa identyczne nagrania (np. dwie ciche próby tej samej długości) – różne sygnatury (blok LIST/INFO),
    więc ``MediaPool.add`` nie scala ich w jeden plik."""
    from studio_hd.video.media import file_signature, probe
    from studio_hd.video.timeline import MediaPool
    paths = []
    for bits in (16, 24):
        for _ in range(2):
            w = R.WavWriter(R.next_take_path(tmp_path), bits=bits)
            w.write(np.zeros(4801, np.float32))
            paths.append(w.close())
    assert len({file_signature(p) for p in paths}) == 4
    pool = MediaPool([])
    assert len({pool.add(p).uid for p in paths}) == 4
    info = probe(str(paths[-1]))
    assert abs(info.duration - 4801 / 48000) < 1e-3
    assert R.read_wav(paths[-1])[0].shape == (4801, 1)
