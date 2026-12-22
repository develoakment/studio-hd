"""Schematy skrótów Trybu Wideo: Base 1 / Base 2, własne schematy, wykrywanie zajętych skrótów."""
from __future__ import annotations

import json
import sys

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence
from PySide6.QtTest import QTest

from studio_hd.ui.video import keymap as KM
from studio_hd.ui.video.keymap_dialog import KeymapDialog, key_from_event
from tests.test_video_library import _ws

M = Qt.KeyboardModifier


class _Settings(dict):
    def value(self, k, default=None):
        return self.get(k, default)

    def setValue(self, k, v):  # noqa: N802
        self[k] = v


def _unique(sch):
    keys = [KM.canon(k) for ks in sch.resolved().values() for k in ks]
    return len(keys) == len(set(keys))


def test_canon_same_physical_keys(qapp):
    assert KM.canon("Ctrl++") == KM.canon("Ctrl+Shift+=") != KM.canon("Ctrl+=")
    assert KM.canon("Delete") == KM.canon("Del")
    assert KM.canon("Ctrl+>") == KM.canon("Ctrl+Shift+.")
    assert KM.canon("Shift+Ctrl+A") == KM.canon("Ctrl+Shift+A") != KM.canon("Ctrl+A")
    assert KM.canon("") == ""


def test_builtin_names_legacy_ids_and_no_conflicts(qapp):
    assert [s.name for s in KM.builtin_schemes()] == ["Base 1", "Base 2"]
    assert all(_unique(s) for s in KM.builtin_schemes())
    assert KM.find(_Settings({"video/keymap": "camtasia"})).sid == "base2"
    assert KM.find(_Settings({"video/keymap": "filmora"})).sid == "base1"
    assert KM.find(_Settings({"video/keymap": "own-gone"})).sid == "base1"


def test_assign_moves_key_and_round_trips(qapp):
    s = _Settings()
    sch = KM.builtin_schemes()[0].copy("Mój")
    assert sch.owners("Ctrl+B") == ["split"]
    assert sch.assign("marker", "Ctrl+B") == ["split"]
    assert sch.resolved()["split"] == [] and sch.resolved()["marker"] == ["Ctrl+B"]
    assert sch.assign("marker", "F8", add=True) == [] and sch.resolved()["marker"] == ["Ctrl+B", "F8"]
    assert sch.reset("split") == ["Ctrl+B"] and sch.resolved()["split"] == []      # zajęty – nie wraca
    assert sch.reset("marker") == [] and sch.resolved()["split"] == ["Ctrl+B"]
    sch.assign("split", "S")
    KM.save_custom(s, [*KM.builtin_schemes(), sch])
    got = KM.custom_schemes(s)
    assert got == [sch] and _unique(got[0])


def test_damaged_settings(qapp):
    assert KM.custom_schemes(_Settings({KM.KEY_CUSTOM: "{zły"})) == []
    raw = [1, {"id": "base1"}, {"id": "a", "base": "?", "keys": {"nie_ma": ["A"], "split": ["M"], "marker": ["M"]}}]
    [sch] = KM.custom_schemes(_Settings({KM.KEY_CUSTOM: json.dumps(raw)}))
    assert sch.base == "base1" and _unique(sch)


def test_key_from_event(qapp):
    def ev(key, mods, text=""):
        return QKeyEvent(QEvent.Type.KeyPress, key, mods, text)
    assert key_from_event(ev(Qt.Key.Key_Greater, M.ControlModifier | M.ShiftModifier)) == "Ctrl+Shift+."
    assert key_from_event(ev(Qt.Key.Key_Control, M.ControlModifier)) == ""
    assert key_from_event(ev(Qt.Key.Key_Backtab, M.ControlModifier | M.ShiftModifier)) == "Ctrl+Shift+Tab"
    assert key_from_event(ev(Qt.Key.Key_F5, M.NoModifier)) == "F5"


