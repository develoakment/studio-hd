"""Połączenie z OBS-em: ustawienia skryptu, znaczniki obok nagrania, odcinki założone przez OBS i sam skrypt Lua
(na podstawionym API OBS – wymaga pakietu ``lupa``, bez niego te testy są pomijane)."""
from __future__ import annotations

import json
import os
import re
import sys
import time
from fractions import Fraction
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from studio_hd.core import folder_templates as F
from studio_hd.core import obs_bridge as OB
from studio_hd.core import obs_targets as OT
from studio_hd.video import edit
from studio_hd.video.timeline import TICKS_PER_SECOND, MediaPool, Sequence, s_to_ticks
from tests.media_samples import make_video

SEC = TICKS_PER_SECOND


@pytest.fixture(autouse=True)
def _polish():
    from studio_hd.i18n import set_language
    set_language("pl")
    yield


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("obs") / "gra.mp4", seconds=3, fps=30, size=(320, 180))


def _markers(media: Path, *marks: dict) -> None:
    OB.markers_file(media).write_text(json.dumps({"format": OB.MARKERS_FORMAT, "version": 1, "markers": list(marks)}),
                                      encoding="utf-8")


def _episode(base: Path, name: str, video, nr: int = 44, title: str = "", age: float = 60) -> Path:
    """Folder odcinka taki, jaki zostawia skrypt OBS."""
    root = base / name
    p = F.plan(F.builtin_template(), base, F.values_for(nr, "", F.builtin_template()))
    for f in p.folders:
        (root / f.name).mkdir(parents=True, exist_ok=True)
    (root / OB.EPISODE_FILE).write_text(json.dumps({
        "format": OB.EPISODE_FORMAT, "version": 1, "template": F.BUILTIN_UID, "nr": nr, "title": title,
        "date": "2026-12-22", "roles": p.roles}, ensure_ascii=False), encoding="utf-8")
    if video is not None:
        rec = root / "Nagrania" / f"{name}.mp4"
        rec.write_bytes(Path(video).read_bytes())
        os.utime(rec, (time.time() - age,) * 2)
    return root


# ---------------------------------------------------------------- ustawienia skryptu
def test_config_names_and_number_pattern(tmp_path):
    c = OB.build_config(OB.ObsSettings(True, str(tmp_path), F.BUILTIN_UID))
    assert c["episodes"] and c["base"] == tmp_path.as_posix()
    assert c["name"] == "Odcinek {nr}" and c["name_title"] == "Odcinek {nr} – {title}"      # separator znika w Pythonie
    assert c["number_pattern"] == "^%s*odcinek (%d+)" and c["digits"] == 3
    assert c["recordings"] == "Nagrania" and {"path": "Film"} in c["folders"] and c["roles"]["shorts"] == "Shorts"
    assert OB._lua_pattern("{data} S01.E{nr}") == "^%s*.- s01%.e(%d+)"
    assert OB._lua_pattern("{data} – {tytuł}") == ""                                        # wzór bez numeru
    assert not OB.build_config(OB.ObsSettings(True, "", F.BUILTIN_UID))["episodes"]          # bez folderu bazowego


def test_install_and_refresh(tmp_path):
    opts = OB.ObsSettings(True, str(tmp_path), F.BUILTIN_UID)
    OB.refresh(opts)
    assert not OB.obs_dir().exists()                          # bez instalacji nic nie powstaje
    p = OB.install_script(opts)
    assert p.read_bytes() == OB.bundled_script().read_bytes()
    cfg = OB.obs_dir() / OB.CONFIG_NAME
    assert json.loads(cfg.read_text(encoding="utf-8"))["base"] == tmp_path.as_posix()
    p.write_text("-- stara wersja", encoding="utf-8")
    OB.refresh(OB.ObsSettings(False, str(tmp_path), F.BUILTIN_UID))
    assert p.read_bytes() == OB.bundled_script().read_bytes()
    assert json.loads(cfg.read_text(encoding="utf-8"))["episodes"] is False


def test_settings_fall_back_to_start_dialog(tmp_path):
    s = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    assert OB.load_settings(s) == OB.ObsSettings(True, "", F.BUILTIN_UID, True)
    s.setValue("start/episode_base", "D:/A")
    assert OB.load_settings(s).base == "D:/A"
    s.setValue(OB.KEY_BASE, "D:/B")
    s.setValue(OB.KEY_TEMPLATE, "nie ma takiego")
    assert OB.load_settings(s).base == "D:/B" and OB.load_settings(s).template == F.BUILTIN_UID


# ---------------------------------------------------------------- znaczniki
def test_read_markers_ignores_broken_entries(tmp_path):
    v = tmp_path / "Odcinek 044.mkv"
    assert OB.read_markers(v) == []
    _markers(v, {"kind": "chapter", "time": 9.5}, {"kind": "marker", "time": 1.25}, {"kind": "highlight", "time": 3, "end": 5},
             {"kind": "highlight", "time": 6, "end": 2}, {"time": "x"}, {"time": -1}, {"kind": "??", "time": 7}, 5)
    assert [(m.kind, m.time, m.end) for m in OB.read_markers(v)] == [
        ("marker", 1.25, None), ("highlight", 3.0, 5.0), ("highlight", 6.0, None), ("marker", 7.0, None),
        ("chapter", 9.5, None)]
    OB.markers_file(v).write_text("{popsuty", encoding="utf-8")
    assert OB.read_markers(v) == []
    OB.markers_file(v).write_text('{"format": "inny", "markers": [{"time": 1}]}', encoding="utf-8")
    assert OB.read_markers(v) == []


