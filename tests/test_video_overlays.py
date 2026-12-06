"""Tryb Wideo, etap 4: położenie/kadr/maska klipów, elementy (napisy, obrazy, kształty) na osi, edycja na
podglądzie, panel Właściwości, szablony pionowe i synchronizacja po dźwięku."""
from __future__ import annotations

import time
import wave

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from studio_hd.video import edit
from studio_hd.video import transform as T
from studio_hd.video.compositor import Compositor
from studio_hd.video.elements import (ElementRenderer, element_kind, element_label, image_element, shape_element,
                                      single_text, text_element, with_text)
from studio_hd.video.layouts import vertical_sequence
from studio_hd.video.media import probe
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks
from tests.media_samples import make_video
from tests.test_ui import _all_buttons_without_tip, _window

S = s_to_ticks(1)


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("ov") / "gra.mp4", seconds=3, fps=30, size=(320, 180))


def _seq(clip, w=320, h=180):
    ref = MediaRef("m1", str(clip), "s", probe(clip))
    seq = Sequence.create(fps=30, width=w, height=h)
    seq.insert_media(ref)
    return seq, MediaPool([ref])


def _px(img, x, y):
    c = img.pixelColor(int(x), int(y))
    return c.red(), c.green(), c.blue()


# ---------------------------------------------------------------- model
def test_rect_math_resize_crop_cover_hit():
    r = [100.0, 100.0, 200.0, 100.0]
    assert T.resize_rect(r, "br", 500, 150) == [100, 100, 400, 200]            # narożnik: proporcje 2:1
    assert T.resize_rect(r, "br", 500, 150, keep_aspect=False) == [100, 100, 400, 50]
    assert T.resize_rect(r, "l", 50, 0) == [50, 100, 250, 100]                  # krawędź: tylko szerokość
    # kadrowanie lewą krawędzią: obraz zostaje w miejscu, odcinamy 25% źródła
    rect, crop = T.crop_edge(r, [0, 0, 0, 0], "l", 150, 0, 400, 200)
    assert rect == [150, 100, 150, 100] and crop == pytest.approx([0.25, 0, 0, 0])
    # dalej niż krawędź obrazu się nie da
    rect, crop = T.crop_edge(rect, crop, "l", 0, 0, 400, 200)
    assert rect[0] == pytest.approx(100) and crop[0] == pytest.approx(0)
    c = T.cover_crop(1920, 1080, [0, 0, 1, 1], 1080, 1920)                    # pion z poziomu: środek
    vis_w = (1 - c[0] - c[2]) * 1920
    vis_h = (1 - c[1] - c[3]) * 1080
    assert vis_w / vis_h == pytest.approx(1080 / 1920) and c[0] == pytest.approx(c[2])
    assert T.contains(r, 90, 200, 50) and not T.contains(r, 0, 200, 50)       # obrócony o 90° jest wyższy
    assert T.normalized_crop([0.7, 0, 0.7, 1.5]) == pytest.approx([0.7, 0, 0.28, 0.98])


def test_identity_and_default_rect(clip3):
    seq, pool = _seq(clip3)
    c = seq.tracks_of("video")[0].clips[0]
    assert T.is_identity(seq, c, pool) and T.clip_rect(seq, c, pool) == [0, 0, 320, 180]
    c.props.update(volume=0.5, border_color="#ff0000", radius=10)          # bez znaczenia, bo obrys/maska wyłączone
    assert T.is_identity(seq, c, pool)
    c.props["opacity"] = 50
    assert not T.is_identity(seq, c, pool)
    seq2, pool2 = _seq(clip3, 640, 640)                                     # kwadrat: pasy u góry i u dołu
    c2 = seq2.tracks_of("video")[0].clips[0]
    assert T.clip_rect(seq2, c2, pool2) == pytest.approx([0, 140, 640, 360])
    T.fit_clip(seq2, c2, pool2, "fill")
    assert c2.props["rect"] == [0, 0, 640, 640] and T.cropped_size(c2, pool2)[0] == pytest.approx(180)


