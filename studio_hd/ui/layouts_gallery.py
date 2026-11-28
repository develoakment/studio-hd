"""Galeria layoutów (predefiniowanych i własnych) z miniaturami."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from studio_hd.canvas.scene import ArtboardScene
from studio_hd.core.formats import get_format
from studio_hd.core.layouts import builtin_layouts, delete_user_layout, layout_to_artboard, user_layouts
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.widgets import hint

_thumb_cache: dict[str, QIcon] = {}


def layout_icon(layout: dict, w: int = 220) -> QIcon:
    key = f"{layout.get('file') or layout['name']}:{layout['format']}:{len(layout['items'])}"
    if key in _thumb_cache:
        return _thumb_cache[key]
    sc = ArtboardScene(layout_to_artboard(layout))
    sc.show_sections = True
    scale = w / max(sc.aw, sc.ah)
    img = sc.render_image(scale)
    # sekcje nie są eksportowane – dorysowujemy je dla podglądu
    from PySide6.QtGui import QPainter
    sc.exporting = False
    p = QPainter(img)
    p.scale(scale, scale)
    for it in sc.sorted_items():
        if it.__class__.__name__ == "SectionItem":
            p.save()
            p.setTransform(it.sceneTransform(), True)
            p.scale(1, 1)
            it.paint(p, None)
            p.restore()
    p.end()
    pm = QPixmap(w, w)
    from studio_hd.ui.theme import current
    pm.fill(QColor(current().bg2))
    pp = QPainter(pm)
    pix = QPixmap.fromImage(img)
    pp.drawPixmap((w - pix.width()) // 2, (w - pix.height()) // 2, pix)
    pp.end()
    ic = QIcon(pm)
    _thumb_cache[key] = ic
    return ic


class LayoutsGallery(QWidget):
    apply_requested = Signal(dict, str)  # layout, mode: "new" | "replace" | "add"

    def __init__(self, parent=None, compact: bool = True, hint_text: str | None = None, menu_label: str | None = None):
        """``hint_text`` – własny opis nad listą; ``menu_label`` – menu kontekstowe z jedną pozycją (tryb „new”) zamiast
        trzech (okno „Nowa grafika”: każdy wybór to nowy artboard)."""
        super().__init__(parent)
        self.menu_label = menu_label
        self.setObjectName("Panel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 6)
        self.filter = QComboBox()
        self.filter.addItem(tr("Wszystkie formaty"), "")
        self.filter.addItem(tr("Poziome (YouTube…)"), "landscape")
        self.filter.addItem(tr("Pionowe (Rolki, Shorts…)"), "portrait")
        self.filter.addItem(tr("Kwadratowe"), "square")
        self.filter.addItem(tr("Moje layouty"), "mine")
        self.filter.currentIndexChanged.connect(lambda _i: self.refresh())
        lay.addWidget(self.filter)
        lay.addWidget(hint(hint_text or tr("Dwuklik = zastosuj do bieżącego artboardu. Prawy przycisk – więcej opcji.")))
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        size = 110 if compact else 170
        self.list.setIconSize(QSize(size, size))
        self.list.setGridSize(QSize(size + 16, size + 40))
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setWordWrap(True)
        self.list.itemDoubleClicked.connect(lambda li: self._emit(li, "replace" if compact else "new"))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)
        if compact:
            row = QHBoxLayout()
            b1 = QPushButton(icon("layout"), tr("Zastosuj"))
            b1.setProperty("tip_key", "Zastosuj layout")
            b1.clicked.connect(lambda: self.list.currentItem() and self._emit(self.list.currentItem(), "replace"))
            b2 = QPushButton(icon("new"), tr("Nowy projekt"))
            b2.setProperty("tip_key", "Nowy projekt z layoutu")
            b2.clicked.connect(lambda: self.list.currentItem() and self._emit(self.list.currentItem(), "new"))
            row.addWidget(b1)
            row.addWidget(b2)
            lay.addLayout(row)
        self._layouts: list[dict] = []
        self.refresh()

    def refresh(self) -> None:
        mode = self.filter.currentData()
        self._layouts = (user_layouts() if mode == "mine" else builtin_layouts() + user_layouts())
        self.list.clear()
        for i, lt in enumerate(self._layouts):
            f = get_format(lt["format"], lt["w"], lt["h"])
            if mode in ("landscape", "portrait", "square") and f.orientation != mode:
                continue
            label = tr(lt["name"]) + ("" if lt.get("builtin") else " ✎")
            li = QListWidgetItem(layout_icon(lt), label)
            li.setData(Qt.ItemDataRole.UserRole, i)
            li.setToolTip(f"{tr(lt['name'])}\n{tr(f.name)} {f.w}×{f.h}\n{tr(lt.get('description', ''))}")
            self.list.addItem(li)

    def current_layout(self) -> dict | None:
        li = self.list.currentItem()
        return self._layouts[li.data(Qt.ItemDataRole.UserRole)] if li is not None else None

    def _emit(self, li: QListWidgetItem, mode: str) -> None:
        self.apply_requested.emit(self._layouts[li.data(Qt.ItemDataRole.UserRole)], mode)

    def _menu(self, pos) -> None:
        li = self.list.itemAt(pos)
        if not li:
            return
        lt = self._layouts[li.data(Qt.ItemDataRole.UserRole)]
        m = QMenu(self)
        if self.menu_label:
            m.addAction(icon("plus"), self.menu_label, lambda: self._emit(li, "new"))
        else:
            m.addAction(icon("layout"), tr("Zastąp bieżący artboard"), lambda: self._emit(li, "replace"))
            m.addAction(icon("plus"), tr("Dodaj elementy do artboardu"), lambda: self._emit(li, "add"))
            m.addAction(icon("new"), tr("Nowy projekt z layoutu"), lambda: self._emit(li, "new"))
        if not lt.get("builtin"):
            m.addSeparator()
            m.addAction(icon("trash", "#ff6b6b"), tr("Usuń layout"), lambda: self._delete(lt))
        m.exec(self.list.mapToGlobal(pos))

    def _delete(self, lt: dict) -> None:
        if QMessageBox.question(self, tr("Usuń layout"), tr("Usunąć ten layout?")) == QMessageBox.StandardButton.Yes:
            delete_user_layout(lt["file"])
            _thumb_cache.clear()
            self.refresh()