def _with_chapters(src: Path, dst: Path, comment: str) -> Path:
    import av
    with av.open(str(src)) as i, av.open(str(dst), "w") as o:
        o.metadata["comment"] = comment
        o.set_chapters([{"id": n, "start": a, "end": b, "time_base": Fraction(1, 1000), "metadata": {"title": t}}
                        for n, (a, b, t) in enumerate([(0, 1000, "Start"), (1000, 2000, "Boss"),
                                                       (2000, 2900, "Unnamed 2"), (2900, 3000, "Dummy")])])
        v = i.streams.video[0]
        out = o.add_stream_from_template(v)
        for pkt in i.demux(v):
            if pkt.dts is not None:
                pkt.stream = out
                o.mux(pkt)
    return dst


def test_chapters_saved_by_obs_in_the_file(tmp_path, clip3):
    v = _with_chapters(clip3, tmp_path / "a.mp4", "OBS Studio (33.0.1)")
    assert [(m.kind, m.time, m.name) for m in OB.read_markers(v)] == [("chapter", 1.0, "Boss"),
                                                                     ("chapter", 2.0, "Unnamed 2")]
    assert OB.read_markers(_with_chapters(clip3, tmp_path / "b.mp4", "HandBrake")) == []     # cudzy film z rozdziałami
    _markers(v, {"kind": "marker", "time": 0.5})
    assert [m.time for m in OB.read_markers(v)] == [0.5]                                     # skrypt ma pierwszeństwo


def test_markers_follow_the_clip(clip3):
    pool = MediaPool()
    ref = pool.add(clip3)
    seq = Sequence.create("S", 320, 180, Fraction(30))
    clip = seq.insert_media(ref, at=10 * SEC, src_in=s_to_ticks(1.0), src_out=s_to_ticks(2.5))[0]
    marks = [OB.ObsMarker(0.5), OB.ObsMarker(1.5), OB.ObsMarker(2.0, 9.0, "highlight"), OB.ObsMarker(2.0, None, "chapter", "Boss"),
             OB.ObsMarker(2.6)]
    names = {"marker": "Znacznik {n}", "highlight": "Highlight {n}", "chapter": "Rozdział {n}"}
    assert edit.add_recording_markers(seq, clip, marks, names) == 3          # 0,5 s i 2,6 s są poza wstawionym fragmentem
    got = {m["name"]: m for m in seq.markers}
    assert got["Znacznik 1"]["time"] == s_to_ticks(10.5)
    assert (got["Highlight 1"]["time"], got["Highlight 1"]["end"]) == (11 * SEC, clip.end)   # koniec obcięty do klipu
    assert got["Boss"]["chapter"] and got["Boss"]["time"] == 11 * SEC
    assert edit.add_recording_markers(seq, clip, marks, names) == 0          # drugi raz nic się nie dubluje


def test_insert_recording_brings_markers_in_one_undo_step(qapp, tmp_path, clip3):
    from tests.test_ui import _window
    v = tmp_path / "Odcinek 044.mp4"
    v.write_bytes(Path(clip3).read_bytes())
    _markers(v, {"kind": "marker", "time": 1.0}, {"kind": "highlight", "time": 1.5, "end": 2.5})
    w = _window(tmp_path)
    w.set_mode("video")
    ws = w.video
    ws.ask_match = False
    said = []
    ws.status.connect(said.append)
    ws.insert_paths([str(v)], 0)
    assert [m["name"] for m in ws.seq.markers] == ["Znacznik 1", "Highlight 1"]
    assert any("znaczniki z OBS: 2" in t for t in said)
    ws.doc.undo_stack.undo()
    assert not ws.seq.markers and not any(t.clips for t in ws.seq.tracks)
    w.settings.setValue(OB.KEY_MARKERS, False)
    ws.insert_paths([str(v)], 0)
    assert not ws.seq.markers


# ---------------------------------------------------------------- odcinki
def test_pending_episodes(tmp_path, clip3):
    _episode(tmp_path, "Odcinek 043", clip3, 43)
    _episode(tmp_path, "Odcinek 044", clip3, 44, age=0)
    _episode(tmp_path, "Odcinek 045", None, 45)                               # nieudany start – nic nie nagrano
    done = _episode(tmp_path, "Odcinek 042", clip3, 42)
    (done / "Odcinek 042.shd").write_bytes(b"x")
    (tmp_path / "Odcinek 041").mkdir()
    eps = OB.pending_episodes(tmp_path)
    assert [(e.name, e.nr, e.busy) for e in eps] == [("Odcinek 044", 44, True), ("Odcinek 043", 43, False)]
    assert OB.pending_episodes(tmp_path / "brak") == [] and OB.pending_episodes("") == []
    OB.mark_done(tmp_path / "Odcinek 043")
    assert [e.name for e in OB.pending_episodes(tmp_path)] == ["Odcinek 044"]


def test_recordings_order_and_remux_pair(tmp_path):
    for n in ("Odcinek 044 (10).mkv", "Odcinek 044 (2).mkv", "Odcinek 044.mkv", "Odcinek 044.mp4", "notatki.txt"):
        (tmp_path / n).write_bytes(b"")
    assert [p.name for p in OB.episode_recordings(tmp_path)] == ["Odcinek 044.mp4", "Odcinek 044 (2).mkv",
                                                                "Odcinek 044 (10).mkv"]


