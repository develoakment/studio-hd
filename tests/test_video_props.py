"""Etap 16: Właściwości klipu w zakładkach (Tekst / Wideo / Efekty / Dźwięk / Kolor / Animacja / Prędkość /
Przejście), Resetuj bieżącej zakładki, pokrętło panoramy i wskaźnik, suwak prędkości – oraz kluczowanie koloru
(green screen)."""
from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionSlider, QStyleOptionSpinBox
from shiboken6 import isValid

from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video import timemap as TM
from studio_hd.video import transitions as TR
from studio_hd.video import vfx as VFX
from studio_hd.video.timeline import TICKS_PER_SECOND as S
from tests.media_samples import make_video


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("props") / "gra.mp4", seconds=3, fps=30, size=(320, 180))


def _ws(tmp_path, clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip)
    w.resize(1400, 900)
    ws.insert_asset(aid, at=0)
    QApplication.processEvents()
    return w, ws


# ---------------------------------------------------------------- kluczowanie koloru (logika)

def _frame(h=40, w=60):
    """BGRA: zielone tło, w środku czerwony prostokąt, z lewej szara kolumna."""
    arr = np.zeros((h, w, 4), np.uint8)
    arr[..., 3] = 255
    arr[..., 1] = 177                       # tło #00b140 (B=64, G=177, R=0)
    arr[..., 0] = 64
    arr[10:30, 20:40] = (40, 40, 220, 255)  # czerwony (BGRA)
    arr[:, 0:5] = (128, 128, 128, 255)      # szarość
    return arr


def test_chroma_key_removes_background_keeps_subject():
    arr = _frame()
    out, alpha = VFX.chroma_key(arr, (0, 177, 64), 0.4, 0.2, 0.5)
    assert alpha.shape == arr.shape[:2] and alpha.dtype == np.uint8
    assert alpha[2, 50] == 0 and alpha[20, 30] == 255 and alpha[20, 2] == 255     # tło / postać / szarość
    assert np.array_equal(out[20, 30], arr[20, 30])                               # postać bez zmian koloru
    # deterministycznie (podgląd = eksport) i bez zmiany wejścia
    out2, alpha2 = VFX.chroma_key(arr, (0, 177, 64), 0.4, 0.2, 0.5)
    assert np.array_equal(alpha, alpha2) and np.array_equal(out, out2) and np.array_equal(arr, _frame())
    # tolerancja 0 i miękkość 0 – tylko dokładny kolor; większa tolerancja zabiera też zbliżone odcienie
    near = _frame()
    near[..., 1] = 150
    _o, a_small = VFX.chroma_key(near, (0, 177, 64), 0.05, 0.0, 0.0)
    _o, a_big = VFX.chroma_key(near, (0, 177, 64), 0.6, 0.1, 0.0)
    assert a_small[2, 50] > 0 and a_big[2, 50] == 0


def test_chroma_spill_suppression_limits_key_channel():
    arr = _frame()
    arr[10:30, 20:40] = (120, 200, 150, 255)          # zielonkawa poświata na postaci (G > R, B)
    out, _a = VFX.chroma_key(arr, (0, 177, 64), 0.1, 0.05, 1.0)
    b, g, r = (int(x) for x in out[20, 30, :3])
    assert g <= max(r, b) and (b, r) == (120, 150)
    out0, _a = VFX.chroma_key(arr, (0, 177, 64), 0.1, 0.05, 0.0)
    assert int(out0[20, 30, 1]) == 200


def test_chroma_effect_params_keyframes_and_clear(clip3):
    from tests.test_video_overlays import _seq
    seq, pool = _seq(clip3)
    v = seq.tracks_of("video")[0].clips[0]
    i = VFX.add_fx(v, "chroma")
    assert VFX.FX_ORDER[-1] == "chroma" and "chroma" in VFX.PIXEL_FX
    assert VFX.fx_list(v)[i]["color"] == "#00b140"
    KF.set_kf(v, VFX.kf_key(i, "amount"), 0, 10.0)
    KF.set_kf(v, VFX.kf_key(i, "amount"), S, 90.0)
    (col, tol0, _s, _p), = VFX.chroma_params(v, 0)
    (_c, tol1, _s, _p), = VFX.chroma_params(v, S)
    assert col == (0, 177, 64) and tol0 == pytest.approx(0.1) and tol1 == pytest.approx(0.9)
    VFX.add_fx(v, "shake")
    VFX.clear_fx(v)
    assert "fx" not in v.props and not KF.has_kf(v)