def test_compositor_rect_opacity_mask_rotation(clip3, qapp):
    seq, pool = _seq(clip3, 640, 360)
    c = seq.tracks_of("video")[0].clips[0]
    comp = Compositor(pool)
    c.props["rect"] = [0, 0, 320, 180]                                       # lewa górna ćwiartka
    img = comp.render(seq, int(0.5 * S), 1.0)
    assert _px(img, 100, 90)[0] > 180 and _px(img, 500, 270) == (0, 0, 0)
    c.props["opacity"] = 50
    r = _px(comp.render(seq, int(0.5 * S)), 100, 90)[0]
    assert 90 < r < 130                                                      # pół czerwieni na czarnym
    c.props.update(opacity=100, mask="ellipse", border_width=0)
    img = comp.render(seq, int(0.5 * S))
    assert _px(img, 3, 3) == (0, 0, 0) and _px(img, 160, 90)[0] > 180       # róg poza elipsą
    c.props.update(mask="none", rect=[220, 130, 200, 100], rot=90)          # obrócony: wysoki i wąski
    img = comp.render(seq, int(0.5 * S))
    assert _px(img, 320, 100)[0] > 180 and _px(img, 240, 180) == (0, 0, 0) and _px(img, 320, 60) == (0, 0, 0)
    c.props.update(rot=0, rect=[0, 0, 640, 360], shadow=True, border_width=8, border_color="#00ff00")
    img = comp.render(seq, int(0.5 * S))
    assert _px(img, 2, 180)[1] > 200                                         # zielony obrys
    assert comp.direct_frame(seq, int(0.5 * S), (640, 360)) is None          # zmieniony klip – zawsze składanie
    comp.close()


def test_elements_render_label_and_text_edit(qapp):
    from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
    d = text_element("HEJ [TY]", BUILTIN_TEXT_STYLES["Żółty krzyk"], 80)
    assert element_kind(d) == "text" and element_label(d) == "HEJ TY" and single_text(d)
    d2 = with_text(d, text="DŁUŻSZY NAPIS")
    assert d2["w"] > d["w"] and single_text(d2)["props"]["color"] == "#ffe600"       # styl zostaje
    d3 = with_text(d2, props={"color": "#00ff00"})
    assert single_text(d3)["props"]["color"] == "#00ff00"
    assert element_kind(shape_element("star")) == "shape"
    r = ElementRenderer()
    img, mx, my = r.render(d, d["w"], d["h"])
    assert mx > 0 and img.width() == round(d["w"]) + 2 * mx
    r.render(d, d["w"], d["h"])
    assert r.renders == 1                                                    # drugi raz z bufora


def test_element_clip_in_sequence_and_compositor(clip3, qapp):
    seq, pool = _seq(clip3, 640, 360)
    d = shape_element("rect", 100, {"fill": "#00ff00", "stroke_width": 0})
    c = seq.insert_element(d, S, 2 * S)
    assert seq.tracks_of("overlay") and c.stream == "element" and c.media == "" and seq.media_uids() == {"m1"}
    c.props["rect"] = [400, 50, 200, 200]
    comp = Compositor(pool)
    img = comp.render(seq, int(1.5 * S))
    assert _px(img, 500, 150)[1] > 200 and _px(img, 500, 150)[0] < 60
    assert _px(comp.render(seq, int(0.5 * S)), 500, 150) != _px(img, 500, 150)   # przed klipem go nie ma
    # element można wydłużyć w lewo (nie ma końca materiału)
    assert edit.trim(seq, c.uid, "start", int(0.5 * S), pool) and c.start == int(0.5 * S) and c.src_in < 0
    # klik na podglądzie trafia w najwyższy klip
    assert T.hit_test(seq, pool, int(1.5 * S), 500, 150).uid == c.uid
    assert T.hit_test(seq, pool, int(1.5 * S), 100, 300).stream == "video"
    comp.close()


def test_project_roundtrip_packs_element_images(qapp, tmp_path, sample_images):
    from studio_hd.core.project import Project, new_artboard_data
    p = Project("P", [new_artboard_data("yt_thumb", master=True)])
    seq = Sequence.create()
    seq.insert_element(image_element(sample_images[1]), 0, S)
    p.sequences.append(seq)
    path = p.save(str(tmp_path / "p.shd"))
    q = Project.load(path)
    el = q.sequences[0].tracks_of("overlay")[0].clips[0].props["element"]
    src = el["items"][0]["props"]["src"]
    assert src != sample_images[1] and src.endswith(".png")
    from pathlib import Path
    assert Path(src).is_file()


