"""Animacje social media co X minut: plan chwil, rozkładanie na ścieżce „Social”, zastępowanie, usuwanie, okno."""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from studio_hd.video import cta as C
from studio_hd.video import cta_schedule as CS
from studio_hd.video.timeline import Sequence, s_to_ticks, ticks_to_s


def _seq(seconds: float) -> Sequence:
    seq = Sequence.create("Film")
    seq.insert_element({"w": 100, "h": 100, "items": []}, 0, s_to_ticks(seconds), seq.tracks[0], "Materiał")
    return seq


def test_plan_cycles_templates_and_respects_end():
    p = {"templates": ["button", "like", "bell"], "every_s": 300, "first_s": 60, "end_gap_s": 20}
    times = CS.plan(p, 20 * 60)
    assert [t for t, _ in times] == [60, 360, 660, 960]
    assert [tpl for _, tpl in times] == ["button", "like", "bell", "button"]
    assert CS.plan(p, 60) == []                                   # za krótki film
    last = CS.plan(dict(p, end_gap_s=0), 960 + C.TEMPLATES["button"].dur)
    assert last[-1][0] == 960
    n = CS.norm_pattern({"templates": ["nope"], "every_s": 1, "platform": "x", "lang": "zz"})
    assert n["templates"] == ["button"] and n["every_s"] == CS.MIN_EVERY_S and n["platform"] == "youtube"
    assert CS.format_time(65) == "1:05" and CS.format_time(3725) == "1:02:05"


def test_apply_replace_and_remove(qapp):
    seq = _seq(12 * 60)
    manual = seq.insert_element(C.element_data("like"), s_to_ticks(30), s_to_ticks(3), None, "ręczny")
    manual.props["cta"] = C.make_spec("like", "youtube")
    n_tracks = len(seq.tracks)
    p = {"templates": ["button", "card"], "platform": "tiktok", "lang": "en", "every_s": 240, "first_s": 30}
    new = CS.apply(seq, p)
    assert len(new) == 3 and len(seq.tracks) == n_tracks + 1
    track = next(t for t in seq.tracks if t.name == CS.TRACK_NAME)
    assert {c.uid for c in track.clips} == {c.uid for c in new}
    assert [round(ticks_to_s(c.start)) for c in new] == [30, 270, 510]
    specs = [c.props["cta"] for c in new]
    assert [s["template"] for s in specs] == ["button", "card", "button"]
    assert all(s["platform"] == "tiktok" and s["lang"] == "en" and s["text"] == "Follow" for s in specs)
    assert new[0].props["rect"] == pytest.approx(C.initial_rect("button", seq.width, seq.height))
    assert CS.current_pattern(seq)["every_s"] == 240
    # ponownie – zastępuje, na tej samej ścieżce; film się nie wydłuża przez rozłożone animacje
    new2 = CS.apply(seq, dict(p, every_s=360))
    assert len(new2) == 2 and len(CS.auto_clips(seq)) == 2 and len(seq.tracks) == n_tracks + 1
    assert CS.content_end(seq) == s_to_ticks(12 * 60)
    assert not CS.is_auto(manual)
    assert CS.remove_auto(seq) == 2 and len(seq.tracks) == n_tracks         # ścieżka „Social” znika
    assert any(c is manual for t in seq.tracks for c in t.clips)             # ręczna animacja zostaje


def test_workspace_schedule_undo_and_dialog(qapp, tmp_path):
    from studio_hd.ui.video.cta_schedule_dialog import SocialScheduleDialog, save_pattern, saved_pattern
    from tests.test_ui import _all_buttons_without_tip
    from tests.media_samples import make_video
    from tests.test_video_overlays import _video_window
    clip = make_video(tmp_path / "gra.mp4", seconds=2, fps=30, size=(320, 180))
    w, ws = _video_window(tmp_path, clip)
    ws.settings.setValue("social/youtube/name", "Mój kanał")
    seq = ws.seq
    seq.insert_element({"w": 10, "h": 10, "items": []}, 0, s_to_ticks(600), None, "długi")   # film 10 min
    n = ws.doc.undo_stack.count()
    new = ws.apply_social_schedule({"templates": ["card"], "platform": "youtube", "lang": "de",
                                    "every_s": 180, "first_s": 60})
    assert len(new) == 3 and ws.doc.undo_stack.count() == n + 1
    spec = new[0].props["cta"]
    assert spec["profile"]["name"] == "Mój kanał" and spec["text"] == "ABONNIEREN"
    ws.doc.undo_stack.undo()
    assert CS.auto_clips(ws.seq) == []
    ws.doc.undo_stack.redo()
    assert len(CS.auto_clips(ws.seq)) == 3
    assert ws.remove_social_schedule() == 3 and CS.auto_clips(ws.seq) == []
    # okno
    dlg = SocialScheduleDialog({"templates": ["button", "bell"], "every_s": 120, "first_s": 30, "lang": "en"},
                               600, existing=0)
    assert _all_buttons_without_tip(dlg) == [] and not dlg.b_remove.isEnabled()
    assert dlg.chosen_templates() == ["button", "bell"] and "5 " in dlg.preview.text()
    dlg.every.setValue(5.0)
    assert dlg.pattern()["every_s"] == 300 and dlg.pattern()["lang"] == "en"
    for i in range(dlg.templates.count()):
        dlg.templates.item(i).setCheckState(Qt.CheckState.Unchecked)
    assert not dlg.b_apply.isEnabled()
    dlg.templates.item(0).setCheckState(Qt.CheckState.Checked)
    dlg.first.setValue(20.0)                                     # pierwsza po 20 min – film 10 min
    assert not dlg.b_apply.isEnabled()
    save_pattern(ws.settings, dlg.pattern())
    assert saved_pattern(ws.settings)["first_s"] == 1200
    dlg.deleteLater()
    assert ws.social.b_schedule.toolTip()
    w.project.mark_saved()
    w.close()
