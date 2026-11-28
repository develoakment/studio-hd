"""Poprawki 2.2, etap 20: kopiuj / wytnij / wklej / duplikuj / wklej atrybuty klipów w Trybie Wideo."""
from __future__ import annotations

import json
from fractions import Fraction

from studio_hd.video import clipboard as CB
from studio_hd.video import edit
from studio_hd.video import transitions as TR
from studio_hd.video.media import AudioTrack, MediaInfo
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks

S = s_to_ticks(1)


def _pool(uid="m1", sig="sig", audio=1, duration=120.0) -> tuple[MediaPool, MediaRef]:
    info = MediaInfo(path="x.mp4", size=1, duration=duration, has_video=True, width=1920, height=1080,
                     fps_num=60, fps_den=1, audio=[AudioTrack(i + 1, i, "aac", 2, 48000) for i in range(audio)])
    ref = MediaRef(uid, f"C:/nie-ma/{uid}.mp4", sig, info)
    return MediaPool([ref]), ref


def _seq(clips=((0, 10),), audio=1, fps=60):
    pool, ref = _pool(audio=audio)
    seq = Sequence.create(fps=fps)
    groups = [seq.insert_media(ref, src_in=a * S, src_out=b * S) for a, b in clips]
    return seq, pool, groups


def _rich(v):
    v.props.update(fx=[{"kind": "shake", "on": True, "amount": 30}], color=[{"type": "brightness", "value": 20}],
                   anim_in={"preset": "pop", "dur": S // 2}, rot=12.0,
                   kf={"opacity": [[0, 100.0, "linear"], [S, 20.0, "linear"]], "fx.0.amount": [[0, 10, "linear"]]})


# ---------------------------------------------------------------- logika

def test_copy_paste_video_with_audio():
    seq, pool, [[v, a]] = _seq()
    _rich(v)
    data = CB.copy_clips(seq, [v.uid], pool)
    assert data is not None and len(data["clips"]) == 2              # obraz + połączony dźwięk
    json.dumps(data)                                                 # schowek systemowy – czysty JSON
    res = CB.paste_clips(seq, data, 20 * S, pool)
    assert len(res.uids) == 2 and not {v.uid, a.uid} & set(res.uids)
    new = [edit.find_clip(seq, u)[1] for u in res.uids]
    assert all(c.start == 20 * S for c in new)
    assert len({c.link for c in new}) == 1 and new[0].link and new[0].link != v.link
    nv = next(c for c in new if c.stream == "video")
    assert nv.props == v.props                                       # efekty, kolor, animacje, klatki kluczowe
    assert res.end == 30 * S
    assert res.new_tracks == 0                                       # miejsce wolne – te same ścieżki
    assert edit.find_clip(seq, nv.uid)[0] is edit.find_clip(seq, v.uid)[0]


def test_paste_on_occupied_creates_track_above_and_below():
    seq, pool, [[v, a]] = _seq()
    data = CB.copy_clips(seq, [v.uid], pool)
    vt, at = edit.find_clip(seq, v.uid)[0], edit.find_clip(seq, a.uid)[0]
    res = CB.paste_clips(seq, data, 5 * S, pool)
    assert res.new_tracks == 2
    nv = next(edit.find_clip(seq, u) for u in res.uids if edit.find_clip(seq, u)[1].stream == "video")
    na = next(edit.find_clip(seq, u) for u in res.uids if edit.find_clip(seq, u)[1].stream != "video")
    vs, au = seq.visual_stack(), seq.audio_stack()
    assert vs.index(nv[0]) == vs.index(vt) + 1                       # obraz – nowa ścieżka nad
    assert au.index(na[0]) == au.index(at) + 1                       # dźwięk – nowa ścieżka pod


def test_paste_keeps_layout_and_transition():
    seq, pool, [[v1, a1], [v2, a2]] = _seq(((0, 5), (5, 10)))
    over = seq.insert_element({"items": []}, 2 * S, 3 * S)           # napis na ścieżce nakładek
    assert edit.add_transition(seq, edit.find_clip(seq, v1.uid)[0].uid, 5 * S, "dissolve", S)
    data = CB.copy_clips(seq, [v1.uid, v2.uid, over.uid], pool)
    res = CB.paste_clips(seq, data, 30 * S, pool)
    new = {edit.find_clip(seq, u)[1].start: edit.find_clip(seq, u) for u in res.uids
           if edit.find_clip(seq, u)[1].audio_track is None}
    assert 32 * S in new and 30 * S in new and 35 * S in new
    vs = seq.visual_stack()
    assert vs.index(new[32 * S][0]) == vs.index(new[30 * S][0]) + 1  # nakładka dalej nad materiałem
    right = next(c for _t, c in edit.all_clips(seq) if c.uid in res.uids and c.start == 35 * S and c.stream == "video")
    assert TR.trans_of(right) is not None                            # przejście między kopiowanymi zostaje


def test_transition_without_left_clip_dropped():
    seq, pool, [[v1, _a1], [v2, _a2]] = _seq(((0, 5), (5, 10)))
    edit.add_transition(seq, edit.find_clip(seq, v1.uid)[0].uid, 5 * S, "dissolve", S)
    data = CB.copy_clips(seq, [v2.uid], pool)
    assert all("trans_in" not in e["clip"]["props"] for e in data["clips"])


def test_cut_and_paste_restores():
    seq, pool, [[v1, a1], [v2, a2], [v3, a3]] = _seq(((0, 5), (5, 10), (10, 15)))
    data = CB.copy_clips(seq, [v2.uid], pool)
    edit.delete(seq, [v2.uid])
    assert v3.start == 10 * S                                        # bez zamykania luki
    res = CB.paste_clips(seq, data, 20 * S, pool)
    assert sorted(edit.find_clip(seq, u)[1].start for u in res.uids) == [20 * S, 20 * S]


def test_paste_past_end():
    seq, pool, [[v, a]] = _seq()
    data = CB.copy_clips(seq, [v.uid], pool)
    res = CB.paste_clips(seq, data, 100 * S, pool)
    assert res.new_tracks == 0 and all(edit.find_clip(seq, u)[1].start == 100 * S for u in res.uids)
    assert seq.duration == 110 * S


def test_paste_to_target_track_and_locked():
    seq, pool, [[v, a]] = _seq()
    top = seq.add_track("overlay")
    data = CB.copy_clips(seq, [v.uid], pool)
    res = CB.paste_clips(seq, data, 0, pool, target=top.uid)
    nv = next(edit.find_clip(seq, u) for u in res.uids if edit.find_clip(seq, u)[1].stream == "video")
    assert nv[0] is top                                              # ścieżka docelowa (ostatnio kliknięta)
    seq2, pool2, [[w, _b]] = _seq()
    edit.find_clip(seq2, w.uid)[0].locked = True
    data2 = CB.copy_clips(seq2, [w.uid], pool2)
    res2 = CB.paste_clips(seq2, data2, 20 * S, pool2)
    t2 = next(edit.find_clip(seq2, u)[0] for u in res2.uids if edit.find_clip(seq2, u)[1].stream == "video")
    assert not t2.locked                                             # zablokowana – na inną ścieżkę


def test_paste_insert_ripples():
    seq, pool, [[v1, a1], [v2, a2]] = _seq(((0, 5), (5, 10)))
    edit.add_marker(seq, 7 * S, "po")
    data = CB.copy_clips(seq, [v1.uid], pool, markers=False)
    res = CB.paste_clips(seq, data, 5 * S, pool, insert=True)
    assert res.new_tracks == 0
    assert v2.start == 10 * S and a2.start == 10 * S                 # klipy za głowicą w prawo
    assert seq.markers[0]["time"] == 12 * S
    # głowica w środku klipu – klip dzielony, prawa część za wklejką
    seq, pool, [[v, a]] = _seq(((0, 10),))
    data = CB.copy_clips(seq, [v.uid], pool)
    CB.paste_clips(seq, data, 4 * S, pool, insert=True)
    starts = sorted(c.start for c in seq.tracks[0].clips)
    assert starts == [0, 4 * S, 14 * S] and v.end == 4 * S


def test_duplicate():
    seq, pool, [[v, a]] = _seq()
    res = CB.duplicate(seq, [v.uid], pool)
    assert len(res.uids) == 2 and all(edit.find_clip(seq, u)[1].start == 10 * S for u in res.uids)
    assert res.new_tracks == 0


def test_paste_other_project_adds_media_once():
    seq, pool, [[v, a]] = _seq()
    data = json.loads(json.dumps(CB.copy_clips(seq, [v.uid], pool)))
    other = Sequence.create(fps=60)
    pool2 = MediaPool()
    res = CB.paste_clips(other, data, 0, pool2)
    assert len(pool2) == 1 and len(res.uids) == 2 and res.new_media
    c = edit.find_clip(other, res.uids[0])[1]
    assert pool2.get(c.media).signature == "sig"
    res2 = CB.paste_clips(other, data, 50 * S, pool2)
    assert len(pool2) == 1 and not res2.new_media                    # ten sam plik – bez duplikatu
    pool3, _r = _pool(uid="inne", sig="sig")                         # ten sam plik pod innym uid
    third = Sequence.create(fps=60)
    res3 = CB.paste_clips(third, data, 0, pool3)
    assert len(pool3) == 1 and edit.find_clip(third, res3.uids[0])[1].media == "inne"


def test_paste_other_fps_snaps():
    seq, pool, [[v, a]] = _seq(((0, 10),))
    v.props["anim_in"] = {"preset": "pop", "dur": S}
    data = CB.copy_clips(seq, [v.uid], pool)
    other = Sequence.create(fps=Fraction(30000, 1001))
    res = CB.paste_clips(other, data, s_to_ticks(1.01), pool)
    from studio_hd.video.timeline import snap_to_frame
    for u in res.uids:
        c = edit.find_clip(other, u)[1]
        assert c.start == snap_to_frame(c.start, other.fps)
        assert c.end == snap_to_frame(c.end, other.fps)


def test_nested_paste_into_itself_refused():
    seq, pool, [[v, a]] = _seq()
    from studio_hd.video import nesting
    parent = Sequence.create("Rodzic", fps=60)
    seqs = [seq, parent]
    pool.sequence_source = lambda: seqs
    nest = parent.insert_sequence(seq, 0)
    assert nest and nesting.can_nest(parent, seq, pool)
    data = CB.copy_clips(parent, [nest[0].uid], pool)
    res = CB.paste_clips(seq, data, 0, pool)                         # sekwencja wklejona do siebie – cykl
    assert res.uids == [] and res.skipped
    ok = CB.paste_clips(parent, data, 20 * S, pool)
    assert len(ok.uids) == 2
    lonely = Sequence.create(fps=60)
    res3 = CB.paste_clips(lonely, data, 0, MediaPool())              # inny projekt – sekwencji tam nie ma
    assert res3.uids == [] and res3.skipped


def test_markers_copied_with_main_material():
    seq, pool, [[v1, a1], [v2, a2]] = _seq(((0, 5), (5, 10)))
    edit.add_marker(seq, 6 * S, "w środku")
    edit.add_range(seq, 6 * S, 8 * S, "zakres")
    m3 = edit.add_marker(seq, 2 * S, "poza")
    m3["short"] = "x"
    data = CB.copy_clips(seq, [v2.uid], pool)
    assert {m["name"] for m in data["markers"]} == {"w środku", "zakres"}
    res = CB.paste_clips(seq, data, 20 * S, pool)
    assert res.markers == 2
    times = sorted((m["time"], m.get("end") or 0) for m in seq.markers if m["time"] >= 20 * S)
    assert times == [(21 * S, 0), (21 * S, 23 * S)]
    over = seq.insert_element({"items": []}, 5 * S, 4 * S)           # napis – bez znaczników
    assert CB.copy_clips(seq, [over.uid], pool)["markers"] == []


def test_paste_attributes():
    seq, pool, [[v1, a1], [v2, a2]] = _seq(((0, 5), (5, 10)))
    _rich(v1)
    a1.props.update(volume=0.5, pan=-0.5, kf={"volume": [[0, 0.2, "linear"]]})
    v2.props["dim"] = 30
    data = CB.copy_clips(seq, [v1.uid], pool, anchor=v1.uid)
    avail = CB.available_attrs(data)
    assert avail["effects"] and avail["color"] and avail["anim"] and avail["transform"] and avail["audio"]
    assert avail["speed"] is False
    n, ok = CB.paste_attributes(seq, data, [v2.uid], ["effects", "color", "audio"], pool)
    assert ok and n == 2
    assert v2.props["fx"] == v1.props["fx"] and v2.props["color"] == v1.props["color"]
    assert "dim" not in v2.props                                     # grupa koloru zastąpiona w całości
    assert v2.props["kf"] == {"fx.0.amount": v1.props["kf"]["fx.0.amount"]}
    assert "anim_in" not in v2.props and "rot" not in v2.props       # niewybrane grupy bez zmian
    assert a2.props["volume"] == 0.5 and a2.props["kf"]["volume"] == [[0, 0.2, "linear"]]


def test_paste_attributes_speed_and_collision():
    seq, pool, [[v1, a1], [v2, a2], [v3, a3]] = _seq(((0, 4), (10, 14), (30, 34)))
    seq.tracks[0].clips.sort(key=lambda c: c.start)
    edit.set_speed(seq, [v1.uid], 2.0, pool)
    data = CB.copy_clips(seq, [v1.uid], pool)
    assert CB.available_attrs(data)["speed"]
    n, ok = CB.paste_attributes(seq, data, [v3.uid], ["speed"], pool)
    assert ok and n == 2 and v3.duration == 2 * S and a3.duration == 2 * S
    slow = CB.copy_clips(seq, [v1.uid], pool)
    for e in slow["clips"]:
        e["clip"]["props"].update(speed=0.25)
        e["clip"]["props"].pop("len", None)
    edit.move(seq, [v2.uid], -9 * S)                                 # v2 tuż za v1 – zwolnienie się nie zmieści
    n, ok = CB.paste_attributes(seq, slow, [v1.uid], ["speed"], pool)
    assert not ok


# ---------------------------------------------------------------- interfejs

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


@pytest.fixture
def clip4(tmp_path):
    from tests.media_samples import make_video
    return make_video(tmp_path / "gra.mp4", seconds=4, fps=30)


def _vw(tmp_path, clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip)
    ws.insert_asset(aid, at=0)
    w.activateWindow()
    QTest.qWaitForWindowActive(w, 2000)
    return w, ws


def _count(ws):
    return sum(len(t.clips) for t in ws.seq.tracks)


def _keys(widget, key, mods=Qt.KeyboardModifier.ControlModifier):
    widget.setFocus()
    QGuiApplication.processEvents()
    QTest.keyClick(widget, key, mods)
    QGuiApplication.processEvents()


def test_ui_shortcuts_copy_paste_undo(qapp, tmp_path, clip4):
    w, ws = _vw(tmp_path, clip4)
    tl = ws.timeline
    v = next(c for c in ws.seq.tracks[0].clips)
    tl.select([v.uid])
    n0, tracks0 = _count(ws), len(ws.seq.tracks)
    _keys(tl, Qt.Key.Key_C)
    assert ws.clipboard_clips() is not None                          # Ctrl+C trafia do Trybu Wideo
    ws.seek(10 * S)
    _keys(tl, Qt.Key.Key_V)
    assert _count(ws) == 2 * n0 and len(ws.seq.tracks) == tracks0
    new = [edit.find_clip(ws.seq, u)[1] for u in tl.selection]
    assert len(new) == n0 and all(c.start == 10 * S for c in new)    # wklejone zaznaczone, start = głowica
    assert ws.player.position == 14 * S                              # głowica na końcu wklejonego fragmentu
    _keys(tl, Qt.Key.Key_V)                                          # kolejne Ctrl+V – dalej
    assert sorted({edit.find_clip(ws.seq, u)[1].start for u in tl.selection}) == [14 * S]
    ws.seek(S)
    _keys(tl, Qt.Key.Key_V)                                          # zajęte – nowe ścieżki
    assert len(ws.seq.tracks) > tracks0
    w.undo()                                                         # jeden krok – razem z nowymi ścieżkami
    assert len(ws.seq.tracks) == tracks0 and _count(ws) == 3 * n0
    ws.close()


def test_ui_cut_paste_and_duplicate(qapp, tmp_path, clip4):
    w, ws = _vw(tmp_path, clip4)
    tl = ws.timeline
    v = ws.seq.tracks[0].clips[0]
    n0 = _count(ws)
    edit.add_marker(ws.seq, S, "boss")
    tl.select([v.uid])
    _keys(tl, Qt.Key.Key_X)
    assert _count(ws) == 0 and not ws.seq.markers                    # znacznik materiału wycięty razem z nim
    assert ws.doc.undo_stack.undoText() == "Wytnij"
    ws.seek(5 * S)
    _keys(tl, Qt.Key.Key_V)
    assert _count(ws) == n0 and ws.seq.markers[0]["time"] == 6 * S
    sel = set(tl.selection)
    _keys(tl, Qt.Key.Key_D)                                          # Ctrl+D – kopia za zaznaczeniem
    dup = [edit.find_clip(ws.seq, u)[1] for u in tl.selection]
    assert len(dup) == n0 and not sel & set(tl.selection) and all(c.start == 9 * S for c in dup)
    _keys(tl, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert ws.doc.undo_stack.undoText() == "Wklej z rozsunięciem"
    ws.close()


def test_ui_paste_image_and_text(qapp, tmp_path, clip4):
    w, ws = _vw(tmp_path, clip4)
    img = QImage(64, 48, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.green)
    QGuiApplication.clipboard().setImage(img)
    ws.seek(2 * S)
    new = ws.paste()
    assert len(new) == 1 and new[0].stream == "element" and new[0].start == 2 * S
    assert any(a.name == "Wklejony obraz" for a in w.lib.search())
    QGuiApplication.clipboard().setText("Boss pokonany!")
    new = ws.paste()
    items = new[0].props["element"]["items"]
    assert items[0]["type"] == "text" and items[0]["props"]["text"] == "Boss pokonany!"
    ws.close()


def test_ui_text_field_keeps_ctrl_v(qapp, tmp_path, clip4):
    w, ws = _vw(tmp_path, clip4)
    v = ws.seq.tracks[0].clips[0]
    ws.timeline.select([v.uid])
    ws.copy_clips()
    n0 = _count(ws)
    QGuiApplication.clipboard().setText("szukaj")
    from PySide6.QtWidgets import QLineEdit
    field = next(f for f in ws.library.findChildren(QLineEdit) if f.isVisible())
    field.clear()
    _keys(field, Qt.Key.Key_V)
    assert field.text() == "szukaj" and _count(ws) == n0             # w polu tekstowym – zwykłe wklejanie
    assert ws.paste() == []                                          # akcja przy fokusie w polu nic nie robi
    ws.close()


def test_ui_actions_do_not_collide_with_graphics(qapp, tmp_path, clip4):
    w, ws = _vw(tmp_path, clip4)
    A = ws.actions_by_id
    assert not w.a_copy.isVisible() and not w.a_paste.isVisible() and not w.a_dup.isVisible()
    assert all(A[k].isVisible() for k in ("copy", "cut", "paste", "duplicate"))
    assert A["copy"] in w.edit_menu.actions() and A["paste_attrs"] in w.edit_menu.actions()
    w.set_mode("graphics")
    assert w.a_copy.isVisible() and not A["copy"].isVisible()
    from studio_hd.canvas.items import ShapeItem
    it = ShapeItem({})
    w.scene.add(it, commit="x")
    it.setSelected(True)
    QGuiApplication.clipboard().clear()
    _keys(w.view, Qt.Key.Key_C)                                       # Ctrl+C w Grafice – obiekty płótna
    md = QGuiApplication.clipboard().mimeData()
    assert md.hasFormat("application/x-studiohd-items") and not md.hasFormat(CB.MIME)
    w.set_mode("video")
    ws.seek(6 * S)
    new = ws.paste()                                                  # obiekt z Grafiki – element na osi
    assert len(new) == 1 and new[0].props["element"]["items"][0]["type"] == "shape"
    w.project.mark_saved()
    ws.close()


def test_ui_context_menu_and_paste_attributes(qapp, tmp_path, clip4):
    w, ws = _vw(tmp_path, clip4)
    tl = ws.timeline
    v = ws.seq.tracks[0].clips[0]
    v.props["fx"] = [{"kind": "shake", "on": True}]
    tl.select([v.uid])
    m = ws.build_context_menu(v.uid, ws.seq.tracks[0].uid, 0)
    texts = [a.text() for a in m.actions()]
    assert {"Kopiuj", "Wytnij", "Wklej", "Wklej atrybuty…", "Duplikuj"} <= set(texts)
    ws.copy_clips()
    m = ws.build_context_menu(None, ws.seq.tracks[0].uid, 8 * S)
    paste_here = next(a for a in m.actions() if a.text() == "Wklej tutaj")
    assert paste_here.isEnabled()
    paste_here.trigger()
    other = [c for c in ws.seq.tracks[0].clips if c.start == 8 * S]
    assert other and other[0].props["fx"] == v.props["fx"]
    other[0].props.pop("fx")
    tl.select([other[0].uid])
    dlg = ws.paste_attributes(run=False)
    assert dlg.checks["effects"].isChecked() and not dlg.checks["anim"].isChecked()
    assert ws.paste_attributes(dlg.groups()) == 1
    assert edit.find_clip(ws.seq, other[0].uid)[1].props["fx"] == v.props["fx"]
    assert ws.doc.undo_stack.undoText() == "Wklej atrybuty"
    from tests.test_ui import _all_buttons_without_tip
    assert not _all_buttons_without_tip(dlg)
    dlg.deleteLater()
    ws.close()