def test_claim_adds_title_or_keeps_folder(tmp_path, clip3):
    root = _episode(tmp_path, "Odcinek 044", clip3)
    ep = OB.read_episode(root)
    (tmp_path / "Odcinek 044 – Zajęty").mkdir()
    assert OB.claim(ep, "Zajęty").root == root                                # taki folder już jest
    plan = OB.claim(ep, "Boss: finał")
    assert plan.root.name == "Odcinek 044 – Boss_ finał" and plan.root.is_dir() and not root.exists()
    assert plan.project.name == "Odcinek 044 – Boss_ finał.shd" and plan.roles["film"] == "Film"
    assert [p.is_file() for p in OB.recordings_after(ep, plan)] == [True]


def test_project_from_obs_episode(qapp, tmp_path, clip3):
    from studio_hd.core.project import Project
    from tests.test_ui import _window
    base = tmp_path / "seria"
    root = _episode(base, "Odcinek 044", clip3)
    _markers(root / "Nagrania" / "Odcinek 044.mp4", {"kind": "marker", "time": 1.0})
    w = _window(tmp_path)
    w.settings.setValue("start/episode_base", str(base))
    w.check_obs_episodes()
    assert not w.obs_btn.isHidden() and w.obs_btn.text() == "Odcinek 044"
    assert w._start_action("obs_episode", {"root": str(root), "title": "Boss"})
    new = base / "Odcinek 044 – Boss"
    assert Path(w.project.path) == new / "Odcinek 044 – Boss.shd" and Path(w.project.path).is_file()
    assert w.project.folder("shorts") == new / "Shorts"
    seq = w.video.seq
    assert (seq.width, seq.height) == (320, 180) and len(seq.markers) == 1     # „Dopasuj do nagrania”
    p = Project.load(w.project.path)
    assert len(p.sequences[0].markers) == 1 and any(t.clips for t in p.sequences[0].tracks)
    assert not (new / OB.EPISODE_FILE).exists() and w.obs_btn.isHidden()
    assert F.next_number(base, F.builtin_template()) == 45


def test_dialogs_and_settings_page(qapp, tmp_path, clip3):
    from studio_hd.ui.dialogs import StartDialog
    from studio_hd.ui.obs_episodes import ObsEpisodesDialog
    from studio_hd.ui.settings_dialog import SettingsDialog
    from tests.test_ui import _all_buttons_without_tip, _window
    base = tmp_path / "seria"
    w = _window(tmp_path)
    w.settings.setValue("start/episode_base", str(base))
    assert StartDialog([], [], w, settings=w.settings).obs_bar is None
    _episode(base, "Odcinek 043", clip3, 43)
    _episode(base, "Odcinek 044", clip3, 44, age=0)
    start = StartDialog([], [], w, settings=w.settings)
    assert start.obs_bar is not None
    d = ObsEpisodesDialog(w.settings, w)
    assert d.list.count() == 2 and d.current().name == "Odcinek 043"           # 044 się jeszcze nagrywa
    d.title.setText("Boss")
    assert d.preview.text().endswith("Odcinek 043 – Boss")
    assert d.value() == {"root": str(base / "Odcinek 043"), "title": "Boss"}
    s = SettingsDialog(w.settings, w)
    page = s.page("obs")
    assert not page.b_copy.isEnabled() and page.preview.text().endswith(str(Path("Odcinek 045/Nagrania/Odcinek 045")))
    page.install()
    assert OB.installed() and page.b_copy.isEnabled()
    page.episodes.setChecked(False)
    s.apply()
    assert not OB.load_settings(w.settings).episodes
    assert json.loads((OB.obs_dir() / OB.CONFIG_NAME).read_text(encoding="utf-8"))["episodes"] is False
    assert not ObsEpisodesDialog(w.settings, w).episodes
    for x in (d, start, s):
        assert not _all_buttons_without_tip(x)


# ---------------------------------------------------------------- projekty do nagrywania
def _shd(path: Path, age: float, folders: dict | None = None) -> Path:
    import zipfile
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps({"folders": folders or {}}))
    os.utime(path, (time.time() - age,) * 2)
    return path


def _old(root: Path, age: float) -> Path:
    for p in (root / OB.EPISODE_FILE, root / "Nagrania", root):
        if p.exists():
            os.utime(p, (time.time() - age,) * 2)
    return root


def test_record_targets_list_every_project(tmp_path):
    base, docs = tmp_path / "seria", tmp_path / "Dokumenty"
    _old(_episode(base, "Odcinek 044", None), 50)
    _shd(base / "Odcinek 043" / "Odcinek 043.shd", 300, {"recordings": "Surowe"})
    (base / "Muzyka").mkdir()                                                   # zwykły folder – nie projekt
    a, b = _shd(docs / "Isaac 7.shd", 100), _shd(docs / "Isaac 6.shd", 200)
    (docs / "notatki.txt").write_text("x")
    opts = OB.ObsSettings(True, str(base), F.BUILTIN_UID)
    got = OT.record_targets(opts, [str(a), str(docs / "skasowany.shd")])
    assert [t.name for t in got] == ["Odcinek 044", "Isaac 7", "Isaac 6", "Odcinek 043"]      # Isaac 6 – sąsiad
    assert [t.name for t in OT.record_targets(opts, [str(a)], (OT._norm(b), time.time()))][0] == "Isaac 6"
    by = {t.name: OT.build_choice(t, opts) for t in got}
    assert by["Isaac 7"] == {"format": OT.CHOICE_FORMAT, "version": 1, "dir": docs.as_posix(), "name": "Isaac 7",
                             "root": docs.as_posix(), "nr": -1, "project": a.as_posix()}
    e = by["Odcinek 043"]
    assert (e["dir"], e["name"], e["nr"]) == ((base / "Odcinek 043/Surowe").as_posix(), "Odcinek 043", 43)
    e = by["Odcinek 044"]
    assert (e["dir"], e["project"]) == ((base / "Odcinek 044/Nagrania").as_posix(), "")
    assert OT.record_targets(OB.ObsSettings(True, "", F.BUILTIN_UID)) == []


