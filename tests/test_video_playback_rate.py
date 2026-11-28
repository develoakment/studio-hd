"""Poprawki 2.2, etap 18: prędkość odtwarzania podglądu (0,25×–10×, time-stretch do 2×) i głowica za końcem."""
from __future__ import annotations

import time

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from studio_hd.video import playback as PB
from studio_hd.video.media import probe
from studio_hd.video.stretch import Stretcher, stretch
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, frame_ticks, s_to_ticks, ticks_to_s
from tests.media_samples import make_video
from tests.test_video_ui import _video_window, _wait

S = s_to_ticks(1)
SR = 48000


def _sine(freq=440.0, vol=0.5):
    def read(a, n):
        t = np.arange(a, a + n) / SR
        s = (vol * np.sin(2 * np.pi * freq * t)).astype(np.float32)
        return np.stack([s, s], 1)
    return read


def _peak_hz(y):
    f = np.abs(np.fft.rfft(y[:, 0] * np.hanning(len(y))))
    return np.argmax(f) * SR / len(y)


# ---------------------------------------------------------------- time-stretch
@pytest.mark.parametrize("rate", [0.5, 1.25, 1.5, 2.0])
def test_stretch_keeps_pitch_and_length(rate):
    y = stretch(_sine(), 12_000, rate, SR)
    assert y.shape == (SR, 2) and y.dtype == np.float32
    assert abs(_peak_hz(y) - 440.0) < 3.0                       # wysokość bez zmian
    rms = float(np.sqrt((y[2000:, 0] ** 2).mean()))
    assert 0.3 < rms < 0.4                                      # 0,5/√2 – bez dziur i podwójnej głośności


def test_stretch_deterministic_and_chunk_independent():
    a = stretch(_sine(), 5000, 1.5, 9600)
    b = stretch(_sine(), 5000, 1.5, 9600)
    assert np.array_equal(a, b)
    s = Stretcher(_sine(), 5000, 1.5)
    c = np.concatenate([s.read(n) for n in (960, 100, 2000, 960, 5580)])
    assert np.allclose(c, a)


def test_stretch_follows_tempo():
    """Obwiednia rosnąca z czasem wejścia: po 1 s wyjścia przy 1,5× jesteśmy ~1,5 s dalej w materiale."""
    def read(a, n):
        t = np.arange(a, a + n) / SR
        s = (np.minimum(t / 4.0, 1.0) * np.sin(2 * np.pi * 300 * t)).astype(np.float32)
        return np.stack([s, s], 1)
    y = stretch(read, 0, 1.5, 2 * SR)
    win = y[SR - 2400:SR + 2400, 0]
    amp = float(np.abs(win).max())
    assert abs(amp - 1.5 / 4.0) < 0.03


