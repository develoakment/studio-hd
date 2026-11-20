"""Zaznaczanie wielu elementów, grupy, skalowanie zaznaczenia i zapisywanie zestawów jako assety."""
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest

from studio_hd.canvas.items import ImageItem, ShapeItem, TextItem


def _window(tmp_path):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.core.assets_db import AssetLibrary
    from studio_hd.core.project import Project, new_artboard_data
    from studio_hd.ui.main_window import MainWindow
    w = MainWindow(settings=QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat),
                   library=AssetLibrary(tmp_path / "lib"))
    w.set_project(Project("T", [new_artboard_data("yt_thumb", master=True)]))
    w.resize(1500, 900)
    w.show()
    w.view.fit_artboard()
    return w


def _shapes(w):
    a = ShapeItem({"fill": "#ff0000"}, 200, 100)
    a.setPos(200, 200)
    b = ShapeItem({"fill": "#00ff00"}, 100, 100)
    b.setPos(500, 300)
    for it in (a, b):
        w.scene.add(it, select=False, commit="x")
    return a, b


def _vp(w, scene_pt):
    return w.view.mapFromScene(scene_pt)


# ------------------------------------------------------------------ rdzeń
def test_scale_items_about_keeps_layout(qapp):
    from studio_hd.canvas.elements import scale_items_about, selection_bounds
    a = ShapeItem({}, 200, 100)
    a.setPos(100, 100)
    b = TextItem({"text": "Hej", "font_size": 80})
    b.setPos(400, 100)
    r0 = selection_bounds([a, b])
    fs = b.props["font_size"]
    scale_items_about([a, b], 0.5, r0.topLeft())
    r1 = selection_bounds([a, b])
    assert abs(r1.x() - r0.x()) < 1 and abs(r1.y() - r0.y()) < 1
    assert abs(a.w - 100) < 0.01 and abs(b.props["font_size"] - fs / 2) < 0.01
    assert abs(a.pos().x() - 100) < 1 and abs(b.pos().x() - 250) < 6


def test_element_roundtrip_copies_images(qapp, tmp_path, sample_images):
    from studio_hd.canvas.elements import build_element, instantiate_element
    from studio_hd.core.assets_db import AssetLibrary
    lib = AssetLibrary(tmp_path / "lib")
    img = ImageItem.from_file(sample_images[1], 300, 300)
    img.setPos(50, 60)
    t = TextItem({"text": "NOWOŚĆ"})
    t.setPos(80, 400)
    data = build_element([img, t], store_file=lib.store_file)
    assert len(data["items"]) == 2 and data["files"]
    assert Path(data["items"][0]["props"]["src"]).parent == lib.files
    assert len({d["props"]["group"] for d in data["items"]}) == 1      # zapisany jako jedna grupa
    aid = lib.add_element("Odznaka", data, tags=["intro"], collection="Elementy")
    assert lib.get(aid).kind == "element" and lib.collection_counts() == {"Elementy": 1}
    lib.cleanup_orphans()
    assert all(Path(f).exists() for f in data["files"])              # pliki elementu nie są sprzątane
    items = instantiate_element(lib.get(aid).json, QPointF(500, 500), 200, 200)
    groups = {i.props["group"] for i in items}
    assert len(groups) == 1 and groups != {d["props"]["group"] for d in data["items"]}  # nowa grupa
    from studio_hd.canvas.elements import selection_bounds
    r = selection_bounds(items)
    assert r.width() <= 205 and r.height() <= 205                  # dopasowane do limitu
    assert abs(r.center().x() - 500) < 2 and abs(r.center().y() - 500) < 2


# ------------------------------------------------------------------ interfejs (prawdziwe kliknięcia)
def test_rubber_band_group_and_ctrl_click(qapp, tmp_path):
    w = _window(tmp_path)
    a, b = _shapes(w)
    vp = w.view.viewport()
    start, end = _vp(w, QPointF(150, 150)), _vp(w, QPointF(700, 500))
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(vp, end)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
    assert set(w.scene.selected()) == {a, b}
    w.toggle_group()
    assert a.props["group"] and a.props["group"] == b.props["group"]
    w.scene.clearSelection()
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _vp(w, QPointF(300, 250)))
    assert set(w.scene.selected()) == {a, b}                       # klik zaznacza całą grupę
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, _vp(w, QPointF(550, 350)))
    assert w.scene.selected() == [b]                               # Alt+klik – sam element z grupy
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(3, 3))
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, _vp(w, QPointF(300, 250)))
    assert set(w.scene.selected()) == {a, b}
    w.project.mark_saved()
    w.close()


