"""Poprawki 2.2, etap 19: fala dźwięku od dołu / od środka (skala liniowa / dB) i długość animacji na osi czasu."""
from __future__ import annotations

import wave

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from studio_hd.video import presets as P
from studio_hd.video.timeline import frame_ticks, s_to_ticks, ticks_to_s
from tests.media_samples import make_video
from tests.test_video_ui import _video_window, _wait

S = s_to_ticks(1.0)


# ---------------------------------------------------------------- logika (bez okna)

def test_wave_settings_readers_and_heights():
    from studio_hd.ui.video.visuals import wave_heights, wave_scale, wave_style

    class _S(dict):
        def value(self, k, d=None):
            return self.get(k, d)
    assert wave_style(_S()) == "bottom" and wave_scale(_S()) == "linear"      # domyślnie: od dołu, liniowa
    assert wave_style(_S({"video/wave_style": "center"})) == "center"
    assert wave_style(_S({"video/wave_style": "zly"})) == "bottom"
    assert wave_scale(_S({"video/wave_scale": "db"})) == "db"
    v = np.array([0.0, 0.001, 0.1, 0.5, 1.0])
    assert wave_heights(v, "linear") == pytest.approx(v)
    db = wave_heights(v, "db")
    assert db[0] == 0 and db[-1] == pytest.approx(1.0)
    assert db[2] == pytest.approx((48 - 20) / 48)                   # −20 dB
    assert np.all(np.diff(db) >= 0) and db[2] > v[2]               # ciche fragmenty wyżej niż w skali liniowej


def test_frame_spin_two_decimals_and_frame_step(qapp):
    from studio_hd.ui.video.prop_form import FrameSpin
    sp = FrameSpin()
    sp.set_fps(60)
    sp.set_max_frames(600)
    sp.set_frames(30)
    assert sp.text().replace(",", ".").startswith("0.50") and sp.frames() == 30
    seen = []
    for _ in range(6):                                # krok = 1 klatka, bez pomijania (0,52 → 0,53 → …)
        sp.stepBy(1)
        seen.append(sp.frames())
    assert seen == [31, 32, 33, 34, 35, 36]
    sp.setValue(0.53)                                 # wpisane sekundy → najbliższa klatka
    assert sp.frames() == 32
    sp.set_frames(10_000)
    assert sp.frames() == 600                         # maksimum
    sp.set_frames(0)
    assert sp.frames() == 1                           # minimum 1 klatka


# ---------------------------------------------------------------- fala na osi

def _wav_loud_quiet(path, loud=0.8, quiet=0.15, seconds=1.5):
    t = np.arange(int(seconds * 48000)) / 48000
    sig = np.sin(2 * np.pi * 440 * t)
    data = np.concatenate([loud * sig, quiet * sig])
    with wave.open(str(path), "wb") as wv:
        wv.setnchannels(1)
        wv.setsampwidth(2)
        wv.setframerate(48000)
        wv.writeframes((data * 32767).astype("<i2").tobytes())
    return path


def _is_wave(col) -> bool:
    return col.green() > 150 and col.green() > col.red() + 60      # jasnozielona fala na ciemnym tle klipu


def test_wave_bottom_center_and_db_on_timeline(qapp, tmp_path):
    wav = _wav_loud_quiet(tmp_path / "glos.wav")
    w, ws, aid = _video_window(tmp_path, wav)
    assert ws.timeline.wave_style == "bottom" and ws.timeline.wave_scale == "linear"
    ws.insert_asset(aid, at=0)
    tl = ws.timeline
    tl.resize(1300, 500)
    tl.set_pps(200.0)
    tl.set_scroll_x(0)
    tl.clear_selection()
    track = ws.seq.tracks_of("audio")[0]
    c = track.clips[0]
    ref = ws.doc.pool.get(c.media)
    tl.grab()
    assert _wait(lambda: tl.visuals.wave(ref, c.audio_track) is not None, 15000)
    row = next(r for r in tl.rows() if r.track.uid == track.uid)
    _r, body = tl._audio_geom(row, c)
    x_loud, x_quiet = int(tl.t_to_x(int(0.75 * S))), int(tl.t_to_x(int(2.25 * S)))
    y_mid, y_low = int(body.center().y()), int(body.bottom() - 4)

    def px(x, y):
        img = tl.grab().toImage()
        k = img.devicePixelRatio()
        return img.pixelColor(int(x * k), int(y * k))
    # od dołu: cichy fragment tylko przy dolnej krawędzi, głośny sięga ponad połowę
    assert _is_wave(px(x_quiet, y_low)) and not _is_wave(px(x_quiet, y_mid))
    assert _is_wave(px(x_loud, y_mid)) and _is_wave(px(x_loud, y_low))
    # od środka (jak dawniej): cichy fragment wokół środka, przy dolnej krawędzi tło
    tl.set_wave_style("center")
    assert _is_wave(px(x_quiet, y_mid)) and not _is_wave(px(x_quiet, y_low))
    # skala dB: cichy fragment (−16 dB) od dołu sięga ponad połowę wysokości
    tl.set_wave_style("bottom", "db")
    assert _is_wave(px(x_quiet, y_mid))
    w.project.mark_saved()


