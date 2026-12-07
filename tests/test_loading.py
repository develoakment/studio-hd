"""Etap 34: okno „Wczytywanie projektu” – widać, że program działa, zanim pokaże się okno główne."""
from __future__ import annotations

import time

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid


def tr(text):
    from studio_hd.i18n import tr as _tr                  # inne testy (selftest) potrafią zostawić język „en”
    return _tr(text)


def _closed(w) -> bool:
    return not isValid(w) or w.isHidden()


def _wait_for(cond, ms: int = 1000) -> bool:
    end = time.monotonic() + ms / 1000
    while not cond() and time.monotonic() < end:
        QTest.qWait(10)
    return cond()


@pytest.fixture
def spy(monkeypatch):
    """Etapy okien wczytywania: (okno, nagłówek, etap, widoczne w chwili etapu, rodzic)."""
    from studio_hd.ui import loading as L
    seen: list = []
    orig = L.LoadingWindow.stage

    def stage(self, text, frac=None, pump=True):
        orig(self, text, frac, pump)
        seen.append((self, self.headline.text(), text, self.isVisible(), self.parentWidget()))
    monkeypatch.setattr(L.LoadingWindow, "stage", stage)
    return seen


def _video_file(tmp_path, name="film.shd") -> str:
    from studio_hd.core.project import Project, new_artboard_data
    from studio_hd.video.timeline import Sequence
    p = Project("film", [new_artboard_data("yt_thumb", master=True)], mode="video")
    p.sequences.append(Sequence.create("Odcinek 7"))
    return p.save(str(tmp_path / name))


# ---------------------------------------------------------------- okno
def test_nested_loading_shares_one_window(qapp):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.ui import loading as L
    L.report("bez okna – nic")                                  # bez otwartego okna nic się nie dzieje
    L.suspend()
    assert L.current() is None
    with L.loading(None, "Otwieranie projektu", "Isaac 23.shd") as a:
        assert L.current() is a and a.headline.text() == "Otwieranie projektu" and a.name.text() == "Isaac 23.shd"
        assert a.windowTitle() == "Otwieranie projektu – Studio-HD"
        with L.loading(None, "Uruchamianie Trybu Wideo") as b:
            assert b is a and a.headline.text() == "Otwieranie projektu"   # nagłówek z zewnętrznego
            L.report("etap 1", 0.5)
            L.report("etap 1", 0.5)
            L.report("etap 2", 0.3)                             # pasek nie cofa się
        assert L.current() is a and a.isVisible()               # wewnętrzne nie zamyka
        assert a.history == [("etap 1", 0.5), ("etap 2", 0.3)]
        assert a.stage_label.text() == "etap 2" and a.bar.value() == 500
    assert L.current() is None and _closed(a)


def test_suspend_hides_until_next_stage(qapp):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.ui import loading as L
    with L.loading(None, "Otwieranie projektu") as lw:
        lw.stage("a", 0.1)
        L.suspend()
        assert lw.isHidden()
        lw.stage("b", 0.2)
        assert lw.isVisible()
    assert _closed(lw)


def test_keep_until_shown_closes_after_owner_is_shown(qapp):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.ui import loading as L
    owner = QWidget()
    owner.resize(300, 200)
    with L.loading(owner, "Otwieranie projektu", "film.shd") as lw:
        assert lw.parentWidget() is None                        # okno główne ukryte – własne okno w pasku zadań
        lw.stage("x", 0.5)
        lw.keep_until_shown(owner)
    assert L.current() is None and lw.isVisible()              # zostaje, dopóki okno główne się nie pokaże
    QTest.qWait(L.CLOSE_AFTER_SHOW_MS + 100)
    assert lw.isVisible()
    owner.show()
    QTest.qWait(L.CLOSE_AFTER_SHOW_MS + 200)
    assert _closed(lw)
    owner.hide()
    owner.deleteLater()


def test_keep_until_shown_with_suspend_or_deleted_owner_still_closes(qapp):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.ui import loading as L
    owner = QWidget()
    with L.loading(owner, "Otwieranie projektu") as lw:
        lw.stage("x")
        lw.keep_until_shown(owner)
        lw.suspend()                                            # komunikat o błędzie – okno nie wraca
    assert _closed(lw)
    with L.loading(owner, "Otwieranie projektu") as lw2:
        lw2.stage("x")
        lw2.keep_until_shown(owner)
    assert lw2.isVisible()
    owner.deleteLater()
    QTest.qWait(50)                                             # okno główne usunięte bez pokazania – karta też znika
    assert _closed(lw2)


def test_loading_card_has_theme_rules(qapp):
    from studio_hd.ui import theme
    qss = theme.qss("#2f80ed", "dark")
    assert "QFrame#LoadingCard" in qss and "QLabel#LoadingHeadline" in qss


