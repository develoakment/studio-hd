"""Ochrona kółka myszy: pole bez fokusu nie zmienia wartości, kółko przewija panel pod spodem.

Jeden filtr zdarzeń na całej aplikacji (jak ``tips.install_tips``) – działa we wszystkich panelach i oknach
obu trybów, także w przyszłych. Pole liczbowe, lista rozwijana albo suwak przyjmuje kółko dopiero po
kliknięciu (albo Tab); klik w tło okna zabiera mu fokus.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox, QScrollBar,
                               QWidget)

GUARDED = (QAbstractSpinBox, QComboBox, QAbstractSlider)

_WHEEL = QEvent.Type.Wheel
_POLISH = QEvent.Type.Polish
_PRESS = QEvent.Type.MouseButtonPress


def is_guarded(w) -> bool:
    """Kontrolka, której wartość zmienia kółko (paski przewijania – nie)."""
    return isinstance(w, GUARDED) and not isinstance(w, QScrollBar)


def guarded_owner(w) -> QWidget | None:
    """Pierwszy chroniony widżet od ``w`` w górę (zdarzenie trafia czasem do QLineEdit w spinboksie)."""
    while w is not None:
        if is_guarded(w):
            return w
        if w.isWindow():
            return None
        w = w.parentWidget()
    return None


def has_focus_in(w: QWidget) -> bool:
    """Fokus ma pole albo jego dziecko (wewnętrzny QLineEdit spinboksa / edytowalnej listy)."""
    fw = w.window().focusWidget()
    return fw is not None and (fw is w or w.isAncestorOf(fw))


def _forward(owner: QWidget, e: QWheelEvent) -> None:
    """Kopia zdarzenia kolejnym przodkom pola, aż któryś ją przyjmie (viewport panelu z przewijaniem).

    Qt nie przekazuje w górę zdarzeń wysłanych z kodu, więc idziemy po rodzicach sami. Do okna nikt nie
    przyjął – zdarzenie przepada (pole w zwykłym oknie dialogowym).
    """
    gpos = e.globalPosition()
    w = owner
    while not w.isWindow():
        w = w.parentWidget()
        if w is None:
            return
        ev = QWheelEvent(w.mapFromGlobal(gpos), gpos, e.pixelDelta(), e.angleDelta(), e.buttons(),
                         e.modifiers(), e.phase(), e.inverted(), e.source())
        QApplication.sendEvent(w, ev)
        if ev.isAccepted():
            return


def _takes_click_focus(w: QWidget) -> bool:
    """Czy klik w ``w`` da komuś fokus (Qt szuka w górę do okna widżetu z ClickFocus)."""
    while w is not None:
        if w.isEnabled() and w.focusPolicy() & Qt.FocusPolicy.ClickFocus:
            return True
        if w.isWindow():
            return False
        w = w.parentWidget()
    return False


class WheelGuard(QObject):
    """Kółko nie zmienia pól bez fokusu – przewija panel pod spodem."""

    def eventFilter(self, obj, e):
        t = e.type()
        if t == _WHEEL:
            if isinstance(obj, QWidget):
                owner = guarded_owner(obj)
                if owner is not None and not has_focus_in(owner):
                    _forward(owner, e)
                    return True          # pole NIE dostaje zdarzenia
        elif t == _POLISH:
            # nowe pola: kółko nie daje fokusu (Qt daje go przed filtrami, więc trzeba zmienić politykę)
            if is_guarded(obj) and obj.focusPolicy() == Qt.FocusPolicy.WheelFocus:
                obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        elif t == _PRESS:
            # klik w tło (nic tam nie bierze fokusu) zdejmuje fokus z pola – inaczej kółko dalej by je zmieniało
            if isinstance(obj, QWidget) and not _takes_click_focus(obj):
                fw = obj.window().focusWidget()
                if fw is not None and guarded_owner(fw) is not None:
                    fw.clearFocus()
        return False


_guard: WheelGuard | None = None


def install_wheel_guard(app: QApplication) -> WheelGuard:
    global _guard
    if _guard is None:
        _guard = WheelGuard(app)
        app.installEventFilter(_guard)
    return _guard
