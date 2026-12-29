"""Okno „Eksportuj sekwencje…” (etap 27, wcześniej „Eksportuj Shortsy…”): wiele sekwencji projektu naraz – filtr
Shortsy / Poziome / Wszystkie / Otwarte zakładki, lista w grupach jak ▾ zakładek, wspólny folder, wzorzec nazwy i
ustawienia jakości (rozdzielczość i kl/s każdego pliku z jego sekwencji); postęp „Plik 3 z 7 – 45 %” i pasek całości
liczony klatkami, nie plikami (``export.BatchProgress``), pominięcie bieżącego, anulowanie całości i raport na końcu.
Udany eksport zapisuje się w projekcie (``Project.exports``) – kolumna „Ostatni eksport” i „Zaznacz zmienione od
eksportu”."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from studio_hd.core import folder_templates as FT
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.publish import publish_button, sync_button
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.export_dialog import (NAME_KEY, NAME_PATTERN, ExportSettings, _clock, _fmt_size, default_dir,
                                              file_base, name_pattern)
from studio_hd.video import export as E
from studio_hd.video.media import format_duration
from studio_hd.video.timeline import Sequence, ticks_to_s

DEFAULT_PATTERN = NAME_PATTERN
WARN_S = 60.0
SCOPES = {"shorts": "Shortsy", "films": "Poziome", "all": "Wszystkie", "open": "Otwarte zakładki"}
C_NAME, C_SIZE, C_LEN, C_LAST, C_FILE = range(5)
CHANGED_COLOR = "#ffb020"


def batch_file_name(seq: Sequence, pattern: str = DEFAULT_PATTERN, project: str = "") -> str:
    """Nazwa pliku z wzorca (wspólnego z Ustawieniami → Wideo → Eksport) – zob. ``file_base``."""
    return file_base(seq, project, pattern) + ".mp4"


def vertical_sequences(sequences: list[Sequence]) -> list[Sequence]:
    return [s for s in sequences if s.height > s.width and s.duration > 0]


def scope_sequences(sequences: list[Sequence], scope: str, open_uids=(), nested=()) -> list[Sequence]:
    """Sekwencje do listy okna: niepuste, wg filtra (zagnieżdżone tylko w „Wszystkie”)."""
    nested = set(nested)
    out = [s for s in sequences if s.duration > 0]
    if scope == "shorts":
        return [s for s in out if s.height > s.width and s.uid not in nested]
    if scope == "films":
        return [s for s in out if s.height <= s.width and s.uid not in nested]
    if scope == "open":
        by_uid = {s.uid: s for s in out}
        return [by_uid[u] for u in open_uids if u in by_uid]
    return out


def export_time_text(t: float) -> str:
    """„12:31” dziś, „01.12 12:31” wcześniej."""
    lt, now = time.localtime(t), time.localtime()
    if lt[:3] == now[:3]:
        return time.strftime("%H:%M", lt)
    return time.strftime("%d.%m %H:%M", lt)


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
    """``project`` – sekwencje, pula mediów, nazwa i pamięć eksportu; ``scope`` – filtr na starcie;
    ``changed_of(seq)`` – czy zmieniona od eksportu (workspace podaje wersję z pamięcią podręczną)."""

    exported = Signal(list)                  # uid sekwencji wyeksportowanych w tym przebiegu

    def __init__(self, project, settings: QSettings, parent=None, checked: set[str] | None = None,
                 scope: str = "shorts", open_uids=(), nested=(), changed_of=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Eksportuj sekwencje"))
        self.setMinimumWidth(760)
        self.project = project
        self.pool, self.settings, self.project_name = project.media, settings, project.name
        self.open_uids, self.nested = list(open_uids), set(nested)
        self.changed_of = changed_of or project.changed_since_export
        self.seqs: list[Sequence] = []
        self._checked: set[str] = set(checked) if checked is not None else \
            {s.uid for s in scope_sequences(project.sequences, scope, self.open_uids, self.nested)}
        self.result: E.BatchResult | None = None
        self.runner = BatchRunner(self)
        self.runner.started.connect(self._on_started)
        self.runner.progress.connect(self._on_progress)
        self.runner.stage.connect(self._on_stage)
        self.runner.finished.connect(self._on_finished)

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Pokaż")))
        self.scope = QComboBox()
        for k, label in SCOPES.items():
            self.scope.addItem(tr(label), k)
        self.scope.setCurrentIndex(max(0, self.scope.findData(scope)))
        set_tip(self.scope, "Które sekwencje pokazać")
        self.scope.currentIndexChanged.connect(self._fill)
        top.addWidget(self.scope)
        top.addStretch(1)
        lay.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Sekwencja"), tr("Rozmiar"), tr("Długość"), tr("Ostatni eksport"), tr("Plik")])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(C_NAME, 230)
        self.tree.setColumnWidth(C_SIZE, 86)
        self.tree.setColumnWidth(C_LEN, 64)
        self.tree.setColumnWidth(C_LAST, 150)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.currentItemChanged.connect(lambda *_a: self._sync_folder_btn())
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
        self.b_changed = QToolButton()
        self.b_changed.setText(tr("Zaznacz zmienione od eksportu"))
        set_tip(self.b_changed, "Zaznacz zmienione od eksportu")
        self.b_changed.clicked.connect(self.check_changed)
        for b in (self.b_all, self.b_none, self.b_changed):
            sel.addWidget(b)
        sel.addStretch(1)
        lay.addLayout(sel)

        form = QFormLayout()
        row = QHBoxLayout()
        self.folder = QLineEdit(str(settings.value("video/batch_dir", "") or default_dir(settings)))
        set_tip(self.folder, "Folder eksportu seryjnego")
        row.addWidget(self.folder, 1)
        self.b_browse = QToolButton()
        self.b_browse.setIcon(icon("open"))
        set_tip(self.b_browse, "Wybierz folder")
        self.b_browse.clicked.connect(self._browse)
        row.addWidget(self.b_browse)
        form.addRow(tr("Folder"), row)
        # folder odcinka: filmy → Film, Shortsy → Shorts (szablon folderów projektu)
        self.by_role = QCheckBox(tr("Według folderów odcinka (filmy → {film}, Shortsy → {shorts})").format(
            film=project.folders.get("film", "—"), shorts=project.folders.get("shorts", project.folders.get("film", "—"))))
        set_tip(self.by_role, "Eksport do folderów odcinka")
        has_roles = bool(FT.project_dir(project, "film", False))
        self.by_role.setVisible(has_roles)
        self.by_role.setChecked(has_roles)
        self.by_role.toggled.connect(self._role_toggled)
        form.addRow("", self.by_role)
        self.pattern = QLineEdit(name_pattern(settings))
        set_tip(self.pattern, "Wzorzec nazwy pliku")
        self.pattern.textChanged.connect(self._refresh)
        form.addRow(tr("Nazwa pliku"), self.pattern)
        hint = QLabel(tr("{projekt} – nazwa projektu, {nazwa} – eksportowana sekwencja, {źródło} – film źródłowy "
                         "Shorta, {highlight} – nazwa highlightu. Pusta zmienna znika razem z separatorem. Istniejące "
                         "pliki nie są nadpisywane (dopisuje się „ (2)”)."))
        hint.setWordWrap(True)
        hint.setObjectName("Dim")
        form.addRow("", hint)
        lay.addLayout(form)
        self.opts = ExportSettings(None, None, settings)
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
        set_tip(self.b_folder, "Pokaż wyeksportowany plik w folderze")
        self.b_folder.clicked.connect(self._reveal)
        btns.addWidget(self.b_folder)
        self.b_publish = publish_button(project, self)
        btns.addWidget(self.b_publish)
        btns.addStretch(1)
        self.b_skip = QPushButton(tr("Pomiń bieżący"))
        set_tip(self.b_skip, "Pomiń bieżący plik")
        self.b_skip.clicked.connect(self.runner.skip)
        self.b_skip.setVisible(False)
        btns.addWidget(self.b_skip)
        self.b_export = QPushButton(icon("export"), tr("Eksportuj"))
        self.b_export.setObjectName("Primary")
        set_tip(self.b_export, "Eksportuj zaznaczone sekwencje")
        self.b_export.clicked.connect(self.start)
        self.b_close = QPushButton(tr("Zamknij"))
        set_tip(self.b_close, "Anuluj eksport seryjny")
        self.b_close.clicked.connect(self._close_or_cancel)
        btns.addWidget(self.b_export)
        btns.addWidget(self.b_close)
        lay.addLayout(btns)
        self._form_widgets = [self.tree, self.folder, self.b_browse, self.pattern, self.b_all, self.b_none,
                              self.b_changed, self.scope, self.by_role]
        self._track = E.BatchProgress([])
        self._filling = False
        self._fill()
        self._role_toggled(self.use_roles())

    # ------------------------------------------------------------------ lista
    def _groups(self) -> list[tuple[str, list[Sequence]]]:
        from studio_hd.ui.video.seq_tabs import seq_groups
        scope = self.scope.currentData()
        self.seqs = scope_sequences(self.project.sequences, scope, self.open_uids, self.nested)
        if scope == "open":                          # kolejność zakładek, bez grup
            return [("", self.seqs)]
        shown = {s.uid for s in self.seqs}
        return [(title, [s for s in seqs if s.uid in shown])
                for _k, title, seqs in seq_groups(self.project.sequences, self.nested)
                if any(s.uid in shown for s in seqs)]

    def _fill(self, *_a) -> None:
        self._filling = True
        self.tree.clear()
        groups = self._groups()
        flat = len(groups) < 2
        for title, seqs in groups:
            parent = None
            if not flat:
                parent = QTreeWidgetItem([title])
                f = parent.font(C_NAME)
                f.setBold(True)
                parent.setFont(C_NAME, f)
                parent.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.tree.addTopLevelItem(parent)
                parent.setFirstColumnSpanned(True)
            for s in seqs:
                it = QTreeWidgetItem([s.name, f"{s.width}×{s.height}", format_duration(ticks_to_s(s.duration)), "", ""])
                it.setData(C_NAME, Qt.ItemDataRole.UserRole, s.uid)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(C_NAME, Qt.CheckState.Checked if s.uid in self._checked else Qt.CheckState.Unchecked)
                if s.height > s.width and ticks_to_s(s.duration) > WARN_S:
                    it.setForeground(C_LEN, QColor(CHANGED_COLOR))
                    it.setToolTip(C_LEN, tr("Dłuższy niż 60 s – za długi na klasycznego Shorta."))
                if parent is None:
                    self.tree.addTopLevelItem(it)
                else:
                    parent.addChild(it)
        self.tree.setRootIsDecorated(False)
        self.tree.expandAll()
        self._filling = False
        self._refresh()

    def items(self) -> list[QTreeWidgetItem]:
        """Pozycje sekwencji (bez nagłówków grup), w kolejności na liście."""
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.data(C_NAME, Qt.ItemDataRole.UserRole):
                out.append(top)
            out.extend(top.child(j) for j in range(top.childCount()))
        return out

    def item_of(self, uid: str) -> QTreeWidgetItem | None:
        return next((it for it in self.items() if it.data(C_NAME, Qt.ItemDataRole.UserRole) == uid), None)

    def _seq(self, it) -> Sequence | None:
        uid = it.data(C_NAME, Qt.ItemDataRole.UserRole)
        return next((s for s in self.seqs if s.uid == uid), None)

    def chosen(self) -> list[Sequence]:
        return [s for s in (self._seq(it) for it in self.items()
                            if it.checkState(C_NAME) == Qt.CheckState.Checked) if s is not None]

    def set_checked(self, uids) -> None:
        uids = set(uids)
        for it in self.items():
            it.setCheckState(C_NAME, Qt.CheckState.Checked if it.data(C_NAME, Qt.ItemDataRole.UserRole) in uids
                             else Qt.CheckState.Unchecked)

    def _check_all(self, on: bool) -> None:
        self.set_checked({it.data(C_NAME, Qt.ItemDataRole.UserRole) for it in self.items()} if on else set())

    def check_changed(self) -> int:
        """„Zaznacz zmienione od eksportu” – tylko sekwencje wyeksportowane wcześniej i zmienione od tamtej chwili."""
        uids = {s.uid for s in self.seqs if self.changed_of(s)}
        self.set_checked(uids)
        return len(uids)

    def _item_changed(self, it, col) -> None:
        if self._filling or col != C_NAME:
            return
        uid = it.data(C_NAME, Qt.ItemDataRole.UserRole)
        if uid:
            if it.checkState(C_NAME) == Qt.CheckState.Checked:
                self._checked.add(uid)
            else:
                self._checked.discard(uid)
            self._refresh()

    def _refresh(self, *_a) -> None:
        self.tree.blockSignals(True)
        for it in self.items():
            s = self._seq(it)
            if s is None:
                continue
            it.setText(C_FILE, batch_file_name(s, self.pattern.text(), self.project_name))
            e = self.project.export_info(s)
            if e is None:
                it.setText(C_LAST, "–")
                it.setToolTip(C_LAST, tr("Jeszcze nie eksportowana."))
                it.setForeground(C_LAST, self.tree.palette().text())
                continue
            changed = self.changed_of(s)
            txt = export_time_text(float(e.get("time") or 0))
            if changed:
                txt += "  ·  " + tr("zmieniona")
            it.setText(C_LAST, txt)
            tip = tr("Wyeksportowano {time} – {file}").format(time=export_time_text(float(e.get("time") or 0)),
                                                            file=Path(e["path"]).name)
            if changed:
                tip += "\n" + tr("Zmieniona od eksportu.")
            it.setToolTip(C_LAST, tip)
            if changed:
                it.setForeground(C_LAST, QColor(CHANGED_COLOR))
            else:
                it.setForeground(C_LAST, self.tree.palette().text())
        self.tree.blockSignals(False)
        ch = self.chosen()
        self.opts.update_estimate_many([(s.width, s.height, s.fps, ticks_to_s(s.duration)) for s in ch])
        if not self.runner.running:
            self.b_export.setEnabled(bool(ch) and bool(self.opts.names))
        self.b_changed.setEnabled(any(self.project.export_info(s) for s in self.seqs))
        self._sync_folder_btn()

    def jobs(self) -> list[E.ExportJob]:
        folder = Path(self.folder.text().strip() or default_dir(self.settings))
        return [self.opts.apply(E.ExportJob(s, self.pool, str(self._folder_of(s, folder) / batch_file_name(
            s, self.pattern.text(), self.project_name)))) for s in self.chosen()]

    def use_roles(self) -> bool:
        """Eksport do folderów odcinka (projekt z szablonem folderów i zaznaczone pole)."""
        return self.by_role.isChecked() and bool(FT.project_dir(self.project, "film", False))

    def _folder_of(self, seq: Sequence, folder: Path) -> Path:
        d = FT.sequence_dir(self.project, seq) if self.use_roles() else None
        return Path(d) if d else folder

    def _role_toggled(self, on: bool) -> None:
        if self.runner.running:
            return
        self.folder.setEnabled(not on)
        self.b_browse.setEnabled(not on)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Folder eksportu"), self.folder.text())
        if d:
            self.folder.setText(d)

    # ------------------------------------------------------------------ eksport
    def start(self) -> None:
        jobs = self.jobs()
        if not jobs:
            return
        if not self.use_roles():
            self.settings.setValue("video/batch_dir", str(Path(jobs[0].path).parent))
        self.settings.setValue(NAME_KEY, self.pattern.text().strip() or DEFAULT_PATTERN)
        self.opts.remember(self.settings)
        for w in self._form_widgets:
            w.setEnabled(False)
        self.opts.set_enabled(False)
        self.b_export.setEnabled(False)
        self.b_folder.setEnabled(False)
        self.report.setVisible(False)
        self.b_skip.setVisible(True)
        self.b_publish.setVisible(False)
        self.b_close.setText(tr("Anuluj wszystko"))
        self.progress_box.setVisible(True)
        self.bar.setValue(0)
        self.bar_all.setValue(0)
        self.status.setText(tr("Przygotowanie…"))
        self._track = E.BatchProgress(jobs)
        self.runner.start(jobs)

    def _overall(self, i: int, frac: float) -> None:
        self.bar_all.setValue(int(1000 * self._track.fraction(i, frac)))
        self.bar.setValue(int(1000 * frac))

    def _on_started(self, i: int, n: int, path: str) -> None:
        self._overall(i, 0.0)
        self.status.setText(tr("Plik {i} z {n}: {name}").format(i=i + 1, n=n, name=Path(path).name))

    def _on_stage(self, i: int, n: int, text: str, frac: float) -> None:
        self._overall(i, 0.0)
        self.bar.setValue(int(1000 * frac))          # przygotowanie dźwięku widać na pasku pliku, całość czeka
        self.status.setText(tr("Plik {i} z {n} – {stage} {p} %").format(i=i + 1, n=n, stage=tr(text),
                                                                        p=int(round(100 * frac))))

    def _on_progress(self, i: int, n: int, frame: int, total: int, eta: float, fps: float) -> None:
        frac = frame / max(1, total)
        self._overall(i, frac)
        left = self._track.eta(i, frame, total, eta, fps)
        text = tr("Plik {i} z {n} – {p} %  ·  zostało ok. {eta}") if i + 1 >= n else \
            tr("Plik {i} z {n} – {p} %  ·  zostało ok. {eta}  ·  do końca całości ok. {all}")
        self.status.setText(text.format(i=i + 1, n=n, p=int(100 * frac), eta=_clock(eta), all=_clock(left)))

    def _on_finished(self, res: E.BatchResult) -> None:
        self.result = res
        ok = res.of("ok")
        done = []
        for it in ok:                                # pamięć eksportu – tylko udane pliki
            self.project.record_export(it.job.seq, it.result.path)
            done.append(it.job.seq.uid)
        for w in self._form_widgets:
            w.setEnabled(True)
        self.opts.set_enabled(True)
        self.b_skip.setVisible(False)
        QTimer.singleShot(0, lambda: self._role_toggled(self.use_roles()))   # po zakończeniu wątku eksportu
        self.b_close.setText(tr("Zamknij"))
        self._refresh()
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
        sync_button(self.b_publish, self.project, [it.result.path for it in ok])
        if done:
            self.exported.emit(done)

    def _close_or_cancel(self) -> None:
        if self.runner.running:
            self.status.setText(tr("Anulowanie…"))
            self.runner.cancel()
            return
        self.reject()

    def _reveal_path(self) -> str | None:
        """Plik do „Pokaż w folderze”: ostatni eksport bieżącej pozycji listy, inaczej pierwszy z tego przebiegu."""
        it = self.tree.currentItem()
        s = self._seq(it) if it is not None else None
        e = self.project.export_info(s) if s is not None else None
        if e and Path(e["path"]).exists():
            return e["path"]
        ok = self.result.of("ok") if self.result else []
        if ok:
            return ok[0].result.path
        return next((e["path"] for e in (self.project.export_info(q) for q in self.seqs)
                     if e and Path(e["path"]).exists()), None)

    def _sync_folder_btn(self) -> None:
        self.b_folder.setEnabled(not self.runner.running and self._reveal_path() is not None)

    def _reveal(self) -> None:
        p = self._reveal_path()
        if p:
            from studio_hd.ui.asset_browser import reveal_in_explorer
            reveal_in_explorer(p)

    def closeEvent(self, e):
        if self.runner.running:
            if QMessageBox.question(self, tr("Eksportuj sekwencje"),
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
