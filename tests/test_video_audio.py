"""Tryb Wideo, etap 6: głośność (dB), wejście/wyjście, panorama, solo, ściszanie muzyki pod głosem, LUFS,
ogranicznik, odszumianie, odłączanie dźwięku, eksport głosu do MP3, poziomy i zgodność podglądu z eksportem."""
from __future__ import annotations

import math
import wave

import av
import numpy as np
import pytest

from studio_hd.video import audiofx as A
from studio_hd.video import edit
from studio_hd.video import export as E
from studio_hd.video import keyframes as KF
from studio_hd.video.compositor import AudioMixer
from studio_hd.video.media import probe
from studio_hd.video.timeline import TICKS_PER_SECOND, MediaPool, MediaRef, Sequence, Track, s_to_ticks
from tests.media_samples import make_video

R = 48000
S = s_to_ticks(1)


def _wav(path, data: np.ndarray):
    """WAV 48 kHz 16 bit z tablicy (n,) albo (n, 2)."""
    if data.ndim == 1:
        data = np.stack([data, data], 1)
    with wave.open(str(path), "wb") as wv:
        wv.setnchannels(2)
        wv.setsampwidth(2)
        wv.setframerate(R)
        wv.writeframes((np.clip(data, -1, 1) * 32767).round().astype("<i2").tobytes())
    return path


def _ref(path, uid):
    return MediaRef(uid, str(path), "sig-" + uid, probe(path))


def _seq_with(refs_tracks):
    """Sekwencja z klipami audio: [(ref, start_s, track_name, flags)]."""
    seq = Sequence.create(video_tracks=1, audio_tracks=0)
    pool = MediaPool()
    tracks = {}
    for ref, start, name, flags in refs_tracks:
        pool.refs[ref.uid] = ref
        t = tracks.get(name)
        if t is None:
            t = seq.add_track("audio", name)
            for k, v in flags.items():
                setattr(t, k, v)
            tracks[name] = t
        clips = seq.insert_media(ref, at=s_to_ticks(start))
        for c in clips:                                  # na wskazaną ścieżkę
            for tt in seq.tracks:
                if c in tt.clips and tt is not t:
                    tt.clips.remove(c)
                    t.clips.append(c)
    seq.tracks = [t for t in seq.tracks if t.clips or t.kind != "audio"]
    return seq, pool, tracks


@pytest.fixture
def dc(tmp_path):
    """3 s stałej wartości 0,5 – łatwo sprawdzić wzmocnienia próbka po próbce."""
    return _ref(_wav(tmp_path / "dc.wav", np.full(3 * R, 0.5)), "dc")


def _mix(seq, pool, a=0, n=3 * R, chunk=None, start_offset=0):
    m = AudioMixer(pool, R)
    try:
        if chunk is None:
            return m.mix(seq, a, n)
        out, pos = [], a
        while pos < a + n:
            k = min(chunk, a + n - pos)
            out.append(m.mix(seq, pos, k))
            pos += k
        return np.concatenate(out)
    finally:
        m.close()


# ---------------------------------------------------------------- dB, fade, pan

def test_db_conversion_and_minus_infinity():
    assert A.db_to_gain(0) == 1.0 and abs(A.db_to_gain(-6.0206) - 0.5) < 1e-4
    assert A.db_to_gain(-61) == 0.0 and A.gain_to_db(0.0) == float("-inf")
    assert A.ui_db(0.0) == A.SILENT_DB and A.from_ui_db(A.SILENT_DB) == 0.0
    assert abs(A.from_ui_db(6.0) - 1.9953) < 1e-3 and A.ui_db(2.0) == 6.0
    assert A.format_db(1.0) == "0,0 dB" and A.format_db(0.0) == "−∞ dB" and A.format_db(0.5).startswith("−6,0")


