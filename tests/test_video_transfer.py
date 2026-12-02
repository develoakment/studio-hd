"""Nowości 2.3, etap 26: kopiowanie i przenoszenie wycinków między sekwencjami projektu."""
from __future__ import annotations

import time
from fractions import Fraction

from studio_hd.video import clipboard as CB
from studio_hd.video import edit
from studio_hd.video import nesting
from studio_hd.video.media import AudioTrack, MediaInfo
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, frame_ticks, s_to_ticks

S = s_to_ticks(1)


def _pool(uid="m1", sig="sig") -> tuple[MediaPool, MediaRef]:
    info = MediaInfo(path="x.mp4", size=1, duration=600.0, has_video=True, width=1920, height=1080,
                     fps_num=60, fps_den=1, audio=[AudioTrack(1, 0, "aac", 2, 48000)])
    ref = MediaRef(uid, f"C:/nie-ma/{uid}.mp4", sig, info)
    return MediaPool([ref]), ref


def _project(src_clips=((0, 10), (10, 20)), dst_clips=((100, 104),), dst_size=(1080, 1920), dst_fps=60):
    """Film 16:9 (źródło) i Short 9:16 (cel) z jedną pulą mediów (jak sekwencje jednego projektu)."""
    pool, ref = _pool()
    src = Sequence.create("Film", fps=60)
    dst = Sequence.create("Short 1", *dst_size, fps=dst_fps)
    groups = [src.insert_media(ref, src_in=a * S, src_out=b * S) for a, b in src_clips]
    for a, b in dst_clips:
        dst.insert_media(ref, src_in=a * S, src_out=b * S)
    seqs = [src, dst]
    pool.sequence_source = lambda: seqs
    return pool, src, dst, groups, seqs


def _clips(seq, uids):
    return [edit.find_clip(seq, u)[1] for u in uids]


# ---------------------------------------------------------------- logika

def test_copy_to_end_keeps_source():
    pool, src, dst, [[v1, a1], _g2], _s = _project()
    before = src.to_dict()
    end0 = dst.duration
    res = CB.transfer(src, [v1.uid], dst, pool, "end")
    assert len(res.uids) == 2 and not {v1.uid, a1.uid} & set(res.uids)
    new = _clips(dst, res.uids)
    assert all(c.start == end0 for c in new)                         # na końcu celu
    assert len({c.link for c in new}) == 1 and new[0].link and new[0].link != v1.link
    assert res.end == end0 + 10 * S
    assert src.to_dict() == before                                   # kopia – źródło bez zmian
    nv = next(c for c in new if c.stream == "video")
    assert edit.find_clip(dst, nv.uid)[0] is dst.visual_stack()[0]   # najniższa ścieżka obrazu celu
    assert nv.props.get("rect") == v1.props.get("rect")             # 16:9 → 9:16 „jak jest”


def test_copy_to_empty_sequence_starts_at_zero():
    pool, src, dst, [[v1, _a1], _g2], _s = _project(dst_clips=())
    res = CB.transfer(src, [v1.uid], dst, pool)
    assert {c.start for c in _clips(dst, res.uids)} == {0}


def test_move_leaves_gap_and_moves_markers():
    pool, src, dst, [g1, [v2, a2]], _s = _project()
    hl = edit.add_range(src, 12 * S, 15 * S, "Akcja")
    pt = edit.add_marker(src, 2 * S, "Poza")
    end0 = dst.duration
    res = CB.transfer(src, [v2.uid], dst, pool, move=True)
    assert len(res.uids) == 2 and res.markers == 1
    assert edit.find_clip(src, v2.uid)[1] is None and edit.find_clip(src, a2.uid)[1] is None
    assert edit.find_clip(src, g1[0].uid)[1].start == 0              # luka – nic się nie przesunęło
    assert src.duration == 10 * S
    assert [m["uid"] for m in src.markers] == [pt["uid"]]           # highlight z zakresu przeniesiony
    m = next(m for m in dst.markers if m.get("name") == "Akcja")
    assert (m["time"], m["end"]) == (end0 + 2 * S, end0 + 5 * S) and m["uid"] != hl["uid"]


