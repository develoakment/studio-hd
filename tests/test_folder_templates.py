"""Szablony folderów odcinka: wzory, numeracja, tworzenie folderów, role w projekcie, okno startowe, domyślne foldery
eksportu, import nagrań do folderu odcinka i strona Ustawień."""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from studio_hd.core import folder_templates as F
from studio_hd.video import export as E
from tests.media_samples import make_video


@pytest.fixture(autouse=True)
def _polish():
    from studio_hd.i18n import set_language
    set_language("pl")                      # inne testy potrafią zostawić „en” – nazwy podfolderów zależą od języka
    yield


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("episode") / "gra.mp4", seconds=3, fps=30, size=(320, 180))


def _tpl() -> F.FolderTemplate:
    return F.builtin_template()


# ---------------------------------------------------------------- wzory i numeracja
def test_render_variables_and_empty_cleanup():
    p = _tpl().folder_pattern
    assert p == "Odcinek {nr} – {tytuł}"
    assert F.render(p, {"nr": "013", "tytuł": "Boss fight"}) == "Odcinek 013 – Boss fight"
    assert F.render(p, {"nr": "013", "tytuł": ""}) == "Odcinek 013"              # wiszący separator znika
    assert F.render(p, {"nr": "", "tytuł": "Boss"}) == "Odcinek – Boss"
    assert F.render("{tytuł} – {data}", {"tytuł": "", "data": "2026-12-04"}) == "2026-12-04"
    assert F.render("Ep {number} {title} {date}", {"nr": "1", "tytuł": "A", "data": "D"}) == "Ep 1 A D"  # aliasy
    assert F.render("{nr} {inne}", {"nr": "1"}) == "1 {inne}"                     # nieznana zmienna zostaje
    assert F.render("{tytuł}", {"tytuł": 'a/b:c?'}) == "a_b_c_"                    # znaki zabronione
    assert F.render("{tytuł}", {"tytuł": ""}) == ""
    assert F.format_number(7, 3) == "007" and F.format_number(1234, 3) == "1234"


def test_next_number(tmp_path):
    t = _tpl()
    assert F.next_number(tmp_path, t) == 1
    assert F.next_number(tmp_path / "brak", t) == 1
    for n in ("Odcinek 012 – Stary", "Odcinek 3", "odcinek 007 – x", "Inne 99", "Odcinek bez numeru"):
        (tmp_path / n).mkdir()
    (tmp_path / "Odcinek 500.txt").write_text("plik, nie folder")
    assert F.next_number(tmp_path, t) == 13
    t2 = F.FolderTemplate.from_dict({"name": "S", "folder_pattern": "S01E{nr}", "nr_digits": 2})
    (tmp_path / "S01E04").mkdir()
    assert F.next_number(tmp_path, t2) == 5
    t3 = F.FolderTemplate.from_dict({"name": "D", "folder_pattern": "{data} {tytuł}"})
    assert not t3.uses_number() and F.next_number(tmp_path, t3) == 1


def test_plan_and_create(tmp_path):
    t = F.FolderTemplate.from_dict({"name": "G", "folder_pattern": "Odc {nr}", "nr_digits": 2,
                                    "project_pattern": "{folder} projekt",
                                    "folders": [{"path": "Nagrania", "role": "recordings"},
                                                {"path": "Gotowe/Film", "role": "film"},
                                                {"path": "Gotowe\\Shorts", "role": "shorts"},
                                                {"path": "../poza", "role": None},
                                                {"path": "Gotowe/Film", "role": None},       # powtórka – pomijana
                                                {"path": "Robocze", "role": "nieznana"}]})
    assert t.folders[-1]["role"] is None
    p = F.plan(t, tmp_path, F.values_for(4, "", t))
    assert p.root == tmp_path / "Odc 04" and p.project == p.root / "Odc 04 projekt.shd"
    assert p.roles == {"recordings": "Nagrania", "film": "Gotowe/Film", "shorts": "Gotowe/Shorts"}
    assert not p.exists
    assert p.tree_lines() == ["Odc 04/", "  Odc 04 projekt.shd", "  Nagrania/", "  Gotowe/", "    Film/",
                              "    Shorts/", "  poza/", "  Robocze/"]
    F.create(p)
    assert (p.root / "Gotowe" / "Shorts").is_dir() and (p.root / "poza").is_dir() and p.exists
    F.create(p)                                               # istniejące foldery – bez błędu
    assert not (tmp_path / "poza").exists()