@pytest.mark.skipif(sys.platform != "win32", reason="klawisze wirtualne Windows")
def test_key_from_native_event_polish_altgr(qapp):
    e = QKeyEvent(QEvent.Type.KeyPress, 0x141, M.ControlModifier | M.AltModifier, 0, ord("L"), 0, "ł")
    assert key_from_event(e) == "Ctrl+Alt+L"


def test_dialog_conflict_copy_and_apply(qapp, tmp_path):
    w, ws, _ = _ws(tmp_path)
    reserved = w.video_reserved_keys()
    assert {"Ctrl+S", "Ctrl+Z", "F1"} <= set(reserved) and "Ctrl+B" not in reserved
    res = {KM.canon(k) for k in reserved}
    for s in KM.builtin_schemes():                       # Base nie koliduje ze skrótami okna
        assert not [k for ks in s.resolved().values() for k in ks if KM.canon(k) in res]
    dlg = ws.edit_shortcuts(run=False)
    dlg.show()
    dlg.tree.setCurrentItem(dlg.items["marker"])
    QTest.keyClick(dlg.capture, Qt.Key.Key_S, M.ControlModifier)       # skrót całego programu
    assert dlg.info.objectName() == "Warn" and "Zapisz" in dlg.info.text() and not dlg.b_assign.isEnabled()
    dlg.assign()
    assert dlg.scheme.sid == "base1"
    QTest.keyClick(dlg.capture, Qt.Key.Key_B, M.ControlModifier)       # skrót innej akcji
    assert "Podziel w miejscu głowicy" in dlg.info.text() and dlg.b_assign.text() == "Przenieś tutaj"
    dlg.b_assign.click()
    assert not dlg.scheme.builtin and dlg.scheme.name == "Base 1 (własny)"
    assert dlg.items["split"].text(1) == "—" and dlg.items["marker"].text(1) == "Ctrl+B"
    dlg.search.setFocus()
    QTest.keyClick(dlg.search, Qt.Key.Key_Return)
    assert dlg.isVisible()                               # Enter nie zamyka okna
    assert ws.scheme == "base1"                          # zapis dopiero po OK
    dlg.accept()
    sid = dlg.scheme.sid
    assert ws.scheme == sid == w.settings.value("video/keymap")
    assert ws.actions_by_id["marker"].shortcut() == QKeySequence("Ctrl+B")
    assert ws.actions_by_id["split"].shortcuts() == []
    from studio_hd.ui.help_dialog import video_keys_html
    assert "Base 1 (własny)" in video_keys_html(KM.find(w.settings))
    # usunięcie bieżącego schematu wraca do bazy
    dlg = ws.edit_shortcuts(run=False)
    dlg.delete_scheme()
    dlg.accept()
    assert ws.scheme == "base1" and KM.custom_schemes(w.settings) == []
    assert ws.actions_by_id["split"].shortcut() == QKeySequence("Ctrl+B")
    w.project.mark_saved()


def test_settings_page_lists_own_schemes(qapp, tmp_path):
    from studio_hd.ui.settings_dialog import SettingsDialog
    from tests.test_ui import _all_buttons_without_tip
    w, ws, _ = _ws(tmp_path)
    dlg = SettingsDialog(w.settings, w)
    vp = dlg.page("video")
    assert [vp.scheme.itemText(i) for i in range(vp.scheme.count())] == ["Base 1", "Base 2"]
    d = vp.edit_shortcuts(run=False)
    assert _all_buttons_without_tip(d) == []
    d.new_scheme("Mój")
    d.new_scheme("mój")
    d.rename_scheme("Drugi")
    assert [s.name for s in d.schemes] == ["Base 1", "Base 2", "Mój", "Drugi"]
    d.accept()
    assert vp.scheme.currentText() == "Drugi" and dlg.b_apply.isEnabled() and ws.scheme == "base1"
    dlg.apply_now()
    assert ws.scheme == vp.scheme.currentData()
    dlg.done(0)
    w.project.mark_saved()


def test_cancel_discards(qapp):
    s = _Settings()
    d = KeymapDialog(s, "base2")
    d.new_scheme("X")
    d.reject()
    assert KM.KEY_CUSTOM not in s
