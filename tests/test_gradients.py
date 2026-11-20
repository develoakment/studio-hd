"""Gradienty / tęcze w kolorach elementów (obrysy, wypełnienia, naklejki)."""
import numpy as np
from PIL import Image, ImageDraw
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from studio_hd.canvas.items import ImageItem, ShapeItem, StrokeItem, TextItem
from studio_hd.core.filters import sticker_outline
from studio_hd.core.imaging import qimage_to_pil
from studio_hd.core.paint import (GRADIENT_PRESETS, expanded_stops, make_gradient_brush, normalize, preset_spec,
                                  reversed_spec)


def _render(item) -> Image.Image:
    r = item.boundingRect()
    img = QImage(int(r.width()) + 2, int(r.height()) + 2, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.translate(-r.x(), -r.y())
    item.paint(p, None)
    p.end()
    return qimage_to_pil(img)


def _hues(img: Image.Image) -> set[int]:
    """Zbiór (zgrubnych) odcieni nasyconych, nieprzezroczystych pikseli."""
    hsv = np.asarray(img.convert("RGB").convert("HSV"))
    a = np.asarray(img.getchannel("A"))
    m = (a > 200) & (hsv[..., 1] > 120) & (hsv[..., 2] > 120)
    return {int(h) // 32 for h in np.unique(hsv[..., 0][m])}


def test_normalize_and_presets():
    assert normalize(None) is None
    assert normalize({"stops": [[0, "#fff"]]}) is None  # za mało kolorów
    s = normalize({"type": "zly", "stops": [[1.5, "#ff0000"], [-1, "#0000ff"]], "repeat": 99})
    assert s["type"] == "linear" and s["repeat"] == 24
    assert [p for p, _ in s["stops"]] == [0.0, 1.0] and s["stops"][0][1] == "#0000ff"
    for name in GRADIENT_PRESETS:
        spec = preset_spec(name)
        assert normalize(spec) is not None
        assert make_gradient_brush(QRectF(0, 0, 50, 50), spec) is not None
    rev = reversed_spec(preset_spec("Tęcza"))
    assert rev["stops"][0][1] == preset_spec("Tęcza")["stops"][-1][1]


def test_expanded_stops_repeat_hard_and_loop():
    base = {"stops": [[0, "#ff0000"], [1, "#0000ff"]]}
    hard = expanded_stops(dict(base, hard=True, repeat=3))
    assert len(hard) == 2 * 2 * 3
    assert all(b[0] >= a[0] for a, b in zip(hard, hard[1:]))
    # wokół: koniec wraca do pierwszego koloru – bez szwu
    conic = expanded_stops(dict(base, type="conic"))
    assert conic[-1][1].name() == "#ff0000" and conic[-1][0] == 1.0
    lin = expanded_stops(base)
    assert lin[-1][1].name() == "#0000ff"


def test_sticker_outline_rainbow():
    cut = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    ImageDraw.Draw(cut).ellipse((40, 40, 160, 160), fill=(250, 250, 250, 255))
    solid, _ = sticker_outline(cut, 16, "#ff0000")
    rainbow, pad = sticker_outline(cut, 16, "#ff0000", preset_spec("Tęcza wokół"))
    assert pad > 0 and rainbow.size == solid.size
    assert len(_hues(solid)) == 1
    assert len(_hues(rainbow)) >= 4


def test_image_item_outline_and_border_gradient(qapp, sample_images):
    it = ImageItem.from_file(sample_images[1])
    it.set_prop("outline_width", 18)
    it.set_prop("outline_color_grad", preset_spec("Tęcza wokół"))
    assert len(_hues(_render(it))) >= 4
    it.set_prop("outline_width", 0)
    it.set_prop("border_width", 14)
    it.set_prop("border_color_grad", preset_spec("Neon"))
    assert len(_hues(_render(it))) >= 2


def test_text_outline_and_fill_gradients(qapp):
    t = TextItem({"text": "HELLO", "font_family": "Arial", "font_size": 120, "color": "#ffffff",
                  "outline1_width": 10, "outline1_color": "#000000"})
    assert len(_hues(_render(t))) == 0
    t.set_prop("outline1_color_grad", preset_spec("Tęcza"))
    assert len(_hues(_render(t))) >= 4
    t2 = TextItem({"text": "HELLO", "font_family": "Arial", "font_size": 120, "color_grad": preset_spec("Tęcza")})
    assert len(_hues(_render(t2))) >= 4


def test_shape_stroke_pen_and_glow_gradients(qapp):
    sh = ShapeItem({"kind": "rect", "fill_type": "none", "stroke_width": 12, "stroke_color_grad": preset_spec("Tęcza")},
                   200, 120)
    assert len(_hues(_render(sh))) >= 4
    sh2 = ShapeItem({"kind": "star", "fill_grad": preset_spec("Paski tęczy")}, 200, 200)
    assert len(_hues(_render(sh2))) >= 4
    pen = StrokeItem({"points": [[5, 50], [195, 50]], "width": 20, "color_grad": preset_spec("Tęcza")}, 200, 100)
    assert len(_hues(_render(pen))) >= 4
    glow = ShapeItem({"kind": "ellipse", "fill": "#ffffff", "glow": True, "glow_size": 20,
                      "glow_color_grad": preset_spec("Tęcza wokół")}, 160, 160)
    assert len(_hues(_render(glow))) >= 3


def test_gradient_survives_serialization(qapp):
    sh = ShapeItem({"kind": "rect", "stroke_width": 6, "stroke_color_grad": preset_spec("Ogień")}, 100, 100)
    d = sh.to_dict()
    sh2 = ShapeItem()
    sh2.apply_state(d)
    assert sh2.props["stroke_color_grad"] == preset_spec("Ogień")


def test_panel_paint_field_and_styles(qapp, tmp_path):
    from tests.test_ui import _window
    from studio_hd.ui.gradient_editor import PaintButton
    w = _window(tmp_path)
    w.insert_text("ABC")
    t = w.scene.selected()[0]
    buttons = w.props.findChildren(PaintButton)
    assert buttons, "pola kolorów powinny mieć przycisk gradientu"
    w.props._apply_paint("outline1_color", "#ff0000", preset_spec("Tęcza"))
    w.props.flush()
    assert t.props["outline1_color_grad"]["stops"]
    # styl bez gradientu przywraca kolory jednolite, styl z gradientem go ustawia
    w.apply_text_style_name("YouTube klasyk")
    assert t.props["outline1_color_grad"] is None
    w.apply_text_style_name("Holo naklejka")
    assert t.props["outline1_color_grad"]["type"] == "conic"
    # kolor z palety "Ostatnie kolory" wyłącza gradient
    w.props._apply_paint("outline1_color", "#00ff00", None)
    assert t.props["outline1_color_grad"] is None and t.props["outline1_color"] == "#00ff00"
    w.scene.clearSelection()
    w.project.mark_saved()
    w.close()


def test_gradient_dialog_live_preview(qapp):
    from studio_hd.ui.gradient_editor import GradientDialog, PaintButton
    pb = PaintButton("#ffffff", None, "conic")
    got = []
    pb.paint_changed.connect(lambda c, g: got.append(g))
    pb._apply_preset("Tęcza")
    assert got[-1]["type"] == "conic"  # domyślny typ pola (np. obrys naklejki = wokół)
    dlg = GradientDialog(got[-1])
    seen = []
    dlg.spec_changed.connect(seen.append)
    dlg.repeat.set_value(3)
    dlg._emit()
    dlg.bar.stops.append([0.5, "#123456"])
    dlg._emit()
    assert seen[-1]["repeat"] == 3 and len(seen[-1]["stops"]) == len(got[-1]["stops"]) + 1
    dlg._load_preset("Cukierek")
    assert dlg.spec()["hard"] is True
