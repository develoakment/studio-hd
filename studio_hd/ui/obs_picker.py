"""Okno „Nagraj w projekcie” – uruchamia je skrypt OBS (``Studio-HD --obs-pick``), osobno od głównego okna."""
from __future__ import annotations

import json
import logging
import os
import sys
import time

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QHeaderView, QLineEdit, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from studio_hd.core import obs_bridge as OB
from studio_hd.core import obs_targets as OT
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import hint

log = logging.getLogger(__name__)


def targets(settings) -> list[OT.RecordTarget]:
    """Projekty z folderu bazowego i z listy „Ostatnie”, ostatnio używane pierwsze."""
    def value(key, default):
        try:
            return json.loads(settings.value(key, "") or "null") or default
        except (TypeError, ValueError):
            return default
    recent = [str(p) for p in value("recent", []) if str(p).lower().endswith(".shd")]
    last = value(OT.KEY_LAST, None)
    ok = isinstance(last, list) and len(last) == 2 and isinstance(last[1], (int, float))
    return OT.record_targets(OB.load_settings(settings), recent, (str(last[0]), float(last[1])) if ok else None)


class PickDialog(QDialog):
    """Lista projektów z wyszukiwaniem. Enter – nagrywa do zaznaczonego, strzałki działają także z pola szukania."""

    def __init__(self, items: list[OT.RecordTarget], parent=None):
        super().__init__(parent)
        self.previous = 0                       # okno aktywne przed tym (gra) – odzyskuje klawiaturę
        self.setWindowTitle(tr("Nagraj w projekcie"))
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)       # OBS i gra zostają pod spodem
        self.resize(680, 440)
        lay = QVBoxLayout(self)
        lay.addWidget(hint(tr("Wybierz projekt – OBS od razu zacznie do niego nagrywać. Esc – rezygnacja.")))
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Szukaj projektu"))
        set_tip(self.search, "Szukaj projektu")
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        lay.addWidget(self.search)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr("Projekt"), tr("Folder"), tr("Ostatnia zmiana")])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        set_tip(self.list, "Projekty do nagrywania")
        head = self.list.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        for t in items:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(t.stamp)) if t.stamp else ""
            it = QTreeWidgetItem([t.name, str(t.root), when])
            it.setIcon(0, icon("film" if t.project else "folder_open"))
            it.setData(0, Qt.ItemDataRole.UserRole, t)
            it.setToolTip(0, str(t.project or t.root) + ("" if t.project else "\n" + tr("Odcinek bez projektu")))
            it.setToolTip(1, str(t.root))
            self.list.addTopLevelItem(it)
        self.list.currentItemChanged.connect(lambda *_a: self.b_ok.setEnabled(self.current() is not None))
        self.list.itemDoubleClicked.connect(lambda *_a: self.accept())
        lay.addWidget(self.list, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.b_ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        self.b_ok.setText(tr("Nagraj"))
        self.b_ok.setIcon(icon("record"))
        self.b_ok.setObjectName("Primary")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._filter("")
        self.search.setFocus()

    def _visible(self) -> list[QTreeWidgetItem]:
        rows = [self.list.topLevelItem(i) for i in range(self.list.topLevelItemCount())]
        return [it for it in rows if not it.isHidden()]

    def _filter(self, text: str) -> None:
        """Szuka w nazwach, a dopiero gdy żadna nie pasuje – także w folderach. Inaczej „isaac 7” zostawiałoby
        zaznaczony „Isaac 6”, bo w jego ścieżce jest siódemka."""
        words = text.lower().split()
        items = [self.list.topLevelItem(i) for i in range(self.list.topLevelItemCount())]
        found = [it for it in items if all(w in it.text(0).lower() for w in words)] \
            or [it for it in items if all(w in f"{it.text(0)} {it.text(1)}".lower() for w in words)]
        keep = {id(it) for it in found}
        for it in items:
            it.setHidden(id(it) not in keep)
        rows = self._visible()
        cur = self.list.currentItem()
        if cur is None or cur.isHidden():
            self.list.setCurrentItem(rows[0] if rows else None)
        self.b_ok.setEnabled(self.current() is not None)

    def current(self) -> OT.RecordTarget | None:
        it = self.list.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it is not None and not it.isHidden() else None

    def eventFilter(self, obj, e):
        if obj is self.search and e.type() == QEvent.Type.KeyPress:
            # okno pojawia się w trakcie gry: przytrzymany klawisz (W, Enter…) nie może pisać ani wybierać
            if e.isAutoRepeat() and (e.text().isprintable() or e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)) \
                    and e.key() not in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                return True
            if e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                rows, cur = self._visible(), self.list.currentItem()
                if rows:
                    step = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1, Qt.Key.Key_PageUp: -10}.get(e.key(), 10)
                    i = (rows.index(cur) if cur in rows else 0) + step
                    self.list.setCurrentItem(rows[max(0, min(len(rows) - 1, i))])
                return True
        return super().eventFilter(obj, e)

    def accept(self) -> None:
        if self.current() is not None:
            super().accept()

    def done(self, result: int) -> None:
        give_focus_back(self.previous)          # przed zamknięciem: potem Windows już na to nie pozwala
        super().done(result)


