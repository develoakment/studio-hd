"""Testy dymne interfejsu."""
from PySide6.QtCore import QPointF, QSettings

from studio_hd.canvas.items import ImageItem, ShapeItem, TextItem


def _window(tmp_path):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.core.assets_db import AssetLibrary
    from studio_hd.ui.main_window import MainWindow
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    w = MainWindow(settings=settings, library=AssetLibrary(tmp_path / "lib"))
    from studio_hd.core.project import Project, new_artboard_data
    w.set_project(Project("T", [new_artboard_data("yt_thumb", master=True)]))
    return w


def test_main_window_basic_flow(qapp, tmp_path, sample_images):
    w = _window(tmp_path)
    sc = w.scene
    w.insert_shape("star")
    w.insert_text("HELLO [WORLD]")
    ids = w.assets.import_paths([sample_images[0]])
    w.insert_asset(ids[0], QPointF(300, 300))
    assert {type(i) for i in sc.design_items()} == {ShapeItem, TextItem, ImageItem}
    n = len(sc.design_items())
    sc.clearSelection()
    sc.design_items()[0].setSelected(True)
    w.duplicate()
    assert len(sc.design_items()) == n + 1
    w.undo()
    assert len(sc.design_items()) == n
    w.redo()
    assert len(sc.design_items()) == n + 1
    w.select_all()
    w.align("left")
    w.toggle_group()
    assert len({i.props["group"] for i in sc.design_items()}) == 1
    w.project.mark_saved()
    w.close()


def test_properties_panel_edits_item(qapp, tmp_path):
    w = _window(tmp_path)
    w.insert_text("ABC")
    t = w.scene.selected()[0]
    w.props._apply("font_size", 150)
    w.props.flush()
    assert t.props["font_size"] == 150
    assert w.scene.undo_stack.count() >= 2
    w.project.mark_saved()
    w.close()


def test_layout_apply_and_variants(qapp, tmp_path, monkeypatch):
    from studio_hd.core.layouts import builtin_layouts
    from studio_hd.ui import main_window as mw
    w = _window(tmp_path)
    w.apply_layout(builtin_layouts()[0], "replace")
    assert len(w.scene.design_items()) == len(builtin_layouts()[0]["items"])

    class _Dlg:
        def __init__(self, *_a, **_k):
            pass

        def exec(self):
            return True

        def selected(self):
            return ["ig_reel", "ig_post"]

    monkeypatch.setattr(mw, "VariantsDialog", _Dlg)
    w.generate_variants()
    assert [s.format_key for s in w.project.scenes] == ["yt_thumb", "ig_reel", "ig_post"]
    w.project.mark_saved()
    w.close()


