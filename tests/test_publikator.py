"""„Opublikuj…”: przycisk widać tylko z Publikatorem na komputerze i otwiera go na folderze odcinka."""
from __future__ import annotations

import json
import os
import sys
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from studio_hd.core import publikator as PB
from studio_hd.core.assets_db import AssetLibrary
from studio_hd.core.project import Project, new_artboard_data

FAKE = """import json, os, sys
json.dump({"args": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)}, open("start.tmp", "w"))
os.replace("start.tmp", "start.json")
"""


@pytest.fixture
def program(tmp_path, monkeypatch):
    """Zastępczy Publikator, który tylko zapisuje, jak go uruchomiono."""
    d = tmp_path / "Publikator ą"
    d.mkdir()
    (d / "fake.py").write_text(FAKE, encoding="utf-8")
    monkeypatch.setenv("PUBLIKATOR_DATA", str(d))
    write(d)
    return d


def write(d, **changes):
    info = {"format": "studiohd-publikator", "version": 1, "command": [sys.executable, "fake.py"], "cwd": str(d)}
    (d / "program.json").write_text(json.dumps(info | changes), encoding="utf-8")


def started(d) -> dict:
    end = time.time() + 20
    while not (d / "start.json").exists():
        assert time.time() < end, "Publikator się nie uruchomił"
        time.sleep(0.02)
    return json.loads((d / "start.json").read_text())


def window(tmp_path):
    from studio_hd.ui.main_window import MainWindow
    w = MainWindow(settings=QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat),
                   library=AssetLibrary(tmp_path / "lib"))
    w.set_project(Project("T", [new_artboard_data("yt_thumb", master=True)]))
    return w


def make_episode(w, tmp_path):
    from studio_hd.core import folder_templates as F
    (tmp_path / "eps").mkdir()
    assert w.setup_episode({"template": F.BUILTIN_UID, "base": str(tmp_path / "eps"), "nr": 1, "title": ""})
    return tmp_path / "eps" / "Odcinek 001"


def test_command_needs_a_working_program(program):
    assert PB.command() == ([sys.executable, "fake.py"], str(program))
    for bad in ({"command": [str(program / "brak.exe")]}, {"cwd": str(program / "brak")}, {"format": "inny"},
                {"command": []}, {"command": "python"}, {"command": [1]}):
        write(program, **bad)
        assert PB.command() is None, bad
    (program / "program.json").write_text("{", encoding="utf-8")
    assert PB.command() is None
    (program / "program.json").unlink()
    assert PB.command() is None


def test_clean_env(monkeypatch, tmp_path):
    """Spakowane Studio-HD nie podsuwa Publikatorowi swoich bibliotek Qt."""
    own = tmp_path / "_internal"
    monkeypatch.setattr(sys, "_MEIPASS", str(own), raising=False)
    monkeypatch.setenv("PATH", os.pathsep.join([str(own), str(own / "PySide6"), str(tmp_path / "_internal2"), "C:\\x"]))
    for k in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "PYTHONPATH", "_PYI_ARCHIVE_FILE"):
        monkeypatch.setenv(k, "x")
    env = PB.clean_env()
    assert env["PATH"] == os.pathsep.join([str(tmp_path / "_internal2"), "C:\\x"])
    assert not {"QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "PYTHONPATH", "_PYI_ARCHIVE_FILE"} & set(env)


def test_button_hidden_without_publikator(qapp, tmp_path):
    w = window(tmp_path)
    make_episode(w, tmp_path)
    assert not w.a_publish.isVisible() and not w.publish_btn_action.isVisible()


def test_button_opens_episode(qapp, tmp_path, program):
    w = window(tmp_path)
    assert w.a_publish.isVisible() and w.publish_btn_action.isVisible() and not w.a_publish.isEnabled()
    root = make_episode(w, tmp_path)
    assert w.a_publish.isEnabled()
    w.a_publish.trigger()
    got = started(program)
    assert got["args"] == ["--episode", str(root)] and got["cwd"] == str(program)
    w.set_project(Project("Luzem", [new_artboard_data("yt_thumb", master=True)]))
    assert not w.a_publish.isEnabled()


def test_start_failure_is_shown(qapp, tmp_path, program, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown.append(a[2]))
    w = window(tmp_path)
    make_episode(w, tmp_path)
    write(program, command=[str(program / "fake.py")])           # plik jest, ale to nie program
    w.publish()
    assert len(shown) == 1 and not (program / "start.json").exists()


def test_button_after_export(qapp, tmp_path, program):
    """Po eksporcie: tylko gdy plik trafił do folderu odcinka."""
    from studio_hd.ui.publish import publish_button, sync_button
    w = window(tmp_path)
    b = publish_button(w.project, w)
    sync_button(b, w.project, [str(tmp_path / "film.mp4")])
    assert b.isHidden()                                          # projekt bez odcinka
    root = make_episode(w, tmp_path)
    sync_button(b, w.project, [str(tmp_path / "film.mp4")])
    assert b.isHidden()                                          # eksport poza odcinek
    sync_button(b, w.project, [str(tmp_path / "film.mp4"), str(root / "Film" / "film.mp4")])
    assert not b.isHidden()
    b.click()
    assert started(program)["args"] == ["--episode", str(root)]


def test_export_dialog_fits_the_button(qapp, tmp_path, program):
    from studio_hd.ui.video.export_dialog import VideoExportDialog
    from fractions import Fraction
    from studio_hd.video.timeline import Sequence
    w = window(tmp_path)
    root = make_episode(w, tmp_path)
    seq = Sequence("film", "Film", 1920, 1080, Fraction(60))
    d = VideoExportDialog(seq, w.project.media, "T", w.settings, w, project=w.project)
    d.setMinimumWidth(300)                                       # w testach nie ma motywu i przyciski są węższe
    d.resize(300, 500)
    d.show()
    assert d.b_publish.isHidden()
    d._on_finished(SimpleNamespace(path=str(root / "Film" / "f.mp4"), size=1, width=16, height=9, seconds=1, duration=1,
                                   encoder="libx264", lufs_in=None, gain_db=0))
    qapp.processEvents()
    for b in (d.b_folder, d.b_open, d.b_publish, d.b_export, d.b_close):
        assert b.isVisible() and b.width() >= b.sizeHint().width(), b.text()