def test_stretch_before_zero_is_silence():
    y = stretch(_sine(), -SR // 10, 1.25, SR // 20)
    assert np.abs(y).max() < 1e-6


def test_rates_helpers():
    assert PB.RATES[0] == 0.25 and PB.RATES[-1] == 10.0 and 1.0 in PB.RATES and len(PB.RATES) == 12
    assert PB.nearest_rate("1.4") == 1.5 and PB.nearest_rate(None) == 1.0 and PB.nearest_rate(99) == 10.0
    assert PB.step_rate(1.0, 1) == 1.25 and PB.step_rate(1.0, -1) == 0.75
    assert PB.step_rate(10.0, 1) == 10.0 and PB.step_rate(0.25, -1) == 0.25
    assert PB.rate_label(1.25) == "1,25×" and PB.rate_label(0.5, comma=False) == "0.5×" and PB.rate_label(10) == "10×"


# ---------------------------------------------------------------- Player
@pytest.fixture
def clip8(tmp_path):
    return make_video(tmp_path / "gra.mp4", seconds=8, fps=30)


def _player(clip):
    info = probe(clip)
    ref = MediaRef("m", str(clip), "s", info)
    seq = Sequence.create(fps=30)
    seq.insert_media(ref)
    pl = PB.Player(MediaPool([ref]), audio=False)
    frames = []
    pl.frame_ready.connect(frames.append)
    pl.set_sequence(seq)
    assert _wait(lambda: frames)
    return pl, seq, frames


def _spin(sec):
    end = time.perf_counter() + sec
    while time.perf_counter() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def test_player_rate_clock(qapp, clip8):
    pl, _seq, _frames = _player(clip8)
    pl.set_rate(4.0)
    assert pl.rate == 4.0
    t0 = time.perf_counter()
    pl.play()
    _spin(0.25)
    el = time.perf_counter() - t0
    assert abs(ticks_to_s(pl.clock()) - 4.0 * el) < 0.25        # ~1 s osi w 0,25 s
    pl.pause()
    pl.seek(0)
    pl.set_rate(10.0)
    pl.play()
    _spin(0.3)
    assert pl.playing and ticks_to_s(pl.clock()) > 1.8
    assert _wait(lambda: not pl.playing, 2000)                  # koniec: pauza na ostatniej klatce
    assert pl.position == pl.last_frame()
    pl.close()


def test_player_rate_change_while_playing_keeps_position(qapp, clip8):
    pl, _seq, _frames = _player(clip8)
    pl.play()
    _spin(0.3)
    before = pl.clock()
    pl.set_rate(2.0)
    assert pl.playing and pl.speed == 2.0
    assert pl.position >= before - frame_ticks(30)               # bez cofnięcia głowicy
    _spin(0.2)
    assert pl.clock() > before + s_to_ticks(0.3)
    pl.set_rate(0.5)
    p = pl.position
    _spin(0.2)
    assert p <= pl.clock() < p + s_to_ticks(0.2)
    pl.close()


def test_shuttle_independent_of_rate(qapp, clip8):
    pl, _seq, _frames = _player(clip8)
    pl.set_rate(3.0)
    pl.shuttle(1)
    assert pl.speed == 1.0                                      # J/L od 1× niezależnie od wybranej prędkości
    pl.shuttle(1)
    assert pl.speed == 2.0
    pl.set_rate(6.0)                                            # zmiana wybranej nie rusza J/L
    assert pl.speed == 2.0
    pl.pause()
    pl.play()
    assert pl.speed == 6.0
    pl.shuttle(1)
    assert pl.speed == 8.0                                      # L przy odtwarzaniu: następna szybsza z J/L
    pl.close()


def test_seek_past_end_renders_black_and_play_restarts(qapp, clip8):
    pl, seq, frames = _player(clip8)
    target = seq.duration + 5 * S
    n = len(frames)
    pl.seek(target + 7)
    assert pl.position == target                                # wyrównane do klatki, bez obcięcia do końca
    assert _wait(lambda: len(frames) > n)
    img = frames[-1]
    c = img.pixelColor(img.width() // 2, img.height() // 2)
    assert (c.red(), c.green(), c.blue()) == (0, 0, 0)          # pusty kadr za końcem
    pl.step(1)
    assert pl.position == target + frame_ticks(30)              # następna klatka – dalej za koniec
    pl.seek(seq.duration + 10_000 * S)
    assert pl.position == pl.max_position() == seq.duration + PB.PAST_END_S * S
    pl.seek(target)
    pl.play()
    assert pl.playing and pl.clock() < S                         # Spacja za końcem – od początku
    pl.pause()
    pl.seek(target)
    pl.shuttle(-1)
    assert pl.position <= pl.last_frame()                        # J zza końca – od ostatniej klatki
    pl.close()


# ---------------------------------------------------------------- obszar roboczy i oś czasu
def test_workspace_rate_button_actions_and_settings(qapp, tmp_path, clip8):
    w, ws, aid = _video_window(tmp_path, clip8)
    ws.insert_asset(aid, at=0)
    tb = ws.transport
    assert tb.b_rate.text() == "1×" and tb.b_rate.objectName() == "RateBtn"
    tb.rate_actions[4.0].trigger()
    assert ws.player.rate == 4.0 and tb.rate == 4.0 and tb.b_rate.text() == "4×"
    assert tb.b_rate.objectName() == "RateBtnOn"                 # ≠ 1× – wyróżniony
    assert float(ws.settings.value("video/play_rate")) == 4.0
    ws.actions_by_id["play_faster"].trigger()
    assert ws.player.rate == 6.0
    ws.actions_by_id["play_slower"].trigger()
    ws.actions_by_id["play_slower"].trigger()
    assert ws.player.rate == 3.0 and tb.rate_actions[3.0].isChecked()
    assert ws.actions_by_id["play_faster"].shortcut().toString() == "Ctrl+Shift+."
    # Ustawienia → strona „Podgląd i sprzęt”
    from studio_hd.ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(ws.settings, w)
    page = dlg.page("preview")
    assert page.play_rate.currentData() == 3.0
    page.play_rate.setCurrentIndex(page.play_rate.findData(1.5))
    dlg.apply()
    ws.apply_video_settings()
    assert ws.player.rate == 1.5 and tb.b_rate.text() == "1,5×"
    dlg.restore_defaults(ask=False)
    assert page.play_rate.currentData() == 1.0
    dlg.deleteLater()
    ws.close()


def test_rate_remembered_between_windows(qapp, tmp_path, clip8):
    s = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    s.setValue("video/play_rate", 2.0)
    s.sync()
    w, ws, aid = _video_window(tmp_path, clip8)
    assert ws.transport.rate == 2.0 and ws.player.rate == 2.0
    ws.close()


def test_timeline_playhead_past_end(qapp, tmp_path, clip8):
    w, ws, aid = _video_window(tmp_path, clip8)
    ws.insert_asset(aid, at=0)
    tl = ws.timeline
    tl.resize(1200, 400)
    tl.set_pps(100.0)
    tl.set_scroll_x(0)
    dur = ws.seq.duration
    cw = tl.content_width()
    x_end = tl.t_to_x(dur)
    # klik na linijce za końcem ostatniego klipu
    p = QPoint(int(x_end + 150), 10)
    QTest.mouseClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert ws.player.position > dur
    assert abs(ticks_to_s(ws.player.position - dur) - 1.5) < 0.05
    assert tl.playhead == ws.player.position
    ws.seek(dur + 30 * S)                                       # dalej niż koniec osi – oś rośnie
    assert tl.playhead == dur + 30 * S and tl.content_width() > cw + 2000
    assert ws.timeline_panel.hbar.maximum() >= int(tl.max_scroll_x()) - 1
    # przeciąganie głowicy przy prawej krawędzi przewija oś za koniec
    _spin(0.05)                                                 # układ okna ustala prawdziwą szerokość osi
    tl.set_scroll_x(tl.max_scroll_x())
    sx = tl.scroll_x
    edge = QPoint(tl.width() - 3, 10)
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(tl.width() // 2, 10))
    QTest.mouseMove(tl, edge)
    _spin(0.4)
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, edge)
    assert tl.scroll_x > sx and ws.player.position > dur + 30 * S
    # „Na koniec” – ostatnia klatka projektu, nie za koniec
    ws.actions_by_id["go_end"].trigger()
    assert ws.player.position == dur - frame_ticks(ws.seq.fps)
    ws.close()


def test_insert_and_edit_at_playhead_past_end(qapp, tmp_path, clip8):
    w, ws, aid = _video_window(tmp_path, clip8)
    ws.insert_asset(aid, at=0)
    dur = ws.seq.duration
    t = dur + 3 * S
    ws.seek(t)
    before = ws.seq.to_dict()
    n_undo = ws.doc.undo_stack.count()
    ws.split_clips()                                            # Ctrl+B za końcem – nic, bez wyjątku
    ws.freeze_frame()
    for edge in ("trim_start", "trim_end"):
        ws.actions_by_id[edge].trigger()
    assert ws.seq.to_dict()["tracks"] == before["tracks"] and ws.doc.undo_stack.count() == n_undo
    ws.add_text()                                               # Ctrl+T – napis od głowicy
    txt = [c for tr in ws.seq.tracks for c in tr.clips if c.stream == "element"]
    assert len(txt) == 1 and txt[0].start == t
    ws.seek(t + 10 * S)
    new = ws.insert_shape("rect", show=False)
    assert new and new[0].start == t + 10 * S
    ws.seek(ws.seq.duration + 2 * S)
    ws.add_marker()
    assert any(int(m["time"]) == ws.player.position for m in ws.seq.markers)
    img = ws.render_frame()                                     # pełna klatka za końcem – czarna
    c = img.pixelColor(img.width() // 2, img.height() // 2)
    assert (c.red(), c.green(), c.blue()) == (0, 0, 0)
    msgs = []
    ws.status.connect(msgs.append)
    sent = []
    ws.frame_to_graphics.connect(sent.append)
    ws.frame_to_thumbnail()                                     # za końcem – komunikat zamiast czarnej miniatury
    assert not sent and msgs and "za końcem" in msgs[-1]
    ws.close()
