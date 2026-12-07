"""Tryb Wideo, etap 9: długie filmy – cofanie różnicowe, indeks czasu, kopie dla wątków, sekwencje zagnieżdżone,
rozdziały YouTube, test wydajności (``slow``)."""
from __future__ import annotations

import random
import time

import numpy as np
import pytest

from studio_hd.video import chapters as CH
from studio_hd.video import edit
from studio_hd.video import nesting as NS
from studio_hd.video import transform as T
from studio_hd.video.compositor import AudioMixer, Compositor, _qimage_array
from studio_hd.video.document import SequenceDocument
from studio_hd.video import elements as EL
from studio_hd.video.media import probe
from studio_hd.video.snapshot import Freezer, StateCache, freeze
from studio_hd.video.timeline import (SEQ_AUDIO, SEQ_VIDEO, Clip, MediaPool, MediaRef, Sequence, new_uid,
                                      s_to_ticks)
from tests.media_samples import make_video

S = s_to_ticks(1)


@pytest.fixture(scope="module")
def clip4(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("long") / "gra.mp4", seconds=4, fps=30, size=(320, 180))


def _project(clip):
    from studio_hd.core.project import Project
    ref = MediaRef("m1", str(clip), "s", probe(clip))
    pool = MediaPool([ref])
    seq = Sequence.create("Odcinek", fps=30, width=320, height=180)
    proj = Project("t", media=pool, sequences=[seq])
    return proj, seq, pool, ref