def test_user_templates_saved_and_builtin_read_only():
    assert [t.uid for t in F.all_templates()] == [F.BUILTIN_UID]
    t = _tpl().copy("Mój")
    assert t.uid != F.BUILTIN_UID and not t.builtin
    t.folder_pattern = "{data} {tytuł}"
    F.save_template(t)
    got = F.get(t.uid)
    assert got.name == "Mój" and got.folder_pattern == "{data} {tytuł}" and got.roles()["film"] == "Film"
    t.name = "Mój 2"
    F.save_template(t)
    assert [x.name for x in F.user_templates()] == ["Mój 2"]
    with pytest.raises(ValueError):
        F.save_template(_tpl())
    with pytest.raises(ValueError):
        F.delete_template(F.BUILTIN_UID)
    F.delete_template(t.uid)
    assert F.get(t.uid) is None and F.get(F.BUILTIN_UID).builtin


def test_builtin_follows_language():
    from studio_hd.i18n import set_language
    set_language("en")
    try:
        t = F.builtin_template()
        assert t.name == "YouTube episode" and t.folder_pattern == "Episode {nr} – {tytuł}"
        assert t.roles()["thumbs"] == "Thumbnails"
    finally:
        set_language("pl")


# ---------------------------------------------------------------- przenoszenie nagrań
def test_relocate_link_copy_move(tmp_path):
    src = tmp_path / "obs"
    src.mkdir()
    a, b = src / "a.mp4", src / "b.mp4"
    a.write_bytes(b"a" * 1000)
    b.write_bytes(b"b" * 3000)
    dest = tmp_path / "Odc" / "Nagrania"
    assert F.relocate([str(a)], dest, "link") == [str(a)]
    out = F.relocate([str(a), str(b)], dest, "copy")
    assert [Path(o).name for o in out] == ["a.mp4", "b.mp4"] and a.exists() and Path(out[1]).read_bytes() == b"b" * 3000
    # konflikt nazw – „ (2)”, przeniesienie usuwa źródło
    calls = []
    out = F.relocate([str(a)], dest, "move", lambda n, t, name: calls.append((n, t, name)) or True)
    assert Path(out[0]).name == "a (2).mp4" and not a.exists() and calls[-1][0] == calls[-1][1]
    # plik już w folderze docelowym zostaje
    assert F.relocate([out[0]], dest, "move") == [out[0]]


def test_relocate_cancel_removes_part(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "CHUNK", 100)
    monkeypatch.setattr(F, "_same_drive", lambda *_a: False)     # przeniesienie między dyskami = kopiowanie
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    a.write_bytes(b"a" * 300)
    b.write_bytes(b"b" * 300)
    dest = tmp_path / "N"
    with pytest.raises(F.Cancelled) as e:
        F.relocate([str(a), str(b)], dest, "move", lambda n, t, name: n < 400)
    assert [Path(p).name for p in e.value.args[0]] == ["a.mp4"]      # pierwszy przeniesiony, drugi przerwany
    assert not a.exists() and b.exists()
    assert sorted(p.name for p in dest.iterdir()) == ["a.mp4"]       # bez „.part”


# ---------------------------------------------------------------- projekt
def test_project_folders_saved_and_loaded(qapp, tmp_path):
    from studio_hd.core.project import Project, new_artboard_data
    p = Project("P", [new_artboard_data("yt_thumb", master=True)])
    assert p.folders == {} and p.folder("film") is None                  # projekt bez odcinka
    p.folders = {"film": "Gotowe/Film", "shorts": "Shorts"}
    assert p.folder("film") is None                                     # niezapisany – brak folderu
    path = tmp_path / "Odc" / "P.shd"
    path.parent.mkdir()
    p.save(str(path))
    q = Project.load(str(path))
    assert q.folders == {"film": "Gotowe/Film", "shorts": "Shorts"}
    assert q.folder("film", create=False) == path.parent / "Gotowe" / "Film" and not (path.parent / "Gotowe").exists()
    assert q.folder("film") .is_dir()                                     # tworzy brakujący przy użyciu
    assert F.project_dir(q, "voice") is None and F.project_dir(None, "film") is None


# ---------------------------------------------------------------- okno startowe i nowy projekt
def _start(tmp_path, parent=None):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.ui.dialogs import StartDialog
    st = QSettings(str(tmp_path / "start.ini"), QSettings.Format.IniFormat)
    return StartDialog([], [], parent, settings=st)


