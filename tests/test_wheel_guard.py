"""Etap 12: kółko myszy nie zmienia pól bez fokusu, Layouty i narzędzia Grafiki schowane w Trybie Wideo."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QComboBox, QLineEdit, QScrollArea, QSlider, QSpinBox, QVBoxLayout,
                               QWidget)

from studio_hd.ui.widgets import SliderSpin
from studio_hd.ui.wheel_guard import install_wheel_guard


@pytest.fixture
def guard(qapp):
    return install_wheel_guard(qapp)


def _wheel(w: QWidget, dy: int = -120) -> None:
    pos = QPointF(w.width() / 2, w.height() / 2)
    gpos = QPointF(w.mapToGlobal(pos.toPoint()))
    ev = QWheelEvent(pos, gpos, QPoint(), QPoint(0, dy), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                     Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(w, ev)


def _panel():
    """Panel z przewijaniem: kilka pól jedno pod drugim, wyższy niż widok."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    body = QWidget()
    lay = QVBoxLayout(body)
    lay.addWidget(QLineEdit())                  # pierwsze pole – dostaje fokus przy pokazaniu okna
    spin = QSpinBox()
    spin.setRange(0, 100)
    spin.setValue(50)
    ss = SliderSpin(0, 100)
    ss.set_value(50)
    combo = QComboBox()
    combo.addItems(["a", "b", "c"])
    combo.setCurrentIndex(1)
    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setRange(0, 100)
    slider.setValue(50)
    for wd in (spin, ss, combo, slider):
        lay.addWidget(wd)
    lay.addSpacing(2000)
    area.setWidget(body)
    area.resize(300, 400)
    area.show()
    QApplication.processEvents()
    return area, spin, ss, combo, slider


def test_unfocused_fields_scroll_panel(guard):
    area, spin, ss, combo, slider = _panel()
    bar = area.verticalScrollBar()
    assert bar.maximum() > 0 and bar.value() == 0
    for wd, get in ((spin, spin.value), (ss.spin, ss.spin.value), (combo, combo.currentIndex),
                    (slider, slider.value), (ss.slider, ss.slider.value)):
        before, pos = get(), bar.value()
        _wheel(wd)
        assert get() == before, wd
        assert bar.value() > pos, wd                                    # panel się przewinął
        bar.setValue(0)
    # kółko nie daje fokusu (polityka zmieniona przy Polish)
    for wd in (spin, ss.spin, combo):
        assert wd.focusPolicy() != Qt.FocusPolicy.WheelFocus
    # pasek przewijania dalej działa kółkiem
    _wheel(bar)
    assert bar.value() > 0
    area.close()


def test_inner_line_edit_blocked(guard):
    area, spin, *_ = _panel()
    le = spin.findChild(QLineEdit)
    assert le is not None
    _wheel(le)
    assert spin.value() == 50
    area.close()