def test_playhead_and_collision_new_track():
    pool, src, dst, [[v1, _a1], _g2], _s = _project()
    n0 = len(dst.visual_stack())
    res = CB.transfer(src, [v1.uid], dst, pool, "playhead", t=2 * S + 5)
    nv = next(c for c in _clips(dst, res.uids) if c.stream == "video")
    assert nv.start == 2 * S                                         # wyrównane do klatki celu
    assert res.new_tracks >= 1 and len(dst.visual_stack()) == n0 + 1  # zajęte – nowa ścieżka nad
    assert edit.find_clip(dst, nv.uid)[0] is dst.visual_stack()[1]


def test_transition_between_moved_clips_stays_and_with_neighbour_goes():
    pool, src, dst, groups, _s = _project(((0, 5), (5, 10), (10, 15)))
    [v1, _a], [v2, _b], [v3, _c] = groups
    track = edit.find_clip(src, v1.uid)[0].uid
    assert edit.add_transition(src, track, 5 * S, "dissolve", S)
    assert edit.add_transition(src, track, 10 * S, "dissolve", S)
    res = CB.transfer(src, [v1.uid, v2.uid], dst, pool, move=True)
    moved = [c for c in _clips(dst, res.uids) if c.stream == "video"]
    assert sum(1 for c in moved if c.props.get("trans_in")) == 1     # przejście między przenoszonymi zostaje
    assert not edit.find_clip(src, v3.uid)[1].props.get("trans_in")  # sąsiad bez lewego klipu – przejście znika


def test_other_fps_snaps_to_target_frames():
    pool, src, dst, _g, _s = _project(dst_fps=30)
    v = src.insert_media(pool.get("m1"), src_in=0, src_out=int(frame_ticks(Fraction(60))) * 7, at=30 * S)[0]
    res = CB.transfer(src, [v.uid], dst, pool)
    ft = int(frame_ticks(Fraction(30)))
    for c in _clips(dst, res.uids):
        assert c.start % ft == 0 and c.duration % ft == 0
    assert (dst.width, dst.height) == (1080, 1920)


def test_nested_cycle_is_skipped_and_source_untouched():
    pool, src, dst, _g, seqs = _project()
    inner = src.insert_sequence(dst, 30 * S)                        # klip sekwencji „Short 1” w filmie
    before = src.to_dict()
    res = CB.transfer(src, [inner[0].uid], dst, pool, move=True)
    assert not res.uids and res.skipped
    assert src.to_dict() == before
    # w drugą stronę: film zagnieżdżony w Shorcie → klip Shorta (z filmem w środku) nie wejdzie do filmu
    pool2, a, b, _g2, _s2 = _project()
    nb = b.insert_sequence(a, 0)
    assert not nesting.can_nest(a, b, pool2)
    res = CB.transfer(b, [nb[0].uid], a, pool2)
    assert not res.uids and res.skipped


def test_locked_track_is_not_moved():
    pool, src, dst, [[v1, a1], _g2], _s = _project()
    edit.find_clip(src, v1.uid)[0].locked = True
    edit.find_clip(src, a1.uid)[0].locked = True
    res = CB.transfer(src, [v1.uid], dst, pool, move=True)
    assert not res.uids and edit.find_clip(src, v1.uid)[1] is not None


def test_copy_range_keeps_leading_gap():
    pool, src, dst, _g, _s = _project(((0, 10),))
    edit.find_clip(src, _g[0][0].uid)[1].start = 2 * S              # luka 0–2 s
    edit.find_clip(src, _g[0][1].uid)[1].start = 2 * S
    data = CB.copy_range(src, 0, 6 * S, pool)
    assert data["t0"] == 0 and data["t1"] == 6 * S
    res = CB.paste_clips(dst, data, CB.dest_time(dst), pool, CB.base_track(dst))
    assert {c.start for c in _clips(dst, res.uids)} == {4 * S + 2 * S}
    assert {c.duration for c in _clips(dst, res.uids)} == {4 * S}


# ---------------------------------------------------------------- okno

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

