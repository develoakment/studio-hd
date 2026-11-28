"""Etap 21: pipeta na podglądzie – kolor klucza (próbka klipu bez kluczowania), mediana 5×5 / prostokąta, geometria
klipu (przesunięcie, skala, obrót), tryb pipety w UI (klik, przeciągnięcie, Esc, prawy przycisk, jeden krok cofania)
i pipeta przy innych kolorach (błysk, obrys, cień, napis)."""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from studio_hd.video import sample as SMP
from studio_hd.video import vfx as VFX
from studio_hd.video.compositor import Compositor
from studio_hd.video.elements import image_element
from studio_hd.video.timeline import TICKS_PER_SECOND as S
from studio_hd.video.timeline import MediaPool, Sequence
from tests.media_samples import make_video

GREEN = "#00b140"


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("pick") / "gra.mp4", seconds=3, fps=30, size=(320, 180))


def _rgb(hexc: str) -> tuple[int, int, int]:
    return int(hexc[1:3], 16), int(hexc[3:5], 16), int(hexc[5:7], 16)


def _near(a: str, b: str, tol: int = 6) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(_rgb(a), _rgb(b)))


def _png(path, w, h, paint) -> str:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    paint(p)
    p.end()
    img.save(str(path))
    return str(path)


def _screen(tmp_path) -> str:
    """Zielone płótno 160×90 z szarym prostokątem w środku (jak osoba przed green screenem)."""
    def paint(p):
        p.fillRect(0, 0, 160, 90, QColor(GREEN))
        p.fillRect(60, 30, 40, 30, QColor("#808080"))
    return _png(tmp_path / "screen.png", 160, 90, paint)


def _keyed_seq(tmp_path, size=(320, 180), rect=None, rot=0.0, key=GREEN):
    seq = Sequence.create(fps=30, width=size[0], height=size[1])
    c = seq.insert_element(image_element(_screen(tmp_path), 160), at=0, duration=S)
    c.props["rect"] = list(rect or [0.0, 0.0, float(size[0]), float(size[1])])
    if rot:
        c.props["rot"] = rot
    i = VFX.add_fx(c, "chroma")
    c.props["fx"][i]["color"] = key
    return seq, c, MediaPool([])


# ---------------------------------------------------------------- logika

def test_sample_ignores_key_and_uses_median(tmp_path):
    seq, c, pool = _keyed_seq(tmp_path)
    t = S // 2
    # na podglądzie róg jest już wycięty (czarny), próbka liczy obraz klipu bez kluczowania
    comp = Compositor(pool, export=True)
    try:
        corner = comp.render(seq, t, size=(320, 180)).pixelColor(10, 10)
    finally:
        comp.close()
    assert corner.green() < 60
    assert _near(SMP.sample_clip_color(seq, pool, c.uid, t, 10, 10), GREEN)
    assert _near(SMP.sample_clip_color(seq, pool, c.uid, t, 160, 90), "#808080")
    # mediana 5×5 na krawędzi szarości: większość pikseli zielona → zielony, nie mieszanka
    assert _near(SMP.sample_clip_color(seq, pool, c.uid, t, 117.5, 90), GREEN)
    # prostokąt (przeciągnięcie) obejmujący głównie szarość → szary
    assert _near(SMP.sample_clip_color(seq, pool, c.uid, t, 0, 0, rect=(125, 65, 190, 115)), "#808080")
    # kluczowanie zostaje w klipie włączone (próbka działa na kopii)
    assert VFX.fx_list(c)[0]["on"] is True and VFX.chroma_params(c, 0)


