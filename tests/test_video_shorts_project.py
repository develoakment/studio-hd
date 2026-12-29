"""Nowości 2.3, etap 27: Shortsy w jednym projekcie – przepis Shorta (doklejanie highlightu, odtworzenie od nowa),
nawigacja highlight ↔ Short, status ✓ i eksport wielu sekwencji z pamięcią eksportu."""
from __future__ import annotations

from fractions import Fraction

import pytest

from studio_hd.video import edit
from studio_hd.video import export as E
from studio_hd.video import subseq as SS
from studio_hd.video.layouts import TITLES_TRACK
from studio_hd.video.media import probe
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks
from studio_hd.video.transform import is_element
from tests.media_samples import make_video

S = s_to_ticks(1)


@pytest.fixture(scope="module")
def clip6(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("shorts27") / "gra.mp4", seconds=6, fps=30, size=(320, 180))


@pytest.fixture(autouse=True)
def _x264_only(monkeypatch):
    monkeypatch.setattr(E, "_available", ["libx264"])


def _seq(clip, w=320, h=180):
    ref = MediaRef("m1", str(clip), "s", probe(clip))
    seq = Sequence.create("Odcinek", fps=30, width=w, height=h)
    seq.insert_media(ref)
    pool = MediaPool([ref])
    seqs = [seq]
    pool.sequence_source = lambda: seqs
    return seq, pool


def _style():
    from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
    return next(iter(BUILTIN_TEXT_STYLES.items()))


def _titles(seq):
    return [c for t in seq.tracks if t.name == TITLES_TRACK for c in t.clips if is_element(c)]


# ---------------------------------------------------------------- model: przepis

def test_recipe_saved_in_single_joined_and_vertical(qapp, tmp_path, clip6):
    seq, pool = _seq(clip6)
    m1 = edit.add_range(seq, 0, 1 * S, "Boss")
    m2 = edit.add_range(seq, 2 * S, 4 * S, "Ucieczka")
    name, style = _style()
    sh = SS.short_from_marker(seq, pool, m1, "titles", title_style=style, blur_bg=True, bottom_text="Sub!")
    r = SS.recipe_of(sh)
    assert r == {"template": "titles", "facecam_share": pytest.approx(0.40), "bottom_text": "Sub!",
                 "title_style": name, "blur_bg": True, "top_text": None}
    assert SS.origin_markers(sh) == [m1["uid"]] and not sh.done
    joined = SS.short_from_markers(seq, pool, [m2, m1], "facecam", facecam_share=0.35, title_style=name)
    assert SS.recipe_of(joined)["template"] == "facecam" and SS.recipe_of(joined)["title_style"] == name
    assert SS.origin_markers(joined) == [m1["uid"], m2["uid"]]
    from studio_hd.video.layouts import vertical_sequence
    vert = vertical_sequence(seq, pool, "titles", "Cały", top_text="TOP")
    vert.origin = SS.vertical_origin(seq, "titles", "TOP", title_style=name)
    assert SS.recipe_of(vert)["top_text"] == "TOP" and vert.origin["whole"]
    old = SS.short_from_marker(seq, pool, m2, "titles")
    old.origin.pop("recipe")                                        # Short z 2.2 – bez przepisu
    assert SS.recipe_of(old) is None
    # zapis / odczyt projektu: przepis i status ✓
    from studio_hd.core.project import Project
    sh.done = True
    p = Project("P", media=pool, sequences=[seq, sh, joined, vert], mode="video")
    path = p.save(str(tmp_path / "p.shd"))
    q = Project.load(path)
    by = {s.uid: s for s in q.sequences}
    assert SS.recipe_of(by[sh.uid]) == r and by[sh.uid].done and not by[joined.uid].done
    assert by[vert.uid].origin == vert.origin
    assert Sequence.from_dict(sh.to_dict()).done                    # w migawce cofania


