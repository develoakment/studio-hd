"""Poprawki po 2.3.3: dwuklik na nazwie znacznika, klik w jeden z kilku zaznaczonych (oś czasu i płótno Grafiki),
zakładki sekwencji po wczytaniu projektu w Trybie Grafika, własny pasek tytułu okna."""
from __future__ import annotations

from fractions import Fraction

import pytest
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QLineEdit, QMainWindow, QMenuBar

from studio_hd.video import edit
from studio_hd.video.timeline import TICKS_PER_SECOND as S
from tests.media_samples import make_video


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("fixes") / "gra.mp4", seconds=3, fps=30, size=(320, 180))


# ---------------------------------------------------------------- znaczniki: dwuklik na nazwie
def test_marker_name_double_click_edits_in_place(qapp):
    from studio_hd.ui.video.markers_panel import C_COLOR, C_NAME, C_NOTE, MarkersPanel
    from studio_hd.video.document import SequenceDocument
    from studio_hd.video.timeline import MediaPool, Sequence
    seq = Sequence.create("S")
    edit.add_range(seq, S, 3 * S, name="Boss")
    doc = SequenceDocument(seq, MediaPool())
    panel = MarkersPanel()
    panel.set_document(doc)
    panel.resize(600, 300)
    panel.show()
    activated = []
    panel.range_activated.connect(activated.append)
    it = panel.tree.topLevelItem(0)
    panel._double(it, C_NAME)
    assert panel.tree.state() == QAbstractItemView.State.EditingState     # edytor nazwy w miejscu
    assert not activated                                                 # bez skoku i zakresu I/O
    editor = panel.tree.viewport().findChild(QLineEdit)
    assert editor is not None and editor.text() == "Boss"
    editor.setText("Boss 2")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QGuiApplication.processEvents()                                      # delegat zatwierdza w kolejce zdarzeń
    assert seq.markers[0]["name"] == "Boss 2" and doc.undo_stack.count() == 1
    panel._double(panel.tree.topLevelItem(0), C_NOTE)                    # notatka też dwuklikiem
    assert panel.tree.state() == QAbstractItemView.State.EditingState
    QTest.keyClick(panel.tree.viewport().findChild(QLineEdit), Qt.Key.Key_Escape)
    panel._double(panel.tree.topLevelItem(0), C_COLOR)                   # inne kolumny: skok + I/O jak dotąd
    assert activated == [seq.markers[0]["uid"]]
    panel.close()


# ---------------------------------------------------------------- oś czasu: klik w jeden z zaznaczonych
def _clip_point(tl, uid):
    tr_, c = edit.find_clip(tl.seq, uid)
    row = next(r for r in tl.rows() if r.track.uid == tr_.uid)
    return QPoint(int((tl.t_to_x(c.start) + tl.t_to_x(c.end)) / 2), int(tl.row_y(row) + row.h / 2))


def test_click_one_of_selected_clips_selects_only_it(qapp, tmp_path, clip3):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip3)
    ws.insert_asset(aid, at=0)
    ws.insert_asset(aid, at=3 * S)
    tl = ws.timeline
    tl.resize(1200, 400)
    tl.snapping = False
    tl.set_pps(100.0)
    tl.set_scroll_x(0)
    video = ws.seq.tracks[0].clips
    first, second = video[0], video[1]
    tl.select([first.uid, second.uid])
    both = set(tl.selection)
    assert {first.uid, second.uid} <= both
    one = edit.with_linked(ws.seq, [second.uid], tl.linked)
    p = _clip_point(tl, second.uid)
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert tl.selection == both                                          # wciśnięcie – jeszcze cała grupa
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert tl.selection == one                                           # puszczenie bez ruchu – tylko on
    assert ws.doc.undo_stack.count() == 2                                # klik nic nie zmienił w historii
    # przeciągnięcie zaznaczonej grupy nadal przesuwa całość
    tl.select([first.uid, second.uid])
    p = _clip_point(tl, first.uid)
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseMove(tl, p + QPoint(40, 0))
    QTest.mouseMove(tl, p + QPoint(100, 0))
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p + QPoint(100, 0))
    assert tl.selection == both
    starts = sorted(c.start for c in ws.seq.tracks[0].clips)
    assert abs(starts[0] - S) < S // 20 and abs(starts[1] - 4 * S) < S // 20
    # Ctrl+klik dalej odznacza jeden klip, zamiast zostawiać tylko go
    QTest.mouseClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier,
                     _clip_point(tl, second.uid))
    assert second.uid not in tl.selection and first.uid in tl.selection
    ws.close()


# ---------------------------------------------------------------- Grafika: klik w jeden z zaznaczonych
def test_canvas_click_one_of_selected_items_selects_only_it(qapp, tmp_path):
    from studio_hd.canvas.items import ShapeItem
    from tests.test_groups_elements import _shapes, _vp, _window
    w = _window(tmp_path)
    a, b = _shapes(w)
    c = ShapeItem({"fill": "#0000ff"}, 80, 80)
    c.setPos(900, 450)
    w.scene.add(c, select=False, commit="x")
    vp = w.view.viewport()
    for it in (a, b, c):
        it.setSelected(True)
    pos_a = a.pos()
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _vp(w, QPointF(550, 350)))
    assert w.scene.selected() == [b]
    assert a.pos() == pos_a
    # przeciągnięcie jednego z zaznaczonych przesuwa wszystkie i zostawia zaznaczenie
    for it in (a, b, c):
        it.setSelected(True)
    start = _vp(w, QPointF(300, 250))
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(vp, start + QPoint(20, 0))
    QTest.mouseMove(vp, start + QPoint(60, 0))
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + QPoint(60, 0))
    assert set(w.scene.selected()) == {a, b, c} and a.pos().x() > pos_a.x()
    # grupa: klik w element grupy zaznacza nadal całą grupę
    w.scene.clearSelection()
    a.setSelected(True)
    b.setSelected(True)
    w.toggle_group()
    c.setSelected(True)
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _vp(w, b.pos() + QPointF(50, 50)))                 # b po przesunięciu
    assert set(w.scene.selected()) == {a, b}
    w.project.mark_saved()
    w.close()


