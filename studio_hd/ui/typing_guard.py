"""Ochrona pisania: gdy fokus ma pole tekstowe, skróty z Alt nie przechwytują liter.

Na polskim układzie klawiatury AltGr+L daje „ł”, AltGr+S „ś”, AltGr+A „ą” itd., a Windows zgłasza AltGr jako
Ctrl+Alt. Qt dopasowuje wtedy skróty okna (Ctrl+Alt+L – łączenie obrazu i dźwięku, Alt+S – scenariusz…) zanim
pole dostanie literę: zamiast „ł” w napisie przełączało się łączenie klipów. Jeden filtr na całej aplikacji
(jak ``wheel_guard``) – działa w obu trybach, we wszystkich oknach i w przyszłych polach.

Pole przejmuje klawisz (``ShortcutOverride`` zaakceptowane → skrót się nie wykona), gdy:
- klawisz daje znak do wpisania bez samego Ctrl (zwykła litera, Shift, AltGr = Ctrl+Alt), albo
- to Alt / Ctrl+Alt (AltGr) z literą lub cyfrą – także gdy układ nie daje tu znaku.
Skróty z samym Ctrl (Ctrl+S, Ctrl+Z…), klawisze funkcyjne, Esc, strzałki i Enter działają jak dotąd.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit, QPlainTextEdit, QTextEdit

_OVERRIDE = QEvent.Type.ShortcutOverride
_KM = Qt.KeyboardModifier
_CTRL, _ALT = _KM.ControlModifier, _KM.AltModifier


def is_typing_widget(w) -> bool:
    """Pole, w którym się pisze (edytowalne – podgląd tylko do odczytu nie blokuje skrótów)."""
    if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit)):
        return not w.isReadOnly()
    if isinstance(w, QAbstractSpinBox):
        return not w.isReadOnly()
    return False


def is_typing_key(e) -> bool:
    """Klawisz, który w polu tekstowym jest pisaniem, a nie skrótem."""
    mods = e.modifiers() & ~(_KM.ShiftModifier | _KM.KeypadModifier)
    if mods & ~(_CTRL | _ALT):                   # Win / Meta – zawsze skrót
        return False
    text = e.text()
    if text and text.isprintable() and mods != _CTRL:
        return True                              # litera, Shift+litera, AltGr+litera („ł”, „ś”, „ą”…)
    key = e.key()
    alnum = Qt.Key.Key_A <= key <= Qt.Key.Key_Z or Qt.Key.Key_0 <= key <= Qt.Key.Key_9
    return bool(mods & _ALT) and alnum           # Alt+litera / AltGr bez znaku na danym układzie


class TypingGuard(QObject):
    def eventFilter(self, obj, e) -> bool:
        if e.type() == _OVERRIDE and is_typing_widget(obj) and is_typing_key(e):
            e.accept()                           # klawisz trafia do pola, skrót okna się nie wykona
            return True
        return False


_guard: TypingGuard | None = None


def install_typing_guard(app: QApplication) -> TypingGuard:
    global _guard
    if _guard is None:
        _guard = TypingGuard(app)
        app.installEventFilter(_guard)
    return _guard
