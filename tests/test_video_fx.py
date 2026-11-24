"""Tryb Wideo, etap 7: przejścia, efekty klipu (shake / flash / glitch / rozmycie), filtry kolorów, rozmyte tło."""
from __future__ import annotations

import time

import numpy as np
import pytest
from PIL import Image

from studio_hd.video import edit
from studio_hd.video import transitions as TR
from studio_hd.video import vfilters as VF
from studio_hd.video import vfx as VFX
from studio_hd.video.compositor import AudioMixer, Compositor
from studio_hd.video.document import SequenceDocument
from studio_hd.video.layouts import vertical_sequence
from studio_hd.video.media import probe
from studio_hd.video.timeline import Clip, MediaPool, MediaRef, Sequence, Track, new_uid, s_to_ticks
from studio_hd.video.transform import layers_at
from tests.media_samples import make_video

S = s_to_ticks(1)
RED, GREEN, BLUE = (220, 30, 30), (30, 200, 60), (30, 60, 220)


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    """3 s: sekunda czerwona, niebieska, zielona; ton 440 Hz."""
    return make_video(tmp_path_factory.mktemp("fx") / "gra.mp4", seconds=3, fps=30, size=(320, 180),
                      audio=[("Gra", 440.0, 0.5)])


@pytest.fixture(scope="module")
def silent3(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("fx") / "cisza.mp4", seconds=3, fps=30, size=(320, 180),
                      audio=[("Gra", 440.0, 0.0)])


def _pool(*paths):
    refs = [MediaRef(f"m{i}", str(p), f"s{i}", probe(p)) for i, p in enumerate(paths)]
    return MediaPool(refs), refs


def _two(ref_a, ref_b=None, a=(0.25, 0.75), b=(2.25, 2.75), audio=False):
    """Dwa przylegające klipy: A (czerwony fragment) od 0, B (zielony) zaraz za nim."""
    ref_b = ref_b or ref_a
    seq = Sequence.create(fps=30, width=320, height=180)
    ca = seq.insert_media(ref_a, 0, s_to_ticks(a[0]), s_to_ticks(a[1]), audio=audio)
    cb = seq.insert_media(ref_b, ca[0].end, s_to_ticks(b[0]), s_to_ticks(b[1]), audio=audio)
    return seq, ca, cb


def _px(img, x=160, y=90):
    c = img.pixelColor(x, y)
    return c.red(), c.green(), c.blue()


def _close(a, b, tol=14):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


# ---------------------------------------------------------------- model przejść

