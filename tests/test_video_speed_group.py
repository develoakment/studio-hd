"""Tryb Wideo, etap 35: prędkość filmu razem z napisami (zaznaczenie i klocek zagnieżdżony) oraz
„Rozciągnij górne bloczki do następnego”."""
from __future__ import annotations

import numpy as np
import pytest

from studio_hd.video import edit
from studio_hd.video import elements as EL
from studio_hd.video import nesting as NS
from studio_hd.video import timemap as TM
from studio_hd.video.compositor import AudioMixer, Compositor, _qimage_array
from studio_hd.video.media import AudioTrack, MediaInfo, probe
from studio_hd.video.snapshot import freeze
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks
from tests.media_samples import make_video

S = s_to_ticks(1)


def _fake(duration=60.0):
    info = MediaInfo(path="x.mp4", size=1, duration=duration, has_video=True, width=1920, height=1080,
                     fps_num=60, fps_den=1, audio=[AudioTrack(1, 0, "aac", 2, 48000)])
    ref = MediaRef("m1", "x.mp4", "sig", info)
    return MediaPool([ref]), ref


def _film_with_captions():
    """Film 0–10 s, napisy [2, 4) i [6, 7) na jednej ścieżce + niezaznaczony [8, 9) na tej samej."""
    pool, ref = _fake()
    seq = Sequence.create(fps=60)
    v, a = seq.insert_media(ref, src_in=0, src_out=10 * S)
    t1 = seq.insert_element(EL.text_element("A"), 2 * S, 2 * S)
    track = edit.find_clip(seq, t1.uid)[0]
    t2 = seq.insert_element(EL.text_element("B"), 6 * S, S, track)
    t3 = seq.insert_element(EL.text_element("C"), 8 * S, S, track)
    return seq, pool, v, a, t1, t2, t3


def _span(c):
    return c.start, c.end


def test_speed_keeps_captions_on_the_same_moments(qapp):
    seq, pool, v, a, t1, t2, t3 = _film_with_captions()
    t1.props["kf"] = {"opacity": [[0, 1.0, "linear"], [S, 0.0, "linear"]]}
    assert edit.set_speed(seq, [v.uid, t1.uid, t2.uid], 2.0, pool)
    assert v.duration == a.duration == 5 * S and TM.speed(v) == 2.0
    assert _span(t1) == (S, 2 * S) and _span(t2) == (3 * S, int(3.5 * S))
    assert _span(t3) == (8 * S, 9 * S)                            # niezaznaczony – bez zmian
    assert t1.props["kf"]["opacity"][1][0] == S // 2              # animacja na tym samym fragmencie
    # napis pokazuje się przy tej samej chwili nagrania co przed zmianą
    assert TM.src_time(v, t2.start) == 6 * S
    # powrót do 1× – napisy wracają na miejsce
    assert edit.set_speed(seq, [v.uid, t1.uid, t2.uid], 1.0, pool)
    assert _span(t1) == (2 * S, 4 * S) and _span(t2) == (6 * S, 7 * S)