def test_wave_style_from_settings_dialog(qapp, tmp_path):
    from studio_hd.ui.settings_dialog import SettingsDialog, _defaults
    clip = make_video(tmp_path / "g.mp4", seconds=1, fps=30)
    w, ws, _aid = _video_window(tmp_path, clip)
    dlg = SettingsDialog(w.settings, w)
    vp = dlg.page("video")
    assert vp.wave_style.currentData() == "bottom" and vp.wave_scale.currentData() == "linear"
    vp.wave_style.setCurrentIndex(vp.wave_style.findData("center"))
    vp.wave_scale.setCurrentIndex(vp.wave_scale.findData("db"))
    assert dlg.dirty
    dlg.apply_now()
    assert w.settings.value("video/wave_style") == "center" and w.settings.value("video/wave_scale") == "db"
    assert ws.timeline.wave_style == "center" and ws.timeline.wave_scale == "db"
    assert _defaults()["video/wave_style"] == "bottom" and _defaults()["video/wave_scale"] == "linear"
    dlg.restore_defaults(ask=False)
    dlg.apply_now()
    assert ws.timeline.wave_style == "bottom" and ws.timeline.wave_scale == "linear"
    dlg.done(0)
    w.project.mark_saved()


# ---------------------------------------------------------------- animacje na osi

def _anim_ui(tmp_path, fps=60, seconds=3):
    clip = make_video(tmp_path / "g.mp4", seconds=seconds, fps=30)
    w, ws, aid = _video_window(tmp_path, clip)
    ws.insert_asset(aid, at=0)
    ws.seq.fps_num, ws.seq.fps_den = fps, 1          # po wstawieniu (pierwszy klip dopasowuje sekwencję)
    tl = ws.timeline
    tl.resize(1300, 500)
    tl.snapping = False
    tl.set_pps(200.0)
    tl.set_scroll_x(0)
    track = ws.seq.visual_stack()[0]
    uid = track.clips[0].uid
    return w, ws, tl, track, uid


def _clip(ws, uid):
    from studio_hd.video import edit
    return edit.find_clip(ws.seq, uid)[1]


def _geom(tl, track, c):
    tl.grab()
    row = next(r for r in tl.rows() if r.track.uid == track.uid)
    r = tl._anim_geom(row, c)
    return r, tl._anim_points(c, r)


def _drag(tl, p0: QPoint, p1: QPoint, esc=False):
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
    QTest.mouseMove(tl, p0 + QPoint(5 if p1.x() >= p0.x() else -5, 0))
    QTest.mouseMove(tl, p1)
    if esc:
        QTest.keyClick(tl, Qt.Key.Key_Escape)
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)