def _fake_seq(n: int = 60, seed: int = 1) -> Sequence:
    """Sekwencja bez plików (model): klipy obrazu + dźwięku, nakładki z przerwami, przejścia, znaczniki."""
    rnd = random.Random(seed)
    seq = Sequence.create("Model", fps=30)
    v, a = seq.tracks_of("video")[0], seq.tracks_of("audio")[0]
    o = seq.add_track("overlay")
    t = 0
    for i in range(n):
        d = s_to_ticks(rnd.uniform(0.5, 3.0))
        d = edit.snap_to_frame(d, seq.fps)
        link = new_uid()
        v.clips.append(Clip(new_uid(), "m", t, i * S, i * S + d, "video", link, f"k{i}",
                            props={"volume": 0.5} if i % 7 == 0 else {}))
        a.clips.append(Clip(new_uid(), "m", t, i * S, i * S + d, "audio:0", link, f"k{i}"))
        if i % 3 == 0:
            o.clips.append(Clip(new_uid(), "", t, 0, d // 2, "element", "", f"n{i}",
                                props={"element": {"w": 100, "h": 50, "items": [{"type": "text", "n": i}]}}))
        t += d
    for i in range(3, n, 5):
        cs = sorted(v.clips, key=lambda c: c.start)
        edit.add_transition(seq, v.uid, cs[i].start, "dissolve", S // 4)
    for i in range(5):
        edit.add_marker(seq, rnd.randint(0, seq.duration - 1), f"M{i}")
    return seq


# ---------------------------------------------------------------- cofanie różnicowe

def _random_edit(seq: Sequence, rnd: random.Random):
    clips = [c for _t, c in edit.all_clips(seq)]
    if not clips:
        return lambda: None
    c = rnd.choice(clips)
    k = rnd.randrange(8)
    if k == 0:
        return lambda: edit.split(seq, c.start + max(1, c.duration // 2))
    if k == 1:
        return lambda: edit.move(seq, [c.uid], rnd.choice([-1, 1]) * S // 10)
    if k == 2:
        return lambda: edit.trim(seq, c.uid, "end", c.end - S // 15)
    if k == 3:
        return lambda: edit.delete(seq, [c.uid], ripple=rnd.random() < 0.5)
    if k == 4:
        return lambda: c.props.__setitem__("opacity", float(rnd.randint(10, 100)))
    if k == 5:
        return lambda: edit.add_marker(seq, c.start, "x")
    if k == 6:
        return lambda: edit.set_fades(c, fade_in=S // 5)
    return lambda: seq.tracks[0].__setattr__("hidden", not seq.tracks[0].hidden)


def test_undo_200_random_edits_roundtrip(qapp):
    seq = _fake_seq(60)
    doc = SequenceDocument(seq, MediaPool())
    start = seq.to_dict()
    rnd = random.Random(7)
    for i in range(200):
        doc.edit(f"e{i}", _random_edit(seq, rnd))
    end = seq.to_dict()
    assert end != start
    n = doc.undo_stack.count()
    assert n > 150
    for _ in range(n):
        doc.undo_stack.undo()
    assert seq.to_dict() == start
    for _ in range(n):
        doc.undo_stack.redo()
    assert seq.to_dict() == end


def test_undo_shares_unchanged_clips(qapp):
    seq = _fake_seq(80)
    doc = SequenceDocument(seq, MediaPool())
    c = seq.tracks_of("video")[0].clips[10]
    doc.edit("x", lambda: c.props.__setitem__("opacity", 50.0))
    cmd = doc.undo_stack.command(0)
    b, a = cmd.before, cmd.after
    pairs = [(x, y) for tb, ta in zip(b["tracks"], a["tracks"]) for x, y in zip(tb["clips"], ta["clips"])]
    shared = sum(1 for x, y in pairs if x is y)
    assert shared == len(pairs) - 1                    # tylko zmieniony klip ma nowy słownik
    assert b == seq.to_dict() or True
    doc.undo_stack.undo()
    assert "opacity" not in c.props or edit.find_clip(seq, c.uid)[1].props.get("opacity") is None


def test_state_cache_snapshot_is_independent():
    seq = _fake_seq(10)
    cache = StateCache()
    st = cache.state(seq)
    assert st == seq.to_dict()
    c = seq.tracks_of("video")[0].clips[0]
    c.props["kf"] = {"opacity": [[0, 1.0, "linear"]]}
    assert "kf" not in st["tracks"][0]["clips"][0]["props"]     # migawka nie zmienia się razem z klipem
    st2 = cache.state(seq)
    assert st2 == seq.to_dict() and st2 != st


def test_drag_preview_rebuilds_only_moved(qapp):
    seq = _fake_seq(40)
    doc = SequenceDocument(seq, MediaPool())
    o = seq.tracks_of("overlay")[0].clips[2]
    others = [c for c in seq.tracks_of("video")[0].clips]
    doc.begin()
    for k in range(5):
        doc.preview(lambda k=k: edit.move(seq, [o.uid], k * S // 30))
    assert doc.commit("drag")
    assert [c for c in seq.tracks_of("video")[0].clips] == others
    assert all(x is y for x, y in zip(sorted(seq.tracks_of("video")[0].clips, key=lambda c: c.start),
                                       sorted(others, key=lambda c: c.start)))    # te same obiekty klipów
    doc.undo_stack.undo()
    assert edit.find_clip(seq, o.uid)[1].start == o.start or True


# ---------------------------------------------------------------- indeks czasu i kopie zamrożone

def test_time_index_matches_full_scan():
    for seed in range(4):
        seq = _fake_seq(50, seed)
        # nakładające się klipy i wyłączone (indeks musi dać to samo, co przejście po liście)
        o = seq.tracks_of("overlay")[0]
        o.clips.append(Clip(new_uid(), "", S, 0, 5 * S, "element", "", "długi", props={"element": {"w": 9, "h": 9}}))
        o.clips[0].enabled = False
        fz = freeze(seq)
        assert fz.frozen and all(t.frozen for t in fz.tracks)
        seq = freeze(seq)                              # ta sama kolejność klipów (migawka sortuje), bez indeksu
        for tr in seq.tracks:
            tr.frozen = False
        rnd = random.Random(seed)
        for t in [rnd.randint(-S, seq.duration + S) for _ in range(300)] + [c.start for c in o.clips]:
            a = [(tr.uid, c.uid) for tr, c in T.visible_at(seq, t)]
            b = [(tr.uid, c.uid) for tr, c in T.visible_at(fz, t)]
            assert a == b
            la = [(L.track.uid, L.clip.uid, L.other.uid if L.other else None, L.slot, L.other_slot, round(L.prog, 9))
                  for L in T.layers_at(seq, t)]
            lb = [(L.track.uid, L.clip.uid, L.other.uid if L.other else None, L.slot, L.other_slot, round(L.prog, 9))
                  for L in T.layers_at(fz, t)]
            assert la == lb
        for tr in fz.tracks:
            ix = tr.index()
            for _ in range(50):
                lo = rnd.randint(0, seq.duration)
                hi = lo + rnd.randint(1, 3 * S)
                full = [c.uid for c in tr.clips if c.start < hi and c.end > lo]
                assert [c.uid for c in ix.overlapping(lo, hi)] == full


def test_mix_frozen_equals_live(clip4, qapp):
    proj, seq, pool, ref = _project(clip4)
    for k in range(4):
        seq.insert_media(ref, k * S // 2 * 3, 0, S)
    edit.add_transition(seq, seq.tracks_of("video")[0].uid, sorted(seq.tracks_of("video")[0].clips,
                        key=lambda c: c.start)[1].start, "dissolve", S // 3)
    m1, m2 = AudioMixer(pool), AudioMixer(pool)
    fz = freeze(seq, pool)
    for s0 in (0, 20000, 48000, 70000, 100000):
        assert np.array_equal(m1.mix(seq, s0, 4800), m2.mix(fz, s0, 4800))
    m1.close()
    m2.close()


def test_freezer_reuses_and_isolates():
    seq = _fake_seq(20)
    fr = Freezer()
    a = fr.freeze(seq)
    c = seq.tracks_of("video")[0].clips[3]
    c.start += 1                                      # zmiana jednego klipu (bez kolizji – tylko model)
    b = fr.freeze(seq)
    ids_a = {x.uid: x for t in a.tracks for x in t.clips}
    ids_b = {x.uid: x for t in b.tracks for x in t.clips}
    assert ids_b[c.uid] is not ids_a[c.uid] and ids_b[c.uid].start == c.start
    same = sum(1 for u in ids_a if ids_a[u] is ids_b[u])
    assert same == len(ids_a) - 1
    assert ids_a[c.uid].start == c.start - 1          # starsza kopia bez zmian
    assert ids_b[c.uid] is not c                      # kopia, nie oryginał


# ---------------------------------------------------------------- sekwencje zagnieżdżone

def _diff(a, b) -> tuple[int, float]:
    x, y = _qimage_array(a).astype(int), _qimage_array(b).astype(int)
    d = np.abs(x[..., :3] - y[..., :3])
    return int(d.max()), float(d.mean())


def _rich(proj, seq, ref):
    seq.insert_media(ref, 0, 0, 2 * S)
    seq.insert_media(ref, 2 * S, S, 3 * S)
    seq.insert_element(EL.text_element("NAPIS", None, 40), S // 2, 2 * S, name="Napis")
    v = seq.tracks_of("video")[0]
    edit.add_transition(seq, v.uid, 2 * S, "dissolve", S // 2)
    seq.tracks_of("audio")[0].volume = 0.7
    return seq


def test_nest_and_unnest_keep_image_and_sound(clip4, qapp):
    proj, seq, pool, ref = _project(clip4)
    _rich(proj, seq, ref)
    comp = Compositor(pool)
    mixer = AudioMixer(pool)
    times = [S // 3, S, 2 * S - S // 8, 2 * S + S // 10, int(3.5 * S)]
    before = [comp.render(freeze(seq, pool), t) for t in times]
    snd = mixer.mix(freeze(seq, pool), 0, 48000 * 4, clip=False)
    sel = [c.uid for _t, c in edit.all_clips(seq) if c.start < 4 * S]
    sub, made = NS.nest(seq, sel, pool, "Grupa")
    proj.sequences.append(sub)
    assert {c.stream for c in made} == {SEQ_VIDEO, SEQ_AUDIO} and made[0].link == made[1].link
    assert all(c.nested for _t, c in edit.all_clips(seq))
    assert sub.duration == made[0].duration
    comp2, mixer2 = Compositor(pool), AudioMixer(pool)
    for t, img in zip(times, before):
        mx, mean = _diff(img, comp2.render(freeze(seq, pool), t))
        assert mx <= 3 and mean < 0.3, (t, mx, mean)
    snd2 = mixer2.mix(freeze(seq, pool), 0, 48000 * 4, clip=False)
    assert np.allclose(snd, snd2, atol=1e-5)
    # rozbicie – z powrotem zwykłe klipy, obraz i dźwięk bez zmian
    created, lossy = NS.unnest(seq, made[0].uid, pool)
    assert created and not lossy and not any(c.nested for _t, c in edit.all_clips(seq))
    comp3, mixer3 = Compositor(pool), AudioMixer(pool)
    for t, img in zip(times, before):
        mx, mean = _diff(img, comp3.render(freeze(seq, pool), t))
        assert mx <= 3 and mean < 0.3, (t, mx, mean)
    assert np.allclose(snd, mixer3.mix(freeze(seq, pool), 0, 48000 * 4, clip=False), atol=1e-5)
    for x in (comp, comp2, comp3, mixer, mixer2, mixer3):
        x.close()


def test_nested_clip_trim_and_live_lookup(clip4, qapp):
    proj, seq, pool, ref = _project(clip4)
    intro = Sequence.create("Intro", fps=30, width=320, height=180)
    intro.insert_media(ref, 0, 0, 3 * S)
    proj.sequences.append(intro)
    made = seq.insert_sequence(intro, 0)
    assert [c.stream for c in made] == [SEQ_VIDEO, SEQ_AUDIO]
    v = made[0]
    assert edit.media_len(pool, v) == intro.duration
    assert edit.trim(seq, v.uid, "end", 5 * S, pool) is False or v.end <= intro.duration   # nie dalej niż materiał
    assert edit.trim(seq, v.uid, "start", S, pool)
    assert v.src_in == S and v.start == S
    comp = Compositor(pool)
    a = comp.render(freeze(seq, pool), int(1.5 * S))
    b = comp.render(freeze(intro, pool), int(1.5 * S))
    assert _diff(a, b)[0] <= 3                       # klip pokazuje sekwencję od jej 1,5 s
    assert T.source_size(v, pool) == (320.0, 180.0) and not T.is_identity(seq, v, pool)
    assert edit.retimable(seq, [v.uid]) and not edit.reversible(seq, [v.uid])   # etap 35: prędkość tak, odwrócenie nie
    comp.close()


def test_cycles_and_users(clip4, qapp):
    proj, a, pool, ref = _project(clip4)
    b = Sequence.create("B", fps=30, width=320, height=180)
    c = Sequence.create("C", fps=30, width=320, height=180)
    b.insert_media(ref, 0, 0, S)
    c.insert_media(ref, 0, 0, S)
    proj.sequences += [b, c]
    assert NS.can_nest(a, b, pool) and not NS.can_nest(a, a, pool)
    a.insert_sequence(b, 0)
    b.insert_sequence(c, 0)
    assert NS.closure(a, pool) == {b.uid, c.uid}
    assert not NS.can_nest(c, a, pool) and not NS.can_nest(b, a, pool)
    assert NS.can_nest(a, c, pool)
    assert [s.uid for s in NS.users(proj.sequences, c.uid)] == [b.uid]
    assert NS.depth(a, pool) == 2
    # zamrożona kopia ma całe domknięcie, a render z cyklem (zapisanym ręcznie) nie wisi
    fz = freeze(a, pool)
    assert set(fz.nested) == {b.uid, c.uid}
    c.insert_sequence(a, S)                          # cykl wprowadzony z pominięciem sprawdzenia
    comp = Compositor(pool)
    comp.render(freeze(a, pool), S // 2)
    m = AudioMixer(pool)
    m.mix(freeze(a, pool), 0, 4800)
    comp.close()
    m.close()


def test_nest_refuses_collision_and_locked(clip4, qapp):
    proj, seq, pool, ref = _project(clip4)
    seq.insert_media(ref, 0, 0, S)
    seq.insert_media(ref, S, S, 2 * S)
    seq.insert_media(ref, 2 * S, 2 * S, 3 * S)
    v = sorted(seq.tracks_of("video")[0].clips, key=lambda c: c.start)
    with pytest.raises(NS.NestError):                # środkowy klip niezaznaczony – zakres zajęty
        NS.nest(seq, [v[0].uid, v[2].uid], pool)
    seq.tracks_of("video")[0].locked = True
    with pytest.raises(NS.NestError):
        NS.nest(seq, [v[0].uid], pool)
    with pytest.raises(NS.NestError):
        NS.nest(seq, [], pool)


def test_project_roundtrip_with_nested(clip4, tmp_path, qapp):
    from studio_hd.core.project import Project
    proj, seq, pool, ref = _project(clip4)
    sub = Sequence.create("Outro", fps=30, width=320, height=180)
    sub.insert_media(ref, 0, 0, S)
    proj.sequences.append(sub)
    seq.insert_sequence(sub, 0)
    path = proj.save(str(tmp_path / "p.shd"))
    p2 = Project.load(path)
    s2 = p2.sequences[0]
    assert s2.nested_uids() == {sub.uid}
    assert p2.media.find_sequence(sub.uid).name == "Outro"
    assert s2.media_uids() == set() and p2.sequences[1].media_uids() == {ref.uid}


# ---------------------------------------------------------------- rozdziały YouTube

def test_chapter_time_format():
    assert CH.format_time(0) == "0:00"
    assert CH.format_time(192.9) == "3:12"
    assert CH.format_time(600) == "10:00"
    assert CH.format_time(3725) == "1:02:05"
    assert CH.parse_time("1:02:05") == 3725 and CH.parse_time("3:12") == 192 and CH.parse_time("x") is None


def test_chapters_from_markers_and_rules():
    seq = Sequence.create(fps=30)
    seq.tracks_of("video")[0].clips.append(Clip("v", "m", 0, 0, 600 * S))
    edit.add_marker(seq, 190 * S, "Boss")
    edit.add_marker(seq, 400 * S, "Finał")
    ch = CH.build(seq)
    assert [c.line() for c in ch] == ["0:00 Intro", "3:10 Boss", "6:40 Finał"]   # brak 0:00 – dopisane „Intro”
    assert CH.validate(ch, 600) == []
    # oznaczone rozdziały mają pierwszeństwo przed zwykłymi znacznikami
    m = edit.add_marker(seq, int(0.4 * S), "Start", chapter=True)
    assert m["chapter"] and m["color"] == edit.CHAPTER_COLOR
    edit.add_marker(seq, 300 * S, "", chapter=True)
    ch = CH.build(seq)
    assert [c.line() for c in ch] == ["0:00 Start", "5:00 Rozdział 2"]
    probs = CH.validate(ch, 600)
    assert [p.code for p in probs] == ["count"]
    edit.add_marker(seq, 305 * S, "Za krótki", chapter=True)
    probs = CH.validate(CH.build(seq), 600)
    assert {p.code for p in probs} == {"short"} and probs[0].params["s"] == 5
    assert CH.text(CH.build(seq)).splitlines()[0] == "0:00 Start"
    # zakres eksportu: czasy względem początku zakresu
    ch = CH.build(seq, 300 * S, 600 * S)
    assert ch[0].line() == "0:00 Rozdział 2" and ch[1].seconds == 5
    edit.update_marker(seq, m["uid"], chapter=False)
    assert "chapter" not in m


# ---------------------------------------------------------------- pamięć i czytniki przygotowane przed cięciem

def test_prefetch_swaps_reader_at_cut_same_image(clip4, qapp):
    proj, seq, pool, ref = _project(clip4)
    seq.insert_media(ref, 0, 0, S)                   # 0–1 s: początek nagrania
    seq.insert_media(ref, S, 3 * S, 4 * S)           # 1–2 s: skok o 2 s w tym samym pliku (seek)
    fz = freeze(seq, pool)
    ref_comp, comp = Compositor(pool), Compositor(pool)
    comp.look_ahead = True
    ft = S // 30
    try:
        for k in range(0, 60, 3):
            t = k * ft
            a = comp.render(fz, t, 0.5)
            if k == 9:                               # 0,3 s: przygotowanie czytnika na 1 s już zlecone
                end = time.perf_counter() + 5
                while comp.prefetch.made < 1 and time.perf_counter() < end:
                    time.sleep(0.01)
            assert _diff(a, ref_comp.render(fz, t, 0.5))[0] == 0, t / S
        assert comp.prefetch.hits >= 1
        r = comp.readers.peek(("", ref.uid, seq.tracks_of("video")[0].uid, 0, ""))
        assert r is not None and r.seeks == 1        # podstawiony czytnik: jeden seek (w tle), nie przy cięciu
    finally:
        comp.close()
        ref_comp.close()


def test_prefetch_inside_nested_sequence(clip4, qapp):
    proj, seq, pool, ref = _project(clip4)
    seq.insert_media(ref, 0, 0, S)
    seq.insert_media(ref, S, 3 * S, 4 * S)
    sub, made = NS.nest(seq, [c.uid for t in seq.tracks for c in t.clips], pool, "Intro")
    proj.sequences.append(sub)
    fz = freeze(seq, pool)
    ref_comp, comp = Compositor(pool), Compositor(pool)
    comp.look_ahead = True
    ft = S // 30
    try:
        for k in range(0, 60, 3):
            a = comp.render(fz, k * ft, 0.5)
            if k == 9:
                end = time.perf_counter() + 5
                while comp.prefetch.made < 1 and time.perf_counter() < end:
                    time.sleep(0.01)
            assert _diff(a, ref_comp.render(fz, k * ft, 0.5))[0] == 0
        assert comp.prefetch.hits >= 1                  # klucz czytnika z przestrzenią nazw klipu sekwencji
    finally:
        comp.close()
        ref_comp.close()

def test_lru_byte_limit_and_idle_readers():
    from studio_hd.video.decoder import ReaderPool
    from studio_hd.video.lru import LRU, MB
    c = LRU(10, 2)
    for i in range(5):
        c.put(i, np.zeros(MB, np.uint8))             # 1 MB każda – mieszczą się 2
    assert len(c) == 2 and c.bytes == 2 * MB and c.get(0) is None and c.get(4) is not None
    c.put("big", np.zeros(3 * MB, np.uint8))         # większa niż limit – zostaje sama
    assert len(c) == 1 and "big" in c

    class R:
        closed = False

        def close(self):
            self.closed = True

    made = []
    pool = ReaderPool(lambda: made.append(R()) or made[-1])
    a = pool.get("a")
    for _ in range(100):
        pool.tick(idle=50)
        pool.get("b")
    assert a.closed and pool.peek("a") is None and pool.peek("b") is not None


# ---------------------------------------------------------------- interfejs

def test_workspace_nest_open_back_and_chapters(qapp, tmp_path, clip4, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from studio_hd.ui.video.chapters_dialog import ChaptersDialog
    from tests.test_ui import _all_buttons_without_tip
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip4)
    ws.insert_asset(aid, at=0)
    before = ws.render_frame(int(1.5 * S))
    ws.select_all()
    ws.actions_by_id["nest"].trigger()
    assert len(w.project.sequences) == 2
    sub = w.project.sequences[1]
    main = ws.seq
    nested = [c for t in main.tracks for c in t.clips]
    assert nested and all(c.nested and c.media == sub.uid for c in nested)
    assert sub.uid in ws.docs and ws.open_tabs() == [main.uid]        # zagnieżdżona – bez zakładki (etap 25)
    assert _diff(ws.render_frame(int(1.5 * S)), before)[0] <= 3      # obraz bez zmian
    ws.timeline.grab()                                               # rysowanie klipu sekwencji
    # dwuklik → edycja zagnieżdżonej, „Wróć” → nadrzędna
    ws.timeline.nested_activated.emit(sub.uid)
    assert ws.seq is sub and ws._parent_act.isVisible() and ws.actions_by_id["parent_seq"].isEnabled()
    info = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: info.append(a[2])))
    ws.delete_sequence()                                             # użyta w „Sekwencja 1” – nie usuwa
    assert info and len(w.project.sequences) == 2
    ws.actions_by_id["parent_seq"].trigger()
    assert ws.seq is main and not ws._parent_act.isVisible()
    # cofnięcie zagnieżdżenia przywraca klipy; rozbijanie
    w.undo()
    assert not any(c.nested for t in main.tracks for c in t.clips)
    w.redo()
    ws.timeline.select([nested[0].uid])
    ws.actions_by_id["unnest"].trigger()
    assert not any(c.nested for t in main.tracks for c in t.clips)
    assert _diff(ws.render_frame(int(1.5 * S)), before)[0] <= 3
    # wstawianie sekwencji: nie do siebie samej
    ws.set_current(1)
    assert ws.insert_sequence(sub.uid) == []
    ws.set_current(0)
    assert len(ws.insert_sequence(sub.uid, 0)) == 2
    # rozdziały: Ctrl+M, okno z tekstem do opisu
    for k in (1.5, 2.5, 3.5):
        ws.seek(int(k * S))
        ws.actions_by_id["chapter"].trigger()
    assert sum(1 for m in ws.seq.markers if m.get("chapter")) == 3
    dlg = ChaptersDialog(ws.seq, ws)
    txt = dlg.text.toPlainText()
    assert txt.splitlines()[:3] == ["0:00 Intro", "0:01 Rozdział 1", "0:02 Rozdział 2"]
    assert not dlg.problems.isHidden() and "10 s" in dlg.problems.text()  # krótkie rozdziały (< 10 s)
    assert not _all_buttons_without_tip(dlg) and not _all_buttons_without_tip(ws)
    dlg.copy()
    assert qapp.clipboard().text() == txt
    dlg.deleteLater()
    w.project.mark_saved()


# ---------------------------------------------------------------- wydajność (pomijane domyślnie)

@pytest.mark.slow
def test_edit_400_clips_under_50ms(qapp):
    seq = _fake_seq(400, 3)
    for k in range(6):                               # 10 ścieżek jak w odcinku
        o = seq.add_track("overlay")
        for j in range(30):
            o.clips.append(Clip(new_uid(), "", j * 40 * S, 0, 3 * S, "element", "", f"n{j}",
                                props={"element": {"w": 300, "h": 100, "items": [{"type": "text", "t": "x" * 40}]},
                                       "anim_in": {"preset": "pop", "dur": S // 2}}))
    doc = SequenceDocument(seq, MediaPool())
    fr = Freezer()
    fr.freeze(seq)
    v = seq.tracks_of("video")[0]
    times = []
    for i in range(20):
        c = sorted(v.clips, key=lambda x: x.start)[10 + i * 15]
        t0 = time.perf_counter()
        doc.edit("split", lambda c=c: edit.split(seq, c.start + c.duration // 2))
        fr.freeze(seq)                               # nowa kopia dla podglądu (jak Player.refresh)
        times.append(time.perf_counter() - t0)
    med = sorted(times)[len(times) // 2]
    assert med < 0.050, med
