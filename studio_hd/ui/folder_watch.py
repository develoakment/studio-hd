"""Foldery synchronizowane (etap 22): pilnowanie folderów w tle i okno importu folderu.

``FolderWatcher`` – jeden na bibliotekę (tworzy go ``MainWindow``, ``lib.folder_watcher``): skan przy starcie,
``QFileSystemWatcher`` na folderach i podfolderach (zmiana → skan po ``delay_ms``, zdarzenia łączone), odpytywanie
co ``poll_ms`` (dyski sieciowe, bardzo wiele podfolderów) i ponowny skan, gdy plik był „zajęty”. Skan idzie w wątku
tła na osobnym połączeniu z bazą (``AssetLibrary.clone``); wynik – sygnał w wątku GUI, widoki odświeża ``lib.notify``.
"""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QVBoxLayout)

from studio_hd.core import folder_sync as FS
from studio_hd.core.assets_db import AssetLibrary, norm_path
from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip


def watcher_of(lib) -> "FolderWatcher | None":
    return getattr(lib, "folder_watcher", None)


def report_text(rep: FS.SyncReport, name: str) -> str:
    """Komunikat na pasek stanu – pusty, gdy nic się nie zmieniło."""
    parts = []
    if rep.added:
        parts.append(tr("nowe") + f": {len(rep.added)}")
    if rep.changed:
        parts.append(tr("zmienione") + f": {len(rep.changed)}")
    if rep.removed:
        parts.append(tr("usunięte") + f": {len(rep.removed)}")
    if rep.failed:
        parts.append(tr("błędy") + f": {len(rep.failed)}")
    if not parts:
        return ""
    return tr("Folder synchronizowany") + f" „{name}”: " + ", ".join(parts)


class FolderWatcher(QObject):
    message = Signal(str)              # komunikat na pasek stanu
    finished = Signal(list)            # lista SyncReport po przebiegu (wątek GUI)
    _done = Signal(list)               # z wątku tła

    def __init__(self, lib: AssetLibrary, parent=None, delay_ms: int = 2000, busy_s: float = FS.BUSY_S,
                 poll_ms: int = 60_000):
        super().__init__(parent)
        self.lib = lib
        self.busy_s = busy_s
        self.state = FS.SyncState()
        self.reports: list[FS.SyncReport] = []
        self.fs = QFileSystemWatcher(self)
        self.fs.directoryChanged.connect(self._dir_changed)
        self._owner: dict[str, str] = {}          # norm_path(podfolder) → folder synchronizowany
        self._pending: set[str] = set()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._stopped = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self._run)
        self._busy_timer = QTimer(self)
        self._busy_timer.setSingleShot(True)
        self._busy_timer.timeout.connect(self._run)
        self._poll = QTimer(self)
        self._poll.setInterval(poll_ms)
        self._poll.timeout.connect(lambda: self.schedule(None))
        self._done.connect(self._finished)

    # ------------------------------------------------------------ sterowanie
    @property
    def running(self) -> bool:
        return self._thread is not None or bool(self._pending)      # _thread zeruje dopiero _finished

    def folders(self) -> list[str]:
        return [f.path for f in self.lib.synced_folders()]

    def start(self) -> None:
        """Skan przy starcie programu (w tle) i pilnowanie."""
        self._stopped = False
        self._poll.start()
        self._rewatch({})
        self.sync_now()

    def stop(self) -> None:
        """Koniec pilnowania (zamykanie okna). Wynik przebiegu, który jeszcze trwa, jest pomijany."""
        self._stopped = True
        self._poll.stop()
        self._timer.stop()
        self._busy_timer.stop()
        self._pending.clear()
        self._cancel.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(10)
        self._thread = None

    def schedule(self, path: str | None, delay_ms: int | None = None) -> None:
        """Skan folderu (``None`` = wszystkich) po chwili – kolejne zdarzenia łączą się w jeden przebieg."""
        if self._stopped:
            return
        paths = [path] if path else self.folders()
        if not paths:
            return
        self._pending.update(paths)
        if delay_ms is None:
            if not self._timer.isActive():           # bez przedłużania – plik nagrywany zmienia folder bez przerwy
                self._timer.start()
        else:
            self._timer.start(max(0, delay_ms))

    def sync_now(self, path: str | None = None) -> None:
        self.schedule(path, 0)

    def resync(self, path: str) -> None:
        """„Synchronizuj od nowa”: pliki wcześniej usunięte z biblioteki wracają."""
        self.lib.clear_excluded(path)
        self.state.ignored.clear()
        self.sync_now(path)

    # ------------------------------------------------------------ wątek
    def _run(self) -> None:
        if self._thread is not None:
            return                                   # po zakończeniu bieżącego przebiegu _finished uruchomi resztę
        if not self._pending:
            return
        paths = sorted(self._pending)
        self._pending.clear()
        self._cancel.clear()
        self._thread = threading.Thread(target=self._work, args=(paths,), name="folder-sync", daemon=True)
        self._thread.start()

    def _work(self, paths: list[str]) -> None:
        reports: list[FS.SyncReport] = []
        try:
            lib = self.lib.clone()
            try:
                for p in paths:
                    if self._cancel.is_set():
                        break
                    try:
                        reports.append(FS.scan(lib, p, self.state, busy_s=self.busy_s, cancel=self._cancel.is_set))
                    except Exception as e:  # noqa: BLE001 – jeden folder nie zatrzymuje reszty
                        reports.append(FS.SyncReport(p, error=str(e)))
            finally:
                lib.close()
        except Exception as e:  # noqa: BLE001 – baza zablokowana / niedostępna
            reports.append(FS.SyncReport("", error=str(e)))
        try:
            self._done.emit(reports)
        except RuntimeError:                         # obiekt usunięty (zamykanie programu)
            pass

    def _finished(self, reports: list) -> None:
        self._thread = None
        if self._stopped:
            return
        self.reports = reports
        touched = any(r.changes or r.adopted or r.moved for r in reports)
        for r in reports:
            self._fonts(r.added + r.changed)
        if touched:
            self.lib.notify()
        self._rewatch({r.folder: r.dirs for r in reports if r.dirs})
        busy = [r.folder for r in reports if r.busy]
        if busy:
            self._pending.update(busy)
            self._busy_timer.start(int(self.busy_s * 1000) + 500)
        names = {norm_path(f.path): f.name for f in self.lib.synced_folders()}
        for r in reports:
            txt = report_text(r, names.get(norm_path(r.folder), Path(r.folder).name))
            if txt:
                self.message.emit(txt)
        self.finished.emit(reports)
        if self._pending and not busy:
            self._timer.start(0)

    def _fonts(self, ids: list[int]) -> None:
        """Czcionki rejestruje wątek GUI (QFontDatabase); uszkodzona czcionka nie zostaje w bibliotece."""
        from studio_hd.ui.asset_browser import register_font_file
        for aid in ids:
            a = self.lib.get(aid)
            if a is None or a.kind != "font":
                continue
            fams = register_font_file(a.path)
            if not fams:
                self.lib.delete(aid)                 # na listę pominiętych – nie wróci przy następnym skanie
            elif not a.data:
                self.lib.update(aid, data={"families": fams})

    # ------------------------------------------------------------ QFileSystemWatcher
    def _rewatch(self, dirs: dict[str, list[str]]) -> None:
        """Pilnowane foldery: synchronizowane + podfoldery z ostatniego skanu (bez skanu – sam folder)."""
        owner: dict[str, str] = {}
        for f in self.folders():
            key = norm_path(f)
            ds = dirs.get(f)
            if ds is None:                           # bez nowego skanu – podfoldery z poprzedniego
                ds = [d for d, o in self._owner.items() if norm_path(o) == key] or [f]
            for d in ds:
                owner.setdefault(norm_path(d), f)
        if len(owner) > FS.MAX_WATCH_DIRS:          # bardzo wiele podfolderów – same foldery główne + odpytywanie
            owner = {norm_path(f): f for f in self.folders()}
        self._owner = owner
        old = set(self.fs.directories())
        drop = sorted(p for p in old if norm_path(p) not in owner)
        if drop:
            self.fs.removePaths(drop)
        have = {norm_path(p) for p in old}
        new = [d for d in owner if d not in have and Path(d).is_dir()]
        if new:
            self.fs.addPaths(new)

    def _dir_changed(self, path: str) -> None:
        f = self._owner.get(norm_path(path))
        if f is None:
            lf = self.lib.folder_of(Path(path) / "x")
            f = lf.path if lf is not None else None
        self.schedule(f)