def test_anim_handles_drag_frame_aligned_undo_and_escape(qapp, tmp_path):
    w, ws, tl, track, uid = _anim_ui(tmp_path)
    ft = frame_ticks(ws.seq.fps)
    ws.doc.edit("x", lambda: _clip(ws, uid).props.update(anim_in={"preset": "pop", "dur": S // 2},
                                                         anim_out={"preset": "slide", "dur": S // 2}))
    c = _clip(ws, uid)
    r, (a, b) = _geom(tl, track, c)
    assert a.x() == pytest.approx(r.left() + 0.5 * 200) and b.x() == pytest.approx(r.right() - 0.5 * 200)
    assert tl.anim_hit(a)[0] == "anim_in" and tl.anim_hit(b)[0] == "anim_out"
    assert tl.anim_hit(QPointF(r.left() + 2, a.y())) is None                 # przy krawędzi – przycinanie
    assert tl.anim_text("anim_in", c) == "Wejście: {} · 0,50 s (30 kl.)".format(P.PRESETS["pop"].label)
    n = ws.doc.undo_stack.count()
    # +40 px przy 200 px/s = 0,2 s = 12 klatek przy 60 kl/s
    _drag(tl, a.toPoint(), a.toPoint() + QPoint(40, 0))
    d = int(_clip(ws, uid).props["anim_in"]["dur"])
    assert ws.doc.undo_stack.count() == n + 1 and ws.doc.undo_stack.undoText() == "Długość animacji"
    assert d % ft == 0 and round(d / ft) in (41, 42, 43)
    assert _clip(ws, uid).props["anim_in"]["preset"] == "pop"
    # Esc w trakcie przeciągania – stan sprzed chwytu, bez wpisu w historii
    r, (a, b) = _geom(tl, track, _clip(ws, uid))
    _drag(tl, b.toPoint(), b.toPoint() - QPoint(60, 0), esc=True)
    assert int(_clip(ws, uid).props["anim_out"]["dur"]) == S // 2 and ws.doc.undo_stack.count() == n + 1
    # wyjście: przeciągnięcie daleko w lewo zatrzymuje się na strefie wejścia
    r, (a, b) = _geom(tl, track, _clip(ws, uid))
    _drag(tl, b.toPoint(), QPoint(int(r.left()) - 50, b.toPoint().y()))
    c = _clip(ws, uid)
    di, do = int(c.props["anim_in"]["dur"]), int(c.props["anim_out"]["dur"])
    assert di + do <= c.duration and c.duration - di - do < ft
    assert P.anim_spans(c) == (di, do)
    ws.doc.undo_stack.undo()
    assert int(_clip(ws, uid).props["anim_out"]["dur"]) == S // 2
    # wejście: w lewo – minimum 1 klatka
    r, (a, b) = _geom(tl, track, _clip(ws, uid))
    _drag(tl, a.toPoint(), QPoint(int(r.left()) - 80, a.toPoint().y()))
    assert int(_clip(ws, uid).props["anim_in"]["dur"]) == int(round(ft))
    w.project.mark_saved()


def test_anim_zone_short_clip_old_project_and_double_click(qapp, tmp_path):
    w, ws, tl, track, uid = _anim_ui(tmp_path, fps=30)
    # klip krótszy niż obie strefy – strefy ściśnięte, przeciąganie bez wyjątku
    ws.doc.edit("x", lambda: _clip(ws, uid).props.update(anim_in={"preset": "pop", "dur": 5 * S},
                                                         anim_out={"preset": "slide", "dur": 5 * S}))
    c = _clip(ws, uid)
    r, (a, b) = _geom(tl, track, c)
    assert a is not None and b is not None
    hit = tl.anim_hit(a)
    assert hit is not None
    _drag(tl, a.toPoint(), a.toPoint() + QPoint(30, 0))
    c = _clip(ws, uid)
    di, do = P.anim_spans(c)
    assert 0 < di and di + do <= c.duration
    # stary projekt: wejście bez „dur” – strefa o długości domyślnej presetu
    ws.doc.edit("y", lambda: (_clip(ws, uid).props.update(anim_in={"preset": "pop"}),
                              _clip(ws, uid).props.pop("anim_out", None)))
    c = _clip(ws, uid)
    r, (a, b) = _geom(tl, track, c)
    assert b is None
    assert a.x() == pytest.approx(r.left() + ticks_to_s(P.default_dur("pop")) * 200)
    # dwuklik na strefie – Właściwości, zakładka Animacja
    ws.show_library()
    zone_pt = QPoint(int(r.left() + 30), int(r.center().y()))
    assert tl.anim_zone_at(QPointF(zone_pt))[0] == "anim_in"
    QTest.mouseDClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, zone_pt)
    assert ws.properties_open and ws.inspector.current_tab() == "anim"
    # klip dźwięku nie ma stref animacji
    a_track = ws.seq.tracks_of("audio")[0]
    row = next(rw for rw in tl.rows() if rw.track.uid == a_track.uid)
    assert tl._anim_geom(row, a_track.clips[0]) is None
    w.project.mark_saved()


def test_anim_tab_duration_field_frames(qapp, tmp_path):
    w, ws, tl, track, uid = _anim_ui(tmp_path, fps=60)
    ft = frame_ticks(ws.seq.fps)
    tl.select([uid])
    ws.show_properties("anim")
    tab = ws.inspector.p_anim
    tab.anim_tiles["in"]["pop"].click()
    c = _clip(ws, uid)
    assert c.props["anim_in"]["dur"] == 27 * ft == P.default_dur("pop")      # Pop: 0,45 s = 27 klatek
    assert tab.anim_frames["in"].text() == "27 kl."
    dur = tab.anim_dur["in"]
    assert dur.decimals() == 2 and dur.singleStep() == pytest.approx(1 / 60)
    dur.setValue(0.53)                                     # 0,53 s przy 60 kl/s → 32 klatki
    assert int(_clip(ws, uid).props["anim_in"]["dur"]) == 32 * ft
    dur.stepBy(1)
    assert int(_clip(ws, uid).props["anim_in"]["dur"]) == 33 * ft and tab.anim_frames["in"].text() == "33 kl."
    # bez limitu 10 s – maksimum = długość klipu minus druga strefa
    assert dur.maximum() > 2.9
    tab.anim_tiles["out"]["slide"].click()
    do = P.anim_spans(_clip(ws, uid))[1]
    assert dur.maximum() == pytest.approx(ticks_to_s(_clip(ws, uid).duration - do), abs=0.01)
    # przeciągnięcie na osi odświeża pole
    r, (a, _b) = _geom(tl, track, _clip(ws, uid))
    _drag(tl, a.toPoint(), a.toPoint() + QPoint(40, 0))
    assert dur.frames() == round(int(_clip(ws, uid).props["anim_in"]["dur"]) / ft)
    from tests.test_ui import _all_buttons_without_tip
    assert _all_buttons_without_tip(tab) == []
    w.project.mark_saved()


# ---------------------------------------------------------------- przewijanie w poziomie

def _wheel(tl, pos: QPointF, dx=0, dy=0, mods=Qt.KeyboardModifier.NoModifier):
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    ev = QWheelEvent(pos, QPointF(tl.mapToGlobal(pos.toPoint())), QPoint(), QPoint(dx, dy),
                     Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(tl, ev)


def test_horizontal_scroll_wheel_ruler_and_middle_drag(qapp, tmp_path):
    from studio_hd.ui.video.timeline_view import HEADER_W, RULER_H
    w, ws, tl, track, uid = _anim_ui(tmp_path, seconds=3)
    tl.set_pps(2000.0)                                # długa oś – jest co przewijać w poziomie
    tl.set_scroll_x(0)
    assert tl.max_scroll_x() > 1000
    body = QPointF(HEADER_W + 200, RULER_H + 40)
    _wheel(tl, body, dx=-120)                         # kółko poziome / gładzik
    assert tl.scroll_x > 0
    x1 = tl.scroll_x
    _wheel(tl, body, dy=-120, mods=Qt.KeyboardModifier.ShiftModifier)       # Shift+kółko
    assert tl.scroll_x > x1
    x2, y2 = tl.scroll_x, tl.scroll_y
    _wheel(tl, QPointF(HEADER_W + 200, RULER_H / 2), dy=-120)               # kółko nad linijką
    assert tl.scroll_x > x2 and tl.scroll_y == y2
    x3 = tl.scroll_x
    p0 = QPoint(HEADER_W + 400, RULER_H + 40)
    QTest.mousePress(tl, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, p0)
    QTest.mouseMove(tl, p0 - QPoint(150, 0))           # środkowy przycisk – przeciąganie widoku
    QTest.mouseRelease(tl, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, p0 - QPoint(150, 0))
    assert tl.scroll_x == pytest.approx(x3 + 150)
    assert tl._pan is None and tl._drag is None
    assert ws.timeline_panel.hbar.value() == int(tl.scroll_x)               # pasek nadąża za widokiem