def test_new_recordings_of_a_project(tmp_path):
    p = _shd(tmp_path / "Isaac 7.shd", 100)
    for n, project in (("Isaac 7", str(p)), ("Isaac 7 (2)", "C:/inny/isaac 7.shd"), ("Isaac 8", "C:/x/Isaac 8.shd"),
                       ("Luzem", None), ("Trwa", str(p))):
        v = tmp_path / f"{n}.mkv"
        v.write_bytes(b"x")
        if n != "Trwa":
            os.utime(v, (time.time() - 60,) * 2)
        info = {"format": OB.MARKERS_FORMAT, "version": 1, "markers": [{"kind": "marker", "time": 1}] if n == "Isaac 7" else []}
        OB.markers_file(v).write_text(json.dumps(info | ({"project": project} if project else {})), encoding="utf-8")
    names = lambda *known: [x.name for x in OT.new_recordings(p, None, known)]                  # noqa: E731
    assert names() == ["Isaac 7.mkv", "Isaac 7 (2).mkv"]
    assert names(str(tmp_path / "Isaac 7.mp4")) == ["Isaac 7 (2).mkv"]          # remuks tego samego nagrania
    OT.mark_added(tmp_path / "Isaac 7.mkv")
    OT.mark_added(tmp_path / "Isaac 7 (2).mkv")
    assert names() == [] and len(OB.read_markers(tmp_path / "Isaac 7.mkv")) == 1                # znaczniki zostają
    assert not OB.markers_file(tmp_path / "Isaac 7 (2).mkv").exists()           # sam wpis – plik zbędny


def test_pick_dialog(qapp, tmp_path):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest
    from studio_hd.ui import obs_picker as P
    from tests.test_ui import _all_buttons_without_tip
    s = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    assert P.run(s) == OT.PICK_EMPTY                                            # nie ma czego wybierać – bez okna
    docs = tmp_path / "Sezon 7"
    a = _shd(docs / "Isaac 7.shd", 100)
    _shd(docs / "Isaac 6 test.shd", 200)
    s.setValue("recent", json.dumps([str(a)]))
    s.setValue(OT.KEY_LAST, "popsute")
    d = P.PickDialog(P.targets(s))
    d.show()
    assert d.current().name == "Isaac 7" and d.b_ok.isEnabled()                 # Enter od razu – ostatnio używany
    QTest.keyClick(d.search, Qt.Key.Key_Down)
    assert d.current().name == "Isaac 6 test"
    d.search.setText("isaac 7")                                                 # 7 jest też w folderze „Isaac 6 test”
    assert d.current().name == "Isaac 7" and len(d._visible()) == 1
    d.search.setText("sezon")
    assert len(d._visible()) == 2                                               # żadna nazwa nie pasuje – folder
    d.search.setText("nie ma")
    assert d.current() is None and not d.b_ok.isEnabled()
    d.accept()
    assert d.isVisible()                                                        # nic nie wybrano – okno zostaje
    d.search.clear()
    for key, text in ((Qt.Key.Key_W, "w"), (Qt.Key.Key_Return, "\r")):          # klawisz przytrzymany w grze
        qapp.sendEvent(d.search, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text, True))
    assert d.search.text() == "" and d.isVisible()
    QTest.keyClick(d.search, Qt.Key.Key_Return)
    assert not d.isVisible() and d.result() == 1
    assert not _all_buttons_without_tip(d)


def test_picker_writes_choice(qapp, tmp_path, monkeypatch):
    from studio_hd.ui import obs_picker as P
    s = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    a = _shd(tmp_path / "Isaac 7.shd", 100)
    s.setValue("recent", json.dumps([str(a)]))
    monkeypatch.setattr(P.PickDialog, "exec", lambda self: 0)
    assert P.run(s) == OT.PICK_CANCEL and not (OB.obs_dir() / OT.CHOICE_NAME).exists()
    monkeypatch.setattr(P.PickDialog, "exec", lambda self: 1)
    assert P.run(s) == OT.PICK_OK
    assert json.loads((OB.obs_dir() / OT.CHOICE_NAME).read_text(encoding="utf-8"))["project"] == a.as_posix()
    assert json.loads(s.value(OT.KEY_LAST))[0] == OT._norm(a)


def test_recording_added_to_open_project(qapp, tmp_path, clip3):
    """Nagranie dołożone w OBS do projektu: przycisk na pasku stanu wstawia je na koniec osi, ze znacznikami."""
    from tests.test_ui import _window
    w = _window(tmp_path)
    w.set_mode("video")
    ws = w.video
    ws.ask_match = False
    if ws.seq is None:
        ws.new_sequence(values=("S", 320, 180, Fraction(30)))
    ws.insert_paths([clip3], 0)
    w.project.path = str(tmp_path / "Isaac 7.shd")
    assert w.save()
    w.check_obs_episodes()
    assert w.obs_add_btn.isHidden()
    v = tmp_path / "Isaac 7.mp4"
    v.write_bytes(Path(clip3).read_bytes() + b"\0" * 8)                         # inny plik niż ten z osi
    os.utime(v, (time.time() - 60,) * 2)
    OB.markers_file(v).write_text(json.dumps({"format": OB.MARKERS_FORMAT, "version": 1, "project": w.project.path,
                                              "markers": [{"kind": "marker", "time": 1.0}]}), encoding="utf-8")
    end = ws.seq.duration
    w.check_obs_episodes()
    assert not w.obs_add_btn.isHidden() and w.obs_add_btn.text() == "Wstaw: Isaac 7"
    w.obs_add_btn.click()
    assert any(c.start == end for t in ws.seq.tracks for c in t.clips) and ws.seq.duration > end
    assert [m["time"] for m in ws.seq.markers] == [end + SEC]
    assert w.obs_add_btn.isHidden() and "project" not in json.loads(OB.markers_file(v).read_text(encoding="utf-8"))
    w.project.mark_saved()