def test_fade_equal_power_through_mixer(dc):
    seq, pool, tr = _seq_with([(dc, 0, "A", {})])
    c = tr["A"].clips[0]
    edit.set_fades(c, s_to_ticks(1), s_to_ticks(0.5))
    out = _mix(seq, pool)[:, 0]
    assert out[0] == 0.0
    half = out[R // 2] / 0.5                              # połowa wejścia: −3 dB (równa moc)
    assert abs(20 * math.log10(half) + 3.01) < 0.05
    assert abs(out[int(1.5 * R)] - 0.5) < 1e-3            # po wejściu pełna głośność
    assert abs(out[int(2.75 * R)] / 0.5 - math.sqrt(0.5)) < 1e-3   # w połowie wyjścia
    assert abs(out[-1]) < 0.01
    edit.set_fades(c, s_to_ticks(5), None)                # razem nie dłuższe niż klip
    assert c.props["fade_in"] == c.duration - c.props["fade_out"]


def test_pan_equal_power():
    assert A.pan_gains(0) == (1.0, 1.0)
    l, r = A.pan_gains(1.0)
    assert abs(l) < 1e-9 and abs(r - math.sqrt(2)) < 1e-9
    for p in (-0.7, -0.2, 0.3, 0.9):
        l, r = A.pan_gains(p)
        assert abs(l * l + r * r - 2) < 1e-9


def test_volume_db_track_volume_solo_and_mute(dc, tmp_path):
    other = _ref(_wav(tmp_path / "o.wav", np.full(3 * R, 0.25)), "o")
    seq, pool, tr = _seq_with([(dc, 0, "A", {}), (other, 0, "B", {})])
    a, b = tr["A"], tr["B"]
    a.clips[0].props["volume"] = A.db_to_gain(-6.0206)
    assert abs(_mix(seq, pool, R, 10)[0, 0] - (0.25 + 0.25)) < 2e-3
    a.volume = 0.5                                        # głośność ścieżki mnoży klipy
    assert abs(_mix(seq, pool, R, 10)[0, 0] - (0.125 + 0.25)) < 2e-3
    b.solo = True                                         # solo: słychać tylko B
    assert abs(_mix(seq, pool, R, 10)[0, 0] - 0.25) < 2e-3
    b.muted = True                                        # wyciszenie ma pierwszeństwo przed solo
    assert abs(_mix(seq, pool, R, 10)[0, 0]) < 1e-6
    d = Track.from_dict(b.to_dict())
    assert (d.solo, d.muted, d.volume, d.music) == (True, True, 1.0, False)
    old = Track.from_dict({"uid": "x", "kind": "audio"})  # stare projekty: wartości domyślne
    assert (old.solo, old.music, old.volume) == (False, False, 1.0)


def test_pan_in_mixer(dc):
    seq, pool, tr = _seq_with([(dc, 0, "A", {})])
    tr["A"].clips[0].props["pan"] = 1.0
    out = _mix(seq, pool, R, 10)
    assert abs(out[0, 0]) < 1e-6 and abs(out[0, 1] - 0.5 * math.sqrt(2)) < 2e-3


def test_volume_envelope(dc):
    seq, pool, tr = _seq_with([(dc, 0, "A", {})])
    c = tr["A"].clips[0]
    KF.set_kf(c, "volume", 0, 1.0)
    KF.set_kf(c, "volume", s_to_ticks(2), 0.0)
    out = _mix(seq, pool)[:, 0]
    assert abs(out[R] - 0.25) < 3e-3 and abs(out[int(2.5 * R)]) < 1e-3


# ---------------------------------------------------------------- ściszanie muzyki pod głosem

@pytest.fixture
def duck_seq(tmp_path, dc):
    t = np.arange(4 * R) / R
    v = np.where((t >= 1.0) & (t < 2.0), 0.3 * np.sin(2 * np.pi * 300 * t), 0.0)
    voice = _ref(_wav(tmp_path / "voice.wav", v), "v")
    music = _ref(_wav(tmp_path / "music.wav", np.full(4 * R, 0.5)), "m")
    return _seq_with([(voice, 0, "Głos", {"voice": True}), (music, 0, "Muzyka", {"music": True})])


def test_ducking_music_under_voice(duck_seq):
    seq, pool, tr = duck_seq
    tr["Głos"].muted = False
    m = AudioMixer(pool, R)
    try:
        tr_v = tr["Głos"]
        tr_v.solo = False
        # sama muzyka: ścieżka głosu wyciszona w miksie, ale w odsłuchu muzyki sprawdzamy wzmocnienie przez solo
        tr["Muzyka"].solo = True
        out = m.mix(seq, 0, 4 * R)[:, 0]
    finally:
        m.close()
    assert abs(out[int(0.5 * R)] - 0.5) < 2e-3                       # przed głosem pełna głośność
    during = 20 * math.log10(out[int(1.5 * R)] / 0.5)
    assert abs(during - A.DUCK_DB) < 0.3                             # w trakcie głosu ok. −12 dB
    assert 0.5 * 10 ** (A.DUCK_DB / 20) < out[int(0.9 * R)] < 0.5    # 0,2 s przed głosem już cichnie
    assert abs(out[int(2.8 * R)] - 0.5) < 2e-3                       # po zwolnieniu (0,6 s) wraca
    assert out[int(2.3 * R)] < 0.49


def test_ducking_same_from_start_and_middle(duck_seq):
    seq, pool, _tr = duck_seq
    full = _mix(seq, pool, 0, 4 * R, chunk=960)
    mid = _mix(seq, pool, int(1.7 * R), int(1.5 * R), chunk=960)
    assert np.max(np.abs(full[int(1.7 * R):int(3.2 * R)] - mid)) < 1e-6


def test_preview_chunks_equal_export(duck_seq, tmp_path):
    seq, pool, tr = duck_seq
    c = tr["Muzyka"].clips[0]
    edit.set_fades(c, s_to_ticks(0.3), s_to_ticks(0.7))
    c.props["pan"] = -0.4
    KF.set_kf(c, "volume", 0, 1.0)
    KF.set_kf(c, "volume", s_to_ticks(3), 0.3)
    tr["Głos"].volume = 0.8
    one = _mix(seq, pool, 0, 4 * R)
    small = _mix(seq, pool, 0, 4 * R, chunk=960)                     # podgląd: 20 ms
    aac = _mix(seq, pool, 0, 4 * R, chunk=E.AAC_FRAME)               # eksport: ramki AAC
    assert np.max(np.abs(one - small)) < 1e-6 and np.max(np.abs(one - aac)) < 1e-6


# ---------------------------------------------------------------- LUFS i ogranicznik

def test_lufs_reference_values():
    t = np.arange(5 * R) / R
    s = np.sin(2 * np.pi * 1000 * t)
    assert abs(A.loudness(np.stack([s, np.zeros_like(s)], 1)) + 3.01) < 0.05    # 1 kHz 0 dBFS w jednym kanale
    assert abs(A.loudness(np.stack([s, s], 1)) - 0.0) < 0.05                    # w obu kanałach: +3 dB
    assert abs(A.loudness(np.stack([s, s], 1) * 0.5) - (-6.02)) < 0.05
    short = A.loudness(np.concatenate([np.stack([s, s], 1), np.zeros((2 * R, 2))]))
    long_ = A.loudness(np.concatenate([np.stack([s, s], 1), np.zeros((20 * R, 2))]))
    assert abs(short - long_) < 1e-9 and abs(short) < 0.2                      # bramka −70 LUFS: cisza się nie liczy
    rng = np.random.default_rng(7)                                              # szum różowy −20 dBFS RMS
    w = rng.standard_normal(10 * R)
    f = np.fft.rfft(w)
    k = np.arange(len(f), dtype=float)
    k[0] = 1
    p = np.fft.irfft(f / np.sqrt(k), len(w))
    p *= 0.1 / np.sqrt(np.mean(p ** 2))
    pink = A.loudness(np.stack([p, p], 1))
    assert -20.0 < pink < -17.5
    m = A.LoudnessMeter()                                                       # porcjami = naraz
    x = np.stack([p, p], 1)
    for i in range(0, len(x), 777):
        m.add(x[i:i + 777])
    assert abs(m.integrated() - pink) < 1e-6


def test_normalize_to_minus14_with_true_peak_limit():
    t = np.arange(6 * R) / R
    x = 0.05 * np.sin(2 * np.pi * 440 * t) * (1 + 0.9 * np.sin(2 * np.pi * 1.5 * t))
    x[int(3 * R):int(3 * R) + 200] += 0.4                                       # krótki trzask – do ogranicznika
    x = np.stack([x, x], 1)
    before = A.loudness(x)
    gain = A.norm_gain_db(before)

    def mix(s, n):
        out = np.zeros((n, 2))
        lo, hi = max(s, 0), min(s + n, len(x))
        if hi > lo:
            out[lo - s:hi - s] = x[lo:hi]
        return out
    src = A.NormalizedSource(mix, 0, gain)
    y = np.concatenate([src.read(E.AAC_FRAME) for _ in range(len(x) // E.AAC_FRAME + 4)])[:len(x)]
    assert abs(A.loudness(y) - A.TARGET_LUFS) < 0.5
    assert A.dbtp(y) <= A.LIMIT_DBTP + 0.05
    assert A.dbtp(x * 10 ** (gain / 20)) > 0                                     # bez ogranicznika byłby przester


# ---------------------------------------------------------------- odszumianie

def test_denoise_snr_and_sine_kept():
    rng = np.random.default_rng(3)
    noise = rng.standard_normal((3 * R, 2)) * 0.02
    sig = np.zeros((3 * R, 2))
    sig[R:] = 0.3 * np.sin(2 * np.pi * 440 * np.arange(2 * R) / R)[:, None]
    out = A.denoise_array(sig + noise)
    seg = slice(R + 2000, 3 * R - 2000)

    def snr(o):
        return 10 * np.log10(np.mean(sig[seg] ** 2) / np.mean((o[seg] - sig[seg]) ** 2))
    assert snr(out) - snr(sig + noise) > 10
    kept = 10 * np.log10(np.sum(out[seg] * sig[seg]) / np.sum(sig[seg] ** 2))
    assert abs(kept) < 0.5


def test_denoise_cache_and_strength_in_mixer(tmp_path):
    rng = np.random.default_rng(5)
    x = rng.standard_normal(3 * R) * 0.02
    x[R:] += 0.3 * np.sin(2 * np.pi * 440 * np.arange(2 * R) / R)
    ref = _ref(_wav(tmp_path / "mic.wav", x), "mic")
    ref.signature = "mic-test-sig"
    seq, pool, tr = _seq_with([(ref, 0, "Mikrofon", {"voice": True})])
    c = tr["Mikrofon"].clips[0]
    c.props["denoise"] = 1.0
    assert [r.uid for r, _t in A.denoise_jobs(seq, pool)] == ["mic"]
    raw = _mix(seq, pool, 0, R // 2)                    # plik jeszcze nie gotowy: oryginał
    steps = []
    path = A.build_denoised(ref, 0, lambda d, n: steps.append(d))
    assert path.exists() and steps and steps[-1] == 3 * R and not A.denoise_jobs(seq, pool)
    full = _mix(seq, pool, 0, R // 2)
    assert np.sqrt(np.mean(full ** 2)) < 0.3 * np.sqrt(np.mean(raw ** 2))   # szum ściszony (≥ 10 dB)
    c.props["denoise"] = 0.5
    half = _mix(seq, pool, 0, R // 2)
    assert np.max(np.abs(half - (raw + 0.5 * (full - raw)))) < 2e-3


# ---------------------------------------------------------------- odłączanie, poziomy, podział

def test_unlink_and_link_with_undo(qapp, tmp_path):
    from studio_hd.video.document import SequenceDocument
    clip = make_video(tmp_path / "g.mp4", seconds=1, fps=30)
    ref = MediaRef("m1", str(clip), "s", probe(clip))
    seq = Sequence.create(fps=30)
    vid, a1, a2 = seq.insert_media(ref)
    doc = SequenceDocument(seq, MediaPool([ref]))
    doc.edit("Odłącz", lambda: edit.unlink(seq, [vid.uid]))
    assert not vid.link and not a1.link and not a2.link
    assert edit.with_linked(seq, [vid.uid]) == {vid.uid}
    doc.undo_stack.undo()
    v2 = edit.find_clip(seq, vid.uid)[1]
    assert v2.link and edit.with_linked(seq, [vid.uid]) == {vid.uid, a1.uid, a2.uid}
    doc.undo_stack.redo()
    key = doc.edit("Połącz", lambda: edit.link(seq, [vid.uid, a1.uid]))
    assert key and edit.with_linked(seq, [a1.uid]) == {vid.uid, a1.uid}
    assert edit.link(seq, [vid.uid]) == ""


def test_levels_and_split_fades(dc):
    seq, pool, tr = _seq_with([(dc, 0, "A", {})])
    m = AudioMixer(pool, R)
    try:
        m.mix(seq, R, 960)
        peak, rms = m.levels[tr["A"].uid]
        assert abs(peak - 0.5) < 2e-3 and abs(rms - 0.5) < 2e-3 and "master" in m.levels
    finally:
        m.close()
    c = tr["A"].clips[0]
    edit.set_fades(c, s_to_ticks(0.5), s_to_ticks(0.5))
    right = edit.split(seq, s_to_ticks(1))
    r = edit.find_clip(seq, right[0])[1]
    assert "fade_out" not in c.props and c.props["fade_in"] and "fade_in" not in r.props and r.props["fade_out"]


# ---------------------------------------------------------------- eksport

@pytest.fixture(autouse=True)
def _x264_only(monkeypatch):
    monkeypatch.setattr(E, "_available", ["libx264"])


def _decode_audio(path):
    with av.open(str(path)) as c:
        st = c.streams.audio[0]
        res = av.AudioResampler(format="flt", layout="stereo", rate=R)
        chunks = []
        for fr in c.decode(st):
            for o in res.resample(fr):
                chunks.append(o.to_ndarray().reshape(-1, 2))
    return np.concatenate(chunks)


def test_voice_export_mp3(tmp_path, duck_seq):
    seq, pool, tr = duck_seq
    out = tmp_path / "glos.mp3"
    E.export_audio(seq, pool, str(out), {tr["Głos"].uid})
    assert out.exists() and not list(tmp_path.glob("*.part*"))
    with av.open(str(out)) as c:
        assert c.streams.audio[0].codec_context.name in ("mp3", "mp3float")
        dur = float(c.duration / av.time_base)
    assert abs(dur - 4.0) < 0.1
    data = _decode_audio(out)
    t = int(1.5 * R)
    assert np.max(np.abs(data[t:t + 4800])) > 0.2 and np.max(np.abs(data[int(0.3 * R):int(0.6 * R)])) < 0.02


def test_export_normalized_mp4(tmp_path):
    clip = make_video(tmp_path / "g.mp4", seconds=3, fps=30, audio=[("Gra", 440.0, 0.05)])
    ref = MediaRef("m1", str(clip), "s", probe(clip))
    seq = Sequence.create(fps=30, width=320, height=180)
    seq.insert_media(ref)
    out = tmp_path / "n.mp4"
    stages = []
    res = E.export_sequence(E.ExportJob(seq, MediaPool([ref]), str(out), normalize=True),
                            stage=lambda t, f: stages.append(t))
    assert res.lufs_in is not None and res.lufs_in < -25 and res.gain_db > 10
    assert "Pomiar głośności…" in stages
    lufs = A.loudness(_decode_audio(out))
    assert abs(lufs - A.TARGET_LUFS) < 0.5


# ---------------------------------------------------------------- interfejs

def _ui(tmp_path, clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip)
    ws.insert_asset(aid, at=0)
    tl = ws.timeline
    tl.resize(1300, 500)
    tl.snapping = False
    tl.set_pps(200.0)
    tl.set_scroll_x(0)
    tl.grab()
    return w, ws, tl


def test_ui_header_solo_music_and_track_volume(qapp, tmp_path):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    clip = make_video(tmp_path / "g.mp4", seconds=2, fps=30)
    w, ws, tl = _ui(tmp_path, clip)
    a1, a2 = ws.seq.tracks_of("audio")[:2]

    def click(uid, attr):
        r = next(r for r, u, at, _t in tl._header_hits if u == uid and at == attr)
        QTest.mouseClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center().toPoint())
        tl.grab()
    click(a1.uid, "solo")
    assert ws.doc.track(a1.uid).solo
    click(a2.uid, "voice")
    click(a2.uid, "music")                       # muzyka wyłącza głos
    t2 = ws.doc.track(a2.uid)
    assert t2.music and not t2.voice
    r = next(r for r, u in tl._vol_hits if u == a1.uid)
    p0 = QPoint(int(r.left() + r.width() * 0.5), int(r.center().y()))
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
    QTest.mouseMove(tl, p0 + QPoint(5, 0))
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0 + QPoint(5, 0))
    vol = ws.doc.track(a1.uid).volume
    assert 0 < vol < 0.2                         # połowa suwaka ≈ −24 dB
    QTest.mouseDClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
    assert ws.doc.track(a1.uid).volume == 1.0
    ws.doc.undo_stack.undo()
    assert ws.doc.track(a1.uid).volume == vol
    assert tl.set_levels({a1.uid: (0.5, 0.2)}) and tl.levels[a1.uid][0] == 0.5
    tl.grab()
    for _ in range(60):
        alive = tl.set_levels(None)              # bez danych wskaźniki opadają do zera
    assert not alive
    ws.close()


def test_ui_fade_handle_volume_line_and_envelope(qapp, tmp_path):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest
    clip = make_video(tmp_path / "g.mp4", seconds=3, fps=30)
    w, ws, tl = _ui(tmp_path, clip)
    track = ws.seq.tracks_of("audio")[0]
    c = track.clips[0]
    row = next(r for r in tl.rows() if r.track.uid == track.uid)
    r, body = tl._audio_geom(row, c)
    a, _b = tl._fade_points(c, r)
    assert tl.audio_hit(a)[0] == "fade_in"
    p = a.toPoint()
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseMove(tl, p + QPoint(60, 0))
    QTest.mouseMove(tl, QPoint(int(tl.t_to_x(s_to_ticks(0.5))), p.y()))
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(int(tl.t_to_x(s_to_ticks(0.5))), p.y()))
    c = ws.doc.track(track.uid).clips[0]
    assert abs(c.props["fade_in"] / TICKS_PER_SECOND - 0.5) < 0.04
    assert ws.doc.undo_stack.undoText() == "Wejście dźwięku"
    # linia głośności: przeciągnięcie w dół
    tl.grab()
    r, body = tl._audio_geom(row, c)
    x = int(tl.t_to_x(s_to_ticks(1.5)))
    y = int(tl._line_y(body, 1.0))
    assert tl.audio_hit(QPointF(x, y))[0] == "vol"
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, y))
    QTest.mouseMove(tl, QPoint(x, y + 4))
    QTest.mouseMove(tl, QPoint(x, y + 10))
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, y + 10))
    c = ws.doc.track(track.uid).clips[0]
    assert 0 < c.props["volume"] < 1.0
    # Ctrl+klik: punkt obwiedni, Delete go usuwa
    tl.grab()
    y = int(tl._line_y(body, c.props["volume"]))
    QTest.mouseClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, QPoint(x, y))
    c = ws.doc.track(track.uid).clips[0]
    assert len(KF.kf_list(c, "volume")) == 1 and tl.kf_sel is not None
    ws.actions_by_id["delete"].trigger()
    assert not KF.has_kf(ws.doc.track(track.uid).clips[0], "volume")
    ws.close()