# ---------------------------------------------------------------- szablony pionowe
def test_vertical_facecam_and_titles(clip3, qapp):
    seq, pool = _seq(clip3, 1920, 1080)
    ref = pool.get("m1")
    ref.facecam = [0.0, 0.5, 0.25, 0.5]
    seq.insert_element(text_element("NAPIS"), 0, S)
    v = vertical_sequence(seq, pool, "facecam", facecam_share=0.4)
    assert (v.width, v.height) == (1080, 1920) and v.fps == seq.fps and v.duration == seq.duration
    game = v.tracks_of("video")[0].clips[0]
    cam = next(t for t in v.tracks_of("overlay") if t.name == "Kamerka").clips[0]
    assert cam.props["rect"] == [0, 0, 1080, 768] and game.props["rect"] == [0, 768, 1080, 1152]
    for c in (cam, game):                                     # kadr ma proporcje miejsca w szablonie
        w, h = T.cropped_size(c, pool)
        assert w / h == pytest.approx(c.props["rect"][2] / c.props["rect"][3], rel=1e-3)
    l, t, r, b = cam.props["crop"]
    assert l == pytest.approx(0) and t >= 0.5 - 1e-6 and r >= 0.75 - 1e-6                # w obszarze kamerki
    audio = [c for tr in v.tracks_of("audio") for c in tr.clips]
    assert audio and all(c.link == game.link for c in audio) and game.link != seq.tracks_of("video")[0].clips[0].link
    assert not cam.link
    over = [c for tr in v.tracks_of("overlay") if tr.name == "Nakładki" for c in tr.clips]
    assert over and over[0].props["rect"][1] >= 768                          # napis przeniesiony do miejsca gry
    v2 = vertical_sequence(seq, pool, "titles", top_text="GÓRA", bottom_text="DÓŁ")
    texts = [c for tr in v2.tracks_of("overlay") if tr.name == "Napisy" for c in tr.clips]
    assert [c.name for c in texts] == ["GÓRA", "DÓŁ"] and all(c.end == v2.duration for c in texts)
    g = v2.tracks_of("video")[0].clips[0].props["rect"]
    assert g[2] == 1080 and g[3] == pytest.approx(607.5)
    assert texts[0].props["rect"][1] + texts[0].props["rect"][3] <= g[1] and texts[1].props["rect"][1] >= g[1] + g[3]
    img = Compositor(pool).render(v, int(0.5 * S), 0.25)
    assert img.width() == 270 and img.height() == 480