def test_start_dialog_episode_payload(qapp, tmp_path):
    base = tmp_path / "Seria"
    base.mkdir()
    (base / "Odcinek 004 – stary").mkdir()
    d = _start(tmp_path)
    d.choose_mode("video")
    e = d.episode
    assert e.isVisibleTo(d) and e.value() is None                      # domyślnie „Bez folderu”
    assert not e.base.isVisibleTo(d)
    e.template.setCurrentIndex(e.template.findData(F.BUILTIN_UID))
    assert e.base.isVisibleTo(d) and e.nr.isVisibleTo(d)
    warned = []
    d.warn = warned.append
    d._video_done("0")                                                  # brak folderu bazowego – komunikat
    assert warned and d.action is None
    e.base.setText(str(base))
    assert e.nr.value() == 5                                            # następny wolny
    e.title.setText("Boss fight")
    assert "Odcinek 005 – Boss fight" in e.preview.text() and "Shorts/" in e.preview.text()
    e.nr.setValue(9)
    e.base.setText(str(base) + " ")                                     # zmiana bazy nie nadpisuje numeru ręcznego
    assert e.nr.value() == 9
    e.base.setText(str(base))
    d._video_done("0")
    assert d.action == "new"
    assert d.payload["episode"] == {"template": F.BUILTIN_UID, "base": str(base), "nr": 9, "title": "Boss fight"}
    assert d.settings.value("start/folder_template") == F.BUILTIN_UID
    assert d.settings.value("start/episode_base") == str(base)
    d2 = _start(tmp_path)                                               # wybór zapamiętany
    assert d2.episode.template.currentData() == F.BUILTIN_UID and d2.episode.base.text() == str(base)
    d2._go("mode")
    assert not d2.episode.isVisibleTo(d2)


def test_start_dialog_existing_project_asks_to_open(qapp, tmp_path):
    d = _start(tmp_path)
    d.choose_mode("graphics")
    e = d.episode
    e.template.setCurrentIndex(e.template.findData(F.BUILTIN_UID))
    e.base.setText(str(tmp_path))
    e.nr.setValue(1)
    plan = e.plan()
    F.create(plan)
    plan.project.write_bytes(b"x")
    asked = []
    d.confirm_open = lambda p: asked.append(p) or False
    d._graphics_done("yt_thumb", 0, 0)
    assert asked == [plan.project] and d.action is None                 # „Nie” – zostajemy w oknie
    d.confirm_open = lambda p: True
    d._graphics_done("yt_thumb", 0, 0)
    assert d.action == "open" and d.payload == str(plan.project)


def test_handle_start_creates_episode(qapp, tmp_path):
    from tests.test_ui import _window
    w = _window(tmp_path)
    base = tmp_path / "Kanał"
    base.mkdir()
    ep = {"template": F.BUILTIN_UID, "base": str(base), "nr": 13, "title": "Boss fight"}
    assert w._handle_start("new", {"mode": "video", "seq": None, "name": "Sekwencja 1", "episode": ep})
    root = base / "Odcinek 013 – Boss fight"
    proj = root / "Odcinek 013 – Boss fight.shd"
    assert proj.is_file() and w.project.path == str(proj) and w.project.name == proj.stem
    assert sorted(p.name for p in root.iterdir() if p.is_dir()) == sorted(
        ["Nagrania", "Film", "Shorts", "Miniatury", "Napisy", "Głos"])
    assert w.project.folders["shorts"] == "Shorts" and not w.project.is_dirty()
    assert w.settings.value("last_dir") == str(root)
    from studio_hd.core.project import Project
    assert Project.load(str(proj)).folders == w.project.folders
    # Grafika z layoutu – też w folderze odcinka; ten sam plik już jest → „ (2)” zamiast nadpisania
    from studio_hd.core.layouts import builtin_layouts
    lt = dict(builtin_layouts()[0])
    assert w._handle_start("layout", dict(lt, episode=ep))
    assert w.project.path == str(root / "Odcinek 013 – Boss fight (2).shd") and w.mode == "graphics"
    assert w._thumbs_dir() == str(root / "Miniatury")
    w.project.mark_saved()


# ---------------------------------------------------------------- domyślne foldery eksportu
def _episode_window(tmp_path, clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip)
    base = tmp_path / "eps"
    base.mkdir()
    assert w.setup_episode({"template": F.BUILTIN_UID, "base": str(base), "nr": 1, "title": ""})
    return w, ws, aid, base / "Odcinek 001"