def test_rebuild_after_edge_move_and_missing(qapp, clip6):
    seq, pool = _seq(clip6)
    m1 = edit.add_range(seq, 0, 1 * S, "A")
    m2 = edit.add_range(seq, 2 * S, 3 * S, "B")
    sh = SS.short_from_marker(seq, pool, m1, "titles", blur_bg=True)
    sh.name, sh.done = "Mój Short", True
    uid = sh.uid
    assert sh.duration == 1 * S
    edit.set_marker_edge(seq, m1["uid"], "end", 2 * S)              # poprawka w filmie
    assert SS.rebuild_short(sh, seq, pool) == (1, 0)
    assert sh.duration == 2 * S and (sh.uid, sh.name, sh.done) == (uid, "Mój Short", True)
    assert [t.name for t in sh.tracks if t.clips][:2] == ["Tło", "Gra"]          # ten sam szablon
    assert all(c.end == 2 * S for c in _titles(sh))
    # łączony: jeden highlight usunięty – pominięty; oba – błąd
    j = SS.short_from_markers(seq, pool, [m1, m2], "titles")
    edit.remove_marker(seq, m2["uid"])
    assert SS.rebuild_short(j, seq, pool) == (1, 1) and j.duration == 2 * S
    edit.remove_marker(seq, m1["uid"])
    before = j.to_dict()
    with pytest.raises(ValueError):
        SS.rebuild_short(j, seq, pool)
    assert j.to_dict() == before


def test_append_highlight_same_template(qapp, clip6):
    seq, pool = _seq(clip6)
    m1 = edit.add_range(seq, 0, 1 * S, "A")
    m2 = edit.add_range(seq, 3 * S, 5 * S, "B")
    sh = SS.short_from_marker(seq, pool, m1, "titles", blur_bg=True, bottom_text="Sub")
    n_tracks = len(sh.tracks)
    top = [c.props["element"] for c in _titles(sh)]
    assert SS.append_highlight(sh, seq, pool, m2) == 2 * S
    assert sh.duration == 3 * S and len(sh.tracks) == n_tracks                   # te same ścieżki
    bg = next(t for t in sh.tracks if t.name == "Tło")
    game = next(t for t in sh.tracks if t.name == "Gra")
    assert len(bg.clips) == 2 and [c.start for c in game.sorted_clips()] == [0, 1 * S]
    assert [c.props["element"] for c in _titles(sh)] == top and all(c.end == 3 * S for c in _titles(sh))
    assert SS.origin_markers(sh) == [m1["uid"], m2["uid"]] and sh.origin["appended"] == [m2["uid"]]
    assert (sh.origin["start"], sh.origin["end"]) == (0, 5 * S)
    # odtworzenie zachowuje kolejność: pierwotny, potem doklejony (nie kolejność na osi)
    edit.set_marker_edge(seq, m2["uid"], "end", 6 * S)
    SS.rebuild_short(sh, seq, pool)
    assert sh.duration == 4 * S and [c.start for c in next(t for t in sh.tracks if t.name == "Gra").sorted_clips()] \
        == [0, 1 * S]
    assert sh.origin["appended"] == [m2["uid"]]


# ---------------------------------------------------------------- interfejs

def _window(tmp_path, clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip)
    film = ws.seq
    ws.insert_asset(aid, at=0)
    m1 = ws.add_highlight(0, 1 * S, "Boss")
    m2 = ws.add_highlight(2 * S, 4 * S, "Ucieczka")
    return w, ws, film, m1, m2


def _panel_item(panel, uid):
    for i in range(panel.tree.topLevelItemCount()):
        it = panel.tree.topLevelItem(i)
        if panel._uid(it) == uid:
            return it
    return None


def _texts(menu):
    out = []
    for a in menu.actions():
        out.append(a.text())
        if a.menu() is not None:
            out.extend(_texts(a.menu()))
    return out


def _action(menu, text):
    for a in menu.actions():
        if a.text() == text:
            return a
        if a.menu() is not None:
            b = _action(a.menu(), text)
            if b is not None:
                return b
    return None


