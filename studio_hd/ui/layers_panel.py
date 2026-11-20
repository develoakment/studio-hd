"""Panel warstw: kolejność, widoczność, blokada, nazwy."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
                               QToolButton, QVBoxLayout, QWidget)

from studio_hd.canvas.items import ROLES, ImageItem, SectionItem, ShapeItem, StrokeItem, TextItem
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon, pixmap

TYPE_ICONS = {TextItem: "text", ShapeItem: "shape", ImageItem: "image", StrokeItem: "pen", SectionItem: "section"}


class _Row(QWidget):
    def __init__(self, panel: "LayersPanel", item):
        super().__init__()
        self.item = item
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 1, 2, 1)
        lay.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(pixmap(TYPE_ICONS.get(type(item), "rect"), "#9a9aab", 16))
        lay.addWidget(ic)
        name = QLabel(item.display_name())
        name.setStyleSheet("background:transparent;")
        lay.addWidget(name, 1)
        role = item.props.get("role")
        if role:
            tag = QLabel(tr(ROLES[role][0]))
            tag.setStyleSheet(f"background:{ROLES[role][1]};color:#111;border-radius:4px;padding:0 5px;font-size:10px;")
            lay.addWidget(tag)
        eye = QToolButton()
        eye.setIcon(icon("eye" if item.props.get("visible", True) else "eye_off",
                         "#c8c8d2" if item.props.get("visible", True) else "#5d5d6b"))
        eye.setIconSize(QSize(15, 15))
        eye.setToolTip(tr("Pokaż / ukryj"))
        eye.clicked.connect(lambda: panel.toggle(item, "visible"))
        lock = QToolButton()
        locked = item.props.get("locked")
        lock.setIcon(icon("lock" if locked else "unlock", "#ffb020" if locked else "#5d5d6b"))
        lock.setIconSize(QSize(15, 15))
        lock.setToolTip(tr("Zablokuj / odblokuj"))
        lock.clicked.connect(lambda: panel.toggle(item, "locked"))
        lay.addWidget(eye)
        lay.addWidget(lock)


class LayersPanel(QWidget):
    commit_requested = Signal(str)
    action_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.scene = None
        self._block = False
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.itemSelectionChanged.connect(self._on_list_selection)
        self.list.itemDoubleClicked.connect(self._rename)
        self.list.model().rowsMoved.connect(self._on_rows_moved)
        bar = QHBoxLayout()
        bar.setContentsMargins(4, 2, 4, 4)
        for ic, tip, act in (("front", "Na wierzch", "to_front"), ("chevron_up", "Wyżej", "forward"),
                             ("chevron_down", "Niżej", "backward"), ("back", "Na spód", "to_back"),
                             ("group", "Grupuj / rozgrupuj", "toggle_group"), ("duplicate", "Duplikuj", "duplicate"),
                             ("trash", "Usuń", "delete")):
            b = QToolButton()
            b.setIcon(icon(ic))
            b.setToolTip(tr(tip))
            b.clicked.connect(lambda _=False, a=act: self.action_requested.emit(a))
            bar.addWidget(b)
        bar.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.list, 1)
        lay.addLayout(bar)

    def set_scene(self, scene) -> None:
        self.scene = scene
        self.rebuild()

    def rebuild(self) -> None:
        self._block = True
        self.list.clear()
        if self.scene is None:
            self._block = False
            return
        for it in sorted(self.scene.design_items(), key=lambda i: -i.zValue()):
            li = QListWidgetItem()
            li.setData(Qt.ItemDataRole.UserRole, it.uid)
            li.setSizeHint(QSize(100, 30))
            self.list.addItem(li)
            self.list.setItemWidget(li, _Row(self, it))
            if it.isSelected():
                li.setSelected(True)
        self._block = False

    def sync_selection(self) -> None:
        if self.scene is None:
            return
        self._block = True
        sel = {i.uid for i in self.scene.selected()}
        for n in range(self.list.count()):
            li = self.list.item(n)
            li.setSelected(li.data(Qt.ItemDataRole.UserRole) in sel)
        self._block = False

    def _on_list_selection(self) -> None:
        if self._block or self.scene is None:
            return
        uids = {li.data(Qt.ItemDataRole.UserRole) for li in self.list.selectedItems()}
        self.scene.blockSignals(True)
        for it in self.scene.design_items():
            it.setSelected(it.uid in uids)
        self.scene.blockSignals(False)
        self.scene.selectionChanged.emit()

    def _on_rows_moved(self, *_a) -> None:
        if self.scene is None:
            return
        n = self.list.count()
        for i in range(n):
            uid = self.list.item(i).data(Qt.ItemDataRole.UserRole)
            it = self.scene.item_by_uid(uid)
            if it:
                it.setZValue(n - i)
        self.commit_requested.emit("Zmiana kolejności")
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self.rebuild)

    def _rename(self, li: QListWidgetItem) -> None:
        it = self.scene.item_by_uid(li.data(Qt.ItemDataRole.UserRole)) if self.scene else None
        if not it:
            return
        name, ok = QInputDialog.getText(self, tr("Zmień nazwę"), tr("Nazwa warstwy:"), text=it.display_name())
        if ok:
            it.set_prop("name", name)
            self.commit_requested.emit("Zmiana nazwy")
            self.rebuild()

    def toggle(self, item, key: str) -> None:
        item.set_prop(key, not item.props.get(key, key == "visible"))
        if key == "locked" and item.props["locked"]:
            item.setSelected(False)
        self.commit_requested.emit("Widoczność" if key == "visible" else "Blokada")
        self.rebuild()