V916 = ("Short A", 1080, 1920, Fraction(60))
V916B = ("Short B", 1080, 1920, Fraction(60))


@pytest.fixture(scope="module")
def clip6(tmp_path_factory):
    from tests.media_samples import make_video
    return make_video(tmp_path_factory.mktemp("transfer") / "gra.mp4", seconds=6, fps=30, size=(320, 180))


def _vw(tmp_path, clip):
    """Okno z filmem (klip 6 s na 0) i dwoma Shortsami; bieżący – film."""
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip)
    film = ws.seq
    clips = ws.insert_asset(aid, at=0)
    s1 = ws.new_sequence(values=V916)
    s2 = ws.new_sequence(values=V916B)
    ws.set_current(film.uid)
    return w, ws, film, s1, s2, clips


def _video(clips):
    return next(c for c in clips if c.stream == "video")


def test_transfer_clips_two_undo_steps(qapp, tmp_path, clip6):
    w, ws, film, s1, _s2, clips = _vw(tmp_path, clip6)
    v = _video(clips)
    ws.timeline.select([v.uid])
    new = ws.transfer_clips(None, s1.uid, "end", move=True)
    assert len(new) == len(clips) and ws.seq is film                          # zostajemy w bieżącej zakładce
    assert edit.find_clip(film, v.uid)[1] is None
    assert ws.docs[s1.uid].undo_stack.undoText() == "Wklej z „Sekwencja 1”"
    assert ws.doc.undo_stack.undoText() == "Przenieś do „Short A”"
    assert w.project.seq_views[s1.uid]["t"] == 6 * S                 # głowica celu za wklejonym
    assert "Ctrl+Z" in w.statusBar().currentMessage()
    ws.doc.undo_stack.undo()                                         # Ctrl+Z w źródle – klipy wracają
    assert edit.find_clip(film, v.uid)[1] is not None
    assert all(edit.find_clip(s1, u)[1] is not None for u in new)    # cel bez zmian
    ws.docs[s1.uid].undo_stack.undo()                                # Ctrl+Z w celu – wklejone znikają
    assert all(edit.find_clip(s1, u)[1] is None for u in new)
    # nic nie wklejono (pętla) → brak wpisu w źródle
    ws.docs[s1.uid].undo_stack.redo()
    inner = ws.insert_sequence(s1.uid, at=10 * S)
    count = ws.doc.undo_stack.count()
    ws.timeline.select([inner[0].uid])
    assert ws.transfer_clips(None, s1.uid, move=True) == []
    assert ws.doc.undo_stack.count() == count and edit.find_clip(film, inner[0].uid)[1] is not None
    assert "pętlę" in w.statusBar().currentMessage()
    ws.close()


def test_copy_at_playhead_uses_tab_view(qapp, tmp_path, clip6):
    w, ws, film, s1, _s2, clips = _vw(tmp_path, clip6)
    ws.timeline.select([_video(clips).uid])
    ws.transfer_clips(None, s1.uid, "end")                           # Short: 0–6 s
    w.project.seq_views[s1.uid]["t"] = 2 * S                         # głowica zakładki Shorta
    new = ws.transfer_clips(None, s1.uid, "playhead")
    nv = next(c for c in (edit.find_clip(s1, u)[1] for u in new) if c.stream == "video")
    assert nv.start == 2 * S and edit.find_clip(s1, nv.uid)[0] is s1.visual_stack()[1]   # kolizja – nowa ścieżka
    assert edit.find_clip(film, _video(clips).uid)[1] is not None    # kopia – źródło zostaje
    ws.close()


