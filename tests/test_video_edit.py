"""Tryb Wideo, etap 2: operacje montażowe na modelu (cięcie, ripple, przesuwanie, przycinanie, znaczniki, cofanie)."""
from __future__ import annotations

from studio_hd.video import edit
from studio_hd.video.media import AudioTrack, MediaInfo
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks

S = s_to_ticks(1)          # 1 sekunda w tickach


def _pool(duration=60.0, audio=2) -> tuple[MediaPool, MediaRef]:
    info = MediaInfo(path="x.mp4", size=1, duration=duration, has_video=True, width=1920, height=1080,
                     fps_num=60, fps_den=1, audio=[AudioTrack(i + 1, i, "aac", 2, 48000) for i in range(audio)])
    ref = MediaRef("m1", "x.mp4", "sig", info)
    return MediaPool([ref]), ref


def _seq(clips=((0, 10),)):
    """Sekwencja z klipami (src_in, src_out) w sekundach ułożonymi jeden za drugim."""
    pool, ref = _pool()
    seq = Sequence.create(fps=60)
    out = [seq.insert_media(ref, src_in=a * S, src_out=b * S) for a, b in clips]
    return seq, pool, out


def test_split_linked_and_all_under_playhead():
    seq, _pool_, [[v, a1, a2]] = _seq()
    new = edit.split(seq, 4 * S, [v.uid])                       # zaznaczony obraz → tnie też dźwięk
    assert len(new) == 3
    assert (v.start, v.end) == (0, 4 * S)
    right = [edit.find_clip(seq, u)[1] for u in new]
    assert all(c.start == 4 * S and c.src_in == 4 * S and c.end == 10 * S for c in right)
    assert len({c.link for c in right}) == 1 and right[0].link != v.link
    assert len(edit.split(seq, 7 * S)) == 3                     # bez zaznaczenia: wszystko pod głowicą
    assert edit.split(seq, 7 * S) == []                         # dokładnie na krawędzi – nic do cięcia


def test_split_snaps_to_frame():
    seq, _p, [[v, *_]] = _seq()
    edit.split(seq, s_to_ticks(1.0 + 1 / 240), [v.uid])        # ćwierć klatki po 1 s
    assert v.end == S or v.end == S + s_to_ticks(1 / 60)


def test_delete_and_ripple_delete():
    seq, _p, groups = _seq(((0, 5), (5, 10), (10, 15)))
    mid = groups[1][0]
    edit.delete(seq, [mid.uid])
    assert all(len(t.clips) == 2 for t in seq.tracks)
    assert groups[2][0].start == 10 * S                         # zwykłe usunięcie zostawia lukę
    seq, _p, groups = _seq(((0, 5), (5, 10), (10, 15)))
    edit.delete(seq, [groups[1][0].uid], ripple=True)
    assert [c.start for c in seq.tracks[0].sorted_clips()] == [0, 5 * S]
    assert [c.start for c in seq.tracks[1].sorted_clips()] == [0, 5 * S]   # dźwięk zostaje w synchronizacji


def test_delete_unlinked_keeps_audio():
    seq, _p, [[v, a1, a2]] = _seq()
    edit.delete(seq, [v.uid], linked=False)
    assert not seq.tracks[0].clips and seq.tracks[1].clips


def test_move_with_collision_and_tracks():
    seq, _p, [[v1, *_], [v2, *_]] = _seq(((0, 5), (5, 10)))
    assert edit.move(seq, [v1.uid], 2 * S) is False             # wjechałby na drugi klip
    assert edit.clamp_move(seq, [v1.uid], 2 * S) == 0
    assert edit.move(seq, [v2.uid], 3 * S) is True
    assert v2.start == 8 * S and all(c.start in (0, 8 * S) for _t, c in edit.all_clips(seq))
    seq.add_track("video")
    assert edit.move(seq, [v1.uid], 0, dtrack=1) is True        # obraz na ścieżkę Wideo 2
    assert seq.tracks_of("video")[1].clips == [v1]
    assert edit.move(seq, [v1.uid], -50 * S) is True and v1.start == 0   # nie przed początek osi