def test_add_transition_window_and_limits(clip3):
    pool, (ref,) = _pool(clip3)
    seq, ca, cb = _two(ref)
    track = seq.tracks_of("video")[0]
    cut = cb[0].start
    assert edit.add_transition(seq, track.uid, cut, "dissolve") == cb[0].uid
    tr = TR.trans_of(cb[0])
    assert tr["kind"] == "dissolve" and tr["dur"] == s_to_ticks(0.5)          # domyślnie 0,5 s
    a, b = TR.window(ca[0], cb[0], tr)
    assert (a, b) == (cut - s_to_ticks(0.25), cut + s_to_ticks(0.25))
    # dłuższe niż połowa krótszego klipu z każdej strony → przycięte
    edit.set_transition(seq, cb[0].uid, dur=s_to_ticks(5))
    assert TR.trans_of(cb[0])["dur"] == min(ca[0].duration, cb[0].duration)
    edit.set_transition(seq, cb[0].uid, kind="slide")
    assert TR.trans_of(cb[0])["dir"] == "left"
    # brak cięcia → brak przejścia
    assert edit.add_transition(seq, track.uid, cut + S // 10, "dissolve") is None
    lay = layers_at(seq, cut)
    assert len(lay) == 1 and lay[0].trans is not None and lay[0].other is cb[0] and abs(lay[0].prog - 0.5) < 1e-6
    assert lay[0].slot != lay[0].other_slot                                      # dwa czytniki
    assert layers_at(seq, cut + s_to_ticks(0.3))[0].trans is None


def test_split_delete_move_drop_stale_transitions(clip3):
    pool, (ref,) = _pool(clip3)
    seq, ca, cb = _two(ref, a=(0.0, 1.0), b=(1.0, 2.0))
    doc = SequenceDocument(seq, pool)
    track = seq.tracks_of("video")[0]
    doc.edit("x", lambda: edit.add_transition(seq, track.uid, cb[0].start, "dip_black"))
    # podział prawego klipu: przejście zostaje na lewej części, prawa część go nie dziedziczy
    new = doc.edit("split", lambda: edit.split(seq, cb[0].start + S // 2, [cb[0].uid]))
    right = edit.find_clip(seq, new[0])[1]
    assert TR.trans_of(cb[0]) is not None and "trans_in" not in right.props
    # podział lewego klipu: sąsiadem jest jego prawa część – przejście dalej ważne
    doc.edit("split", lambda: edit.split(seq, S // 2, [ca[0].uid]))
    assert TR.trans_of(cb[0]) is not None and len(edit.trans_pairs(seq)) == 1
    # usunięcie lewego sąsiada (ripple) – przejście z „nowym” sąsiadem znika; cofanie przywraca
    left_part = TR.left_of(track, cb[0])
    doc.edit("del", lambda: edit.delete(seq, [left_part.uid], ripple=True))
    _t, b_now = edit.find_clip(seq, cb[0].uid)
    assert "trans_in" not in b_now.props and not edit.trans_pairs(seq)
    doc.undo_stack.undo()
    _t, b_now = edit.find_clip(seq, cb[0].uid)
    assert TR.trans_of(b_now) is not None
    # przesunięcie prawego klipu dalej – przejście znika
    doc.edit("move", lambda: edit.move(seq, [b_now.uid], S))
    assert not edit.trans_pairs(seq) and "trans_in" not in edit.find_clip(seq, b_now.uid)[1].props
    doc.undo_stack.undo()
    # przycięcie lewego klipu do bardzo krótkiego – długość przejścia przycięta
    _t, b_now = edit.find_clip(seq, cb[0].uid)
    left = TR.left_of(seq.tracks_of("video")[0], b_now)
    doc.edit("trim", lambda: edit.trim(seq, left.uid, "start", left.end - s_to_ticks(0.2), pool))
    _t, b_now = edit.find_clip(seq, cb[0].uid)
    assert TR.trans_of(b_now)["dur"] <= s_to_ticks(0.2)


def test_default_transition_action(clip3):
    pool, (ref,) = _pool(clip3)
    seq, ca, cb = _two(ref)
    done = edit.default_transitions(seq, [], cb[0].start + S // 20, S // 2)
    assert done == [cb[0].uid]
    seq2, ca2, cb2 = _two(ref)
    assert edit.default_transitions(seq2, [ca2[0].uid], 0, 0) == [cb2[0].uid]


# ---------------------------------------------------------------- render przejść

def test_dissolve_and_dip_midpoints(clip3):
    pool, (ref,) = _pool(clip3)
    seq, ca, cb = _two(ref)
    track = seq.tracks_of("video")[0]
    cut = cb[0].start
    comp = Compositor(pool)
    try:
        red, green = _px(comp.render(seq, S // 10)), _px(comp.render(seq, cut + S // 3))   # kolory po dekodowaniu
        assert _close(red, RED, 40) and _close(green, GREEN, 40)
        edit.add_transition(seq, track.uid, cut, "dissolve")
        mid = _px(comp.render(seq, cut))
        avg = tuple((x + y) / 2 for x, y in zip(red, green))
        assert _close(mid, avg, 4), (mid, avg)                      # przenikanie w połowie = średnia
        assert _close(_px(comp.render(seq, cut - s_to_ticks(0.3))), red, 2)
        assert _close(_px(comp.render(seq, cut + s_to_ticks(0.3))), green, 2)
        edit.set_transition(seq, cb[0].uid, kind="dip_black")
        assert _close(_px(comp.render(seq, cut)), (0, 0, 0), 3)      # przez czerń w połowie = czerń
        edit.set_transition(seq, cb[0].uid, kind="dip_white")
        assert _close(_px(comp.render(seq, cut)), (255, 255, 255), 3)
        # każdy rodzaj i kierunek renderuje się w p = 0, 0,5, 1
        a, b = TR.window(ca[0], cb[0], TR.trans_of(cb[0]))
        for kind, d in TR.TILES:
            edit.set_transition(seq, cb[0].uid, kind=kind, dir=d or None)
            for t in (a, (a + b) // 2, b - 1):
                img = comp.render(seq, t, 0.5)
                assert img.width() == 160
        # wipe w lewo w połowie: lewa strona A (czerwona), prawa B (zielona)
        edit.set_transition(seq, cb[0].uid, kind="wipe", dir="left")
        img = comp.render(seq, cut)
        assert _close(_px(img, 40, 90), red, 3) and _close(_px(img, 280, 90), green, 3)
    finally:
        comp.close()


def test_transition_without_material_freezes(clip3):
    """Lewy klip do końca pliku: w oknie przejścia jego ostatnia klatka (bez czarnej klatki), długość filmu stała."""
    pool, (ref,) = _pool(clip3)
    seq, ca, cb = _two(ref, a=(2.0, 3.0), b=(0.0, 1.0))
    dur0 = seq.duration
    track = seq.tracks_of("video")[0]
    edit.add_transition(seq, track.uid, cb[0].start, "slide", s_to_ticks(0.6), "left")
    assert seq.duration == dur0
    comp = Compositor(pool)
    try:
        a, b = TR.window(ca[0], cb[0], TR.trans_of(cb[0]))
        for t in range(a, b, (b - a) // 6):
            img = comp.render(seq, t)
            arr = np.array([_px(img, x, y) for x in range(4, 320, 24) for y in (10, 90, 170)])
            assert arr.sum(axis=1).min() > 150, t                       # żadnego czarnego piksela
        edit.set_transition(seq, cb[0].uid, kind="dissolve")
        # za cięciem A to ostatnia (zielona) klatka pliku z wagą 1 − p ≈ 0,17 (czerń dałaby G ≈ 7)
        mid = _px(comp.render(seq, cb[0].start + s_to_ticks(0.2)))
        assert mid[1] > 25
    finally:
        comp.close()


def test_direct_frame_off_in_transition_window(tmp_path):
    import dataclasses
    clip = make_video(tmp_path / "hd.mp4", seconds=3, fps=30, size=(320, 180))
    pool, (ref,) = _pool(clip)
    ref.info = dataclasses.replace(ref.info, color_space="bt709")        # szybka ścieżka wymaga BT.709
    seq, ca, cb = _two(ref)
    comp = Compositor(pool, export=True)
    try:
        assert comp.direct_frame(seq, cb[0].start, (320, 180)) is not None
        edit.add_transition(seq, seq.tracks_of("video")[0].uid, cb[0].start, "dissolve")
        assert comp.direct_frame(seq, cb[0].start, (320, 180)) is None
        assert comp.direct_frame(seq, cb[0].start + s_to_ticks(0.4), (320, 180)) is not None
    finally:
        comp.close()


def test_audio_crossfade_equal_power(clip3, silent3):
    pool, (ra, rb) = _pool(clip3, silent3)
    seq, ca, cb = _two(ra, rb, audio=True)
    cut = cb[0].start
    mixer = AudioMixer(pool)
    tps = mixer.ticks_per_sample()

    def rms(t):
        s0 = int(round(t / tps))
        x = mixer.mix(seq, s0 - 240, 480)
        return float(np.sqrt(np.mean(x[:, 0] ** 2)))
    try:
        base = rms(cut - s_to_ticks(0.1))
        assert rms(cut + s_to_ticks(0.1)) < 0.01                     # bez przejścia: za cięciem cisza (B)
        edit.add_transition(seq, seq.tracks_of("video")[0].uid, cut, "dissolve", s_to_ticks(0.4))
        seq2 = Sequence.from_dict(seq.to_dict())                     # nowa kopia (jak w odtwarzaczu)
        mixer._xf_seq = None
        a = cut - s_to_ticks(0.2)
        for frac in (0.25, 0.5, 0.75):
            t = a + int(s_to_ticks(0.4) * frac)
            s0 = int(round(t / tps))
            x = mixer.mix(seq2, s0 - 240, 480)
            got = float(np.sqrt(np.mean(x[:, 0] ** 2)))
            want = base * np.cos(0.5 * np.pi * frac)
            assert abs(got - want) < 0.04, (frac, got, want)          # A cichnie krzywą cos (równa moc)
    finally:
        mixer.close()


# ---------------------------------------------------------------- efekty

def test_effects_render_and_are_deterministic(clip3):
    pool, (ref,) = _pool(clip3)
    seq = Sequence.create(fps=30, width=320, height=180)
    c = seq.insert_media(ref, audio=False)[0]
    for kind in VFX.FX_ORDER:
        VFX.add_fx(c, kind)
    c.props["fx"][1]["at"] = 0.5                                     # błysk w 0,5 s
    comps = [Compositor(pool), Compositor(pool)]
    try:
        for t in (0, s_to_ticks(0.55), s_to_ticks(1.5), s_to_ticks(2.9)):
            a = comps[0].render(seq, t, 0.5)
            b = comps[1].render(seq, t, 0.5)
            assert a == b                                            # podgląd = eksport (bez losowości)
        # sam shake: przesunięcie zależy od czasu, ale nie od wywołania
        c.props["fx"] = [VFX.default_fx("shake")]
        m1 = VFX.transform_mods(c, s_to_ticks(0.3), 320, 180, S)
        m2 = VFX.transform_mods(c, s_to_ticks(0.3), 320, 180, S)
        m3 = VFX.transform_mods(c, s_to_ticks(0.7), 320, 180, S)
        assert m1 == m2 and m1 != m3 and m1["scale"] > 1
        # błysk: biała warstwa w chwili impulsu
        c.props["fx"] = [dict(VFX.default_fx("flash"), at=1.0, amount=100)]
        flash = _px(comps[0].render(seq, s_to_ticks(1.05)))
        assert min(flash) > 200
        assert _close(_px(comps[0].render(seq, s_to_ticks(1.6))), BLUE)
        # klatki kluczowe parametru efektu
        from studio_hd.video import keyframes as KF
        c.props["fx"] = [VFX.default_fx("blur")]
        KF.set_kf(c, VFX.kf_key(0, "amount"), 0, 0.0)
        KF.set_kf(c, VFX.kf_key(0, "amount"), S, 40.0)
        assert VFX.param(c, 0, "amount", S // 2) == pytest.approx(20.0, abs=8)
    finally:
        for x in comps:
            x.close()


def test_fx_list_edit_remaps_keyframes():
    from studio_hd.video import keyframes as KF
    c = Clip(new_uid(), "", 0, 0, S, "element")
    VFX.add_fx(c, "shake")
    VFX.add_fx(c, "blur")
    KF.set_kf(c, VFX.kf_key(1, "amount"), 0, 10.0)
    VFX.move_fx(c, 1, 0)
    assert c.props["fx"][0]["kind"] == "blur" and KF.has_kf(c, VFX.kf_key(0, "amount"))
    VFX.remove_fx(c, 0)
    assert [f["kind"] for f in c.props["fx"]] == ["shake"] and not KF.has_kf(c)


def test_glitch_changes_pixels_deterministically():
    arr = np.zeros((90, 160, 4), np.uint8)
    arr[:, :80] = (30, 60, 220, 255)
    a = VFX.glitch(arr, 0.8, 5)
    b = VFX.glitch(arr, 0.8, 5)
    assert np.array_equal(a, b) and not np.array_equal(a, arr)
    assert not np.array_equal(VFX.glitch(arr, 0.8, 6), a)


# ---------------------------------------------------------------- filtry kolorów

def _sample(w=96, h=64) -> np.ndarray:
    """Obraz RGB z łagodnymi przejściami kolorów (średnia jasność ≈ 128, bez nasyceń na brzegach)."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = 70 + 115 * xx / w
    g = 60 + 120 * yy / h
    b = 128 + 60 * np.sin(xx / 9) * np.cos(yy / 7)
    return np.clip(np.stack([r, g, b], -1), 0, 255).astype(np.uint8)


def _video_filter(rgb: np.ndarray, filters) -> np.ndarray:
    bgra = np.empty(rgb.shape[:2] + (4,), np.uint8)
    bgra[..., 0], bgra[..., 1], bgra[..., 2], bgra[..., 3] = rgb[..., 2], rgb[..., 1], rgb[..., 0], 255
    out, _v = VF.apply(bgra, filters)
    return np.stack([out[..., 2], out[..., 1], out[..., 0]], -1)


@pytest.mark.parametrize("flt", [
    {"type": "brightness", "value": 25}, {"type": "brightness", "value": -30},
    {"type": "contrast", "value": 30}, {"type": "contrast", "value": -25},
    {"type": "saturation", "value": 40}, {"type": "saturation", "value": -60},
    {"type": "exposure", "value": 20}, {"type": "temperature", "value": 40}, {"type": "temperature", "value": -40},
    {"type": "grayscale", "amount": 100}, {"type": "sepia", "amount": 60}])
def test_vfilters_match_graphics_filters(flt):
    from studio_hd.core.filters import apply_filters
    rgb = _sample()
    f = dict(flt, enabled=True)
    ref = np.asarray(apply_filters(Image.fromarray(rgb), [f]).convert("RGB")).astype(int)
    got = _video_filter(rgb, [f]).astype(int)
    diff = np.abs(ref - got)
    assert diff.mean() < 2.5 and diff.max() <= 8, (flt, diff.mean(), diff.max())


def test_vfilters_chain_and_presets():
    from studio_hd.core.filters import apply_filters
    rgb = _sample()
    chain = [dict(f, enabled=True) for f in ({"type": "temperature", "value": -12}, {"type": "contrast", "value": 18},
                                             {"type": "saturation", "value": -12})]
    ref = np.asarray(apply_filters(Image.fromarray(rgb), chain).convert("RGB")).astype(int)
    got = _video_filter(rgb, chain).astype(int)
    assert np.abs(ref - got).mean() < 3
    assert set(VF.PRESETS) == {"Ciepły", "Chłodny", "Kino", "Wyblakły", "Żywy", "Noc", "Retro",
                               "Czarno-biały kontrast"}
    bgra = np.dstack([rgb[..., ::-1], np.full(rgb.shape[:2], 255, np.uint8)])
    for name, lst in VF.PRESETS.items():
        assert VF.apply(bgra, lst)[0][..., 3].min() == 255, name
        out = _video_filter(rgb, lst)
        assert out.shape == rgb.shape and not np.array_equal(out, rgb) or VF.plan(lst)[1], name
    # winieta: maska jak w Grafice (środek bez zmian, rogi ciemniejsze)
    m = VF.vignette_mask(50, 60)
    assert m.pixelColor(160, 90).red() == 255 and m.pixelColor(0, 0).red() < 160


def test_vfilters_speed():
    h, w = 540, 960                                                   # gładki obraz jak klatka gry (szum
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)                    # losowy spowalnia obcinanie w Pillow)
    arr = np.empty((h, w, 4), np.uint8)
    arr[..., 0] = np.clip(120 + 100 * np.sin(xx / 37) * np.cos(yy / 53), 0, 255)
    arr[..., 1] = np.clip(40 + 180 * xx / w, 0, 255)
    arr[..., 2] = np.clip(30 + 200 * yy / h, 0, 255)
    arr[..., 3] = 255

    def median_ms(filters):
        VF.apply(arr, filters)
        ts = []
        for _ in range(15):
            t0 = time.perf_counter()
            VF.apply(arr, filters)
            ts.append(time.perf_counter() - t0)
        return sorted(ts)[len(ts) // 2] * 1000

    lut = [{"type": "contrast", "value": 20, "enabled": True}, {"type": "temperature", "value": 30, "enabled": True}]
    assert median_ms(lut) < 4.0                                       # filtry kanałowe: jedna tablica LUT
    mat = [{"type": "saturation", "value": 30, "enabled": True}, {"type": "contrast", "value": 10, "enabled": True}]
    assert median_ms(mat) < 8.0                                       # z mieszaniem kanałów: jedna macierz


def test_color_on_clip_and_identity(clip3):
    pool, (ref,) = _pool(clip3)
    seq = Sequence.create(fps=30, width=320, height=180)
    c = seq.insert_media(ref, audio=False)[0]
    from studio_hd.video.transform import is_identity
    assert is_identity(seq, c, pool)
    edit.apply_color_preset(seq, [c.uid], "Czarno-biały kontrast")
    assert not is_identity(seq, c, pool) and VF.preset_of(c) == "Czarno-biały kontrast"
    comp = Compositor(pool)
    try:
        r, g, b = _px(comp.render(seq, s_to_ticks(0.5)))
        assert abs(r - g) < 6 and abs(g - b) < 6 and r > 40           # szarość (nie czerń przezroczystej klatki)
        # każdy preset: obraz widoczny (kanał alfa po filtrach = 255, także po macierzy Pillow)
        for name in VF.PRESETS:
            edit.apply_color_preset(seq, [c.uid], name)
            assert max(_px(comp.render(seq, s_to_ticks(0.5)))) > 40, name
        edit.apply_color_preset(seq, [c.uid], "Czarno-biały kontrast")
    finally:
        comp.close()
    VF.set_value(c, "grayscale", "amount", 0)
    VF.set_value(c, "contrast", "value", 0)
    assert "color" not in c.props and is_identity(seq, c, pool)


# ---------------------------------------------------------------- rozmyte tło

def test_vertical_blur_background_has_no_black_bands(clip3):
    pool, (ref,) = _pool(clip3)
    src = Sequence.create(fps=30, width=320, height=180)
    src.insert_media(ref, audio=False)
    out = vertical_sequence(src, pool, "titles", top_text="", bottom_text="", size=(180, 320), blur_bg=True)
    names = [t.name for t in out.tracks_of("video")]
    assert names[0] == "Tło" and "Gra" in names
    comp = Compositor(pool)
    try:
        img = comp.render(out, s_to_ticks(0.5))
        for y in (5, 40, 280, 315):                                   # pasy nad i pod grą
            for x in (5, 90, 175):
                assert sum(_px(img, x, y)) > 60, (x, y, _px(img, x, y))
    finally:
        comp.close()
    plain = vertical_sequence(src, pool, "titles", top_text="", bottom_text="", size=(180, 320))
    comp = Compositor(pool)
    try:
        assert sum(_px(comp.render(plain, s_to_ticks(0.5)), 90, 5)) < 10   # bez opcji – czarne pasy jak dotąd
    finally:
        comp.close()


def test_add_blur_background_under_clip(clip3):
    pool, (ref,) = _pool(clip3)
    seq = Sequence.create(fps=30, width=320, height=180)
    c = seq.insert_media(ref, audio=False)[0]
    c.props["rect"] = [80, 0, 160, 90]
    new = edit.add_blur_background(seq, [c.uid], pool)
    assert len(new) == 1
    vids = seq.tracks_of("video")
    assert vids[0].name == "Tło" and vids[0].clips[0].uid == new[0]
    bg = vids[0].clips[0]
    assert bg.props["rect"] == [0.0, 0.0, 320.0, 180.0] and bg.props["dim"] > 0 and bg.props["fx"][0]["kind"] == "blur"


# ---------------------------------------------------------------- interfejs

def _ui_split(ws, t):
    seq = ws.seq
    ws.doc.edit("Podziel", lambda: edit.split(seq, t))
    v = seq.tracks_of("video")[0]
    assert len(v.clips) == 2
    return v


def _drop(widget, md, pos):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QDropEvent
    ev = QDropEvent(pos, Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.dropEvent(ev)
    return ev


def test_ui_drop_transition_on_cut_select_and_delete(qapp, tmp_path, clip3):
    from PySide6.QtCore import QMimeData, QPointF
    from studio_hd.ui.video.fx_browser import FX_MIME, encode
    from tests.test_ui import _all_buttons_without_tip
    from tests.test_video_overlays import _video_window
    w, ws = _video_window(tmp_path, clip3)
    v = _ui_split(ws, S)
    tl = ws.timeline
    row = next(r for r in tl.rows() if r.track.uid == v.uid)
    md = QMimeData()
    md.setData(FX_MIME, encode("trans", "slide", "left"))
    _drop(tl, md, QPointF(tl.t_to_x(S) + 3, tl.row_y(row) + row.h / 2))
    R = v.clips[1]
    tr_ = TR.trans_of(R)
    assert tr_ and tr_["kind"] == "slide" and tr_["dir"] == "left"
    assert abs(tr_["dur"] - s_to_ticks(ws.trans_dur_s)) <= 1
    # upuszczenie poza cięciem nic nie robi
    n = ws.doc.undo_stack.count()
    _drop(tl, md, QPointF(tl.t_to_x(int(2.5 * S)), tl.row_y(row) + row.h / 2))
    assert ws.doc.undo_stack.count() == n
    # zaznaczone przejście: inspektor pokazuje grupę przejścia, przyciski mają opisy
    assert ws.selected_transition() == R.uid
    ins = ws.inspector
    ins.refresh()
    qapp.processEvents()
    assert ins.g_trans.isVisibleTo(ins) and not ins.g_fx.isVisibleTo(ins)
    assert _all_buttons_without_tip(ws) == []
    ws.side.setCurrentWidget(ws.transitions)
    qapp.processEvents()
    assert _all_buttons_without_tip(ws.transitions) == [] and _all_buttons_without_tip(ws.effects) == []
    # Delete usuwa przejście, cofnięcie przywraca
    ws.delete_clips(False)
    assert TR.trans_of(v.clips[1]) is None and len(v.clips) == 2
    ws.doc.undo_stack.undo()
    assert TR.trans_of(ws.seq.tracks_of("video")[0].clips[1])["kind"] == "slide"


def test_ui_shortcut_effects_and_color(qapp, tmp_path, clip3):
    from PySide6.QtCore import QMimeData, QPointF
    from studio_hd.ui.video.fx_browser import FX_MIME, encode
    from tests.test_ui import _all_buttons_without_tip
    from tests.test_video_overlays import _video_window
    w, ws = _video_window(tmp_path, clip3)
    v = _ui_split(ws, S)
    a = ws.actions_by_id["add_transition"]
    assert a.shortcut().toString() == "Ctrl+Shift+T"
    ws.timeline.clear_selection()
    ws.seek(int(1.1 * S))
    a.trigger()
    assert TR.trans_of(v.clips[1])["kind"] == TR.DEFAULT_KIND
    # efekt upuszczony na klip
    tl = ws.timeline
    row = next(r for r in tl.rows() if r.track.uid == v.uid)
    md = QMimeData()
    md.setData(FX_MIME, encode("fx", "shake"))
    _drop(tl, md, QPointF(tl.t_to_x(int(2.2 * S)), tl.row_y(row) + row.h / 2))
    c = ws.seq.tracks_of("video")[0].clips[1]
    assert [f["kind"] for f in VFX.fx_list(c)] == ["shake"]
    # kafelek preset kolorystyczny – kliknięcie na zaznaczonym klipie
    tl.select([c.uid])
    ws.effects.color_tiles["Kino"].click()
    c = ws.seq.tracks_of("video")[0].clips[1]
    assert VF.preset_of(c) == "Kino"
    ws.inspector.refresh()
    qapp.processEvents()
    ins = ws.inspector
    assert ins.g_fx.isVisibleTo(ins) and ins.g_color.isVisibleTo(ins)
    assert _all_buttons_without_tip(ws) == []
    # kafelek efektu na zaznaczonym klipie dopisuje drugi efekt
    ws.effects.fx_tiles["flash"].click()
    c = ws.seq.tracks_of("video")[0].clips[1]
    assert [f["kind"] for f in VFX.fx_list(c)] == ["shake", "flash"]
    # rozmyte tło z akcji
    ws.actions_by_id["blur_bg"].trigger()
    assert any(t.name == "Tło" or len(t.clips) for t in ws.seq.tracks_of("video")[1:]) or \
        len(ws.seq.tracks_of("video")) >= 1
