"""Tryb Wideo, etap 5: prędkość, stopklatka, odwrócenie, klatki kluczowe, animacje i presety tekstu, zoom."""
from __future__ import annotations

import numpy as np
import pytest

from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video import presets as P
from studio_hd.video import timemap as TM
from studio_hd.video import transform as T
from studio_hd.video.compositor import AudioMixer, Compositor
from studio_hd.video.elements import ElementRenderer, text_element
from studio_hd.video.media import AudioTrack, MediaInfo, probe
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, frame_ticks, s_to_ticks
from tests.media_samples import make_video

S = s_to_ticks(1)
RED, BLUE, GREEN = (220, 30, 30), (30, 60, 220), (30, 200, 60)


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("anim") / "gra.mp4", seconds=3, fps=30, size=(320, 180),
                      audio=[("Gra", 440.0, 0.5)])


def _fake(duration=60.0, audio=1):
    info = MediaInfo(path="x.mp4", size=1, duration=duration, has_video=True, width=1920, height=1080,
                     fps_num=60, fps_den=1, audio=[AudioTrack(i + 1, i, "aac", 2, 48000) for i in range(audio)])
    ref = MediaRef("m1", "x.mp4", "sig", info)
    return MediaPool([ref]), ref


def _seq(clip, w=320, h=180):
    ref = MediaRef("m1", str(clip), "s", probe(clip))
    seq = Sequence.create(fps=30, width=w, height=h)
    clips = seq.insert_media(ref)
    return seq, MediaPool([ref]), clips


def _near(rgb, want, tol=40):
    return all(abs(a - b) <= tol for a, b in zip(rgb, want))


def _px(img, x, y):
    c = img.pixelColor(int(x), int(y))
    return c.red(), c.green(), c.blue()


# ---------------------------------------------------------------- model czasu

def test_speed_duration_split_trim_keep_source():
    pool, ref = _fake()
    seq = Sequence.create(fps=60)
    v, a = seq.insert_media(ref, src_in=0, src_out=10 * S)
    assert edit.set_speed(seq, [v.uid], 0.5, pool)
    assert v.duration == a.duration == 20 * S and seq.duration == 20 * S
    assert TM.src_time(v, 6 * S) == 3 * S and TM.timeline_time(v, 3 * S) == 6 * S
    # podział: źródło w każdym miejscu takie samo jak przed podziałem
    before = {t: TM.src_time(v, t) for t in (S, 7 * S, 13 * S, 19 * S)}
    new = edit.split(seq, 7 * S, [v.uid])
    right = edit.find_clip(seq, [u for u in new if edit.find_clip(seq, u)[1].stream == "video"][0])[1]
    assert v.end == right.start == 7 * S and right.end == 20 * S
    for t, src in before.items():
        c = v if t < 7 * S else right
        assert abs(TM.src_time(c, t) - src) <= 1
    # przycięcie końca prawej części o 2 s osi = 1 s źródła
    assert edit.trim(seq, right.uid, "end", 18 * S, pool)
    assert right.end == 18 * S and right.src_out == 9 * S
    # przycięcie początku: klatka pod t=10 s zostaje ta sama
    src10 = TM.src_time(right, 10 * S)
    assert edit.trim(seq, right.uid, "start", 9 * S, pool)
    assert abs(TM.src_time(right, 10 * S) - src10) <= 1
    # 2× – dwa razy krócej, limit materiału przy wydłużaniu
    seq2 = Sequence.create(fps=60)
    v2, _a2 = seq2.insert_media(ref, src_in=10 * S, src_out=20 * S)
    assert edit.set_speed(seq2, [v2.uid], 2.0, pool) and v2.duration == 5 * S
    assert edit.trim(seq2, v2.uid, "end", 100 * S, pool)
    assert v2.src_out == 60 * S and v2.end == 25 * S                  # (60-10)/2 s
    edit.move(seq2, [v2.uid], 3 * S)
    assert TM.src_time(v2, 4 * S) == 12 * S                            # przesunięcie nie zmienia czasu źródła


def test_speed_change_refused_when_overlapping_next():
    pool, ref = _fake()
    seq = Sequence.create(fps=60)
    v, _a = seq.insert_media(ref, src_in=0, src_out=10 * S)
    seq.insert_media(ref, at=10 * S, src_in=0, src_out=5 * S)
    assert not edit.set_speed(seq, [v.uid], 0.5, pool) and v.duration == 10 * S
    assert edit.set_speed(seq, [v.uid], 2.0, pool) and v.duration == 5 * S
    assert edit.set_speed(seq, [v.uid], 1.0, pool) and "speed" not in v.props and v.duration == 10 * S