def test_trim_limits():
    pool, ref = _pool(duration=12)
    seq = Sequence.create(fps=60)
    v, *_ = seq.insert_media(ref, src_in=2 * S, src_out=8 * S)          # na osi 0–6 s
    assert edit.trim(seq, v.uid, "end", 20 * S, pool) is True
    assert v.src_out == 12 * S                                   # nie dalej niż koniec pliku
    assert edit.trim(seq, v.uid, "start", -5 * S, pool) is False # początek osi – brak miejsca
    edit.move(seq, [v.uid], 5 * S)
    assert edit.trim(seq, v.uid, "start", 0, pool) is True
    assert v.src_in == 0 and v.start == 3 * S                    # nie wcześniej niż początek pliku
    assert edit.trim(seq, v.uid, "start", 100 * S, pool) is True
    assert v.duration == s_to_ticks(1 / 60)                       # zostaje co najmniej klatka


def test_trim_respects_neighbour_and_ripple():
    pool, ref = _pool()
    seq = Sequence.create(fps=60)
    v1, *_ = seq.insert_media(ref, src_in=0, src_out=5 * S)
    v2, *_ = seq.insert_media(ref, src_in=20 * S, src_out=25 * S)
    assert edit.trim(seq, v1.uid, "end", 7 * S, pool) is False    # sąsiad zaraz za klipem
    assert edit.trim(seq, v1.uid, "end", 7 * S, pool, ripple=True) is True
    assert v1.end == 7 * S and v2.start == 7 * S
    assert edit.trim(seq, v2.uid, "start", 9 * S, pool, ripple=True) is True
    assert v2.start == 7 * S and v2.src_in == 22 * S              # ripple: klip zostaje w miejscu


def test_trim_to_playhead():
    pool, ref = _pool()
    seq = Sequence.create(fps=60)
    v, *_ = seq.insert_media(ref, src_in=0, src_out=10 * S)
    assert edit.trim_to_playhead(seq, [], 3 * S, "start", pool) == 1
    assert v.start == 3 * S and v.src_in == 3 * S
    assert edit.trim_to_playhead(seq, [], 6 * S, "end", pool) == 1
    assert v.end == 6 * S
    assert all(c.end == 6 * S for _t, c in edit.all_clips(seq))  # dźwięk przycięty razem z obrazem


def test_clips_beside_playhead():
    seq, _p, [c1, c2, c3] = _seq(((0, 5), (5, 10), (10, 15)))
    uids = lambda *groups: {c.uid for g in groups for c in g}
    assert set(edit.clips_beside(seq, 7 * S, True)) == uids(c2, c3)     # klip pod głowicą też, na każdej ścieżce
    assert set(edit.clips_beside(seq, 7 * S, False)) == uids(c1, c2)
    assert set(edit.clips_beside(seq, 5 * S, True)) == uids(c2, c3)     # głowica na styku – bez klipu obok
    assert set(edit.clips_beside(seq, 5 * S, False)) == uids(c1)
    assert edit.clips_beside(seq, 0, False) == []


def test_snap_and_edit_points():
    seq, _p, _g = _seq(((0, 5), (5, 10)))
    edit.add_marker(seq, s_to_ticks(7.5))
    pts = edit.snap_targets(seq, playhead=3 * S)
    assert {0, 3 * S, 5 * S, 10 * S, s_to_ticks(7.5)} <= set(pts)
    assert edit.snap(s_to_ticks(5.05), pts, s_to_ticks(0.1)) == (5 * S, 5 * S)
    assert edit.snap(s_to_ticks(6), pts, s_to_ticks(0.1))[1] is None
    assert edit.edit_points(seq) == [0, 5 * S, 10 * S]


def test_close_gap():
    seq, _p, groups = _seq(((0, 5), (5, 10)))
    edit.move(seq, [groups[1][0].uid], 3 * S)
    assert edit.close_gap(seq, seq.tracks[0].uid, s_to_ticks(6)) == 3 * S
    assert groups[1][0].start == 5 * S


def test_markers():
    seq = Sequence.create()
    m2 = edit.add_marker(seq, 5 * S, "Boss")
    m1 = edit.add_marker(seq, 2 * S)
    assert [m["uid"] for m in seq.markers] == [m1["uid"], m2["uid"]]
    edit.update_marker(seq, m1["uid"], name="Start", color="#4ad66d", time=9 * S)
    assert seq.markers[-1]["name"] == "Start"
    edit.remove_marker(seq, m2["uid"])
    assert len(seq.markers) == 1


