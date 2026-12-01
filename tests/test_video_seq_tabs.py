"""Etap 25: zakładki sekwencji – kilka filmów w jednym projekcie (Nowości 2.3)."""
from __future__ import annotations

from fractions import Fraction

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from studio_hd.video import edit
from studio_hd.video.timeline import TICKS_PER_SECOND as S, Sequence
from tests.media_samples import make_video

V169 = ("Film B", 1920, 1080, Fraction(60))
V916 = ("Short A", 1080, 1920, Fraction(60))


@pytest.fixture(scope="module")
def clip6(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("tabs") / "gra.mp4", seconds=6, fps=30, size=(320, 180))


def _vw(tmp_path, clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip)
    ws.insert_asset(aid, at=0)
    return w, ws, aid


def _keys(widget, key, mods=Qt.KeyboardModifier.ControlModifier):
    widget.setFocus()
    QGuiApplication.processEvents()
    QTest.keyClick(widget, key, mods)
    QGuiApplication.processEvents()


# ---------------------------------------------------------------- model (bez okna)

def test_project_tabs_model_and_old_project(qapp, tmp_path):
    from studio_hd.core.project import Project
    from studio_hd.video import nesting
    a, b, c = Sequence.create("A"), Sequence.create("B"), Sequence.create("C", 1080, 1920)
    p = Project("x", sequences=[a, b, c], mode="video")
    # stary projekt (brak klucza): wszystkie niezagnieżdżone otwarte, aktywna pierwsza
    p.set_tabs_dict(None)
    assert p.open_sequences == [a.uid, b.uid, c.uid] and p.active_sequence == a.uid
    from studio_hd.video.timeline import Clip
    b.tracks[0].clips.append(Clip("n1", c.uid, 0, 0, S, "sequence"))   # C zagnieżdżona w B
    assert nesting.users(p.sequences, c.uid) == [b] and p.nested_sequence_uids() == {c.uid}
    p.set_tabs_dict({})
    assert p.open_sequences == [a.uid, b.uid]                       # zagnieżdżona – schowana
    # zapis i odczyt + czyszczenie uid, których nie ma
    p.set_tabs_dict({"open": [c.uid, "zzz", a.uid, a.uid], "active": "zzz",
                     "views": {a.uid: {"t": S, "pps": 80.0}, "zzz": {"t": 1}}})
    assert p.open_sequences == [c.uid, a.uid] and p.active_sequence == c.uid and list(p.seq_views) == [a.uid]
    path = p.save(str(tmp_path / "t.shd"))
    q = Project.load(path)
    assert q.open_sequences == [c.uid, a.uid] and q.active_sequence == c.uid
    assert q.seq_views[a.uid]["pps"] == 80.0
    # unikalne nazwy
    assert p.unique_sequence_name("A") == "A 2" and p.unique_sequence_name("D") == "D"


def test_duplicate_sequence_is_independent(qapp):
    from studio_hd.video.subseq import duplicate_sequence
    seq = Sequence.create("Film")
    inner = Sequence.create("Wnętrze")
    inner.add_track("overlay")
    seq.insert_sequence(inner, at=0)                                 # obraz + dźwięk połączone jednym ``link``
    edit.add_range(seq, S, 2 * S, "Boss")
    seq.markers[0]["short"] = "abc"
    seq.in_point, seq.out_point = S, 3 * S
    seq.origin = {"seq": "q", "seq_name": "Film"}
    dup = duplicate_sequence(seq, "Kopia")
    assert dup.uid != seq.uid and dup.name == "Kopia"
    old_uids = {c.uid for t in seq.tracks for c in t.clips} | {t.uid for t in seq.tracks}
    new_uids = {c.uid for t in dup.tracks for c in t.clips} | {t.uid for t in dup.tracks}
    assert not old_uids & new_uids
    assert len([c for t in dup.tracks for c in t.clips]) == len([c for t in seq.tracks for c in t.clips])
    links_old = {c.link for t in seq.tracks for c in t.clips if c.link}
    links_new = {c.link for t in dup.tracks for c in t.clips if c.link}
    assert not links_old & links_new and len(links_new) == len(links_old)
    assert dup.markers[0]["uid"] != seq.markers[0]["uid"] and "short" not in dup.markers[0]
    assert seq.markers[0]["short"] == "abc"
    assert (dup.in_point, dup.out_point) == (S, 3 * S) and dup.origin == seq.origin
    for t in dup.tracks:                                             # zmiana kopii nie rusza oryginału
        for c in t.clips:
            c.start += S
    assert all(c.start == 0 for t in seq.tracks for c in t.clips)


# ---------------------------------------------------------------- interfejs

