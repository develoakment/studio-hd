"""Strzałka odręczna: pisak rodzaju „arrow” – ogon rysowany ręcznie, grot dokleja się sam na końcu."""
import math

from PySide6.QtCore import QPointF, QSettings, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest

from studio_hd.canvas.items import StrokeItem, item_from_dict
from studio_hd.canvas.items.stroke import HEAD_WIDTH, arrow_parts, head_length


def _tip_and_dir(poly):
    tip = poly.at(0)
    base = (poly.at(1) + poly.at(2)) / 2
    d = tip - base
    n = math.hypot(d.x(), d.y())
    return tip, (d.x() / n, d.y() / n), n


def _render(item) -> QImage:
    r = item.boundingRect()
    img = QImage(int(r.width()) + 2, int(r.height()) + 2, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.translate(-r.x(), -r.y())
    item.paint(p, None)
    p.end()
    return img


def _alpha(img, item, x, y) -> int:
    r = item.boundingRect()
    return QColor(img.pixelColor(int(x - r.x()), int(y - r.y()))).alpha()


# ------------------------------------------------------------------ geometria
def test_head_points_along_the_end_of_the_line(qapp):
    pts = [[10.0 + i * 10, 50.0] for i in range(21)]          # poziomo w prawo, koniec w (210, 50)
    _shaft, heads = arrow_parts(pts, 8)
    assert len(heads) == 1
    tip, (dx, dy), n = _tip_and_dir(heads[0])
    assert (tip.x(), tip.y()) == (210, 50)
    assert dx > 0.99 and abs(dy) < 0.01
    assert math.isclose(n, head_length(8), rel_tol=0.01)


def test_curved_tail_head_follows_last_direction(qapp):
    """Ogon w kształcie litery L (w dół, potem w prawo) – grot patrzy w prawo, nie po przekątnej całej linii."""
    pts = [[20.0, 20.0 + i * 10] for i in range(20)] + [[20.0 + i * 10, 210.0] for i in range(1, 25)]
    _shaft, heads = arrow_parts(pts, 6)
    _tip, (dx, dy), _n = _tip_and_dir(heads[0])
    assert dx > 0.99 and abs(dy) < 0.05


def test_both_heads_and_short_line(qapp):
    pts = [[0.0, 0.0], [100.0, 0.0], [200.0, 0.0]]
    _s, heads = arrow_parts(pts, 8, heads="both")
    assert len(heads) == 2
    (t1, d1, _), (t2, d2, _) = _tip_and_dir(heads[0]), _tip_and_dir(heads[1])
    assert (t1.x(), t2.x()) == (200, 0) and d1[0] > 0.99 and d2[0] < -0.99
    _s, heads = arrow_parts([[0.0, 0.0], [10.0, 0.0]], 20)    # kreska krótsza niż grot – grot się zmniejsza
    _t, _d, n = _tip_and_dir(heads[0])
    assert n <= 9.01
    assert arrow_parts([[5.0, 5.0], [5.0, 5.0]], 8)[1] == []  # bez kierunku – bez grota


def test_head_size_scales_with_width_and_setting(qapp):
    assert head_length(20) == 2 * head_length(10)
    assert head_length(20, 200) == 2 * head_length(20)
    assert head_length(1) == 14.0                              # cienka linia ma czytelny grot


# ------------------------------------------------------------------ element płótna
def _arrow_item(**props):
    pts = [QPointF(100 + i * 8, 300 - math.sin(i / 6) * 60) for i in range(40)]
    return StrokeItem.from_scene_points(pts, {"color": "#ff0000", "width": 10, "kind": "arrow", **props})


def test_item_box_contains_head_and_renders_it(qapp):
    item = _arrow_item()
    p = item.props
    _shaft, heads = arrow_parts(p["points"], p["width"])
    br = heads[0].boundingRect()
    assert item.local_rect().contains(br)                    # ramka elementu obejmuje cały grot
    assert item.content_margin() >= head_length(10) * HEAD_WIDTH
    img = _render(item)
    tip, (dx, dy), n = _tip_and_dir(heads[0])
    inside = tip - QPointF(dx, dy) * n * 0.7                   # w środku grota, z boku trzonu
    side = inside + QPointF(-dy, dx) * (p["width"] * 0.5 + 4)
    assert _alpha(img, item, inside.x(), inside.y()) > 200
    assert _alpha(img, item, side.x(), side.y()) > 200         # grot szerszy niż sama linia
    assert item.shape().contains(inside)                       # klik w grot zaznacza strzałkę


def test_arrow_round_trip_and_switch_kind(qapp):
    item = _arrow_item(heads="both", head_size=150)
    copy = item_from_dict(item.to_dict())
    assert copy.props["kind"] == "arrow" and copy.props["heads"] == "both" and copy.props["head_size"] == 150
    pen = StrokeItem({"points": [[10, 10], [200, 10]], "width": 8}, 220, 30)
    assert pen.content_margin() == 0
    pen.set_prop("kind", "arrow")                              # zmiana rodzaju we Właściwościach
    assert pen.content_margin() > 0 and pen.boundingRect().height() > 30
    assert StrokeItem({"points": [[0, 0], [9, 9]]}, 10, 10).props["heads"] == "end"   # stare projekty


def test_arrow_in_video_element(qapp):
    from studio_hd.video.elements import ElementRenderer, element_from_items
    data = element_from_items([_arrow_item()])
    img, _mx, _my = ElementRenderer().render(data, data["w"], data["h"])
    assert not img.isNull()
    assert any(img.pixelColor(x, y).alpha() > 200 for x in range(0, img.width(), 3) for y in range(0, img.height(), 3))


# ------------------------------------------------------------------ interfejs (prawdziwe ruchy myszą)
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


def test_draw_arrow_with_pen_tool(qapp, tmp_path):
    w = _window(tmp_path)
    w.view.set_tool("pen")
    w.view.pen_props["kind"] = "arrow"
    w._build_options("pen")
    vp = w.view.viewport()
    pts = [w.view.mapFromScene(QPointF(200 + i * 20, 300 + i * 6)) for i in range(25)]
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pts[0])
    for pt in pts[1:]:
        QTest.mouseMove(vp, pt)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pts[-1])
    arrows = [it for it in w.scene.design_items() if isinstance(it, StrokeItem)]
    assert len(arrows) == 1 and arrows[0].props["kind"] == "arrow"
    _s, heads = arrow_parts(arrows[0].props["points"], arrows[0].props["width"])
    _t, (dx, dy), _n = _tip_and_dir(heads[0])
    assert dx > 0.9 and dy > 0                                # grot w kierunku ruchu ręki
    # samo kliknięcie nie tworzy strzałki
    QTest.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pts[3])
    assert len([it for it in w.scene.design_items() if isinstance(it, StrokeItem)]) == 1
    w.project.mark_saved()
    w.close()


def test_arrow_saved_as_asset_goes_to_video(qapp, tmp_path):
    """Strzałka zapisana jako asset trafia do Biblioteki → Elementy w Wideo i wstawia się jako klip nakładki."""
    from PySide6.QtWidgets import QApplication
    from studio_hd.canvas.elements import build_element
    w = _window(tmp_path)
    aid = w.lib.add_element("Strzałka", build_element([_arrow_item()]))
    w.set_mode("video")
    ws = w.video
    QApplication.processEvents()
    clips = ws.insert_library_element(w.lib.get(aid), at=0)
    assert clips and clips[0].stream == "element"
    items = clips[0].props["element"]["items"]
    assert items[0]["type"] == "stroke" and items[0]["props"]["kind"] == "arrow"
    w.project.mark_saved()
    w.close()