# ---------------------------------------------------------------- okno główne
def test_open_path_reports_stages_and_closes(qapp, tmp_path, spy, monkeypatch):
    import studio_hd.ui.main_window as MW
    from studio_hd.ui import loading as L
    from tests.test_ui import _window
    path = _video_file(tmp_path)
    load = MW.Project.load

    def load_with_images(p, progress=None):                     # dwa obrazy do rozpakowania
        for i in range(2):
            progress(i, 2, f"{i}.png")
        return load(p, progress=progress)
    monkeypatch.setattr(MW.Project, "load", load_with_images)
    w = _window(tmp_path)
    assert not w.isVisible()
    assert w.open_path(path)
    assert w.mode == "video" and L.current() is None
    wins = {s[0] for s in spy}
    assert len(wins) == 1                                       # jedno okno na całe otwieranie
    lw = wins.pop()
    stages = [s[2] for s in spy]
    assert stages[0] == tr("Wczytywanie pliku projektu…")
    for want in (tr("Rozpakowywanie obrazów: {i} z {n}").format(i=2, n=2), tr("Przygotowywanie grafik…"),
                 tr("Uruchamianie Trybu Wideo…"), tr("Otwieranie osi czasu: {name}").format(name="Odcinek 7")):
        assert want in stages, want
    assert all(s[1] == tr("Otwieranie projektu") and s[3] for s in spy)   # widoczne od pierwszego etapu
    fracs = [f for _, f in lw.history if f is not None]
    assert fracs == sorted(fracs)                              # postęp tylko do przodu
    assert _closed(lw)                                          # bez okna powitalnego – zamyka się od razu
    w.project.mark_saved()


def test_failed_open_hides_loading_before_error(qapp, tmp_path, spy, monkeypatch):
    import studio_hd.ui.main_window as MW
    from studio_hd.ui import loading as L
    from tests.test_ui import _window
    w = _window(tmp_path)
    shown = []
    monkeypatch.setattr(MW.QMessageBox, "critical", lambda *a, **k: shown.append(L.current().isVisible()))
    bad = tmp_path / "zepsuty.shd"
    bad.write_text("x")
    assert w.open_path(str(bad)) is False
    assert shown == [False]                                     # komunikat nie jest zasłonięty
    assert L.current() is None and _closed(spy[0][0])
    w.project.mark_saved()


def test_start_open_keeps_loading_until_main_window_is_shown(qapp, tmp_path, spy):
    from studio_hd.ui import loading as L
    from tests.test_ui import _window
    path = _video_file(tmp_path, "Isaac 23.shd")
    w = _window(tmp_path)
    assert w._start_action("open", path)
    lw = spy[0][0]
    assert spy[0][1] == tr("Otwieranie projektu") and lw.name.text() == "Isaac 23.shd"
    assert spy[0][2] == tr("Przygotowywanie…")
    assert spy[-1][2] == tr("Rysowanie okna programu…")
    assert L.current() is None and lw.isVisible()              # okno powitalne zamknięte, główne jeszcze nie – karta zostaje
    w.show()
    QTest.qWait(L.CLOSE_AFTER_SHOW_MS + 200)
    assert _closed(lw)
    w.project.mark_saved()


def test_start_new_video_project_shows_loading(qapp, tmp_path, spy):
    from studio_hd.ui import loading as L
    from tests.test_ui import _window
    w = _window(tmp_path)
    assert w._start_action("new", {"mode": "video", "seq": None, "name": "Odcinek 5"})
    assert spy[0][1] == tr("Tworzenie projektu") and spy[0][0].name.text() == "Odcinek 5"
    assert tr("Uruchamianie Trybu Wideo…") in [s[2] for s in spy]
    lw = spy[0][0]
    assert lw.isVisible()
    w.show()
    QTest.qWait(L.CLOSE_AFTER_SHOW_MS + 200)
    assert _closed(lw)
    spy.clear()
    assert w._start_action("new", {"mode": "graphics", "format": "yt_thumb"})
    assert spy == []                                            # nowy projekt Grafiki jest natychmiastowy – bez okna
    w.project.mark_saved()


def test_first_switch_to_video_on_visible_window_shows_loading(qapp, tmp_path, spy):
    from PySide6.QtWidgets import QApplication
    from studio_hd.ui import loading as L
    from tests.test_ui import _window
    w = _window(tmp_path)
    w.show()
    QTest.qWait(20)
    active = QApplication.activeWindow()
    w.set_mode("video")
    assert spy and all(s[1] == tr("Uruchamianie Trybu Wideo") for s in spy)
    lw = spy[0][0]
    assert spy[0][2] == tr("Uruchamianie Trybu Wideo…") and spy[0][4] is w   # nad oknem głównym (modalne)
    assert L.current() is None and _closed(lw)                 # okno główne widoczne – zamyka się od razu
    # aktywność wraca do okna głównego – jego skróty działają (offscreen aktywuje kartę mimo WA_ShowWithoutActivating)
    assert _wait_for(lambda: QApplication.activeWindow() is active)
    spy.clear()
    w.set_mode("graphics")
    w.set_mode("video")                                         # Tryb Wideo już jest – bez okna
    assert spy == []
    w.project.mark_saved()
