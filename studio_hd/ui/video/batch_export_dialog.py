"""Okno „Eksportuj Shortsy…”: wiele sekwencji pionowych naraz – wspólny folder, wzorzec nazwy i ustawienia jakości;
postęp „Short 3 z 7 – 45 %”, pominięcie bieżącego, anulowanie całości i raport na końcu."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QProgressBar, QPushButton, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.export_dialog import ExportSettings, _clock, _fmt_size, default_dir, safe_name
from studio_hd.video import export as E
from studio_hd.video.media import format_duration
from studio_hd.video.timeline import MediaPool, Sequence, ticks_to_s

DEFAULT_PATTERN = "{sekwencja} – {highlight}"
WARN_S = 60.0


def batch_file_name(seq: Sequence, pattern: str = DEFAULT_PATTERN, project: str = "") -> str:
    """Nazwa pliku Shorta: wzorzec z {sekwencja} (źródło), {highlight}, {nazwa} (sekwencja pionowa), {projekt}.
    Sekwencja pionowa bez highlightu (z całej sekwencji) – jej nazwa."""
    o = seq.origin or {}
    hl, src = (o.get("name") or "").strip(), (o.get("seq_name") or "").strip()
    pattern = (pattern or "").strip() or DEFAULT_PATTERN
    if not hl and ("{highlight}" in pattern or "{sekwencja}" in pattern):
        base = seq.name
    else:
        base = (pattern.replace("{sekwencja}", src or seq.name).replace("{highlight}", hl or seq.name)
                .replace("{nazwa}", seq.name).replace("{projekt}", project or ""))
    return safe_name(base.strip(" –-")) + ".mp4"


def vertical_sequences(sequences: list[Sequence]) -> list[Sequence]:
    return [s for s in sequences if s.height > s.width and s.duration > 0]


class BatchRunner(QObject):
    """Kolejka ``export_many`` w zwykłym wątku Pythona (jak ``ExportRunner``)."""

    started = Signal(int, int, str)
    progress = Signal(int, int, int, int, float, float)     # plik, plików, klatka, klatek, zostało s, kl/s
    stage = Signal(int, int, str, float)
    finished = Signal(object)                               # BatchResult

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancel_event = threading.Event()
        self.skip_event = threading.Event()
        self.thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, jobs: list[E.ExportJob]) -> None:
        self.cancel_event.clear()
        self.skip_event.clear()

        def run():
            res = E.export_many(jobs, progress=lambda *a: self.progress.emit(*a), cancel=self.cancel_event,
                                skip=self.skip_event, stage=lambda i, n, t, f: self.stage.emit(i, n, t, float(f)),
                                started=lambda i, n, p: self.started.emit(i, n, p))
            self.finished.emit(res)
        self.thread = threading.Thread(target=run, name="studiohd-batch-export", daemon=True)
        self.thread.start()

    def skip(self) -> None:
        self.skip_event.set()

    def cancel(self, wait: float = 10.0) -> None:
        self.cancel_event.set()
        if self.thread is not None:
            self.thread.join(wait)


class BatchExportDialog(QDialog):
    def __init__(self, sequences: list[Sequence], pool: MediaPool, project_name: str, settings: QSettings,
                 parent=None, checked: set[str] | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Eksportuj Shortsy"))
        self.setMinimumWidth(640)
        self.seqs = vertical_sequences(sequences)
        self.pool, self.settings, self.project_name = pool, settings, project_name
        self.result: E.BatchResult | None = None
        self.runner = BatchRunner(self)
        self.runner.started.connect(self._on_started)
        self.runner.progress.connect(self._on_progress)
        self.runner.stage.connect(self._on_stage)
        self.runner.finished.connect(self._on_finished)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(tr("Sekwencje pionowe do eksportu:")))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Sekwencja"), tr("Długość"), tr("Plik")])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 220)
        self.tree.setColumnWidth(1, 70)
        for s in self.seqs:
            it = QTreeWidgetItem([s.name, format_duration(ticks_to_s(s.duration)), ""])
            it.setData(0, Qt.ItemDataRole.UserRole, s.uid)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked if checked is None or s.uid in checked
                             else Qt.CheckState.Unchecked)
            if ticks_to_s(s.duration) > WARN_S:
                it.setForeground(1, Qt.GlobalColor.darkYellow)
                it.setToolTip(1, tr("Dłuższy niż 60 s – za długi na klasycznego Shorta."))
            self.tree.addTopLevelItem(it)
        self.tree.itemChanged.connect(self._refresh)
        lay.addWidget(self.tree, 1)
        sel = QHBoxLayout()
        self.b_all = QToolButton()
        self.b_all.setText(tr("Zaznacz wszystkie"))
        set_tip(self.b_all, "Zaznacz wszystkie sekwencje")
        self.b_all.clicked.connect(lambda: self._check_all(True))
        self.b_none = QToolButton()
        self.b_none.setText(tr("Odznacz wszystkie"))
        set_tip(self.b_none, "Odznacz wszystkie sekwencje")
        self.b_none.clicked.connect(lambda: self._check_all(False))
        sel.addWidget(self.b_all)
        sel.addWidget(self.b_none)
        sel.addStretch(1)
        lay.addLayout(sel)

        form = QFormLayout()
        row = QHBoxLayout()
        self.folder = QLineEdit(str(settings.value("video/batch_dir", "") or default_dir(settings)))
        set_tip(self.folder, "Folder Shortsów")
        row.addWidget(self.folder, 1)
        self.b_browse = QToolButton()
        self.b_browse.setIcon(icon("open"))
        set_tip(self.b_browse, "Wybierz folder")
        self.b_browse.clicked.connect(self._browse)
        row.addWidget(self.b_browse)
        form.addRow(tr("Folder"), row)
        self.pattern = QLineEdit(str(settings.value("video/batch_pattern", DEFAULT_PATTERN) or DEFAULT_PATTERN))
        set_tip(self.pattern, "Wzorzec nazwy pliku")
        self.pattern.textChanged.connect(self._refresh)
        form.addRow(tr("Nazwa pliku"), self.pattern)
        hint = QLabel(tr("{sekwencja} – film źródłowy, {highlight} – nazwa highlightu, {nazwa} – sekwencja pionowa. "
                         "Istniejące pliki nie są nadpisywane (dopisuje się „ (2)”)."))
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9a9aab;")
        form.addRow("", hint)
        lay.addLayout(form)
        first = self.seqs[0] if self.seqs else Sequence("", "", 1080, 1920)
        self.opts = ExportSettings((first.width, first.height), first.fps, settings)
        self.opts.changed.connect(self._refresh)
        lay.addWidget(self.opts)

        self.progress_box = QWidget()
        pl = QVBoxLayout(self.progress_box)
        pl.setContentsMargins(0, 8, 0, 0)
        self.bar_all = QProgressBar()
        self.bar_all.setRange(0, 1000)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.status = QLabel()
        self.status.setWordWrap(True)
        pl.addWidget(self.bar_all)
        pl.addWidget(self.bar)
        pl.addWidget(self.status)
        self.progress_box.setVisible(False)
        lay.addWidget(self.progress_box)
        self.report = QLabel()
        self.report.setWordWrap(True)
        self.report.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.report.setVisible(False)
        lay.addWidget(self.report)

        btns = QHBoxLayout()
        self.b_folder = QPushButton(icon("folder_open"), tr("Pokaż w folderze"))
        set_tip(self.b_folder, "Pokaż w folderze")
        self.b_folder.clicked.connect(self._reveal)
        self.b_folder.setVisible(False)
        btns.addWidget(self.b_folder)
        btns.addStretch(1)
        self.b_skip = QPushButton(tr("Pomiń bieżący"))
        set_tip(self.b_skip, "Pomiń bieżący plik")
        self.b_skip.clicked.connect(self.runner.skip)
        self.b_skip.setVisible(False)
        btns.addWidget(self.b_skip)
        self.b_export = QPushButton(icon("export"), tr("Eksportuj"))
        self.b_export.setObjectName("Primary")
        set_tip(self.b_export, "Eksportuj Shortsy")
        self.b_export.clicked.connect(self.start)
        self.b_close = QPushButton(tr("Zamknij"))
        set_tip(self.b_close, "Anuluj eksport seryjny")
        self.b_close.clicked.connect(self._close_or_cancel)
        btns.addWidget(self.b_export)
        btns.addWidget(self.b_close)
        lay.addLayout(btns)
        self._form_widgets = [self.tree, self.folder, self.b_browse, self.pattern, self.b_all, self.b_none]
        self._t0 = 0.0
        self._n = 0
        self._refresh()

    # ------------------------------------------------------------------ lista
    def _items(self):
        for i in range(self.tree.topLevelItemCount()):
            yield self.tree.topLevelItem(i)

    def chosen(self) -> list[Sequence]:
        by_uid = {s.uid: s for s in self.seqs}
        return [by_uid[it.data(0, Qt.ItemDataRole.UserRole)] for it in self._items()
                if it.checkState(0) == Qt.CheckState.Checked]

    def _check_all(self, on: bool) -> None:
        for it in self._items():
            it.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _refresh(self, *_a) -> None:
        self.tree.blockSignals(True)
        by_uid = {s.uid: s for s in self.seqs}
        for it in self._items():
            s = by_uid[it.data(0, Qt.ItemDataRole.UserRole)]
            it.setText(2, batch_file_name(s, self.pattern.text(), self.project_name))
        self.tree.blockSignals(False)
        ch = self.chosen()
        self.opts.update_estimate(sum(ticks_to_s(s.duration) for s in ch), len(ch))
        if not self.runner.running:
            self.b_export.setEnabled(bool(ch) and bool(self.opts.names))

    def jobs(self) -> list[E.ExportJob]:
        folder = Path(self.folder.text().strip() or default_dir(self.settings))
        return [self.opts.apply(E.ExportJob(s, self.pool, str(folder / batch_file_name(
            s, self.pattern.text(), self.project_name)))) for s in self.chosen()]

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Folder Shortsów"), self.folder.text())
        if d:
            self.folder.setText(d)

    # ------------------------------------------------------------------ eksport
    def start(self) -> None:
        jobs = self.jobs()
        if not jobs:
            return
        self.settings.setValue("video/batch_dir", str(Path(jobs[0].path).parent))
        self.settings.setValue("video/batch_pattern", self.pattern.text().strip() or DEFAULT_PATTERN)
        self.opts.remember(self.settings)
        for w in self._form_widgets:
            w.setEnabled(False)
        self.opts.set_enabled(False)
        self.b_export.setEnabled(False)
        self.b_folder.setVisible(False)
        self.report.setVisible(False)
        self.b_skip.setVisible(True)
        self.b_close.setText(tr("Anuluj wszystko"))
        self.progress_box.setVisible(True)
        self.bar.setValue(0)
        self.bar_all.setValue(0)
        self.status.setText(tr("Przygotowanie…"))
        self._t0 = time.perf_counter()
        self._n = len(jobs)
        self.runner.start(jobs)

    def _overall(self, i: int, n: int, frac: float) -> None:
        self.bar_all.setValue(int(1000 * (i + frac) / max(1, n)))
        self.bar.setValue(int(1000 * frac))

    def _on_started(self, i: int, n: int, path: str) -> None:
        self._overall(i, n, 0.0)
        self.status.setText(tr("Short {i} z {n}: {name}").format(i=i + 1, n=n, name=Path(path).name))

    def _on_stage(self, i: int, n: int, text: str, frac: float) -> None:
        self._overall(i, n, 0.0)
        self.status.setText(tr("Short {i} z {n} – {stage} {p} %").format(i=i + 1, n=n, stage=tr(text),
                                                                         p=int(round(100 * frac))))

    def _on_progress(self, i: int, n: int, frame: int, total: int, eta: float, fps: float) -> None:
        frac = frame / max(1, total)
        self._overall(i, n, frac)
        self.status.setText(tr("Short {i} z {n} – {p} %  ·  zostało ok. {eta}").format(
            i=i + 1, n=n, p=int(100 * frac), eta=_clock(eta)))

    def _on_finished(self, res: E.BatchResult) -> None:
        self.result = res
        for w in self._form_widgets:
            w.setEnabled(True)
        self.opts.set_enabled(True)
        self.b_skip.setVisible(False)
        self.b_close.setText(tr("Zamknij"))
        self._refresh()
        ok = res.of("ok")
        self.bar.setValue(1000 if ok else 0)
        self.bar_all.setValue(1000 if not res.cancelled else self.bar_all.value())
        head = tr("Gotowe: {ok} z {n} w {t}.").format(ok=len(ok), n=len(res.items), t=_clock(res.seconds))
        if res.cancelled:
            head = tr("Eksport przerwany: gotowe {ok} z {n} – niedokończony plik został usunięty.").format(
                ok=len(ok), n=len(res.items))
        self.status.setText(head)
        lines = []
        for it in res.items:
            if it.status == "ok":
                lines.append("✓ " + tr("{name} – {size}").format(name=it.name, size=_fmt_size(it.result.size)))
            elif it.status == "failed":
                lines.append("✗ " + tr("{name} – błąd: {err}").format(name=it.name, err=tr(it.error)))
            elif it.status == "cancelled":
                lines.append("– " + tr("{name} – pominięty").format(name=it.name))
            else:
                lines.append("– " + tr("{name} – nie wyeksportowano").format(name=Path(it.job.path).name))
        self.report.setText("\n".join(lines))
        self.report.setVisible(True)
        self.b_folder.setVisible(bool(ok))

    def _close_or_cancel(self) -> None:
        if self.runner.running:
            self.status.setText(tr("Anulowanie…"))
            self.runner.cancel()
            return
        self.reject()

    def _reveal(self) -> None:
        ok = self.result.of("ok") if self.result else []
        if ok:
            from studio_hd.ui.asset_browser import reveal_in_explorer
            reveal_in_explorer(ok[0].result.path)

    def closeEvent(self, e):
        if self.runner.running:
            if QMessageBox.question(self, tr("Eksportuj Shortsy"),
                                    tr("Przerwać eksport?")) != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.runner.cancel()
        super().closeEvent(e)

    def reject(self):
        if self.runner.running:
            self._close_or_cancel()
            return
        super().reject()

    def wait(self, timeout: float = 120.0) -> bool:
        """Do testów: czeka na koniec eksportu (przetwarzając zdarzenia)."""
        from PySide6.QtWidgets import QApplication
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QApplication.processEvents()
            if not self.runner.running:
                QApplication.processEvents()
                return True
            time.sleep(0.01)
        return False