def test_freeze_frame_ripples_track_and_audio():
    pool, ref = _fake()
    seq = Sequence.create(fps=60)
    v, a = seq.insert_media(ref, src_in=0, src_out=10 * S)
    uid = edit.freeze_frame(seq, 4 * S, [v.uid], pool)
    f = edit.find_clip(seq, uid)[1]
    assert TM.is_freeze(f) and f.start == 4 * S and f.duration == 2 * S
    assert f.src_out - f.src_in == round(frame_ticks(60)) and f.src_in == 4 * S
    assert TM.src_time(f, 5 * S) == 4 * S
    vt, at = seq.tracks_of("video")[0], seq.tracks_of("audio")[0]
    assert [(c.start, c.end) for c in vt.sorted_clips()] == [(0, 4 * S), (4 * S, 6 * S), (6 * S, 12 * S)]
    assert [(c.start, c.end) for c in at.sorted_clips()] == [(0, 4 * S), (6 * S, 12 * S)]   # cisza w stopklatce
    assert seq.duration == 12 * S
    # stopklatka wydłuża się dowolnie (bez końca materiału)
    edit.delete(seq, [c.uid for c in vt.clips if c.start == 6 * S], ripple=False)
    assert edit.trim(seq, uid, "end", 30 * S, pool) and f.duration == 26 * S


def test_reverse_maps_end_first():
    pool, ref = _fake()
    seq = Sequence.create(fps=60)
    v, _a = seq.insert_media(ref, src_in=2 * S, src_out=6 * S)
    edit.set_reverse(seq, [v.uid], True)
    assert TM.src_time(v, 0) == 6 * S - 1 and TM.src_time(v, v.duration - 1) == 2 * S
    new = edit.split(seq, S, [v.uid])
    right = next(edit.find_clip(seq, u)[1] for u in new if edit.find_clip(seq, u)[1].stream == "video")
    assert (v.src_in, v.src_out) == (5 * S, 6 * S) and (right.src_in, right.src_out) == (2 * S, 5 * S)
    assert not T.is_identity(seq, v, pool)


# ---------------------------------------------------------------- klatki kluczowe

def test_ease_curves_and_interpolation():
    for name in KF.EASES:
        assert KF.ease(name, 0) == pytest.approx(0, abs=1e-9)
        assert KF.ease(name, 1) == pytest.approx(1, abs=1e-9)
    assert KF.ease("linear", 0.5) == 0.5 and KF.ease("ease_in_out", 0.5) == pytest.approx(0.5)
    assert KF.ease("ease_in", 0.5) < 0.5 < KF.ease("ease_out", 0.5) and KF.ease("hold", 0.5) == 0
    assert KF.ease("spring", 0.25) > 1.0                              # sprężyna przestrzeliwuje
    assert 0 < KF.ease("bounce", 0.5) < 1
    pool, ref = _fake()
    seq = Sequence.create(fps=60)
    v, _a = seq.insert_media(ref, src_in=0, src_out=10 * S)
    KF.set_kf(v, "opacity", 0, 0.0, "linear")
    KF.set_kf(v, "opacity", 2 * S, 100.0, "linear")
    KF.set_kf(v, "rect", 0, [0, 0, 100, 50], "linear")
    KF.set_kf(v, "rect", 2 * S, [100, 50, 200, 100], "linear")
    assert KF.value_at(v, "opacity", S) == pytest.approx(50)
    assert KF.value_at(v, "opacity", -S) == 0 and KF.value_at(v, "opacity", 5 * S) == 100
    assert KF.value_at(v, "rect", S) == pytest.approx([50, 25, 150, 75])
    assert T.clip_rect(seq, v, pool, S) == pytest.approx([50, 25, 150, 75])
    assert T.clip_opacity(v, S) == pytest.approx(50) and not T.is_identity(seq, v, pool)
    KF.set_kf(v, "opacity", 2 * S + 3, 80.0, tol=100)                 # ta sama klatka (w tolerancji)
    assert len(KF.kf_list(v, "opacity")) == 2 and KF.value_at(v, "opacity", 2 * S) == 80
    KF.apply_value(v, "rot", 15.0, S)                                 # bez klatek – wartość stała
    assert v.props["rot"] == 15.0 and not KF.has_kf(v, "rot")
    KF.apply_value(v, "opacity", 30.0, S)                             # z klatkami – auto-klucz
    assert len(KF.kf_list(v, "opacity")) == 3 and KF.value_at(v, "opacity", S) == 30
    assert KF.remove_kf(v, S) == 1 and KF.kf_times(v) == [0, 2 * S]


