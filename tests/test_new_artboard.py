"""Etap 23: okno „Nowa grafika” – pusta, wariant z Mastera, kopia bieżącej, z layoutu."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from studio_hd.canvas.items import TextItem
from studio_hd.core.formats import FORMATS
from studio_hd.i18n import tr
from tests.test_ui import _all_buttons_without_tip, _window


def _done(w):
    w.project.mark_saved()
    w.close()


def test_unique_scene_name(qapp, tmp_path):
    w = _window(tmp_path)
    p = w.project
    first = p.scenes[0].name
    assert p.unique_scene_name("Inna") == "Inna"
    assert p.unique_scene_name(first) == f"{first} 2"
    p.scenes[0].name = "Post"
    w.apply_new_artboard(("blank", "custom", 500, 500, "Post 2", "#ffffff"))
    assert p.unique_scene_name("post") == "post 3"
    _done(w)


def test_blank_artboard(qapp, tmp_path):
    w = _window(tmp_path)
    master = w.project.master
    master.add(TextItem({"text": "Master"}), commit="x")
    before = master.snapshot()
    sc = w.apply_new_artboard(("blank", "ig_post", 1080, 1080, "", "#123456"))
    assert len(w.project.scenes) == 2 and w.project.scenes[-1] is sc
    assert w.scene is sc and w.tabs.currentIndex() == 1
    assert sc.format_key == "ig_post" and (sc.aw, sc.ah) == (FORMATS["ig_post"].w, FORMATS["ig_post"].h)
    assert not sc.design_items() and not sc.is_master and sc.bg_color == "#123456"
    assert sc.name == tr(FORMATS["ig_post"].name)
    assert master.snapshot() == before and master.is_master
    sc2 = w.apply_new_artboard(("blank", "ig_post", 1080, 1080, "", "#ffffff"))
    assert sc2.name == tr(FORMATS["ig_post"].name) + " 2"
    sc3 = w.apply_new_artboard(("blank", "custom", 800, 600, "Moja", "#ffffff"))
    assert (sc3.aw, sc3.ah, sc3.name) == (800, 600, "Moja")
    assert sc3.undo_stack in w.undo_group.stacks()
    _done(w)


def test_dialog_blank_page(qapp, tmp_path):
    w = _window(tmp_path)
    d = w.new_artboard(run=False)
    assert d.mode() == "blank"
    assert d.formats.value() == ("yt_thumb", 1280, 720)               # domyślnie format bieżącej grafiki
    assert d.name.text() == w.project.unique_scene_name(tr(FORMATS["yt_thumb"].name))
    assert d.name.text() != w.project.scenes[0].name
    QTest.mouseClick(d.formats.cards["ig_story"], Qt.MouseButton.LeftButton)
    assert d.formats.value()[0] == "ig_story"
    assert d.formats.cards["ig_story"].property("selected") and not d.formats.cards["yt_thumb"].property("selected")
    assert d.name.text() == tr(FORMATS["ig_story"].name)
    d.formats.cw.setValue(900)                                        # pole własnego rozmiaru zaznacza „własny”
    assert d.formats.value() == ("custom", 900, d.formats.ch.value())
    assert d.name.text().endswith(f"900×{d.formats.ch.value()}")
    d.name.setText("")
    QTest.keyClicks(d.name, "Druga miniatura")
    QTest.mouseClick(d.formats.cards["yt_thumb"], Qt.MouseButton.LeftButton)
    assert d.name.text() == "Druga miniatura"                         # wpisana nazwa nie znika
    d.bg.set_color("#ff0000")
    assert d.choice() == ("blank", "yt_thumb", 1280, 720, "Druga miniatura", "#ff0000")
    assert d.ok.isEnabled() and d.ok.text() == tr("Utwórz")
    QTest.mouseDClick(d.formats.cards["ig_post"], Qt.MouseButton.LeftButton)   # dwuklik = utwórz
    assert d.result() == d.DialogCode.Accepted
    assert w.settings.value("artboard/new_mode") == "blank"
    d.deleteLater()
    _done(w)


def test_variants_from_master(qapp, tmp_path):
    w = _window(tmp_path)
    w.project.master.add(TextItem({"text": "Tytuł"}), commit="x")
    d = w.new_artboard(run=False)
    d.set_mode("variants")
    assert d.ok.text() == tr("Generuj")
    for cb in d.variants.checks.values():
        cb.setChecked(False)
    assert not d.ok.isEnabled()
    d.variants.checks["ig_post"].setChecked(True)
    d.variants.checks["ig_reel"].setChecked(True)
    assert d.ok.isEnabled() and d.choice() == ("variants", ["ig_reel", "ig_post"])
    w.apply_new_artboard(d.choice())
    assert [s.format_key for s in w.project.scenes] == ["yt_thumb", "ig_reel", "ig_post"]
    reel = w.project.scenes[1]
    assert reel.design_items() and not reel.is_master
    d.deleteLater()
    # istniejący wariant – przeliczany (bez nowej zakładki), z wpisem cofania na jego stosie
    d2 = w.new_artboard(run=False)
    d2.set_mode("variants")
    assert tr("istnieje (zostanie przeliczony)") in d2.variants.checks["ig_reel"].text()
    n = reel.undo_stack.count()
    w.apply_new_artboard(("variants", ["ig_reel"]))
    assert len(w.project.scenes) == 3 and reel.undo_stack.count() == n + 1
    d2.deleteLater()
    _done(w)


def test_duplicate_current(qapp, tmp_path):
    w = _window(tmp_path)
    sc = w.scene
    sc.add(TextItem({"text": "A"}), commit="x")
    sc.add(TextItem({"text": "B"}), commit="x")
    d = w.new_artboard(run=False)
    d.set_mode("duplicate")
    assert d.ok.text() == tr("Duplikuj") and d.thumb.pixmap() is not None and not d.thumb.pixmap().isNull()
    assert d.choice() == ("duplicate", f"{sc.name} {tr('(kopia)')}")
    cp = w.apply_new_artboard(d.choice())
    assert cp is not sc and cp.uid != sc.uid and not cp.is_master and sc.is_master
    assert cp.name == f"{sc.name} {tr('(kopia)')}"
    assert sorted(i.props["text"] for i in cp.design_items()) == ["A", "B"]
    cp2 = w.apply_new_artboard(("duplicate", "Wersja B"))
    assert cp2.name == "Wersja B"
    d.deleteLater()
    _done(w)


def test_from_layout(qapp, tmp_path):
    w = _window(tmp_path)
    before = w.project.master.snapshot()
    d = w.new_artboard(run=False)
    d.set_mode("layout")
    assert d.ok.text() == tr("Utwórz z layoutu")
    assert not d.ok.isEnabled()                                       # nic nie zaznaczono
    d.gallery.list.setCurrentRow(0)
    assert d.ok.isEnabled()
    kind, lt = d.choice()
    assert kind == "layout" and lt is d.gallery.current_layout()
    sc = w.apply_new_artboard(d.choice())
    assert len(sc.design_items()) == len(lt["items"]) and not sc.is_master
    assert (sc.aw, sc.ah) == (lt["w"], lt["h"]) and sc.name == tr(lt["name"])
    assert w.project.master.snapshot() == before
    sc2 = w.apply_new_artboard(("layout", lt))
    assert sc2.name == tr(lt["name"]) + " 2"
    d.deleteLater()
    # dwuklik w galerii – wybór i zamknięcie okna
    d3 = w.new_artboard(run=False)
    d3.set_mode("layout")
    d3.gallery._emit(d3.gallery.list.item(1), "new")
    assert d3.result() == d3.DialogCode.Accepted and d3.choice()[1]["name"] == d3.gallery._layouts[1]["name"]
    assert w.settings.value("artboard/new_mode") == "layout"
    d3.deleteLater()
    _done(w)


def test_save_and_load_project_with_new_artboards(qapp, tmp_path):
    from studio_hd.core.project import Project
    w = _window(tmp_path)
    w.scene.add(TextItem({"text": "X"}), commit="x")
    w.apply_new_artboard(("blank", "ig_story", 1080, 1920, "Pusta", "#00ff00"))
    w.tabs.setCurrentIndex(0)
    w.apply_new_artboard(("duplicate", ""))
    path = w.project.save(str(tmp_path / "p.shd"))
    p = Project.load(path)
    assert [s.name for s in p.scenes] == [s.name for s in w.project.scenes]
    blank = p.scenes[1]
    assert (blank.format_key, blank.aw, blank.ah, blank.bg_color) == ("ig_story", 1080, 1920, "#00ff00")
    assert not blank.design_items() and p.scenes[0].is_master and not p.scenes[2].is_master
    assert [i.props["text"] for i in p.scenes[2].design_items()] == ["X"]
    _done(w)


def test_last_mode_remembered(qapp, tmp_path):
    w = _window(tmp_path)
    d = w.new_artboard(run=False)
    d.set_mode("duplicate")
    d.accept()
    d.deleteLater()
    d2 = w.new_artboard(run=False)
    assert d2.mode() == "duplicate"
    d2.set_mode("variants")
    d2.reject()                                                       # Anuluj nie zmienia zapamiętanej karty
    d2.deleteLater()
    assert w.new_artboard(run=False).mode() == "duplicate"
    w.settings.setValue("artboard/new_mode", "zle")
    assert w.new_artboard(run=False).mode() == "blank"
    _done(w)


def test_plus_button_menus_and_tips(qapp, tmp_path, monkeypatch):
    from studio_hd.ui import main_window as mw
    w = _window(tmp_path)
    assert w.add_artboard_btn.property("tip_key") == "Nowa grafika"

    class _Dlg:
        def __init__(self, *_a, **_k):
            pass

        def exec(self):
            return True

        def choice(self):
            return ("blank", "ig_post", 1080, 1080, "", "#ffffff")

    monkeypatch.setattr(mw, "NewArtboardDialog", _Dlg)
    w.add_artboard_btn.click()
    assert [s.format_key for s in w.project.scenes] == ["yt_thumb", "ig_post"]
    w.a_new_artboard.trigger()
    assert len(w.project.scenes) == 3
    formats_menu = next(m for m in w.gfx_menus if m.title() == tr("Formaty"))
    assert w.a_new_artboard in formats_menu.actions()
    monkeypatch.undo()
    d = w.new_artboard(run=False)
    for key in ("blank", "variants", "duplicate", "layout"):
        d.set_mode(key)
        qapp.processEvents()
    assert not _all_buttons_without_tip(d)
    d.deleteLater()
    _done(w)
