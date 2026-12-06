"""Pisanie w polu tekstowym nie uruchamia skrótów: AltGr+L = „ł” (Windows zgłasza AltGr jako Ctrl+Alt), nie
Ctrl+Alt+L – łączenie obrazu i dźwięku; Alt+S – nie okno scenariusza."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_video_library import _ws

KM = Qt.KeyboardModifier
ALTGR = KM.ControlModifier | KM.AltModifier


def _key(widget, key, text, mods):
    widget.setFocus()
    QApplication.processEvents()
    QTest.sendKeyEvent(QTest.KeyAction.Click, widget, key, text, mods)
    QApplication.processEvents()


def _fired(ws):
    out = []
    for aid, a in ws.actions_by_id.items():
        a.triggered.connect(lambda _c=False, aid=aid: out.append(aid))
    return out


def test_altgr_letters_type_into_text_field_not_shortcuts(qapp, tmp_path):
    w, ws, _ = _ws(tmp_path)
    w.activateWindow()
    fired = _fired(ws)
    field = ws.library.pages["media"].search
    linked = ws.timeline.linked
    for key, ch in ((Qt.Key.Key_L, "ł"), (Qt.Key.Key_S, "ś"), (Qt.Key.Key_A, "ą"), (Qt.Key.Key_E, "ę"),
                    (Qt.Key.Key_Z, "ż"), (Qt.Key.Key_X, "ź"), (Qt.Key.Key_O, "ó")):
        _key(field, key, ch, ALTGR)
    assert field.text() == "łśąężźó"
    _key(field, Qt.Key.Key_S, "", KM.AltModifier)                # lewy Alt+S – w polu też nie otwiera scenariusza
    _key(field, Qt.Key.Key_F, "", KM.AltModifier)                # Alt+F – stopklatka
    assert fired == [] and ws.timeline.linked == linked
    # poza polem tekstowym ten sam skrót działa
    _key(ws.timeline, Qt.Key.Key_L, "", ALTGR)
    assert fired == ["linking"] and ws.timeline.linked != linked
    w.project.mark_saved()


def test_ctrl_shortcuts_and_read_only_fields_still_work(qapp, tmp_path):
    from PySide6.QtWidgets import QLineEdit
    from studio_hd.ui.typing_guard import is_typing_key, is_typing_widget
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent

    def ev(key, text, mods):
        return QKeyEvent(QEvent.Type.ShortcutOverride, key, mods, text)

    assert is_typing_key(ev(Qt.Key.Key_L, "ł", ALTGR))
    assert is_typing_key(ev(Qt.Key.Key_T, "t", KM.NoModifier))
    assert is_typing_key(ev(Qt.Key.Key_S, "", KM.AltModifier))
    assert not is_typing_key(ev(Qt.Key.Key_S, "\x13", KM.ControlModifier))       # Ctrl+S – zapis projektu
    assert not is_typing_key(ev(Qt.Key.Key_E, "", KM.ControlModifier))            # Ctrl+E – eksport
    assert not is_typing_key(ev(Qt.Key.Key_Left, "", KM.AltModifier))             # Alt+← – przesuń klip
    assert not is_typing_key(ev(Qt.Key.Key_Return, "\r", KM.AltModifier))         # Alt+Enter – pełny ekran
    assert not is_typing_key(ev(Qt.Key.Key_F1, "", KM.NoModifier))
    ro = QLineEdit()
    ro.setReadOnly(True)
    assert not is_typing_widget(ro) and is_typing_widget(QLineEdit())
