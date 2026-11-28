"""Domyślna animacja wejścia / wyjścia nowych napisów (Właściwości → Animacja, Ustawienia → Tryb Wideo)."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QSettings

from studio_hd.ui.video.visuals import default_anim, default_anims, set_default_anim
from studio_hd.video import edit
from studio_hd.video import presets as P
from studio_hd.video import script as SC
from studio_hd.video.timeline import Clip, frame_ticks, s_to_ticks

S = s_to_ticks(1)


def _settings(tmp_path):
    return QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)


def test_settings_readers_and_apply(tmp_path):
    s = _settings(tmp_path)
    assert default_anim(s, "in") is None and default_anims(s, 30) == {}
    set_default_anim(s, "in", "pop", 0.5)
    set_default_anim(s, "out", "slide")                               # 0 s = długość presetu
    assert default_anim(s, "in") == ("pop", 0.5)
    assert default_anim(s, "out") == ("slide", P.PRESETS["slide"].dur_s)
    ft = frame_ticks(30)
    d = default_anims(s, 30)
    assert d["in"] == ("pop", 15 * ft) and d["out"][0] == "slide" and d["out"][1] % ft == 0
    s.setValue("video/anim_in", "shake")                              # preset tylko „w trakcie” – pomijany
    s.setValue("video/anim_out", "nie-ma")
    assert default_anim(s, "in") is None and default_anim(s, "out") is None
    set_default_anim(s, "in", None, 3)
    assert s.value("video/anim_in") == "" and float(s.value("video/anim_in_dur")) == 0
    c = Clip(uid="c", media="", start=0, src_in=0, src_out=S, stream="element")
    P.apply_anims(c, {"in": ("pop", 9), "out": ("slide", 0), "loop": ("shake", 1)})
    assert c.props == {"anim_in": {"preset": "pop", "dur": 9},
                       "anim_out": {"preset": "slide", "dur": P.default_dur("slide")}}
    P.apply_anims(c, None)
    assert len(c.props) == 2


def test_insert_line_with_anims(qapp):
    from tests.test_video_script import _seq
    seq, pool = _seq()
    c = SC.insert_line(seq, 0, anims={"in": ("pop", 7)})
    assert c.props["anim_in"] == {"preset": "pop", "dur": 7} and "anim_out" not in c.props
    blocks, errs = SC.parse("## 1\nraz\n\n## 2\ndwa\n")
    mapping = [c.uid]
    SC.apply(seq, pool, mapping, blocks, anims={"out": ("slide", 11)})
    new = [x for _t, x in edit.all_clips(seq) if SC.is_script(x) and x.uid != c.uid]
    assert len(new) == 1 and new[0].props["anim_out"] == {"preset": "slide", "dur": 11}
    assert "anim_out" not in c.props                                  # istniejący napis bez zmian


# ---------------------------------------------------------------- interfejs

@pytest.fixture
def clip4(tmp_path):
    from tests.media_samples import make_video
    return make_video(tmp_path / "gra.mp4", seconds=4, fps=30)


def _texts(ws):
    return {c.uid: c for _t, c in edit.all_clips(ws.seq) if SC.is_text(c)}


def _added(ws, before):
    new = [c for uid, c in _texts(ws).items() if uid not in before]
    assert len(new) == 1
    return new[0]


def test_ui_set_default_and_new_captions(qapp, tmp_path, clip4):
    from PySide6.QtGui import QGuiApplication
    from tests.test_video_clipboard import _vw
    w, ws = _vw(tmp_path, clip4)
    ft = frame_ticks(ws.seq.fps)
    # bez domyślnej – nowy napis bez animacji
    ws.add_text()
    first = _added(ws, set())
    assert not P.has_anim(first)
    # Właściwości → Animacja: Pop 0,5 s na wejściu, Slide na wyjściu → „Ustaw jako domyślną”
    ws.timeline.select([first.uid])
    ws.show_properties("anim")
    tab = ws.inspector.p_anim
    assert tab.def_label["in"].text() == "Domyślna dla nowych napisów: brak"
    tab.anim_tiles["in"]["pop"].click()
    tab.anim_dur["in"].set_frames(15)
    tab.def_btn["in"].click()
    tab.anim_tiles["out"]["slide"].click()
    tab.def_btn["out"].click()
    assert default_anim(ws.settings, "in") == ("pop", 0.5)
    assert default_anim(ws.settings, "out")[0] == "slide"
    assert tab.def_label["in"].text() == "Domyślna dla nowych napisów: Pop (wyskok) · 0.5 s"
    want_in = {"preset": "pop", "dur": 15 * ft}
    want_out = {"preset": "slide", "dur": round(P.default_dur("slide") / ft) * ft}
    # Ctrl+T
    before = set(_texts(ws))
    ws.add_text()
    c = _added(ws, before)
    assert c.props["anim_in"] == want_in and c.props["anim_out"] == want_out
    assert ws.doc.undo_stack.undoText() == "Dodaj element"
    w.undo()                                                          # jeden krok – napis znika razem z animacją
    assert set(_texts(ws)) == before
    # T / G scenariusza
    c = ws.add_script_line(1, at=2 * S)
    assert c.props["anim_in"] == want_in and c.props["anim_out"] == want_out
    # wklejony tekst
    QGuiApplication.clipboard().setText("Wklejony napis")
    before = set(_texts(ws))
    ws.timeline.setFocus()
    assert ws.paste(at=3 * S)
    c = _added(ws, before)
    assert c.props["anim_in"] == want_in
    # nowy blok z okna Scenariusz
    ws.show_script()
    win = ws.script_window
    win.text.setPlainText(win.text.toPlainText() + "\n## 2 · Narracja\nnowy\n")
    win.ask = lambda *_a: True
    before = set(_texts(ws))
    assert win.apply()
    c = _added(ws, before)
    assert c.props["anim_in"] == want_in and c.props["anim_out"] == want_out
    # „Brak” + „Ustaw jako domyślną” czyści domyślne wejście; już wstawione napisy bez zmian
    ws.timeline.select([first.uid])
    ws.show_properties("anim")
    tab.anim_tiles["in"][""].click()
    tab.def_btn["in"].click()
    assert default_anim(ws.settings, "in") is None
    before = set(_texts(ws))
    ws.add_text()
    c = _added(ws, before)
    assert "anim_in" not in c.props and c.props["anim_out"] == want_out
    assert edit.find_clip(ws.seq, first.uid)[1].props.get("anim_out") == want_out   # ręcznie ustawione wcześniej
    from tests.test_ui import _all_buttons_without_tip
    assert _all_buttons_without_tip(tab) == []
    w.project.mark_saved()
    ws.close()


def test_settings_page_shows_and_clears_default(qapp, tmp_path):
    from studio_hd.ui.settings_dialog import SettingsDialog
    from tests.test_settings_theme import _window
    w = _window(tmp_path)
    s = w.settings
    set_default_anim(s, "in", "pop", 0.5)
    dlg = SettingsDialog(s, w)
    page = dlg.page("video")
    dlg.load(s)
    assert page.anim["in"].currentData() == "pop" and page.anim_dur["in"].value() == pytest.approx(0.5)
    assert page.anim["out"].currentData() == "" and not page.anim_dur["out"].isEnabled()
    page.anim["out"].setCurrentIndex(page.anim["out"].findData("zoom_spin"))
    assert page.anim_dur["out"].isEnabled() and dlg.b_apply.isEnabled()
    page.anim["in"].setCurrentIndex(0)                                # Brak
    dlg.apply()
    assert default_anim(s, "in") is None
    assert default_anim(s, "out") == ("zoom_spin", P.PRESETS["zoom_spin"].dur_s)
    dlg.done(0)
