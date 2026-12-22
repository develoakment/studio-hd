"""Panel biblioteki Trybu Wideo (lewa góra okna, jak w Filmorze 11) – etap 15.

Rząd dużych zakładek (ikona nad podpisem): Media, Audio, Tytuły, Przejścia, Efekty, Elementy, Układy, Znaczniki.
Zakładki z treścią „do wstawienia” mają wspólny wzór ``LibraryPage``: kategorie po lewej (drzewo z licznikami,
zwijane – samo poniżej ``COLLAPSE_W``), pasek nad siatką (Importuj ▾, Szukaj, pola zakładki, rozmiar kafelków) i
siatka kafelków. Media / Audio / Elementy to ``VideoAssetView`` – widok biblioteki assetów na wspólnej podstawie
``AssetView`` (``ui/asset_browser.py``), z kategoriami projektu (media projektu, sekwencje do zagnieżdżenia),
kształtami i odznaką ✓ „użyte w projekcie”. Tytuły / Przejścia / Efekty / Układy – ``TilePanel`` z ``fx_browser.py``.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QObject, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidgetItem, QMenu,
                               QMessageBox,
                               QPushButton, QStackedWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from studio_hd.core import folder_templates as FT
from studio_hd.core.assets_db import IMAGE_EXT, KINDS, Asset, coll_leaf, coll_parent, collection_folder
from studio_hd.i18n import tr
from studio_hd.ui.asset_browser import (AssetGrid, AssetView, _cache_get, _cache_put, accept_file_drag, local_files,
                                        reveal_folder, reveal_in_explorer)
from studio_hd.ui import theme as _theme
from studio_hd.ui.icons import icon, pixmap
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.fx_browser import Tile, TilePanel
from studio_hd.video.media import AUDIO_EXT, VIDEO_EXT, format_duration
from studio_hd.video.timeline import ticks_to_s

COLLAPSE_W = 520                       # węższy panel – kategorie zwijają się same (np. ekran 1366×768)

# (klucz, etykieta, ikona) – kolejność jak w Filmorze
TABS = [("media", "Media", "film"), ("audio", "Audio", "music"), ("titles", "Tytuły", "text"),
        ("transitions", "Przejścia", "magic"), ("effects", "Efekty", "sparkles"), ("elements", "Elementy", "shape"),
        ("social", "Social", "heart"), ("layouts", "Układy", "phone"), ("markers", "Znaczniki", "flag"),
        ("voice", "Głos", "mic")]                                            # etap 28: nagrywanie głosu

TAB_KINDS = {"media": ("video", "image", "background"), "audio": ("music", "sfx", "audio"),
             "elements": ("element", "icon", "cutout", "textstyle")}
USED_ROLE = Qt.ItemDataRole.UserRole + 1          # ✓ – medium użyte na osi którejś sekwencji projektu
TILE = QSize(128, 72)
TILE_LARGE = QSize(176, 99)


def _grid(icon_size: QSize) -> QSize:
    return QSize(icon_size.width() + 22, icon_size.height() + 40)


# ---------------------------------------------------------------- strona z kategoriami

_th = _theme.current


class LibraryPage(QWidget):
    """Kategorie po lewej + pasek (Importuj, Szukaj, rozmiar kafelków) + treść. Treść ma ``apply_filter(kat,
    tekst)``, ``categories()`` → [(klucz, etykieta, liczba, rodzic)], opcjonalnie ``set_large(on)`` i
    ``bar_widgets()``."""

    filter_changed = Signal()

    def __init__(self, key: str, content: QWidget, import_menu: QMenu | None = None, parent=None):
        super().__init__(parent)
        self.key, self.content = key, content
        self._user_cats: bool | None = None          # ręczne zwinięcie / rozwinięcie kategorii
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.tree = QTreeWidget()
        self.tree.setObjectName("LibraryCategories")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.tree.setMinimumWidth(150)
        self.tree.setMaximumWidth(220)
        self.tree.setRootIsDecorated(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        lay.addWidget(self.tree)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 6, 6, 0)
        rl.setSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.cat_btn = QToolButton()
        self.cat_btn.setIcon(icon("layout"))
        self.cat_btn.setCheckable(True)
        self.cat_btn.setChecked(True)
        set_tip(self.cat_btn, "Pokaż / ukryj kategorie")
        self.cat_btn.clicked.connect(lambda on: self.set_categories_visible(on, user=True))
        bar.addWidget(self.cat_btn)
        self.import_btn = None
        if import_menu is not None:
            self.import_btn = QToolButton()
            self.import_btn.setIcon(icon("plus"))
            self.import_btn.setText(tr("Importuj"))
            self.import_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.import_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            self.import_btn.setMenu(import_menu)
            set_tip(self.import_btn, "Importuj pliki do biblioteki")
            bar.addWidget(self.import_btn)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Szukaj…"))
        act = self.search.addAction(icon("search", "dim"), QLineEdit.ActionPosition.LeadingPosition)
        set_tip(act, "Szukaj w bibliotece")
        act.triggered.connect(lambda: self.search.setFocus())
        self.search.setClearButtonEnabled(True)
        clear = self.search.findChild(QAction, "_q_qlineeditclearaction")
        if clear is not None:
            set_tip(clear, "Wyczyść wyszukiwanie")
        bar.addWidget(self.search, 1)
        for w in getattr(content, "bar_widgets", lambda: [])():
            bar.addWidget(w)
        self.size_btn = QToolButton()
        self.size_btn.setIcon(icon("grid"))
        self.size_btn.setCheckable(True)
        set_tip(self.size_btn, "Duże kafelki")
        self.size_btn.toggled.connect(lambda on: getattr(content, "set_large", lambda _o: None)(on))
        bar.addWidget(self.size_btn)
        rl.addLayout(bar)
        rl.addWidget(content, 1)
        lay.addWidget(right, 1)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._emit)
        self.search.textChanged.connect(lambda _t: self._timer.start())
        self.tree.currentItemChanged.connect(lambda *_a: self._emit())
        self.set_categories(content.categories())
        # pliki z Eksploratora można upuścić w dowolnym miejscu strony (kategorie, pasek), nie tylko na siatkę
        self.setAcceptDrops(callable(getattr(content, "import_paths", None)))

    # -------------------------------------------------------- upuszczanie plików
    def dragEnterEvent(self, e) -> None:
        if local_files(e.mimeData()):
            accept_file_drag(e)
        else:
            e.ignore()

    def dragMoveEvent(self, e) -> None:
        self.dragEnterEvent(e)

    def dropEvent(self, e) -> None:
        paths = local_files(e.mimeData())
        if not paths:
            e.ignore()
            return
        accept_file_drag(e)
        QTimer.singleShot(0, lambda: self.content.import_paths(paths))

    # -------------------------------------------------------- kategorie
    def set_categories(self, cats) -> None:
        """Przebudowa drzewa z zachowaniem bieżącej kategorii i rozwinięcia (bez sygnałów). Przy pierwszym
        wypełnieniu rozwinięte są kategorie główne (podkolekcje – zwinięte)."""
        cur = self.current_category()
        expanded = set()
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            if it.isExpanded():
                expanded.add(it.data(0, Qt.ItemDataRole.UserRole))
            stack += [it.child(i) for i in range(it.childCount())]
        first = self.tree.topLevelItemCount() == 0
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            items: dict[str, QTreeWidgetItem] = {}
            for key, label, n, parent in cats:
                it = QTreeWidgetItem([f"{label} ({n})" if n is not None else label])
                it.setData(0, Qt.ItemDataRole.UserRole, key)
                it.setToolTip(0, label)
                ic = getattr(self.content, "category_icon", lambda _k: None)(key)
                if ic is not None:                   # etap 22: kolekcja folderu synchronizowanego
                    it.setIcon(0, ic)
                    it.setToolTip(0, getattr(self.content, "category_tip", lambda _k: label)(key))
                if parent and parent in items:
                    items[parent].addChild(it)
                else:
                    self.tree.addTopLevelItem(it)
                items[key] = it
            for key, it in items.items():
                if it.childCount() and (first and it.parent() is None or key in expanded):
                    it.setExpanded(True)
            target = items.get(cur) if cur is not None else None
            if target is None and getattr(self.content, "category", None) in items:
                target = items[self.content.category]
            self.tree.setCurrentItem(target or self.tree.topLevelItem(0))
        finally:
            self.tree.blockSignals(False)

    def _tree_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        fn = getattr(self.content, "category_menu", None)
        m = fn(it.data(0, Qt.ItemDataRole.UserRole)) if it is not None and fn is not None else None
        if m is not None and not m.isEmpty():
            m.exec(self.tree.viewport().mapToGlobal(pos))

    def current_category(self) -> str | None:
        it = self.tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None

    def select_category(self, key: str) -> bool:
        for it in self._all_items():
            if it.data(0, Qt.ItemDataRole.UserRole) == key:
                self.tree.setCurrentItem(it)
                return True
        return False

    def category_label(self, key: str) -> str | None:
        return next((it.text(0) for it in self._all_items() if it.data(0, Qt.ItemDataRole.UserRole) == key), None)

    def _all_items(self):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop(0)
            yield it
            stack[0:0] = [it.child(i) for i in range(it.childCount())]

    def _emit(self) -> None:
        self.content.apply_filter(self.current_category(), self.search.text())
        self.filter_changed.emit()

    # -------------------------------------------------------- zwijanie
    def categories_visible(self) -> bool:
        return not self.tree.isHidden()

    def set_categories_visible(self, on: bool, user: bool = False) -> None:
        if user:
            self._user_cats = bool(on)
        self.tree.setVisible(bool(on))
        self.cat_btn.setChecked(bool(on))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self._user_cats is None:
            self.set_categories_visible(self.width() >= COLLAPSE_W)


# ---------------------------------------------------------------- odsłuch dźwięku

class AudioPreview(QObject):
    """Krótki odsłuch pliku dźwiękowego z kafelka (pierwsze ``SECONDS`` s, PyAV → QAudioSink z QBuffer)."""

    state_changed = Signal(object)        # id odtwarzanego assetu albo None
    _ready = Signal(int, object)

    SECONDS = 30
    RATE = 48000

    def __init__(self, enabled: bool = True, parent=None):
        super().__init__(parent)
        self.enabled = enabled
        self.current: int | None = None
        self._token = 0
        self._sink = None
        self._buf = None
        self._ready.connect(self._start)

    def toggle(self, aid: int, path: str) -> None:
        if self.current == aid:
            self.stop()
        else:
            self.play(aid, path)

    def play(self, aid: int, path: str) -> None:
        self.stop()
        self.current = aid
        self._token += 1
        tok = self._token
        self.state_changed.emit(aid)
        if not self.enabled:
            return

        def run():
            try:
                from studio_hd.video.decoder import AudioReader
                r = AudioReader(path, 0, self.RATE)
                try:
                    a = r.read(0, self.RATE * self.SECONDS)
                finally:
                    r.close()
                n = len(a)
                while n > 0 and not np.any(a[n - 1]):       # cisza za końcem pliku
                    n -= 1
                pcm = (np.clip(a[:max(n, 1)], -1, 1) * 32767).astype("<i2").tobytes()
            except Exception:  # noqa: BLE001 – uszkodzony plik: brak odsłuchu
                pcm = b""
            self._ready.emit(tok, pcm)
        threading.Thread(target=run, name="studiohd-audio-preview", daemon=True).start()

    def _start(self, tok: int, pcm) -> None:
        if tok != self._token or self.current is None:
            return
        if not pcm:
            self.stop()
            return
        from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices
        dev = QMediaDevices.defaultAudioOutput()
        fmt = QAudioFormat()
        fmt.setSampleRate(self.RATE)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if dev.isNull() or not dev.isFormatSupported(fmt):
            self.stop()
            return
        self._buf = QBuffer(self)
        self._buf.setData(QByteArray(pcm))
        self._buf.open(QBuffer.OpenModeFlag.ReadOnly)
        self._sink = QAudioSink(dev, fmt, self)
        self._sink.stateChanged.connect(lambda st: self.stop() if st == QAudio.State.IdleState else None)
        self._sink.start(self._buf)

    def stop(self) -> None:
        self._token += 1
        sink, buf = self._sink, self._buf
        self._sink = self._buf = None
        if sink is not None:
            sink.stateChanged.disconnect()
            sink.stop()
            sink.deleteLater()
        if buf is not None:
            buf.close()
            buf.deleteLater()
        if self.current is not None:
            self.current = None
            self.state_changed.emit(None)


# ---------------------------------------------------------------- kafelki assetów

def _canvas(w: int, h: int, color: str | None = None) -> QPixmap:
    """Tło kafelka – domyślnie kolor kafelków bieżącego motywu (etap 17)."""
    pm = QPixmap(w, h)
    pm.fill(QColor(color or _th().tile))
    return pm


def _badge_text(p: QPainter, pm_w: int, pm_h: int, txt: str) -> None:
    f = QFont("Segoe UI")
    f.setPixelSize(19)
    f.setBold(True)
    p.setFont(f)
    tw = p.fontMetrics().horizontalAdvance(txt) + 14
    r = QRect(pm_w - tw - 8, pm_h - 32, tw, 26)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 175))
    p.drawRoundedRect(r, 6, 6)
    p.setPen(QColor("#ffffff"))
    p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)


def _with_used(ic: QIcon, w: int, h: int) -> QIcon:
    """Znaczek ✓ w lewym górnym rogu (jak w Filmorze) – medium jest na osi czasu."""
    pm = ic.pixmap(QSize(w, h))
    pm = pm.copy()
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    sc = pm.width() / 256
    r = QRect(int(8 * sc), int(8 * sc), int(34 * sc), int(34 * sc))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#19c37d"))
    p.drawEllipse(r)
    p.drawPixmap(r.adjusted(int(6 * sc), int(6 * sc), -int(6 * sc), -int(6 * sc)), pixmap("check", "#ffffff", 32))
    p.end()
    return QIcon(pm)


def _with_play(ic: QIcon, w: int, h: int, playing: bool) -> QIcon:
    """Okrągły przycisk ▶ / ■ na środku kafelka dźwięku (kliknięcie = odsłuch)."""
    pm = ic.pixmap(QSize(w, h)).copy()
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    d = int(pm.height() * 0.42)
    r = QRect((pm.width() - d) // 2, (pm.height() - d) // 2 - int(pm.height() * 0.06), d, d)
    p.setPen(QPen(QColor(255, 255, 255, 200), 2))
    p.setBrush(QColor(124, 92, 255, 220) if playing else QColor(0, 0, 0, 150))
    p.drawEllipse(r)
    m = int(d * 0.26)
    p.drawPixmap(r.adjusted(m, m, -m, -m), pixmap("pause" if playing else "play", "#ffffff", 48))
    p.end()
    return QIcon(pm)


class _VideoGrid(AssetGrid):
    """Siatka kafelków Wideo: kliknięcie w środek kafelka dźwięku – odsłuch."""

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        if e.button() != Qt.MouseButton.LeftButton or e.modifiers() != Qt.KeyboardModifier.NoModifier:
            return
        li = self.itemAt(e.position().toPoint())
        if li is not None and self.play_zone(li).contains(e.position().toPoint()):
            self.browser.toggle_preview(li.data(Qt.ItemDataRole.UserRole))

    def play_zone(self, li: QListWidgetItem) -> QRect:
        aid = li.data(Qt.ItemDataRole.UserRole)
        if not isinstance(aid, int) or not self.browser.is_audio(aid):
            return QRect()
        cell = self.visualItemRect(li)
        sz = self.iconSize()
        d = int(sz.height() * 0.5)
        cx, cy = cell.center().x(), cell.top() + 4 + sz.height() // 2
        return QRect(cx - d // 2, cy - d // 2, d, d)


class VideoAssetView(AssetView):
    """Zakładka Media / Audio / Elementy: kategorie projektu i biblioteki, kafelki 16:9 z nazwą pod spodem."""

    CANVAS = (256, 144)

    def __init__(self, ws, tab: str, preview: AudioPreview, parent=None):
        super().__init__(ws.lib, parent)
        self.ws, self.tab = ws, tab
        self.video_mode = True
        self.kinds = TAB_KINDS[tab]
        self.preview = preview
        self._used: set[str] = set()
        self.page: LibraryPage | None = None
        self.text = ""
        self.large = False
        self.category = "project" if tab in ("media", "audio") else self._default_elements()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lst = _VideoGrid(self, TILE, _grid(TILE))
        lst.setSpacing(2)
        lay.addWidget(lst)
        self._init_list(lst)
        preview.state_changed.connect(lambda _a: self.refresh() if self.tab == "audio" else None)
        self.refresh()

    def _default_elements(self) -> str:
        if self.lib is not None and self.lib.search(kinds=self.kinds, limit=1):
            return "lib"
        return "shapes"

    # -------------------------------------------------------- dane
    @property
    def project(self):
        return self.ws.project

    def is_audio(self, aid: int) -> bool:
        a = self.lib.get(aid) if self.lib is not None else None
        return a is not None and a.kind in TAB_KINDS["audio"]

    def _search(self, **kw) -> list[Asset]:
        if self.lib is None:
            return []
        return [a for a in self.lib.search(self.text, **kw) if a.kind not in ("palette", "font")]

    def project_assets(self) -> list[Asset]:
        """Assety biblioteki, których plik jest w mediach projektu (rodzaje tej zakładki)."""
        if self.project is None or self.lib is None:
            return []
        sigs = {r.signature for r in self.project.media}
        kinds = ("video",) if self.tab == "media" else TAB_KINDS["audio"]
        return [a for a in self._search(kinds=kinds) if a.signature in sigs]

    def project_refs(self) -> list:
        """Media projektu bez assetu w bibliotece (np. projekt z innego komputera)."""
        if self.project is None:
            return []
        known = {a.signature for a in (self.lib.search(kinds=("video",) + TAB_KINDS["audio"]) if self.lib else [])}
        out = []
        for r in self.project.media:
            if r.signature in known or not self._match(r.display_name):
                continue
            if (self.tab == "media") == bool(r.info.has_video):
                out.append(r)
        return out

    def _match(self, name: str) -> bool:
        low = (name or "").lower()
        return all(w in low for w in self.text.lower().split() if not w.startswith("#"))

    def categories(self) -> list[tuple[str, str, int | None, str | None]]:
        cats: list = []
        if self.tab in ("media", "audio"):
            n = len(self.project_assets()) + len(self.project_refs())
            cats.append(("project", tr("Projekt"), n, None))
            if self.tab == "media":
                seqs = self.project.sequences if self.project else []
                cats.append(("sequences", tr("Sekwencje projektu"), len(seqs), "project"))
        if self.tab == "elements":
            from studio_hd.canvas.items.shape import SHAPE_KINDS
            cats.append(("shapes", tr("Kształty"), len(SHAPE_KINDS), None))
        counts = self.lib.kind_counts() if self.lib is not None else {}
        cats.append(("lib", tr("Biblioteka"), sum(counts.get(k, 0) for k in self.kinds), None))
        for k in self.kinds:
            cats.append((f"k:{k}", tr(KINDS[k]), counts.get(k, 0), "lib"))
        colls = self.lib.collection_counts(self.kinds) if self.lib is not None else {}
        if colls:                                    # liczby kolekcji obejmują podkolekcje – suma tylko najwyższych
            cats.append(("colls", tr("Kolekcje"), sum(n for c, n in colls.items() if not coll_parent(c)), None))
            for name, n in colls.items():            # podkolekcja w drzewie pod kolekcją nadrzędną
                parent = coll_parent(name)
                cats.append((f"c:{name}", coll_leaf(name), n, f"c:{parent}" if parent else "colls"))
        fav = len(self.lib.search(kinds=self.kinds, favorites=True)) if self.lib is not None else 0
        cats.append(("fav", tr("Ulubione"), fav, None))
        return cats

    def used_signatures(self) -> set[str]:
        return self.ws.used_signatures()

    # -------------------------------------------------------- foldery synchronizowane (etap 22)
    def _synced(self, key) -> str | None:
        if self.lib is None or not isinstance(key, str) or not key.startswith("c:"):
            return None
        return collection_folder(self.lib.synced_collections(), key[2:])

    def category_icon(self, key) -> QIcon | None:
        return icon("sync") if self._synced(key) else None

    def category_tip(self, key) -> str:
        return tr("Folder synchronizowany") + f": {self._synced(key) or ''}"

    def category_menu(self, key) -> QMenu | None:
        """Menu kategorii w drzewie: kolekcja folderu synchronizowanego – „Synchronizuj teraz”, folder."""
        path = self._synced(key)
        if not path:
            return None
        m = QMenu(self)
        m.setToolTipsVisible(True)
        a = m.addAction(icon("sync"), tr("Synchronizuj teraz"), lambda: self.sync_collection(key[2:]))
        set_tip(a, "Synchronizuj teraz")
        a = m.addAction(icon("folder_open"), tr("Otwórz w Eksploratorze"), lambda: reveal_folder(path))
        set_tip(a, "Otwórz w Eksploratorze")
        return m

    # -------------------------------------------------------- filtr i lista
    def apply_filter(self, category: str | None, text: str) -> None:
        self.category = category or "lib"
        self.text = (text or "").strip()
        self.refresh()

    def set_large(self, on: bool) -> None:
        self.large = bool(on)
        sz = TILE_LARGE if on else TILE
        self.list.setIconSize(sz)
        self.list.setGridSize(_grid(sz))

    def refresh(self) -> None:
        if self.list is None:
            return
        if self.page is not None:
            self.page.set_categories(self.categories())
        self._used = self.used_signatures()      # raz na odświeżenie (przechodzi wszystkie sekwencje projektu)
        cat = self.category
        items: list[QListWidgetItem] = []
        if cat == "project":
            items.append(self._import_item())
            items += [self._asset_item(a) for a in self.project_assets()]
            items += [self._ref_item(r) for r in self.project_refs()]
        elif cat == "sequences":
            items += [self._seq_item(s) for s in (self.project.sequences if self.project else [])
                      if self._match(s.name)]
        elif cat == "shapes":
            from studio_hd.canvas.items.shape import SHAPE_KINDS
            items += [self._shape_item(k, lb) for k, lb in SHAPE_KINDS.items() if self._match(tr(lb))]
        else:
            if cat.startswith("k:"):
                assets = self._search(kind=cat[2:])
            elif cat.startswith("c:"):
                assets = self._search(kinds=self.kinds, collection=cat[2:])
            elif cat == "colls":
                assets = [a for a in self._search(kinds=self.kinds) if a.collection]
            elif cat == "fav":
                assets = self._search(kinds=self.kinds, favorites=True)
            else:
                assets = self._search(kinds=self.kinds)
            items += [self._asset_item(a) for a in assets]
        self._fill(items)

    def keys(self) -> list:
        """Dane wszystkich kafelków (id assetów i klucze specjalne) – do testów i podpowiedzi."""
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def item_for(self, key) -> QListWidgetItem | None:
        return next((self.list.item(i) for i in range(self.list.count())
                     if self.list.item(i).data(Qt.ItemDataRole.UserRole) == key), None)

    # -------------------------------------------------------- kafelki
    def _special_icon(self, name: str, line1: str, line2: str = "", badge: str = "") -> QIcon:
        cw, ch = self.CANVAS
        pm = _canvas(cw, ch, _th().tile2)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawPixmap(QRect((cw - 52) // 2, 22, 52, 52), pixmap(name, "#b9b9c8" if _th().dark else _th().icon_dim, 52))
        f = QFont("Segoe UI")
        f.setPixelSize(19)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(_th().text))
        p.drawText(QRect(8, 82, cw - 16, 26), Qt.AlignmentFlag.AlignCenter, line1)
        if line2:
            f.setBold(False)
            f.setPixelSize(16)
            p.setFont(f)
            p.setPen(QColor(_th().text_dim))
            p.drawText(QRect(8, 108, cw - 16, 22), Qt.AlignmentFlag.AlignCenter, line2)
        if badge:
            _badge_text(p, cw, ch, badge)
        p.end()
        return QIcon(pm)

    def _import_item(self) -> QListWidgetItem:
        label = tr("Importuj media") if self.tab == "media" else tr("Importuj dźwięk")
        li = QListWidgetItem(self._special_icon("plus", "", tr("lub upuść pliki tutaj")), label)
        li.setData(Qt.ItemDataRole.UserRole, "import")
        li.setFlags(li.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
        li.setToolTip(tr("Dwuklik – wybierz pliki do projektu (trafiają też do biblioteki). Pliki możesz też "
                         "przeciągnąć z Eksploratora na tę siatkę."))
        return li

    def _is_used(self, a: Asset) -> bool:
        return bool(a.is_media and a.signature and a.signature in self._used)

    def _decorate(self, a: Asset, base: QIcon, base_key) -> QIcon:
        """▶ / ■ na kafelku dźwięku i ✓ na użytym – gotowe kafelki w pamięci podręcznej (dawniej rysowane od nowa
        przy każdym odświeżeniu, także po każdym starcie i zatrzymaniu odsłuchu)."""
        audio = a.kind in TAB_KINDS["audio"] and not a.missing
        used = self._is_used(a)
        if not audio and not used:
            return base
        playing = audio and self.preview.current == a.id
        key = (base_key, "deco", audio, playing, used)
        ic = _cache_get(key)
        if ic is None:
            cw, ch = self.CANVAS
            ic = base
            if audio:
                ic = _with_play(ic, cw, ch, playing)
            if used:
                ic = _with_used(ic, cw, ch)
            ic = _cache_put(key, ic)
        return ic

    def _asset_item(self, a: Asset) -> QListWidgetItem:
        base = self._icon_for(a)
        base_key = ("placeholder", self.CANVAS) if a.id in self._lazy_next else self._icon_key(a)
        ic = self._decorate(a, base, base_key)
        used = self._is_used(a)
        li = QListWidgetItem(ic, ("★ " if a.favorite else "") + a.name[:32])
        li.setData(Qt.ItemDataRole.UserRole, a.id)
        li.setData(USED_ROLE, used)
        tip = self.asset_tip(a)
        if used:
            tip = "✓ " + tr("Użyte w projekcie") + "\n" + tip
        if a.kind in TAB_KINDS["audio"]:
            tip += "\n" + tr("Kliknij środek kafelka, aby odsłuchać")
        li.setToolTip(tip)
        return li

    def _ref_item(self, r) -> QListWidgetItem:
        used = r.signature in self._used
        info = r.info
        ic = self._special_icon("film" if info.has_video else "music", r.display_name[:22],
                                "" if not r.missing else tr("Brak pliku"), format_duration(info.duration))
        if used:
            ic = _with_used(ic, *self.CANVAS)
        li = QListWidgetItem(ic, r.display_name[:32])
        li.setData(Qt.ItemDataRole.UserRole, f"ref:{r.uid}")
        li.setData(USED_ROLE, used)
        li.setToolTip(f"{r.display_name}\n{r.path}\n" + tr("Plik projektu (nie ma go w bibliotece)"))
        return li

    def _seq_item(self, s) -> QListWidgetItem:
        from studio_hd.video import nesting
        from studio_hd.video.formats import fps_label
        cur = self.ws.seq
        ok = cur is not None and s is not cur and s.duration > 0 and nesting.can_nest(cur, s, self.project.media)
        ic = self._special_icon("film", s.name[:22], f"{s.width}×{s.height} · {fps_label(s.fps)}",
                                format_duration(ticks_to_s(s.duration)))
        li = QListWidgetItem(ic, s.name[:32])
        li.setData(Qt.ItemDataRole.UserRole, f"seq:{s.uid}")
        if not ok:
            li.setFlags(li.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
            why = tr("bieżąca sekwencja") if s is cur else tr("pusta") if s.duration <= 0 else \
                tr("zawiera bieżącą sekwencję")
            li.setForeground(QColor("#6b6b78" if _th().dark else _th().menu_disabled))
            li.setToolTip(f"{s.name}\n" + tr("Nie można wstawić") + f" ({why})")
        else:
            li.setToolTip(f"{s.name}\n" + tr("Przeciągnij na oś czasu albo kliknij dwukrotnie, aby wstawić jako "
                                             "sekwencję zagnieżdżoną."))
        return li

    def _shape_item(self, kind: str, label: str) -> QListWidgetItem:
        cw, ch = self.CANVAS
        pm = _canvas(cw, ch, _th().tile2)
        try:
            from studio_hd.canvas.items.shape import shape_path
            w, h = (100, 34) if kind in ("arrow", "double_arrow", "line") else (100, 100)
            path = shape_path(kind, w, h, {})
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            s = min((cw - 70) / w, (ch - 40) / h)
            p.translate((cw - w * s) / 2, (ch - h * s) / 2)
            p.scale(s, s)
            p.setPen(QPen(QColor("#ffffff"), 3 / s))
            p.setBrush(QColor("#7c5cff"))
            p.drawPath(path)
            p.end()
        except Exception:  # noqa: BLE001 – miniatura to tylko podpowiedź
            pm = _canvas(cw, ch, _th().tile2)
        li = QListWidgetItem(QIcon(pm), tr(label))
        li.setData(Qt.ItemDataRole.UserRole, f"shape:{kind}")
        li.setToolTip(tr(label) + "\n" + tr("Przeciągnij na oś czasu albo kliknij dwukrotnie – kształt jako klip "
                                            "nakładki."))
        return li

    # -------------------------------------------------------- akcje
    def toggle_preview(self, aid: int) -> None:
        a = self.lib.get(aid) if self.lib is not None else None
        if a is None or a.missing or a.kind not in TAB_KINDS["audio"]:
            return
        self.preview.toggle(aid, a.path)

    def _activate(self, li: QListWidgetItem) -> None:
        self.activate(li.data(Qt.ItemDataRole.UserRole))

    def activate(self, key) -> list:
        """Dwuklik kafelka: wstawienie w miejscu głowicy (import – okno wyboru plików)."""
        ws = self.ws
        if key == "import":
            self.import_files_dialog()
            return []
        if isinstance(key, str):
            kind, _s, val = key.partition(":")
            if kind == "seq":
                return ws.insert_sequence(val)
            if kind == "ref":
                ref = self.project.media.get(val) if self.project else None
                return ws.insert_ref(ref) if ref is not None and not ref.missing else []
            if kind == "shape":
                return ws.insert_shape(val, show=False)
            return []
        a = self.lib.get(key) if self.lib is not None else None
        if a is None:
            return []
        if a.is_media and a.missing:
            self.relink_dialog(a.id)
            return []
        return ws.insert_asset(a.id, show=False)

    def import_paths(self, paths: list[str], tags=(), collection: str = "", report: bool = True) -> list[int]:
        """Import z panelu Wideo: do biblioteki i (wideo / audio) od razu do mediów projektu – kategoria „Projekt”.
        Projekt odcinka (szablon folderów): nagrania spoza odcinka można skopiować / przenieść do „Nagrania”."""
        if report:                                  # jawny import (okno, upuszczenie) – nie synchronizacja folderu
            paths = self.to_episode(list(paths))
            if paths is None:
                return []
        ids = super().import_paths(paths, tags, collection, report)
        added = 0
        for aid in ids:
            added += self.ws.add_to_project(aid) is not None
        if added:
            self.ws.library.schedule_refresh()
        return ids

    # ------------------------------------------------------------ nagrania do folderu odcinka
    def _outside_episode(self, paths: list[str]) -> list[str]:
        """Pliki wideo / audio spoza folderu odcinka, których projekt jeszcze nie używa (przeniesienie zerwałoby link)."""
        ws = self.ws
        proj = ws.project
        if proj is None or not proj.path or not ws.episode_dir("recordings", False):
            return []
        root = Path(proj.path).parent
        used = {str(Path(r.path)).lower() for r in proj.media if getattr(r, "path", "")}
        return [p for p in paths if Path(p).is_file() and Path(p).suffix.lower() in FT.MEDIA_EXT
                and not FT.is_inside(p, root) and str(Path(p)).lower() not in used]

    def ask_import_mode(self, files: list[str], dest: str) -> str | None:
        """Okno wyboru (testy podmieniają). None – anulowano import."""
        from studio_hd.ui.episode_box import ImportToEpisodeDialog
        dlg = ImportToEpisodeDialog(files, dest, self)
        if not dlg.exec():
            return None
        mode = dlg.mode()
        if dlg.remember.isChecked():
            self.ws.settings.setValue("video/import_to_episode", mode)
        return mode

    def to_episode(self, paths: list[str]) -> list[str] | None:
        """Ścieżki do importu po ewentualnym skopiowaniu / przeniesieniu do „Nagrania” odcinka; None – anulowano."""
        files = self._outside_episode(paths)
        if not files:
            return paths
        dest = self.ws.episode_dir("recordings")
        mode = str(self.ws.settings.value("video/import_to_episode", "ask") or "ask")
        if mode not in FT.IMPORT_MODES:
            mode = "ask"
        if mode == "ask":
            mode = self.ask_import_mode(files, dest)
            if mode is None:
                return None
        if mode not in ("copy", "move"):
            return paths
        from studio_hd.ui.progress import Progress
        title = tr("Kopiowanie nagrań") if mode == "copy" else tr("Przenoszenie nagrań")
        done: list[str] = []
        with Progress(self, title, 1000, show_now=False, delay_ms=200) as pr:
            def cb(n, total, name):
                return pr.set_value(n * 1000 // max(1, total),
                                    f"{name}\n{n / 2 ** 20:,.0f} / {total / 2 ** 20:,.0f} MB".replace(",", " "))
            try:
                done = FT.relocate(files, dest, mode, cb)
            except FT.Cancelled as e:
                done = list(e.args[0]) if e.args else []
                self.ws.status.emit(tr("Przerwano – zaimportowano pozostałe pliki z dotychczasowego miejsca."))
            except OSError as e:
                QMessageBox.warning(self, title, tr("Nie udało się skopiować pliku") + f":\n{e}")
        mapping = dict(zip(files, done))
        if mapping:
            self.ws.status.emit(tr("Nagrania w folderze odcinka: {n}").format(n=len(mapping)))
        return [mapping.get(p, p) for p in paths]

    def import_files_dialog(self) -> None:
        if self.tab == "audio":
            exts = " ".join("*" + e for e in sorted(AUDIO_EXT))
            filt = f"{tr('Audio')} ({exts})"
        elif self.tab == "media":
            vid = " ".join("*" + e for e in sorted(VIDEO_EXT))
            img = " ".join("*" + e for e in sorted(IMAGE_EXT))
            filt = f"{tr('Wideo i obrazy')} ({vid} {img});;{tr('Wideo')} ({vid});;{tr('Obrazy')} ({img})"
        else:
            img = " ".join("*" + e for e in sorted(IMAGE_EXT))
            filt = f"{tr('Obrazy')} ({img})"
        start = (self.ws.episode_dir("recordings") or "") if self.tab in ("media", "audio") else ""
        files, _ = QFileDialog.getOpenFileNames(self, tr("Importuj do projektu"), start, filt)
        if files:
            self.import_paths(files)

    def _menu(self, pos) -> None:
        m = self.build_menu(self._selected_keys())
        if m is not None and not m.isEmpty():
            m.exec(self.list.mapToGlobal(pos))

    def _selected_keys(self) -> list:
        return [li.data(Qt.ItemDataRole.UserRole) for li in self.list.selectedItems()]

    def build_menu(self, keys: list) -> QMenu | None:
        """Menu kontekstowe kafelków (bez ``exec`` – testy czytają pozycje)."""
        if not keys:
            return None
        k0 = keys[0]
        if isinstance(k0, str):
            m = QMenu(self)
            kind, _s, val = k0.partition(":")
            if k0 == "import":
                m.addAction(icon("plus"), tr("Importuj pliki…"), self.import_files_dialog)
                return m
            m.addAction(icon("plus"), tr("Wstaw na oś czasu"), lambda: [self.activate(k) for k in keys])
            if kind == "seq":
                m.addAction(icon("open"), tr("Otwórz sekwencję"), lambda: self._open_seq(val))
            elif kind == "ref":
                ref = self.project.media.get(val) if self.project else None
                if ref is not None and not ref.missing:
                    m.addAction(icon("folder_open"), tr("Pokaż w folderze"), lambda: reveal_in_explorer(ref.path))
                if ref is not None:
                    a = m.addAction(icon("trash"), tr("Usuń z projektu"), lambda: self.ws.remove_from_project(val))
                    a.setEnabled(ref.signature not in self.used_signatures())
            return m
        ids = [k for k in keys if isinstance(k, int)]
        m = self._build_menu(ids)
        if m is None:
            return None
        a = self.lib.get(ids[0])
        if a is not None and a.is_media:
            first = m.actions()[0] if m.actions() else None
            ins = QAction(icon("plus"), tr("Wstaw na oś czasu"), m)
            ins.triggered.connect(lambda: [self.activate(i) for i in ids])
            m.insertAction(first, ins)
            if a.kind in TAB_KINDS["audio"] and not a.missing:
                pv = QAction(icon("pause" if self.preview.current == a.id else "play"),
                             tr("Zatrzymaj odsłuch") if self.preview.current == a.id else tr("Odsłuchaj"), m)
                pv.triggered.connect(lambda: self.toggle_preview(a.id))
                m.insertAction(first, pv)
            if a.kind == "video" and not a.missing and self.project is not None:
                px = QAction(icon("film"), tr("Utwórz plik podglądowy"), m)
                px.triggered.connect(lambda: self.ws.make_proxy_for_asset(a.id))
                m.insertAction(first, px)
            ref = self.project.media.by_signature(a.signature) if self.project is not None and a.signature else None
            if ref is not None:
                rm = QAction(icon("trash"), tr("Usuń z projektu"), m)
                rm.triggered.connect(lambda: self.ws.remove_from_project(ref.uid))
                rm.setEnabled(a.signature not in self.used_signatures())
                m.insertAction(first, rm)
            if first is not None:
                m.insertSeparator(first)
        return m

    def _open_seq(self, uid: str) -> None:
        if self.project is None:
            return
        self.ws.set_current(uid)                     # zamknięta sekwencja – otwiera zakładkę (etap 25)


# ---------------------------------------------------------------- Układy (szablony pionowe)

def layout_thumbnail(template: str, w: int = 96, h: int = 54) -> "QImage":
    """Schemat szablonu 9:16 na kafelku 16:9: kadr pionowy na środku z kamerką / napisami."""
    from PySide6.QtGui import QImage
    img = QImage(w * 2, h * 2, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#1d1d24"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    H = h * 2 - 12
    W = int(H * 9 / 16)
    x0, y0 = (w * 2 - W) // 2, 6
    p.fillRect(x0, y0, W, H, QColor("#0e0e12"))
    game = QColor("#3d8bff")
    if template == "facecam":
        cam = int(H * 0.4)
        p.fillRect(x0, y0, W, cam, QColor("#ff8a3d"))
        p.fillRect(x0, y0 + cam, W, H - cam, game)
        p.drawPixmap(QRect(x0 + W // 2 - 10, y0 + cam // 2 - 10, 20, 20), pixmap("mic", "#ffffff", 20))
    else:
        band = int(H * 0.22)
        p.fillRect(x0, y0 + band, W, H - 2 * band, game)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        for yy in (y0 + band // 2, y0 + H - band // 2):
            p.drawRoundedRect(QRect(x0 + 6, yy - 4, W - 12, 8), 3, 3)
    p.setPen(QPen(QColor("#7c5cff"), 2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(x0, y0, W, H)
    p.end()
    return img


class LayoutsPanel(TilePanel):
    """Zakładka „Układy”: szablony pionowe 9:16 (odpowiednik Split Screen) – klik = „Szablon pionowy…”."""
    chosen = Signal(str)
    facecam_requested = Signal()

    CATEGORIES = [("vertical", "Pionowe 9:16")]

    def __init__(self, parent=None):
        from studio_hd.video.layouts import TEMPLATES
        super().__init__(tr("Kliknij szablon, aby z bieżącej sekwencji utworzyć wersję pionową 1080×1920 (Shorts, "
                            "TikTok). Kamerkę w nagraniu zaznaczysz przyciskiem w pasku."), parent)
        self.tiles: dict[str, Tile] = {}
        for k, label in TEMPLATES.items():
            t = Tile(layout_thumbnail(k), tr(label), None)
            set_tip(t, "Szablon pionowy")
            t.clicked.connect(lambda _c=False, k=k: self.chosen.emit(k))
            self.tiles[k] = t
            self.add_tile(t, "vertical", tr(label))
        self.cam_btn = QToolButton()
        self.cam_btn.setIcon(icon("mic"))
        set_tip(self.cam_btn, "Zaznacz kamerkę w nagraniu")
        self.cam_btn.clicked.connect(self.facecam_requested.emit)

    def bar_widgets(self) -> list[QWidget]:
        return [self.cam_btn]


# ---------------------------------------------------------------- panel

class VideoLibraryPanel(QWidget):
    """Rząd zakładek + strony. ``pages[klucz]`` – ``LibraryPage`` (albo panel Znaczników), ``views`` – widoki
    assetów (media / audio / elements)."""

    tab_changed = Signal(str)
    remove_bg_requested = Signal(int)
    status = Signal(str)

    def __init__(self, ws, titles, transitions, effects, markers, social=None, parent=None, voice=None):
        super().__init__(parent)
        self.ws = ws
        self.setObjectName("LibraryPanel")
        self.preview = AudioPreview(ws.audio, self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(4, 2, 4, 0)
        row.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.tab_buttons: dict[str, QToolButton] = {}
        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}
        self.views: dict[str, VideoAssetView] = {}
        self.layouts = LayoutsPanel()
        if social is None:
            from studio_hd.ui.video.cta_panel import CtaPanel
            social = CtaPanel()
        self.social = social
        contents = {"titles": titles, "transitions": transitions, "effects": effects, "layouts": self.layouts,
                    "social": social, "voice": voice if voice is not None else QWidget()}
        for key, label, ic in TABS:
            b = QToolButton()
            b.setObjectName("LibraryTab")
            b.setIcon(icon(ic))
            b.setIconSize(QSize(22, 22))
            b.setText(tr(label))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            set_tip(b, "Biblioteka – " + label)
            self.group.addButton(b)
            b.clicked.connect(lambda _c=False, k=key: self.set_tab(k))
            row.addWidget(b)
            self.tab_buttons[key] = b
            if key in TAB_KINDS:
                view = VideoAssetView(ws, key, self.preview)
                view.status.connect(self.status)
                view.remove_bg_requested.connect(self.remove_bg_requested)
                self.views[key] = view
                menu = self._import_menu(view) if key in ("media", "audio") else None
                page = LibraryPage(key, view, menu)
                view.page = page
                page.set_categories(view.categories())
            elif key == "markers":
                page = markers
            elif key == "voice":                     # etap 28: panel nagrywania – bez kategorii i wyszukiwania
                page = contents["voice"]
            else:
                page = LibraryPage(key, contents[key])
            self.pages[key] = page
            self.stack.addWidget(page)
        row.addStretch(1)
        lay.addLayout(row)
        line = QWidget()
        line.setFixedHeight(1)
        line.setObjectName("Line")
        lay.addWidget(line)
        lay.addWidget(self.stack, 1)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(400)
        self._refresh_timer.timeout.connect(self.refresh_project)
        self._tab = ""
        self.set_tab("media")

    @staticmethod
    def _import_menu(view: VideoAssetView) -> QMenu:
        m = QMenu(view)
        m.setToolTipsVisible(True)
        for ic, label, fn in (("plus", "Importuj pliki…", view.import_files_dialog),
                              ("folder_plus", "Importuj cały folder…", view.import_folder_dialog)):
            a = m.addAction(icon(ic), tr(label), fn)
            set_tip(a, label.rstrip("…"))
        return m

    def set_tab(self, key: str) -> None:
        if key not in self.pages:
            return
        if key != "audio" and self.preview.current is not None:
            self.preview.stop()
        self.tab_buttons[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])
        if key != self._tab:
            self._tab = key
            self.tab_changed.emit(key)

    def current_tab(self) -> str:
        return self._tab

    def schedule_refresh(self) -> None:
        """Zmiana projektu (klipy, sekwencje, media) – liczniki i ✓ „użyte” z opóźnieniem, nie przy każdym ruchu."""
        self._refresh_timer.start()

    def refresh_project(self) -> None:
        self._refresh_timer.stop()
        for v in self.views.values():
            v.refresh()

    def hideEvent(self, e) -> None:
        self.preview.stop()
        super().hideEvent(e)


# ---------------------------------------------------------------- Właściwości w miejscu biblioteki

class PropertiesPage(QWidget):
    """Strona „Właściwości – <klip>” w miejscu biblioteki (dwuklik na klipie): zakładki edytora klipu (etap 16),
    w stopce **Resetuj** (tylko bieżąca zakładka) i **OK**; OK / Esc wraca do biblioteki. Zmiany widać na żywo
    (historia cofania je zapisuje), więc nie ma „Anuluj”."""

    closed = Signal()

    def __init__(self, inspector: QWidget, parent=None):
        super().__init__(parent)
        self.setObjectName("Panel")
        self.inspector = inspector
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(10, 6, 6, 6)
        self.kind_icon = QLabel()
        self.kind_icon.setFixedSize(18, 18)
        head.addWidget(self.kind_icon)
        self.title = QLabel(tr("Właściwości"))
        self.title.setObjectName("SubHeading")
        head.addWidget(self.title, 1)
        self.close_btn = QToolButton()
        self.close_btn.setIcon(icon("close"))
        set_tip(self.close_btn, "Zamknij Właściwości")
        self.close_btn.clicked.connect(self.closed.emit)
        head.addWidget(self.close_btn)
        lay.addLayout(head)
        lay.addWidget(inspector, 1)
        line = QWidget()
        line.setFixedHeight(1)
        line.setObjectName("Line")
        lay.addWidget(line)
        foot = QHBoxLayout()
        foot.setContentsMargins(8, 6, 8, 8)
        self.reset = QPushButton(icon("refresh"), tr("Resetuj"))
        self.reset.setAutoDefault(False)
        set_tip(self.reset, "Resetuj zakładkę")
        self.reset.clicked.connect(lambda: inspector.reset_tab())
        foot.addWidget(self.reset)
        foot.addStretch(1)
        self.ok = QPushButton(tr("OK"))
        self.ok.setObjectName("Primary")
        self.ok.setMinimumWidth(96)
        self.ok.setAutoDefault(False)
        set_tip(self.ok, "Zamknij Właściwości")
        self.ok.clicked.connect(self.closed.emit)
        foot.addWidget(self.ok)
        lay.addLayout(foot)
        sc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc.activated.connect(self.closed.emit)
        if hasattr(inspector, "tab_changed"):
            inspector.tab_changed.connect(lambda _k: self._update_reset())

    def _update_reset(self) -> None:
        can = getattr(self.inspector, "can_reset", None)
        self.reset.setEnabled(bool(can()) if can is not None else False)

    def set_clip_name(self, name: str, kind_icon: str = "") -> None:
        self.title.setText(tr("Właściwości – {name}").format(name=name) if name else tr("Właściwości"))
        self.kind_icon.setPixmap(icon(kind_icon).pixmap(18, 18) if kind_icon else QPixmap())
        self._update_reset()