def test_navigation_rebuild_append_and_menus(qapp, tmp_path, clip6):
    from studio_hd.ui.video.markers_panel import C_SHORT
    w, ws, film, m1, m2 = _window(tmp_path, clip6)
    [short] = ws.create_shorts([m1["uid"]], "titles", blur_bg=False)
    assert ws.seq is short and SS.recipe_of(short) is not None
    # dwuklik w kolumnie Short → zakładka Shorta
    ws.set_current(film.uid)
    panel = ws.markers
    panel._double(_panel_item(panel, m1["uid"]), C_SHORT)
    assert ws.seq is short
    # „Pokaż highlight w źródle” – źródło aktywne, znacznik zaznaczony, głowica na początku
    ws.seek(int(0.5 * S))
    m = ws.tab_menu(short.uid)
    assert {"Pokaż highlight w źródle", "Utwórz ponownie z highlightów…", "Oznacz jako opublikowany"} <= set(_texts(m))
    ws.set_current(film.uid)
    ws.seek(5 * S)
    assert ws.show_short_source(short.uid)
    assert ws.seq is film and panel.selected_uids() == [m1["uid"]] and ws.timeline.selected_markers() == [m1["uid"]]
    assert ws._t() == 0
    # menu highlightu: Otwórz / Dodaj do / Utwórz ponownie
    t = _texts(panel.build_menu(m2["uid"]))
    assert "Dodaj do Shorta" in t and short.name in t and "Utwórz ponownie Shorta…" not in t
    assert f"Otwórz Shorta „{short.name}”" in _texts(panel.build_menu(m1["uid"]))
    # dołóż highlight do Shorta (zostajemy w filmie) – dwa kroki cofania
    add = _action(panel.build_menu(m2["uid"]), "Dodaj do Shorta").menu()
    _action(add, short.name).trigger()
    assert ws.seq is film and short.duration == 3 * S and edit.find_marker(film, m2["uid"])["short"] == short.uid
    ws.docs[short.uid].undo_stack.undo()
    assert short.duration == 1 * S
    ws.docs[short.uid].undo_stack.redo()
    assert short.uid not in [s.uid for s in ws.short_targets(m2["uid"])]           # już go ma
    # przesunięta krawędź w filmie → „Utwórz ponownie” (jeden krok cofania w Shorcie)
    ws.doc.edit("Krawędź", lambda: edit.set_marker_edge(film, m1["uid"], "end", int(1.5 * S)))
    stack = ws.docs[short.uid].undo_stack
    n0 = stack.count()
    assert ws.rebuild_short(short.uid, ask=False)
    assert short.duration == int(3.5 * S) and stack.count() == n0 + 1
    stack.undo()
    assert short.duration == 3 * S
    stack.redo()
    # Short bez przepisu: polecenie wyszarzone
    [old] = ws.create_shorts([m2["uid"]], "titles")
    old.origin.pop("recipe")
    a = _action(ws.tab_menu(old.uid), "Utwórz ponownie z highlightów…")
    assert a is not None and not a.isEnabled() and a.toolTip()
    assert not ws.rebuild_short(old.uid, ask=False)
    ws.close()


def test_done_status_tabs_panel_and_delete(qapp, tmp_path, clip6):
    from studio_hd.ui.video.markers_panel import C_SHORT
    from studio_hd.ui.video.seq_tabs import DONE
    w, ws, film, m1, m2 = _window(tmp_path, clip6)
    [short] = ws.create_joined_short([m1["uid"], m2["uid"]], "titles")
    ws.set_current(film.uid)
    panel = ws.markers
    # z zakładki: ✓ Shorta + „gotowe” highlightów
    a = _action(ws.tab_menu(short.uid), "Oznacz jako opublikowany")
    assert a.isCheckable() and not a.isChecked()
    a.trigger()
    assert short.done and all(edit.find_marker(film, u["uid"]).get("done") for u in (m1, m2))
    assert DONE in ws.seq_tabs.tab_text(short.uid)
    assert _panel_item(panel, m1["uid"]).text(C_SHORT).startswith("✓")
    assert _action(ws.tab_menu(short.uid), "Oznacz jako opublikowany").isChecked()
    ws.docs[short.uid].undo_stack.undo()                              # cofanie w Shorcie
    assert not short.done and "✓" not in ws.seq_tabs.tab_text(short.uid)
    # z panelu: „Gotowe (opublikowane)” – spójnie z Shortem
    panel.select([m1["uid"]])
    _action(panel.build_menu(m1["uid"]), "Gotowe (opublikowane)").trigger()
    assert short.done and edit.find_marker(film, m1["uid"]).get("done")
    ws.set_markers_done([m1["uid"]], False)
    assert not short.done
    # ▾: grupa „Shortsy z „<film>””
    m = ws.seq_tabs.fill_list_menu(ws.seq_tabs.list_menu)
    assert f"Shortsy z „{film.name}”" in [x.text() for x in m.actions() if x.isSeparator()]
    # usunięcie Shorta czyści powiązanie w źródle; Ctrl+Z w źródle je przywraca (sekwencja nie wraca)
    assert ws.delete_sequence(short.uid, ask=False)
    assert ws._find_seq(short.uid) is None and not any(mk.get("short") for mk in film.markers)
    ws.docs[film.uid].undo_stack.undo()
    assert all(edit.find_marker(film, u["uid"]).get("short") == short.uid for u in (m1, m2))
    assert ws._find_seq(short.uid) is None
    ws.close()


