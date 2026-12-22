"""Okno „Odcinki z OBS”: foldery odcinków założone przez skrypt OBS, które czekają na projekt Studio-HD."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout)

from studio_hd.core import obs_bridge as OB
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import hint


def pending(settings) -> list[OB.PendingEpisode]:
    """Odcinki czekające w folderze bazowym z Ustawień → OBS (także ten, który się nagrywa)."""
    opts = OB.load_settings(settings)
    return OB.pending_episodes(opts.base) if opts.episodes else []


def ready(settings) -> list[OB.PendingEpisode]:
    return [e for e in pending(settings) if not e.busy]


def summary(eps: list[OB.PendingEpisode]) -> str:
    """„Odcinek 044” albo „Odcinek 044 (+2)”."""
    return eps[0].name + (f" (+{len(eps) - 1})" if len(eps) > 1 else "") if eps else ""


class ObsEpisodesDialog(QDialog):
    """Wybór odcinka i jego tytułu. Po „Utwórz projekt” ``value()`` → ``{"root", "title"}``."""

    def __init__(self, settings, parent=None, episodes: list[OB.PendingEpisode] | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Odcinki z OBS"))
        self.setMinimumWidth(540)
        self.settings = settings
        self.episodes = pending(settings) if episodes is None else episodes
        lay = QVBoxLayout(self)
        lay.addWidget(hint(tr("Te nagrania mają już folder odcinka, ale nie mają projektu. Studio-HD zapisze projekt w "
                              "tym folderze i wstawi nagranie na oś czasu razem ze znacznikami.")))
        self.list = QListWidget()
        self.list.setMinimumHeight(130)
        set_tip(self.list, "Odcinki z OBS")
        for ep in self.episodes:
            it = QListWidgetItem(icon("record" if ep.busy else "film"), self._label(ep))
            it.setToolTip(str(ep.root))
            if ep.busy:
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.list.addItem(it)
        self.list.currentRowChanged.connect(self._select)
        self.list.itemDoubleClicked.connect(lambda _it: self.accept())
        lay.addWidget(self.list)
        self.empty = hint(tr("Nie ma nowych nagrań. Skrypt do OBS-a włączysz w Ustawieniach → OBS."))
        self.empty.setVisible(not self.episodes)
        lay.addWidget(self.empty)
        form = QFormLayout()
        self.title = QLineEdit()
        self.title.setPlaceholderText(tr("np. Boss fight"))
        set_tip(self.title, "Tytuł odcinka z OBS")
        self.title.textChanged.connect(lambda *_a: self._preview())
        form.addRow(tr("Tytuł"), self.title)
        self.preview = QLabel()
        self.preview.setObjectName("Hint")
        self.preview.setWordWrap(True)
        form.addRow("", self.preview)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.b_show = QPushButton(icon("folder_open"), tr("Pokaż w folderze"))
        set_tip(self.b_show, "Pokaż folder odcinka")
        self.b_show.clicked.connect(self._reveal)
        row.addWidget(self.b_show)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.b_ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.b_ok.setText(tr("Utwórz projekt"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)
        first = next((i for i, e in enumerate(self.episodes) if not e.busy), -1)
        self.list.setCurrentRow(first)
        self._select(first)

    @staticmethod
    def _label(ep: OB.PendingEpisode) -> str:
        parts = [ep.name]
        if len(ep.recordings) > 1:
            parts.append(tr("nagrania: {n}").format(n=len(ep.recordings)))
        marks = sum(len(OB.read_markers(r)) for r in ep.recordings) if not ep.busy else 0
        if marks:
            parts.append(tr("znaczniki: {n}").format(n=marks))
        if ep.busy:
            parts.append(tr("OBS jeszcze nagrywa"))
        return "    ·    ".join(parts)

    def current(self) -> OB.PendingEpisode | None:
        r = self.list.currentRow()
        ep = self.episodes[r] if 0 <= r < len(self.episodes) else None
        return ep if ep is not None and not ep.busy else None

    def _select(self, _row: int) -> None:
        ep = self.current()
        self.title.setText(ep.title if ep else "")
        self.title.setEnabled(ep is not None)
        self.b_ok.setEnabled(ep is not None)
        self.b_show.setEnabled(ep is not None)
        self._preview()

    def _preview(self) -> None:
        ep = self.current()
        name = OB.episode_name(ep, self.title.text()) if ep else ""
        self.preview.setText(name)
        self.preview.setToolTip(str(ep.root.with_name(name)) if ep else "")

    def _reveal(self) -> None:
        ep = self.current()
        if ep is not None:
            from studio_hd.diagnostics import open_folder
            open_folder(Path(ep.root))

    def value(self) -> dict | None:
        ep = self.current()
        return {"root": str(ep.root), "title": self.title.text().strip()} if ep is not None else None

    def accept(self) -> None:
        if self.current() is not None:
            super().accept()