def _user32():
    """Funkcje okien Windows; None poza prawdziwym Windows (testy na platformie offscreen)."""
    if os.name != "nt" or QApplication.platformName() != "windows":
        return None
    import ctypes
    from ctypes import wintypes as W
    u = ctypes.WinDLL("user32")
    u.GetForegroundWindow.restype = W.HWND
    u.GetWindowThreadProcessId.argtypes = (W.HWND, ctypes.c_void_p)
    for f in (u.SetForegroundWindow, u.BringWindowToTop, u.IsHungAppWindow):
        f.argtypes = (W.HWND,)
    u.AttachThreadInput.argtypes = (W.DWORD, W.DWORD, W.BOOL)
    return u


def active_window() -> int:
    u = _user32()
    return (u.GetForegroundWindow() or 0) if u else 0


def take_focus(win) -> None:
    """Windows nie oddaje klawiatury oknu programu działającego w tle (klawisz OBS naciska się w grze). Na chwilę
    łączymy kolejkę klawiatury z aktywnym oknem – wtedy zmiana okna jest dozwolona."""
    u = _user32()
    if u is None:
        return
    try:
        import ctypes
        hwnd, before = int(win.winId()), u.GetForegroundWindow() or 0
        if before in (0, hwnd):
            return
        me, other = ctypes.WinDLL("kernel32").GetCurrentThreadId(), u.GetWindowThreadProcessId(before, None)
        joined = bool(other and other != me and not u.IsHungAppWindow(before) and u.AttachThreadInput(me, other, True))
        try:
            u.BringWindowToTop(hwnd)
            u.SetForegroundWindow(hwnd)
        finally:
            if joined:
                u.AttachThreadInput(me, other, False)
        win.activateWindow()
    except Exception:  # noqa: BLE001 - okno i tak jest na wierzchu, wystarczy w nie kliknąć
        log.warning("Nie udało się aktywować okna wyboru projektu", exc_info=True)


def give_focus_back(hwnd: int) -> None:
    u = _user32() if hwnd else None
    if u is not None:
        u.SetForegroundWindow(hwnd)


def run(settings) -> int:
    items = targets(settings)
    if not items:
        return OT.PICK_EMPTY
    dlg = PickDialog(items)
    dlg.previous = active_window()
    QTimer.singleShot(0, dlg, lambda: take_focus(dlg))
    ok = bool(dlg.exec())
    t = dlg.current()
    if not ok or t is None:
        return OT.PICK_CANCEL
    OT.write_choice(t, OB.load_settings(settings))
    settings.setValue(OT.KEY_LAST, json.dumps([t.key, time.time()]))
    settings.sync()
    return OT.PICK_OK


def main() -> int:
    """``Studio-HD --obs-pick`` → kod wyjścia dla skryptu OBS (``obs_targets.PICK_*``; 1 – błąd)."""
    try:
        from studio_hd.app import create_app
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app = create_app([sys.argv[0]])
        app.setQuitOnLastWindowClosed(False)
        return run(QSettings("StudioHD", "StudioHD"))
    except Exception:  # noqa: BLE001 - skrypt nagra wtedy do ostatniego odcinka; powód zostaje w pliku
        import traceback
        try:
            OB.obs_dir().mkdir(parents=True, exist_ok=True)
            (OB.obs_dir() / "studio-hd-wybor.log").write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        return 1