# ---------------------------------------------------------------- okno: import folderu / ustawienia folderu

class SyncFolderDialog(QDialog):
    """Import folderu: kolekcja, „Synchronizuj ten folder”, „Z podfolderami”, „Podfoldery jako podkolekcje”.
    ``edit=True`` – ustawienia folderu już synchronizowanego (Ustawienia → Biblioteka), bez pola synchronizacji."""

    def __init__(self, path: str, collections: list[str], parent=None, collection: str | None = None,
                 sync: bool = True, recursive: bool = True, edit: bool = False, nested: bool = True):
        super().__init__(parent)
        self.setWindowTitle(tr("Folder synchronizowany") if edit else tr("Importuj cały folder"))
        self.path = path
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.folder = QLineEdit(path)
        self.folder.setReadOnly(True)
        set_tip(self.folder, "Folder do importu")
        form.addRow(tr("Folder"), self.folder)
        self.coll = QComboBox()
        self.coll.setEditable(True)
        self.coll.addItems(sorted(set(collections), key=str.lower))
        self.coll.setCurrentText(Path(path).name if collection is None else collection)
        set_tip(self.coll, "Kolekcja folderu")
        form.addRow(tr("Kolekcja"), self.coll)
        lay.addLayout(form)
        self.sync = QCheckBox(tr("Synchronizuj ten folder (nowe pliki dodawane automatycznie, usunięte – "
                                 "usuwane z biblioteki)"))
        self.sync.setChecked(sync)
        set_tip(self.sync, "Synchronizuj ten folder")
        self.sync.setVisible(not edit)
        lay.addWidget(self.sync)
        self.recursive = QCheckBox(tr("Z podfolderami"))
        self.recursive.setChecked(recursive)
        set_tip(self.recursive, "Z podfolderami")
        lay.addWidget(self.recursive)
        self.nested = QCheckBox(tr("Podfoldery jako podkolekcje (kolekcje zagnieżdżone)"))
        self.nested.setChecked(nested)
        set_tip(self.nested, "Podfoldery jako podkolekcje")
        lay.addWidget(self.nested)
        self.recursive.toggled.connect(self._update_nested)
        self.coll.currentTextChanged.connect(lambda _t: self._update_nested())
        self._update_nested()
        hint = QLabel(tr("Pliki, które dopiero się zapisują (np. nagranie OBS w trakcie), trafią do biblioteki po "
                         "zakończeniu zapisu."))
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("OK") if edit else tr("Importuj"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(520, self.sizeHint().height())

    def _update_nested(self) -> None:
        self.nested.setEnabled(self.recursive.isChecked() and bool(self.collection()))

    def collection(self) -> str:
        return self.coll.currentText().strip()

    def nested_on(self) -> bool:
        """Podkolekcje z podfolderów – zapisane ustawienie (bez podfolderów / bez kolekcji nie działa, ale zostaje)."""
        return self.nested.isChecked()