def test_chroma_render_shows_lower_track_through_key(tmp_path):
    """Zielony klip z kluczowaniem nad czerwonym: w kadrze widać czerwień spod spodu; podgląd = eksport."""
    from PySide6.QtGui import QColor, QImage
    from studio_hd.video.compositor import Compositor
    from studio_hd.video.elements import image_element
    from studio_hd.video.timeline import MediaPool, Sequence
    red = make_video(tmp_path / "czerwony.mp4", seconds=1, fps=30, size=(160, 90), audio=[])
    seq = Sequence.create(fps=30, width=160, height=90)
    from studio_hd.video.media import probe
    from studio_hd.video.timeline import MediaRef
    ref = MediaRef("m1", str(red), "s", probe(red))
    pool = MediaPool([ref])
    seq.insert_media(ref)
    img = QImage(160, 90, QImage.Format.Format_ARGB32)
    img.fill(QColor("#00b140"))
    path = tmp_path / "green.png"
    img.save(str(path))
    c = seq.insert_element(image_element(str(path), 160), at=0, duration=S)
    c.props["rect"] = [0.0, 0.0, 160.0, 90.0]
    VFX.add_fx(c, "chroma")
    comp = Compositor(pool)
    out = comp.render(seq, int(0.5 * S), size=(160, 90))
    px = out.pixelColor(80, 45)
    assert px.red() > 120 and px.green() < 120           # czerwień spod spodu
    VFX.clear_fx(c)
    px = comp.render(seq, int(0.5 * S), size=(160, 90)).pixelColor(80, 45)
    assert px.green() > 120


# ---------------------------------------------------------------- zakładki

def test_tabs_per_clip_kind(qapp, tmp_path, clip3):
    w, ws = _ws(tmp_path, clip3)
    ins, tl = ws.inspector, ws.timeline
    v = ws.seq.tracks_of("video")[0].clips[0]
    a = ws.seq.tracks_of("audio")[0].clips[0]
    tl.select([v.uid])
    ws.show_properties()
    assert ins.tab_keys() == ["video", "fx", "audio", "color", "anim", "speed"]
    assert ins.uid == v.uid and a.uid in ins.audio_uids
    # dwuklik na dźwięku pary: od razu zakładka Dźwięk, zakładki obrazu dalej edytują obraz
    tl.select([a.uid])
    tl.clip_activated.emit(a.uid)
    assert ins.current_tab() == "audio" and ins.uid == v.uid and ins.audio_uids[0] == a.uid
    # dźwięk bez obrazu
    tl.select([v.uid])
    ws.unlink_clips()
    tl.select([a.uid])
    ws.show_properties()
    assert ins.tab_keys() == ["audio", "speed"] and ins.uid is None
    # napis
    ws.seek(int(0.5 * S))
    ws.actions_by_id["add_text"].trigger()
    assert ins.tab_keys() == ["text", "video", "fx", "anim"] and ins.current_tab() == "text"
    # kształt – bez Tekstu, Koloru i Prędkości
    shp = ws.insert_shape("rect", at=0)
    ws.timeline.select([shp[0].uid])
    assert ins.tab_keys() == ["video", "fx", "anim"]
    # przejście – jako jedyna zakładka
    ws.timeline.clear_selection()
    ws.doc.edit("Podziel", lambda: edit.split(ws.seq, S, [v.uid]))
    vt = ws.seq.tracks_of("video")[0]
    ws.apply_transition("dissolve", track_uid=vt.uid, cut=S)
    ws.show_properties()
    assert ins.tab_keys() == ["trans"] and ins.current_tab() == "trans"
    assert ws.props_page.title.text() == "Właściwości – Przejście"
    w.project.mark_saved()