def test_split_and_trim_keep_keyframed_animation(clip3, qapp):
    seq, pool, (v, _a) = _seq(clip3)
    KF.set_kf(v, "rect", 0, [0, 0, 320, 180], "ease_in_out")
    KF.set_kf(v, "rect", int(2 * S), [160, 90, 80, 45], "ease_in_out")
    KF.set_kf(v, "opacity", int(0.5 * S), 100.0, "spring")
    KF.set_kf(v, "opacity", int(2.5 * S), 20.0, "spring")
    times = [int(x * S) for x in (0.3, 0.9, 1.4, 2.2)]
    comp = Compositor(pool)
    before = [comp.render(seq, t, 1.0) for t in times]
    rects = [T.clip_rect(seq, v, pool, t) for t in times]
    edit.split(seq, S, [v.uid])
    after = [comp.render(seq, t, 1.0) for t in times]
    for t, a, b, r in zip(times, before, after, rects):
        c = next(c for _t, c in edit.clips_at(seq, t) if c.stream == "video")
        assert T.clip_rect(seq, c, pool, t) == pytest.approx(r, abs=1e-3)
        assert a == b, f"klatka w {t / S:.1f} s różni się po podziale"
    # przycięcie początku prawej części: animacja zostaje w tym samym miejscu osi
    right = next(c for c in seq.tracks_of("video")[0].clips if c.start == S)
    r14 = T.clip_rect(seq, right, pool, int(1.4 * S))
    assert edit.trim(seq, right.uid, "start", int(1.2 * S), pool)
    assert T.clip_rect(seq, right, pool, int(1.4 * S)) == pytest.approx(r14, abs=1e-3)
    comp.close()


def test_compositor_opacity_from_keyframes_halfway(clip3, qapp):
    seq, pool, (v, _a) = _seq(clip3)
    KF.set_kf(v, "opacity", 0, 0.0, "linear")
    KF.set_kf(v, "opacity", S, 100.0, "linear")
    comp = Compositor(pool)
    r = _px(comp.render(seq, int(0.5 * S), 1.0), 160, 90)[0]
    assert 90 <= r <= 130                                             # ok. połowa czerwieni (220)
    assert _px(comp.render(seq, int(1.5 * S), 1.0), 160, 90)[2] > 180   # druga sekunda: niebieski, pełne krycie
    assert comp.direct_frame(seq, int(0.5 * S), (320, 180)) is None
    comp.close()


# ---------------------------------------------------------------- obraz: prędkość, odwrócenie, stopklatka

def test_render_speed_reverse_and_freeze(clip3, qapp):
    seq, pool, (v, a) = _seq(clip3)
    comp = Compositor(pool)
    assert edit.set_speed(seq, [v.uid], 0.5, pool) and seq.duration == 6 * S
    assert _near(_px(comp.render(seq, int(1.5 * S), 1.0), 160, 90), RED)       # źródło 0,75 s
    assert _near(_px(comp.render(seq, int(3.2 * S), 1.0), 160, 90), BLUE)      # źródło 1,6 s
    assert edit.set_speed(seq, [v.uid], 2.0, pool) and seq.duration == int(1.5 * S)
    assert _near(_px(comp.render(seq, int(1.2 * S), 1.0), 160, 90), GREEN)     # źródło 2,4 s
    edit.set_speed(seq, [v.uid], 1.0, pool)
    edit.set_reverse(seq, [v.uid], True)
    assert _near(_px(comp.render(seq, 0, 1.0), 160, 90), GREEN)                # pierwsza = ostatnia źródła
    assert _near(_px(comp.render(seq, int(2.9 * S), 1.0), 160, 90), RED)
    reader = next(iter(comp.readers._items.values()))
    seeks = reader.seeks
    for i in range(1, 20):                                                     # wstecz bez seek co klatkę
        comp.render(seq, int(i * S / 30), 1.0)
    assert reader.seeks - seeks <= 2
    edit.set_reverse(seq, [v.uid], False)
    uid = edit.freeze_frame(seq, int(1.5 * S), [v.uid], pool)
    assert uid and _near(_px(comp.render(seq, int(3.0 * S), 1.0), 160, 90), BLUE)   # stopklatka z 1,5 s
    assert _near(_px(comp.render(seq, int(3.6 * S), 1.0), 160, 90), BLUE)
    comp.close()