def test_exports_go_to_episode_folders(qapp, tmp_path, clip3, monkeypatch):
    monkeypatch.setattr(E, "_available", ["libx264"])
    from studio_hd.ui.video.export_dialog import VideoExportDialog
    from studio_hd.ui.video.voice_panel import recordings_dir
    w, ws, aid, root = _episode_window(tmp_path, clip3)
    ws.insert_asset(aid, at=0)
    w.settings.setValue("video/export_dir", str(tmp_path))
    dlg = VideoExportDialog(ws.seq, w.project.media, w.project.name, w.settings, ws, project=w.project)
    assert Path(dlg.path.text()).parent == root / "Film"
    ws.new_sequence(vertical=True, values=("Short", 180, 320, Fraction(30)))
    ws.insert_asset(aid, at=0)
    dlg = VideoExportDialog(ws.seq, w.project.media, w.project.name, w.settings, ws, project=w.project)
    assert Path(dlg.path.text()).parent == root / "Shorts"
    dlg.path.setText(str(root / "Shorts" / "s.mp4"))
    dlg.start()
    assert dlg.wait(120) and dlg.result_info is not None and (root / "Shorts" / "s.mp4").is_file()
    assert dlg.b_publish.isHidden()                                     # na tym komputerze nie ma Publikatora
    assert w.settings.value("video/export_dir") == str(tmp_path)        # globalny folder nietknięty
    # eksport seryjny – każda sekwencja do swojego folderu; wyłączone pole → wspólny folder
    batch = ws.batch_export(run=False)
    batch.set_checked({s.uid for s in w.project.sequences})
    assert batch.by_role.isChecked() and not batch.folder.isEnabled()
    jobs = {j.seq.uid: Path(j.path).parent for j in batch.jobs()}
    film, short = w.project.sequences
    assert jobs == {film.uid: root / "Film", short.uid: root / "Shorts"}
    batch.by_role.setChecked(False)
    assert batch.folder.isEnabled()
    batch.folder.setText(str(tmp_path / "razem"))
    assert {Path(j.path).parent for j in batch.jobs()} == {tmp_path / "razem"}
    batch.deleteLater()
    # klatka, napisy, głos
    assert ws.episode_dir("thumbs") == str(root / "Miniatury")
    assert ws.save_frame_to(str(root / "Miniatury" / "k.png")) and w.settings.value("video/frame_dir") in (None, "")
    assert recordings_dir(w.settings, w.project) == root / "Głos"
    assert ws.episode_dir("captions") == str(root / "Napisy")
    ws.close()


def test_project_without_episode_keeps_old_folders(qapp, tmp_path, clip3):
    from studio_hd.ui.video.export_dialog import VideoExportDialog
    from studio_hd.ui.video.voice_panel import recordings_dir
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip3)
    w.settings.setValue("video/export_dir", str(tmp_path))
    dlg = VideoExportDialog(ws.seq, w.project.media, w.project.name, w.settings, ws, project=w.project)
    assert Path(dlg.path.text()).parent == tmp_path
    ws.insert_asset(aid, at=0)
    batch = ws.batch_export(run=False)
    assert not batch.by_role.isVisibleTo(batch) and not batch.use_roles() and batch.folder.isEnabled()
    assert ws.episode_dir("film") is None and w._thumbs_dir() is None
    assert recordings_dir(w.settings, w.project).name == "recordings"
    batch.deleteLater()
    ws.close()