def test_tabs_open_close_move_and_list(qapp, tmp_path, clip6):
    from tests.test_ui import _all_buttons_without_tip
    w, ws, _aid = _vw(tmp_path, clip6)
    p = w.project
    a = ws.seq
    tabs = ws.seq_tabs
    assert ws.open_tabs() == [a.uid] and tabs.uids() == [a.uid]
    assert tabs.parent() is not ws.toolbar and not hasattr(ws, "seq_combo")
    b = ws.new_sequence(values=V169)
    assert ws.seq is b and ws.open_tabs() == [a.uid, b.uid] and tabs.bar.currentIndex() == 1
    c = ws.new_sequence(values=V916)
    assert ws.open_tabs() == [a.uid, b.uid, c.uid] and p.active_sequence == c.uid
    assert tabs.seq_at(2).uid == c.uid and tabs.bar.tabText(2) == "Short A"
    # klik zakładki przełącza
    tabs.bar.setCurrentIndex(0)
    assert ws.seq is a and p.active_sequence == a.uid
    # przesunięcie zmienia kolejność zakładek, nie project.sequences
    order = [q.uid for q in p.sequences]
    tabs.bar.moveTab(2, 0)
    assert ws.open_tabs() == [c.uid, a.uid, b.uid] and [q.uid for q in p.sequences] == order
    # zamknięcie (×): sekwencja zostaje w projekcie i w liście ▾
    btn = tabs.bar.tabButton(0, tabs.bar.ButtonPosition.RightSide)
    btn.click()
    assert ws.open_tabs() == [a.uid, b.uid] and c in p.sequences
    m = tabs.fill_list_menu(tabs.list_menu)
    acts = {a_.property("seq_uid"): a_ for a_ in m.actions() if a_.property("seq_uid")}
    assert set(acts) == {a.uid, b.uid, c.uid} and not acts[c.uid].isChecked() and acts[a.uid].isChecked()
    sections = [a_.text() for a_ in m.actions() if a_.isSeparator() and a_.text()]
    assert sections == ["Filmy", "Shortsy"]
    acts[c.uid].trigger()                                            # ▾ otwiera zamkniętą i przechodzi
    assert ws.seq is c and ws.open_tabs() == [a.uid, b.uid, c.uid]
    # zamknięcie bieżącej → sąsiednia; ostatniej nie da się zamknąć
    ws.set_current(b.uid)
    assert ws.close_tab(b.uid) and ws.seq is c                      # prawa sąsiadka
    assert ws.close_tab(c.uid) and ws.seq is a
    assert not ws.close_tab(a.uid) and ws.open_tabs() == [a.uid]
    assert not ws.actions_by_id["close_seq"].isEnabled()
    # „Otwórz wszystkie Shortsy”, „Zamknij inne”
    assert ws.open_all_shorts() == 1 and ws.open_tabs() == [a.uid, c.uid]
    ws.close_other_tabs(a.uid)
    assert ws.open_tabs() == [a.uid] and ws.seq is a
    # środkowy przycisk myszy zamyka
    ws.set_current(b.uid)
    r = tabs.bar.tabRect(1)
    QTest.mouseClick(tabs.bar, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier, r.center())
    assert ws.open_tabs() == [a.uid] and ws.seq is a
    assert not _all_buttons_without_tip(ws)
    ws.close()


def test_view_state_per_tab(qapp, tmp_path, clip6):
    w, ws, _aid = _vw(tmp_path, clip6)
    a = ws.seq
    tl = ws.timeline
    clip = a.tracks[0].clips[0]
    ws.seek(2 * S)
    tl.set_pps(tl.pps * 3)
    tl.set_scroll_x(50)
    tl.select([clip.uid])
    state = (ws._t(), tl.pps, tl.scroll_x, set(tl.selection))
    b = ws.new_sequence(values=V169)
    assert ws._t() == 0 and not tl.selection and tl.scroll_x == 0      # nowa zakładka – dopasowanie
    fit_pps = tl.pps
    ws.set_current(a.uid)
    assert (ws._t(), tl.pps, tl.scroll_x, set(tl.selection)) == state
    assert tl.playhead == 2 * S and ws.player.position == 2 * S
    ws.seek(3 * S)
    ws.set_current(a.uid)                                            # ponowny wybór bieżącej – widok bez zmian
    ws.set_current(0)
    assert ws._t() == 3 * S and set(tl.selection) == state[3]
    ws.seek(2 * S)
    # B pamięta swój widok
    ws.set_current(b.uid)
    assert tl.pps == fit_pps and ws._t() == 0
    # usunięty klip znika z zapamiętanego zaznaczenia
    ws.set_current(a.uid)
    ws.set_current(b.uid)
    a.tracks[0].clips = [c for c in a.tracks[0].clips if c.uid != clip.uid]
    ws.set_current(a.uid)
    assert clip.uid not in tl.selection
    ws.close()