def test_batch_export_mixed_sizes_and_changed(qapp, tmp_path, clip6):
    from PySide6.QtCore import Qt
    from studio_hd.ui.video.seq_tabs import CHANGED
    from tests.test_ui import _all_buttons_without_tip
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip6)
    film = ws.new_sequence(values=("Film", 320, 180, Fraction(30)))
    ws.insert_asset(aid, at=0)
    pion = ws.new_sequence(values=("Pion", 180, 320, Fraction(30)))
    ws.insert_asset(aid, at=0)
    dlg = ws.batch_export(run=False)                                  # „Wszystkie”: grupy, Shortsy zaznaczone
    assert not _all_buttons_without_tip(dlg)
    assert [s.uid for s in dlg.chosen()] == [pion.uid] and dlg.opts.mixed
    assert not dlg.b_changed.isEnabled()
    dlg.scope.setCurrentIndex(dlg.scope.findData("films"))
    assert [it.text(0) for it in dlg.items()] == ["Film"]                   # pusta „Sekwencja 1” – pominięta
    dlg.scope.setCurrentIndex(dlg.scope.findData("all"))
    dlg.set_checked({film.uid, pion.uid})
    dlg.folder.setText(str(tmp_path / "out"))
    assert len(dlg.jobs()) == 2
    dlg.start()
    assert dlg.wait(180) and [i.status for i in dlg.result.items] == ["ok", "ok"]
    sizes = {}
    for it in dlg.result.items:
        info = probe(it.result.path)
        sizes[it.job.seq.uid] = (info.width, info.height)
    assert sizes == {film.uid: (320, 180), pion.uid: (180, 320)}      # każdy w swojej rozdzielczości
    assert set(w.project.exports) == {film.uid, pion.uid}
    assert dlg.item_of(pion.uid).text(3) != "–" and w.project.is_dirty()
    assert not ws.changed_since_export(pion) and CHANGED not in ws.seq_tabs.tab_text(pion.uid)
    dlg.deleteLater()
    # zmiana Shorta → ↻ na zakładce i „Zaznacz zmienione od eksportu” zaznacza tylko jego
    ws.set_current(pion.uid)
    ws.seek(S)
    ws.split_clips()
    assert ws.changed_since_export(pion) and not ws.changed_since_export(film)
    assert ws.seq_tabs.tab_text(pion.uid).startswith("Pion" + CHANGED)
    from studio_hd.ui.video.seq_tabs import seq_tip
    assert "Zmieniona od eksportu" in seq_tip(pion, ws.export_state(pion))
    ws.rename_sequence(film.uid, "Film 2")                            # nazwa nie zmienia treści
    assert not ws.changed_since_export(film)
    dlg = ws.batch_export(run=False)
    assert dlg.check_changed() == 1 and [s.uid for s in dlg.chosen()] == [pion.uid]
    it = dlg.item_of(pion.uid)
    assert it.foreground(3).color().name() == "#ffb020"
    dlg.tree.setCurrentItem(it)
    assert dlg.b_folder.isEnabled() and dlg._reveal_path() == w.project.exports[pion.uid]["path"]
    dlg.deleteLater()
    ws.doc.undo_stack.undo()                                          # cofnięcie podziału = jak w eksporcie
    assert not ws.changed_since_export(pion)
    # zapis / odczyt – pamięć eksportu zostaje
    from studio_hd.core.project import Project
    path = w.project.save(str(tmp_path / "e.shd"))
    q = Project.load(path)
    assert q.exports[pion.uid]["path"] == w.project.exports[pion.uid]["path"]
    assert not q.changed_since_export(next(s for s in q.sequences if s.uid == pion.uid))
    ws.close()


