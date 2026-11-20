"""Lista znaczników sekwencji (highlighty zaznaczane klawiszem M w trakcie oglądania)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.video import edit
from studio_hd.video.document import SequenceDocument
from studio_hd.video.timeline import ticks_to_timecode


def _dot(color: str) -> QIcon:
    pm = QPixmap(12, 12)
    pm.fill(QColor(color))
    return QIcon(pm)


class MarkersPanel(QWidget):
    seek_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc: SequenceDocument | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.count = QLabel()
        self.count.setStyleSheet("color:#9a9aab;")
        top.addWidget(self.count, 1)
        self.b_del = QToolButton()
        self.b_del.setIcon(icon("trash"))
        self.b_del.setAutoRaise(True)
        set_tip(self.b_del, "Usuń znacznik")
        self.b_del.clicked.connect(self.delete_selected)
        top.addWidget(self.b_del)
        lay.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Czas"), tr("Nazwa")])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 110)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.itemActivated.connect(self._activate)
        self.tree.itemClicked.connect(self._activate)
        self.tree.itemChanged.connect(self._renamed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.tree, 1)
        self._filling = False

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

    def refresh(self) -> None:
        self._filling = True
        self.tree.clear()
        markers = self.doc.seq.markers if self.doc else []
        for m in markers:
            it = QTreeWidgetItem([ticks_to_timecode(int(m["time"]), self.doc.seq.fps), m.get("name", "")])
            it.setIcon(0, _dot(m.get("color") or edit.MARKER_COLORS[0]))
            it.setData(0, Qt.ItemDataRole.UserRole, m["uid"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            self.tree.addTopLevelItem(it)
        self.count.setText(tr("Znaczniki: {n}").format(n=len(markers)) if markers else
                           tr("Naciśnij M w trakcie oglądania, aby zaznaczyć moment."))
        self._filling = False

    def _uid(self, it) -> str:
        return it.data(0, Qt.ItemDataRole.UserRole)

    def _activate(self, it, _col=0) -> None:
        if self.doc is None:
            return
        m = next((m for m in self.doc.seq.markers if m["uid"] == self._uid(it)), None)
        if m:
            self.seek_requested.emit(int(m["time"]))

    def _renamed(self, it, col) -> None:
        if self._filling or col != 1 or self.doc is None:
            return
        uid, name = self._uid(it), it.text(1).strip()
        self.doc.edit(tr("Zmień nazwę znacznika"), lambda: edit.update_marker(self.doc.seq, uid, name=name))

    def delete_selected(self) -> None:
        if self.doc is None:
            return
        uids = [self._uid(it) for it in self.tree.selectedItems()]
        if uids:
            self.doc.edit(tr("Usuń znacznik"), lambda: [edit.remove_marker(self.doc.seq, u) for u in uids])

    def _menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if it is None or self.doc is None:
            return
        uid = self._uid(it)
        m = QMenu(self)
        cm = m.addMenu(tr("Kolor"))
        for c in edit.MARKER_COLORS:
            cm.addAction(_dot(c), c, lambda cc=c: self.doc.edit(
                tr("Kolor znacznika"), lambda: edit.update_marker(self.doc.seq, uid, color=cc)))
        m.addAction(icon("trash"), tr("Usuń znacznik"), self.delete_selected)
        m.exec(self.tree.viewport().mapToGlobal(pos))
