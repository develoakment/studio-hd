"""Poprawki 2.1, etap 14: wspólny stos ścieżek obrazu, przeciąganie między ścieżkami, nowa ścieżka przy przeciąganiu,
„Dodaj ścieżkę” w menu, puste ścieżki znikają same."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from studio_hd.video import edit
from studio_hd.video.document import SequenceDocument
from studio_hd.video.elements import shape_element, text_element
from studio_hd.video.timeline import Clip, MediaPool, Sequence, Track, new_uid, s_to_ticks

S = s_to_ticks(1)


def _el(seq: Sequence, track: Track, start: int, dur: int = 2 * S, name: str = "") -> Clip:
    return seq.insert_element(shape_element("rect", 200), start, dur, track, name)


def _seq(*kinds: str) -> Sequence:
    seq = Sequence.create(video_tracks=0, audio_tracks=0)
    for k in kinds:
        seq.tracks.append(Track(new_uid(), k, ""))
    return seq


# ---------------------------------------------------------------- model

def test_old_sequence_keeps_layer_order_and_new_order_is_track_order():
    seq = _seq("video", "audio", "overlay", "video")            # [W1, A1, N1, W2] – zapis z wersji 1
    v1, a1, o1, v2 = seq.tracks
    d = seq.to_dict()
    d["v"] = 1
    old = Sequence.from_dict(d)
    assert [t.uid for t in old.visual_stack()] == [v1.uid, v2.uid, o1.uid]   # jak rysował stary kompozytor
    assert [t.uid for t in old.tracks if t.kind == "audio"] == [a1.uid]
    new = Sequence.from_dict(seq.to_dict())                    # wersja 2: kolejność ścieżek bez zmian
    assert [t.uid for t in new.visual_stack()] == [v1.uid, o1.uid, v2.uid]
    assert seq.to_dict()["v"] == 2


def test_add_track_positions_and_unique_names():
    seq = Sequence.create()                                     # Wideo 1, Audio 1
    o = seq.add_track("overlay")
    v = seq.add_track("video")                                  # „video” – pod nakładkami (jak dawniej)
    a = seq.add_track("audio")
    assert seq.visual_stack() == [seq.tracks[0], v, o]
    assert seq.audio_stack()[-1] is a
    names = [t.name for t in seq.tracks]
    assert len(names) == len(set(names))
    t = seq.add_track("overlay", index=0)
    assert seq.visual_stack()[0] is t


def test_move_to_between_kinds_collision_lock_and_linked_audio():
    seq = _seq("video", "overlay", "audio")
    v, o, a = seq.tracks
    c = _el(seq, v, 0)
    assert edit.move_to(seq, [c.uid], 0, o.uid)                 # Wideo → Nakładki
    assert c in o.clips and c not in v.clips
    assert edit.move_to(seq, [c.uid], S, v.uid)                 # z powrotem, z przesunięciem w czasie
    assert c in v.clips and c.start == S
    block = _el(seq, o, 0, 4 * S)
    assert not edit.move_to(seq, [c.uid], 0, o.uid)             # kolizja → bez zmian
    assert c in v.clips and c.start == S
    o.clips.remove(block)
    o.locked = True
    assert not edit.move_to(seq, [c.uid], 0, o.uid)             # zablokowana ścieżka
    o.locked = False
    assert not edit.move_to(seq, [c.uid], 0, a.uid) or c in v.clips     # obraz nie wchodzi na dźwięk
    assert c in v.clips
    # połączony dźwięk: przy przeniesieniu obrazu zmienia tylko czas
    snd = Clip(new_uid(), "", c.start, 0, c.duration, "audio:0", "L1")
    c.link = "L1"
    a.clips.append(snd)
    assert edit.move_to(seq, [c.uid, snd.uid], S, o.uid, anchor=c.uid)
    assert c in o.clips and snd in a.clips and snd.start == c.start == 2 * S


def test_interleaved_tracks_floor_up_matches_screen_and_compositor():
    seq = _seq("video", "audio", "overlay", "video")            # stos (od dołu): W1, N1, W2
    v1, _a, o1, v2 = seq.tracks
    c = _el(seq, v1, 0)
    assert edit.move(seq, [c.uid], 0, dtrack=1)                 # jedno piętro w górę = N1 (wiersz nad W1)
    assert c in o1.clips
    from studio_hd.video.transform import visible_at
    top = _el(seq, v2, 0)
    assert [cl.uid for _t, cl in visible_at(seq, S // 2)] == [c.uid, top.uid]   # W2 rysowana nad N1


def test_ensure_free_track_at_most_one_empty():
    seq = _seq("video", "audio")
    v, a = seq.tracks
    c = _el(seq, v, 0)
    new = edit.ensure_free_track(seq, "visual", {c.uid})
    assert new is v                                             # jedyny klip najwyższej ścieżki – bez nowej
    new = edit.ensure_free_track(seq, "visual")
    assert new is not v and new.kind == "overlay" and seq.visual_stack()[-1] is new
    assert edit.ensure_free_track(seq, "visual") is new         # pusta na górze – druga nie powstaje
    n = len(seq.tracks)
    assert edit.ensure_free_track(seq, "audio") is a            # pusta ścieżka dźwięku
    assert len(seq.tracks) == n
    a.clips.append(Clip(new_uid(), "", 0, 0, S, "audio:0"))
    na = edit.ensure_free_track(seq, "audio")
    assert na.kind == "audio" and seq.audio_stack()[-1] is na


def test_emptied_tracks_disappear_but_manual_and_minimum_stay():
    seq = Sequence.create()
    doc = SequenceDocument(seq, MediaPool())
    v = seq.tracks_of("video")[0]
    c = _el(seq, v, 0)
    o = doc.edit("add", lambda: seq.add_track("overlay"))
    assert o in seq.tracks                                       # ręcznie dodana pusta zostaje
    doc.edit("move", lambda: edit.move_to(seq, [c.uid], 0, o.uid))
    assert o in seq.tracks and v in seq.tracks                   # „Wideo 1” to podstawa stosu – zostaje
    o2 = doc.edit("add", lambda: seq.add_track("overlay"))
    doc.edit("move", lambda: edit.move_to(seq, [c.uid], 0, o2.uid))
    assert o not in seq.tracks                                   # straciła ostatni klip → znika
    doc.undo_stack.undo()
    assert any(t.uid == o.uid for t in seq.tracks)               # cofanie przywraca ścieżkę i klip
    assert any(cl.uid == c.uid for cl in doc.track(o.uid).clips)


def test_insert_track_above_below_and_remove_empty():
    seq = Sequence.create()
    v, a = seq.tracks
    up = edit.insert_track(seq, v.uid, "above")
    down = edit.insert_track(seq, v.uid, "below")
    assert seq.visual_stack() == [down, v, up]
    a2 = edit.insert_track(seq, a.uid, "above")
    a3 = edit.insert_track(seq, a.uid, "below")
    assert seq.audio_stack() == [a2, a, a3]
    top = edit.insert_track(seq, None, group="visual")
    assert seq.visual_stack()[-1] is top
    _el(seq, v, 0)
    assert edit.remove_empty_tracks(seq) == 5
    assert seq.visual_stack() == [v] and len(seq.audio_stack()) == 1   # minimum: jedna obrazu, jedna dźwięku


def test_track_numbers_like_filmora():
    seq = _seq("video", "audio", "overlay", "audio")
    v, a1, o, a2 = seq.tracks
    assert [edit.track_number(seq, t) for t in (v, o, a1, a2)] == [1, 2, 1, 2]
    assert edit.is_auto_name("Wideo 1") and edit.is_auto_name("Nakładki 3") and edit.is_auto_name("")
    assert edit.is_auto_name("Ścieżka 12") and not edit.is_auto_name("Kamerka")


def test_same_image_on_video_and_overlay_track(qapp):
    from studio_hd.video.compositor import Compositor

    def build(kinds):
        seq = _seq(*kinds, "audio")
        low, high = seq.tracks[0], seq.tracks[1]
        c1 = seq.insert_element(shape_element("rect", 600, {"fill": "#ff0000"}), 0, 2 * S, low)
        c2 = seq.insert_element(text_element("AB", None, 200), 0, 2 * S, high)
        assert c1 in low.clips and c2 in high.clips
        return seq
    comp = Compositor(MediaPool())
    a = comp.render(build(("video", "overlay")), S // 2, scale=0.25)
    b = comp.render(build(("overlay", "video")), S // 2, scale=0.25)
    comp.close()
    assert a == b


# ---------------------------------------------------------------- interfejs

@pytest.fixture
def clip4(tmp_path):
    from tests.media_samples import make_video
    return make_video(tmp_path / "gra.mp4", seconds=4, fps=30)


def _ready(tmp_path, clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip)
    ws.insert_asset(aid, at=0)
    tl = ws.timeline
    tl.resize(1200, 520)
    tl.snapping = False
    tl.set_pps(100.0)
    tl.set_scroll_x(0)
    return w, ws, aid, tl


def _point(tl, clip_uid):
    tr_, c = edit.find_clip(tl.seq, clip_uid)
    row = next(r for r in tl.rows() if r.track.uid == tr_.uid)
    x = (tl.t_to_x(c.start) + tl.t_to_x(c.end)) / 2
    if tr_.kind == "audio":                      # pasek tytułu – środek klipu dźwięku to linia głośności
        return QPoint(int(x), int(tl.row_y(row) + 8))
    return QPoint(int(x), int(tl.row_y(row) + row.h / 2))


def _drag(tl, a: QPoint, b: QPoint, release: bool = True):
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    QTest.mouseMove(tl, a + QPoint(0, (b.y() - a.y()) // 2))
    QTest.mouseMove(tl, b)
    if release:
        QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)


def _top_pad_y(tl) -> int:
    top = tl.rows()[0]
    return tl.row_y(top) - 8


def _with_title(ws):
    """Napis na nakładce nad nagraniem – najwyższa ścieżka obrazu nie jest pusta."""
    return ws.insert_element(text_element("TYTUŁ", None, 80), "Napis", at=5 * S)[0]


def test_drag_up_creates_one_track_one_undo_step(qapp, tmp_path, clip4):
    from studio_hd.ui.video.timeline_view import track_label
    w, ws, aid, tl = _ready(tmp_path, clip4)
    seq = ws.seq
    v = seq.tracks_of("video")[0].clips[0]
    # jedyny klip jedynej ścieżki obrazu w górę – nic nowego (najwyższa ścieżka „pusta” bez przeciąganego klipu)
    n_tracks = len(seq.tracks)
    p = _point(tl, v.uid)
    _drag(tl, p, QPoint(p.x(), _top_pad_y(tl)))
    assert len(seq.tracks) == n_tracks and tl.ghost is None
    _with_title(ws)
    n_tracks, n_undo = len(seq.tracks), ws.doc.undo_stack.count()
    p = _point(tl, v.uid)
    _drag(tl, p, QPoint(p.x(), _top_pad_y(tl)), release=False)
    assert tl.ghost is not None                                   # „duch” nowej ścieżki w podglądzie
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(p.x(), _top_pad_y(tl)))
    assert tl.ghost is None
    assert len(seq.tracks) == n_tracks + 1
    top = seq.visual_stack()[-1]
    assert any(c.uid == v.uid for c in top.clips)
    assert track_label(seq, top) == "Ścieżka 3"
    assert any(c.stream.startswith("audio") for t in seq.audio_stack() for c in t.clips)   # dźwięk na miejscu
    assert ws.doc.undo_stack.count() == n_undo + 1               # ścieżka + ruch = jeden krok
    # drugie przeciągnięcie jedynego klipu najwyższej ścieżki w górę – bez nowej ścieżki
    p = _point(tl, v.uid)
    _drag(tl, p, QPoint(p.x() + 100, _top_pad_y(tl)))           # + 1 s w czasie
    assert len(seq.tracks) == n_tracks + 1
    ws.doc.undo_stack.undo()
    ws.doc.undo_stack.undo()
    assert len(seq.tracks) == n_tracks                           # Ctrl+Z usuwa ścieżkę i przywraca klip
    assert any(c.uid == v.uid for c in seq.tracks_of("video")[0].clips)


def test_escape_cancels_drag_without_new_track(qapp, tmp_path, clip4):
    w, ws, aid, tl = _ready(tmp_path, clip4)
    seq = ws.seq
    v = seq.tracks_of("video")[0].clips[0]
    _with_title(ws)
    n_tracks, n_undo = len(seq.tracks), ws.doc.undo_stack.count()
    p = _point(tl, v.uid)
    _drag(tl, p, QPoint(p.x() + 60, _top_pad_y(tl)), release=False)
    assert len(seq.tracks) == n_tracks + 1
    QTest.keyClick(tl, Qt.Key.Key_Escape)
    assert len(seq.tracks) == n_tracks and v.uid in {c.uid for c in seq.tracks_of("video")[0].clips}
    assert edit.find_clip(seq, v.uid)[1].start == 0
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    assert ws.doc.undo_stack.count() == n_undo and not ws.doc.dragging


def test_drag_down_to_video_removes_emptied_track_and_locked_target(qapp, tmp_path, clip4):
    w, ws, aid, tl = _ready(tmp_path, clip4)
    seq = ws.seq
    base = seq.tracks_of("video")[0]
    title = _with_title(ws)
    over = edit.find_clip(seq, title.uid)[0]
    assert over is not base and over.kind == "overlay"
    # zablokowana ścieżka nie jest celem
    ws.doc.edit("lock", lambda: setattr(base, "locked", True))
    p = _point(tl, title.uid)
    base_row = next(r for r in tl.rows() if r.track.uid == base.uid)
    q = QPoint(p.x(), tl.row_y(base_row) + base_row.h // 2)
    _drag(tl, p, q, release=False)
    assert tl.drop_row == (base.uid, True)
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, q)
    assert edit.find_clip(seq, title.uid)[0].uid == over.uid
    ws.doc.edit("unlock", lambda: setattr(ws.doc.track(base.uid), "locked", False))   # podgląd odtwarza obiekty
    p = _point(tl, title.uid)
    _drag(tl, p, QPoint(p.x(), q.y()))
    assert edit.find_clip(seq, title.uid)[0].uid == base.uid       # napis na ścieżce „video”
    assert ws.doc.track(over.uid) is None                         # pusta nakładka zniknęła sama
    ws.doc.undo_stack.undo()
    assert edit.find_clip(seq, title.uid)[0].uid == over.uid


def test_audio_clip_drag_below_creates_audio_track(qapp, tmp_path, clip4):
    w, ws, aid, tl = _ready(tmp_path, clip4)
    seq = ws.seq
    tl.linked = False
    tl.clear_selection()                                    # po wstawieniu zaznaczone są wszystkie klipy pliku
    snd = next(c for t in seq.audio_stack() for c in t.clips)
    first = edit.find_clip(seq, snd.uid)[0]
    ws.insert_track(seq.audio_stack()[-1].uid, "below")     # pusta ścieżka na dole

    def below():
        last = tl.rows()[-1]
        return QPoint(_point(tl, snd.uid).x(), tl.row_y(last) + last.h + 12)
    bottom = seq.audio_stack()[-1]
    assert not bottom.clips
    _drag(tl, _point(tl, snd.uid), below())                 # pusta najniższa ścieżka – klip na nią, bez nowej
    assert edit.find_clip(seq, snd.uid)[0].uid == bottom.uid
    assert ws.doc.track(first.uid) is None                  # opróżniona ścieżka zniknęła
    other = Clip(new_uid(), snd.media, 10 * S, snd.src_in, snd.src_out, snd.stream)
    ws.doc.edit("x", lambda: ws.doc.track(bottom.uid).clips.append(other))
    up = ws.insert_track(bottom.uid, "above")               # ścieżka nad, na którą przeniesiemy klip
    row = next(r for r in tl.rows() if r.track.uid == up.uid)
    _drag(tl, _point(tl, snd.uid), QPoint(_point(tl, snd.uid).x(), tl.row_y(row) + row.h // 2))
    assert edit.find_clip(seq, snd.uid)[0].uid == up.uid
    n = len(seq.audio_stack())
    _drag(tl, _point(tl, snd.uid), below())                 # najniższa zajęta – nowa ścieżka dźwięku na dole
    assert edit.find_clip(seq, snd.uid)[0] is seq.audio_stack()[-1]
    assert len(seq.audio_stack()) == n                      # +1 nowa, −1 opróżniona
    assert all(c.start == 0 for t in seq.visual_stack() for c in t.clips if c.stream == "video")


def test_context_menus_offer_add_track(qapp, tmp_path, clip4):
    w, ws, aid, tl = _ready(tmp_path, clip4)
    seq = ws.seq
    v = seq.tracks_of("video")[0]

    def texts(m):
        return [a.text() for a in m.actions() if a.text()]
    head = texts(ws.build_context_menu(None, v.uid, None))
    assert "Dodaj ścieżkę obrazu powyżej" in head and "Dodaj ścieżkę obrazu poniżej" in head
    assert "Usuń puste ścieżki" in head
    a = seq.audio_stack()[0]
    assert "Dodaj ścieżkę dźwięku poniżej" in texts(ws.build_context_menu(None, a.uid, None))
    empty_spot = texts(ws.build_context_menu(None, v.uid, 20 * S))
    assert "Zamknij lukę" in empty_spot and "Dodaj ścieżkę obrazu powyżej" in empty_spot
    outside = texts(ws.build_context_menu(None, None, 3 * S))
    assert "Dodaj ścieżkę obrazu" in outside and "Dodaj ścieżkę dźwięku" in outside
    for track in (v, a):                                         # menu na klipie (2.1.0: AttributeError)
        cm = ws.build_context_menu(track.clips[0].uid, track.uid, None)
        assert cm.defaultAction() is ws.actions_by_id["properties"]
        assert cm.actions()[0] is ws.actions_by_id["properties"]
        assert not ws.actions_by_id["properties"].font().bold()   # wspólna akcja menu Klip bez zmian
    n = ws.doc.undo_stack.count()
    new = ws.insert_track(v.uid, "above")
    rows = [r.track.uid for r in tl.rows()]
    assert rows.index(new.uid) == rows.index(v.uid) - 1          # na ekranie tuż nad
    assert ws.doc.undo_stack.count() == n + 1
    ws.insert_track(v.uid, "above")                              # ręcznie – bez limitu pustych
    assert len(seq.visual_stack()) == 3
    assert ws.remove_empty_tracks() == 2


def test_library_drop_above_tracks_creates_track(qapp, tmp_path, clip4):
    from studio_hd.ui.video.timeline_view import NEW_VISUAL
    w, ws, aid, tl = _ready(tmp_path, clip4)
    seq = ws.seq
    pos = QPointF(400, _top_pad_y(tl))
    assert tl.media_target(pos) == NEW_VISUAL
    n_tracks, n_undo = len(seq.visual_stack()), ws.doc.undo_stack.count()
    ws._on_drop(("assets", [aid]), 6 * S, NEW_VISUAL)
    assert len(seq.visual_stack()) == n_tracks + 1
    top = seq.visual_stack()[-1]
    assert top.clips and top.clips[0].start == 6 * S
    assert ws.doc.undo_stack.count() == n_undo + 1
    ws.doc.undo_stack.undo()
    assert len(seq.visual_stack()) == n_tracks
    # pusta najwyższa ścieżka – upuszczenie trafia na nią, bez nowej
    empty = ws.insert_track(None, group="visual")
    assert tl.media_target(QPointF(400, _top_pad_y(tl))) == empty.uid
