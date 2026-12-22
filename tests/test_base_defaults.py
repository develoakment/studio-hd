"""Ustawienia bazowe: miejsca animacji Social (16:9 / 9:16), domyślne Shortsy, layout bazowy nowych grafik."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from studio_hd.core import base_layout as BL
from studio_hd.core.layouts import builtin_layouts, save_user_layout
from studio_hd.video import cta as C
from studio_hd.video import cta_schedule as CS
from studio_hd.video import shorts_defaults as SDF
from studio_hd.video.timeline import Sequence, s_to_ticks
from tests.test_ui import _all_buttons_without_tip, _window


@pytest.fixture
def ini(tmp_path):
    return QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)


def _center(r):
    return r[0] + r[2] / 2, r[1] + r[3] / 2


# ---------------------------------------------------------------- miejsca bazowe
def test_base_rect_per_canvas(ini):
    assert C.base_rect(ini, "button", 1920, 1080) == C.initial_rect("button", 1920, 1080)
    C.save_place(ini, "landscape", "button", (0.25, 0.3, 0.2))
    C.save_place(ini, "portrait", "button", (0.5, 0.6, 0.8))
    r = C.base_rect(ini, "button", 1920, 1080)
    assert _center(r) == pytest.approx((480, 324)) and r[2] == pytest.approx(384)
    assert r[2] / r[3] == pytest.approx(760 / 220)                         # proporcje animacji
    assert C.base_rect(ini, "button", 3840, 2160) == pytest.approx([v * 2 for v in r])
    v = C.base_rect(ini, "button", 1080, 1920)
    assert _center(v) == pytest.approx((540, 1152)) and v[2] == pytest.approx(864)
    assert C.base_rect(ini, "like", 1920, 1080) == C.initial_rect("like", 1920, 1080)      # inna animacja – bez zmian
    ini.setValue(C.place_key("landscape", "button"), "śmieci")
    assert C.base_rect(ini, "button", 1920, 1080) == C.initial_rect("button", 1920, 1080)


def test_place_stays_in_frame():
    for tpl in C.TEMPLATES:
        for place in ((0, 0, 1), (1, 1, 0.3), (0.5, 0.5, 0)):
            for W, H in ((1920, 1080), (1080, 1920), (1000, 1000)):
                x, y, w, h = C.place_rect(place, tpl, W, H)
                assert x >= 0 and y >= 0 and x + w <= W + 1e-6 and y + h <= H + 1e-6 and w > 0


def test_schedule_uses_base_place(qapp, ini):
    C.save_place(ini, "portrait", "like", (0.8, 0.2, 0.3))
    seq = Sequence.create("Short", 1080, 1920)
    seq.insert_element({"w": 10, "h": 10, "items": []}, 0, s_to_ticks(120), seq.tracks[0], "x")
    new = CS.apply(seq, {"templates": ["like"], "every_s": 30, "first_s": 5}, None,
                   lambda t, w, h: C.base_rect(ini, t, w, h))
    assert len(new) > 1
    assert all(c.props["rect"] == pytest.approx(C.place_rect((0.8, 0.2, 0.3), "like", 1080, 1920)) for c in new)


def test_settings_place_editor(qapp, ini):
    from studio_hd.ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(ini)
    dlg.show_page("social", ("portrait", "card"))
    dlg.show()
    qapp.processEvents()
    ed = dlg.page("social").place
    assert ed.key() == ("portrait", "card") and ed.places == {} and not dlg.b_apply.isEnabled()
    v = ed.view
    f, r = v.frame(), v.item_rect()
    assert f.height() > f.width()
    # przeciągnięcie środka
    a = r.center().toPoint()
    b = QPoint(a.x(), int(f.y() + f.height() * 0.3))
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=a)
    QTest.mouseMove(v, b)
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=b)
    assert dlg.b_apply.isEnabled() and v.place[1] == pytest.approx(0.3, abs=0.01)
    assert v.place[2] == pytest.approx(C.default_place("portrait", "card")[2])
    # narożnik zmienia rozmiar, przeciwny stoi w miejscu
    r = v.item_rect()
    c = r.bottomRight().toPoint()
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=c)
    QTest.mouseMove(v, c - QPoint(40, 0))
    QTest.mouseMove(v, c - QPoint(60, 40))
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=c - QPoint(60, 40))
    r2 = v.item_rect()
    assert r2.width() < r.width() - 30 and r2.width() / r2.height() == pytest.approx(r.width() / r.height())
    assert (r2.x(), r2.y()) == pytest.approx((r.x(), r.y()), abs=0.01)
    ed.select("landscape", "button")
    assert ed.places.keys() == {("portrait", "card")} and not ed.b_reset.isEnabled()
    ed.w.setValue(20)
    ed.x.setValue(0)                                                  # przy krawędzi – animacja zostaje w kadrze
    assert ed.x.value() == pytest.approx(10)
    dlg.apply_now()
    assert C.load_place(ini, "landscape", "button")[0] == pytest.approx(0.1, abs=1e-3)
    assert C.load_place(ini, "portrait", "card") is not None and C.load_place(ini, "landscape", "card") is None
    ed.reset()
    dlg.apply_now()
    assert C.load_place(ini, "landscape", "button") is None
    dlg.restore_defaults(ask=False)
    dlg.apply_now()
    assert not [k for k in ini.allKeys() if k.startswith("social/place")]
    assert _all_buttons_without_tip(dlg) == []
    dlg.done(0)


def test_workspace_insert_and_links(qapp, tmp_path, monkeypatch):
    w = _window(tmp_path)
    w.set_mode("video")
    ws = w.video
    C.save_place(ws.settings, "landscape", "bell", (0.9, 0.1, 0.1))
    ws.insert_element({"w": 10, "h": 10, "items": []}, "długi", 0, seconds=300)
    c = ws.add_cta("bell", "youtube")
    clip = ws.selected_visual_clip()
    assert c and clip.props["rect"] == pytest.approx(C.place_rect((0.9, 0.1, 0.1), "bell", ws.seq.width,
                                                                  ws.seq.height))
    new = ws.apply_social_schedule({"templates": ["bell"], "every_s": 60, "first_s": 10})
    assert new and all(x.props["rect"] == pytest.approx(clip.props["rect"]) for x in new)
    seen = []
    monkeypatch.setattr(w, "settings_dialog", lambda page=None, focus=None: seen.append((page, focus)))
    ws.social.place_info.linkActivated.emit("#")
    ws.social_place_settings("bell")
    assert seen == [("social", ("landscape", None)), ("social", ("landscape", "bell"))]
    w.project.mark_saved()
    w.close()


# ---------------------------------------------------------------- Shortsy
def test_short_name_pattern():
    n = SDF.short_name
    assert n("", "Boss: gotowy?") == "Boss: gotowy?"                           # nazwa sekwencji – znaki zostają
    assert n("{źródło} – {highlight}", "Boss", "Odc. 5") == "Odc. 5 – Boss"
    assert n("{projekt} – {highlight} #{nr}", "Boss", project="", nr=3) == "Boss #3"
    assert n("{project} {source}", "Boss") == "Boss"                           # nic nie zostało – highlight


def test_shorts_settings_reach_dialog(qapp, ini):
    from studio_hd.ui.settings_dialog import SettingsDialog
    from studio_hd.ui.video.layout_dialog import VerticalDialog
    assert SDF.load(ini) == SDF.defaults()
    dlg = SettingsDialog(ini)
    dlg.show_page("video", "shorts")
    pg = dlg.page("video")
    assert pg.sh_template.currentData() == "titles" and not pg.sh_top_from_name.isChecked()
    dlg.apply_now()
    assert not [k for k in ini.allKeys() if k.startswith("shorts/")]           # domyślne nie są zapisywane
    pg.sh_top_from_name.setChecked(True)
    pg.sh_bottom.setText("")
    pg.sh_name.setText("Short {nr}: {highlight}")
    pg.sh_blur.setChecked(False)
    assert dlg.b_apply.isEnabled()
    dlg.apply_now()
    d = SDF.load(QSettings(ini.fileName(), QSettings.Format.IniFormat))
    assert d["top_from_name"] and d["bottom_text"] == "" and not d["blur_bg"]
    rs = [{"uid": "a", "name": "Boss", "start": 10.0, "end": 15.0, "nr": 4},
          {"uid": "b", "name": "Klucz", "start": 1.0, "end": 2.0, "nr": 2}]
    v = VerticalDialog("Film", ["YouTube klasyk"], ranges=rs[:1], duration_s=60, defaults=d)
    assert v.name.text() == "Short 4: Boss" and v.top.text() == "Boss" and v.bottom.text() == ""
    assert v.top_from_name.isChecked() and not v.blur_bg.isChecked()
    v2 = VerticalDialog("Film", ["YouTube klasyk"], ranges=rs, duration_s=60, defaults=d)
    assert v2.name.text() == "Short 2: Klucz + Boss" and v2.top.text() == "Klucz + Boss"
    assert [v2.auto_name(r) for r in rs] == ["Short 4: Boss", "Short 2: Klucz"]
    v3 = VerticalDialog("Film", ["YouTube klasyk"], defaults=d)                # cały film – bez highlightu
    assert v3.name.text() == "Film – Shorts" and v3.top.text() == "TYTUŁ" and v3.top.isEnabled()
    for x in (dlg, v, v2, v3):
        x.deleteLater()


def test_shorts_from_highlights_use_settings(qapp, tmp_path, monkeypatch):
    from studio_hd.ui.video import layout_dialog as LD
    w = _window(tmp_path)
    w.set_mode("video")
    ws = w.video
    ws.insert_element({"w": 10, "h": 10, "items": []}, "długi", 0, seconds=60)
    a = ws.add_highlight(s_to_ticks(5), s_to_ticks(10), "A")["uid"]
    b = ws.add_highlight(s_to_ticks(20), s_to_ticks(25), "B")["uid"]
    SDF.save(ws.settings, {"name_pattern": "{nr}. {highlight}", "top_from_name": True})
    calls = []
    monkeypatch.setattr(ws, "create_shorts", lambda uids, tpl, **kw: calls.append((uids, tpl, kw)) or [])
    monkeypatch.setattr(ws, "create_joined_short", lambda uids, tpl, **kw: calls.append((uids, tpl, kw)) or [])
    monkeypatch.setattr(LD.VerticalDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    ws.short_from_highlights([b])
    ws.short_from_highlights([a, b])
    monkeypatch.setattr(LD.VerticalDialog, "exec", lambda self: self._accept_all() or QDialog.DialogCode.Accepted)
    ws.short_from_highlights([b, a])
    one, joined, each = calls
    assert one[1] == "titles" and one[2]["names"] == ["2. B"] and one[2]["top_text"] is None
    assert joined[2]["name"] == "1. A + B" and joined[2]["top_text"] == "A + B"
    assert each[0] == [b, a] and each[2]["names"] == ["2. B", "1. A"]
    w.project.mark_saved()
    w.close()


# ---------------------------------------------------------------- layout bazowy
def _first(orientation):
    from studio_hd.core.formats import get_format
    return next(lt for lt in builtin_layouts() if get_format(lt["format"], lt["w"], lt["h"]).orientation == orientation)


def test_base_layout_scaled_and_missing(qapp, ini):
    lt = _first("landscape")
    assert BL.base_artboard(ini, "yt_thumb") is None and not BL.any_set(ini)
    ini.setValue(BL.key("landscape"), BL.layout_id(lt))
    ab = BL.base_artboard(ini, "yt_thumb", master=True)
    assert len(ab["items"]) == len(lt["items"]) and ab["is_master"] and ab["bg_color"] == lt["bg_color"]
    x = BL.base_artboard(ini, "x_post", name="Post")
    assert (x["w"], x["h"], x["format"], x["name"], x["is_master"]) == (1600, 900, "x_post", "Post", False)
    assert len(x["items"]) == len(lt["items"]) and "source_uid" not in x
    cu = BL.base_artboard(ini, "custom", 2000, 1000)
    assert (cu["w"], cu["h"], cu["format"]) == (2000, 1000, "custom")
    assert BL.base_artboard(ini, "tiktok") is None                             # inna orientacja – bez layoutu
    f = save_user_layout("Mój", dict(ab, items=ab["items"][:1]))
    from studio_hd.core.layouts import delete_user_layout, user_layouts
    lid = BL.layout_id(user_layouts()[0])
    ini.setValue(BL.key("landscape"), lid)
    assert len(BL.base_artboard(ini, "yt_thumb")["items"]) == 1
    delete_user_layout(f)
    assert BL.base_artboard(ini, "yt_thumb") is None                           # usunięty layout – pusta grafika


def test_base_layout_in_settings_and_new_graphics(qapp, tmp_path):
    from studio_hd.ui.base_layout_field import LayoutPicker
    from studio_hd.ui.dialogs import StartDialog
    from studio_hd.ui.settings_dialog import SettingsDialog
    w = _window(tmp_path)
    d0 = w.new_artboard(run=False)
    assert d0.use_base.isHidden() and len(d0.choice()) == 6
    pick = LayoutPicker("portrait", w)
    assert not pick.ok.isEnabled() and pick.gallery.list.count() > 0
    pick.gallery.list.setCurrentRow(0)
    lid = pick.layout_id()
    assert pick.ok.isEnabled() and BL.find(lid)["h"] > BL.find(lid)["w"]
    dlg = SettingsDialog(w.settings, w)
    dlg.page("graphics").base["portrait"].set_value(lid, True)
    assert dlg.b_apply.isEnabled()
    dlg.apply_now()
    assert w.settings.value(BL.key("portrait")) == lid
    d = w.new_artboard(run=False)
    d.formats.select("yt_thumb")
    assert d.use_base.isHidden() and d.bg.isEnabled()
    d.formats.select("tiktok")
    assert not d.use_base.isHidden() and not d.bg.isEnabled() and d.choice()[-1] is True
    n = len(BL.find(lid)["items"])
    assert len(w.apply_new_artboard(d.choice()).snapshot()["items"]) == n
    d.use_base.setChecked(False)
    assert len(d.choice()) == 6 and d.bg.isEnabled()
    assert not w.apply_new_artboard(d.choice()).snapshot()["items"]
    w.project.mark_saved()
    st = StartDialog([], [], w, settings=w.settings)
    assert not st.use_base.isHidden()
    w._handle_start("new", {"mode": "graphics", "format": "tiktok"})
    assert len(w.scene.snapshot()["items"]) == n and w.scene.is_master
    w._handle_start("new", {"mode": "graphics", "format": "tiktok", "base_layout": False})
    assert not w.scene.snapshot()["items"]
    st._go("graphics")
    st.use_base.setChecked(False)
    st._graphics_done("tiktok", 1080, 1920)
    assert st.payload == {"mode": "graphics", "format": "tiktok", "base_layout": False}
    w.project.mark_saved()
    w.close()