def test_context_and_edit_menus(qapp, tmp_path, clip6):
    from tests.test_ui import _all_buttons_without_tip
    w, ws, film, s1, s2, clips = _vw(tmp_path, clip6)
    v = _video(clips)
    ws.timeline.select([v.uid])
    m = ws.build_context_menu(v.uid, edit.find_clip(film, v.uid)[0].uid, 0)
    subs = {a.menu().property("transfer"): a.menu() for a in m.actions() if a.menu() is not None
            and a.menu().property("transfer")}
    assert set(subs) == {"copy", "move"}
    targets = [a.menu() for a in subs["move"].actions() if a.menu() is not None]
    assert [t.title() for t in targets] == ["Short A", "Short B"]    # bez bieżącej, kolejność zakładek
    labels = [a.text() for a in targets[1].actions()]
    assert labels[0] == "Na końcu" and labels[1].startswith("W miejscu głowicy (")
    assert any(a is ws.actions_by_id["seq_from_sel"] for a in subs["move"].actions())
    targets[1].actions()[0].trigger()                                # Przenieś → na koniec „Short B”
    assert edit.find_clip(film, v.uid)[1] is None and len(list(edit.all_clips(s2))) == len(clips)
    # menu Edycja – te same podmenu (wypełniane przy otwarciu)
    em = next(x for x in w.edit_menu.actions() if x.menu() is not None and x.menu().property("transfer") == "copy")
    em.menu().aboutToShow.emit()
    assert [a.menu().title() for a in em.menu().actions() if a.menu() is not None] == ["Short A", "Short B"]
    assert not _all_buttons_without_tip(ws)
    ws.close()


def test_new_sequence_from_selection_io_and_highlight(qapp, tmp_path, clip6):
    w, ws, film, _s1, _s2, clips = _vw(tmp_path, clip6)
    v = _video(clips)
    ws.timeline.select([v.uid])
    n0 = len(w.project.sequences)
    q = ws.new_sequence_from()
    assert ws.seq is q and q.uid in ws.open_tabs() and len(w.project.sequences) == n0 + 1
    assert (q.width, q.height, q.fps) == (film.width, film.height, film.fps)
    assert {c.start for _t, c in edit.all_clips(q)} == {0} and len(list(edit.all_clips(q))) == len(clips) and q.name == "Sekwencja 1 – fragment"
    assert set(ws.timeline.selection) == {c.uid for _t, c in edit.all_clips(q)}
    # I/O
    ws.set_current(film.uid)
    assert not ws.actions_by_id["seq_from_io"].isEnabled()
    film.in_point, film.out_point = 1 * S, 4 * S
    ws._update_actions()
    assert ws.actions_by_id["seq_from_io"].isEnabled()
    io = ws.new_sequence_from_io()
    assert ws.seq is io and io.duration == 3 * S and io.name == "Sekwencja 1 – fragment 2"
    # highlight – nazwa z highlightu, sam znacznik nie trafia do kopii
    ws.set_current(film.uid)
    hl = edit.add_range(film, 2 * S, 3 * S, "Boss")
    edit.add_marker(film, int(2.5 * S), "Środek")
    h = ws.new_sequence_from_highlight(hl["uid"])
    assert h.name == "Boss" and h.duration == S and [m["name"] for m in h.markers] == ["Środek"]
    assert (h.width, h.height) == (film.width, film.height)
    ws.close()


def test_highlight_menus_copy_to_sequence(qapp, tmp_path, clip6):
    w, ws, film, s1, _s2, clips = _vw(tmp_path, clip6)
    hl = edit.add_range(film, 2 * S, 5 * S, "Boss")
    ws.markers.refresh()
    m = ws.build_context_menu(None, None, ("marker", hl["uid"]))
    texts = [a.text() for a in m.actions()]
    assert "Nowa sekwencja z highlightu" in texts and "Kopiuj highlight do sekwencji" in texts
    ws.markers.select([hl["uid"]])
    pm = ws.markers.build_menu(hl["uid"])
    sub = next(a.menu() for a in pm.actions() if a.text() == "Kopiuj highlight do sekwencji")
    short_a = next(a.menu() for a in sub.actions() if a.menu() is not None and a.menu().title() == "Short A")
    short_a.actions()[0].trigger()
    assert s1.duration == 3 * S and len(list(edit.all_clips(s1))) == len(clips)
    assert ws.docs[s1.uid].undo_stack.undoText() == "Wklej z „Sekwencja 1”"
    assert len(list(edit.all_clips(film))) == len(clips)            # źródło bez zmian
    # linijka bez znacznika – menu zakresu I/O
    rm = ws.build_context_menu(None, None, ("ruler", S))
    assert ws.actions_by_id["seq_from_io"] in rm.actions()
    ws.close()


