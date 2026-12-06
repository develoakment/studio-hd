"""Etap 15: układ okna Trybu Wideo jak w Filmorze – biblioteka z zakładkami (lewa góra), podgląd (prawa góra),
oś czasu na całą szerokość, Właściwości klipu w miejscu biblioteki po dwukliku."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtWidgets import QApplication

from studio_hd.canvas.view import ASSET_MIME, ITEM_MIME
from studio_hd.ui.video.library_panel import COLLAPSE_W, TABS, USED_ROLE
from studio_hd.video.timeline import Sequence, s_to_ticks
from tests.media_samples import make_video, make_wav
from tests.test_video_fx import _drop
from tests.test_video_ui import _wait

S = s_to_ticks(1)


@pytest.fixture(scope="module")
def clip2(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("lib") / "gra.mp4", seconds=2, fps=30)


def _ws(tmp_path, clip=None, size=(1600, 900)):
    from tests.test_ui import _window
    w = _window(tmp_path)
    w.resize(*size)
    w.show()
    w.set_mode("video")
    ws = w.video
    ws.ask_match = False
    aid = w.lib.import_file(str(clip)).aid if clip is not None else None
    QApplication.processEvents()
    return w, ws, aid


def _all_clips(seq):
    return [c for t in seq.tracks for c in t.clips]


def _row_pos(tl, kind="video", t=0):
    row = next(r for r in tl.rows() if r.track.kind == kind)
    return QPointF(tl.t_to_x(t) + 3, tl.row_y(row) + row.h / 2)


# ---------------------------------------------------------------- układ okna

def test_layout_without_docks_and_full_width_timeline(qapp, tmp_path):
    w, ws, _ = _ws(tmp_path)
    for d in w._docks():
        assert not d.isVisible() and not d.toggleViewAction().isVisible()
    QApplication.processEvents()
    # oś czasu na całą szerokość okna Wideo, biblioteka nad nią po lewej, podgląd po prawej
    assert ws.timeline_panel.width() >= ws.width() - 4
    assert ws.left_stack.geometry().right() < ws.preview.mapTo(ws, ws.preview.rect().topLeft()).x()
    assert ws.left_stack.mapTo(ws, ws.left_stack.rect().bottomLeft()).y() < \
        ws.timeline_panel.mapTo(ws, ws.timeline_panel.rect().topLeft()).y()
    assert not ws.properties_open and ws.library.current_tab() == "media"
    assert ws.timeline.pps > 10                     # dopasowanie po rozłożeniu, nie MIN_PPS sprzed show()
    # Grafika – doki wracają
    w.set_mode("graphics")
    QApplication.processEvents()
    assert all(d.isVisible() for d in w._docks())
    w.set_mode("video")
    assert not any(d.isVisible() for d in w._docks())
    w.project.mark_saved()


def test_all_tabs_switch_pages_and_have_tips(qapp, tmp_path):
    from tests.test_ui import _all_buttons_without_tip
    w, ws, _ = _ws(tmp_path)
    lib = ws.library
    assert [t[0] for t in TABS] == ["media", "audio", "titles", "transitions", "effects", "elements", "social",
                                    "layouts",
                                    "markers", "voice"]
    seen = []
    lib.tab_changed.connect(seen.append)
    for key in lib.pages:
        lib.tab_buttons[key].click()
        QApplication.processEvents()
        assert lib.current_tab() == key and lib.stack.currentWidget() is lib.pages[key]
        assert lib.tab_buttons[key].isChecked()
    assert seen[-1] == "voice" and lib.pages["markers"] is ws.markers and lib.pages["voice"] is ws.voice_panel
    assert lib.pages["titles"].content is ws.titles and lib.pages["transitions"].content is ws.transitions
    assert lib.pages["effects"].content is ws.effects
    assert _all_buttons_without_tip(ws) == []
    w.project.mark_saved()


def test_splitter_sizes_are_remembered(qapp, tmp_path):
    w, ws, _ = _ws(tmp_path)
    ws.top_split.setSizes([500, 1100])
    ws._save_splits()
    assert ws.settings.value("video/split_top")
    ws.top_split.setSizes([800, 800])
    ws._restore_splits()
    a, b = ws.top_split.sizes()
    assert a < b
    w.project.mark_saved()


# ---------------------------------------------------------------- Media: biblioteka ↔ projekt

def test_import_in_graphics_shows_in_video_library_and_back(qapp, tmp_path, clip2, sample_images):
    w, ws, _ = _ws(tmp_path)
    media = ws.library.views["media"]
    # import w Grafice (panel biblioteki) → kafelek w Wideo (kategoria Biblioteka / Obrazy)
    w.set_mode("graphics")
    w.assets.import_paths([sample_images[0]])
    w.set_mode("video")
    ws.library.set_tab("media")
    media.page.select_category("lib")
    assert _wait(lambda: any(isinstance(k, int) for k in media.keys()), 2000)
    img = next(k for k in media.keys() if isinstance(k, int))
    assert w.lib.get(img).kind in ("image", "background")
    # import z panelu Wideo → do biblioteki i do mediów projektu (kategoria „Projekt”)
    media.page.select_category("project")
    ids = media.import_paths([str(clip2)], report=False)
    assert len(ids) == 1 and ws.project.media.by_signature(w.lib.get(ids[0]).signature) is not None
    assert _wait(lambda: ids[0] in media.keys(), 2000)
    assert media.keys()[0] == "import"                               # kafelek importu na początku
    assert not media.item_for("import").flags() & Qt.ItemFlag.ItemIsDragEnabled
    assert "(1)" in media.page.category_label("project")
    # … i to samo nagranie widać w Grafice (obserwator zmian biblioteki)
    w.set_mode("graphics")
    w.assets.refresh()
    assert any(w.assets.list.item(i).data(Qt.ItemDataRole.UserRole) == ids[0] for i in range(w.assets.list.count()))
    w.set_mode("video")
    w.project.mark_saved()


def _drag_files(target, pos, paths, modifiers=Qt.KeyboardModifier.NoModifier):
    """Przeciąganie plików z Eksploratora przez routing Qt (wejście → ruch → upuszczenie na widżet pod kursorem),
    a nie wywołanie ``dropEvent`` wprost – tak wyszło, że siatka od 1.0.0 nie przyjmowała upuszczeń."""
    from PySide6.QtCore import QPoint, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    acts = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction
    btn = Qt.MouseButton.LeftButton
    out = []
    for ev in (QDragEnterEvent(QPoint(*pos), acts, md, btn, modifiers),
               QDragMoveEvent(QPoint(*pos), acts, md, btn, modifiers),
               QDropEvent(QPointF(*pos), acts, md, btn, modifiers)):
        QApplication.sendEvent(target, ev)
        out.append((ev.isAccepted(), ev.dropAction()))
    return out


@pytest.mark.filterwarnings("ignore::DeprecationWarning")        # PySide: konstruktory QDrag*Event z QPoint
def test_drop_files_from_explorer_onto_media_panel(qapp, tmp_path, clip2):
    w, ws, _ = _ws(tmp_path)
    media = ws.library.views["media"]
    media.page.select_category("project")
    QApplication.processEvents()
    assert media.list.viewport().acceptDrops()
    # na siatkę kafelków – plik trafia do biblioteki i do mediów projektu (jak „Importuj media”)
    res = _drag_files(media.list.viewport(), (60, 60), [clip2])
    assert all(ok for ok, _a in res)
    assert _wait(lambda: len(ws.project.media) == 1, 3000)
    assert _wait(lambda: any(isinstance(k, int) for k in media.keys()), 2000)     # kafelek w kategorii „Projekt”
    aid = next(k for k in media.keys() if isinstance(k, int))
    assert ws.project.media.by_signature(w.lib.get(aid).signature) is not None
    # Shift („przenieś”) – i tak kopia: Eksplorator nie może skasować oryginału
    snd = make_wav(tmp_path / "glos.wav", seconds=1)
    res = _drag_files(media.page.tree.viewport(), (20, 20), [snd], Qt.KeyboardModifier.ShiftModifier)
    assert res[-1] == (True, Qt.DropAction.CopyAction)               # upuszczone na drzewo kategorii
    assert _wait(lambda: len(ws.project.media) == 2, 3000) and snd.exists()
    # zwykłe dane (nie pliki) i zakładki bez importu nie przyjmują upuszczenia
    assert not _drag_files(media.page.tree.viewport(), (20, 20), [])[0][0]
    assert not ws.library.pages["titles"].acceptDrops()
    w.project.mark_saved()


def test_library_watcher_refreshes_without_manual_reload(qapp, tmp_path, sample_images):
    w, ws, _ = _ws(tmp_path)
    media = ws.library.views["media"]
    media.page.select_category("lib")
    QApplication.processEvents()
    assert not any(isinstance(k, int) for k in media.keys())
    a = w.lib.import_file(str(sample_images[0]))                     # zmiana z „zewnątrz” – bez refresh()
    assert _wait(lambda: a.aid in media.keys(), 2000)
    w.lib.delete(a.aid)
    assert _wait(lambda: a.aid not in media.keys(), 2000)
    w.project.mark_saved()


def test_double_click_tile_inserts_at_playhead_without_properties(qapp, tmp_path, clip2):
    w, ws, aid = _ws(tmp_path, clip2)
    media = ws.library.views["media"]
    media.page.select_category("lib")
    QApplication.processEvents()
    assert aid in media.keys()
    new = media.activate(aid)
    assert new and min(c.start for c in new) == 0
    assert not ws.properties_open                                    # wstawienie z biblioteki nie zmienia panelu
    ws.seek(S)
    assert _wait(lambda: ws._t() == S, 2000)
    new = media.activate(aid)
    assert new and min(c.start for c in new) >= S - 2
    w.project.mark_saved()


def test_drag_asset_and_item_mime_to_timeline(qapp, tmp_path, clip2):
    from studio_hd.ui.asset_browser import AssetGrid
    w, ws, aid = _ws(tmp_path, clip2)
    media = ws.library.views["media"]
    media.page.select_category("lib")
    QApplication.processEvents()
    md = AssetGrid.mime_data([media.item_for(aid)])
    assert md is not None and md.hasFormat(ASSET_MIME) and not md.hasFormat(ITEM_MIME)
    tl = ws.timeline
    _drop(tl, md, _row_pos(tl))
    vids = ws.seq.tracks_of("video")[0].clips
    assert len(vids) == 1 and vids[0].start < S // 10                 # tuż przy początku osi
    assert tl.t_to_x(vids[0].end) <= tl.width()                      # pierwszy klip na pustej osi – zoom do całości
    assert not ws.properties_open
    # kształt z zakładki Elementy (ITEM_MIME „shape:star”) na drugą sekundę
    el = ws.library.views["elements"]
    el.page.select_category("shapes")
    QApplication.processEvents()
    md = AssetGrid.mime_data([el.item_for("shape:star")])
    assert md.hasFormat(ITEM_MIME) and bytes(md.data(ITEM_MIME)) == b"shape:star"
    n = len(_all_clips(ws.seq))
    _drop(tl, md, _row_pos(tl, t=3 * S))
    assert len(_all_clips(ws.seq)) == n + 1
    # tytuł z zakładki Tytuły jako ITEM_MIME „title:<preset>”
    pid = next(iter(ws.titles.buttons))
    tile = ws.titles.buttons[pid]
    assert bytes(tile.payload) == f"title:{pid}".encode() and tile.mime == ITEM_MIME
    md = QMimeData()
    md.setData(ITEM_MIME, f"title:{pid}".encode())
    n = len(_all_clips(ws.seq))
    _drop(tl, md, _row_pos(tl, t=5 * S))
    assert len(_all_clips(ws.seq)) == n + 1
    w.project.mark_saved()


def test_sequence_tiles_nest_but_not_into_itself(qapp, tmp_path, clip2):
    w, ws, aid = _ws(tmp_path, clip2)
    intro = Sequence.create("Intro", 320, 180, 30)
    ws.project.sequences.append(intro)
    ws.project.mark_structure_dirty()
    ws._add_doc(intro)
    ws.sequences_changed.emit()
    ws.set_current(1)
    ws.insert_asset(aid, at=0)
    ws.set_current(0)
    media = ws.library.views["media"]
    ws.library.refresh_project()
    media.page.select_category("sequences")
    QApplication.processEvents()
    main = ws.seq
    own, other = media.item_for(f"seq:{main.uid}"), media.item_for(f"seq:{intro.uid}")
    assert own is not None and other is not None
    assert not own.flags() & Qt.ItemFlag.ItemIsDragEnabled                 # bieżąca sekwencja
    assert other.flags() & Qt.ItemFlag.ItemIsDragEnabled
    assert media.activate(f"seq:{main.uid}") == []
    # przeciągnięcie kafelka sekwencji na oś – klip stream="sequence"
    from studio_hd.ui.asset_browser import AssetGrid
    md = AssetGrid.mime_data([other])
    _drop(ws.timeline, md, _row_pos(ws.timeline))
    nested = [c for c in _all_clips(main) if c.nested]
    assert nested and any(c.stream == "sequence" and c.media == intro.uid for c in nested)
    # dwuklik na klipie sekwencji dalej otwiera sekwencję (nie Właściwości)
    vc = next(c for c in nested if c.stream == "sequence")
    tl = ws.timeline
    QApplication.processEvents()
    from PySide6.QtGui import QMouseEvent
    row = next(r for r in tl.rows() if any(c.uid == vc.uid for c in r.track.clips))
    pos = QPointF(tl.t_to_x(vc.start + S // 2), tl.row_y(row) + row.h / 2)
    ev = QMouseEvent(QMouseEvent.Type.MouseButtonDblClick, pos, tl.mapToGlobal(pos.toPoint()).toPointF(),
                     Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    tl.mouseDoubleClickEvent(ev)
    assert ws.seq is intro and not ws.properties_open
    ws.set_current(0)
    w.project.mark_saved()


def test_used_mark_follows_timeline(qapp, tmp_path, clip2):
    w, ws, aid = _ws(tmp_path, clip2)
    media = ws.library.views["media"]
    ws.add_to_project(aid)
    ws.library.refresh_project()
    media.page.select_category("project")
    QApplication.processEvents()
    assert aid in media.keys() and not media.item_for(aid).data(USED_ROLE)
    ws.insert_asset(aid, at=0)
    ws.library.refresh_project()
    assert media.item_for(aid).data(USED_ROLE)
    assert "✓" in media.item_for(aid).toolTip()
    ws.select_all()
    ws.delete_clips(False)
    assert not _all_clips(ws.seq)
    ws.library.refresh_project()
    assert not media.item_for(aid).data(USED_ROLE)
    # „Usuń z projektu” – tylko nieużyte medium
    ref = ws.project.media.by_signature(w.lib.get(aid).signature)
    assert ws.remove_from_project(ref.uid)
    assert ws.project.media.get(ref.uid) is None and aid not in media.keys()
    w.project.mark_saved()


# ---------------------------------------------------------------- Właściwości w miejscu biblioteki

def test_double_click_clip_opens_properties_and_ok_returns(qapp, tmp_path, clip2):
    w, ws, aid = _ws(tmp_path, clip2)
    ws.insert_asset(aid, at=0)
    ws.insert_asset(aid, at=3 * S)
    ws.show_library("effects")
    v = ws.seq.tracks_of("video")[0].clips
    ws.timeline.clear_selection()
    # pojedyncze kliknięcie (zaznaczenie) – biblioteka zostaje
    ws.timeline.select([v[0].uid])
    QApplication.processEvents()
    assert not ws.properties_open
    # dwuklik – Właściwości z nazwą klipu
    ws.timeline.clip_activated.emit(v[0].uid)
    assert ws.properties_open and ws.left_stack.currentWidget() is ws.props_page
    assert v[0].name in ws.props_page.title.text()
    assert ws.inspector.uid == v[0].uid
    # inne zaznaczenie przy otwartych Właściwościach – pokazują nowy klip
    ws.timeline.select([v[1].uid])
    QApplication.processEvents()
    assert ws.properties_open and ws.inspector.uid == v[1].uid
    # OK → biblioteka na tej samej zakładce
    ws.props_page.ok.click()
    assert not ws.properties_open and ws.library.current_tab() == "effects"
    # akcja „Właściwości klipu” (Alt+P) i Esc
    a = ws.actions_by_id["properties"]
    assert a.shortcut().toString() == "Alt+P"
    a.trigger()
    assert ws.properties_open
    ws.props_page.closed.emit()
    assert not ws.properties_open
    # puste zaznaczenie zamyka Właściwości
    ws.show_properties()
    ws.timeline.clear_selection()
    QApplication.processEvents()
    assert not ws.properties_open
    w.project.mark_saved()


def test_title_from_titles_tab_opens_properties_with_text_focus(qapp, tmp_path, clip2):
    w, ws, aid = _ws(tmp_path, clip2)
    ws.insert_asset(aid, at=0)
    ws.show_library("titles")
    w.activateWindow()
    QApplication.processEvents()
    pid = next(iter(ws.titles.buttons))
    ws.titles.buttons[pid].clicked.emit()                            # klik kafelka
    QApplication.processEvents()
    assert ws.properties_open
    c = ws.selected_visual_clip()
    assert c is not None and c.stream == "element"
    assert ws.inspector.current_tab() == "text" and ws.inspector.p_text.isVisible()
    assert QApplication.focusWidget() is ws.inspector.p_text.text or ws.inspector.p_text.text.hasFocus() or \
        not w.isActiveWindow()                                       # offscreen: okno bywa nieaktywne
    w.project.mark_saved()


# ---------------------------------------------------------------- kategorie, kafelki, odsłuch

def test_categories_collapse_auto_and_manual(qapp, tmp_path):
    w, ws, _ = _ws(tmp_path)
    page = ws.library.pages["media"]
    page.resize(COLLAPSE_W + 200, 400)
    QApplication.processEvents()
    assert page.categories_visible() and page.cat_btn.isChecked()
    page.resize(COLLAPSE_W - 100, 400)
    QApplication.processEvents()
    assert not page.categories_visible() and not page.cat_btn.isChecked()
    page.cat_btn.click()                                             # ręcznie – wygrywa z automatem
    assert page.categories_visible()
    page.resize(COLLAPSE_W - 120, 400)
    QApplication.processEvents()
    assert page.categories_visible()
    page.cat_btn.click()
    page.resize(COLLAPSE_W + 300, 400)
    QApplication.processEvents()
    assert not page.categories_visible()
    w.project.mark_saved()


def test_search_and_large_tiles(qapp, tmp_path, sample_images):
    w, ws, _ = _ws(tmp_path)
    for p in sample_images[:2]:
        w.lib.import_file(str(p))
    media = ws.library.views["media"]
    page = media.page
    page.select_category("lib")
    media._reload()
    QApplication.processEvents()
    n = len(media.keys())
    assert n >= 1
    name = w.lib.get(media.keys()[0]).name
    page.search.setText(name)
    page._emit()
    assert 1 <= len(media.keys()) <= n
    page.search.setText("zzz-nic-takiego")
    page._emit()
    assert media.keys() == []
    page.search.clear()
    page._emit()
    small = media.list.iconSize()
    page.size_btn.click()
    assert media.large and media.list.iconSize().width() > small.width()
    tr_page = ws.library.pages["transitions"]
    tr_page.size_btn.click()
    tr_page.search.setText("zzz-nic-takiego")
    tr_page._emit()
    assert ws.transitions.visible_tiles() == []
    tr_page.search.clear()
    tr_page._emit()
    assert ws.transitions.visible_tiles()
    w.project.mark_saved()


def test_audio_tab_preview_state_without_device(qapp, tmp_path):
    wav = make_wav(tmp_path / "muzyka.wav", 1.0)
    w, ws, _ = _ws(tmp_path)
    a = w.lib.import_file(str(wav))
    audio = ws.library.views["audio"]
    ws.library.set_tab("audio")
    audio.page.select_category("lib")
    audio._reload()
    QApplication.processEvents()
    assert a.aid in audio.keys() and audio.is_audio(a.aid)
    assert "odsłuchać" in audio.item_for(a.aid).toolTip()
    pv = ws.library.preview
    states = []
    pv.state_changed.connect(states.append)
    audio.toggle_preview(a.aid)                                      # bez urządzenia (ws.audio False) – tylko stan
    assert pv.current == a.aid and states[-1] == a.aid
    assert "Zatrzymaj odsłuch" in [x.text() for x in audio.build_menu([a.aid]).actions()]
    audio.toggle_preview(a.aid)
    assert pv.current is None and states[-1] is None
    assert "Odsłuchaj" in [x.text() for x in audio.build_menu([a.aid]).actions()]
    audio.toggle_preview(a.aid)
    ws.library.set_tab("media")                                      # wyjście z zakładki zatrzymuje odsłuch
    assert pv.current is None
    w.project.mark_saved()