# ---------------------------------------------------------------- import nagrań do odcinka
def test_import_recording_into_episode(qapp, tmp_path, clip3):
    w, ws, _aid, root = _episode_window(tmp_path, clip3)
    view = ws.library.views["media"]
    obs = tmp_path / "OBS"
    obs.mkdir()
    a = make_video(obs / "nagranie a.mp4", seconds=1, fps=30, size=(160, 90))   # różne pliki
    # pytanie: anuluj → nic nie importujemy
    asked = []
    view.ask_import_mode = lambda files, dest: asked.append((files, dest)) or None
    assert view.import_paths([str(a)]) == [] and a.exists()
    assert asked == [([str(a)], str(root / "Nagrania"))]
    # zostaw na miejscu
    view.ask_import_mode = lambda files, dest: "link"
    ids = view.import_paths([str(a)])
    assert ids and a.exists() and w.lib.get(ids[0]).path == str(a.resolve())
    # plik użyty w projekcie nie jest przenoszony, nawet przy „Przenieś”
    w.settings.setValue("video/import_to_episode", "move")
    view.ask_import_mode = lambda *_a: pytest.fail("nie pytamy przy zapamiętanym wyborze")
    view.import_paths([str(a)])
    assert a.exists()
    # nowy plik – przeniesiony do Nagrania, biblioteka i projekt widzą nową ścieżkę
    b = make_video(obs / "nagranie b.mp4", seconds=2, fps=30, size=(160, 90))   # różne pliki
    ids = view.import_paths([str(b)])
    moved = root / "Nagrania" / "nagranie b.mp4"
    assert not b.exists() and moved.is_file()
    assert Path(w.lib.get(ids[0]).path) == moved.resolve()
    assert any(Path(r.path) == moved for r in w.project.media)
    # kopia
    c = make_video(obs / "nagranie c.mp4", seconds=4, fps=30, size=(160, 90))   # różne pliki
    (c.parent / "c.txt").write_text("nie media")
    w.settings.setValue("video/import_to_episode", "copy")
    view.import_paths([str(c)])
    assert c.exists() and (root / "Nagrania" / "nagranie c.mp4").is_file()
    # synchronizacja folderu (report=False) – bez kopiowania
    d = make_video(obs / "nagranie d.mp4", seconds=5, fps=30, size=(160, 90))   # różne pliki
    view.import_paths([str(d)], report=False)
    assert not (root / "Nagrania" / "nagranie d.mp4").exists()
    ws.close()


def test_import_dialog_mode_and_remember(qapp, tmp_path):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.ui.episode_box import ImportToEpisodeDialog
    from tests.test_ui import _all_buttons_without_tip
    f = tmp_path / "x.mp4"
    f.write_bytes(b"x" * 10)
    dlg = ImportToEpisodeDialog([str(f)], str(tmp_path / "Nagrania"))
    assert dlg.mode() == "link"
    dlg.options["move"].setChecked(True)
    assert dlg.mode() == "move" and not dlg.remember.isChecked()
    assert not _all_buttons_without_tip(dlg)


# ---------------------------------------------------------------- Ustawienia
def test_settings_page_edit_templates(qapp, tmp_path):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.ui.settings_dialog import SettingsDialog
    from tests.test_ui import _all_buttons_without_tip
    st = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    dlg = SettingsDialog(st)
    pg = dlg.page("folders")
    assert [t.uid for t in pg.templates] == [F.BUILTIN_UID]
    assert not pg.name.isEnabled() and not pg.b_del.isEnabled() and pg.ro_hint.isVisibleTo(pg)
    pg.duplicate_template()
    t = pg.current()
    assert pg.name.isEnabled() and t.name.endswith("(kopia)")
    pg.name.setText("Seria")
    pg.pattern.setText("S01E{nr} {tytuł}")
    pg.digits.setValue(2)
    pg.add_subfolder("Gotowe/Film", "film")                             # rola zabrana wierszowi „Film”
    roles = [r["role"] for r in pg._rows()]
    assert roles.count("film") == 1 and pg._rows()[-1] == {"path": "Gotowe/Film", "role": "film"}
    pg.sub.setCurrentItem(pg.sub.topLevelItem(pg.sub.topLevelItemCount() - 1))
    pg.move_subfolder(-1)
    assert t.folders[-2]["path"] == "Gotowe/Film"
    assert "S01E13 Boss fight/" in pg.preview.text() and "Gotowe/" in pg.preview.text()
    assert dlg.dirty
    assert not F.user_templates()                                       # zapis dopiero po Zastosuj / OK
    _combo = pg.import_mode
    _combo.setCurrentIndex(_combo.findData("move"))
    dlg.apply()
    saved = F.get(t.uid)
    assert saved.name == "Seria" and saved.nr_digits == 2 and saved.roles()["film"] == "Gotowe/Film"
    assert st.value("video/import_to_episode") == "move"
    # okno startowe widzi nowy szablon
    d = _start(tmp_path)
    assert d.episode.template.findData(t.uid) > 0
    # usuwanie
    pg.delete_template()
    assert pg.current().builtin
    dlg.apply()
    assert F.get(t.uid) is None
    assert not _all_buttons_without_tip(dlg)
