"""Tryb Wideo, etap 3: eksport MP4 (koder, zakres, limit, anulowanie), głos do WAV, klatka do PNG/miniatury."""
from __future__ import annotations

import threading
import wave

import av
import numpy as np
import pytest
from PySide6.QtCore import Qt

from studio_hd.video import export as E
from studio_hd.video.media import probe
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks
from tests.media_samples import make_video
from tests.test_ui import _all_buttons_without_tip, _window

S = s_to_ticks(1)


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    """3 s: czerwona, niebieska, zielona sekunda; audio „Gra” 440 Hz (0,5) i „Mikrofon” 880 Hz (0,05)."""
    return make_video(tmp_path_factory.mktemp("exp") / "gra.mp4", seconds=3, fps=30)


@pytest.fixture(autouse=True)
def _x264_only(monkeypatch):
    """Testy kodują programowym x264 – działa wszędzie, niezależnie od karty graficznej."""
    monkeypatch.setattr(E, "_available", ["libx264"])


def _seq(clip, w=320, h=180, fps=30):
    info = probe(clip)
    ref = MediaRef("m1", str(clip), "s", info)
    seq = Sequence.create(fps=fps, width=w, height=h)
    seq.insert_media(ref)
    return seq, MediaPool([ref])


def _frames(path):
    with av.open(str(path)) as c:
        vs = c.streams.video[0]
        frames = [f.to_ndarray(format="rgb24") for f in c.decode(vs)]
        tags = (vs.codec_context.colorspace, vs.codec_context.color_primaries)
        has_audio = bool(c.streams.audio)
        dur = float(c.duration / av.time_base) if c.duration else 0.0
    return frames, tags, has_audio, dur