# ---------------------------------------------------------------- skrypt Lua
class FakeObs:
    """Tyle API OBS, ile używa skrypt. Zegar, licznik klatek i konfigurację ustawia test."""
    LOG_INFO, LOG_WARNING = 300, 200
    OBS_FRONTEND_EVENT_RECORDING_STARTING, OBS_FRONTEND_EVENT_RECORDING_STARTED = 4, 5
    OBS_FRONTEND_EVENT_RECORDING_STOPPED, OBS_FRONTEND_EVENT_RECORDING_PAUSED = 7, 27
    OBS_FRONTEND_EVENT_RECORDING_UNPAUSED = 28
    OBS_COMBO_TYPE_LIST = OBS_COMBO_FORMAT_STRING = OBS_TEXT_DEFAULT = OBS_TEXT_INFO = 1

    def __init__(self, lua, videos: Path):
        self.lua, self.now, self.frames, self.output, self.logs = lua, 5_000_000_000_000, 0, {}, []
        self.config = {("AdvOut", "RecFilePath"): videos.as_posix(), ("Output", "FilenameFormatting"): "%CCYY-%MM-%DD"}
        self.keys, self.on_event, self.on_split = {}, None, None
        self.active, self.on_start, self.timers = False, None, {}

    # dane (obs_data) = słowniki Pythona
    def obs_data_create(self): return {}
    def obs_data_create_from_json_file(self, p): return json.loads(Path(p).read_text(encoding="utf-8"))
    def obs_data_save_json(self, d, p):
        Path(p).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return True
    def _set(self, d, k, v): d[k] = v
    obs_data_set_string = obs_data_set_double = obs_data_set_obj = obs_data_set_array = _set
    def obs_data_set_int(self, d, k, v): d[k] = int(v)
    def obs_data_set_default_string(self, d, k, v): d.setdefault(k, v)
    def obs_data_get_string(self, d, k): return d.get(k, "")
    def obs_data_get_int(self, d, k): return d.get(k, 0)
    def obs_data_get_double(self, d, k): return d.get(k, 0.0)
    def obs_data_get_bool(self, d, k): return bool(d.get(k))
    def obs_data_get_array(self, d, k): return d.get(k)
    obs_data_get_obj = obs_data_get_array
    def obs_data_has_user_value(self, d, k): return k in d
    def obs_data_release(self, _d): pass
    obs_data_array_release = obs_output_release = obs_data_release
    def obs_data_array_create(self): return []
    def obs_data_array_count(self, a): return len(a)
    def obs_data_array_item(self, a, i): return a[int(i)]
    def obs_data_array_push_back(self, a, d): a.append(d)

    # pliki
    def os_file_exists(self, p): return Path(p).exists()
    def os_mkdirs(self, p):
        Path(p).mkdir(parents=True, exist_ok=True)
        return 0
    def os_opendir(self, p): return iter(sorted(Path(p).iterdir())) if Path(p).is_dir() else None
    def os_readdir(self, d):
        e = next(d, None)
        return self.lua.table(d_name=e.name, directory=e.is_dir()) if e is not None else None
    def os_closedir(self, _d): pass

    # konfiguracja profilu
    def obs_frontend_get_profile_config(self): return self.config
    def config_has_user_value(self, c, s, k): return (s, k) in c
    def config_get_string(self, c, s, k): return c.get((s, k))
    def config_set_string(self, c, s, k, v): c[(s, k)] = v
    def config_remove_value(self, c, s, k): c.pop((s, k), None)

    # nagrywanie
    def obs_get_video_frame_time(self): return self.now
    def obs_video_info(self): return self.lua.table(fps_num=60, fps_den=1)
    def obs_get_video_info(self, _o): return True
    def obs_frontend_recording_active(self): return self.active
    def obs_frontend_recording_start(self): self.on_start()

    # okno skryptu
    def obs_properties_create(self): return {}
    def obs_properties_add_button(self, p, name, text, fn): p[name] = {"text": text, "fn": fn}
    def obs_properties_add_text(self, p, name, text, _kind): p[name] = {"text": text}
    def obs_properties_add_list(self, p, name, text, *_a): return p.setdefault(name, {"text": text})
    def obs_property_list_add_string(self, *_a): pass
    def obs_properties_get(self, p, name): return p[name]
    def obs_property_set_description(self, prop, text): prop["text"] = text
    def obs_frontend_get_recording_output(self): return self.output
    def obs_output_get_settings(self, o): return o
    def obs_output_get_total_frames(self, _o): return self.frames
    def obs_output_get_signal_handler(self, _o): return "sh"
    def signal_handler_connect(self, _sh, _name, fn): self.on_split = fn
    def signal_handler_disconnect(self, *_a): self.on_split = None
    def calldata_string(self, cd, _k): return cd
    def obs_frontend_add_event_callback(self, fn): self.on_event = fn
    def timer_add(self, fn, ms): self.timers[ms] = fn
    def timer_remove(self, _fn): self.timers.pop(100, None)
    def script_log(self, _lv, t): self.logs.append(t)
    def obs_hotkey_register_frontend(self, name, _desc, fn):
        self.keys[name] = fn
        return len(self.keys)
    def obs_hotkey_load(self, *_a): pass