def test_audio_speed_changes_length_not_energy(clip3):
    seq, pool, (v, a) = _seq(clip3)
    mixer = AudioMixer(pool)
    n1 = int(round(a.duration / mixer.ticks_per_sample()))
    ref = mixer.mix(seq, 0, n1)
    rms1 = float(np.sqrt(np.mean(ref[2000:-2000] ** 2)))
    edit.set_speed(seq, [v.uid], 2.0, pool)
    n2 = int(round(a.duration / mixer.ticks_per_sample()))
    assert n2 == pytest.approx(n1 / 2, abs=2)
    fast = mixer.mix(seq, 0, n2 + 4800)
    rms2 = float(np.sqrt(np.mean(fast[2000:n2 - 2000] ** 2)))
    assert rms2 == pytest.approx(rms1, rel=0.1)
    assert np.abs(fast[n2 + 200:]).max() < 1e-4                        # po końcu klipu – cisza
    edit.set_speed(seq, [v.uid], 0.5, pool)
    n3 = int(round(a.duration / mixer.ticks_per_sample()))
    assert n3 == pytest.approx(n1 * 2, abs=2)
    slow = mixer.mix(seq, 0, n3)
    assert float(np.sqrt(np.mean(slow[4000:-4000] ** 2))) == pytest.approx(rms1, rel=0.1)
    edit.set_audio_muted(seq, [v.uid], True)
    assert np.abs(mixer.mix(seq, 0, 4800)).max() == 0
    mixer.close()


# ---------------------------------------------------------------- presety tekstu

def test_all_presets_render_at_start_middle_end(qapp):
    from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
    assert len(P.PRESETS) == 10
    assert set(P.presets_for("loop")) == {"shake", "neon"} and len(P.presets_for("in")) == 8
    seq = Sequence.create(fps=30, width=640, height=360)
    data = text_element("ALA MA KOTA", BUILTIN_TEXT_STYLES["YouTube klasyk"], 60)
    pool = MediaPool()
    comp = Compositor(pool)
    for pid, preset in P.PRESETS.items():
        c = seq.insert_element(data, 0, 2 * S)
        if "loop" in preset.kinds:
            c.props["anim_loop"] = {"preset": pid}
        else:
            c.props["anim_in"] = {"preset": pid, "dur": int(0.8 * S)}
            c.props["anim_out"] = {"preset": pid, "dur": int(0.8 * S)}
        for t in (0, int(0.4 * S), S, int(2 * S) - 1):
            img = comp.render(seq, t, 1.0)
            assert not img.isNull()
        assert not T.is_identity(seq, c, pool)
        seq.tracks_of("overlay")[0].clips.clear()
    comp.close()


def test_typewriter_reveals_growing_chars_with_constant_size(qapp):
    from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
    data = text_element("HEJ TO JA", BUILTIN_TEXT_STYLES["YouTube klasyk"], 80)
    er = ElementRenderer()
    full, mx, my = er.render(data, data["w"], data["h"])
    counts, sizes = [], []
    for k in range(0, 11):
        img, mx2, my2 = er.render_anim(data, data["w"], data["h"], k / 10, "chars")
        sizes.append((img.width(), img.height(), mx2, my2))
        arr = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(img.height(), -1)[:, 3::4]
        counts.append(int((arr > 128).sum()))
    assert len(set(sizes)) == 1 and sizes[0][:2] == (full.width(), full.height())
    assert counts[0] == 0 and all(a <= b for a, b in zip(counts, counts[1:])) and counts[-1] > counts[5] > 0
    words = [er.render_anim(data, data["w"], data["h"], k / 3, "words")[0] for k in range(4)]
    assert len({w.cacheKey() for w in words}) == 4
    blur, bx, _by = er.render_anim(data, data["w"], data["h"], None, "chars", 10)
    assert bx > mx and blur.width() > full.width()