def _tab_point(ws, uid):
    tabs = ws.seq_tabs
    r = tabs.bar.tabRect(tabs.index_of(uid))
    return ws.timeline.mapFromGlobal(tabs.bar.mapToGlobal(r.center()))


def _clip_point(tl, uid):
    tr_, c = edit.find_clip(tl.seq, uid)
    row = next(r for r in tl.rows() if r.track.uid == tr_.uid)
    return QPoint(int((tl.t_to_x(c.start) + tl.t_to_x(c.end)) / 2), int(tl.row_y(row) + row.h / 2))


@pytest.mark.parametrize("ctrl", [False, True])
def test_drag_clip_onto_tab(qapp, tmp_path, clip6, ctrl):
    w, ws, film, s1, _s2, clips = _vw(tmp_path, clip6)
    QGuiApplication.processEvents()
    tl = ws.timeline
    tl.snapping = False
    tl.set_pps(100.0)
    tl.set_scroll_x(0)
    v = _video(clips)
    a = _clip_point(tl, v.uid)
    b = _tab_point(ws, s1.uid)
    assert ws.seq_tabs.tab_at_global(tl.mapToGlobal(b)) == s1.uid
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(tl, a + QPoint(40, 0))                           # zwykłe przesunięcie po osi…
    QTest.mouseMove(tl, b)                                           # …potem nad zakładkę „Short A”
    assert ws.seq_tabs.drop_target == s1.uid
    assert edit.find_clip(film, v.uid)[1].start == 0                 # podgląd przesunięcia wycofany
    assert tl._drag_label and "Short A" in tl._drag_label[1]
    mods = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, mods, b)
    assert ws.seq is film and ws.seq_tabs.drop_target is None
    assert len(list(edit.all_clips(s1))) == len(clips)
    assert (edit.find_clip(film, v.uid)[1] is not None) == ctrl     # Ctrl – kopia, bez – przeniesienie
    if not ctrl:
        assert ws.doc.undo_stack.undoText() == "Przenieś do „Short A”"
    ws.close()


def test_drag_over_current_tab_and_escape(qapp, tmp_path, clip6):
    w, ws, film, s1, _s2, clips = _vw(tmp_path, clip6)
    QGuiApplication.processEvents()
    tl = ws.timeline
    v = _video(clips)
    a = _clip_point(tl, v.uid)
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(tl, _tab_point(ws, film.uid))                    # bieżąca zakładka – ignorowana
    assert ws.seq_tabs.drop_target is None
    QTest.mouseMove(tl, _tab_point(ws, s1.uid))
    assert ws.seq_tabs.drop_target == s1.uid
    QTest.keyClick(tl, Qt.Key.Key_Escape)
    assert ws.seq_tabs.drop_target is None
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _tab_point(ws, s1.uid))
    assert not list(edit.all_clips(s1)) and edit.find_clip(film, v.uid)[1].start == 0
    ws.close()


def test_drop_library_tile_on_tab(qapp, tmp_path, clip6):
    from PySide6.QtCore import QMimeData, QPointF
    from PySide6.QtGui import QDropEvent
    from studio_hd.canvas.view import ASSET_MIME
    w, ws, film, s1, _s2, clips = _vw(tmp_path, clip6)
    QGuiApplication.processEvents()
    aid = w.lib.import_file(str(clip6)).aid
    md = QMimeData()
    md.setData(ASSET_MIME, str(aid).encode())
    tabs = ws.seq_tabs
    pos = QPointF(tabs.mapFromGlobal(tabs.bar.mapToGlobal(tabs.bar.tabRect(tabs.index_of(s1.uid)).center())))
    ev = QDropEvent(pos, Qt.DropAction.CopyAction, md, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    tabs.dropEvent(ev)
    assert ws.seq is s1 and len(list(edit.all_clips(s1))) == len(clips)       # przejście na zakładkę + wstawienie
    ws.close()
