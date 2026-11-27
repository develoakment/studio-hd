"""Etap 13: okno startowe w dwóch krokach (tryb → format), start w wybranym trybie, tryb zapisany w projekcie."""
from __future__ import annotations

import json
import zipfile
from fractions import Fraction

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest


def tr(text):
    from studio_hd.i18n import tr as _tr                  # inne testy (selftest) potrafią zostawić język „en”
    return _tr(text)


def _settings(tmp_path, **values):
    s = QSettings(str(tmp_path / "start.ini"), QSettings.Format.IniFormat)
    for k, v in values.items():
        s.setValue(k.replace("__", "/"), v)
    return s


def _dialog(tmp_path, recent=(), autosaves=(), **settings):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.ui.dialogs import StartDialog
    return StartDialog(list(recent), list(autosaves), None, settings=_settings(tmp_path, **settings))


class _FakeDialog:
    """Zastępuje StartDialog w MainWindow.start (exec() okna modalnego w testach wisi)."""
    results: list = []
    created: list = []

    def __init__(self, recent, autosaves, parent=None, settings=None, modes=None):
        _FakeDialog.created.append({"parent": parent, "modes": modes})
        self.action, self.payload = _FakeDialog.results.pop(0) if _FakeDialog.results else (None, None)

    def exec(self):
        return 1 if self.action else 0


# ---------------------------------------------------------------- okno
def test_video_card_goes_to_video_step_and_back(qapp, tmp_path):
    d = _dialog(tmp_path)
    assert d.step == "mode" and d.stack.currentWidget() is d.pages["mode"]
    QTest.mouseClick(d.mode_cards["video"], Qt.MouseButton.LeftButton)
    assert d.step == "video" and d.stack.currentWidget() is d.pages["video"]
    assert d.settings.value("start/mode") == "video"
    d.back()
    assert d.step == "mode"
    d.choose_mode("video")
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    d.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    # Esc w kroku 2 = Wstecz, okno zostaje
    assert d.step == "mode" and d.action is None and d.result() == 0
    d.deleteLater()


def test_video_preset_payload(qapp, tmp_path):
    from studio_hd.video.formats import SEQ_PRESETS
    d = _dialog(tmp_path)
    d.choose_mode("video")
    i = next(n for n, p in enumerate(SEQ_PRESETS) if (p[1], p[2]) == (1080, 1920))
    QTest.mouseClick(d.seq_cards[str(i)], Qt.MouseButton.LeftButton)
    assert d.action == "new"
    assert d.payload == {"mode": "video", "name": tr("Sekwencja 1"),
                         "seq": {"w": 1080, "h": 1920, "fps": "60/1", "name": tr("Sekwencja 1")}}
    d.deleteLater()


def test_video_match_custom_and_name(qapp, tmp_path):
    d = _dialog(tmp_path)
    d.choose_mode("video")
    assert d._focus is d.seq_cards["match"]                    # „Dopasuj do nagrania” – pierwsza, domyślna
    d.seq_name.setText("Odcinek 5")
    QTest.keyClick(d.seq_cards["match"], Qt.Key.Key_Return)
    assert d.payload == {"mode": "video", "seq": None, "name": "Odcinek 5"}
    d2 = _dialog(tmp_path)
    d2.choose_mode("video")
    d2.vw.setValue(2560)
    d2.vh.setValue(1080)
    from studio_hd.ui.video.workspace import find_data
    d2.vfps.setCurrentIndex(find_data(d2.vfps, Fraction(30000, 1001)))
    d2._video_done("custom")
    assert d2.payload["seq"] == {"w": 2560, "h": 1080, "fps": "30000/1001", "name": tr("Sekwencja 1")}
    for x in (d, d2):
        x.deleteLater()


def test_graphics_step_payloads(qapp, tmp_path):
    d = _dialog(tmp_path)
    QTest.mouseClick(d.mode_cards["graphics"], Qt.MouseButton.LeftButton)
    assert d.step == "graphics"
    QTest.mouseClick(d.format_cards["ig_post"], Qt.MouseButton.LeftButton)
    assert (d.action, d.payload) == ("new", {"mode": "graphics", "format": "ig_post"})
    d2 = _dialog(tmp_path)
    d2.choose_mode("graphics")
    d2.cw.setValue(800)
    d2.ch.setValue(600)
    from PySide6.QtWidgets import QPushButton
    btn = next(b for b in d2.pages["graphics"].findChildren(QPushButton) if b.text() == "Utwórz")
    btn.click()
    assert d2.payload == {"mode": "graphics", "format": "custom", "w": 800, "h": 600}
    for x in (d, d2):
        x.deleteLater()