def test_match_media_and_remove_track():
    pool, ref = _pool()
    seq = Sequence.create(width=1080, height=1920, fps=30)
    assert edit.match_media(seq, ref) and (seq.width, seq.height, seq.fps) == (1920, 1080, 60)
    seq.insert_media(ref)
    assert edit.match_media(seq, ref) is False
    t = seq.add_track("overlay")
    assert edit.remove_track(seq, t.uid) is True
    assert edit.remove_track(seq, seq.tracks[0].uid) is False


def test_document_undo_redo(qapp):
    from studio_hd.video.document import SequenceDocument
    seq, pool, [[v, *_]] = _seq()
    doc = SequenceDocument(seq, pool)
    doc.edit("Podziel", lambda: edit.split(seq, 4 * S))
    doc.edit("Usuń", lambda: edit.delete(seq, [v.uid]))
    assert sum(len(t.clips) for t in seq.tracks) == 3
    doc.undo_stack.undo()
    assert sum(len(t.clips) for t in seq.tracks) == 6
    doc.undo_stack.undo()
    assert sum(len(t.clips) for t in seq.tracks) == 3 and seq.tracks[0].clips[0].end == 10 * S
    doc.undo_stack.redo()
    assert sum(len(t.clips) for t in seq.tracks) == 6
    assert doc.edit("Nic", lambda: None) is None and doc.undo_stack.count() == 2   # bez zmian = bez wpisu


# ---------------------------------------------------------------- Ctrl+Shift+←/→: dosuwanie do sąsiada

def _text(track, start_s, end_s):
    from studio_hd.video.timeline import Clip, new_uid
    c = Clip(new_uid(), "", int(start_s * S), 0, int((end_s - start_s) * S))
    track.clips.append(c)
    return c


def _slide(seq, uids, forward):
    dt = edit.gap_to_neighbour(seq, uids, forward)
    return dt, dt and edit.move(seq, uids, dt, snap=False)


def test_slide_group_to_next_clip_keeps_text_spacing():
    seq, _p, [[v1, *a1], [v2, *_a2]] = _seq(((0, 5), (0, 5)))
    assert edit.move(seq, [v2.uid], 5 * S)                       # przerwa 5–10 s, np. po wycięciu fragmentu
    over = seq.add_track("overlay")
    t1, t2 = _text(over, 1, 2), _text(over, 3, 4)                # napisy nad pierwszym klipem
    dt, ok = _slide(seq, [v1.uid, t1.uid, t2.uid], True)
    assert ok and dt == 5 * S
    assert (v1.start, v1.end) == (5 * S, v2.start)               # duży klip dotyka następnego
    assert (t1.start, t2.start) == (6 * S, 8 * S)                # napisy z tymi samymi odstępami
    assert all(a.start == 5 * S for a in a1)                     # połączony dźwięk jedzie razem
    assert edit.gap_to_neighbour(seq, [v1.uid, t1.uid, t2.uid], True) == 0     # już przylega


def test_slide_stops_on_first_block_touching_its_neighbour():
    seq, _p, [[v1, *_a1], [v2, *_a2]] = _seq(((0, 5), (0, 5)))
    edit.move(seq, [v2.uid], 5 * S)
    over = seq.add_track("overlay")
    t1 = _text(over, 3, 4)
    blocker = _text(over, 6.5, 7)                                # niezaznaczony napis na drodze t1 (ta sama ścieżka)
    dt, ok = _slide(seq, [v1.uid, t1.uid], True)
    assert ok and dt == int(2.5 * S) and t1.end == blocker.start and v1.end < v2.start
    # w lewo: do końca poprzedniego klipu na tej samej ścieżce, bez sąsiada – do początku osi
    dt, ok = _slide(seq, [v2.uid], False)
    assert ok and v2.start == v1.end
    dt, ok = _slide(seq, [v1.uid, t1.uid], False)
    assert ok and v1.start == 0 and t1.start == 3 * S
    assert edit.gap_to_neighbour(seq, [v1.uid], False) == 0


def test_slide_right_without_neighbour_and_exact_ticks():
    seq, _p, [[v1, *_a], [v2, *_b]] = _seq(((0, 5), (0, 5)))
    assert edit.gap_to_neighbour(seq, [v2.uid], True) is None   # po prawej nic nie ma
    assert edit.move(seq, [v2.uid], 5 * S)
    v2.start += 7                                                # poza granicą klatki (np. 29,97 fps)
    for a in _b:
        a.start += 7
    dt, ok = _slide(seq, [v1.uid], True)
    assert ok and v1.end == v2.start                             # co do ticka – bez luki i bez kolizji
