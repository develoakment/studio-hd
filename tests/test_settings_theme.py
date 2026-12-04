"""Etap 17: motywy wyglądu (theme.py) i okno Ustawień jak w OBS (settings_dialog.py)."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QImage, QPalette
from PySide6.QtWidgets import QApplication

from test_ui import _all_buttons_without_tip, _window

OLD_DARK_QSS = Path(__file__).with_name("qss_dark_2_1_1.txt")


@pytest.fixture
def app(qapp):
    from studio_hd.app import create_app
    a = create_app([])
    from studio_hd.ui import theme as T
    yield a
    T.apply_theme(a, T.DEFAULT_ACCENT, "dark")          # następne testy – motyw domyślny


def _ini(tmp_path) -> QSettings:
    return QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)


# ---------------------------------------------------------------- motywy
def test_every_theme_applies(app):
    from studio_hd.ui import theme as T
    assert set(T.THEMES) == {"dark", "graphite", "light", "contrast"}
    for key, t in T.THEMES.items():
        T.apply_theme(app, "#3d8bff", key)
        assert T.current() is t and T.current_accent() == "#3d8bff"
        sheet = app.styleSheet()
        for col in (t.bg, t.bg2, t.bg3, t.border, t.text, t.text_dim):
            assert col in sheet, (key, col)
        assert app.palette().color(QPalette.ColorRole.Window) == QColor(t.bg)
        assert app.palette().color(QPalette.ColorRole.Highlight) == QColor("#3d8bff")


def test_dark_stylesheet_unchanged(app):
    """„Ciemny” = wygląd sprzed etapu 17: każda reguła starego arkusza jest w nowym (nowe tylko dochodzą)."""
    from studio_hd.ui import theme as T
    old = OLD_DARK_QSS.read_text(encoding="utf-8")
    new = T.qss("#7c5cff", "dark")
    assert new.startswith(old.rstrip("\n"))
    assert T.THEMES["dark"].bg == T.BG and T.THEMES["dark"].text == T.TEXT


def test_unknown_values_fall_back(app, tmp_path):
    from studio_hd.ui import theme as T
    s = _ini(tmp_path)
    s.setValue("theme", "neon")
    s.setValue("accent", "nie-kolor")
    s.setValue("ui/font_px", 40)
    assert T.theme_key(s) == "dark" and T.accent_of(s) == T.DEFAULT_ACCENT and T.font_px(s) == 13
    s.setValue("ui/font_px", 14)
    T.apply_from_settings(app, s)
    assert "font-size: 14px; color" in app.styleSheet()


def test_notifier_and_themed_icons(app):
    from studio_hd.ui import icons
    from studio_hd.ui import theme as T
    hits = []
    T.notifier.changed.connect(lambda: hits.append(T.current().key))
    T.apply_theme(app, T.DEFAULT_ACCENT, "light")
    assert hits[-1] == "light"
    n = len(hits)
    T.apply_theme(app, T.DEFAULT_ACCENT, "light")                     # bez zmian – bez sygnału
    assert len(hits) == n
    ic = icons.icon("plus")                                           # ikona w kolorze motywu (QIconEngine)

    def center(icon) -> QColor:
        img = icon.pixmap(22).toImage()
        return img.pixelColor(img.width() // 2, img.height() // 2)
    assert center(ic).name() == QColor(T.THEMES["light"].icon).name()
    T.apply_theme(app, T.DEFAULT_ACCENT, "contrast")
    assert center(ic).name() == "#ffffff"                             # ta sama ikona, nowy kolor
    fixed = icons.icon("plus", "#ff0000")
    assert center(fixed).name() == "#ff0000"


def _render(widget) -> QImage:
    return widget.grab().toImage()


def test_timeline_and_canvas_follow_theme(app, tmp_path):
    from studio_hd.ui import theme as T
    from studio_hd.ui.video.timeline_view import HEADER_W, RULER_H
    w = _window(tmp_path)
    w.resize(1200, 800)
    w.show()
    for key in ("light", "contrast", "dark"):
        T.apply_theme(app, T.DEFAULT_ACCENT, key)
        t = T.current()
        app.processEvents()
        # płótno Grafiki: tło wokół planszy i linijki
        view = w.view
        img = _render(view.viewport())
        assert img.pixelColor(3, 3) == QColor(t.canvas_bg), key
        ruler = _render(w.canvas.hruler)
        assert ruler.pixelColor(2, 2) == QColor(t.canvas_ruler), key
    w.set_mode("video")
    tl = w.video.timeline
    for key in ("graphite", "light"):
        T.apply_theme(app, T.DEFAULT_ACCENT, key)
        t = T.current()
        app.processEvents()
        img = _render(tl)
        assert img.pixelColor(HEADER_W + 40, img.height() - 3) == QColor(t.timeline_bg), key
        assert img.pixelColor(HEADER_W + 40, 3) == QColor(t.ruler_bg), key
    pv = w.video.preview
    img = _render(pv)
    assert img.pixelColor(1, 1) == QColor(T.current().preview_bg)
    w.project.mark_saved()


# ---------------------------------------------------------------- okno Ustawień
def test_settings_pages_and_roundtrip(app, tmp_path):
    from studio_hd.ui.settings_dialog import PAGES, SettingsDialog
    w = _window(tmp_path)
    dlg = SettingsDialog(w.settings, w)
    assert [k for k, *_ in PAGES] == ["general", "folders", "appearance", "graphics", "video", "speech", "preview",
                                     "library", "social", "advanced"]
    assert dlg.nav.count() == len(PAGES) == dlg.stack.count()
    for i, (key, *_r) in enumerate(PAGES):
        dlg.nav.setCurrentRow(i)
        assert dlg.stack.currentWidget().widget() is dlg.page(key)
    assert w.settings.value("settings/page") == "advanced"
    assert not dlg.b_apply.isEnabled()                                # nic nie zmieniono
    assert _all_buttons_without_tip(dlg) == []
    # load → save bez zmian nie zmienia QSettings (poza pamięcią strony/rozmiaru okna)
    s = w.settings
    s.setValue("autosave_min", 7)
    s.setValue("video/keymap", "camtasia")
    s.setValue("video/trans_dur", 1.5)
    dlg.load(s)
    before = {k: s.value(k) for k in s.allKeys()}
    dlg.apply()
    after = {k: s.value(k) for k in s.allKeys()}
    for k, v in before.items():
        assert str(after[k]) == str(v), k
    assert int(s.value("autosave_min")) == 7 and s.value("video/keymap") == "camtasia"
    dlg.done(0)


def test_settings_apply_ok_cancel_theme(app, tmp_path):
    from studio_hd.ui import theme as T
    from studio_hd.ui.settings_dialog import SettingsDialog
    w = _window(tmp_path)
    T.apply_from_settings(app, w.settings)
    assert T.current().key == "dark"
    seen = []
    T.notifier.changed.connect(lambda: seen.append(T.current().key))
    # podgląd na żywo + Anuluj = powrót
    dlg = SettingsDialog(w.settings, w)
    ap = dlg.page("appearance")
    ap.tiles["light"].clicked.emit("light")
    assert T.current().key == "light" and seen[-1] == "light" and dlg.b_apply.isEnabled()
    ap.accent_btns["#19c37d"].setChecked(True)
    assert T.current_accent() == "#19c37d"
    dlg.reject()
    assert T.current().key == "dark" and T.current_accent() == T.DEFAULT_ACCENT
    assert w.settings.value("theme") is None                          # nic nie zapisano
    # Zastosuj zapisuje i stosuje; Anuluj po Zastosuj nie cofa
    dlg = SettingsDialog(w.settings, w)
    ap = dlg.page("appearance")
    ap.tiles["graphite"].clicked.emit("graphite")
    dlg.page("graphics").rulers.setChecked(False)
    dlg.apply_now()
    assert w.settings.value("theme") == "graphite" and not dlg.b_apply.isEnabled()
    assert not w.canvas.hruler.isVisibleTo(w)                         # _apply_settings w oknie głównym
    dlg.reject()
    assert T.current().key == "graphite"
    # OK = Zastosuj + zamknięcie
    dlg = SettingsDialog(w.settings, w)
    dlg.page("appearance").tiles["contrast"].clicked.emit("contrast")
    dlg.accept()
    assert T.current().key == "contrast" and w.settings.value("theme") == "contrast"
    w.project.mark_saved()


def test_restore_defaults(app, tmp_path):
    from studio_hd.ui import theme as T
    from studio_hd.ui.settings_dialog import SettingsDialog
    w = _window(tmp_path)
    s = w.settings
    s.setValue("theme", "light")
    s.setValue("autosave_min", 9)
    s.setValue("video/proxy_mode", "never")
    s.setValue("recent", '["a.shd"]')
    dlg = SettingsDialog(s, w)
    dlg.restore_defaults(ask=False)
    assert dlg.b_apply.isEnabled()
    assert s.value("theme") == "light"                                # jeszcze nie zapisane
    dlg.apply_now()
    assert s.value("theme") == "dark" and int(s.value("autosave_min")) == 2
    assert s.value("video/proxy_mode") == "auto" and s.value("recent") == '["a.shd"]'
    assert T.current().key == "dark"
    dlg.done(0)
    w.project.mark_saved()


def test_video_settings_applied_to_workspace(app, tmp_path):
    from studio_hd.ui.settings_dialog import SettingsDialog
    w = _window(tmp_path)
    w.set_mode("video")
    ws = w.video
    dlg = SettingsDialog(w.settings, w)
    vp = dlg.page("video")
    vp.scheme.setCurrentIndex(vp.scheme.findData("camtasia"))
    vp.trans_dur.setValue(1.2)
    vp.normalize.setChecked(False)
    vp.limit.setValue(250)
    dlg.apply_now()
    assert ws.scheme == "camtasia" and abs(ws.trans_dur_s - 1.2) < 1e-9
    assert abs(ws.transitions.duration.value() - 1.2) < 1e-9
    assert w.settings.value("video/normalize") == "0" and int(w.settings.value("video/limit_mb")) == 250
    dlg.done(0)
    ws.apply_scheme("filmora")
    w.project.mark_saved()


def test_start_without_welcome_dialog(app, tmp_path, monkeypatch):
    w = _window(tmp_path)
    w.settings.setValue("start/show_dialog", False)
    w.settings.setValue("start/mode", "video")
    monkeypatch.setattr("studio_hd.ui.main_window.pending_autosaves", lambda: [])
    assert w.start(startup=True)
    assert w.mode == "video" and w.project.sequences
    w.project.mark_saved()