class Obs:
    """Skrypt uruchomiony na ``FakeObs`` + skróty do kolejnych kroków nagrywania."""

    def __init__(self, tmp_path, opts: OB.ObsSettings, picker: dict | None = None, **settings):
        lupa = pytest.importorskip("lupa.luajit21")          # OBS ma wbudowany LuaJIT (składnia Lua 5.1)
        path = OB.install_script(opts)
        cfg = path.with_name(OB.CONFIG_NAME)                 # bez ``picker`` okna nie da się uruchomić
        none = {"exe": (tmp_path / "nie ma.exe").as_posix(), "args": "", "cwd": tmp_path.as_posix()}
        cfg.write_text(json.dumps(json.loads(cfg.read_text(encoding="utf-8")) | {"picker": picker or none}), encoding="utf-8")
        self.videos = tmp_path / "Wideo"
        self.videos.mkdir(exist_ok=True)
        lua = lupa.LuaRuntime(unpack_returned_tuples=True, encoding="utf-8")
        self.api = FakeObs(lua, self.videos)
        members = {k: getattr(self.api, k) for k in dir(FakeObs) if not k.startswith("_")}
        if os.environ.get("STUDIOHD_LUAJIT") != "1":        # kompilator przerywa próby wyjątkiem, który faulthandler
            lua.execute("jit.off()")                        # pokazuje jako „Windows fatal exception 0xe24c4a02”
        g = lua.globals()
        g.obslua = lua.table_from(members)
        g.script_path = lambda: path.parent.as_posix() + "/"
        lua.execute(path.read_text(encoding="utf-8"))
        self.api.on_start = self.start
        self.lua = g
        self.settings = dict({"mode": "each", "title": ""}, **settings)
        g.script_update(self.settings)
        g.script_load(self.settings)

    def click(self, button: str) -> str:
        """Kliknięcie przycisku w oknie skryptu → tekst stanu pod przyciskami."""
        p = self.lua.script_properties()
        assert p[button]["fn"](p, p[button]) is True
        return p["status"]["text"]

    def wait_for_picker(self):
        """Czasomierz skryptu aż do zamknięcia okna wyboru."""
        end = time.time() + 20
        while 100 in self.api.timers and time.time() < end:
            self.api.timers[100]()
            time.sleep(0.01)
        assert 100 not in self.api.timers

    def stop(self) -> Path:
        self.wait(5)
        self.api.active = False
        self.event("STOPPED")
        return Path(self.api.output["path"])

    def event(self, name):
        self.api.on_event(getattr(self.api, "OBS_FRONTEND_EVENT_RECORDING_" + name))
        assert not [t for t in self.api.logs if "[string" in t]                 # skrypt sam łapie swoje błędy (pcall)

    def start(self) -> Path:
        self.event("STARTING")
        c = self.api.config
        name = c[("Output", "FilenameFormatting")].replace("%CCYY-%MM-%DD", "2026-12-22")
        folder, n = Path(c[("AdvOut", "RecFilePath")]), 1
        p = folder / f"{name}.mkv"
        while p.exists():                                  # jak FindBestFilename w OBS
            n += 1
            p = folder / f"{name} ({n}).mkv"
        p.write_bytes(b"x")
        self.api.output, self.api.active = {"path": p.as_posix()}, True
        self.event("STARTED")
        return p

    def wait(self, s: float):
        self.api.now += int(s * 1e9)

    def key(self, kind: str):
        self.api.keys["studiohd_" + kind](True)
        self.api.keys["studiohd_" + kind](False)

    def record(self) -> Path:
        self.start()
        return self.stop()


@pytest.fixture
def base(tmp_path):
    b = tmp_path / "Seria – ąę"
    for n in ("Odcinek 042", "ODCINEK 43 – Boss", "Odcinek x", "Inne 99"):
        (b / n).mkdir(parents=True)
    return b


def test_lua_creates_next_episode_and_restores_obs(tmp_path, base):
    o = Obs(tmp_path, OB.ObsSettings(True, str(base), F.BUILTIN_UID))
    before = dict(o.api.config)
    p = o.record()
    assert p == base / "Odcinek 044" / "Nagrania" / "Odcinek 044.mkv"
    assert o.api.config == before                                               # ustawienia OBS wracają
    os.utime(p, (time.time() - 60,) * 2)
    ep = OB.pending_episodes(base)[0]
    assert (ep.nr, ep.template, ep.recordings) == (44, F.BUILTIN_UID, [p])
    assert ep.roles == F.builtin_template().roles()
    assert sorted(x.name for x in (base / "Odcinek 044").iterdir() if x.is_dir()) == sorted(
        f["path"] for f in F.builtin_template().folders)
    assert o.record().parent.parent.name == "Odcinek 045"
    p2 = base / "Odcinek 045" / "Nagrania" / "Odcinek 045.mkv"
    p2.unlink()                                                                 # skasowane – numer wraca
    assert o.record() == p2


def test_lua_title_and_same_episode_mode(tmp_path, base):
    o = Obs(tmp_path, OB.ObsSettings(True, str(base), F.BUILTIN_UID), title="Finał: 100%?")
    p = o.record()
    assert p.parent.parent.name == "Odcinek 044 – Finał_ 100%_" and o.settings["title"] == ""
    assert p.name == "Odcinek 044 – Finał_ 100%%_.mkv"                          # %% – OBS zapisze jeden znak %
    assert o.record().parent.parent.name == "Odcinek 045"                       # tytuł był jednorazowy
    o = Obs(tmp_path, OB.ObsSettings(True, str(base), F.BUILTIN_UID), mode="same")
    a, b = o.record(), o.record()
    assert a.parent == b.parent and b.name == "Odcinek 046 (2).mkv"


