"""Wybór layoutu bazowego nowych grafik: pole w Ustawienia → Grafika i okno z galerią layoutów."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout,
                               QWidget)

from studio_hd.core import base_layout as BL
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.layouts_gallery import LayoutsGallery, layout_icon
from studio_hd.ui.tips import set_tip

THUMB = 96


class LayoutPicker(QDialog):
    """Galeria layoutów jednej orientacji (wbudowane i własne); dwuklik albo „Wybierz”. Wynik – ``layout_id()``."""

    def __init__(self, orientation: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Layout bazowy"))
        lay = QVBoxLayout(self)
        self.gallery = LayoutsGallery(compact=False, hint_text=tr("Dwuklik = wybierz ten layout."),
                                      menu_label=tr("Wybierz ten layout"))
        self.gallery.filter.setCurrentIndex(self.gallery.filter.findData(orientation))
        self.gallery.filter.setVisible(False)            # layout musi pasować do orientacji pola
        self.gallery.list.currentItemChanged.connect(lambda *_a: self._update_ok())
        self.gallery.apply_requested.connect(self._chosen)
        lay.addWidget(self.gallery, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText(tr("Wybierz"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._picked: dict | None = None
        self._update_ok()
        self.resize(820, 560)

    def _update_ok(self) -> None:
        self.ok.setEnabled(self.gallery.current_layout() is not None)

    def _chosen(self, layout: dict, _mode: str) -> None:
        self._picked = layout
        self.accept()

    def layout_id(self) -> str:
        lt = self._picked or self.gallery.current_layout()
        return BL.layout_id(lt) if lt else ""


class BaseLayoutField(QWidget):
    """Miniatura i nazwa layoutu bazowego, „Wybierz layout…” i usunięcie (pusta grafika)."""

    changed = Signal()

    def __init__(self, orientation: str, parent=None):
        super().__init__(parent)
        self.orientation = orientation
        self.value = ""
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.thumb = QLabel()
        self.thumb.setFixedSize(THUMB, THUMB)
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.thumb)
        self.name = QLabel()
        self.name.setWordWrap(True)
        lay.addWidget(self.name, 1)
        self.b_pick = QPushButton(tr("Wybierz layout…"))
        set_tip(self.b_pick, "Wybierz layout bazowy")
        self.b_pick.clicked.connect(self.pick)
        lay.addWidget(self.b_pick)
        self.b_clear = QToolButton()
        self.b_clear.setIcon(icon("trash"))
        set_tip(self.b_clear, "Bez layoutu bazowego")
        self.b_clear.clicked.connect(lambda: self.set_value("", True))
        lay.addWidget(self.b_clear)
        self.set_value("")

    def set_value(self, lid: str, user: bool = False) -> None:
        lt = BL.find(lid)
        self.value = lid if lt else ""                   # usunięty layout = pusta grafika
        self.thumb.setVisible(lt is not None)
        if lt is not None:
            self.thumb.setPixmap(layout_icon(lt).pixmap(QSize(THUMB, THUMB)))
        self.name.setText(tr(lt["name"]) if lt else tr("Brak – nowa grafika jest pusta"))
        self.b_clear.setEnabled(lt is not None)
        if user:
            self.changed.emit()

    def pick(self) -> None:
        dlg = LayoutPicker(self.orientation, self.window())
        if dlg.exec() and dlg.layout_id():
            self.set_value(dlg.layout_id(), True)
