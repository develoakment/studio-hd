"""Panel filtrów (nieniszczących) dla obrazów."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

from studio_hd.canvas.items import ImageItem
from studio_hd.core.filters import FILTERS, PRESETS, default_filter
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.widgets import ColorButton, SliderSpin, hint


class FiltersPanel(QWidget):
    commit_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.items: list[ImageItem] = []
        self.filters: list[dict] = []
        self._block = False
        self._apply_timer = QTimer(self)
        self._apply_timer.setSingleShot(True)
        self._apply_timer.setInterval(90)
        self._apply_timer.timeout.connect(self._push_to_items)
        self._commit_timer = QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.setInterval(500)
        self._commit_timer.timeout.connect(lambda: self.commit_requested.emit("Filtry"))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        self.info = hint(tr("Zaznacz obraz, aby dodać filtry. Oryginał zawsze zostaje nienaruszony."))
        lay.addWidget(self.info)
        row = QHBoxLayout()
        self.presets = QComboBox()
        self.presets.addItem(tr("Gotowe presety…"), "")
        for name in PRESETS:
            self.presets.addItem(tr(name), name)
        self.presets.activated.connect(self._apply_preset)
        row.addWidget(self.presets, 1)
        self.add_btn = QToolButton()
        self.add_btn.setIcon(icon("plus"))
        self.add_btn.setText(tr("Dodaj filtr"))
        self.add_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(self)
        for key, d in FILTERS.items():
            a = m.addAction(tr(d.label))
            a.triggered.connect(lambda _=False, k=key: self._add(k))
        self.add_btn.setMenu(m)
        row.addWidget(self.add_btn)
        lay.addLayout(row)
        self.list = QListWidget()
        self.list.setFixedHeight(150)
        self.list.currentRowChanged.connect(self._show_params)
        self.list.itemChanged.connect(self._on_check)
        lay.addWidget(self.list)
        ops = QHBoxLayout()
        for ic, tip, fn in (("chevron_up", "Przesuń filtr wyżej", lambda: self._move(-1)),
                            ("chevron_down", "Przesuń filtr niżej", lambda: self._move(1)),
                            ("trash", "Usuń filtr", self._remove)):
            b = QToolButton()
            b.setIcon(icon(ic))
            b.setToolTip(tr(tip))
            b.setProperty("tip_key", tip)
            b.clicked.connect(fn)
            ops.addWidget(b)
        ops.addStretch(1)
        clear = QPushButton(tr("Wyczyść wszystko"))
        clear.clicked.connect(self._clear)
        ops.addWidget(clear)
        lay.addLayout(ops)
        self.params_title = QLabel()
        self.params_title.setObjectName("SectionTitle")
        lay.addWidget(self.params_title)
        self.params = QWidget()
        self.params_form = QFormLayout(self.params)
        self.params_form.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.params)
        lay.addStretch(1)
        self._set_enabled(False)

    def _set_enabled(self, on: bool):
        for w in (self.presets, self.add_btn, self.list, self.params):
            w.setEnabled(on)

    def set_items(self, items) -> None:
        self.flush()
        self.items = [i for i in items if isinstance(i, ImageItem)]
        self._set_enabled(bool(self.items))
        self.filters = copy.deepcopy(self.items[0].props["filters"]) if self.items else []
        self.info.setVisible(not self.items)
        self._rebuild_list()

    def flush(self):
        if self._apply_timer.isActive():
            self._apply_timer.stop()
            self._push_to_items()
        if self._commit_timer.isActive():
            self._commit_timer.stop()
            self.commit_requested.emit("Filtry")

    def _rebuild_list(self, select: int | None = None) -> None:
        self._block = True
        self.list.clear()
        for f in self.filters:
            d = FILTERS.get(f["type"])
            li = QListWidgetItem(tr(d.label) if d else f["type"])
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            li.setCheckState(Qt.CheckState.Checked if f.get("enabled", True) else Qt.CheckState.Unchecked)
            self.list.addItem(li)
        self._block = False
        if self.filters:
            self.list.setCurrentRow(select if select is not None else len(self.filters) - 1)
        else:
            self._show_params(-1)

    def _show_params(self, row: int) -> None:
        while self.params_form.rowCount():
            self.params_form.removeRow(0)
        if row < 0 or row >= len(self.filters):
            self.params_title.setText("")
            return
        f = self.filters[row]
        d = FILTERS.get(f["type"])
        if not d:
            return
        self.params_title.setText(tr(d.label).upper())
        if not d.params:
            self.params_form.addRow(hint(tr("Ten filtr nie ma parametrów.")))
        for p in d.params:
            if p.kind == "color":
                w = ColorButton(f.get(p.key, p.default))
                w.color_changed.connect(lambda c, k=p.key, r=row: self._set_param(r, k, c))
            else:
                w = SliderSpin(p.min, p.max, p.step, 1 if p.step < 1 else 0)
                w.set_value(f.get(p.key, p.default))
                w.value_changed.connect(lambda v, k=p.key, r=row: self._set_param(r, k, v))
            self.params_form.addRow(tr(p.label), w)

    def _set_param(self, row: int, key: str, value) -> None:
        if row < len(self.filters):
            self.filters[row][key] = value
            self._changed()

    def _on_check(self, li: QListWidgetItem) -> None:
        if self._block:
            return
        r = self.list.row(li)
        self.filters[r]["enabled"] = li.checkState() == Qt.CheckState.Checked
        self._changed()

    def _add(self, key: str) -> None:
        self.filters.append(default_filter(key))
        self._rebuild_list()
        self._changed()

    def _apply_preset(self, idx: int) -> None:
        name = self.presets.itemData(idx)
        self.presets.setCurrentIndex(0)
        if not name:
            return
        self.filters = copy.deepcopy(PRESETS[name])
        self._rebuild_list()
        self._changed()

    def _move(self, d: int) -> None:
        r = self.list.currentRow()
        n = r + d
        if 0 <= r < len(self.filters) and 0 <= n < len(self.filters):
            self.filters[r], self.filters[n] = self.filters[n], self.filters[r]
            self._rebuild_list(n)
            self._changed()

    def _remove(self) -> None:
        r = self.list.currentRow()
        if 0 <= r < len(self.filters):
            del self.filters[r]
            self._rebuild_list(min(r, len(self.filters) - 1) if self.filters else None)
            self._changed()

    def _clear(self) -> None:
        self.filters = []
        self._rebuild_list()
        self._changed()

    def _changed(self) -> None:
        self._apply_timer.start()
        self._commit_timer.start()

    def _push_to_items(self) -> None:
        for it in self.items:
            it.set_prop("filters", copy.deepcopy(self.filters))