def test_sample_outside_clip_and_time(tmp_path):
    seq, c, pool = _keyed_seq(tmp_path, rect=[100, 50, 160, 90])
    assert SMP.sample_clip_color(seq, pool, c.uid, S // 2, 20, 20) is None            # obok klipu
    assert SMP.sample_clip_color(seq, pool, c.uid, 2 * S, 120, 60) is None            # klip już się skończył
    assert SMP.sample_clip_color(seq, pool, "nie-ma", S // 2, 120, 60) is None
    assert _near(SMP.sample_clip_color(seq, pool, c.uid, S // 2, 105, 55), GREEN)
    # prostokąt w całości poza obrazem klipu – nic nie kryje
    assert SMP.sample_clip_color(seq, pool, c.uid, S // 2, 0, 0, rect=(0, 0, 40, 40)) is None


def test_sample_follows_move_scale_rotation(tmp_path):
    """Obraz: lewa połowa zielona, prawa niebieska; klip 2× większy, przesunięty i obrócony o 180°."""
    def paint(p):
        p.fillRect(0, 0, 80, 90, QColor("#00ff00"))
        p.fillRect(80, 0, 80, 90, QColor("#0000ff"))
    path = _png(tmp_path / "halves.png", 160, 90, paint)
    seq = Sequence.create(fps=30, width=640, height=360)
    c = seq.insert_element(image_element(path, 160), at=0, duration=S)
    c.props["rect"] = [200.0, 100.0, 320.0, 180.0]
    c.props["rot"] = 180.0
    VFX.add_fx(c, "chroma")
    pool = MediaPool([])
    t = S // 2
    assert _near(SMP.sample_clip_color(seq, pool, c.uid, t, 440, 190), "#00ff00")      # lewa połowa – po prawej
    assert _near(SMP.sample_clip_color(seq, pool, c.uid, t, 280, 190), "#0000ff")
    c.props["rot"] = 90.0                                 # pion: środek 360,190; lewa połowa obrazu – u góry
    assert _near(SMP.sample_clip_color(seq, pool, c.uid, t, 360, 120), "#00ff00")
    assert _near(SMP.sample_clip_color(seq, pool, c.uid, t, 360, 260), "#0000ff")
    assert SMP.sample_clip_color(seq, pool, c.uid, t, 220, 190) is None                # róg poza obróconym klipem


def test_area_median_and_frame_sample():
    img = QImage(20, 20, QImage.Format.Format_RGB32)
    img.fill(QColor("#102030"))
    img.setPixelColor(10, 10, QColor("#ffffff"))         # pojedynczy „szum” w środku 5×5
    assert SMP.sample_frame_color(img, 10.5, 10.5) == "#102030"
    assert SMP.area(10.5, 10.5) == (8, 8, 13, 13)
    assert SMP.area(0, 0, rect=(5.2, 9.0, 1.0, 2.5)) == (1, 2, 6, 9)
    assert SMP.sample_frame_color(img, -50, -50) is None
    assert SMP.sample_frame_color(img, 0, 0) == "#102030"                              # obszar przycięty do kadru


# ---------------------------------------------------------------- interfejs

def _ws(tmp_path, clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip)
    w.resize(1400, 900)
    ws.insert_asset(aid, at=0)
    QApplication.processEvents()
    return w, ws


def _click(ws, x, y, button=Qt.MouseButton.LeftButton):
    pos = ws.preview_editor.to_widget(x, y).toPoint()
    QTest.mouseClick(ws.preview, button, Qt.KeyboardModifier.NoModifier, pos)
    QApplication.processEvents()


def test_ui_chroma_pick_click_undo_escape(qapp, tmp_path, clip3):
    w, ws = _ws(tmp_path, clip3)
    doc, ed = ws.doc, ws.preview_editor
    v = ws.seq.tracks_of("video")[0].clips[0]
    ws.seek(S // 2)
    ws.timeline.select([v.uid])
    ws.apply_effect("chroma", [v.uid])
    ws.show_properties("fx")
    fx = ws.inspector.p_fx
    btn = fx._pick_btn
    from tests.test_ui import _all_buttons_without_tip
    assert btn is not None and btn.isCheckable() and not _all_buttons_without_tip(ws.inspector)
    # Esc – bez zmian
    btn.click()
    assert ed.picking and btn.isChecked()
    n = doc.undo_stack.count()
    QTest.keyClick(ws.preview, Qt.Key.Key_Escape)
    assert not ed.picking and not fx._pick_btn.isChecked() and doc.undo_stack.count() == n
    # prawy przycisk – też anuluje
    fx._pick_btn.click()
    _click(ws, 160, 90, Qt.MouseButton.RightButton)
    assert not ed.picking and doc.undo_stack.count() == n
    # klik w obraz: czerwone nagranie → kolor klucza czerwony, jeden krok cofania, tryb zakończony
    fx._pick_btn.click()
    QTest.mouseMove(ws.preview, ed.to_widget(150, 80).toPoint())       # lupa (rysowanie bez wyjątku)
    ws.preview.repaint()
    _click(ws, 160, 90)
    col = VFX.fx_list(v)[0]["color"]
    r, g, b = _rgb(col)
    assert r > 150 and g < 110 and not ed.picking
    assert doc.undo_stack.count() == n + 1 and doc.undo_stack.undoText() == "Kolor z podglądu"
    assert fx._param_widgets["color"].color() == col                # pole odświeżone
    # druga próbka (przeciągnięcie, inna sekunda = inny kolor nagrania) to osobny krok; cofnięcie wraca do pierwszej
    ws.seek(int(1.5 * S))
    fx._pick_btn.click()
    a, b2 = ed.to_widget(20, 20).toPoint(), ed.to_widget(60, 50).toPoint()
    QTest.mousePress(ws.preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(ws.preview, b2)
    ws.preview.repaint()
    QTest.mouseRelease(ws.preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b2)
    QApplication.processEvents()
    assert doc.undo_stack.count() == n + 2 and not ed.picking
    assert not _near(VFX.fx_list(v)[0]["color"], col, 30)
    from studio_hd.video import edit
    doc.undo_stack.undo()
    assert VFX.fx_list(edit.find_clip(ws.seq, v.uid)[1])[0]["color"] == col
    doc.undo_stack.undo()
    assert VFX.fx_list(edit.find_clip(ws.seq, v.uid)[1])[0]["color"] == VFX.FX["chroma"].params[0].default


def test_ui_pick_outside_clip_keeps_mode_and_cancels(qapp, tmp_path, clip3):
    w, ws = _ws(tmp_path, clip3)
    ed, doc = ws.preview_editor, ws.doc
    v = ws.seq.tracks_of("video")[0].clips[0]
    ws.seek(S // 2)
    ws.timeline.select([v.uid])
    doc.edit("mały", lambda: v.props.__setitem__("rect", [0.0, 0.0, 100.0, 60.0]))
    ws.apply_effect("chroma", [v.uid])
    ws.show_properties("fx")
    ws.inspector.p_fx._pick_btn.click()
    n = doc.undo_stack.count()
    msgs = []
    ws.status.connect(msgs.append)
    _click(ws, 250, 150)                                  # poza klipem – komunikat, tryb trwa
    assert ed.picking and doc.undo_stack.count() == n and msgs and "obraz tego klipu" in msgs[-1]
    ws.timeline.clear_selection()                         # zmiana zaznaczenia kończy tryb
    QApplication.processEvents()
    assert not ed.picking
    ws.timeline.select([v.uid])
    ws.show_properties("fx")
    ws.inspector.p_fx._pick_btn.click()
    assert ed.picking
    ws.show_library()                                     # zamknięte Właściwości – też
    assert not ed.picking and doc.undo_stack.count() == n


def test_ui_pick_other_colors(qapp, tmp_path, clip3):
    """Pipeta przy kolorze błysku, obrysu, cienia i napisu – próbka z widocznej klatki."""
    from studio_hd.video import elements as velements
    w, ws = _ws(tmp_path, clip3)
    ed, doc, ins = ws.preview_editor, ws.doc, ws.inspector
    v = ws.seq.tracks_of("video")[0].clips[0]
    ws.seek(S // 2)
    ws.timeline.select([v.uid])
    # błysk
    ws.apply_effect("flash", [v.uid])
    ws.show_properties("fx")
    ins.p_fx._pick_btn.click()
    _click(ws, 160, 90)
    assert _rgb(VFX.fx_list(v)[0]["color"])[0] > 150 and doc.undo_stack.undoText() == "Kolor z podglądu"
    VFX.clear_fx(v)
    # obrys i cień (zakładka Wideo)
    ws.show_properties("video")
    vt = ins.p_video
    vt.pick_border.click()
    _click(ws, 160, 90)
    assert _rgb(v.props["border_color"])[0] > 150 and vt.border_color.color() == v.props["border_color"]
    assert not vt.pick_shadow.isEnabled()                 # cień wyłączony – kolor nieaktywny
    vt.shadow.setChecked(True)
    QApplication.processEvents()
    assert vt.pick_shadow.isEnabled()
    n = doc.undo_stack.count()
    vt.pick_shadow.click()
    _click(ws, 160, 90)
    assert _rgb(v.props["shadow_color"])[0] > 150 and doc.undo_stack.count() == n + 1
    # kolor cienia z okna wyboru (ColorButton) też trafia do klipu
    vt.shadow_color.set_color("#123456", emit=True)
    assert v.props["shadow_color"] == "#123456"
    # napis: kolor z nagrania pod spodem
    new = ws.insert_element(velements.text_element("TEST", None, 40), "Napis", at=0)
    txt = new[0]
    ws.timeline.select([txt.uid])
    ws.show_properties("text")
    tt = ins.p_text
    tt.pick_color.click()
    _click(ws, 15, 15)
    el = velements.single_text(txt.props["element"])
    assert _rgb(el["props"]["color"])[0] > 150 and tt.text_color.color() == el["props"]["color"]
    assert doc.undo_stack.undoText() == "Kolor z podglądu"


def test_ui_pick_blocks_drag_and_pauses(qapp, tmp_path, clip3):
    w, ws = _ws(tmp_path, clip3)
    ed = ws.preview_editor
    v = ws.seq.tracks_of("video")[0].clips[0]
    ws.seek(S // 2)
    ws.timeline.select([v.uid])
    rect = list(SMP.clip_rect(ws.seq, v, ws.doc.pool, S // 2))
    ws.show_properties("video")
    assert ws.start_color_pick(lambda _c: None)
    a, b = ed.to_widget(100, 60).toPoint(), ed.to_widget(200, 120).toPoint()
    QTest.mousePress(ws.preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(ws.preview, b)
    QTest.mouseRelease(ws.preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)
    QApplication.processEvents()
    assert list(SMP.clip_rect(ws.seq, v, ws.doc.pool, S // 2)) == rect    # klip się nie przesunął
    assert not ed.picking                                  # próbka z prostokąta zakończyła tryb
    assert ws.player is None or not ws.player.playing