def test_focused_field_takes_wheel_and_click_on_background_clears(guard):
    area, spin, ss, combo, slider = _panel()
    area.activateWindow()
    spin.setFocus()
    QApplication.processEvents()
    _wheel(spin, 120)
    assert spin.value() == 51                                           # o jeden krok
    combo.setFocus()
    QApplication.processEvents()
    _wheel(combo, -120)
    assert combo.currentIndex() == 2
    slider.setFocus()
    QApplication.processEvents()
    _wheel(slider, 120)
    assert slider.value() != 50
    # klik w tło panelu zdejmuje fokus z pola – kółko znowu zablokowane
    body = area.widget()
    QTest.mouseClick(body, Qt.MouseButton.LeftButton, pos=QPoint(body.width() // 2, 330))
    assert body.window().focusWidget() is not slider
    v = slider.value()
    _wheel(slider, 120)
    assert slider.value() == v
    area.close()


def test_field_in_plain_dialog_swallows_wheel(guard):
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.addWidget(QLineEdit())
    spin = QSpinBox()
    spin.setValue(5)
    lay.addWidget(spin)
    w.show()
    QApplication.processEvents()
    _wheel(spin)
    assert spin.value() == 5
    w.close()


def test_graphics_properties_x_field_ignores_wheel(qapp, tmp_path):
    from tests.test_ui import _window
    w = _window(tmp_path)
    w.show()
    w.insert_shape("star")
    sc = w.scene
    it = sc.design_items()[0]
    sc.clearSelection()
    it.setSelected(True)
    QApplication.processEvents()
    x = w.props._geo["x"]
    pos = it.pos()
    n = sc.undo_stack.count()
    _wheel(x)
    _wheel(x)
    QApplication.processEvents()
    assert x.value() == pytest.approx(pos.x())
    assert it.pos() == pos and sc.undo_stack.count() == n
    w.project.mark_saved()


def test_video_inspector_scale_ignores_wheel(qapp, tmp_path):
    from tests.media_samples import make_video
    from tests.test_video_ui import _video_window
    clip = make_video(tmp_path / "gra.mp4", seconds=2, fps=30)
    w, ws, aid = _video_window(tmp_path, clip)
    ws.insert_asset(aid, at=0)
    vc = ws.seq.tracks_of("video")[0].clips[0]
    ws.timeline.select([vc.uid])
    ws.show_properties("video")
    QApplication.processEvents()
    ws.timeline.setFocus()
    props = dict(vc.props)
    n = ws.doc.undo_stack.count()
    for wd in (ws.inspector.p_video.scale.spin, ws.inspector.p_video.scale.slider, ws.inspector.p_video.x):
        _wheel(wd)
        _wheel(wd, 120)
    QApplication.processEvents()
    vc = ws.seq.tracks_of("video")[0].clips[0]
    assert vc.props == props and ws.doc.undo_stack.count() == n
    w.project.mark_saved()
    ws.close()


def test_video_mode_hides_layouts_and_graphics_tools(qapp, tmp_path, sample_images):
    w = _window_with_assets(tmp_path, sample_images)
    tabs, li = w.left_tabs, w.left_tabs.indexOf(w.layouts)
    tabs.setCurrentWidget(w.layouts)
    w.show()
    w.set_mode("video")
    assert not tabs.isTabVisible(li) and tabs.currentWidget() is w.assets
    for a in w.gfx_dock_toggles + w.gfx_tool_actions:
        assert not a.isVisible()
    assert not w.dock_left.isVisible() and not w.dock_left.toggleViewAction().isVisible()   # etap 15: bez doków
    # biblioteka bez palet i czcionek, filtr rodzaju też
    lib = w.assets
    kinds = {lib.lib.get(lib.list.item(i).data(Qt.ItemDataRole.UserRole)).kind for i in range(lib.list.count())}
    assert kinds and "palette" not in kinds
    view = lib.kind.view()
    hidden = {lib.kind.itemData(i) for i in range(lib.kind.count()) if view.isRowHidden(i)}
    assert hidden == {"palette", "font"} and not lib.palette_action.isVisible()
    w.set_mode("graphics")
    assert tabs.isTabVisible(li)
    for a in w.gfx_dock_toggles + w.gfx_tool_actions:
        assert a.isVisible()
    kinds = {lib.lib.get(lib.list.item(i).data(Qt.ItemDataRole.UserRole)).kind for i in range(lib.list.count())}
    assert "palette" in kinds and lib.palette_action.isVisible()
    assert not any(view.isRowHidden(i) for i in range(lib.kind.count()))
    # filtr „Palety” ustawiony w Grafice → w Wideo wraca do „Wszystko”
    lib.kind.setCurrentIndex(lib.kind.findData("palette"))
    w.set_mode("video")
    assert lib.kind.currentIndex() == 0
    w.set_mode("graphics")
    w.project.mark_saved()


def _window_with_assets(tmp_path, sample_images):
    from tests.test_ui import _window
    w = _window(tmp_path)
    w.assets.import_paths([sample_images[0]])
    w.lib.add_data("Paleta", "palette", {"colors": ["#ff0000", "#00ff00"]})
    w.assets.refresh()
    return w


def test_library_menu_in_video_mode(qapp, tmp_path, sample_images):
    w = _window_with_assets(tmp_path, sample_images)
    lib = w.assets
    img = next(a.id for a in lib.lib.search("") if a.kind not in ("palette", "font"))

    def texts():
        return [x.text() for x in lib._build_menu([img]).actions()]

    assert "Wstaw na płótno" in texts() and "Ustaw jako tło" in texts()
    w.set_mode("video")
    t = texts()
    assert "Wstaw na oś czasu" in t and "Ustaw jako tło" not in t and "Usuń tło (AI) → nowy asset" in t
    w.set_mode("graphics")
    w.project.mark_saved()