def test_selection_does_not_open_stray_windows(qapp, tmp_path, monkeypatch):
    """Regresja: przeklikiwanie sekcji/elementów nie może wyświetlać osobnych okien (np. pustego QWidget na środku)."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget
    from PySide6.QtWidgets import QMessageBox
    from studio_hd.core.layouts import builtin_layouts
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    w = _window(tmp_path)
    w.show()
    shown = []

    class _Spy(QObject):
        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow() and obj is not w:
                shown.append(type(obj).__name__)
            return False

    spy = _Spy()
    qapp.installEventFilter(spy)
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from studio_hd.ui.widgets import Collapsible
    vp = w.view.viewport()
    try:
        for layout in builtin_layouts():
            w.apply_layout(layout, "replace")
            w.view.fit_artboard()
            qapp.processEvents()
            for it in list(w.scene.design_items()):
                pt = w.view.mapFromScene(it.sceneBoundingRect().center())
                QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt)
                qapp.processEvents()
                for c in w.props.findChildren(Collapsible):
                    c.btn.click()
                    c.btn.click()
                qapp.processEvents()
            QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(5, 5))
            qapp.processEvents()
    finally:
        qapp.removeEventFilter(spy)
    assert shown == []
    w.project.mark_saved()
    w.close()


def _all_buttons_without_tip(root):
    from PySide6.QtWidgets import QAbstractButton, QDialogButtonBox, QTabBar
    from studio_hd.ui.tips import describe
    bad = []
    for b in root.findChildren(QAbstractButton):
        if isinstance(b.parent(), (QDialogButtonBox, QTabBar)) or b.objectName().startswith("qt_"):
            continue
        tip = describe(b)
        if not tip or ("<br>" not in tip and "<table" not in tip):
            bad.append((type(b).__name__, b.text(), b.toolTip()))
    return bad


def test_every_button_has_description(qapp, tmp_path, sample_images):
    """Każdy przycisk (okno, panele, paski narzędzi, dialogi) ma podpowiedź z opisem działania."""
    from PySide6.QtGui import QImage
    from studio_hd.canvas.items import SectionItem
    from studio_hd.ui import dialogs as D
    from studio_hd.ui.asset_browser import CollectionsDialog
    from studio_hd.ui.crash_dialog import CRASH, ERROR, PREVIOUS, STARTUP, CrashDialog
    w = _window(tmp_path)
    bad = _all_buttons_without_tip(w)
    for maker in (lambda: ShapeItem({}), lambda: TextItem({"text": "Hej"}),
                  lambda: ImageItem.from_file(sample_images[0], 300, 300), lambda: SectionItem({})):
        it = maker()
        w.scene.add(it, commit="x")
        w.scene.clearSelection()
        it.setSelected(True)
        qapp.processEvents()
        bad += _all_buttons_without_tip(w)
    for t in w.tool_actions:
        w.set_tool(t)
        bad += _all_buttons_without_tip(w)
    img = QImage(64, 36, QImage.Format.Format_ARGB32)
    for mk in (lambda: D.StartDialog([], [{"name": "x"}], w), lambda: D.VariantsDialog([], w), lambda: w.new_artboard(run=False),
               lambda: D.ExportDialog(w.project.scenes, w.scene, "T", "", w), lambda: D.FeedPreviewDialog(img, "yt_thumb", w),
               lambda: D.SettingsDialog(w.settings, w), lambda: D.BatchToolsDialog(w), lambda: D.EmojiDialog(w),
               lambda: CollectionsDialog(w.assets), lambda: D.SaveElementDialog("x", ["A"], "", 3, True, w),
               *(lambda m=m: CrashDialog(m, "SHD-E-1A2B3C", "x", "raport", str(tmp_path))   # okno błędu, każdy rodzaj
                 for m in (CRASH, ERROR, PREVIOUS, STARTUP))):
        d = mk()
        bad += _all_buttons_without_tip(d)
        d.deleteLater()
    assert not bad, sorted(set(bad))[:20]
    w.project.mark_saved()
    w.close()


def test_import_shows_progress_and_reports_failures(qapp, tmp_path, sample_images, monkeypatch):
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QMessageBox, QProgressDialog
    w = _window(tmp_path)
    bad = tmp_path / "broken.png"
    bad.write_bytes(b"nope")
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warnings.append(a[2])))
    shown = []

    class _Spy(QObject):
        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.Type.Show and isinstance(obj, QProgressDialog):
                shown.append(obj.windowTitle())
            return False

    spy = _Spy()
    qapp.installEventFilter(spy)
    try:
        ids = w.assets.import_paths([*sample_images, str(bad)])
    finally:
        qapp.removeEventFilter(spy)
    assert len(ids) == 2
    assert shown, "okno postępu powinno się pokazać przy imporcie kilku plików"
    assert warnings and "broken.png" in warnings[0]
    w.project.mark_saved()
    w.close()


def test_font_apply_to_selected_text(qapp, tmp_path):
    w = _window(tmp_path)
    t = TextItem({"text": "Hej"})
    w.scene.add(t, commit="x")
    t.setSelected(True)
    w.apply_font_family("Arial")
    assert t.props["font_family"] == "Arial"
    w.project.mark_saved()
    w.close()


def test_properties_panel_fits_dock(qapp, tmp_path, sample_images):
    """Panel właściwości nie może być szerszy niż dok (inaczej prawa krawędź jest ucinana)."""
    from studio_hd.canvas.items import SectionItem
    w = _window(tmp_path)
    w.resize(1500, 900)
    w.show()
    for maker in (lambda: ShapeItem({}), lambda: TextItem({"text": "Hej"}),
                  lambda: ImageItem.from_file(sample_images[0], 300, 300), lambda: SectionItem({})):
        it = maker()
        w.scene.add(it, commit="x")
        w.scene.clearSelection()
        it.setSelected(True)
        qapp.processEvents()
        need = w.props.widget().minimumSizeHint().width()
        assert need <= w.props.viewport().width(), (type(it).__name__, need, w.props.viewport().width())
    w.project.mark_saved()
    w.close()


def test_graphics_docks_are_a_setting(qapp, tmp_path):
    """Assety / Edycja / Warstwy: wybór użytkownika przetrwa nowy projekt, Tryb Wideo (także włączony przed
    pokazaniem okna – wtedy isVisible doków jest False) i ponowne otwarcie okna."""
    from studio_hd.core.assets_db import AssetLibrary
    from studio_hd.core.project import Project, new_artboard_data
    from studio_hd.ui.main_window import MainWindow
    w = _window(tmp_path)
    w.show()
    assert all(not d.isHidden() for d in w._docks())            # domyślnie wszystkie
    w.dock_layers.close()                                       # „x” na doku Warstwy
    w._handle_start("new", {"mode": "graphics", "format": "yt_thumb"})
    assert w.dock_layers.isHidden() and not w.dock_left.isHidden() and not w.dock_props.isHidden()
    w.set_mode("video")
    w.set_mode("graphics")
    assert w.dock_layers.isHidden() and not w.dock_props.isHidden()
    w.project.mark_saved()
    w.close()
    # nowe okno, start w Trybie Wideo przed show() (jak z okna powitalnego), potem Grafika
    w2 = MainWindow(settings=w.settings, library=AssetLibrary(tmp_path / "lib"))
    w2._handle_start("new", {"mode": "video", "seq": None, "name": "S"})
    w2.show()
    w2.set_mode("graphics")
    assert w2.dock_layers.isHidden() and not w2.dock_left.isHidden() and not w2.dock_props.isHidden()
    w2.dock_layers.toggleViewAction().trigger()                 # Widok → Warstwy z powrotem
    assert not w2.dock_layers.isHidden()
    w2.project.mark_saved()
    w2.video.close()
    w3 = MainWindow(settings=w.settings, library=AssetLibrary(tmp_path / "lib"))
    w3.set_project(Project("T", [new_artboard_data("yt_thumb", master=True)]))
    assert all(not d.isHidden() for d in w3._docks())
    w3.project.mark_saved()
