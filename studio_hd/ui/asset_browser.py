"""Przeglądarka biblioteki assetów z wyszukiwaniem, filtrami, tagami, kolekcjami i drag&drop.

Etap 15: wspólna część obu widoków biblioteki – ``AssetView`` (lista kafelków ``AssetGrid`` z przewijaniem klatek i
przeciąganiem, ikony i odznaki, import, kolekcje, menu, usuwanie) – oraz ``AssetBrowser`` (Grafika: filtry w
wierszach). Tryb Wideo ma własny widok z kategoriami (``ui/video/library_panel.py``) na tej samej podstawie. Oba
odświeżają się same po każdej zmianie biblioteki (``AssetLibrary.subscribe``).
"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QMimeData, QObject, QRect, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QDrag, QFont, QFontDatabase, QIcon, QImage, QKeySequence, QPainter,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QStyle, QStyleOptionComboBox, QStylePainter, QToolButton, QVBoxLayout,
                               QWidget)

from studio_hd.canvas.view import ASSET_MIME, ITEM_MIME
from studio_hd.core.assets_db import (AUDIO_KINDS, COLL_SEP, DATA_KINDS, IMAGE_EXT, IMAGE_KINDS, KINDS, Asset,
                                      AssetLibrary, ImportResult, coll_depth, coll_leaf, collection_folder,
                                      in_collection, norm_collection, norm_path)
from studio_hd.core.fonts import FONT_EXT, FONT_FORMATS, UNSUPPORTED_FONTS, font_filter_string
from studio_hd.i18n import tr
from studio_hd.core.imaging import pil_to_qimage
from studio_hd.ui import theme as _theme
from studio_hd.ui.icons import icon, pixmap
from studio_hd.video.media import AUDIO_EXT, MEDIA_EXT, VIDEO_EXT, MediaCache, format_duration, load_strip
from studio_hd.ui.progress import Progress
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import ColorButton, hint

# Ikony kafelków (miniatura ~208×156 lub 256×144 RGBA ≈ 130–150 KB) – ograniczona pamięć podręczna LRU wspólna dla
# wszystkich widoków. Bez limitu przejrzenie biblioteki 12 tys. assetów zajmowało ok. 1,5 GB RAM.
ICON_CACHE_MAX = 1500
_icon_cache: OrderedDict[tuple, QIcon] = OrderedDict()


def _cache_get(key) -> QIcon | None:
    ic = _icon_cache.get(key)
    if ic is not None:
        _icon_cache.move_to_end(key)
    return ic


def _cache_put(key, ic: QIcon) -> QIcon:
    _icon_cache[key] = ic
    _icon_cache.move_to_end(key)
    while len(_icon_cache) > ICON_CACHE_MAX:
        _icon_cache.popitem(last=False)
    return ic


_th = _theme.current
_font_ids: dict[str, int] = {}          # ścieżka pliku -> id w QFontDatabase
BIG_FILE = 8 * 1024 * 1024              # od tego rozmiaru okno postępu pojawia się od razu


def register_font_file(path: str) -> list[str]:
    """Rejestruje czcionkę w aplikacji. Zwraca rodziny (pusta lista = plik nie jest czcionką Qt)."""
    if path in _font_ids:
        return QFontDatabase.applicationFontFamilies(_font_ids[path])
    fid = QFontDatabase.addApplicationFont(path)
    if fid < 0:
        return []
    _font_ids[path] = fid
    return QFontDatabase.applicationFontFamilies(fid)


def unregister_font_file(path: str) -> None:
    fid = _font_ids.pop(path, None)
    if fid is not None:
        QFontDatabase.removeApplicationFont(fid)


def reveal_in_explorer(path: str) -> None:
    """Otwiera Eksplorator z zaznaczonym plikiem."""
    import os
    import subprocess
    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])  # noqa: S603,S607
    else:
        from studio_hd.diagnostics import open_folder
        open_folder(Path(path).parent)


def reveal_folder(path: str) -> None:
    """Otwiera folder w Eksploratorze (folder synchronizowany)."""
    from studio_hd.diagnostics import open_folder
    open_folder(path)


def supported_formats_text() -> str:
    """Lista obsługiwanych formatów czcionek do okien i podpowiedzi."""
    return "\n".join(f"• {e[1:].upper()} – {tr(d)}" for e, d in FONT_FORMATS.items())


def _font_icon(family: str) -> QIcon:
    pm = QPixmap(200, 150)
    pm.fill(QColor(_th().tile))
    p = QPainter(pm)
    f = QFont(family)
    f.setPixelSize(64)
    p.setFont(f)
    p.setPen(QColor(_th().tile_text))
    p.drawText(pm.rect().adjusted(0, -12, 0, 0), Qt.AlignmentFlag.AlignCenter, "Aa")
    f2 = QFont("Segoe UI")
    f2.setPixelSize(16)
    p.setFont(f2)
    p.setPen(QColor(_th().text_dim))
    p.drawText(pm.rect().adjusted(6, 0, -6, -8), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, family[:20])
    p.end()
    return QIcon(pm)


def _palette_icon(colors: list[str]) -> QIcon:
    pm = QPixmap(200, 150)
    pm.fill(QColor(_th().tile))
    p = QPainter(pm)
    n = max(1, len(colors))
    w = 200 / n
    for i, c in enumerate(colors):
        p.fillRect(int(i * w), 20, int(w) + 1, 110, QColor(c))
    p.end()
    return QIcon(pm)


def _style_icon(style: dict) -> QIcon:
    from studio_hd.canvas.items import TextItem
    pm = QPixmap(200, 150)
    pm.fill(QColor(_th().tile))
    t = TextItem({**style, "text": "Abc", "font_size": 64, "box_width": 0})
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = min(180 / max(1, t.w), 120 / max(1, t.h), 1.0)
    p.translate((200 - t.w * s) / 2, (150 - t.h * s) / 2)
    p.scale(s, s)
    t.paint(p, None)
    p.end()
    return QIcon(pm)


def local_files(md: QMimeData | None) -> list[str]:
    """Pliki / foldery z dysku w przeciąganych danych (np. z Eksploratora); pusta lista – to nie są pliki."""
    if md is None or not md.hasUrls():
        return []
    return [u.toLocalFile() for u in md.urls() if u.isLocalFile() and u.toLocalFile()]


def accept_file_drag(e) -> None:
    """Upuszczenie plików zawsze jako kopia: przy „przenieś” (Shift) Eksplorator usunąłby oryginał po imporcie."""
    e.setDropAction(Qt.DropAction.CopyAction)
    e.accept()


class AssetGrid(QListWidget):
    """Siatka kafelków biblioteki. Dane elementu: id assetu (int) albo klucz specjalny (str, np. „seq:<uid>”) –
    przeciąganie niesie ``ASSET_MIME`` z id i/lub ``ITEM_MIME`` z kluczami (bez elementów bez ``ItemIsDragEnabled``).
    Pliki upuszczone z Eksploratora trafiają do ``browser.import_paths``."""

    def __init__(self, browser: "AssetView", icon_size: QSize = QSize(104, 78), grid: QSize = QSize(118, 108)):
        super().__init__()
        self.browser = browser
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setIconSize(icon_size)
        self.setGridSize(grid)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        # setMovement(Static) wyłącza upuszczanie na viewporcie, a setAcceptDrops / setDragDropMode włączają je tylko
        # na samym widoku – który zdarzeń przeciągania nie obsługuje (QAbstractScrollArea). Bez tego pliki
        # z Eksploratora nie dało się upuścić na siatkę.
        self.viewport().setAcceptDrops(True)
        self.setWordWrap(True)
        self.setUniformItemSizes(True)
        self.setSpacing(4)
        self.setMouseTracking(True)
        self._scrub_item: QListWidgetItem | None = None
        self._scrub_icon: QIcon | None = None

    # --- podgląd wideo po najechaniu: pozycja myszy w miniaturze wybiera klatkę (jak w Camtasii/Filmorze)
    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        if e.buttons():
            return
        li = self.itemAt(e.position().toPoint())
        if li is not self._scrub_item:
            self.stop_scrub()
        if li is None:
            return
        aid = li.data(Qt.ItemDataRole.UserRole)
        frames = self.browser.strip_frames(aid) if isinstance(aid, int) else None
        if frames is None:
            return
        rect = self.visualItemRect(li)
        x = (e.position().x() - rect.left()) / max(1, rect.width())
        idx = min(len(frames) - 1, max(0, int(x * len(frames))))
        if self._scrub_item is None:
            self._scrub_item, self._scrub_icon = li, li.icon()
        li.setIcon(frames[idx])

    def leaveEvent(self, e) -> None:
        self.stop_scrub()
        super().leaveEvent(e)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        timer = getattr(self.browser, "_vis_timer", None)
        if timer is not None:           # więcej miejsca – więcej widocznych kafelków do wczytania
            timer.start()

    def stop_scrub(self) -> None:
        if self._scrub_item is not None and self._scrub_icon is not None:
            try:
                self._scrub_item.setIcon(self._scrub_icon)
            except RuntimeError:        # element usunięty przy odświeżeniu listy
                pass
        self._scrub_item = self._scrub_icon = None

    @staticmethod
    def mime_data(items) -> QMimeData | None:
        """Dane przeciągania elementów (bez tych bez ``ItemIsDragEnabled``) albo None, gdy nie ma czego nieść."""
        items = [li for li in items if li.flags() & Qt.ItemFlag.ItemIsDragEnabled]
        ids = [str(li.data(Qt.ItemDataRole.UserRole)) for li in items if isinstance(li.data(Qt.ItemDataRole.UserRole), int)]
        keys = [li.data(Qt.ItemDataRole.UserRole) for li in items if isinstance(li.data(Qt.ItemDataRole.UserRole), str)]
        if not ids and not keys:
            return None
        md = QMimeData()
        if ids:
            md.setData(ASSET_MIME, ",".join(ids).encode())
        if keys:
            md.setData(ITEM_MIME, ",".join(keys).encode("utf-8"))
        return md

    def startDrag(self, actions) -> None:
        items = [li for li in self.selectedItems() if li.flags() & Qt.ItemFlag.ItemIsDragEnabled]
        md = self.mime_data(items)
        if md is None:
            return
        self.stop_scrub()
        drag = QDrag(self)
        drag.setMimeData(md)
        sz = self.iconSize()
        drag.setPixmap(items[0].icon().pixmap(QSize(min(120, sz.width()), min(90, sz.height()))))
        drag.exec(Qt.DropAction.CopyAction)

    def dragEnterEvent(self, e):
        if local_files(e.mimeData()):
            accept_file_drag(e)
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if local_files(e.mimeData()):
            accept_file_drag(e)
        else:
            e.ignore()

    def dropEvent(self, e):
        paths = local_files(e.mimeData())
        if paths:
            accept_file_drag(e)
            # import (okna, kopiowanie dużych nagrań) po powrocie z upuszczenia – Eksplorator nie czeka zawieszony
            QTimer.singleShot(0, lambda: self.browser.import_paths(paths))
        else:
            e.ignore()


_AssetList = AssetGrid          # dawna nazwa

FULL_LABEL_ROLE = Qt.ItemDataRole.UserRole + 1


class CollectionCombo(QComboBox):
    """Wybór kolekcji: na liście podkolekcje wcięte pod nadrzędną, w zamkniętym polu – pełna ścieżka
    („Nagrania/Minecraft (3)”), żeby było widać, z której kolekcji pochodzi podkolekcja."""

    def paintEvent(self, e) -> None:
        full = self.currentData(FULL_LABEL_ROLE)
        if not full:
            super().paintEvent(e)
            return
        p = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        opt.currentText = full
        p.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
        p.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, opt)


class CollectionsDialog(QDialog):
    """Zarządzanie kolekcjami: tworzenie, zmiana nazwy, usuwanie (z assetami lub bez)."""

    def __init__(self, browser: "AssetView"):
        super().__init__(browser.window())
        self.browser = browser
        self.lib = browser.lib
        self.setWindowTitle(tr("Zarządzaj kolekcjami"))
        self.resize(460, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(hint(tr("Kolekcje to foldery logiczne w bibliotece. Usunięcie samej kolekcji zostawia jej "
                              "assety w bibliotece; możesz też usunąć kolekcję razem z assetami.") + " " +
                           tr("Ukośnik w nazwie tworzy podkolekcję, np. „Gry/Minecraft”.")))
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _li: self._rename())
        lay.addWidget(self.list, 1)
        self.stats = QLabel()
        self.stats.setObjectName("Hint")
        lay.addWidget(self.stats)
        row = QHBoxLayout()
        for ic, label, fn in (("plus", "Nowa kolekcja…", self._new), ("folder_plus", "Nowa podkolekcja…", self._new_sub),
                              ("tag", "Zmień nazwę…", self._rename), ("trash", "Usuń kolekcję…", self._delete)):
            b = QPushButton(icon(ic), tr(label))
            set_tip(b, label.rstrip("…") if label != "Zmień nazwę…" else "Zmień nazwę kolekcji")
            if fn == self._new_sub:
                self.b_sub = b
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        close = QPushButton(tr("Zamknij"))
        set_tip(close, "Zamknij okno")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.refresh()

    def current(self) -> str | None:
        li = self.list.currentItem()
        return li.data(Qt.ItemDataRole.UserRole) if li else None

    def refresh(self, select: str | None = None) -> None:
        cur = select or self.current()
        self.list.clear()
        for name, n in self.lib.collection_counts().items():
            li = QListWidgetItem(icon("folder_plus"), "      " * coll_depth(name) + f"{coll_leaf(name)}   ({n})")
            li.setData(Qt.ItemDataRole.UserRole, name)
            li.setToolTip(name)
            self.list.addItem(li)
            if name == cur:
                self.list.setCurrentItem(li)
        mb = self.lib.disk_usage() / (1024 * 1024)
        self.stats.setText(tr("Assety w bibliotece") + f": {self.lib.count()}   •   " + tr("Na dysku") + f": {mb:.1f} MB")

    def _new(self):
        name = self.browser.new_collection_dialog()
        if name:
            self.refresh(name)

    def _new_sub(self):
        parent = self.current()
        name = self.browser.new_collection_dialog(parent) if parent else None
        if name:
            self.refresh(name)

    def _rename(self):
        name = self.current()
        if name:
            new = self.browser.rename_collection_dialog(name)
            self.refresh(new or name)

    def _delete(self):
        name = self.current()
        if name and self.browser.delete_collection_dialog(name):
            self.refresh()


class _StripSignals(QObject):
    done = Signal(int, str)     # id assetu, ścieżka paska klatek
    failed = Signal(int)


class _StripJob(QRunnable):
    """Pasek klatek do podglądu po najechaniu – liczony w tle (ok. 0,7 s dla 1080p60)."""

    def __init__(self, aid: int, path: str, signature: str, signals: _StripSignals):
        super().__init__()
        self.aid, self.path, self.signature, self.signals = aid, path, signature, signals

    def run(self) -> None:
        try:
            out = MediaCache(self.signature).strip(self.path)
            self.signals.done.emit(self.aid, str(out))
        except Exception:  # noqa: BLE001 – uszkodzony plik: zostaje zwykła miniatura
            self.signals.failed.emit(self.aid)


class _ThumbSignals(QObject):
    done = Signal(object, object, object)   # klucz ikony, Asset, QImage przeskalowana do kanwy (albo None)


def load_thumb_image(lib: AssetLibrary, a: Asset, canvas: tuple[int, int]) -> QImage | None:
    """Miniatura assetu wczytana i przeskalowana do kanwy kafelka (brakującą tworzy z pliku). Bez bazy danych
    i bez QPixmap – można ją wołać w wątku tła."""
    tp = lib.thumb_file(a)
    if not tp:
        return None
    img = QImage(tp)
    if img.isNull():
        return None
    return img.scaled(canvas[0], canvas[1], Qt.AspectRatioMode.KeepAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)


class _ThumbJob(QRunnable):
    """Miniatura kafelka liczona w tle: odczyt PNG i skalowanie (dawniej w wątku GUI – zacinało wyszukiwanie przy
    tysiącach wyników), a brakująca miniatura – także jej utworzenie z oryginału albo klatki wideo."""

    def __init__(self, key: tuple, a: Asset, lib: AssetLibrary, canvas: tuple[int, int], signals: _ThumbSignals):
        super().__init__()
        self.key, self.a, self.lib, self.canvas, self.signals = key, a, lib, canvas, signals

    def run(self) -> None:
        try:
            img = load_thumb_image(self.lib, self.a, self.canvas)
        except Exception:  # noqa: BLE001 – uszkodzony plik: kafelek dostaje ikonę zastępczą
            img = None
        try:
            self.signals.done.emit(self.key, self.a, img)
        except RuntimeError:            # widok zamknięty w trakcie liczenia
            pass


def _media_badge(pm: QPixmap, a: Asset) -> None:
    """Na miniaturze mediów: ikona typu, czas trwania, znacznik linku lub brakującego pliku."""
    info = a.media_info
    p = QPainter(pm)
    if pm.width() != 208:           # odznaki rysowane w skali kanwy 208 px (kafelki 16:9 Trybu Wideo – większe)
        sc = pm.width() / 208
        p.scale(sc, sc)
        pm_w, pm_h = 208, round(pm.height() / sc)
    else:
        pm_w, pm_h = pm.width(), pm.height()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    f = QFont("Segoe UI")
    f.setPixelSize(17)
    f.setBold(True)
    p.setFont(f)
    if info is not None:
        txt = format_duration(info.duration)
        tw = p.fontMetrics().horizontalAdvance(txt) + 14
        r = QRect(pm_w - tw - 6, pm_h - 30, tw, 24)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 175))
        p.drawRoundedRect(r, 6, 6)
        p.setPen(QColor("#ffffff"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)
    kind_icon = "film" if a.kind == "video" else "music"
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 175))
    p.drawRoundedRect(QRect(6, pm_h - 30, 28, 24), 6, 6)
    p.drawPixmap(QRect(10, pm_h - 28, 20, 20), pixmap(kind_icon, "#ffffff", 20))
    if a.missing:
        p.fillRect(QRect(0, 0, pm_w, pm_h), QColor(20, 0, 0, 150))
        p.drawPixmap(QRect(pm_w // 2 - 22, pm_h // 2 - 34, 44, 44), pixmap("warning", "#ff6b6b", 44))
        p.setPen(QColor("#ff8a8a"))
        p.drawText(QRect(0, pm_h // 2 + 12, pm_w, 24), Qt.AlignmentFlag.AlignCenter, tr("Brak pliku"))
    elif a.linked:
        p.setBrush(QColor(0, 0, 0, 175))
        p.drawRoundedRect(QRect(pm_w - 34, 6, 28, 24), 6, 6)
        p.drawPixmap(QRect(pm_w - 30, 8, 20, 20), pixmap("link", "#ffffff", 20))
    p.end()


def media_tooltip(a: Asset) -> str:
    info = a.media_info
    lines = [a.name, tr(KINDS.get(a.kind, a.kind))]
    if info is not None:
        lines.append(info.summary())
        for t in info.audio if len(info.audio) > 1 else []:
            lines.append("  ♪ " + t.label())
        if info.vfr:
            lines.append(tr("Uwaga: zmienna liczba klatek (VFR) – czas obrazu i dźwięku będzie wyrównywany"))
    if a.missing:
        lines.append(tr("Brak pliku") + f": {a.path}\n" + tr("Prawy przycisk → Odszukaj plik…"))
    elif a.linked:
        lines.append(tr("Plik połączony (nie kopiowany do biblioteki)") + f":\n{a.path}")
    return "\n".join(lines)


# w Trybie Wideo palet i czcionek nie da się wstawić – biblioteka ich nie pokazuje
VIDEO_HIDDEN_KINDS = ("palette", "font")


class AssetView(QWidget):
    """Wspólna część widoków biblioteki: lista ``self.list`` (``AssetGrid``), ikony, paski klatek, import, kolekcje,
    menu kontekstowe i usuwanie. Podklasa buduje wygląd, woła ``_init_list(list)`` i definiuje ``refresh()``
    (zapytanie z własnymi filtrami); ``current_collection`` / ``select_collection`` – jeżeli ma wybór kolekcji."""

    insert_requested = Signal(int)
    media_requested = Signal(int)       # dwuklik na wideo/audio (oś czasu – tryb Wideo)
    remove_bg_requested = Signal(int)
    set_background_requested = Signal(int)
    apply_style_requested = Signal(dict)
    palette_requested = Signal(list)
    font_apply_requested = Signal(str)
    status = Signal(str)
    lib_changed = Signal()              # zmiana w bibliotece (także z drugiego widoku) – z dowolnego wątku

    CANVAS = (208, 156)                 # rozmiar miniatury kafelka (piksele ikony przed skalowaniem listy)

    def __init__(self, library: AssetLibrary, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.lib = library
        self.video_mode = False
        self.list: AssetGrid | None = None
        self._strips: dict[int, list[QIcon] | None] = {}   # None = liczy się w tle albo błąd
        self._strip_signals = _StripSignals(self)
        self._strip_signals.done.connect(self._strip_ready)
        self._strip_signals.failed.connect(lambda aid: self._strips.__setitem__(aid, None))
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        # miniatury kafelków: liczone w tle i tylko dla widocznych kafelków (z zapasem) – lista dostaje najpierw
        # ikonę zastępczą, więc wyszukiwanie z tysiącami wyników nie czeka na wczytanie wszystkich miniatur
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(2)
        self._thumb_signals = _ThumbSignals(self)
        self._thumb_signals.done.connect(self._thumb_ready)
        self._lazy: dict[int, Asset] = {}        # kafelki bieżącej listy z ikoną zastępczą: id -> asset
        self._lazy_next: dict[int, Asset] = {}   # zbierane przy budowaniu elementów, podmieniane w ``_fill``
        self._rows: dict[int, int] = {}          # id assetu -> wiersz listy
        self._queued: set = set()                # klucze ikon zleconych w tle
        self._vis_timer = QTimer(self)
        self._vis_timer.setSingleShot(True)
        self._vis_timer.setInterval(15)
        self._vis_timer.timeout.connect(self._request_visible)
        self._stale = False
        self._lib_timer = QTimer(self)
        self._lib_timer.setSingleShot(True)
        self._lib_timer.setInterval(150)
        self._lib_timer.timeout.connect(self._reload)
        self.lib_changed.connect(self._lib_timer.start)
        self._notify = self.lib_changed.emit
        _theme.notifier.changed.connect(self._theme_changed)     # etap 17: kafelki w barwach motywu
        if library is not None:                  # widok bez biblioteki (narzędzia pomiarowe) – same kafelki specjalne
            library.subscribe(self._notify)
            self.destroyed.connect(lambda *_a, lib=library, fn=self._notify: lib.unsubscribe(fn))

    def _init_list(self, lst: AssetGrid) -> None:
        self.list = lst
        lst.itemDoubleClicked.connect(self._activate)
        lst.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        lst.customContextMenuRequested.connect(self._menu)
        sc = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), lst)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda: self.selected_ids() and self._delete(self.selected_ids()))
        lst.verticalScrollBar().valueChanged.connect(lambda _v: self._vis_timer.start())
        lst.verticalScrollBar().rangeChanged.connect(lambda *_a: self._vis_timer.start())

    # ------------------------------------------------------------ odświeżanie po zmianach biblioteki
    def _reload(self) -> None:
        """Biblioteka zmieniła się (np. import w drugim trybie): ukryty widok odświeży się przy pokazaniu."""
        if not self.isVisible():
            self._stale = True
            return
        self._stale = False
        self.refresh_collections()
        self.refresh()

    def _theme_changed(self) -> None:
        _icon_cache.clear()
        self._reload()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._vis_timer.start()
        if self._stale:
            self._stale = False
            self.refresh_collections()
            self.refresh()

    def refresh(self) -> None:
        raise NotImplementedError

    def refresh_collections(self) -> None:
        pass

    def current_collection(self) -> str:
        return ""

    def select_collection(self, name: str) -> None:
        pass

    def _fill(self, items: list) -> None:
        """Podmienia elementy listy, zachowując przewinięcie i zaznaczenie (odświeżanie w tle nie skacze)."""
        lst = self.list
        lst.stop_scrub()
        keep = {li.data(Qt.ItemDataRole.UserRole) for li in lst.selectedItems()}
        bar = lst.verticalScrollBar()
        pos = bar.value()
        lst.setUpdatesEnabled(False)
        self._lazy, self._lazy_next = self._lazy_next, {}
        self._rows = {}
        try:
            lst.clear()
            for row, li in enumerate(items):
                lst.addItem(li)
                key = li.data(Qt.ItemDataRole.UserRole)
                if isinstance(key, int):
                    self._rows[key] = row
                if key in keep:
                    li.setSelected(True)
            bar.setValue(min(pos, bar.maximum()))
        finally:
            lst.setUpdatesEnabled(True)
        self._vis_timer.start()

    def asset_tip(self, a: Asset) -> str:
        tip = media_tooltip(a) if a.is_media else f"{a.name}\n{tr(KINDS.get(a.kind, a.kind))}"
        if a.w and not a.is_media:
            tip += f"  {a.w}×{a.h}"
        if a.kind == "font":
            tip += "\n" + ", ".join((a.json or {}).get("families", []))
        if a.kind == "element":
            tip += "\n" + tr("Obiektów") + f": {len((a.json or {}).get('items', []))}"
        if a.collection:
            tip += "\n" + tr("Kolekcja") + f": {a.collection}"
        if a.tags:
            tip += "\n#" + " #".join(a.tags)
        return tip + "\n" + tr("Dwuklik = użyj, prawy przycisk = więcej opcji")

    def _icon_key(self, a: Asset) -> tuple:
        return ((a.id, a.added, a.path, a.missing) if a.is_media else (a.id, a.added)) + (self.CANVAS,)

    def _placeholder(self) -> QIcon:
        """Pusty kafelek w barwie motywu – do czasu wczytania miniatury w tle."""
        key = ("placeholder", self.CANVAS)
        ic = _cache_get(key)
        if ic is None:
            pm = QPixmap(*self.CANVAS)
            pm.fill(QColor(_th().tile))
            ic = _cache_put(key, QIcon(pm))
        return ic

    def _decorate(self, a: Asset, base: QIcon, base_key) -> QIcon:
        """Ikona kafelka z dodatkami widoku (Tryb Wideo: ▶ dźwięku, ✓ użytych) – tu bez zmian."""
        return base

    def _icon_for(self, a: Asset, lazy: bool = True) -> QIcon:
        """Ikona kafelka. Miniatura spoza pamięci podręcznej (``lazy``) – ikona zastępcza, a właściwa ikona
        wczytuje się w tle, gdy kafelek jest widoczny (``_request_visible``)."""
        key = self._icon_key(a)
        ic = _cache_get(key)
        if ic is not None:
            return ic
        if a.kind == "font":
            fams = (a.json or {}).get("families") or register_font_file(a.path)
            return _cache_put(key, _font_icon(fams[0] if fams else a.name))
        if a.kind == "palette":
            return _cache_put(key, _palette_icon((a.json or {}).get("colors", [])))
        if a.kind == "textstyle":
            return _cache_put(key, _style_icon(a.json or {}))
        if not lazy or self.lib is None:
            img = load_thumb_image(self.lib, a, self.CANVAS) if self.lib is not None else None
            return _cache_put(key, self._compose_icon(a, img))
        self._lazy_next[a.id] = a
        return self._placeholder()

    def _compose_icon(self, a: Asset, img: QImage | None) -> QIcon:
        """Kafelek z wczytanej (przeskalowanej) miniatury – albo ikona typu mediów, gdy miniatury nie ma."""
        cw, ch = self.CANVAS
        if img is not None:
            pm = QPixmap(cw, ch)
            pm.fill(QColor(_th().tile))
            p = QPainter(pm)
            p.drawImage((cw - img.width()) // 2, (ch - img.height()) // 2, img)
            p.end()
            if a.is_media:
                _media_badge(pm, a)
            return QIcon(pm)
        if a.is_media:
            pm = QPixmap(cw, ch)
            pm.fill(QColor(_th().tile))
            p = QPainter(pm)
            p.drawPixmap(QRect((cw - 56) // 2, (ch - 56) // 2 - 10, 56, 56),
                         pixmap("film" if a.kind == "video" else "music", "dim", 56))
            p.end()
            _media_badge(pm, a)
            return QIcon(pm)
        return icon("image")

    def _request_visible(self) -> None:
        """Zleca w tle miniatury kafelków widocznych (z zapasem pół ekranu w górę i ekranu w dół). Zlecenia
        jeszcze nierozpoczęte, a już niewidoczne (przewinięcie, nowe wyszukiwanie), są porzucane."""
        lst = self.list
        if lst is None or not self._lazy or not lst.isVisible():
            return
        try:
            lst.executeDelayedItemsLayout()      # układ po ``_fill`` mógł jeszcze nie zapaść
        except (AttributeError, RuntimeError):
            pass
        n = lst.count()
        vp = lst.viewport().rect()
        top, bottom = vp.top() - vp.height() // 2, vp.bottom() + vp.height()
        lo, hi = 0, n                            # kafelki idą wierszami – pierwszy sięgający widoku: bisekcja
        while lo < hi:
            mid = (lo + hi) // 2
            if lst.visualItemRect(lst.item(mid)).bottom() < top:
                lo = mid + 1
            else:
                hi = mid
        self._thumb_pool.clear()
        self._queued.clear()
        for row in range(lo, n):
            li = lst.item(row)
            if lst.visualItemRect(li).top() > bottom:
                break
            a = self._lazy.get(li.data(Qt.ItemDataRole.UserRole))
            if a is None:
                continue
            key = self._icon_key(a)
            ic = _cache_get(key)
            if ic is not None:                   # wczytana tymczasem przez drugi widok
                self._apply_icon(a, key, ic)
            elif key not in self._queued:
                self._queued.add(key)
                self._thumb_pool.start(_ThumbJob(key, a, self.lib, self.CANVAS, self._thumb_signals))

    def _thumb_ready(self, key, a: Asset, img) -> None:
        self._queued.discard(key)
        ic = _cache_put(key, self._compose_icon(a, img))
        cur = self._lazy.get(a.id)
        if cur is not None and self._icon_key(cur) == key:
            self._apply_icon(cur, key, ic)

    def _apply_icon(self, a: Asset, key, base: QIcon) -> None:
        self._lazy.pop(a.id, None)
        lst = self.list
        row = self._rows.get(a.id)
        li = lst.item(row) if row is not None else None
        if li is None or li.data(Qt.ItemDataRole.UserRole) != a.id:
            return
        ic = self._decorate(a, base, key)
        if lst._scrub_item is li:                # przewijanie klatek wideo – po nim kafelek wróci do tej ikony
            lst._scrub_icon = ic
        else:
            li.setIcon(ic)

    def wait_icons(self) -> None:
        """Czeka na miniatury widocznych kafelków (testy, pomiary)."""
        from PySide6.QtWidgets import QApplication
        self._vis_timer.stop()
        self._request_visible()
        self._thumb_pool.waitForDone()
        QApplication.processEvents()

    def strip_frames(self, aid: int) -> list[QIcon] | None:
        """Klatki podglądu dla wideo pod kursorem; pierwsze wywołanie zleca liczenie w tle (zwraca None)."""
        if aid in self._strips:
            return self._strips[aid]
        a = self.lib.get(aid)
        if a is None or a.kind != "video" or a.missing or not a.signature:
            self._strips[aid] = None
            return None
        self._strips[aid] = None
        self._pool.start(_StripJob(aid, a.path, a.signature, self._strip_signals))
        return None

    def _strip_ready(self, aid: int, path: str) -> None:
        icons = []
        cw, ch = self.CANVAS
        for im in load_strip(Path(path)):
            src = QPixmap.fromImage(pil_to_qimage(im))
            pm = QPixmap(cw, ch)
            pm.fill(QColor("#000000"))
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            sc = src.scaled(cw, ch, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((cw - sc.width()) // 2, (ch - sc.height()) // 2, sc)
            p.end()
            icons.append(QIcon(pm))
        self._strips[aid] = icons or None

    def selected_ids(self) -> list[int]:
        return [d for d in (li.data(Qt.ItemDataRole.UserRole) for li in self.list.selectedItems()) if isinstance(d, int)]

    # ------------------------------------------------------------ import
    def import_paths(self, paths: list[str], tags=(), collection="", report: bool = True) -> list[int]:
        """Importuje pliki/foldery z oknem postępu. Zwraca id dodanych (lub już istniejących) assetów.
        ``collection`` – nazwa albo funkcja ``(Path) -> nazwa`` (import folderu z podkolekcjami)."""
        supported = IMAGE_EXT | FONT_EXT | MEDIA_EXT
        files: list[Path] = []
        for p in paths:
            pp = Path(p)
            if pp.is_dir():
                files += sorted(f for f in pp.rglob("*") if f.is_file() and f.suffix.lower() in supported)
            else:
                files.append(pp)
        if not files:
            if report and paths:
                QMessageBox.information(self, tr("Import do biblioteki"), tr("Brak obsługiwanych plików do importu."))
            return []
        big = any(f.is_file() and f.stat().st_size >= BIG_FILE for f in files[:50])
        ids: list[int] = []
        results: list[ImportResult] = []
        with Progress(self, tr("Import do biblioteki"), len(files), show_now=len(files) >= 2 or big) as pr:
            for f in files:
                if not pr.step(tr("Importuję") + f": {f.name}"):
                    break
                r = self.lib.import_file(str(f), tags=tags,
                                         collection=collection(f) if callable(collection) else collection)
                if r.aid is not None:
                    a = self.lib.get(r.aid)
                    if a and a.kind == "font":
                        fams = register_font_file(a.path)
                        if not fams:
                            self.lib.delete(r.aid)
                            r = ImportResult(str(f), "failed", reason="Plik nie jest poprawną czcionką lub jest uszkodzony")
                        elif not a.data:
                            self.lib.update(r.aid, data={"families": fams})
                if r.aid is not None:
                    ids.append(r.aid)
                results.append(r)
            cancelled = pr.cancelled
        self.refresh_collections()
        self.refresh()
        added = sum(r.status == "added" for r in results)
        dup = sum(r.status == "exists" for r in results)
        failed = [r for r in results if r.status == "failed"]
        msg = tr("Zaimportowano") + f": {added}"
        if dup:
            msg += f", {tr('już w bibliotece')}: {dup}"
        if failed:
            msg += f", {tr('błędy')}: {len(failed)}"
        if cancelled:
            msg += f" – {tr('przerwano')} ({len(results)}/{len(files)})"
        self.status.emit(msg)
        if failed and report:
            lines = "\n".join(f"• {Path(r.path).name}: {tr(r.reason)}" for r in failed[:12])
            more = f"\n… (+{len(failed) - 12})" if len(failed) > 12 else ""
            QMessageBox.warning(self, tr("Import do biblioteki"),
                                tr("Niektórych plików nie udało się zaimportować:") + f"\n\n{lines}{more}")
        return ids

    def import_files_dialog(self) -> None:
        img = " ".join("*" + e for e in sorted(IMAGE_EXT))
        fonts = font_filter_string()
        vid = " ".join("*" + e for e in sorted(VIDEO_EXT))
        aud = " ".join("*" + e for e in sorted(AUDIO_EXT))
        files, _ = QFileDialog.getOpenFileNames(
            self, tr("Importuj do biblioteki"), "",
            f"{tr('Wszystkie obsługiwane')} ({img} {fonts} {vid} {aud});;{tr('Obrazy')} ({img});;"
            f"{tr('Wideo')} ({vid});;{tr('Audio')} ({aud});;{tr('Czcionki')} ({fonts})")
        if files:
            self.import_paths(files)

    def import_fonts_dialog(self) -> list[str]:
        """Okno importu czcionek. Zwraca nazwy nowych rodzin czcionek."""
        fonts = font_filter_string()
        unsupported = " ".join("*" + e for e in UNSUPPORTED_FONTS)
        files, _ = QFileDialog.getOpenFileNames(
            self, tr("Importuj czcionki") + " (TTF, OTF, TTC, OTC, WOFF)", "",
            f"{tr('Czcionki')} ({fonts});;{tr('Inne formaty czcionek (nieobsługiwane)')} ({unsupported})")
        if not files:
            return []
        ids = self.import_paths(files, report=True)
        fams: list[str] = []
        for aid in ids:
            a = self.lib.get(aid)
            if a and a.kind == "font":
                fams += [f for f in (a.json or {}).get("families", []) if f not in fams]
        if fams:
            QMessageBox.information(
                self, tr("Czcionki zaimportowane"),
                tr("Dostępne czcionki") + ":\n" + "\n".join(f"• {f}" for f in fams) + "\n\n" +
                tr("Znajdziesz je na liście czcionek w panelu Właściwości (zaznacz tekst)."))
        return fams

    def import_folder_dialog(self) -> None:
        """Wybór folderu → okno: kolekcja, „Synchronizuj ten folder”, „Z podfolderami” (etap 22)."""
        from studio_hd.ui.folder_watch import SyncFolderDialog
        d = QFileDialog.getExistingDirectory(self, tr("Wybierz folder"))
        if not d:
            return
        dlg = SyncFolderDialog(d, self.lib.collections(), parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.import_folder(d, dlg.collection(), dlg.sync.isChecked(), dlg.recursive.isChecked(), dlg.nested_on())

    def import_folder(self, path: str, collection: str = "", sync: bool = False, recursive: bool = True,
                      nested: bool = True) -> list[int]:
        """Import folderu bez okien wyboru. ``sync`` – folder trafia na listę synchronizowanych; pliki, które się
        jeszcze zapisują, pomijamy (dojdą przy synchronizacji). ``nested`` – podfoldery jako podkolekcje."""
        import time as _time
        from studio_hd.core import folder_sync as FS
        from studio_hd.core.assets_db import SyncedFolder
        from studio_hd.ui.folder_watch import watcher_of
        collection = norm_collection(collection)
        if sync:
            folder = self.lib.add_synced_folder(path, collection, recursive, nested)
        else:
            folder = SyncedFolder(str(Path(path).resolve()), collection, recursive, nested=nested)
        files, _dirs = FS.list_files(folder, {norm_path(self.lib.root)})
        if sync:
            now = _time.time()
            files = [f for f in files if now - f.stat().st_mtime >= FS.BUSY_S]
        ids: list[int] = []
        if files:
            ids = self.import_paths([str(f) for f in files], collection=lambda f: FS.collection_for(folder, f),
                                    report=not sync)
        elif not sync:
            QMessageBox.information(self, tr("Import do biblioteki"), tr("Brak obsługiwanych plików do importu."))
        if sync:
            w = watcher_of(self.lib)
            if w is not None:
                w.sync_now(folder.path)
            self.refresh_collections()
            self.status.emit(tr("Folder synchronizowany") + f": {folder.name}")
        return ids

    def sync_collection(self, name: str) -> bool:
        """„Synchronizuj teraz” dla kolekcji folderu synchronizowanego."""
        from studio_hd.ui.folder_watch import watcher_of
        path = collection_folder(self.lib.synced_collections(), name)
        w = watcher_of(self.lib)
        if not path or w is None:
            return False
        w.sync_now(path)
        self.status.emit(tr("Synchronizuję folder") + f": {Path(path).name}")
        return True

    def new_palette_dialog(self) -> None:
        txt, ok = QInputDialog.getText(self, tr("Nowa paleta"), tr("Kolory HEX oddzielone spacją:"),
                                       text="#111111 #ffd400 #ff2d55 #7c5cff #ffffff")
        if ok and txt.strip():
            cols = [c if c.startswith("#") else "#" + c for c in txt.split()]
            name, ok2 = QInputDialog.getText(self, tr("Nowa paleta"), tr("Nazwa palety:"), text=tr("Moja paleta"))
            self.lib.add_data(name if ok2 else "Paleta", "palette", {"colors": cols})
            self.refresh()

    # ------------------------------------------------------------ collections
    def _fill_collection_menu(self, m: QMenu) -> None:
        m.clear()
        cur = self.current_collection()
        a = m.addAction(icon("plus"), tr("Nowa kolekcja…"), self.new_collection_dialog)
        set_tip(a, "Nowa kolekcja")
        a = m.addAction(icon("folder_plus"), tr("Nowa podkolekcja w bieżącej…"), lambda: self.new_collection_dialog(cur))
        set_tip(a, "Nowa podkolekcja")
        a.setEnabled(bool(cur))
        a = m.addAction(icon("tag"), tr("Zmień nazwę bieżącej kolekcji…"), lambda: self.rename_collection_dialog(cur))
        set_tip(a, "Zmień nazwę kolekcji")
        a.setEnabled(bool(cur))
        a = m.addAction(icon("trash", "#ff6b6b"), tr("Usuń bieżącą kolekcję…"), lambda: self.delete_collection_dialog(cur))
        set_tip(a, "Usuń kolekcję")
        a.setEnabled(bool(cur))
        if cur and collection_folder(self.lib.synced_collections(), cur):
            a = m.addAction(icon("sync"), tr("Synchronizuj teraz"), lambda: self.sync_collection(cur))
            set_tip(a, "Synchronizuj teraz")
        m.addSeparator()
        a = m.addAction(icon("settings"), tr("Zarządzaj kolekcjami…"), self.manage_collections)
        set_tip(a, "Zarządzaj kolekcjami")
        if not cur:
            hint_a = m.addAction(tr("(wybierz kolekcję na liście, aby ją edytować)"))
            hint_a.setEnabled(False)

    def manage_collections(self) -> None:
        CollectionsDialog(self).exec()
        self.refresh_collections()
        self.refresh()

    def new_collection_dialog(self, parent: str = "") -> str | None:
        """Nowa kolekcja; ``parent`` – podkolekcja tej kolekcji. Ukośnik w nazwie też tworzy podkolekcję."""
        if parent:
            name, ok = QInputDialog.getText(self, tr("Nowa podkolekcja"),
                                            tr("Nazwa podkolekcji w") + f" „{parent}”:")
        else:
            name, ok = QInputDialog.getText(self, tr("Nowa kolekcja"),
                                            tr("Nazwa kolekcji (ukośnik / tworzy podkolekcję):"))
        name = norm_collection(name)
        if not ok or not name:
            return None
        if parent:
            name = parent + COLL_SEP + name
        self.lib.create_collection(name)
        ids = self.selected_ids()
        if ids and QMessageBox.question(self, tr("Nowa kolekcja"),
                                        tr("Przenieść zaznaczone assety do nowej kolekcji?")) == QMessageBox.StandardButton.Yes:
            for i in ids:
                self.lib.update(i, collection=name)
        self.refresh_collections()
        self.refresh()
        return name

    def rename_collection_dialog(self, name: str) -> str | None:
        if not name:
            return None
        synced = self.lib.synced_collections()
        if name not in synced and collection_folder(synced, name):
            QMessageBox.information(self, tr("Zmień nazwę kolekcji"),
                                    tr("Ta kolekcja odpowiada podfolderowi folderu synchronizowanego – zmień nazwę "
                                       "tego podfolderu na dysku, a kolekcja zmieni się przy synchronizacji."))
            return None
        new, ok = QInputDialog.getText(self, tr("Zmień nazwę kolekcji"), tr("Nowa nazwa:"), text=name)
        new = norm_collection(new)
        if not ok or not new or new == name:
            return None
        if new in self.lib.collections() and QMessageBox.question(
                self, tr("Zmień nazwę kolekcji"),
                tr("Kolekcja o tej nazwie już istnieje. Połączyć obie kolekcje?")) != QMessageBox.StandardButton.Yes:
            return None
        cur = self.current_collection()
        self.lib.rename_collection(name, new)
        self.refresh_collections()
        if in_collection(cur, name):                  # bieżąca kolekcja albo jej podkolekcja
            self.select_collection(new + cur[len(name):])
        self.refresh()
        return new

    def delete_collection_dialog(self, name: str) -> bool:
        """Pyta, czy usunąć samą kolekcję, czy razem z assetami. Zwraca True, gdy coś usunięto."""
        if not name:
            return False
        ids = self.lib.collection_ids(name)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Usuń kolekcję"))
        box.setText(tr("Usunąć kolekcję") + f" „{name}”?")
        subs = [c for c in self.lib.collections() if in_collection(c, name) and c != name]
        box.setInformativeText(
            tr("Kolekcja zawiera assetów") + f": {len(ids)}.\n" +
            (tr("Razem z nią zostaną usunięte podkolekcje") + f": {len(subs)}.\n" if subs else "") + "\n" +
            tr("„Usuń tylko kolekcję” – assety zostaną w bibliotece bez kolekcji.") + "\n" +
            tr("„Usuń z assetami” – assety zostaną trwale usunięte z biblioteki (tego nie można cofnąć)."))
        only = box.addButton(tr("Usuń tylko kolekcję"), QMessageBox.ButtonRole.AcceptRole)
        with_assets = box.addButton(tr("Usuń z assetami"), QMessageBox.ButtonRole.DestructiveRole) if ids else None
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is with_assets and with_assets is not None:
            removed = self._delete_assets(ids, tr("Usuwanie kolekcji") + f" „{name}”")
            if removed < len(ids):  # przerwano – kolekcja zostaje z resztą assetów
                self._after_delete()
                return removed > 0
            self.lib.delete_collection(name)
        elif clicked is only:
            self.lib.delete_collection(name)
        else:
            return False
        if in_collection(self.current_collection(), name):
            self.select_collection("")
        self._after_delete()
        self.status.emit(tr("Usunięto kolekcję") + f": {name}")
        return True

    # ------------------------------------------------------------ actions
    def _activate(self, li: QListWidgetItem) -> None:
        d = li.data(Qt.ItemDataRole.UserRole)
        a = self.lib.get(d) if isinstance(d, int) else None
        if not a:
            return
        if a.kind == "palette":
            self.palette_requested.emit((a.json or {}).get("colors", []))
        elif a.kind == "textstyle":
            self.apply_style_requested.emit(a.json or {})
        elif a.kind == "font":
            fams = (a.json or {}).get("families", [])
            if fams:
                self.font_apply_requested.emit(fams[0])
        elif a.is_media:
            if a.missing:
                self.relink_dialog(a.id)
            else:
                self.media_requested.emit(a.id)
        else:
            self.insert_requested.emit(a.id)

    def _menu(self, pos) -> None:
        m = self._build_menu(self.selected_ids())
        if m is not None:
            m.exec(self.list.mapToGlobal(pos))

    def _build_menu(self, ids) -> QMenu | None:
        """Menu kontekstowe zaznaczonych assetów (osobno od exec – testy sprawdzają pozycje)."""
        if not ids:
            return None
        a = self.lib.get(ids[0])
        m = QMenu(self)
        m.setToolTipsVisible(True)
        insert = tr("Wstaw na oś czasu") if self.video_mode else tr("Wstaw na płótno")
        if a.kind == "element":
            m.addAction(icon("plus"), insert, lambda: [self.insert_requested.emit(i) for i in ids])
            m.addSeparator()
        elif a.is_media:
            if a.missing:
                m.addAction(icon("search"), tr("Odszukaj plik…"), lambda: self.relink_dialog(ids[0]))
            else:
                m.addAction(icon("folder_open"), tr("Pokaż w folderze"), lambda: reveal_in_explorer(a.path))
            m.addSeparator()
        elif a.kind not in DATA_KINDS:
            m.addAction(icon("plus"), insert, lambda: [self.insert_requested.emit(i) for i in ids])
            if not self.video_mode:
                m.addAction(icon("image"), tr("Ustaw jako tło"), lambda: self.set_background_requested.emit(ids[0]))
            m.addAction(icon("scissors"), tr("Usuń tło (AI) → nowy asset"), lambda: self.remove_bg_requested.emit(ids[0]))
            m.addSeparator()
        if a.kind == "font" and not self.video_mode:
            for fam in (a.json or {}).get("families", [])[:6]:
                m.addAction(icon("text"), tr("Użyj w zaznaczonym tekście") + f": {fam}",
                            lambda f=fam: self.font_apply_requested.emit(f))
            m.addSeparator()
        m.addAction(icon("star"), tr("Przełącz ulubione"), lambda: self._toggle_fav(ids))
        m.addAction(icon("tag"), tr("Dodaj tagi…"), lambda: self._add_tags(ids))
        m.addAction(icon("folder_plus"), tr("Przenieś do kolekcji…"), lambda: self._set_collection(ids))
        if any(self.lib.get(i).collection for i in ids):
            m.addAction(tr("Usuń z kolekcji"), lambda: self._clear_collection(ids))
        # typ zmieniamy tylko w obrębie grupy: obrazy ↔ obrazy, audio ↔ muzyka ↔ efekty (wideo zostaje wideo)
        group = IMAGE_KINDS if a.kind in IMAGE_KINDS else AUDIO_KINDS if a.kind in AUDIO_KINDS else ()
        same = [i for i in ids if self.lib.get(i).kind in group]
        if group and len(same) == len(ids):
            km = m.addMenu(tr("Zmień typ"))
            for k in group:
                km.addAction(tr(KINDS[k]), lambda kk=k: self._set_kind(ids, kk))
        if len(ids) == 1:
            m.addAction(tr("Zmień nazwę…"), lambda: self._rename(ids[0]))
        m.addSeparator()
        m.addAction(tr("Zaznacz wszystkie widoczne"), self.list.selectAll)
        m.addAction(icon("trash", "#ff6b6b"), tr("Usuń z biblioteki") + (f" ({len(ids)})" if len(ids) > 1 else ""),
                    lambda: self._delete(ids))
        return m

    def _toggle_fav(self, ids):
        for i in ids:
            a = self.lib.get(i)
            self.lib.update(i, favorite=not a.favorite)
        self.refresh()

    def _add_tags(self, ids):
        txt, ok = QInputDialog.getText(self, tr("Tagi"), tr("Tagi oddzielone przecinkami:"))
        if ok and txt.strip():
            self.lib.add_tags(ids, [t.strip() for t in txt.replace("#", "").split(",")])
            self.refresh()

    def _set_collection(self, ids):
        cols = self.lib.collections()
        txt, ok = QInputDialog.getItem(self, tr("Kolekcja"), tr("Nazwa kolekcji:"), cols or [""], 0, True)
        if ok:
            name = txt.strip()
            self.lib.create_collection(name)
            for i in ids:
                self.lib.update(i, collection=name)
            self.refresh_collections()
            self.refresh()

    def _clear_collection(self, ids):
        for i in ids:
            self.lib.update(i, collection="")
        self.refresh_collections()
        self.refresh()

    def _set_kind(self, ids, kind):
        for i in ids:
            self.lib.update(i, kind=kind)
        self.refresh()

    def relink_dialog(self, aid: int) -> bool:
        """Wskazanie nowego położenia brakującego pliku wideo/audio."""
        a = self.lib.get(aid)
        if not a:
            return False
        start = str(Path(a.path).parent) if Path(a.path).parent.is_dir() else ""
        exts = " ".join("*" + e for e in sorted(MEDIA_EXT))
        f, _ = QFileDialog.getOpenFileName(self, tr("Odszukaj plik") + f": {Path(a.path).name}", start,
                                           f"{tr('Wideo i audio')} ({exts})")
        if not f:
            return False
        ok = self.lib.relink_media(aid, f)
        if not ok:
            q = QMessageBox.question(
                self, tr("Odszukaj plik"),
                tr("Wybrany plik różni się od oryginału (inna zawartość). Użyć go mimo to?"))
            if q != QMessageBox.StandardButton.Yes:
                return False
            ok = self.lib.relink_media(aid, f, force=True)
        self._strips.pop(aid, None)
        self.refresh()
        self.status.emit(tr("Plik odnaleziony") + f": {Path(f).name}")
        return ok

    def _rename(self, aid):
        a = self.lib.get(aid)
        txt, ok = QInputDialog.getText(self, tr("Zmień nazwę"), tr("Nazwa:"), text=a.name)
        if ok and txt.strip():
            self.lib.update(aid, name=txt.strip())
            self.refresh()

    def _delete_assets(self, ids: list[int], title: str) -> int:
        """Usuwa assety z oknem postępu (anulowanie przerywa). Zwraca liczbę usuniętych."""
        removed = 0
        with Progress(self, title, len(ids), show_now=len(ids) >= 20) as pr:
            for aid in ids:
                a = self.lib.get(aid)
                if not pr.step(tr("Usuwam") + f": {a.name if a else aid}"):
                    break
                if a and a.kind == "font" and a.path:
                    unregister_font_file(a.path)
                self.lib.delete(aid)
                removed += 1
        return removed

    def _after_delete(self) -> None:
        self.refresh_collections()
        self.refresh()

    def _delete(self, ids):
        q = tr("Usunąć zaznaczone assety z biblioteki?") + f" ({len(ids)})"
        if QMessageBox.question(self, tr("Usuń"), q) == QMessageBox.StandardButton.Yes:
            n = self._delete_assets(ids, tr("Usuwanie assetów"))
            self._after_delete()
            self.status.emit(tr("Usunięto z biblioteki") + f": {n}")


class AssetBrowser(AssetView):
    """Biblioteka Trybu Grafika (dok po lewej): szukaj + import, rodzaj, kolekcja, ulubione, kolor."""

    def __init__(self, library: AssetLibrary, parent=None):
        super().__init__(library, parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 6)
        lay.setSpacing(6)
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Szukaj… (nazwa, #tag)"))
        search_act = self.search.addAction(icon("search", "dim"), QLineEdit.ActionPosition.LeadingPosition)
        set_tip(search_act, "Szukaj w bibliotece")
        search_act.triggered.connect(lambda: self.search.setFocus())
        self.search.setClearButtonEnabled(True)
        clear_act = self.search.findChild(QAction, "_q_qlineeditclearaction")
        if clear_act is not None:
            set_tip(clear_act, "Wyczyść wyszukiwanie")
        row.addWidget(self.search, 1)
        imp = QToolButton()
        imp.setIcon(icon("plus"))
        set_tip(imp, "Importuj pliki do biblioteki")
        imp.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(self)
        m.setToolTipsVisible(True)
        for ic, label, fn in (("image", "Importuj pliki…", self.import_files_dialog),
                              ("folder_plus", "Importuj cały folder…", self.import_folder_dialog),
                              ("text", "Importuj czcionki…", self.import_fonts_dialog),
                              ("palette", "Nowa paleta kolorów…", self.new_palette_dialog)):
            a = m.addAction(icon(ic), tr(label), fn)
            set_tip(a, label.rstrip("…"))
            if fn == self.new_palette_dialog:
                self.palette_action = a
        imp.setMenu(m)
        row.addWidget(imp)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItem(tr("Wszystko"), "")
        for k, label in KINDS.items():
            self.kind.addItem(tr(label), k)
        self.kind.setToolTip(tr("Pokaż tylko wybrany typ assetów"))
        row2.addWidget(self.kind, 1)
        self.coll = CollectionCombo()
        self.coll.setToolTip(tr("Pokaż tylko assety z wybranej kolekcji"))
        row2.addWidget(self.coll, 1)
        self.coll_btn = QToolButton()
        self.coll_btn.setIcon(icon("settings"))
        set_tip(self.coll_btn, "Zarządzaj kolekcjami")
        self.coll_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        cm = QMenu(self)
        cm.setToolTipsVisible(True)
        cm.aboutToShow.connect(lambda: self._fill_collection_menu(cm))
        self.coll_btn.setMenu(cm)
        row2.addWidget(self.coll_btn)
        lay.addLayout(row2)
        row3 = QHBoxLayout()
        self.fav = QToolButton()
        self.fav.setCheckable(True)
        self.fav.setIcon(icon("star"))
        set_tip(self.fav, "Tylko ulubione")
        row3.addWidget(self.fav)
        self.color_on = QToolButton()
        self.color_on.setCheckable(True)
        self.color_on.setIcon(icon("palette"))
        set_tip(self.color_on, "Filtruj po kolorze dominującym")
        row3.addWidget(self.color_on)
        self.color = ColorButton("#ff0000")
        set_tip(self.color, "Kolor do filtrowania")
        self.color.setVisible(False)
        row3.addWidget(self.color)
        row3.addStretch(1)
        lay.addLayout(row3)
        lst = AssetGrid(self)
        lay.addWidget(lst, 1)
        self._init_list(lst)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(180)
        self._timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda _t: self._timer.start())
        self.kind.currentIndexChanged.connect(lambda _i: self.refresh())
        self.coll.currentIndexChanged.connect(lambda _i: self.refresh())
        self.fav.toggled.connect(lambda _v: self.refresh())
        self.color_on.toggled.connect(lambda v: (self.color.setVisible(v), self.refresh()))
        self.color.color_changed.connect(lambda _c: self._timer.start())
        self.register_fonts()
        self.refresh_collections()
        self.refresh()

    # ------------------------------------------------------------ data
    def register_fonts(self) -> None:
        for a in self.lib.fonts():
            fams = register_font_file(a.path) if a.path and Path(a.path).exists() else []
            if fams and not a.data:
                self.lib.update(a.id, data={"families": fams})

    def refresh_collections(self) -> None:
        cur = self.coll.currentData()
        self.coll.blockSignals(True)
        self.coll.clear()
        self.coll.addItem(tr("Wszystkie kolekcje"), "")
        synced = self.lib.synced_collections()
        for c, n in self.lib.collection_counts().items():
            label = "    " * coll_depth(c) + f"{coll_leaf(c)} ({n})"     # podkolekcje wcięte pod nadrzędną
            folder = collection_folder(synced, c)
            if folder:                               # etap 22: kolekcja folderu synchronizowanego (lub podfolderu)
                self.coll.addItem(icon("sync"), label, c)
                tip = c + "\n" + tr("Folder synchronizowany") + f": {folder}"
            else:
                self.coll.addItem(label, c)
                tip = c
            i = self.coll.count() - 1
            self.coll.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
            if coll_depth(c):
                self.coll.setItemData(i, f"{c} ({n})", FULL_LABEL_ROLE)
        idx = self.coll.findData(cur)
        self.coll.setCurrentIndex(max(0, idx))
        self.coll.blockSignals(False)

    def current_collection(self) -> str:
        return self.coll.currentData() or ""

    def select_collection(self, name: str) -> None:
        self.coll.setCurrentIndex(max(0, self.coll.findData(name)))

    def set_video_mode(self, on: bool) -> None:
        """Tryb Wideo: bez palet i czcionek (lista, filtr rodzaju, „Nowa paleta”), menu pod oś czasu."""
        on = bool(on)
        if on == self.video_mode:
            return
        self.video_mode = on
        view = self.kind.view()
        for i in range(self.kind.count()):
            view.setRowHidden(i, on and self.kind.itemData(i) in VIDEO_HIDDEN_KINDS)
        self.palette_action.setVisible(not on)
        if on and self.kind.currentData() in VIDEO_HIDDEN_KINDS:
            self.kind.setCurrentIndex(0)          # odświeży listę
        else:
            self.refresh()

    def refresh(self) -> None:
        assets = self.lib.search(self.search.text(), kind=self.kind.currentData() or None, favorites=self.fav.isChecked(),
                                 color=self.color.color() if self.color_on.isChecked() else None,
                                 collection=self.coll.currentData() or None)
        if self.video_mode:
            assets = [a for a in assets if a.kind not in VIDEO_HIDDEN_KINDS]
        items = []
        for a in assets:
            li = QListWidgetItem(self._icon_for(a), ("★ " if a.favorite else "") + a.name[:28])
            li.setData(Qt.ItemDataRole.UserRole, a.id)
            li.setToolTip(self.asset_tip(a))
            items.append(li)
        self._fill(items)
        self.status.emit(f"{tr('Biblioteka')}: {len(assets)}")