def _color(rgb) -> str:
    r, g, b = rgb[rgb.shape[0] // 2, rgb.shape[1] // 2][:3].astype(int)
    return "rgb"[int(np.argmax([r, g, b]))]


def _check_output(res, out, size, tmp_path):
    assert res.encoder == "libx264" and res.frames == 90 and abs(res.duration - 3.0) < 1e-6
    assert out.exists() and not list(tmp_path.glob("*.part*")) and res.size == out.stat().st_size
    frames, tags, has_audio, dur = _frames(out)
    assert len(frames) == 90 and frames[0].shape[:2] == (size[1], size[0])
    assert [_color(frames[i]) for i in (10, 45, 80)] == ["r", "b", "g"]
    assert tags == (1, 1)                                  # BT.709 w nagłówku
    assert has_audio and 2.9 < dur < 3.2


def test_export_mp4_composited_then_direct(clip3, tmp_path):
    # 1) próbka MPEG-4 bez znacznika BT.709 (traktowana jak BT.601) → składanie z konwersją kolorów
    seq, pool = _seq(clip3, 640, 360)
    out = tmp_path / "film.mp4"
    calls = []
    res = E.export_sequence(E.ExportJob(seq, pool, str(out)), progress=lambda *a: calls.append(a))
    assert res.stats["direct"] == 0
    _check_output(res, out, (640, 360), tmp_path)
    assert calls and calls[-1][0] == calls[-1][1] == 90
    # 2) nasz plik H.264 BT.709 w sekwencji tego samego rozmiaru → szybka ścieżka bez składania
    seq2, pool2 = _seq(out, 640, 360)
    out2 = tmp_path / "film2.mp4"
    res2 = E.export_sequence(E.ExportJob(seq2, pool2, str(out2)))
    assert res2.stats["direct"] == 90
    _check_output(res2, out2, (640, 360), tmp_path)


def test_export_range_and_scaled_height(clip3, tmp_path):
    seq, pool = _seq(clip3, 640, 360)
    out = tmp_path / "zakres.mp4"
    res = E.export_sequence(E.ExportJob(seq, pool, str(out), start=S, end=int(2.5 * S), height=180))
    assert res.frames == 45 and (res.width, res.height) == (320, 180)
    frames, *_ = _frames(out)
    assert len(frames) == 45 and _color(frames[0]) == "b" and _color(frames[-1]) == "g"


def test_export_cancel_removes_partial_file(clip3, tmp_path):
    seq, pool = _seq(clip3)
    out = tmp_path / "anuluj.mp4"
    ev = threading.Event()
    with pytest.raises(E.ExportCancelled):
        E.export_sequence(E.ExportJob(seq, pool, str(out)), progress=lambda f, *_: f >= 10 and ev.set(), cancel=ev)
    assert list(tmp_path.iterdir()) == []


def test_export_errors(clip3, tmp_path, monkeypatch):
    seq, pool = _seq(clip3)
    with pytest.raises(E.ExportError):
        E.export_sequence(E.ExportJob(Sequence.create(), pool, str(tmp_path / "pusty.mp4")))
    monkeypatch.setattr(E, "_available", [])
    with pytest.raises(E.ExportError):
        E.export_sequence(E.ExportJob(seq, pool, str(tmp_path / "brak.mp4")))
    assert list(tmp_path.iterdir()) == []


def test_size_limit_presets_and_estimate(clip3, tmp_path):
    shorts = Sequence.create(width=1080, height=1920)
    assert E.output_size(shorts, 720) == (720, 1280)
    assert E.output_size(shorts, None) == (1080, 1920)
    assert E.output_size(Sequence.create(), 1080) == (1920, 1080)
    # limit: 10 MB na 60 s → przepływność obrazu mieści się w limicie razem z dźwiękiem
    br = E.limit_bitrate(10, 60)
    assert (br + E.AUDIO_BITRATE) * 60 / 8 <= 10_000_000
    assert E.encoder_options("libx264", "high", br)["b:v"] == str(br)
    assert "crf" in E.encoder_options("libx264", "high")
    hi, lo = (E.estimate_bytes(1920, 1080, 60, 600, q) for q in ("high", "small"))
    assert hi > lo > 0 and E.estimate_bytes(1920, 1080, 60, 600, "high", 500) == 500_000_000
    # eksport z limitem rzeczywiście trzyma rozmiar
    seq, pool = _seq(clip3)
    res = E.export_sequence(E.ExportJob(seq, pool, str(tmp_path / "lim.mp4"), limit_mb=0.2))
    assert res.size <= 200_000


def test_available_encoders_env_override(monkeypatch):
    monkeypatch.setenv("STUDIOHD_ENCODERS", "libx264")
    assert E.available_encoders(refresh=True) == ["libx264"]
    assert E.best_encoder() == "libx264"


def test_voice_wav_only_marked_tracks(clip3, tmp_path):
    seq, pool = _seq(clip3)
    game, mic = seq.tracks_of("audio")[:2]
    mic.voice = True
    mic.muted = True                                       # wyciszona w podglądzie – i tak trafia do pliku głosu
    p = E.export_audio_wav(seq, pool, str(tmp_path / "glos.wav"), {mic.uid}, start=S, end=2 * S)
    with wave.open(p) as wf:
        assert (wf.getframerate(), wf.getnchannels(), wf.getsampwidth()) == (48000, 2, 2)
        data = np.frombuffer(wf.readframes(wf.getnframes()), "<i2").reshape(-1, 2) / 32767
    assert len(data) == 48000
    peak = np.abs(data[1000:-1000]).max()
    assert 0.03 < peak < 0.08                              # tylko mikrofon (0,05), bez gry (0,5)
    assert not list(tmp_path.glob("*.part*"))


def test_in_out_saved_in_project(clip3, tmp_path):
    seq, _ = _seq(clip3)
    seq.in_point, seq.out_point = S, 2 * S
    back = Sequence.from_dict(seq.to_dict())
    assert (back.in_point, back.out_point) == (S, 2 * S)
    assert Sequence.from_dict({**seq.to_dict(), "in": None, "out": None}).in_point is None


# ---------------------------------------------------------------- interfejs
def _video_window(tmp_path, clip):
    w = _window(tmp_path)
    w.set_mode("video")
    r = w.lib.import_file(str(clip))
    w.video.insert_asset(r.aid, at=0)
    return w, w.video


def test_export_dialog_runs_and_cancels(qapp, tmp_path, clip3):
    from studio_hd.ui.video.export_dialog import VideoExportDialog
    w, ws = _video_window(tmp_path, clip3)
    w.project.mark_saved()
    n_undo = ws.doc.undo_stack.count()
    ws.seek(S)
    ws.set_range_point(0)
    ws.seek(2 * S)
    ws.set_range_point(1)
    assert ws.seq.in_point == S and ws.seq.out_point == 2 * S and w.project.is_dirty()
    assert ws.doc.undo_stack.count() == n_undo                 # zakres jest zapisywany, ale nie cofany
    assert ws.actions_by_id["export"].shortcut().toString() == "Ctrl+E"
    assert w.video_export_btn_action.isVisible()
    dlg = VideoExportDialog(ws.seq, w.project.media, w.project.name, w.settings, ws)
    assert _all_buttons_without_tip(dlg) == []
    assert dlg.range.currentData() == "io" and dlg.encoder.count() == 2      # Automatycznie + x264
    assert "MB" in dlg.estimate.text()
    dlg.path.setText(str(tmp_path / "out.mp4"))
    dlg.start()
    assert dlg.wait(120)
    r = dlg.result_info
    assert r is not None and r.frames == round(float(ws.seq.fps)) and not dlg.b_folder.isHidden() and not dlg.b_open.isHidden()
    # anulowanie: niedokończony plik znika
    dlg.path.setText(str(tmp_path / "out2.mp4"))
    dlg.range.setCurrentIndex(0)
    dlg.runner.progress.connect(lambda *a: dlg._close_or_cancel())
    # krótki eksport kończy się szybciej, niż okno odbierze postęp – wątek eksportu czeka tu na „Anuluj”
    dlg.runner.progress.connect(lambda *a: dlg.runner.cancel_event.wait(10), Qt.ConnectionType.DirectConnection)
    dlg.start()
    assert dlg.wait(60)
    assert not (tmp_path / "out2.mp4").exists() and not list(tmp_path.glob("out2*"))
    assert dlg.b_export.isEnabled()
    dlg.close()
    w.project.mark_saved()


def test_frame_png_thumbnail_and_voice(qapp, tmp_path, clip3):
    from PySide6.QtGui import QImage
    from studio_hd.canvas.items import ImageItem
    w, ws = _video_window(tmp_path, clip3)
    ws.seek(int(1.5 * S))
    png = tmp_path / "klatka.png"
    assert ws.save_frame_to(str(png))
    img = QImage(str(png))
    assert (img.width(), img.height()) == (ws.seq.width, ws.seq.height)
    c = img.pixelColor(img.width() // 2, img.height() // 2)
    assert c.blue() > 150 and c.red() < 100                # 2. sekunda – niebieska
    # klatka do miniatury: tryb Grafika, obraz jako tło artboardu, asset w bibliotece
    ws.frame_to_thumbnail()
    assert w.mode == "graphics"
    items = [i for i in w.scene.design_items() if isinstance(i, ImageItem)]
    assert len(items) == 1 and items[0].props.get("role") == "background"
    assert any(a.kind == "background" for a in w.lib.search(""))
    # głos: bez oznaczonej ścieżki nic nie powstaje; z oznaczoną – WAV
    w.set_mode("video")
    ws.seq.tracks_of("audio")[1].voice = True
    p = ws.export_voice_to(str(tmp_path / "glos"))
    assert p and p.endswith(".wav")
    with wave.open(p) as wf:
        assert abs(wf.getnframes() / 48000 - 3.0) < 0.01
    w.project.mark_saved()