def test_tabs_saved_and_restored_with_project(qapp, tmp_path, clip6):
    from studio_hd.core.project import Project
    w, ws, _aid = _vw(tmp_path, clip6)
    a = ws.seq
    ws.seek(3 * S)
    b = ws.new_sequence(values=V916)
    c = ws.new_sequence(values=V169)
    ws.close_tab(b.uid)
    ws.set_current(a.uid)
    ws.timeline.set_pps(ws.timeline.pps * 2)
    pps = ws.timeline.pps
    path = str(tmp_path / "zak.shd")
    w.project.save(path)
    assert not w.project.is_dirty()
    p = Project.load(path)
    assert p.open_sequences == [a.uid, c.uid] and p.active_sequence == a.uid
    assert p.seq_views[a.uid]["t"] == 3 * S
    w.set_project(p)
    ws = w.video
    assert ws.seq.uid == a.uid and ws.open_tabs() == [a.uid, c.uid]
    assert ws._t() == 3 * S and ws.timeline.pps == pytest.approx(pps)
    assert [ws.seq_tabs.seq_at(i).uid for i in range(2)] == [a.uid, c.uid]
    # samo przełączanie zakładek nie brudzi projektu
    ws.set_current(c.uid)
    ws.set_current(a.uid)
    assert not w.project.is_dirty()
    ws.close()


def test_tab_shortcuts(qapp, tmp_path, clip6):
    w, ws, _aid = _vw(tmp_path, clip6)
    w.activateWindow()
    QTest.qWaitForWindowActive(w, 2000)
    a = ws.seq
    b = ws.new_sequence(values=V169)
    c = ws.new_sequence(values=V916)
    ws.set_current(a.uid)
    tl = ws.timeline
    _keys(tl, Qt.Key.Key_Tab)
    assert ws.seq is b
    _keys(tl, Qt.Key.Key_Tab)
    _keys(tl, Qt.Key.Key_Tab)
    assert ws.seq is a                                               # w kółko
    _keys(tl, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert ws.seq is c
    _keys(tl, Qt.Key.Key_W)
    assert ws.open_tabs() == [a.uid, b.uid] and ws.seq is b
    assert c in w.project.sequences
    # Ctrl+Tab z fokusem w bibliotece (przycisk zakładki biblioteki) też przełącza sekwencję
    _keys(next(iter(ws.library.tab_buttons.values())), Qt.Key.Key_Tab)
    assert ws.seq is a
    ws.close()


def test_rename_dirty_dot_and_undo(qapp, tmp_path, clip6):
    w, ws, _aid = _vw(tmp_path, clip6)
    a = ws.seq
    path = str(tmp_path / "n.shd")
    w.project.save(path)
    tabs = ws.seq_tabs
    assert tabs.tab_text(a.uid) == a.name
    old = a.name
    assert ws.rename_sequence(a.uid, "Odcinek 1")
    assert a.name == "Odcinek 1" and tabs.tab_text(a.uid) == "Odcinek 1 •"
    m = tabs.fill_list_menu(tabs.list_menu)
    assert any(x.text() == "Odcinek 1" for x in m.actions())
    ws.doc.undo_stack.undo()
    assert a.name == old and tabs.tab_text(a.uid) == old              # czysto po cofnięciu – bez „•”
    ws.doc.undo_stack.redo()
    assert tabs.tab_text(a.uid) == "Odcinek 1 •"
    assert w.save()
    assert tabs.tab_text(a.uid) == "Odcinek 1"
    # dwuklik → okno nazwy
    from PySide6.QtWidgets import QInputDialog
    asked = []
    orig = QInputDialog.getText
    QInputDialog.getText = staticmethod(lambda *a_, **k: (asked.append(k.get("text")), ("Nowa", True))[1])
    try:
        tabs.bar.double_clicked.emit(0)
    finally:
        QInputDialog.getText = orig
    assert asked == ["Odcinek 1"] and a.name == "Nowa"
    ws.close()


def test_duplicate_and_delete_tabs(qapp, tmp_path, clip6, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    w, ws, _aid = _vw(tmp_path, clip6)
    a = ws.seq
    b = ws.new_sequence(values=V169)
    ws.set_current(a.uid)
    edit.add_range(a, S, 2 * S, "Boss")
    a.markers[0]["short"] = "x"
    dup = ws.duplicate_sequence()
    assert dup is not None and ws.seq is dup and dup.name == f"{a.name} (kopia)"
    assert ws.open_tabs() == [a.uid, dup.uid, b.uid]                   # za oryginałem
    assert w.project.sequences.index(dup) == w.project.sequences.index(a) + 1
    assert "short" not in dup.markers[0] and a.markers[0]["short"] == "x"
    n_a = sum(len(t.clips) for t in a.tracks)
    ws.select_all()
    ws.delete_clips(False)                                           # zmiana w kopii
    assert sum(len(t.clips) for t in a.tracks) == n_a
    ws.set_current(a.uid)
    assert ws.doc.undo_stack.undoText() != "Usuń klip"               # cofanie oryginału nie dotyka kopii
    dup2 = ws.duplicate_sequence(a.uid)
    assert dup2.name == f"{a.name} (kopia) 2"
    # menu zakładki
    m = ws.tab_menu(dup.uid)
    texts = [x.text() for x in m.actions() if x.text()]
    assert texts[:4] == ["Zmień nazwę…", "Ustawienia sekwencji…", "Duplikuj sekwencję", "Eksportuj…"]
    # usunięcie otwartej bieżącej → sąsiednia aktywna
    ws.set_current(dup.uid)
    o = ws.open_tabs()
    nxt = o[o.index(dup.uid) + 1]
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a_, **k: QMessageBox.StandardButton.Yes))
    assert ws.delete_sequence(dup.uid)
    assert dup not in w.project.sequences and ws.seq.uid == nxt and dup.uid not in ws.open_tabs()
    assert dup.uid not in w.project.seq_views
    # usunięcie niebieżącej
    cur = ws.seq
    assert cur is b and ws.open_tabs() == [a.uid, dup2.uid, b.uid]
    assert ws.delete_sequence(dup2.uid, ask=False) and ws.seq is cur and ws.open_tabs() == [a.uid, b.uid]
    ws.close()


