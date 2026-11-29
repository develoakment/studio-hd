"""Tryb Wideo, etap 2: odtwarzacz, oś czasu (mysz), obszar roboczy, skróty i zapis projektu."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from studio_hd.video import edit
from studio_hd.video.media import probe
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks, ticks_to_s
from tests.media_samples import make_video, make_wav
from tests.test_ui import _all_buttons_without_tip, _window

S = s_to_ticks(1)


@pytest.fixture
def clip4(tmp_path):
    return make_video(tmp_path / "gra.mp4", seconds=4, fps=30)


def _wait(cond, ms=5000):
    from PySide6.QtWidgets import QApplication
    import time
    end = time.perf_counter() + ms / 1000
    while time.perf_counter() < end:
        QApplication.processEvents()
        if cond():
            return True
        QTest.qWait(10)
    return False


def test_player_seek_step_and_play(qapp, clip4):
    from studio_hd.video.playback import Player
    info = probe(clip4)
    ref = MediaRef("m", str(clip4), "s", info)
    seq = Sequence.create(fps=30)
    seq.insert_media(ref)
    pl = Player(MediaPool([ref]), audio=False)
    frames = []
    pl.frame_ready.connect(frames.append)
    pl.set_sequence(seq)
    assert _wait(lambda: frames)
    pl.seek(s_to_ticks(1.5))
    assert _wait(lambda: len(frames) >= 2)
    assert frames[-1].pixelColor(frames[-1].width() // 2, frames[-1].height() // 2).blue() > 150   # 2. sekunda
    pl.step(3)
    assert abs(ticks_to_s(pl.position) - 1.6) < 1e-6
    pl.play()
    QTest.qWait(400)
    assert pl.playing and 1.8 < ticks_to_s(pl.clock()) < 2.4
    pl.pause()
    pl.seek(s_to_ticks(3.9))
    pl.play()
    assert _wait(lambda: not pl.playing, 2000)                      # zatrzymuje się na końcu
    pl.shuttle(1)
    pl.shuttle(1)
    assert pl.speed == 2                                            # L, L → 2×
    pl.shuttle(0)
    assert not pl.playing
    pl.close()


def _video_window(tmp_path, clip):
    w = _window(tmp_path)
    w.show()
    w.set_mode("video")
    ws = w.video
    ws.ask_match = False
    aid = w.lib.import_file(str(clip)).aid
    return w, ws, aid


def test_mode_switch_hides_graphics(qapp, tmp_path, clip4):
    w, ws, _aid = _video_window(tmp_path, clip4)
    assert w.mode == "video" and w.center_stack.currentWidget() is ws
    assert not w.a_del.isVisible() and not w.tool_actions["text"].isVisible()
    assert w.video_menu.menuAction().isVisible()
    assert ws.seq.name == "Sekwencja 1" and w.undo_group.activeStack() is ws.doc.undo_stack
    w.set_mode("graphics")
    assert w.a_del.isVisible() and not w.video_menu.menuAction().isVisible()
    assert w.undo_group.activeStack() is w.scene.undo_stack
    assert not _all_buttons_without_tip(ws)
    ws.close()


def test_video_menu_grouped_with_show_all(qapp, tmp_path, clip4):
    """Menu „Wideo” jest krótkie (podmenu z kategoriami), a „Pokaż wszystkie” na końcu ma pełną listę poleceń."""
    w, ws, _aid = _video_window(tmp_path, clip4)
    top = [a for a in w.video_menu.actions() if not a.isSeparator()]
    assert len(top) <= 16
    assert top[-1].text() == "Pokaż wszystkie" and top[-1].menu() is not None

    def reach(menu):
        out = set()
        for a in menu.actions():
            out |= reach(a.menu()) if a.menu() is not None else {a}
        return out

    full = reach(top[-1].menu())
    grouped = set().union(*(reach(a.menu()) if a.menu() is not None else {a} for a in top[:-1]))
    for aid, a in ws.actions_by_id.items():
        if a in full:
            assert a in grouped, aid                    # każde polecenie z pełnej listy jest też w kategoriach
    ws.close()


def test_insert_split_undo_markers_save(qapp, tmp_path, clip4):
    w, ws, aid = _video_window(tmp_path, clip4)
    clips = ws.insert_asset(aid, at=0)
    assert len(clips) == 3 and (ws.seq.width, ws.seq.height) == (320, 180)      # auto-dopasowanie sekwencji
    assert ws.seq.fps == 30
    ws.seek(2 * S)
    ws.timeline.clear_selection()
    ws.actions_by_id["split"].trigger()
    assert sum(len(t.clips) for t in ws.seq.tracks) == 6
    w.undo()
    assert sum(len(t.clips) for t in ws.seq.tracks) == 3
    w.redo()
    ws.seek(1 * S)
    ws.actions_by_id["marker"].trigger()
    ws.actions_by_id["marker"].trigger()                                        # ten sam moment – bez duplikatu
    assert len(ws.seq.markers) == 1 and ws.markers.tree.topLevelItemCount() == 1
    assert w.project.is_dirty()
    path = tmp_path / "film.shd"
    w.project.save(str(path))
    from studio_hd.core.project import Project
    p2 = Project.load(str(path))
    assert len(p2.sequences) == 1 and len(p2.sequences[0].markers) == 1
    assert sum(len(t.clips) for t in p2.sequences[0].tracks) == 6
    assert not w.project.is_dirty()
    ws.close()


def test_library_double_click_switches_mode(qapp, tmp_path, clip4):
    w = _window(tmp_path)
    aid = w.lib.import_file(str(clip4)).aid
    w.insert_asset(aid)
    assert w.mode == "video" and w.video.seq.duration > 0
    w.video.close()


def test_delete_shortcut_and_ripple(qapp, tmp_path, clip4):
    w, ws, aid = _video_window(tmp_path, clip4)
    ws.insert_asset(aid, at=0)
    ws.seek(2 * S)
    ws.split_clips()
    first = [c for c in ws.seq.tracks[0].clips if c.start == 0][0]
    ws.timeline.select([first.uid])
    assert len(ws.timeline.selection) == 3                                      # obraz + 2 ścieżki audio
    ws.actions_by_id["ripple_delete"].trigger()
    assert all(c.start == 0 for t in ws.seq.tracks for c in t.clips)
    assert ws.seq.duration == 2 * S
    ws.close()


def _clip_point(tl, clip, track, frac=0.5):
    row = next(r for r in tl.rows() if r.track.uid == track.uid)
    x = tl.t_to_x(clip.start) + (tl.t_to_x(clip.end) - tl.t_to_x(clip.start)) * frac
    return QPoint(int(x), int(tl.row_y(row) + row.h / 2))


def test_timeline_mouse_move_trim_and_undo(qapp, tmp_path, clip4):
    w, ws, aid = _video_window(tmp_path, clip4)
    ws.insert_asset(aid, at=0)
    tl = ws.timeline
    tl.resize(1200, 400)
    tl.snapping = False
    tl.set_pps(100.0)
    tl.set_scroll_x(0)
    v = ws.seq.tracks[0].clips[0]
    track = ws.seq.tracks[0]
    p = _clip_point(tl, v, track)
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseMove(tl, p + QPoint(50, 0))
    QTest.mouseMove(tl, p + QPoint(100, 0))
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p + QPoint(100, 0))
    v = ws.seq.tracks[0].clips[0]
    assert abs(ticks_to_s(v.start) - 1.0) < 0.05                                # 100 px = 1 s
    assert all(abs(ticks_to_s(c.start) - 1.0) < 0.05 for t in ws.seq.tracks for c in t.clips)   # dźwięk razem
    assert ws.doc.undo_stack.count() == 2                                        # wstawienie + przesunięcie
    # przycięcie końca o 1 s
    end = QPoint(int(tl.t_to_x(v.end)) - 2, _clip_point(tl, v, track).y())
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
    QTest.mouseMove(tl, end - QPoint(100, 0))
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end - QPoint(100, 0))
    v = ws.seq.tracks[0].clips[0]
    assert abs(ticks_to_s(v.duration) - 3.0) < 0.05
    ws.doc.undo_stack.undo()
    assert abs(ticks_to_s(ws.seq.tracks[0].clips[0].duration) - 4.0) < 0.05
    ws.doc.undo_stack.undo()
    assert ws.seq.tracks[0].clips[0].start == 0
    # rubber band zaznacza klipy
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(1150, 40))
    QTest.mouseMove(tl, QPoint(200, 390))
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(200, 390))
    assert len(tl.selection) == 3
    ws.close()


def test_timeline_header_toggles_and_ruler_seek(qapp, tmp_path, clip4):
    w, ws, aid = _video_window(tmp_path, clip4)
    ws.insert_asset(aid, at=0)
    tl = ws.timeline
    tl.resize(1200, 400)
    tl.grab()                                                    # rysowanie wypełnia obszary przycisków nagłówków
    audio = ws.seq.tracks_of("audio")[0]
    r = next(r for r, uid, attr, _tip in tl._header_hits if uid == audio.uid and attr == "muted")
    QTest.mouseClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center().toPoint())
    assert ws.doc.track(audio.uid).muted
    ws.doc.undo_stack.undo()
    assert not ws.doc.track(audio.uid).muted
    tl.set_pps(100.0)
    tl.set_scroll_x(0)
    from studio_hd.ui.video.timeline_view import HEADER_W
    QTest.mouseClick(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(HEADER_W + 250, 10))
    assert abs(ticks_to_s(ws.player.position) - 2.5) < 0.05
    ws.close()


def test_drop_paths_and_new_sequence_with_sfx(qapp, tmp_path, clip4):
    w, ws, aid = _video_window(tmp_path, clip4)
    wav = make_wav(tmp_path / "boom.wav", 0.5)
    clips = ws.insert_paths([str(clip4), str(wav)], at=0)
    assert len(clips) == 4                                       # wideo (obraz+2 audio) + SFX
    sfx = clips[-1]
    assert sfx.start == 4 * S                                    # kolejny plik za poprzednim
    seq2 = Sequence.create("Short", 1080, 1920, 60)
    w.project.sequences.append(seq2)
    ws._add_doc(seq2)
    ws.set_current(1)
    assert ws.seq is seq2 and w.undo_group.activeStack() is ws.doc.undo_stack
    ws.insert_asset(aid, at=0)
    assert (seq2.width, seq2.height) == (1080, 1920)             # sekwencja ustawiona ręcznie – bez dopasowania
    ws.close()


def test_keymap_schemes(qapp, tmp_path, clip4):
    w, ws, _aid = _video_window(tmp_path, clip4)
    from PySide6.QtGui import QKeySequence
    assert ws.actions_by_id["split"].shortcut() == QKeySequence("Ctrl+B")
    ws.apply_scheme("camtasia")
    assert ws.actions_by_id["split"].shortcut() == QKeySequence("S")
    assert w.settings.value("video/keymap") == "camtasia"
    ws.apply_scheme("filmora")
    ws.close()


def test_edit_document_drag_preview_commit(qapp):
    from studio_hd.video.document import SequenceDocument
    from studio_hd.video.media import AudioTrack, MediaInfo
    info = MediaInfo(path="x.mp4", size=1, duration=10, has_video=True, width=1920, height=1080, fps_num=60,
                     fps_den=1, audio=[AudioTrack(1, 0, "aac", 2, 48000)])
    ref = MediaRef("m1", "x.mp4", "sig", info)
    seq = Sequence.create()
    seq.insert_media(ref)
    doc = SequenceDocument(seq, MediaPool([ref]))
    uid = seq.tracks[0].clips[0].uid
    doc.begin()
    for dt in (1, 2, 3):
        doc.preview(lambda d=dt: edit.move(seq, [uid], d * S))
    assert doc.commit("Przesuń") and seq.tracks[0].clips[0].start == 3 * S
    assert doc.undo_stack.count() == 1
    doc.undo_stack.undo()
    assert seq.tracks[0].clips[0].start == 0
    doc.begin()
    doc.preview(lambda: edit.move(seq, [uid], S))
    doc.cancel()
    assert seq.tracks[0].clips[0].start == 0 and doc.undo_stack.count() == 1