# ---------------------------------------------------------------- zakładki po wczytaniu projektu
def test_sequence_tabs_visible_after_loading_graphics_project(qapp, tmp_path, clip3):
    """Projekt zapisany w Trybie Grafika, potem Tryb Wideo: QTabBar wypełniony w ukrytym obszarze roboczym nie
    zgłaszał nowego rozmiaru – pasek zakładek miał 0 px wysokości („znikały wszystkie filmy”)."""
    from tests.test_video_ui import _video_window, _window
    w, ws, aid = _video_window(tmp_path, clip3)
    ws.insert_asset(aid, at=0)
    ws.new_sequence(values=("Short A", 1080, 1920, Fraction(60)))
    ws.new_sequence(values=("Film B", 1920, 1080, Fraction(60)))
    w.set_mode("graphics")
    path = str(tmp_path / "zakladki.shd")
    w.project.mode = "graphics"
    w.project.save(path)
    ws.close()
    w.close()
    w2 = _window(tmp_path / "w2")
    w2.resize(1400, 900)
    w2.show()
    w2.open_path(path)
    assert w2.mode == "graphics"
    w2.set_mode("video")
    QGuiApplication.processEvents()
    bar = w2.video.seq_tabs.bar
    assert bar.count() == 3
    assert bar.height() >= bar.sizeHint().height() > 0
    assert bar.width() >= bar.sizeHint().width()
    assert all(bar.tabRect(i).left() >= 0 for i in range(bar.count()))   # bez przewinięcia w lewo
    w2.video.close()
    w2.project.mark_saved()
    w2.close()


# ---------------------------------------------------------------- pasek tytułu
def test_window_title_uses_short_dash(qapp, tmp_path):
    from tests.test_video_ui import _window
    w = _window(tmp_path)
    w.project.path = str(tmp_path / "Odcinek 5.shd")
    w._update_title()
    assert w.windowTitle().endswith("Odcinek 5 – Studio-HD") and "—" not in w.windowTitle()
    assert w.title_bar is None                                   # offscreen: zwykły pasek menu
    assert isinstance(w.menuBar(), QMenuBar) and w.menuWidget() is w.menuBar()
    assert [a.text() for a in w.menuBar().actions()][:2] == ["Plik", "Edycja"]
    w.close()


def test_title_bar_widget(qapp, tmp_path):
    from studio_hd.ui import title_bar as TB
    from tests.test_ui import _all_buttons_without_tip
    win = QMainWindow()
    mb = QMenuBar()
    mb.addMenu("Plik")
    header, bar = TB.make_header(win, mb)
    win.setMenuWidget(header)
    win.setWindowTitle("• Odcinek – Studio-HD")
    win.resize(900, 500)
    win.show()
    QGuiApplication.processEvents()
    assert bar.title.text() == "• Odcinek – Studio-HD" and bar.height() == TB.BAR_H
    win.setWindowTitle("Odcinek – Studio-HD")
    assert bar.title.text() == "Odcinek – Studio-HD"
    assert mb.parent() is header and not _all_buttons_without_tip(bar)
    # trafienia: przyciski, ikona (menu systemowe), reszta paska – przeciąganie okna
    c = lambda wd: wd.geometry().center()                       # noqa: E731
    assert bar.caption_hit(c(bar.b_max)) == TB.HTMAXBUTTON
    assert bar.caption_hit(c(bar.b_min)) == TB.HTCLIENT == bar.caption_hit(c(bar.b_close))
    assert bar.caption_hit(c(bar.icon)) == TB.HTSYSMENU
    assert bar.caption_hit(QPoint(bar.width() // 2, 10)) == TB.HTCAPTION
    # przyciski działają też bez natywnej ramki
    bar.b_max.click()
    QGuiApplication.processEvents()
    assert win.isMaximized() and bar.b_max.maximized and "Przywróć" in bar.b_max.toolTip()
    bar.b_max.click()
    QGuiApplication.processEvents()
    assert not win.isMaximized() and not bar.b_max.maximized
    win.showFullScreen()
    QGuiApplication.processEvents()
    assert not bar.isVisible()                                   # pełny ekran – bez paska
    win.showNormal()
    QGuiApplication.processEvents()
    assert bar.isVisible()
    bar.b_max.set_nc(hover=True)
    assert bar.b_max.nc_hover
    for b in (bar.b_min, bar.b_max, bar.b_close):               # rysowanie (też z podświetleniem) nie wybucha
        assert not b.grab().isNull()
    win.close()


def test_title_bar_setting(qapp, tmp_path):
    from studio_hd.ui import title_bar as TB
    s = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    assert TB.enabled(s)                                         # domyślnie włączony
    s.setValue(TB.SETTING, False)
    assert not TB.enabled(s)
    assert not TB.supported()                                    # testy: platforma offscreen
    win = QMainWindow()
    mb = QMenuBar()
    assert TB.install(win, mb, s) is None and win.menuWidget() is mb
    assert not win.windowFlags() & Qt.WindowType.FramelessWindowHint
    win.close()