# ---------------------------------------------------------------- synchronizacja
def _bursts(seconds: float, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    x = np.zeros(int(seconds * 48000), np.float32)
    t = 0.3
    while t < seconds - 0.3:
        n = int(rng.uniform(0.03, 0.15) * 48000)
        i = int(t * 48000)
        x[i:i + n] = rng.normal(0, rng.uniform(0.1, 0.5), n)
        t += rng.uniform(0.2, 0.9)
    return x


def _wav(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return path


def test_sync_by_audio(tmp_path):
    from studio_hd.video.sync import sync_clips
    base = _bursts(40)
    delay = 1.25
    a = _wav(tmp_path / "gra.wav", base[: int(30 * 48000)])
    rng = np.random.default_rng(9)
    b_sig = base[int(delay * 48000): int((delay + 30) * 48000)] * 0.4 + rng.normal(0, 0.01, int(30 * 48000))
    b = _wav(tmp_path / "kamerka.wav", b_sig.astype(np.float32))        # kamerka ruszyła 1,25 s później
    pool = MediaPool()
    ra, rb = pool.add(a), pool.add(b)
    seq = Sequence.create(fps=60)
    ca = seq.insert_media(ra, at=0)[0]
    seq.add_track("audio")
    cb = seq.insert_media(rb, at=5 * S)[0]
    res = sync_clips(seq, pool, ca, cb)
    assert res.ok and res.confidence > 10
    assert abs((cb.start + res.shift) / S - delay) < 0.003            # 3 ms
    noise = _wav(tmp_path / "szum.wav", rng.normal(0, 0.2, 48000 * 20).astype(np.float32))
    cn = seq.insert_media(pool.add(noise), at=0)[0]
    assert not sync_clips(seq, pool, ca, cn).ok                         # inne nagranie – brak pewności


# ---------------------------------------------------------------- interfejs
def _video_window(tmp_path, clip):
    w = _window(tmp_path)
    w.resize(1400, 900)
    w.show()
    w.set_mode("video")
    r = w.lib.import_file(str(clip))
    w.video.insert_asset(r.aid, at=0)
    return w, w.video


def test_add_text_inspector_and_preview_drag(qapp, tmp_path, clip3):
    w, ws = _video_window(tmp_path, clip3)
    assert _all_buttons_without_tip(ws) == []
    ws.seek(int(0.5 * S))
    ws.actions_by_id["add_text"].trigger()
    c = ws.selected_visual_clip()
    assert c is not None and c.stream == "element" and ws.properties_open
    assert ws.inspector.tab_keys() == ["text", "video", "fx", "anim"]
    assert not ws.inspector.p_video.crop[0].isVisibleTo(ws.inspector.p_video)
    ws.inspector.p_text.text.setPlainText("NOWY")
    ws.inspector.p_text._apply_text()
    c = ws.selected_visual_clip()
    assert c.name == "NOWY" and single_text(c.props["element"])["props"]["text"] == "NOWY"
    # przeciągnięcie na podglądzie: jeden wpis cofania
    ed = ws.preview_editor
    seq = ws.seq
    r0 = T.clip_rect(seq, c, ws.doc.pool)
    start = ed.to_widget(r0[0] + r0[2] / 2, r0[1] + r0[3] / 2)
    end = start + QPointF(40, 20)
    n = ws.doc.undo_stack.count()
    QTest.mousePress(ws.preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start.toPoint())
    for i in range(1, 6):
        QTest.mouseMove(ws.preview, (start + (end - start) * (i / 5)).toPoint())
    QTest.mouseRelease(ws.preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end.toPoint())
    c = ws.selected_visual_clip()
    r1 = c.props["rect"]
    k = ed._k()
    assert r1[0] - r0[0] == pytest.approx(40 / k, abs=2 / k) and ws.doc.undo_stack.count() == n + 1
    ws.doc.undo_stack.undo()
    assert T.clip_rect(seq, ws.selected_visual_clip(), ws.doc.pool) == pytest.approx(r0)
    # skala w panelu
    ws.inspector.p_video.scale.spin.setValue(50)
    c = ws.selected_visual_clip()
    assert c.props["rect"][2] == pytest.approx(c.props["element"]["w"] * 0.5)
    w.project.mark_saved()


def test_alt_drag_crops_video_and_fit_buttons(qapp, tmp_path, clip3):
    w, ws = _video_window(tmp_path, clip3)
    seq = ws.seq
    vc = seq.tracks_of("video")[0].clips[0]
    ws.timeline.select([vc.uid])
    ws.seek(int(0.5 * S))
    ed = ws.preview_editor
    assert ed.selected_clip().uid == vc.uid
    left = ed.to_widget(0, seq.height / 2)
    target = ed.to_widget(seq.width * 0.25, seq.height / 2)
    QTest.mousePress(ws.preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, left.toPoint())
    QTest.mouseMove(ws.preview, target.toPoint())
    QTest.mouseRelease(ws.preview, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, target.toPoint())
    vc = ws.selected_visual_clip()
    assert vc.props["crop"][0] == pytest.approx(0.25, abs=0.02) and vc.props["rect"][0] == pytest.approx(
        seq.width * 0.25, abs=3)
    assert ws.inspector.p_video.crop[0].value() == pytest.approx(25, abs=2)
    ws.inspector.p_video.b_reset.click()
    vc = ws.selected_visual_clip()
    assert "crop" not in vc.props and "rect" not in vc.props
    ws.actions_by_id["nudge_right"].trigger()
    assert vc.uid and ws.selected_visual_clip().start == round(S / 30)
    w.project.mark_saved()


def test_library_image_goes_to_timeline_in_video_mode(qapp, tmp_path, clip3, sample_images):
    w, ws = _video_window(tmp_path, clip3)
    ids = w.assets.import_paths([sample_images[1]])
    w.insert_asset(ids[0])
    assert w.mode == "video"
    c = ws.selected_visual_clip()
    assert c is not None and c.stream == "element" and element_kind(c.props["element"]) == "image"
    w.project.mark_saved()


def test_vertical_and_facecam_dialogs_have_tips(qapp, tmp_path, clip3):
    from PySide6.QtGui import QImage
    from studio_hd.ui.video.layout_dialog import FacecamDialog, VerticalDialog
    w, ws = _video_window(tmp_path, clip3)
    d = VerticalDialog("Sekwencja 1", ["YouTube klasyk"], ws)
    assert _all_buttons_without_tip(d) == []
    img = QImage(320, 180, QImage.Format.Format_RGB32)
    f = FacecamDialog(img, None, ws)
    assert f.value() == pytest.approx([0.70, 0.04, 0.27, 0.30])
    w.project.mark_saved()


def test_element_render_in_worker_thread(qapp):
    import threading
    out = {}

    def run():
        img, _mx, _my = ElementRenderer().render(text_element("WĄTEK"), 300, 100)
        out["ok"] = not img.isNull() and img.width() > 300

    th = threading.Thread(target=run)
    th.start()
    th.join(10)
    assert out.get("ok")


def test_facecam_rect_persists(clip3):
    ref = MediaRef("m1", str(clip3), "s", probe(clip3), facecam=[0.1, 0.2, 0.3, 0.4])
    assert MediaRef.from_dict(ref.to_dict()).facecam == [0.1, 0.2, 0.3, 0.4]
    assert MediaRef.from_dict(MediaRef("m2", str(clip3), "s", probe(clip3)).to_dict()).facecam is None


def test_sync_camera_started_before_game(tmp_path):
    from studio_hd.video.sync import sync_clips
    base = _bursts(50, seed=5)
    a = _wav(tmp_path / "gra.wav", base[int(10 * 48000): int(40 * 48000)])     # gra od 10. s
    b = _wav(tmp_path / "cam.wav", base[int(4 * 48000): int(34 * 48000)] * 0.5)  # kamerka od 4. s
    pool = MediaPool()
    seq = Sequence.create(fps=30)
    ca = seq.insert_media(pool.add(a), at=10 * S)[0]
    seq.add_track("audio")
    cb = seq.insert_media(pool.add(b), at=0)[0]
    res = sync_clips(seq, pool, ca, cb)
    assert res.ok and abs((cb.start + res.shift) / S - 4.0) < 0.003


def test_inspector_spin_edits_merge_into_one_undo(qapp, tmp_path, clip3):
    w, ws = _video_window(tmp_path, clip3)
    vc = ws.seq.tracks_of("video")[0].clips[0]
    ws.timeline.select([vc.uid])
    ws.show_properties()
    n = ws.doc.undo_stack.count()
    for v in (80, 70, 60):
        ws.inspector.p_video.opacity.spin.setValue(v)
    assert ws.doc.undo_stack.count() == n + 1 and ws.selected_visual_clip().props["opacity"] == 60
    ws.doc.undo_stack.undo()
    assert "opacity" not in ws.selected_visual_clip().props
    w.project.mark_saved()


def test_ctrl_shift_arrows_slide_selection_to_neighbour(qapp, tmp_path, clip3):
    from PySide6.QtGui import QGuiApplication
    from studio_hd.video import edit
    w, ws = _video_window(tmp_path, clip3)                       # klip 0–3 s
    first = ws.seq.tracks_of("video")[0].clips[0]
    r = w.lib.import_file(str(clip3))
    ws.insert_asset(r.aid, at=8 * S)                             # drugi klip z przerwą 3–8 s
    second = next(c for c in ws.seq.tracks_of("video")[0].clips if c is not first)
    ws.seek(S)
    ws.actions_by_id["add_text"].trigger()                       # napis nad pierwszym klipem
    text = ws.selected_visual_clip()
    t_off = text.start - first.start
    ws.timeline.select([first.uid, text.uid])
    mods = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    ws.timeline.setFocus()
    QGuiApplication.processEvents()
    QTest.keyClick(ws.timeline, Qt.Key.Key_Right, mods)
    QGuiApplication.processEvents()
    assert first.end == second.start and text.start - first.start == t_off
    ws.doc.undo_stack.undo()                                       # jeden krok cofania
    clip = lambda c: edit.find_clip(ws.seq, c.uid)[1]             # noqa: E731 – cofanie odtwarza klipy z migawki
    assert clip(first).start == 0 and clip(text).start == t_off
    ws.timeline.select([second.uid])
    QTest.keyClick(ws.timeline, Qt.Key.Key_Left, mods)            # w lewo – do końca pierwszego klipu
    assert clip(second).start == clip(first).end
    n = ws.doc.undo_stack.count()
    QTest.keyClick(ws.timeline, Qt.Key.Key_Left, mods)            # już przylega – bez zmian
    assert ws.doc.undo_stack.count() == n
    w.project.mark_saved()