def test_tab_is_remembered_and_falls_back(qapp, tmp_path, clip3):
    w, ws = _ws(tmp_path, clip3)
    ins = ws.inspector
    v = ws.seq.tracks_of("video")[0].clips[0]
    ws.timeline.select([v.uid])
    ws.show_properties()
    ins.tabs.setCurrentIndex(ins.tab_keys().index("color"))          # klik użytkownika
    assert ws.settings.value("video/props_tab") == "color"
    ws.show_library()
    ws.show_properties()
    assert ins.current_tab() == "color"
    ws.actions_by_id["add_text"].trigger()                          # napis nie ma Koloru → Tekst
    assert ins.current_tab() == "text"
    ws.timeline.select([v.uid])
    ws.show_properties()
    assert ins.current_tab() == "color"                             # zapamiętany wybór wraca
    w.project.mark_saved()


def test_reset_each_tab_one_undo_step(qapp, tmp_path, clip3):
    w, ws = _ws(tmp_path, clip3)
    ins, doc = ws.inspector, ws.doc
    v = ws.seq.tracks_of("video")[0].clips[0]
    uid = v.uid
    ws.timeline.select([uid])
    ws.show_properties()

    def clip():
        return edit.find_clip(ws.seq, uid)[1]

    # Wideo
    ins.set_tab("video")
    ins.p_video.opacity.spin.setValue(40)
    ins.p_video.scale.spin.setValue(50)
    ins.p_video.dim.spin.setValue(30)
    ins.p_video.kf_btns["rot"][1].click()
    doc.edit("x", lambda: clip().props.update(anim_in={"preset": "pop", "dur": S // 2}, volume_x=1))
    n = doc.undo_stack.count()
    ws.props_page.reset.click()
    c = clip()
    assert not {"opacity", "rect", "dim", "rot"} & set(c.props) and not KF.has_kf(c, "rot")
    assert c.props["anim_in"]["preset"] == "pop" and doc.undo_stack.count() == n + 1
    assert doc.undo_stack.undoText() == "Resetuj: Wideo"
    doc.undo_stack.undo()
    assert clip().props["opacity"] == 40 and clip().props["dim"] == 30
    # Kolor
    ws.apply_color("Kino", [uid])
    ins.set_tab("color")
    assert ins.reset_tab() and "color" not in clip().props and clip().props.get("opacity") == 40
    # Efekty (z klatkami fx.*)
    ws.apply_effect("chroma", [uid])
    assert ins.current_tab() == "fx" and ins.p_fx.list.count() == 1
    ins.p_fx._toggle_kf("amount")
    assert KF.has_kf(clip(), "fx.0.amount")
    assert ins.reset_tab() and "fx" not in clip().props and not KF.has_kf(clip(), "fx.0.amount")
    # Animacja: presety i wszystkie klatki kluczowe; wartości stałe zostają
    ins.set_tab("anim")
    ins.p_anim.anim_tiles["out"]["slide"].click()
    ins.p_anim.anim_tiles["loop"]["shake"].click()
    ins.set_tab("video")
    ins.p_video.kf_btns["opacity"][1].click()
    ins.set_tab("anim")
    assert ins.p_anim.kf_list.count() == 1
    assert ins.reset_tab()
    c = clip()
    assert not {"anim_in", "anim_out", "anim_loop", "kf"} & set(c.props) and c.props["opacity"] == 40
    # Dźwięk – wszystkie klipy dźwięku pary
    ins.set_tab("audio")
    au = ins.p_audio
    au.volume.spin.setValue(-12)
    au.pan.set_value(0)
    au.pan.spin.setValue(-50)
    au.fade_in.spin.setValue(0.4)
    au.mute.setChecked(True)
    au.kf_btns["volume"][1].click()
    aud = [edit.find_clip(ws.seq, u)[1] for u in ins.audio_uids]
    assert all(x.props.get("muted") for x in aud) and aud[0].props["pan"] == -0.5
    n = doc.undo_stack.count()
    assert ins.reset_tab() and doc.undo_stack.count() == n + 1
    for u in ins.audio_uids:
        x = edit.find_clip(ws.seq, u)[1]
        assert not set(au.KEYS) & set(x.props) and not KF.has_kf(x, "volume")
    doc.undo_stack.undo()
    assert edit.find_clip(ws.seq, ins.audio_uids[0])[1].props["pan"] == -0.5
    # Tekst – bez resetu (przycisk wyłączony)
    ws.actions_by_id["add_text"].trigger()
    assert ins.current_tab() == "text" and not ws.props_page.reset.isEnabled()
    ins.set_tab("video")
    assert ws.props_page.reset.isEnabled()
    w.project.mark_saved()


def test_speed_tab_slider_duration_and_reset_fixes_transition(qapp, tmp_path, clip3):
    w, ws = _ws(tmp_path, clip3)
    ins, seq = ws.inspector, ws.seq
    v = seq.tracks_of("video")[0]
    ws.doc.edit("Podziel", lambda: edit.split(seq, int(1.5 * S)))
    left, right = v.clips[0].uid, v.clips[1].uid
    ws.timeline.select([right])
    ws.show_properties("speed")
    sp = ins.p_speed
    assert ins.current_tab() == "speed"
    sp.speed.spin.setValue(2.0)                                    # pole „×” suwaka logarytmicznego
    c = edit.find_clip(seq, right)[1]
    span, frame = c.src_out - c.src_in, S // 30
    assert TM.speed(c) == pytest.approx(2.0) and abs(c.duration - span / 2) <= frame
    assert sp.speed.to_pos(1.0) == sp.speed.STEPS // 2               # 1× w środku skali (0,1×–10×)
    assert sp.speed.to_speed(0) == pytest.approx(TM.MIN_SPEED) and sp.speed.to_speed(sp.speed.STEPS) == TM.MAX_SPEED
    # czas trwania = zmiana prędkości (materiał ~1,5 s → 3 s ≈ 0,5×)
    sp.dur.setValue(3.0)
    c = edit.find_clip(seq, right)[1]
    assert TM.speed(c) == pytest.approx(span / (3 * S), abs=0.01) and abs(c.duration - 3 * S) <= frame
    # przejście na cięciu, potem Resetuj: prędkość 1×, przejście przycięte do krótszego klipu, długość osi spójna
    ws.apply_transition("dissolve", track_uid=v.uid, cut=int(1.5 * S))
    ws.doc.edit("dłuższe", lambda: edit.set_transition(seq, right, dur=int(2.8 * S)))
    long_dur = TR.trans_of(edit.find_clip(seq, right)[1])["dur"]
    ws.timeline.select([right])
    ws.show_properties("speed")
    n = ws.doc.undo_stack.count()
    assert ins.reset_tab() and ws.doc.undo_stack.count() == n + 1
    lc, rc = edit.find_clip(seq, left)[1], edit.find_clip(seq, right)[1]
    assert TM.speed(rc) == 1.0 and "len" not in rc.props and rc.duration == span
    t = TR.trans_of(rc)
    assert t is not None and t["dur"] <= TR.max_dur(lc, rc) < long_dur
    assert seq.duration == rc.end
    ws.doc.undo_stack.undo()
    assert TM.speed(edit.find_clip(seq, right)[1]) == pytest.approx(span / (3 * S), abs=0.01)
    w.project.mark_saved()


def test_audio_meter_follows_track_levels(qapp, tmp_path, clip3):
    w, ws = _ws(tmp_path, clip3)
    ins = ws.inspector
    a = ws.seq.tracks_of("audio")[0].clips[0]
    ws.timeline.select([a.uid])
    ws.show_properties("audio")
    track = edit.find_clip(ws.seq, a.uid)[0]
    ws.timeline.levels[track.uid] = [0.5, 0.25]
    ws._update_meters()
    m = ins.p_audio.meter
    assert m.peak > 0 or m.rms > 0 or ws.timeline.levels[track.uid][0] == 0      # set_levels mógł je zbić
    ins.p_audio.meter.set_levels(0.5, 0.25)
    assert ins.p_audio.meter.frac(1.0) == 1.0 and 0 < ins.p_audio.meter.frac(0.5) < 1
    ins.p_audio.meter.grab()
    w.project.mark_saved()


def test_wheel_does_not_change_fields_on_new_tabs(qapp, tmp_path, clip3):
    from tests.test_wheel_guard import _wheel
    w, ws = _ws(tmp_path, clip3)
    ins = ws.inspector
    v = ws.seq.tracks_of("video")[0].clips[0]
    ws.timeline.select([v.uid])
    ws.show_properties()
    before = ws.seq.to_dict()
    n = ws.doc.undo_stack.count()
    for key, widgets in (("audio", (ins.p_audio.pan.dial, ins.p_audio.pan.spin, ins.p_audio.volume.slider,
                                    ins.p_audio.fade_in.slider, ins.p_audio.denoise.slider)),
                         ("speed", (ins.p_speed.speed.slider, ins.p_speed.speed.spin, ins.p_speed.dur)),
                         ("color", tuple(s.slider for s in ins.p_color.sliders.values())[:3]),
                         ("video", (ins.p_video.crop[0], ins.p_video.dim.slider))):
        ins.set_tab(key)
        QApplication.processEvents()
        ws.timeline.setFocus()
        for wd in widgets:
            _wheel(wd)
            _wheel(wd, 120)
    QApplication.processEvents()
    assert ws.doc.undo_stack.count() == n and ws.seq.to_dict() == before
    w.project.mark_saved()


def test_all_tabs_have_tips(qapp, tmp_path, clip3):
    from tests.test_ui import _all_buttons_without_tip
    w, ws = _ws(tmp_path, clip3)
    ins = ws.inspector
    v = ws.seq.tracks_of("video")[0].clips[0]
    ws.timeline.select([v.uid])
    ws.apply_effect("chroma", [v.uid])                    # parametry kluczowania (przyciski kolorów)
    ws.show_properties()
    for key in ins.tab_keys():
        ins.set_tab(key)
        QApplication.processEvents()
        assert _all_buttons_without_tip(ws.props_page) == [], key
    ws.actions_by_id["add_text"].trigger()
    assert _all_buttons_without_tip(ws.props_page) == []
    w.project.mark_saved()


# ---------------------------------------------------------------- pola efektu przeżywają własne zdarzenia

def _fx_ws(tmp_path, clip, *kinds):
    """Okno z klipem i efektami; ``get(i, klucz)`` – wartość w dokumencie."""
    w, ws = _ws(tmp_path, clip)
    w.show()
    uid = ws.seq.tracks_of("video")[0].clips[0].uid
    ws.timeline.select([uid])
    for k in kinds:
        ws.apply_effect(k, [uid])
    ws.show_properties("fx")
    QApplication.processEvents()

    def get(i, key):
        return VFX.fx_list(edit.find_clip(ws.seq, uid)[1])[i][key]
    return w, ws, ws.inspector.p_fx, get


def _handle(slider) -> QPoint:
    o = QStyleOptionSlider()
    slider.initStyleOption(o)
    return slider.style().subControlRect(QStyle.ComplexControl.CC_Slider, o, QStyle.SubControl.SC_SliderHandle,
                                         slider).center()


def test_fx_param_typing_keeps_field_alive(qapp, tmp_path, clip3):
    """Zmiana parametru przebudowywała zakładkę i usuwała pole w trakcie obsługi jego własnego klawisza –
    „access violation” (raport SHD-N-C0000005 z 2.3.7), a z wpisanego „42” zostawało „4”."""
    w, ws, fx, get = _fx_ws(tmp_path, clip3, "flash")
    n = ws.doc.undo_stack.count()
    spin = fx._param_widgets["amount"].spin
    spin.setFocus()
    spin.selectAll()
    for key in "42":
        QTest.keyClick(spin, key)
        assert isValid(spin) and fx._param_widgets["amount"].spin is spin
    assert get(0, "amount") == 42 and spin.value() == 42 and spin.hasFocus()
    assert ws.doc.undo_stack.count() == n + 1                    # jeden wpis cofania
    o = QStyleOptionSpinBox()                                    # strzałka pola: zegar powtarzania po zmianie
    spin.initStyleOption(o)
    up = spin.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, o, QStyle.SubControl.SC_SpinBoxUp, spin)
    QTest.mouseClick(spin, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, up.center())
    assert isValid(spin) and get(0, "amount") == 43
    # ułamek: odświeżenie po pierwszej cyfrze nie dopisuje zer w trakcie pisania
    dur = fx._param_widgets["dur"].spin
    dur.setFocus()
    dur.selectAll()
    for key in ("0", dur.locale().decimalPoint(), "5", "5"):
        QTest.keyClick(dur, key)
    assert get(0, "dur") == 0.55 and dur.value() == 0.55
    # cofnięcie i ponowienie – to samo pole z nową wartością
    ws.doc.undo_stack.undo()
    assert dur.value() == get(0, "dur") == 0.4
    ws.doc.undo_stack.undo()
    assert spin.value() == get(0, "amount") == 90
    ws.doc.undo_stack.redo()
    assert isValid(spin) and spin.value() == get(0, "amount") == 43
    w.project.mark_saved()


def test_fx_param_slider_drag_and_groove(qapp, tmp_path, clip3):
    w, ws, fx, get = _fx_ws(tmp_path, clip3, "glitch")
    sl = fx._param_widgets["amount"].slider
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    h, seen = _handle(sl), []
    QTest.mousePress(sl, left, none, h)
    for i in range(1, 6):                                        # suwak trzyma uchwyt przez całe przeciąganie
        QTest.mouseMove(sl, h - QPoint(8 * i, 0))
        QApplication.processEvents()
        assert isValid(sl) and sl.isSliderDown()
        seen.append(get(0, "amount"))
    QTest.mouseRelease(sl, left, none, h - QPoint(40, 0))
    assert seen == sorted(seen, reverse=True) and len(set(seen)) == 5
    before = get(0, "amount")
    QTest.mousePress(sl, left, none, QPoint(sl.width() - 3, sl.height() // 2))      # rowek: skok i zegar powtarzania
    assert isValid(sl) and get(0, "amount") > before
    QTest.mouseRelease(sl, left, none, QPoint(sl.width() - 3, sl.height() // 2))
    w.project.mark_saved()


def test_fx_buttons_and_list_survive_their_events(qapp, tmp_path, clip3):
    w, ws, fx, get = _fx_ws(tmp_path, clip3, "glitch", "chroma")
    fx.list.setCurrentRow(0)
    kb = fx._kf_btn
    QTest.mouseClick(kb, Qt.MouseButton.LeftButton)
    assert isValid(kb) and fx._kf_btn is kb and kb.isChecked()
    item = fx.list.item(0)
    item.setCheckState(Qt.CheckState.Unchecked)
    assert get(0, "on") is False and fx.list.item(0) is item
    ws.doc.undo_stack.undo()
    assert item.checkState() == Qt.CheckState.Checked
    fx.list.setCurrentRow(1)                                     # „Zielone tło” – kolor w tym samym polu
    col = fx._param_widgets["color"]
    fx._set_param("color", "#0047bb")
    assert fx._param_widgets["color"] is col and isValid(col) and col.color() == get(1, "color") == "#0047bb"
    w.project.mark_saved()


def test_fx_rebuild_inside_field_event_is_deferred(qapp, tmp_path, clip3):
    """Zmiana, która naprawdę wymienia pola (tu: inny efekt), też nie usuwa ich w trakcie zdarzenia."""
    w, ws, fx, get = _fx_ws(tmp_path, clip3, "glitch", "shake")
    fx.list.setCurrentRow(0)
    old = fx._param_widgets["amount"]
    alive = []

    def swap(_v):
        fx.list.setCurrentRow(1)
        alive.append(isValid(old.spin))
    old.value_changed.connect(swap)
    old.spin.setFocus()
    old.spin.selectAll()
    QTest.keyClick(old.spin, "7")
    assert alive == [True]
    QApplication.processEvents()
    qapp.sendPostedEvents(None, 52)                              # QEvent.DeferredDelete
    assert not isValid(old) and set(fx._param_widgets) == {"amount", "speed"}
    assert fx._param_widgets["amount"].value() == get(1, "amount") == 50
    w.project.mark_saved()