def test_ui_inspector_audio_group(qapp, tmp_path):
    from tests.test_ui import _all_buttons_without_tip
    clip = make_video(tmp_path / "g.mp4", seconds=2, fps=30, audio=[("Gra", 440.0, 0.05)])
    w, ws, tl = _ui(tmp_path, clip)
    ins = ws.inspector
    v = ws.seq.tracks_of("video")[0].clips[0]
    ac = ws.seq.tracks_of("audio")[0].clips[0]
    tl.select([v.uid])                           # klip wideo z dźwiękiem: zakładki obrazu i Dźwięk
    assert ins.tab_keys() == ["video", "fx", "audio", "color", "anim", "speed"]
    tl.anchor = ac.uid                           # kliknięty dźwięk pary: dalej obie (Dźwięk edytuje dźwięk)
    tl.select([v.uid, ac.uid])
    assert "video" in ins.tab_keys() and ins.uid == v.uid and ins.audio_uids == [ac.uid]
    tl.anchor = None
    tl.select([ac.uid])                          # sam dźwięk
    ws.show_properties("audio")
    au = ins.p_audio
    assert au.applies_to(ins.context()) and ins.current_tab() == "audio"
    au.volume.spin.setValue(-6.0)
    c = edit.find_clip(ws.seq, ac.uid)[1]
    assert abs(c.props["volume"] - A.db_to_gain(-6.0)) < 1e-4
    au.volume.spin.setValue(A.SILENT_DB)
    assert edit.find_clip(ws.seq, ac.uid)[1].props["volume"] == 0.0 and au.volume.spin.text() == "−∞ dB"
    au.volume.slider.setValue(au.volume.slider.maximum() // 2)          # suwak w skali linii głośności
    assert 0 < edit.find_clip(ws.seq, ac.uid)[1].props["volume"] < 1
    au.fade_in.spin.setValue(0.5)
    au.pan.set_value(50)
    au.pan.spin.setValue(40)
    c = edit.find_clip(ws.seq, ac.uid)[1]
    assert abs(c.props["fade_in"] / TICKS_PER_SECOND - 0.5) < 1e-3 and c.props["pan"] == 0.4
    au.pan.dial.setValue(-30)                    # pokrętło panoramy
    assert edit.find_clip(ws.seq, ac.uid)[1].props["pan"] == -0.3
    au.pan.dial.reset.emit()                     # dwuklik = środek
    assert "pan" not in edit.find_clip(ws.seq, ac.uid)[1].props
    au.denoise.spin.setValue(80)                 # suwak włącza odszumianie
    assert au.dn_on.isChecked()
    assert ws.denoise.wait(60) and edit.find_clip(ws.seq, ac.uid)[1].props["denoise"] == 0.8
    ref = ws.doc.pool.get(ac.media)
    assert A.denoise_path(ref.signature, ac.audio_track).exists()
    au.dn_on.setChecked(False)
    assert "denoise" not in edit.find_clip(ws.seq, ac.uid)[1].props
    au.norm.setChecked(True)                     # normalizacja (sinus 0,05 → korekta w górę)
    g = edit.find_clip(ws.seq, ac.uid)[1].props["gain_norm"]
    assert g > 10 and au.norm.isChecked() and au.norm_label.text()
    au.norm.setChecked(False)
    assert "gain_norm" not in edit.find_clip(ws.seq, ac.uid)[1].props
    au.music.setChecked(True)                    # ściszanie pod głosem – cała ścieżka
    assert edit.find_clip(ws.seq, ac.uid)[0].music
    au.voice.setChecked(True)
    t = edit.find_clip(ws.seq, ac.uid)[0]
    assert t.voice and not t.music
    ws.actions_by_id["mute_clip"].trigger()
    assert edit.find_clip(ws.seq, ac.uid)[1].props.get("muted")
    au.b_unlink.click()
    assert not edit.find_clip(ws.seq, ac.uid)[1].link and not edit.find_clip(ws.seq, v.uid)[1].link
    tl.select([v.uid, ac.uid])
    ws.actions_by_id["link"].trigger()
    assert edit.find_clip(ws.seq, ac.uid)[1].link == edit.find_clip(ws.seq, v.uid)[1].link != ""
    assert not _all_buttons_without_tip(ins)
    ws.close()


def test_ui_music_from_library_voice_mp3_and_export_dialog(qapp, tmp_path):
    from tests.test_ui import _all_buttons_without_tip
    from studio_hd.ui.video.export_dialog import VideoExportDialog
    clip = make_video(tmp_path / "g.mp4", seconds=2, fps=30, audio=[("Mikrofon", 300.0, 0.3)])
    w, ws, tl = _ui(tmp_path, clip)
    mus = _wav(tmp_path / "piosenka.wav", np.full(2 * R, 0.3))
    aid = w.lib.import_file(str(mus), kind="music").aid
    clips = ws.insert_asset(aid, at=0)
    music_track = edit.find_clip(ws.seq, clips[0].uid)[0]
    assert music_track.music and not music_track.voice
    voice = ws.seq.tracks_of("audio")[0]
    ws.doc.edit("głos", lambda: setattr(ws.doc.track(voice.uid), "voice", True))
    out = ws.export_voice_to(str(tmp_path / "glos.mp3"))
    assert out and out.endswith(".mp3")
    with av.open(out) as c:
        assert abs(float(c.duration / av.time_base) - 2.0) < 0.1
    dlg = VideoExportDialog(ws.seq, ws.project.media, "T", ws.settings, ws)
    assert dlg.normalize.isChecked() and dlg.job().normalize
    assert not _all_buttons_without_tip(dlg)
    dlg.normalize.setChecked(False)
    assert not dlg.job().normalize
    dlg.deleteLater()
    ws.close()