def test_remembered_mode_gets_focus_and_sizes_differ(qapp, tmp_path):
    d = _dialog(tmp_path, start__mode="video")
    assert d._focus is d.mode_cards["video"]
    d.show()
    sizes = {}
    for step in ("mode", "graphics", "video"):
        d._go(step)
        qapp.processEvents()
        sizes[step] = (d.width(), d.height())
    assert sizes["mode"][0] < sizes["graphics"][0] and sizes["video"][0] < sizes["graphics"][0]
    d.hide()
    d.deleteLater()


def test_recent_list_shows_mode(qapp, tmp_path):
    from studio_hd.core.project import Project, new_artboard_data
    gfx = Project("a", [new_artboard_data("yt_thumb", master=True)]).save(str(tmp_path / "a.shd"))
    vid = Project("b", [new_artboard_data("yt_thumb", master=True)], mode="video").save(str(tmp_path / "b.shd"))
    d = _dialog(tmp_path, recent=[str(tmp_path / "brak.shd"), gfx, vid])
    items = [d.recent_list.item(i) for i in range(d.recent_list.count())]
    assert [it.data(Qt.ItemDataRole.UserRole) for it in items] == [gfx, vid]     # nieistniejący pominięty
    assert [it.data(Qt.ItemDataRole.UserRole + 1) for it in items] == ["graphics", "video"]
    d.recent_list.itemActivated.emit(items[1])
    assert (d.action, d.payload) == ("open", vid)
    d.deleteLater()


def test_start_dialog_cards_have_tips(qapp, tmp_path):
    from studio_hd.ui.tips import describe
    from tests.test_ui import _all_buttons_without_tip
    d = _dialog(tmp_path, autosaves=[{"name": "x"}])
    assert _all_buttons_without_tip(d) == []
    for c in list(d.mode_cards.values()) + list(d.seq_cards.values()):
        tip = describe(c) or ""
        assert "<br>" in tip or "<table" in tip, c
    d.deleteLater()


# ---------------------------------------------------------------- okno główne
def test_handle_start_video_preset(qapp, tmp_path):
    from studio_hd.ui.main_window import WELCOME
    from studio_hd.i18n import tr
    from tests.test_ui import _window
    w = _window(tmp_path)
    assert w._handle_start("new", {"mode": "video", "name": "Short",
                                   "seq": {"w": 1080, "h": 1920, "fps": "60/1", "name": "Short"}})
    assert w.mode == "video" and w.project.mode == "video"
    seq = w.project.sequences[0]
    assert len(w.project.sequences) == 1 and (seq.name, seq.width, seq.height, seq.fps) == ("Short", 1080, 1920, 60)
    assert len(w.project.scenes) == 1                           # plansza miniatury jak w każdym projekcie
    assert w.video.seq is seq and seq.uid not in w.video.auto_match
    assert w.statusBar().currentMessage() == tr(WELCOME["video"])
    # z Trybu Wideo – nowy projekt Grafiki wraca do Grafiki
    assert w._handle_start("new", {"mode": "graphics", "format": "yt_thumb"})
    assert w.mode == "graphics" and w.statusBar().currentMessage() == tr(WELCOME["graphics"])
    w.project.mark_saved()


def test_handle_start_video_match(qapp, tmp_path):
    from tests.test_ui import _window
    w = _window(tmp_path)
    w._handle_start("new", {"mode": "video", "seq": None, "name": "Odcinek 5"})
    seq = w.project.sequences[0]
    assert w.mode == "video" and seq.name == "Odcinek 5" and seq.uid in w.video.auto_match
    w.project.mark_saved()


def test_handle_start_old_payload_is_graphics(qapp, tmp_path):
    from tests.test_ui import _window
    w = _window(tmp_path)
    assert w._handle_start("new", {"format": "ig_post"})        # payload sprzed etapu 13 (bez "mode")
    assert w.mode == "graphics" and w.project.scenes[0].aw == 1080 and not w.project.sequences
    w.project.mark_saved()


def test_start_cancel_returns_false_and_failed_open_shows_again(qapp, tmp_path, monkeypatch):
    import studio_hd.ui.main_window as MW
    from tests.test_ui import _window
    w = _window(tmp_path)
    monkeypatch.setattr(MW, "StartDialog", _FakeDialog)
    monkeypatch.setattr(MW.QMessageBox, "critical", lambda *a, **k: None)
    _FakeDialog.created = []
    _FakeDialog.results = []
    old = w.project
    assert w.start() is False and w.project is old              # krzyżyk = bez nowego projektu (run_app kończy)
    assert _FakeDialog.created[0]["parent"] is None             # okno główne jeszcze ukryte
    bad = tmp_path / "zepsuty.shd"
    bad.write_text("x")
    _FakeDialog.results = [("open", str(bad)), ("new", {"mode": "video", "seq": None, "name": "S"})]
    assert w.start() is True and w.mode == "video"
    assert len(_FakeDialog.created) == 3                        # po nieudanym otwarciu – okno powitalne jeszcze raz
    w.project.mark_saved()