def test_ctrl_click_adds_and_removes(qapp, tmp_path):
    w = _window(tmp_path)
    a, b = _shapes(w)
    c = ShapeItem({"fill": "#0000ff"}, 80, 80)
    c.setPos(900, 450)
    w.scene.add(c, select=False, commit="x")
    vp = w.view.viewport()
    ctrl = Qt.KeyboardModifier.ControlModifier
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _vp(w, QPointF(300, 250)))
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, ctrl, _vp(w, QPointF(550, 350)))
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, ctrl, _vp(w, QPointF(940, 490)))
    assert set(w.scene.selected()) == {a, b, c}                    # Ctrl+klik dodaje
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, ctrl, _vp(w, QPointF(550, 350)))
    assert set(w.scene.selected()) == {a, c}                       # ponowny Ctrl+klik usuwa
    # Ctrl + ramka dodaje obszar do zaznaczenia
    w.scene.clearSelection()
    c.setSelected(True)
    start, end = _vp(w, QPointF(150, 150)), _vp(w, QPointF(420, 330))
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, ctrl, start)
    QTest.mouseMove(vp, end)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, ctrl, end)
    assert set(w.scene.selected()) == {a, c}
    # grupę Ctrl+klik dodaje w całości
    w.scene.clearSelection()
    a.setSelected(True)
    b.setSelected(True)
    w.toggle_group()
    w.scene.clearSelection()
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _vp(w, QPointF(940, 490)))
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, ctrl, _vp(w, QPointF(300, 250)))
    assert set(w.scene.selected()) == {a, b, c}
    w.project.mark_saved()
    w.close()


def test_multi_selection_corner_scales_all(qapp, tmp_path):
    from studio_hd.canvas.elements import selection_bounds
    w = _window(tmp_path)
    a, b = _shapes(w)
    a.setSelected(True)
    b.setSelected(True)
    r0 = selection_bounds([a, b])
    vp = w.view.viewport()
    p0 = _vp(w, r0.bottomRight())
    assert w.view.multi_handle_at(w.view.mapToScene(p0)) == "br"
    p1 = _vp(w, QPointF(r0.x() + r0.width() * 2, r0.y() + r0.height() * 2))
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
    QTest.mouseMove(vp, p1)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)
    r1 = selection_bounds([a, b])
    assert abs(r1.width() / r0.width() - 2) < 0.05
    assert abs(r1.x() - r0.x()) < 2 and abs(r1.y() - r0.y()) < 2   # lewy górny róg w miejscu
    assert abs(a.w - 400) < 10
    w.undo()
    assert abs(selection_bounds([w.scene.item_by_uid(a.uid), w.scene.item_by_uid(b.uid)]).width() - r0.width()) < 1
    w.project.mark_saved()
    w.close()


def test_save_selection_as_asset_and_insert_elsewhere(qapp, tmp_path, sample_images, monkeypatch):
    from studio_hd.canvas.elements import selection_bounds
    from studio_hd.core.reformat import reformat_artboard
    from studio_hd.ui import main_window as mw
    w = _window(tmp_path)
    a, b = _shapes(w)
    img = ImageItem.from_file(sample_images[1], 300, 300)
    img.setPos(800, 100)
    w.scene.add(img, select=False, commit="x")
    for it in (a, b, img):
        it.setSelected(True)

    class _Dlg:
        def __init__(self, name, cols, coll, count, can_group, parent=None):
            assert count == 3 and can_group

        def exec(self):
            return True

        def values(self):
            return "Mój zestaw", "Zestawy", ["intro"], True

    monkeypatch.setattr(mw, "SaveElementDialog", _Dlg)
    aid = w.save_selection_as_asset()
    asset = w.lib.get(aid)
    assert asset.kind == "element" and asset.collection == "Zestawy"
    assert Path(w.lib.thumb_path(aid)).exists()
    assert len({i.props["group"] for i in (a, b, img)}) == 1        # zgrupowane też na płótnie
    # wstawienie w innym formacie (pionowa rolka) – element mieści się w artboardzie
    sc = w.project.add_scene(reformat_artboard(w.project.master.snapshot(), "ig_reel"))
    w._wire_scene(sc)
    w._rebuild_tabs()
    w.tabs.setCurrentIndex(w.project.scenes.index(sc))
    before = len(sc.design_items())
    items = w.insert_element(aid)
    assert len(sc.design_items()) == before + 3
    r = selection_bounds(items)
    assert r.width() <= sc.aw * 0.9 + 1
    assert set(sc.selected()) == set(items)
    # z biblioteki przez dwuklik/aktywację
    w.insert_asset(aid)
    assert len(sc.design_items()) == before + 6
    w.project.mark_saved()
    w.close()