def test_anim_spans_fit_short_clip_and_split():
    seq = Sequence.create(fps=30)
    c = seq.insert_element({"w": 100, "h": 50, "items": []}, 0, S)
    c.props["anim_in"] = {"preset": "pop", "dur": S}
    c.props["anim_out"] = {"preset": "slide", "dur": S}
    c.props["anim_loop"] = {"preset": "shake"}
    di, do = P.anim_spans(c)
    assert di + do <= S and di == do
    ctx = {"w": 1920, "h": 1080, "rect": [0, 0, 100, 50]}
    assert P.anim_at(c, 0, ctx)["scale"] == pytest.approx(0, abs=1e-6)
    shake = P.anim_at(c, int(0.5 * S), ctx)["dx"]
    new = edit.split(seq, int(0.5 * S))
    right = edit.find_clip(seq, new[0])[1]
    assert "anim_out" not in c.props and "anim_in" not in right.props
    assert P.anim_at(right, 0, ctx)["dx"] == pytest.approx(shake)              # ruch ciągły na cięciu


# ---------------------------------------------------------------- zoom na fragment

def test_zoom_region_adds_crop_keyframes(clip3, qapp):
    seq, pool, (v, _a) = _seq(clip3)
    assert edit.add_zoom(seq, v.uid, 0, [0.5, 0.5, 0.5, 0.5], pool, times=(0.5, 1.0, 0.5))
    times = KF.kf_times(v, ("crop",))
    assert times == [0, int(0.5 * S), int(1.5 * S), 2 * S]
    assert T.crop_of(v, S) == pytest.approx([0.5, 0.5, 0.0, 0.0])
    assert T.crop_of(v, int(2.5 * S)) == pytest.approx([0, 0, 0, 0])
    comp = Compositor(pool)
    img = comp.render(seq, S, 1.0)                                    # 2× zbliżenie prawego dolnego rogu
    assert not img.isNull()
    comp.close()
    # klip krótszy niż domyślny zoom – czasy skrócone do końca klipu
    seq2, pool2, (v2, _a2) = _seq(clip3)
    assert edit.add_zoom(seq2, v2.uid, 2 * S, [0, 0, 0.5, 0.5], pool2)
    assert max(KF.kf_times(v2)) < v2.duration


def test_export_with_animation_and_slow_clip(clip3, tmp_path, qapp):
    from studio_hd.video import export as E
    seq, pool, (v, _a) = _seq(clip3)
    v.src_out = S
    _a.src_out = S
    assert edit.set_speed(seq, [v.uid], 0.5, pool)
    data = text_element("POP", None, 40)
    c = seq.insert_element(data, 0, int(1.5 * S))
    c.props["anim_in"] = {"preset": "pop", "dur": int(0.5 * S)}
    out = tmp_path / "anim.mp4"
    res = E.export_sequence(E.ExportJob(seq, pool, str(out)))
    assert res.frames == round(2.0 * 30)
    info = probe(out)
    assert info.duration == pytest.approx(2.0, abs=0.1) and info.audio


# ---------------------------------------------------------------- interfejs

def _video_window(tmp_path, clip):
    from tests.test_video_overlays import _video_window as vw
    return vw(tmp_path, clip)


def _drag(widget, start, end, steps=5, mods=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    mods = mods or Qt.KeyboardModifier.NoModifier
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, mods, start.toPoint())
    for i in range(1, steps + 1):
        QTest.mouseMove(widget, (start + (end - start) * (i / steps)).toPoint())
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, mods, end.toPoint())


def test_ui_keyframe_button_and_autokey_from_preview(qapp, tmp_path, clip3):
    from PySide6.QtCore import QPointF
    from tests.test_ui import _all_buttons_without_tip
    w, ws = _video_window(tmp_path, clip3)
    seq = ws.seq
    vc = seq.tracks_of("video")[0].clips[0]
    ws.timeline.select([vc.uid])
    ws.seek(int(0.5 * S))
    qapp.processEvents()
    ins = ws.inspector
    assert ins.g_anim.isVisibleTo(ins) and ins.g_speed.isVisibleTo(ins)
    assert _all_buttons_without_tip(ws) == []
    ins.kf_btns["rect"][1].click()                               # ◆ – klatka położenia w 0,5 s
    vc = ws.selected_visual_clip()
    assert KF.kf_times(vc, ("rect",)) == [int(0.5 * S) - 0] and ins.kf_btns["rect"][1].isChecked()
    ws.seek(int(1.5 * S))
    qapp.processEvents()
    assert not ins.kf_btns["rect"][1].isChecked() and ins.kf_btns["rect"][0].isEnabled()
    ed = ws.preview_editor
    r0 = T.clip_rect(seq, vc, ws.doc.pool, ws._t())
    start = ed.to_widget(r0[0] + r0[2] / 2, r0[1] + r0[3] / 2)
    n = ws.doc.undo_stack.count()
    _drag(ws.preview, start, start + QPointF(30, 0))
    vc = ws.selected_visual_clip()
    assert len(KF.kf_list(vc, "rect")) == 2 and ws.doc.undo_stack.count() == n + 1        # auto-klucz
    assert T.clip_rect(seq, vc, ws.doc.pool, int(0.5 * S))[0] == pytest.approx(r0[0])
    assert T.clip_rect(seq, vc, ws.doc.pool, int(1.5 * S))[0] > r0[0] + 10
    # pole krycia z klatkami – też auto-klucz; bez klatek – wartość stała
    ins.opacity.spin.setValue(50)
    assert ws.selected_visual_clip().props["opacity"] == 50 and not KF.has_kf(ws.selected_visual_clip(), "opacity")
    # romb na osi czasu: Delete usuwa zaznaczoną klatkę
    tl = ws.timeline
    tl.zoom_fit()
    tl.repaint()
    hit = next(h for h in tl._kf_hits if h[2] == int(1.5 * S))
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    QTest.mouseClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, hit[0].center().toPoint())
    assert tl.kf_sel == (vc.uid, int(1.5 * S))
    ws.actions_by_id["delete"].trigger()
    vc = ws.selected_visual_clip()
    assert vc is not None and KF.kf_times(vc) == [int(0.5 * S)]
    w.project.mark_saved()