# ---------------------------------------------------------------- tryb w projekcie
def test_project_mode_roundtrip_and_old_files(qapp, tmp_path):
    from studio_hd.core.project import Project, guess_mode, new_artboard_data, read_mode
    p = Project("v", [new_artboard_data("yt_thumb", master=True)], mode="video")
    path = p.save(str(tmp_path / "v.shd"))
    assert Project.load(path).mode == "video" and read_mode(path) == "video"
    # stary plik bez pola "mode" → Grafika
    old = tmp_path / "old.shd"
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(old, "w") as o:
        data = json.loads(z.read("project.json"))
        data.pop("mode")
        o.writestr("project.json", json.dumps(data))
    assert Project.load(str(old)).mode == "graphics"
    assert read_mode(str(tmp_path / "brak.shd")) is None
    # heurystyka dla starych projektów: klipy na osi + jedna pusta plansza = Wideo
    clip_seq = {"tracks": [{"clips": [{"uid": "c"}]}]}
    assert guess_mode({"artboards": [{"items": []}], "sequences": [clip_seq]}) == "video"
    assert guess_mode({"artboards": [{"items": [{"type": "text"}]}], "sequences": [clip_seq]}) == "graphics"
    assert guess_mode({"artboards": [{"items": []}, {"items": []}], "sequences": [clip_seq]}) == "graphics"
    assert guess_mode({"artboards": [{"items": []}], "sequences": [{"tracks": [{"clips": []}]}]}) == "graphics"
    assert guess_mode({"mode": "bzdura", "artboards": [{"items": []}]}) == "graphics"


def test_save_stores_mode_and_open_restores_it(qapp, tmp_path):
    from studio_hd.core.project import read_mode
    from tests.test_ui import _window
    w = _window(tmp_path)
    w.set_mode("video")
    path = str(tmp_path / "film.shd")
    w.project.path = path
    assert w.save()
    assert read_mode(path) == "video" and w._recent_modes()[path] == "video"
    w.set_mode("graphics")
    assert w.open_path(path) is True and w.mode == "video"
    w.set_mode("graphics")
    w.project.path = str(tmp_path / "grafika.shd")
    assert w.save() and read_mode(w.project.path) == "graphics"
    assert w.open_path(path) and w.mode == "video"
    assert w.open_path(str(tmp_path / "grafika.shd")) and w.mode == "graphics"
    assert set(w._recent_modes()) == set(w._recent())
    w.project.mark_saved()


def test_seq_presets_module_is_light():
    """Okno startowe bierze presety z lekkiego modułu – bez PyAV i workspace.py."""
    import subprocess
    import sys
    code = ("import sys; import studio_hd.video.formats as F; "
            "assert 'av' not in sys.modules and 'studio_hd.ui.video.workspace' not in sys.modules; "
            "print(len(F.SEQ_PRESETS))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and out.stdout.strip() == "5", out.stderr
    from studio_hd.ui.video import workspace as WS
    from studio_hd.video import formats as F
    assert WS.SEQ_PRESETS is F.SEQ_PRESETS and WS.fps_label is F.fps_label
    assert F.parse_fps(F.fps_text(Fraction(30000, 1001))) == Fraction(30000, 1001)


def test_sequence_dialog_finds_fps_and_preset(qapp):
    """Ustawienia sekwencji: kl/s i preset odnalezione (wcześniej findData nie widział Fraction – dublowało „60”)."""
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.ui.video.workspace import SequenceDialog
    from studio_hd.video.formats import FPS_CHOICES
    from studio_hd.video.timeline import Sequence
    d = SequenceDialog(seq=Sequence.create("S", 1080, 1920, 60))
    assert d.fps.count() == len(FPS_CHOICES) and d.fps.currentData() == 60
    assert d.preset.currentData() == (1080, 1920, Fraction(60))
    d.deleteLater()


@pytest.mark.parametrize("step", ["mode", "graphics", "video"])
def test_steps_render(qapp, tmp_path, step):
    d = _dialog(tmp_path)
    d._go(step)
    assert not d.grab().isNull()
    d.deleteLater()