def test_batch_export_overall_bar_follows_frames(qapp, tmp_path, clip6):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip6)
    film = ws.new_sequence(values=("Film", 320, 180, Fraction(30)))
    ws.insert_asset(aid, at=0)
    pion = ws.new_sequence(values=("Pion", 180, 320, Fraction(30)))
    ws.insert_asset(aid, at=0)
    ws.seek(S)
    ws.split_clips()
    pion.tracks_of("video")[0].clips[1:] = []                         # Short 1 s, film 6 s
    for t in pion.tracks_of("audio"):
        t.clips[1:] = []
    assert (film.duration, pion.duration) == (6 * S, S)
    dlg = ws.batch_export(run=False)
    dlg.set_checked({film.uid, pion.uid})
    dlg.folder.setText(str(tmp_path / "out"))
    order = [j.seq.uid for j in dlg.jobs()]
    assert order == [film.uid, pion.uid]
    seen = []
    dlg.runner.progress.connect(lambda i, *_a: seen.append((i, dlg.bar_all.value())))
    dlg.runner.started.connect(lambda i, *_a: seen.append((i, dlg.bar_all.value())))
    dlg.start()
    assert dlg.wait(180) and [i.status for i in dlg.result.items] == ["ok", "ok"]
    assert (1, 857) in seen and dlg.bar_all.value() == 1000           # Short zaczyna się na 6/7 paska, nie na 1/2
    assert [v for _i, v in seen] == sorted(v for _i, v in seen)
    # przygotowanie dźwięku: pasek pliku idzie, całość czeka na początku tego pliku
    dlg._on_stage(1, 2, "Pomiar głośności…", 0.4)
    assert (dlg.bar.value(), dlg.bar_all.value()) == (400, 857)
    dlg._on_progress(0, 2, 90, 180, 60.0, 1.5)
    assert "50 %" in dlg.status.text() and "1:00" in dlg.status.text() and "całości" in dlg.status.text()
    dlg._on_progress(1, 2, 15, 30, 10.0, 1.5)                         # ostatni plik – jeden czas wystarczy
    assert "0:10" in dlg.status.text() and "całości" not in dlg.status.text()
    dlg.deleteLater()
    ws.close()


def test_export_button_menu_all_and_picked(qapp, tmp_path, clip6):
    """▾ przy „Eksportuj wideo”: bieżąca / wszystkie w kolejce / zaznaczone polami wyboru."""
    from PySide6.QtWidgets import QToolButton
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip6)
    btn = w.top_bar.widgetForAction(w.video_export_btn_action)
    assert btn.popupMode() == QToolButton.ToolButtonPopupMode.MenuButtonPopup
    A = ws.actions_by_id
    assert btn.defaultAction() is A["export"]
    assert [a for a in w.video_export_menu.actions() if not a.isSeparator()] == \
        [A["export"], A["export_all"], A["export_pick"], A["batch_shorts"]]
    film = ws.new_sequence(values=("Film", 320, 180, Fraction(30)))
    ws.insert_asset(aid, at=0)
    pion = ws.new_sequence(values=("Pion", 180, 320, Fraction(30)))
    ws.insert_asset(aid, at=0)
    dlg = ws.export_all_sequences(run=False)                          # wszystkie niepuste zaznaczone
    assert {s.uid for s in dlg.chosen()} == {film.uid, pion.uid} and len(dlg.jobs()) == 2
    dlg.deleteLater()
    ws.set_current(film.uid)
    dlg = ws.export_picked_sequences(run=False)                       # na starcie tylko bieżąca
    assert [s.uid for s in dlg.chosen()] == [film.uid] and dlg.scope.currentData() == "all"
    dlg.set_checked({film.uid, pion.uid})
    assert len(dlg.jobs()) == 2
    dlg.deleteLater()
    ws.close()


def test_single_export_records_whole_sequence_only(qapp, tmp_path, clip6):
    from studio_hd.ui.video.export_dialog import VideoExportDialog
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip6)
    ws.new_sequence(values=("Mały", 160, 90, Fraction(30)))
    ws.insert_asset(aid, at=0)
    seq = ws.seq
    dlg = VideoExportDialog(seq, w.project.media, "P", ws.settings, ws)
    dlg.project = w.project
    dlg.path.setText(str(tmp_path / "a.mp4"))
    dlg.start()
    assert dlg.wait(120) and dlg.result_info is not None
    assert w.project.exports[seq.uid]["path"] == dlg.result_info.path
    w.project.exports.clear()
    ws.seek(S)
    ws.set_range_point(0)
    ws.seek(2 * S)
    ws.set_range_point(1)
    dlg = VideoExportDialog(seq, w.project.media, "P", ws.settings, ws)
    dlg.project = w.project
    assert dlg.range.currentData() == "io"
    dlg.path.setText(str(tmp_path / "b.mp4"))
    dlg.start()
    assert dlg.wait(120) and dlg.result_info is not None
    assert seq.uid not in w.project.exports                          # sam zakres – nie liczy się jako eksport
    ws.close()