def test_ui_speed_freeze_reverse_titles_zoom(qapp, tmp_path, clip3):
    w, ws = _video_window(tmp_path, clip3)
    seq = ws.seq
    vc = seq.tracks_of("video")[0].clips[0]
    ws.timeline.select([vc.uid])
    ins = ws.inspector
    b = next(b for sp, b in ins.speed_btns if sp == 0.5)
    b.click()
    assert seq.duration == 6 * S and all(c.duration == 6 * S for _t, c in edit.all_clips(seq))
    assert b.isChecked()
    ins.mute.setChecked(True)
    assert seq.tracks_of("audio")[0].clips[0].props.get("muted")
    ws.doc.undo_stack.undo()
    ws.doc.undo_stack.undo()
    assert seq.duration == 3 * S
    ins.reverse.setChecked(True)
    assert TM.is_reversed(seq.tracks_of("video")[0].clips[0])
    ins.reverse.setChecked(False)
    # stopklatka w głowicy
    ws.seek(S)
    ws.timeline.clear_selection()
    ws.actions_by_id["freeze"].trigger()
    assert seq.duration == 5 * S
    f = ws.selected_visual_clip()
    assert TM.is_freeze(f) and f.start == S
    ws.doc.undo_stack.undo()
    # zoom na fragment: prostokąt na podglądzie → klatki kadru
    ws.seek(int(0.2 * S))
    ws.actions_by_id["zoom_region"].trigger()
    ed = ws.preview_editor
    assert ed.zoom is not None and ed.zoom_bar.isVisible()
    from tests.test_ui import _all_buttons_without_tip
    assert _all_buttons_without_tip(ed.zoom_bar) == []
    ed.zoom_ok.click()
    vc = seq.tracks_of("video")[0].clips[0]
    assert ed.zoom is None and len(KF.kf_list(vc, "crop")) == 4
    assert T.crop_of(vc, int(1.5 * S)) == pytest.approx([0.25, 0.25, 0.25, 0.25])
    # Tytuły: przycisk presetu wstawia napis z animacją
    ws.seek(0)
    ws.titles.buttons["typewriter"].click()
    c = ws.selected_visual_clip()
    assert c.stream == "element" and c.props["anim_in"]["preset"] == "typewriter"
    assert _all_buttons_without_tip(ws.titles) == []
    ins.anim["out"][0].setCurrentIndex(ins.anim["out"][0].findData("slide"))
    ins._apply_anim("out", preset_changed=True)
    assert ws.selected_visual_clip().props["anim_out"]["preset"] == "slide"
    ws.render_frame(int(0.3 * S))
    w.project.mark_saved()


def test_project_roundtrip_keeps_animation_props(qapp, tmp_path, clip3):
    seq, pool, (v, a) = _seq(clip3)
    edit.set_speed(seq, [v.uid], 0.5, pool)
    KF.set_kf(v, "opacity", 0, 10.0)
    v.props["anim_in"] = {"preset": "pop", "dur": S}
    back = Sequence.from_dict(seq.to_dict())
    v2 = back.tracks_of("video")[0].clips[0]
    assert v2.duration == v.duration and v2.props["kf"] == v.props["kf"] and v2.props["anim_in"]["preset"] == "pop"