def test_speed_with_stretch_fills_gaps_up_to_film_end(qapp):
    seq, pool, v, _a, t1, t2, t3 = _film_with_captions()
    t1.props["anim_in"] = ["fade", S // 4]
    assert edit.set_speed(seq, [v.uid, t1.uid, t2.uid], 2.0, pool, stretch=True)
    assert _span(t1) == (S, 3 * S)                                # do następnego napisu
    assert _span(t2) == (3 * S, 5 * S)                            # następny (8 s) dalej niż koniec filmu
    assert _span(t3) == (8 * S, 9 * S)
    assert t1.props["anim_in"] == ["fade", S // 4]                # animacja wejścia bez zmian


def test_speed_refused_when_caption_would_hit_unselected_one(qapp):
    seq, pool, v, a, t1, t2, t3 = _film_with_captions()
    t3.start = int(4.5 * S)                                       # między napisami A i B
    before = seq.to_dict()
    assert not edit.set_speed(seq, [v.uid, t1.uid, t2.uid], 0.5, pool)   # A [4, 8) nachodziłby na C
    assert seq.to_dict() == before


def test_caption_without_film_under_stays(qapp):
    pool, ref = _fake()
    seq = Sequence.create(fps=60)
    v, _a = seq.insert_media(ref, at=0, src_in=0, src_out=4 * S)
    far = seq.insert_element(EL.text_element("X"), 6 * S, S)
    assert edit.set_speed(seq, [v.uid, far.uid], 2.0, pool)
    assert _span(far) == (6 * S, 7 * S)


def test_stretch_to_next_command(qapp):
    seq, pool, v, _a, t1, t2, t3 = _film_with_captions()
    assert edit.stretch_to_next(seq, [t1.uid, t2.uid, t3.uid]) == 3
    assert _span(t1) == (2 * S, 6 * S) and _span(t2) == (6 * S, 8 * S) and _span(t3) == (8 * S, 10 * S)
    assert edit.stretch_to_next(seq, [t1.uid, t2.uid, t3.uid]) == 0
    assert edit.stretch_to_next(seq, [v.uid]) == 0                # film to nie napis


def test_nested_clip_cannot_be_reversed_but_can_be_retimed():
    pool, ref = _fake()
    seq = Sequence.create(fps=60)
    seq.insert_media(ref, src_in=0, src_out=4 * S)
    sel = [c.uid for _t, c in edit.all_clips(seq)]
    _sub, made = NS.nest(seq, sel, pool, "Grupa")
    assert edit.retimable(seq, [made[0].uid]) and not edit.reversible(seq, [made[0].uid])


# ---------------------------------------------------------------- klocek zagnieżdżony z prawdziwym plikiem

@pytest.fixture(scope="module")
def clip4a(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("speedgrp") / "gra.mp4", seconds=4, fps=30, size=(320, 180),
                      audio=[("Gra", 440.0, 0.5)])


def _diff(a, b):
    x, y = _qimage_array(a).astype(int), _qimage_array(b).astype(int)
    d = np.abs(x[..., :3] - y[..., :3])
    return int(d.max()), float(d.mean())


def test_nested_group_speed_and_unnest(clip4a, qapp):
    from studio_hd.core.project import Project
    ref = MediaRef("m1", str(clip4a), "s", probe(clip4a))
    pool = MediaPool([ref])
    seq = Sequence.create("Odcinek", fps=30, width=320, height=180)
    proj = Project("t", media=pool, sequences=[seq])
    seq.insert_media(ref, 0, 0, 4 * S)
    seq.insert_element(EL.text_element("NAPIS", None, 40), S, S, name="Napis")
    sub, made = NS.nest(seq, [c.uid for _t, c in edit.all_clips(seq)], pool, "Grupa")
    proj.sequences.append(sub)
    assert edit.set_speed(seq, [made[0].uid], 2.0, pool)
    assert made[0].duration == made[1].duration == 2 * S
    comp = Compositor(pool)
    for t in (S // 4, S // 2 + S // 10, int(1.5 * S)):
        mx, mean = _diff(comp.render(freeze(seq, pool), t), comp.render(freeze(sub, pool), 2 * t))
        assert mx <= 3 and mean < 0.3, (t, mx, mean)
    # dźwięk klocka 2× = dźwięk tego samego pliku 2× (bez zagnieżdżenia), poza krótkimi wygaszeniami brzegów
    plain = Sequence.create("Płasko", fps=30, width=320, height=180)
    pv, _pa = plain.insert_media(ref, 0, 0, 4 * S)
    assert edit.set_speed(plain, [pv.uid], 2.0, pool)
    m1, m2 = AudioMixer(pool), AudioMixer(pool)
    lo, n = 48000 // 4, 48000
    got = m1.mix(freeze(seq, pool), lo, n, clip=False)
    want = m2.mix(freeze(plain, pool), lo, n, clip=False)
    assert np.abs(got).max() > 0.1 and np.allclose(got, want, atol=2e-3)
    # „Rozbij” – kopie z prędkością 2×, napis w połowie czasu, obraz bez zmian
    before = [comp.render(freeze(seq, pool), t) for t in (S // 4, int(1.5 * S))]
    created, lossy = NS.unnest(seq, made[0].uid, pool)
    assert created and not lossy
    clips = [c for _t, c in edit.all_clips(seq)]
    assert all(TM.speed(c) == 2.0 for c in clips if c.stream != "element")
    text = next(c for c in clips if c.stream == "element")
    assert (text.start, text.end) == (S // 2, S)
    comp2 = Compositor(pool)
    for t, img in zip((S // 4, int(1.5 * S)), before):
        mx, mean = _diff(img, comp2.render(freeze(seq, pool), t))
        assert mx <= 3 and mean < 0.3, (t, mx, mean)
    for x in (comp, comp2, m1, m2):
        x.close()


# ---------------------------------------------------------------- interfejs

def test_ui_speed_tab_for_film_with_captions(qapp, tmp_path, clip4a):
    from tests.test_video_overlays import _video_window
    from tests.test_ui import _all_buttons_without_tip
    w, ws = _video_window(tmp_path, clip4a)
    seq = ws.seq
    v = seq.tracks_of("video")[0].clips[0]
    t1 = ws.doc.edit("napis", lambda: seq.insert_element(EL.text_element("A"), S, S // 2))
    t2 = ws.doc.edit("napis", lambda: seq.insert_element(EL.text_element("B"), 2 * S, S // 2,
                                                          edit.find_clip(seq, t1.uid)[0]))
    ws.timeline.select([v.uid, t1.uid, t2.uid])
    qapp.processEvents()
    ins = ws.inspector
    assert ins.tab_keys() == ["speed"] and ins.p_speed.target() is v
    assert ins.p_speed.stretch.isVisibleTo(ins.p_speed) and _all_buttons_without_tip(ws) == []
    ins.p_speed.stretch.setChecked(True)
    assert ws.speed_stretch()
    assert ws.set_speed(2.0)
    assert v.duration == 2 * S
    assert (t1.start, t1.end) == (S // 2, S) and (t2.start, t2.end) == (S, 2 * S)   # rozciągnięte
    ws.doc.undo_stack.undo()
    t1 = edit.find_clip(ws.seq, t1.uid)[1]
    assert (t1.start, t1.end) == (S, S + S // 2)
    ins.p_speed.stretch.setChecked(False)
    assert not ws.speed_stretch()