@pytest.mark.parametrize("case", ["off", "disabled", "no_base"])
def test_lua_records_as_before_without_episode(tmp_path, base, case):
    opts = OB.ObsSettings(case != "disabled", str(base if case != "no_base" else base / "brak"), F.BUILTIN_UID)
    o = Obs(tmp_path, opts, mode="off" if case == "off" else "each")
    p = o.start()
    assert p == o.videos / "2026-12-22.mkv" and not list(base.glob("*044*"))
    o.wait(2)
    o.key("marker")
    assert [m.time for m in OB.read_markers(p)] == [2.0]                        # znaczniki działają i tak


def test_lua_record_buttons_and_keys(tmp_path, base):
    opts = OB.ObsSettings(True, str(base), F.BUILTIN_UID)
    o = Obs(tmp_path, opts)
    status = lambda: o.lua.script_properties()["status"]["text"]          # noqa: E731
    assert status() == "Nowy odcinek: Odcinek 044\n" + base.as_posix()
    now = "Nagrywanie do: " + (base / "Odcinek 044" / "Nagrania").as_posix()
    assert o.click("record_new") == now and o.click("record_new") == now         # już nagrywa – drugi raz nic nie robi
    assert o.stop().name == "Odcinek 044.mkv"
    assert status().startswith("Nowy odcinek: Odcinek 045\n")
    before = dict(o.api.config)
    o = Obs(tmp_path, opts, title="Finał")                                       # po ponownym uruchomieniu OBS
    o.key("record_last")
    assert o.stop() == base / "Odcinek 044" / "Nagrania" / "Odcinek 044 (2).mkv" and o.api.config == before
    assert o.settings["title"] == "Finał"                                        # tytuł czeka na nowy odcinek
    o.key("record_new")
    assert o.stop().name == "Odcinek 045 – Finał.mkv" and o.settings["title"] == ""
    assert o.record().name == "Odcinek 046.mkv"                                  # zwykły start – według trybu
    assert not (base / "Odcinek 047").exists()


def test_lua_record_buttons_win_over_mode(tmp_path, base):
    opts = OB.ObsSettings(True, str(base), F.BUILTIN_UID)
    o = Obs(tmp_path, opts, mode="same")
    o.record()
    o.click("record_new")
    assert o.stop().name == "Odcinek 045.mkv" and o.record().name == "Odcinek 045 (2).mkv"
    o = Obs(tmp_path, opts, mode="off")
    o.click("record_last")
    assert o.stop().name == "Odcinek 045 (3).mkv" and o.record().parent == o.videos
    # start odrzucony przez OBS (np. brak miejsca): po chwili zwykły start nie trafia już do odcinka
    o.api.on_start = lambda: None
    o.click("record_new")
    o.wait(11)
    assert o.record().parent == o.videos


def test_lua_record_into_folder_made_elsewhere(tmp_path, base):
    """Ostatni folder założony ręcznie: bez projektu dostaje opis (Studio-HD go wykryje), z projektem – nie."""
    opts = OB.ObsSettings(True, str(base), F.BUILTIN_UID)
    o = Obs(tmp_path, opts)
    o.click("record_last")
    root = base / "ODCINEK 43 – Boss"
    p = o.stop()
    assert p == root / "Nagrania" / "ODCINEK 43 – Boss.mkv"
    os.utime(p, (time.time() - 60,) * 2)
    ep = OB.pending_episodes(base)[0]
    assert (ep.root, ep.nr, ep.title) == (root, 43, "") and OB.claim(ep).root == root
    OB.mark_done(root)
    (root / "Boss.shd").write_bytes(b"x")
    o.click("record_last")
    p = o.stop()
    assert p.name == "ODCINEK 43 – Boss (2).mkv" and not (root / OB.EPISODE_FILE).exists()
    os.utime(p, (time.time() - 60,) * 2)
    assert OT.new_recordings(root / "Boss.shd", root / "Nagrania") == [p]        # projekt już jest – to dogrywka
    empty = tmp_path / "pusta"
    empty.mkdir()
    o = Obs(tmp_path, OB.ObsSettings(True, str(empty), F.BUILTIN_UID))
    o.click("record_last")                                                       # nie ma ostatniego – zakłada pierwszy
    assert o.stop().name == "Odcinek 001.mkv"


def test_lua_last_episode_without_numbers(tmp_path, base):
    F.save_template(F.FolderTemplate(uid="bez_nr", name="Data", folder_pattern="{data}", project_pattern="{data}",
                                     folders=F.builtin_template().folders))
    try:
        o = Obs(tmp_path, OB.ObsSettings(True, str(base), "bez_nr"))
    finally:
        F.delete_template("bez_nr")
    first = o.record()
    (base / "zzz").mkdir()
    o.click("record_last")
    assert o.stop() == first.with_name(first.stem + " (2).mkv")


def _fake_picker(tmp_path, code: int, choice: dict | None = None) -> dict:
    """Proces udający okno wyboru: zapisuje wybór i kończy się podanym kodem."""
    f = tmp_path / "okno ąę.py"
    out = OB.obs_dir() / OT.CHOICE_NAME
    f.write_text(f"import json, sys\nassert sys.argv[1:] == ['--obs-pick']\nchoice = {choice!r}\n"
                 f"if choice: open({str(out)!r}, 'w', encoding='utf-8').write(json.dumps(choice, ensure_ascii=False))\n"
                 f"sys.exit({code})\n", encoding="utf-8")
    return {"exe": Path(sys.executable).as_posix(), "args": f'"{f.as_posix()}" --obs-pick', "cwd": tmp_path.as_posix()}