def test_nested_without_tab_and_shorts_tabs(qapp, tmp_path, clip6):
    w, ws, _aid = _vw(tmp_path, clip6)
    a = ws.seq
    ws.select_all()
    ws.nest_selection()
    sub = next(q for q in w.project.sequences if q is not a)
    assert ws.open_tabs() == [a.uid] and ws.seq is a
    m = ws.seq_tabs.fill_list_menu(ws.seq_tabs.list_menu)
    sections = [x.text() for x in m.actions() if x.isSeparator() and x.text()]
    assert "Zagnieżdżone" in sections
    ws.timeline.nested_activated.emit(sub.uid)                       # dwuklik na klipie sekwencji
    assert ws.seq is sub and ws.open_tabs() == [a.uid, sub.uid]
    assert not ws.delete_sequence(sub.uid, ask=False)                # użyta – blokada jak dotąd
    ws.go_parent()
    w.undo()                                                          # cofnięcie zagnieżdżenia
    assert ws.seq is a
    # Shortsy z highlightów: jeden → zakładka; trzy naraz → trzy zakładki, aktywny pierwszy
    marks = [ws.add_highlight(int(k * S), int((k + 1) * S), f"H{k}") for k in (0.5, 2, 3.5)]
    one = ws.create_shorts([marks[0]["uid"]], "titles", blur_bg=False)
    assert ws.seq is one[0] and one[0].uid in ws.open_tabs()
    ws.set_current(a.uid)
    three = ws.create_shorts([m["uid"] for m in marks], "titles", blur_bg=False)
    assert len(three) == 3 and ws.seq is three[0]
    assert ws.open_tabs()[-3:] == [q.uid for q in three]
    ws.close()


def test_tabs_widget_tooltip_and_theme(qapp, tmp_path, clip6):
    from studio_hd.ui import theme
    from studio_hd.ui.video.seq_tabs import seq_tip
    w, ws, _aid = _vw(tmp_path, clip6)
    tip = seq_tip(ws.seq)
    assert tip.startswith(ws.seq.name + " · ") and f"{ws.seq.width}×{ws.seq.height}" in tip and "kl/s" in tip
    css = theme.qss("#2f80ed", "light")
    assert "QTabBar#SeqTabs::tab" in css and "QWidget#SeqTabsRow" in css
    assert theme.qss("#2f80ed", "dark").index("QTabBar#SeqTabs") > theme.qss("#2f80ed", "dark").index("RateBtn")
    from types import SimpleNamespace
    got = []
    ws.tab_menu = lambda u: SimpleNamespace(exec=lambda pos: got.append((u, pos)))   # bez modalnego exec
    ws.seq_tabs._on_menu(ws.seq_tabs.bar.tabRect(0).center())
    assert got and got[0][0] == ws.seq.uid and isinstance(got[0][1], QPoint)
    ws.close()
