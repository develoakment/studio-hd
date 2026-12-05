"""Lista znaczników i highlightów sekwencji (M – moment, H … H – zakres w trakcie oglądania)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QHBoxLayout, QLabel, QMenu, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.video import edit
from studio_hd.video.document import SequenceDocument
from studio_hd.video.media import format_duration
from studio_hd.video.timeline import ticks_to_s, ticks_to_timecode

C_COLOR, C_NAME, C_START, C_LEN, C_NOTE, C_SHORT = range(6)
EDITABLE = {C_NAME: "name", C_NOTE: "note"}


def _dot(color: str) -> QIcon:
    pm = QPixmap(12, 12)
    pm.fill(QColor(color))
    return QIcon(pm)


class MarkersPanel(QWidget):
    seek_requested = Signal(object)
    range_activated = Signal(str)            # dwuklik (poza nazwą i notatką): skok głowicy + zakres I/O
    short_requested = Signal(list)           # uid znaczników → „Utwórz Shorta”
    export_requested = Signal(str)           # eksport zakresu
    io_requested = Signal(str)               # „Ustaw I/O z zakresu”
    chapters_requested = Signal()            # okno „Rozdziały YouTube”
    selection_changed = Signal(list)         # zaznaczenie na liście zmienione przez użytkownika (→ linijka osi)
    short_open_requested = Signal(str)       # etap 27: dwuklik w kolumnie „Short” → zakładka Shorta (uid sekwencji)
    done_requested = Signal(list, bool)      # etap 27: „Gotowe (opublikowane)” – workspace synchronizuje z Shortem

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc: SequenceDocument | None = None
        self.short_name = lambda _uid: None   # ustawiane przez obszar roboczy: uid sekwencji → nazwa albo None
        self.short_done = lambda _uid: None   # etap 27: uid sekwencji → status ✓ Shorta (None – brak sekwencji)
        self.highlight_menu = None            # (menu, uid) – pozycje highlightu z obszaru roboczego (etap 26)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.count = QLabel()
        self.count.setObjectName("Dim")
        self.count.setWordWrap(True)
        top.addWidget(self.count, 1)
        self.only_ranges = QCheckBox(tr("Tylko zakresy"))
        set_tip(self.only_ranges, "Tylko zakresy")
        self.only_ranges.toggled.connect(self.refresh)
        top.addWidget(self.only_ranges)
        self.b_short = QToolButton()
        self.b_short.setIcon(icon("phone"))
        self.b_short.setAutoRaise(True)
        set_tip(self.b_short, "Utwórz Shorta z highlightu…")
        self.b_short.clicked.connect(lambda: self.short_requested.emit(self.selected_uids()))
        top.addWidget(self.b_short)
        self.b_chapters = QToolButton()
        self.b_chapters.setIcon(icon("flag"))
        self.b_chapters.setAutoRaise(True)
        set_tip(self.b_chapters, "Rozdziały YouTube…")
        self.b_chapters.clicked.connect(self.chapters_requested.emit)
        top.addWidget(self.b_chapters)
        self.b_del = QToolButton()
        self.b_del.setIcon(icon("trash"))
        self.b_del.setAutoRaise(True)
        set_tip(self.b_del, "Usuń znacznik")
        self.b_del.clicked.connect(self.delete_selected)
        top.addWidget(self.b_del)
        lay.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["", tr("Nazwa"), tr("Początek"), tr("Długość"), tr("Notatka"), tr("Short")])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(C_COLOR, 26)
        self.tree.setColumnWidth(C_NAME, 130)
        self.tree.setColumnWidth(C_START, 92)
        self.tree.setColumnWidth(C_LEN, 64)
        self.tree.setColumnWidth(C_NOTE, 110)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.itemChanged.connect(self._changed)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.tree, 1)
        self._filling = False
        self._sync_buttons()

    def set_document(self, doc: SequenceDocument | None) -> None:
        if self.doc is not None:
            try:
                self.doc.changed.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass
        self.doc = doc
        if doc is not None:
            doc.changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ lista
    def refresh(self) -> None:
        keep = set(self.selected_uids())
        self._filling = True
        self.tree.clear()
        markers = self.doc.seq.markers if self.doc else []
        fps = self.doc.seq.fps if self.doc else 30
        shown = [m for m in markers if edit.is_range(m) or not self.only_ranges.isChecked()]
        for m in shown:
            a, b = edit.marker_span(m)
            rng = edit.is_range(m)
            short = self.short_name(m["short"]) if m.get("short") else None
            done = self.short_done(m["short"]) if short else None     # ✓ z sekwencji Shorta (etap 27)
            if done is None:
                done = bool(m.get("done"))
            it = QTreeWidgetItem(["", m.get("name", ""), ticks_to_timecode(a, fps),
                                  format_duration(ticks_to_s(b - a)) if rng else "–", m.get("note", ""),
                                  ("✓ " if done else "") + (short or "")])
            it.setIcon(C_COLOR, _dot(m.get("color") or edit.MARKER_COLORS[0]))
            if m.get("chapter"):                        # rozdział YouTube – znaczek chorągiewki przy nazwie
                it.setIcon(C_NAME, icon("flag"))
                it.setToolTip(C_NAME, tr("Rozdział YouTube"))
            if short:
                it.setIcon(C_SHORT, icon("phone"))
                it.setToolTip(C_SHORT, tr("Short: {name} – dwuklik otwiera jego zakładkę").format(name=short))
                it.setData(C_SHORT, Qt.ItemDataRole.UserRole, m["short"])
            if rng and ticks_to_s(b - a) > edit.SHORT_WARN_S:
                it.setForeground(C_LEN, QColor("#ffb020"))
                it.setToolTip(C_LEN, tr("Dłuższy niż 60 s – za długi na klasycznego Shorta."))
            it.setData(0, Qt.ItemDataRole.UserRole, m["uid"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            self.tree.addTopLevelItem(it)
            if m["uid"] in keep:
                it.setSelected(True)
        n_r = sum(1 for m in markers if edit.is_range(m))
        n_c = sum(1 for m in markers if m.get("chapter"))
        if markers:
            txt = tr("Znaczniki: {n}, highlighty: {r}").format(n=len(markers) - n_r, r=n_r)
            if n_c:
                txt += ", " + tr("rozdziały: {c}").format(c=n_c)
            self.count.setText(txt)
        else:
            self.count.setText(tr("M – zaznacz moment, H … H – zaznacz highlight (początek i koniec) "
                                  "w trakcie oglądania."))
        self._filling = False
        self._sync_buttons()

    def _uid(self, it) -> str:
        return it.data(0, Qt.ItemDataRole.UserRole)

    def selected_uids(self) -> list[str]:
        return [self._uid(it) for it in self.tree.selectedItems()]

    def select(self, uids) -> None:
        """Zaznaczenie z zewnątrz (linijka osi) – bez ``selection_changed``."""
        uids = set(uids)
        was, self._filling = self._filling, True
        try:
            for i in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(i)
                it.setSelected(self._uid(it) in uids)
        finally:
            self._filling = was
        self._sync_buttons()

    def _selection_changed(self) -> None:
        self._sync_buttons()
        if not self._filling:
            self.selection_changed.emit(self.selected_uids())

    def _marker(self, uid: str) -> dict | None:
        return edit.find_marker(self.doc.seq, uid) if self.doc else None

    def _sync_buttons(self) -> None:
        has = bool(self.tree.selectedItems())
        self.b_del.setEnabled(has)
        self.b_short.setEnabled(has)

    # ------------------------------------------------------------------ zdarzenia
    def _clicked(self, it, _col=0) -> None:
        m = self._marker(self._uid(it))
        if m:
            self.seek_requested.emit(int(m["time"]))

    def _double(self, it, col=0) -> None:
        uid = self._uid(it)
        short = it.data(C_SHORT, Qt.ItemDataRole.UserRole)
        if col == C_SHORT and short:                 # etap 27: przejście do Shorta
            self.short_open_requested.emit(short)
            return
        if col in EDITABLE and self._marker(uid):    # dwuklik na nazwie / notatce – edycja w miejscu
            self.tree.editItem(it, col)
            return
        if self._marker(uid):
            self.range_activated.emit(uid)

    def _changed(self, it, col) -> None:
        if self._filling or self.doc is None:
            return
        if col not in EDITABLE:                  # kolumny czasu i Shorta są tylko do odczytu
            QTimer.singleShot(0, self.refresh)
            return
        uid, val = self._uid(it), it.text(col).strip()
        key = EDITABLE[col]
        m = self._marker(uid)
        if m is None or m.get(key, "") == val:
            return
        label = tr("Zmień nazwę znacznika") if key == "name" else tr("Notatka znacznika")
        self.doc.edit(label, lambda: edit.update_marker(self.doc.seq, uid, **{key: val}))

    def delete_selected(self) -> None:
        if self.doc is None:
            return
        uids = self.selected_uids()
        if uids:
            self.doc.edit(tr("Usuń znacznik"), lambda: [edit.remove_marker(self.doc.seq, u) for u in uids])

    def _done(self, uid: str) -> bool:
        mk = self._marker(uid)
        if mk is None:
            return False
        d = self.short_done(mk["short"]) if mk.get("short") else None
        return bool(mk.get("done")) if d is None else d

    def set_done(self, uids, on: bool) -> None:
        """„Gotowe (opublikowane)” bez obszaru roboczego (sam panel) – tylko znaczniki."""
        if self.doc is not None:
            self.doc.edit(tr("Gotowe (opublikowane)"),
                          lambda: [edit.update_marker(self.doc.seq, u, done=on) for u in uids])

    def _edit_cell(self, uid: str, col: int) -> None:
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if self._uid(it) == uid:
                self.tree.editItem(it, col)
                return

    def _menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if it is None or self.doc is None:
            return
        if not it.isSelected():
            self.tree.clearSelection()
            it.setSelected(True)
        m = self.build_menu(self._uid(it))
        if m is not None:
            m.exec(self.tree.viewport().mapToGlobal(pos))

    def build_menu(self, uid: str) -> QMenu | None:
        """Menu znacznika (zaznaczenie w liście) – bez ``exec`` (testy)."""
        mk = self._marker(uid)
        if mk is None or self.doc is None:
            return None
        uids = self.selected_uids() or [uid]
        m = QMenu(self)
        n = len(uids)
        m.addAction(icon("phone"), tr("Utwórz Shorta…") if n == 1 else tr("Utwórz Shorta z {n} highlightów…").format(n=n),
                    lambda: self.short_requested.emit(uids))
        a = m.addAction(icon("export"), tr("Eksportuj zakres…"), lambda: self.export_requested.emit(uid))
        a.setEnabled(edit.is_range(mk))
        a = m.addAction(icon("in_point"), tr("Ustaw I/O z zakresu"), lambda: self.io_requested.emit(uid))
        a.setEnabled(edit.is_range(mk))
        if self.highlight_menu is not None and n == 1 and edit.is_range(mk):
            self.highlight_menu(m, uid)              # etap 26: nowa sekwencja / kopia do innej sekwencji
        m.addSeparator()
        m.addAction(tr("Zmień nazwę"), lambda: self._edit_cell(uid, C_NAME))
        m.addAction(tr("Notatka"), lambda: self._edit_cell(uid, C_NOTE))
        cm = m.addMenu(tr("Kolor"))
        for c in edit.MARKER_COLORS:
            cm.addAction(_dot(c), c, lambda cc=c: self.doc.edit(
                tr("Kolor znacznika"), lambda: [edit.update_marker(self.doc.seq, u, color=cc) for u in uids]))
        done = all(self._done(u) for u in uids)
        a = m.addAction(icon("check"), tr("Gotowe (opublikowane)"), lambda: self.done_requested.emit(uids, not done))
        a.setCheckable(True)
        a.setChecked(done)
        chap = all(self._marker(u) and self._marker(u).get("chapter") for u in uids)
        a = m.addAction(icon("flag"), tr("Rozdział YouTube"), lambda: self.doc.edit(
            tr("Rozdział YouTube"), lambda: [edit.update_marker(self.doc.seq, u, chapter=not chap) for u in uids]))
        a.setCheckable(True)
        a.setChecked(chap)
        m.addAction(tr("Rozdziały YouTube…"), self.chapters_requested.emit)
        m.addSeparator()
        m.addAction(icon("trash"), tr("Usuń znacznik"), self.delete_selected)
        return m