def test_lua_records_into_chosen_project(tmp_path, base):
    opts = OB.ObsSettings(True, str(base), F.BUILTIN_UID)
    project = _shd(tmp_path / "Dokumenty ąę" / "Isaac 7.shd", 100)
    choice = OT.build_choice(OT.RecordTarget("Isaac 7", project.parent, project), opts)
    o = Obs(tmp_path, opts, _fake_picker(tmp_path, OT.PICK_OK, choice), mode="off")
    before = dict(o.api.config)
    for click in (False, True):
        if click:
            assert o.click("record_last") == "Wybierz projekt w oknie Studio-HD."
        else:
            o.key("record_last")
        o.key("record_last")                                                    # okno już jest – drugie się nie otwiera
        assert not o.api.active
        o.wait_for_picker()
        p = o.stop()
        assert p == project.parent / ("Isaac 7 (2).mkv" if click else "Isaac 7.mkv") and o.api.config == before
        os.utime(p, (time.time() - 60,) * 2)
    assert [x.name for x in OT.new_recordings(project)] == ["Isaac 7.mkv", "Isaac 7 (2).mkv"]     # także bez znaczników
    assert not (project.parent / OB.EPISODE_FILE).exists()
    p = o.record()                                                              # zwykły start – dalej po staremu
    assert p.parent == o.videos and not OB.markers_file(p).exists()


def test_lua_records_into_chosen_episode(tmp_path, base):
    opts = OB.ObsSettings(True, str(base), F.BUILTIN_UID)
    t = next(t for t in OT.record_targets(opts) if t.nr == 42)
    o = Obs(tmp_path, opts, _fake_picker(tmp_path, OT.PICK_OK, OT.build_choice(t, opts)))
    o.key("record_last")
    o.wait_for_picker()
    p = o.stop()
    assert p == base / "Odcinek 042" / "Nagrania" / "Odcinek 042.mkv"           # starszy odcinek, nie ostatni
    os.utime(p, (time.time() - 60,) * 2)
    assert [e.nr for e in OB.pending_episodes(base)] == [42]


def test_lua_picker_cancelled_empty_or_broken(tmp_path, base):
    opts = OB.ObsSettings(True, str(base), F.BUILTIN_UID)
    o = Obs(tmp_path, opts, _fake_picker(tmp_path, OT.PICK_CANCEL))
    o.key("record_last")
    o.wait_for_picker()
    assert not o.api.active and not o.api.output                                # rezygnacja – nic się nie nagrywa
    o = Obs(tmp_path, opts, _fake_picker(tmp_path, OT.PICK_EMPTY))
    o.key("record_last")
    o.wait_for_picker()
    assert o.stop().name == "Odcinek 044.mkv"
    o = Obs(tmp_path, opts, _fake_picker(tmp_path, 1))                          # okno padło – nagranie i tak rusza
    o.key("record_last")
    o.wait_for_picker()
    assert o.stop().name == "Odcinek 044 (2).mkv" and any("exit code 1" in t for t in o.api.logs)


def test_lua_markers_with_pause(tmp_path, base):
    o = Obs(tmp_path, OB.ObsSettings(True, str(base), F.BUILTIN_UID))
    o.key("marker")                                                             # bez nagrywania – nic
    p = o.start()
    o.wait(10)
    o.key("marker")
    o.wait(2)
    o.key("highlight")
    o.wait(3)
    o.event("PAUSED")
    o.wait(60)
    o.key("chapter")                                                            # w pauzie – chwila zatrzymania
    o.event("UNPAUSED")
    o.wait(1.5)
    o.key("highlight")
    o.wait(1)
    o.key("highlight")                                                          # bez końca do końca nagrania
    o.event("STOPPED")
    assert [(m.kind, m.time, m.end) for m in OB.read_markers(p)] == [
        ("marker", 10.0, None), ("highlight", 12.0, 16.5), ("chapter", 15.0, None), ("highlight", 17.5, None)]


def test_lua_split_file_moves_markers(tmp_path, base):
    o = Obs(tmp_path, OB.ObsSettings(True, str(base), F.BUILTIN_UID))
    p = o.start()
    o.wait(8)
    o.key("marker")
    o.key("highlight")
    o.wait(2.4)
    o.key("chapter")                                 # 10,4 s – koder jest dopiero przy 10,0 s
    o.wait(0.1)
    o.api.frames = 600                               # podział po 600 klatkach = 10,0 s
    p2 = p.with_name("Odcinek 044 (2).mkv")
    o.api.on_split(p2.as_posix())
    o.wait(4.5)
    o.key("highlight")                               # 15,0 s nagrania = 5,0 s drugiego pliku
    o.event("STOPPED")
    assert [(m.kind, m.time, m.end) for m in OB.read_markers(p)] == [("marker", 8.0, None), ("highlight", 8.0, 10.0)]
    assert [(m.kind, m.time, m.end) for m in OB.read_markers(p2)] == [("highlight", 0.0, 5.0), ("chapter", 0.4, None)]


def test_lua_texts_have_both_languages():
    src = OB.bundled_script().read_text(encoding="utf-8")
    pl, en = (set(re.findall(r"^        (\w+) = ", src.split(f"    {k} = {{")[1].split("    },")[0], re.M)) for k in ("pl", "en"))
    assert pl == en and len(pl) > 10
