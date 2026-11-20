"""Okno „Odszukaj brakujące pliki” – nagrania i audio projektu przeniesione albo na odłączonym dysku."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QMessageBox, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import hint
from studio_hd.video.media import MEDIA_EXT, format_duration
from studio_hd.video.timeline import MediaPool


class RelinkDialog(QDialog):
    def __init__(self, pool: MediaPool, parent=None):
        super().__init__(parent)
        self.pool = pool
        self.changed = False
        self.setWindowTitle(tr("Odszukaj brakujące pliki"))
        self.resize(760, 380)
        lay = QVBoxLayout(self)
        lay.addWidget(hint(tr("Tych plików wideo/audio nie ma pod zapisaną ścieżką (przeniesione, zmieniona nazwa "
                              "folderu albo odłączony dysk). Wskaż folder – program sam znajdzie wszystkie pliki "
                              "po nazwie i zawartości – albo wskaż pojedynczy plik.")))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Plik"), tr("Długość"), tr("Ostatnie położenie"), tr("Stan")])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 200)
        self.tree.setColumnWidth(1, 70)
        self.tree.setColumnWidth(2, 330)
        self.tree.itemDoubleClicked.connect(lambda _it, _c: self._pick_file())
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        b_dir = QPushButton(icon("folder_open"), tr("Szukaj w folderze…"))
        set_tip(b_dir, "Szukaj w folderze")
        b_dir.clicked.connect(self._search_folder)
        b_file = QPushButton(icon("search"), tr("Wskaż plik…"))
        set_tip(b_file, "Wskaż plik")
        b_file.clicked.connect(self._pick_file)
        row.addWidget(b_dir)
        row.addWidget(b_file)
        row.addStretch(1)
        self.close_btn = QPushButton(tr("Pomiń"))
        set_tip(self.close_btn, "Pomiń brakujące pliki")
        self.close_btn.clicked.connect(self.accept)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self._refs = list(pool.missing())
        self.refresh()

    def refresh(self) -> None:
        self.tree.clear()
        for r in self._refs:
            ok = not r.missing
            it = QTreeWidgetItem([r.display_name, format_duration(r.info.duration),
                                  r.path, tr("Odnaleziony") if ok else tr("Brak")])
            it.setData(0, Qt.ItemDataRole.UserRole, r.uid)
            it.setIcon(0, icon("film" if r.info.has_video else "music"))
            it.setForeground(3, QColor("#7ee08a" if ok else "#ff8a8a"))
            self.tree.addTopLevelItem(it)
        if self._refs and self.tree.currentItem() is None:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        left = sum(r.missing for r in self._refs)
        self.close_btn.setText(tr("Gotowe") if not left else tr("Pomiń"))

    def _search_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Folder z nagraniami"))
        if not d:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            found = self.pool.search_folder(d)
        finally:
            QApplication.restoreOverrideCursor()
        self.changed |= bool(found)
        self.refresh()
        left = sum(r.missing for r in self._refs)
        QMessageBox.information(self, tr("Odszukaj brakujące pliki"),
                                tr("Odnaleziono") + f": {len(found)}" + (f"\n{tr('Nadal brak')}: {left}" if left else ""))

    def _pick_file(self) -> None:
        it = self.tree.currentItem()
        if it is None:
            return
        uid = it.data(0, Qt.ItemDataRole.UserRole)
        ref = self.pool.get(uid)
        exts = " ".join("*" + e for e in sorted(MEDIA_EXT))
        start = str(Path(ref.path).parent) if Path(ref.path).parent.is_dir() else ""
        f, _ = QFileDialog.getOpenFileName(self, tr("Wskaż plik") + f": {ref.display_name}", start,
                                           f"{tr('Wideo i audio')} ({exts})")
        if not f:
            return
        if not self.pool.relink(uid, f):
            q = QMessageBox.question(self, tr("Wskaż plik"),
                                     tr("Wybrany plik różni się od oryginału (inna zawartość). Użyć go mimo to?"))
            if q != QMessageBox.StandardButton.Yes:
                return
            self.pool.relink(uid, f, force=True)
        self.changed = True
        # inne brakujące pliki z tego samego folderu odnajdą się same
        self.pool.search_folder(Path(f).parent, max_files=5000)
        self.refresh()
