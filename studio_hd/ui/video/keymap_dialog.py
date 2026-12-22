"""Okno „Skróty klawiszowe – Tryb Wideo”: własne schematy i wykrywanie zajętych skrótów.

Schematów wbudowanych się nie zmienia – pierwsza zmiana w Base 1 / Base 2 tworzy ich kopię („Base 1 (własny)”).
Zajęty skrót jest nazwany od razu po naciśnięciu klawiszy: innej akcji można go zabrać („Przenieś tutaj”), a skrótów
całego programu (Zapisz, Cofnij…) użyć się nie da. Wszystko zapisuje dopiero OK.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QEvent, QKeyCombination, Qt, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video import keymap as KM

_KM = Qt.KeyboardModifier
_MODIFIERS = (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_AltGr, Qt.Key.Key_Meta,
              Qt.Key.Key_CapsLock, Qt.Key.Key_NumLock, Qt.Key.Key_ScrollLock, Qt.Key.Key_unknown)
_WARN = "#ffb020"                                    # jak QLabel#Warn w motywie


def _base_char(vk: int) -> str:
    """Znak klawisza bez Shift / AltGr na bieżącym układzie (Ctrl+Alt+L to „L”, nie „ł”; Shift+. to „.”, nie „>”)."""
    if not vk or sys.platform != "win32":
        return ""
    import ctypes
    c = ctypes.windll.user32.MapVirtualKeyW(vk, 2) & 0xFFFF          # MAPVK_VK_TO_CHAR
    return chr(c).upper() if 0x20 <= c < 0x7F else ""


def key_from_event(e) -> str:
    """Naciśnięte klawisze jako skrót („Ctrl+Shift+.”); "" – sam modyfikator albo klawisz Windows."""
    key, mods = e.key(), e.modifiers() & ~_KM.KeypadModifier
    if key in _MODIFIERS or mods & _KM.MetaModifier:
        return ""
    if key == Qt.Key.Key_Backtab:
        key = Qt.Key.Key_Tab
    elif key < 0x01000000:                           # klawisz ze znakiem (nie strzałka, F5, Delete…)
        c = _base_char(e.nativeVirtualKey())
        if not c and mods & _KM.ShiftModifier:
            c = KM.SHIFTED.get(chr(key), "")
        if c:
            key = Qt.Key(ord(c))
    return QKeySequence(QKeyCombination(mods, Qt.Key(key))).toString(QKeySequence.SequenceFormat.PortableText)


class KeyCapture(QLineEdit):
    """Pole, które zamiast tekstu przyjmuje skrót. Esc czyści, Tab przechodzi dalej."""

    captured = Signal(str)

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setPlaceholderText(tr("Kliknij tutaj i naciśnij klawisze…"))
        self.key = ""

    def set_key(self, key: str) -> None:
        self.key = key
        self.setText(KM.display([key]) if key else "")
        self.captured.emit(key)

    def event(self, e) -> bool:
        t = e.type()
        if t == QEvent.Type.ShortcutOverride:
            e.accept()
            return True
        if t == QEvent.Type.KeyPress:
            plain = not e.modifiers() & (_KM.ControlModifier | _KM.AltModifier | _KM.MetaModifier)
            if plain and e.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                return super().event(e)
            if e.key() == Qt.Key.Key_Escape:
                self.set_key("")
            else:
                key = key_from_event(e)
                if key:
                    self.set_key(key)
            e.accept()
            return True
        return super().event(e)


class KeymapDialog(QDialog):
    """``reserved`` – skróty całego okna programu: {skrót: nazwa polecenia}. Po OK wybrany schemat to ``scheme``."""

    def __init__(self, settings, sid: str, reserved: dict[str, str] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Skróty klawiszowe – Tryb Wideo"))
        self.resize(720, 640)
        self.settings = settings
        self.schemes = KM.all_schemes(settings)
        self.reserved = {KM.canon(k): v for k, v in (reserved or {}).items()}
        self.reserved[KM.canon("Esc")] = tr("Anuluj")
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Schemat skrótów")))
        self.combo = QComboBox()
        set_tip(self.combo, "Schemat skrótów")
        top.addWidget(self.combo, 1)
        self.b_new = self._button("Nowy schemat…", "plus", lambda: self.new_scheme())
        self.b_rename = self._button("Zmień nazwę schematu…", "pen", lambda: self.rename_scheme())
        self.b_delete = self._button("Usuń schemat", "trash", lambda: self.delete_scheme())
        for b in (self.b_new, self.b_rename, self.b_delete):
            top.addWidget(b)
        lay.addLayout(top)

        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Szukaj akcji albo skrótu…"))
        self.search.setClearButtonEnabled(True)
        clear = self.search.findChild(QAction, "_q_qlineeditclearaction")
        if clear is not None:
            set_tip(clear, "Wyczyść wyszukiwanie")
        self.search.textChanged.connect(lambda _t: self._filter())
        lay.addWidget(self.search)

        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setHeaderLabels([tr("Akcja"), tr("Skrót"), tr("Domyślnie")])
        head = self.tree.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2):
            head.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.items: dict[str, QTreeWidgetItem] = {}
        for aid, (label, *_keys) in KM.KEYS.items():
            it = QTreeWidgetItem([tr(label), "", ""])
            it.setData(0, Qt.ItemDataRole.UserRole, aid)
            self.items[aid] = it
        self.tree.addTopLevelItems(list(self.items.values()))
        lay.addWidget(self.tree, 1)

        self.capture = KeyCapture()
        lay.addWidget(self.capture)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(self.info.fontMetrics().height() * 2 + 4)     # układ nie skacze przy zmianie tekstu
        lay.addWidget(self.info)
        row = QHBoxLayout()
        self.b_assign = self._button("Przypisz skrót", None, lambda: self.assign())
        self.b_add = self._button("Dodaj jako kolejny", None, lambda: self.assign(add=True))
        self.b_clear = self._button("Usuń skrót", None, lambda: self.clear_action())
        self.b_reset = self._button("Przywróć domyślny skrót", None, lambda: self.reset_action())
        for b in (self.b_assign, self.b_add, self.b_clear, self.b_reset):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("OK"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

        self._fill_combo(KM.find(settings, sid).sid)
        self.combo.currentIndexChanged.connect(lambda _i: self._scheme_changed())
        self.capture.captured.connect(lambda _k: self._update_state())
        self.tree.currentItemChanged.connect(lambda *_a: self.capture.set_key(""))
        self.tree.itemDoubleClicked.connect(lambda *_a: self.capture.setFocus())
        self.tree.setCurrentItem(self.items["play"])
        self._scheme_changed()

    def _button(self, label: str, ic: str | None, slot) -> QPushButton:
        b = QPushButton(tr(label))
        if ic:
            b.setIcon(icon(ic))
        b.setAutoDefault(False)
        set_tip(b, label)
        b.clicked.connect(slot)
        return b

    # ------------------------------------------------------------ stan
    @property
    def scheme(self) -> KM.Scheme:
        return next(s for s in self.schemes if s.sid == self.combo.currentData())

    @property
    def action(self) -> str:
        it = self.tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it is not None and not it.isHidden() else ""

    def _fill_combo(self, sid: str) -> None:
        self.combo.blockSignals(True)
        self.combo.clear()
        for s in self.schemes:
            self.combo.addItem(s.name, s.sid)
        self.combo.setCurrentIndex(max(0, self.combo.findData(sid)))
        self.combo.blockSignals(False)

    def _scheme_changed(self) -> None:
        for b in (self.b_rename, self.b_delete):
            b.setEnabled(not self.scheme.builtin)
        self._refresh()

    def _refresh(self, message: str = "") -> None:
        sch = self.scheme
        now, base = sch.resolved(), KM.Scheme("", "", sch.base).resolved()
        for aid, it in self.items.items():
            it.setText(1, KM.display(now[aid]) or "—")
            it.setText(2, KM.display(base[aid]) or "—")
            f = it.font(1)
            f.setBold(now[aid] != base[aid])                  # zmienione względem bazy
            it.setFont(1, f)
        self._filter()
        self._update_state(message)

    def _filter(self) -> None:
        q = self.search.text().strip().casefold()
        for it in self.items.values():
            it.setHidden(bool(q) and q not in it.text(0).casefold() and q not in it.text(1).casefold())
        self._update_state()

    def _names(self, aids: list[str]) -> str:
        return ", ".join(f"„{tr(KM.KEYS[a][0])}”" for a in aids)

    def _update_state(self, message: str = "") -> None:
        """Komunikat o konflikcie, przyciski i wyróżnienie wiersza akcji, która ma już ten skrót."""
        key, aid, sch = self.capture.key, self.action, self.scheme
        owners = sch.owners(key) if key else []
        others = [a for a in owners if a != aid]
        blocked = self.reserved.get(KM.canon(key)) if key else None
        for a, it in self.items.items():
            brush = QBrush(QColor(_WARN)) if a in others and not blocked else QBrush()
            for c in range(3):
                it.setForeground(c, brush)
        shown = KM.display([key]) if key else ""
        warn = bool(blocked or others)
        if blocked:
            text = tr("Skrót {key} jest zajęty przez cały program: „{name}”. Wybierz inny.").format(key=shown,
                                                                                                   name=blocked)
        elif others:
            text = tr("Skrót {key} jest już używany: {names}. „Przenieś tutaj” zabierze go tamtej akcji.").format(
                key=shown, names=self._names(others))
        elif key and owners:
            text = tr("Ta akcja ma już skrót {key}.").format(key=shown)
        elif key:
            text = tr("Skrót {key} jest wolny.").format(key=shown)
        else:
            text = message or tr("Wybierz akcję z listy, kliknij pole powyżej i naciśnij klawisze.")
        self.info.setText(text)
        self.info.setObjectName("Warn" if warn else "Hint")
        self.info.style().unpolish(self.info)
        self.info.style().polish(self.info)
        can = bool(key and aid and not blocked)
        self.b_assign.setEnabled(can)
        self.b_assign.setText(tr("Przenieś tutaj") if others and not blocked else tr("Przypisz skrót"))
        self.b_add.setEnabled(can and aid not in owners and bool(sch.resolved()[aid]))
        self.b_clear.setEnabled(bool(aid and sch.resolved()[aid]))
        self.b_reset.setEnabled(bool(aid and sch.changed(aid)))

    # ------------------------------------------------------------ zmiana skrótów
    def _editable(self) -> str:
        """Schemat wbudowany → jego własna kopia. Zwraca komunikat o utworzeniu kopii (albo "")."""
        sch = self.scheme
        if not sch.builtin:
            return ""
        self._add(sch.copy(self._free_name(tr("{name} (własny)").format(name=sch.name))))
        return tr("{base} zostaje bez zmian – zmieniasz jego kopię „{name}”.").format(base=sch.name,
                                                                                    name=self.scheme.name) + " "

    def assign(self, add: bool = False) -> None:
        key, aid = self.capture.key, self.action
        if not key or not aid or KM.canon(key) in self.reserved:
            return
        msg = self._editable()
        taken = self.scheme.assign(aid, key, add)
        self.capture.set_key("")
        msg += tr("Przypisano {key}.").format(key=KM.display([key]))
        if taken:
            msg += " " + tr("Bez tego skrótu zostaje: {names}.").format(names=self._names(taken))
        self._refresh(msg)

    def clear_action(self) -> None:
        aid = self.action
        if aid:
            msg = self._editable()
            self.scheme.clear(aid)
            self._refresh(msg + tr("Usunięto skrót."))

    def reset_action(self) -> None:
        aid = self.action
        if not aid or self.scheme.builtin:
            return
        lost = self.scheme.reset(aid)
        msg = tr("Przywrócono domyślny skrót.")
        if lost:
            msg = tr("Skrót {key} zostaje przy: {names}. Najpierw zmień go tam.").format(
                key=KM.display(lost), names=self._names([a for k in lost for a in self.scheme.owners(k)]))
        self._refresh(msg)

    # ------------------------------------------------------------ schematy
    def _free_name(self, name: str) -> str:
        used = {s.name.casefold() for s in self.schemes}
        out, n = name, 2
        while out.casefold() in used:
            out, n = f"{name} {n}", n + 1
        return out

    def _add(self, sch: KM.Scheme) -> None:
        self.schemes.append(sch)
        self._fill_combo(sch.sid)
        self._scheme_changed()

    def new_scheme(self, name: str | None = None) -> None:
        """Nowy schemat – kopia aktualnie wybranego."""
        if name is None:
            name, ok = QInputDialog.getText(self, tr("Nowy schemat skrótów"), tr("Nazwa:"),
                                            text=self._free_name(tr("Mój schemat")))
            if not ok:
                return
        if name.strip():
            self._add(self.scheme.copy(self._free_name(name.strip())))

    def rename_scheme(self, name: str | None = None) -> None:
        sch = self.scheme
        if sch.builtin:
            return
        if name is None:
            name, ok = QInputDialog.getText(self, tr("Zmień nazwę"), tr("Nazwa:"), text=sch.name)
            if not ok:
                return
        name = name.strip()
        if name and name != sch.name:
            sch.name = ""                                    # zmiana samej wielkości liter to nie duplikat
            sch.name = self._free_name(name)
            self._fill_combo(sch.sid)

    def delete_scheme(self) -> None:
        """Usuwa własny schemat (bez pytania – „Anuluj” okna go przywraca) i wybiera ten, z którego powstał."""
        sch = self.scheme
        if sch.builtin:
            return
        self.schemes.remove(sch)
        self._fill_combo(sch.base)
        self._scheme_changed()

    def accept(self) -> None:
        KM.save_custom(self.settings, self.schemes)
        super().accept()

    def keyPressEvent(self, e) -> None:  # noqa: N802 - API Qt
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return                                            # Enter w wyszukiwarce nie zamyka okna
        super().keyPressEvent(e)
