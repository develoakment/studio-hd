"""Etap 22: foldery synchronizowane w bibliotece – skan, wykluczenia, migracja, watcher i interfejs."""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

from PIL import Image

from studio_hd.core import folder_sync as FS
from studio_hd.core.assets_db import AssetLibrary, norm_path
from tests.media_samples import make_wav


def _png(path: Path, color=(255, 0, 0), size=(40, 30)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    _age(path)
    return path


def _age(path: Path, seconds: float = 60) -> None:
    """Plik „stary” – nie wygląda na zapisywany w tej chwili."""
    t = time.time() - seconds
    os.utime(path, (t, t))


def _folder(tmp_path):
    d = tmp_path / "Nagrania"
    d.mkdir()
    _png(d / "a.png", (255, 0, 0))
    _png(d / "b.png", (0, 255, 0))
    make_wav(d / "dzwiek.wav", 0.5)
    _age(d / "dzwiek.wav")
    return d


def _lib(tmp_path):
    return AssetLibrary(tmp_path / "lib")


def _srcs(lib):
    return sorted(Path(a.src).name for a in lib.assets_with_source())


def test_scan_adds_removes_and_replaces(tmp_path):
    d = _folder(tmp_path)
    lib = _lib(tmp_path)
    f = lib.add_synced_folder(d, "Nagrania")
    rep = FS.scan(lib, f)
    assert len(rep.added) == 3 and not rep.removed and not rep.failed
    assert _srcs(lib) == ["a.png", "b.png", "dzwiek.wav"]
    assert {a.collection for a in lib.assets_with_source()} == {"Nagrania"}
    assert "Nagrania" in lib.collections() and lib.synced_collections() == {"Nagrania": f.path}
    # drugi przebieg – bez zmian
    rep = FS.scan(lib, f.path)
    assert rep.changes == 0 and not rep.adopted
    # nowy plik
    _png(d / "c.png", (0, 0, 255))
    rep = FS.scan(lib, f.path)
    assert len(rep.added) == 1 and lib.get(rep.added[0]).src.endswith("c.png")
    # usunięty z dysku
    (d / "b.png").unlink()
    rep = FS.scan(lib, f.path)
    assert len(rep.removed) == 1 and _srcs(lib) == ["a.png", "c.png", "dzwiek.wav"]
    # podmieniony PNG – stary asset znika, nowy z tą samą nazwą, tagami i kolekcją
    old = next(a for a in lib.assets_with_source() if a.src.endswith("a.png"))
    lib.update(old.id, name="Moje A", tags=["gra"], favorite=True)
    _png(d / "a.png", (10, 20, 30), size=(50, 50))
    rep = FS.scan(lib, f.path)
    assert len(rep.changed) == 1 and lib.get(old.id) is None
    new = lib.get(rep.changed[0])
    assert (new.name, new.tags, new.favorite, new.collection, new.w) == ("Moje A", ["gra"], True, "Nagrania", 50)
    # tylko dotknięty plik (ta sama zawartość) – bez zmian w bibliotece
    t = time.time() - 30
    os.utime(d / "c.png", (t, t))
    rep = FS.scan(lib, f.path)
    assert rep.changes == 0
    lib.close()


def test_subfolders_and_recursive_flag(tmp_path):
    d = _folder(tmp_path)
    _png(d / "pod" / "gleboko.png", (1, 2, 3))
    lib = _lib(tmp_path)
    f = lib.add_synced_folder(d, "N", recursive=False)
    rep = FS.scan(lib, f)
    assert len(rep.added) == 3 and "gleboko.png" not in _srcs(lib)
    assert rep.dirs == [str(d)]
    lib.update_synced_folder(d, recursive=True)
    rep = FS.scan(lib, d)
    assert len(rep.added) == 1 and "gleboko.png" in _srcs(lib)
    assert norm_path(d / "pod") in {norm_path(x) for x in rep.dirs}
    lib.close()


def test_busy_file_waits_for_next_scan(tmp_path):
    d = _folder(tmp_path)
    lib = _lib(tmp_path)
    f = lib.add_synced_folder(d, "N")
    state = FS.SyncState()
    FS.scan(lib, f, state)
    p = d / "nagranie.wav"
    make_wav(p, 0.3)                       # zapisany przed chwilą
    rep = FS.scan(lib, f.path, state)
    assert rep.busy and str(p) in rep.skipped_busy and not rep.added
    # plik rośnie między przebiegami (czas zapisu bez zmian) – nadal zajęty
    with open(p, "ab") as fh:
        fh.write(b"\0" * 4096)
    _age(p)
    rep = FS.scan(lib, f.path, state)
    assert rep.busy and not rep.added
    rep = FS.scan(lib, f.path, state)      # rozmiar się nie zmienił, stary – import
    assert not rep.busy and len(rep.added) == 1
    lib.close()


def test_user_delete_is_excluded_and_resync_restores(tmp_path):
    d = _folder(tmp_path)
    lib = _lib(tmp_path)
    f = lib.add_synced_folder(d, "N")
    FS.scan(lib, f)
    a = next(x for x in lib.assets_with_source() if x.src.endswith("b.png"))
    lib.delete(a.id)                       # użytkownik usuwa z biblioteki – plik zostaje w folderze
    assert lib.synced_folder(d).excluded == [norm_path(d / "b.png")]
    rep = FS.scan(lib, d)
    assert not rep.added and "b.png" not in _srcs(lib)
    lib.clear_excluded(d)                  # „Synchronizuj od nowa”
    rep = FS.scan(lib, d)
    assert len(rep.added) == 1 and "b.png" in _srcs(lib)
    # wykluczenie znika, gdy pliku już nie ma
    a = next(x for x in lib.assets_with_source() if x.src.endswith("b.png"))
    lib.delete(a.id)
    (d / "b.png").unlink()
    FS.scan(lib, d)
    assert lib.synced_folder(d).excluded == []
    lib.close()


def test_adopts_existing_assets_and_renames(tmp_path):
    d = _folder(tmp_path)
    lib = _lib(tmp_path)
    r = lib.import_file(str(d / "a.png"), src="")      # stary import (bez źródła)
    assert lib.get(r.aid).src == ""
    f = lib.add_synced_folder(d, "N")
    rep = FS.scan(lib, f)
    assert r.aid in rep.adopted and len(rep.added) == 2
    assert lib.get(r.aid).src.endswith("a.png") and lib.get(r.aid).collection == "N"
    # przeniesienie pliku w folderze – ten sam asset, nowe źródło
    os.rename(d / "a.png", d / "a2.png")
    rep = FS.scan(lib, d)
    assert r.aid in rep.adopted and not rep.removed and lib.get(r.aid).src.endswith("a2.png")
    # duplikat w folderze nie tworzy drugiego assetu i nie „kradnie” źródła
    import shutil
    shutil.copy2(d / "a2.png", d / "kopia.png")
    state = FS.SyncState()
    rep = FS.scan(lib, d, state)
    assert rep.changes == 0 and lib.get(r.aid).src.endswith("a2.png")
    assert norm_path(d / "kopia.png") in state.ignored
    lib.close()


def test_missing_folder_keeps_assets_and_remove_folder(tmp_path):
    d = _folder(tmp_path)
    lib = _lib(tmp_path)
    f = lib.add_synced_folder(d, "N")
    FS.scan(lib, f)
    moved = tmp_path / "gdzies"
    os.rename(d, moved)                    # odłączony dysk
    rep = FS.scan(lib, f.path)
    assert rep.error and not rep.removed and len(lib.assets_with_source()) == 3
    os.rename(moved, d)
    lib.remove_synced_folder(d)            # zostaw pliki w bibliotece
    assert lib.synced_folders() == [] and len(lib.assets_with_source()) == 3
    f = lib.add_synced_folder(d, "N")
    assert lib.remove_synced_folder(d, delete_assets=True) == 3 and lib.count() == 0
    lib.close()


def test_change_collection_and_nested_folders(tmp_path):
    d = _folder(tmp_path)
    _png(d / "Ikony" / "i.png", (5, 5, 5))
    lib = _lib(tmp_path)
    lib.add_synced_folder(d, "Nagrania")
    lib.add_synced_folder(d / "Ikony", "Ikony")
    FS.scan(lib, d)
    FS.scan(lib, d / "Ikony")
    by = {Path(a.src).name: a.collection for a in lib.assets_with_source()}
    assert by == {"a.png": "Nagrania", "b.png": "Nagrania", "dzwiek.wav": "Nagrania", "i.png": "Ikony"}
    lib.update_synced_folder(d, collection="OBS")
    by = {Path(a.src).name: a.collection for a in lib.assets_with_source()}
    assert by["a.png"] == "OBS" and by["i.png"] == "Ikony"
    assert len(lib.folder_assets(lib.synced_folder(d))) == 3
    lib.close()


def test_migration_old_database(tmp_path):
    root = tmp_path / "old"
    root.mkdir()
    db = sqlite3.connect(str(root / "library.db"))
    db.executescript("""
        CREATE TABLE assets (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, path TEXT, kind TEXT NOT NULL,
            w INTEGER DEFAULT 0, h INTEGER DEFAULT 0, tags TEXT DEFAULT ',', favorite INTEGER DEFAULT 0,
            color TEXT DEFAULT '', collection TEXT DEFAULT '', sha TEXT DEFAULT '', data TEXT DEFAULT '', added REAL);
        CREATE TABLE collections (name TEXT PRIMARY KEY, created REAL);
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    """)
    db.execute("INSERT INTO assets(name, path, kind, data, added) VALUES ('img', 'C:/x/files/abc.png', 'image', '', 1)")
    db.execute("INSERT INTO assets(name, path, kind, data, added) VALUES ('rec', 'D:/OBS/r.mp4', 'video', "
               "'{\"linked\": true, \"signature\": \"m1\"}', 2)")
    db.commit()
    db.close()
    lib = AssetLibrary(root)
    img, rec = lib.search(kind="image")[0], lib.search(kind="video")[0]
    assert img.src == "" and rec.src == "D:/OBS/r.mp4"
    assert lib.meta("schema") == "2" and lib.synced_folders() == []
    lib.close()
    AssetLibrary(root).close()             # drugie otwarcie – bez błędu


def test_clone_connection_and_notify(tmp_path):
    d = _folder(tmp_path)
    lib = _lib(tmp_path)
    calls = []
    lib.subscribe(lambda: calls.append(1))
    lib.add_synced_folder(d, "N")
    calls.clear()
    other = lib.clone()
    FS.scan(other, d)
    other.close()
    assert lib.count() == 3 and not calls
    lib.notify()
    assert calls
    lib.close()


# ---------------------------------------------------------------- watcher (Qt)

def _pump(cond, s=10.0):
    from PySide6.QtWidgets import QApplication
    end = time.perf_counter() + s
    while time.perf_counter() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_watcher_picks_up_new_and_deleted_files(qapp, tmp_path):
    from studio_hd.ui.folder_watch import FolderWatcher
    d = _folder(tmp_path)
    lib = _lib(tmp_path)
    lib.add_synced_folder(d, "N")
    w = FolderWatcher(lib, delay_ms=200, busy_s=1.0)
    msgs = []
    w.message.connect(msgs.append)
    w.start()
    assert _pump(lambda: lib.count() == 3 and not w.running)
    assert msgs and "Nagrania" in msgs[-1]
    assert norm_path(d) in {norm_path(p) for p in w.fs.directories()}
    _png(d / "nowy.png", (9, 9, 9))
    os.utime(d / "nowy.png", None)         # świeży plik – najpierw „zajęty”, potem import
    assert _pump(lambda: lib.count() == 4, 8.0)
    (d / "a.png").unlink()
    assert _pump(lambda: lib.count() == 3, 8.0)
    w.stop()
    lib.close()


def test_watcher_syncs_fonts_registration(qapp, tmp_path):
    from studio_hd.ui.folder_watch import FolderWatcher
    d = tmp_path / "Fonty"
    d.mkdir()
    (d / "zla.ttf").write_bytes(b"to nie jest czcionka")
    _age(d / "zla.ttf")
    lib = _lib(tmp_path)
    lib.add_synced_folder(d, "")
    w = FolderWatcher(lib, delay_ms=50)
    w.sync_now()
    assert _pump(lambda: not w.running and w.reports, 8.0)
    assert lib.count() == 0                # uszkodzona czcionka – nie trafia do biblioteki
    w.stop()
    lib.close()


# ---------------------------------------------------------------- interfejs

def _window(tmp_path):
    from PySide6.QtCore import QSettings
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.core.project import Project, new_artboard_data
    from studio_hd.ui.main_window import MainWindow
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    w = MainWindow(settings=settings, library=AssetLibrary(tmp_path / "lib"))
    w.set_project(Project("T", [new_artboard_data("yt_thumb", master=True)]))
    return w


def test_import_folder_dialog_with_sync(qapp, tmp_path):
    from studio_hd.ui.folder_watch import SyncFolderDialog
    d = _folder(tmp_path)
    w = _window(tmp_path)
    dlg = SyncFolderDialog(str(d), ["Inna"], parent=w)
    assert dlg.collection() == "Nagrania" and dlg.sync.isChecked() and dlg.recursive.isChecked()
    assert dlg.sync.toolTip() and dlg.recursive.toolTip() and dlg.coll.toolTip()
    edit = SyncFolderDialog(str(d), [], parent=w, collection="X", recursive=False, edit=True)
    assert edit.sync.isHidden() and edit.collection() == "X" and not edit.recursive.isChecked()
    w.assets.import_folder(str(d), "Nagrania", sync=True, recursive=True)
    assert w.lib.count() == 3 and w.lib.synced_folder(d) is not None
    assert all(a.src for a in w.lib.search())
    assert _pump(lambda: not w.folder_sync.running, 8.0)
    assert w.lib.count() == 3              # skan po imporcie niczego nie dubluje
    i = w.assets.coll.findData("Nagrania")
    assert i >= 0 and not w.assets.coll.itemIcon(i).isNull()
    w.folder_sync.stop()


def test_settings_library_page_lists_folders(qapp, tmp_path):
    from studio_hd.ui.settings_dialog import SettingsDialog
    from tests.test_ui import _all_buttons_without_tip
    d = _folder(tmp_path)
    w = _window(tmp_path)
    w.lib.add_synced_folder(d, "Nagrania")
    dlg = SettingsDialog(w.settings, w)
    page = dlg.page("library")
    assert page.folders.topLevelItemCount() == 1
    it = page.folders.topLevelItem(0)
    assert it.text(0) == str(d.resolve()) and it.text(1) == "Nagrania"
    page.folders.setCurrentItem(it)
    page.sync_now()
    assert _pump(lambda: w.lib.count() == 3 and not w.folder_sync.running, 8.0)
    assert _pump(lambda: page.folders.topLevelItem(0).text(3) not in ("", "—"), 3.0)
    page.edit_folder(collection="OBS", recursive=False)
    assert w.lib.synced_folder(d).collection == "OBS" and not w.lib.synced_folder(d).recursive
    assert page.folders.topLevelItem(0).text(1) == "OBS"
    page.remove_folder(delete_assets=False)
    assert page.folders.topLevelItemCount() == 0 and w.lib.count() == 3
    page.add_folder(str(d), "Nowa", True)
    assert page.folders.topLevelItemCount() == 1
    assert not _all_buttons_without_tip(dlg)
    dlg.reject()
    w.folder_sync.stop()


def test_video_library_marks_synced_collection(qapp, tmp_path):
    d = _folder(tmp_path)
    w = _window(tmp_path)
    w.lib.add_synced_folder(d, "Nagrania")
    w.folder_sync.sync_now()
    assert _pump(lambda: w.lib.count() == 3 and not w.folder_sync.running, 8.0)
    w.set_mode("video")
    view = w.video.library.views["audio"]
    assert view.category_icon("c:Nagrania") is not None
    m = view.category_menu("c:Nagrania")
    assert m is not None and any("Synchronizuj" in a.text() for a in m.actions())
    w.folder_sync.stop()


# ---------------------------------------------------------------- kolekcje zagnieżdżone (podfoldery jako podkolekcje)

def _colls(lib):
    return {Path(a.src).name: a.collection for a in lib.assets_with_source()}


def test_nested_collections_core(tmp_path):
    from studio_hd.core.assets_db import coll_ancestors, collection_folder, in_collection, norm_collection
    assert norm_collection(" Gry / Minecraft/ ") == "Gry/Minecraft" and coll_ancestors("A/B/C") == ["A", "A/B"]
    assert in_collection("A/B", "A") and in_collection("A", "A") and not in_collection("AB", "A")
    assert collection_folder({"N": "D:/n"}, "N/x/y") == "D:/n" and collection_folder({"N": "D:/n"}, "Nx") is None
    lib = _lib(tmp_path)
    a = lib.add_file(str(_png(tmp_path / "s" / "1.png", (1, 1, 1))), collection="Gry/Minecraft")
    b = lib.add_file(str(_png(tmp_path / "s" / "2.png", (2, 2, 2))), collection="Gry")
    c = lib.add_file(str(_png(tmp_path / "s" / "3.png", (3, 3, 3))), collection="Gryzonie")
    assert lib.collections() == ["Gry", "Gry/Minecraft", "Gryzonie"]
    assert lib.collection_counts() == {"Gry": 2, "Gry/Minecraft": 1, "Gryzonie": 1}
    assert {x.id for x in lib.search(collection="Gry")} == {a, b}            # z podkolekcją, bez „Gryzonie”
    assert sorted(lib.collection_ids("Gry")) == sorted([a, b])
    lib.rename_collection("Gry", "Archiwum/Gry")                           # przeniesienie razem z podkolekcją
    assert lib.collections() == ["Archiwum", "Archiwum/Gry", "Archiwum/Gry/Minecraft", "Gryzonie"]
    assert lib.get(a).collection == "Archiwum/Gry/Minecraft"
    lib.delete_collection("Archiwum/Gry")
    assert lib.collections() == ["Gryzonie"] and lib.get(a).collection == "" and lib.get(c).collection == "Gryzonie"
    lib.close()


def test_subfolders_become_nested_collections(tmp_path):
    d = _folder(tmp_path)
    _png(d / "Minecraft" / "m.png", (1, 2, 3))
    _png(d / "Minecraft" / "Odc 1" / "o.png", (4, 5, 6))
    lib = _lib(tmp_path)
    f = lib.add_synced_folder(d, "Nagrania")
    assert f.nested
    FS.scan(lib, f)
    assert _colls(lib) == {"a.png": "Nagrania", "b.png": "Nagrania", "dzwiek.wav": "Nagrania",
                           "m.png": "Nagrania/Minecraft", "o.png": "Nagrania/Minecraft/Odc 1"}
    assert lib.collection_counts() == {"Nagrania": 5, "Nagrania/Minecraft": 2, "Nagrania/Minecraft/Odc 1": 1}
    assert len(lib.search(collection="Nagrania")) == 5
    assert collection_folder_of(lib, "Nagrania/Minecraft/Odc 1") == f.path
    # bez podkolekcji – wszystko wraca do kolekcji folderu, puste podkolekcje znikają
    lib.update_synced_folder(d, nested=False)
    FS.scan(lib, d)
    assert set(_colls(lib).values()) == {"Nagrania"} and lib.collections() == ["Nagrania"]
    # z powrotem – skan przenosi do podkolekcji (tak samo folder z wersji bez kolekcji zagnieżdżonych)
    lib.update_synced_folder(d, nested=True)
    rep = FS.scan(lib, d)
    assert len(rep.moved) == 2 and _colls(lib)["o.png"] == "Nagrania/Minecraft/Odc 1"
    # asset przeniesiony ręcznie poza drzewo kolekcji folderu zostaje tam, gdzie go przeniesiono
    m = next(a for a in lib.assets_with_source() if a.src.endswith("m.png"))
    lib.update(m.id, collection="Ulubione")
    FS.scan(lib, d)
    assert lib.get(m.id).collection == "Ulubione"
    # podfolder usunięty z dysku – jego podkolekcja też
    (d / "Minecraft" / "Odc 1" / "o.png").unlink()
    (d / "Minecraft" / "Odc 1").rmdir()
    FS.scan(lib, d)
    assert "Nagrania/Minecraft/Odc 1" not in lib.collections()
    # zmiana kolekcji folderu przenosi też podkolekcje
    _png(d / "Minecraft" / "n.png", (7, 8, 9))
    FS.scan(lib, d)
    lib.update_synced_folder(d, collection="OBS")
    assert _colls(lib)["n.png"] == "OBS/Minecraft" and _colls(lib)["a.png"] == "OBS"
    lib.close()


def collection_folder_of(lib, name):
    from studio_hd.core.assets_db import collection_folder
    return collection_folder(lib.synced_collections(), name)


def test_import_folder_nested_collections_ui(qapp, tmp_path):
    from studio_hd.ui.asset_browser import FULL_LABEL_ROLE
    from studio_hd.ui.folder_watch import SyncFolderDialog
    d = _folder(tmp_path)
    _png(d / "Minecraft" / "m.png", (1, 2, 3))
    w = _window(tmp_path)
    dlg = SyncFolderDialog(str(d), [], parent=w)
    assert dlg.nested.isChecked() and dlg.nested.isEnabled() and dlg.nested.toolTip()
    dlg.recursive.setChecked(False)
    assert not dlg.nested.isEnabled()
    w.assets.import_folder(str(d), "Nagrania", sync=False, recursive=True)      # zwykły import też z podkolekcjami
    assert _colls(w.lib)["m.png"] == "Nagrania/Minecraft"
    combo = w.assets.coll
    i = combo.findData("Nagrania/Minecraft")
    assert i > combo.findData("Nagrania") > 0
    assert combo.itemText(i).strip() == "Minecraft (1)" and combo.itemData(i, FULL_LABEL_ROLE) == "Nagrania/Minecraft (1)"
    w.assets.select_collection("Nagrania")
    assert w.assets.list.count() == 4                                    # kolekcja nadrzędna – z podkolekcją
    w.set_mode("video")
    view = w.video.library.views["media"]
    cats = {key: parent for key, _label, _n, parent in view.categories()}
    assert cats["c:Nagrania/Minecraft"] == "c:Nagrania" and cats["c:Nagrania"] == "colls"
    w.folder_sync.stop()
