"""Główne okno Studio-HD."""
from __future__ import annotations

import copy
import json
import logging
from pathlib import Path

from PySide6.QtCore import (QEvent, QPointF, QRectF, QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal,
                            QObject)
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QGuiApplication, QImage, QKeySequence,
                           QUndoGroup)
from PySide6.QtWidgets import (QApplication, QComboBox, QDockWidget, QFileDialog, QInputDialog, QLabel, QMainWindow,
                               QMenu, QMenuBar, QMessageBox, QProgressDialog, QStackedWidget, QTabBar, QTabWidget,
                               QToolBar, QToolButton, QVBoxLayout, QWidget, QWidgetAction)

from studio_hd import APP_NAME, __version__
from studio_hd.canvas.elements import build_element, instantiate_element
from studio_hd.canvas.items import ROLES, BaseItem, ImageItem, SectionItem, ShapeItem, StrokeItem, TextItem, item_from_dict
from studio_hd.canvas.items.base import new_uid
from studio_hd.canvas.items.shape import SHAPE_KINDS
from studio_hd.canvas.items.stroke import ARROW_HEADS, PEN_KINDS
from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES, STYLE_GRAD_KEYS, STYLE_KEYS
from studio_hd.canvas.scene import ArtboardScene
from studio_hd.canvas.view import CanvasArea
from studio_hd.core import bg_removal
from studio_hd.core.assets_db import AssetLibrary
from studio_hd.core.export import build_name, export_scene
from studio_hd.core.filters import default_filter, extract_palette
from studio_hd.core.formats import FORMATS, get_format
from studio_hd.core.imaging import load_source, pil_to_qimage, qimage_to_pil
from studio_hd.core.base_layout import base_artboard
from studio_hd.core.layouts import layout_to_artboard, save_user_layout
from studio_hd.core.project import EXT, Project, new_artboard_data, pending_autosaves
from studio_hd.core.reformat import reformat_artboard
from studio_hd.i18n import tr
from studio_hd.ui.progress import Progress
from studio_hd.ui import loading as L
from studio_hd.paths import work_dir
from studio_hd.ui.asset_browser import AssetBrowser
from studio_hd.ui.dialogs import (BatchToolsDialog, EmojiDialog, ExportDialog, FeedPreviewDialog, SaveElementDialog,
                                  StartDialog, VariantsDialog, render_emoji)
from studio_hd.ui.settings_dialog import SettingsDialog, show_start_dialog
from studio_hd.ui.update_dialog import UpdateChecker, UpdateDialog
from studio_hd import update_check as U
from studio_hd.ui.filters_panel import FiltersPanel
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.layers_panel import LayersPanel
from studio_hd.ui.layouts_gallery import LayoutsGallery
from studio_hd.ui import sys_clipboard as SCB
from studio_hd.ui import title_bar as TB
from studio_hd.ui.new_artboard_dialog import NewArtboardDialog
from studio_hd.ui.properties_panel import PropertiesPanel
from studio_hd.ui.widgets import ColorButton, SliderSpin, push_recent_color

log = logging.getLogger(__name__)

ITEMS_MIME = "application/x-studiohd-items"
# komunikat powitalny na pasku stanu – zależnie od trybu, w którym program wystartował (etap 13)
WELCOME = {"graphics": "Witaj w Studio-HD! Przeciągnij zdjęcie na płótno albo wybierz layout po lewej.",
           "video": "Przeciągnij nagranie na oś czasu albo zaimportuj je do biblioteki."}

SHORTCUTS_HELP = [
    ("V", "Zaznaczanie"), ("H / Spacja", "Rączka (przesuwanie widoku)"), ("U", "Kształty"), ("T", "Tekst"),
    ("P", "Pisak"), ("E", "Gumka"), ("I", "Pipeta"), ("S", "Sekcja"), ("C", "Kadrowanie obrazu"),
    ("Ctrl + kółko", "Zoom"), ("Ctrl+0 / Ctrl+1", "Dopasuj / 100%"), ("Ctrl+Z / Ctrl+Y", "Cofnij / Ponów"),
    ("Ctrl+C / V / D", "Kopiuj / Wklej / Duplikuj"), ("Del", "Usuń"), ("Strzałki (+Shift)", "Przesuń o 1 (10) px"),
    ("Shift + przeciąganie", "Proporcje / oś"), ("Alt + przeciąganie uchwytu", "Skalowanie od środka"),
    ("Ctrl + przeciąganie", "Bez przyciągania"), 
    ("Ctrl + klik / Shift + klik", "Dodaj do zaznaczenia / usuń z niego"),
    ("Ctrl / Shift + ramka", "Dodaj obszar do zaznaczenia"),
    ("Alt + klik", "Zaznacz pojedynczy element w grupie (lub sekcję pod spodem)"),
    ("Narożnik ramki zaznaczenia", "Skaluj całe zaznaczenie lub grupę (Alt = od środka)"),
    ("Ctrl+Alt+S", "Zapisz zaznaczenie jako asset"),
    ("Ctrl+G", "Grupuj / rozgrupuj"), ("Ctrl+] / Ctrl+[", "Wyżej / niżej"), ("Ctrl+E", "Eksport"),
    ("Dwuklik na obrazie", "Kadrowanie i przesuwanie treści (kółko = zoom)"), ("Dwuklik na tekście", "Edycja treści"),
]


class _BgWorker(QObject):
    done = Signal(object, str)
    failed = Signal(str)

    def __init__(self, path: str):
        super().__init__()
        self.path = path

    def run(self):
        try:
            img = bg_removal.remove_background(self.path)
            self.done.emit(img, self.path)
        except Exception as e:  # pragma: no cover - zależne od środowiska
            self.failed.emit(str(e))


OBS_POLL_MS = 10_000        # co tyle sprawdzamy, czy OBS skończył nowy odcinek


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None, library: AssetLibrary | None = None):
        super().__init__()
        self.settings = settings or QSettings("StudioHD", "StudioHD")
        self.lib = library or AssetLibrary()
        self.project: Project | None = None
        self.scene: ArtboardScene | None = None
        self.undo_group = QUndoGroup(self)
        self._threads: list = []
        self.font_favorites: list[str] = json.loads(self.settings.value("font_favorites", "[]") or "[]")
        self.last_text_style: dict = dict(BUILTIN_TEXT_STYLES["YouTube klasyk"])
        self.setWindowTitle(APP_NAME)
        self.resize(1600, 960)
        self.setDockOptions(QMainWindow.DockOption.AnimatedDocks | QMainWindow.DockOption.AllowTabbedDocks)
        self._build_center()
        self._build_docks()
        self._build_actions()
        self._build_menus()
        # własny pasek tytułu w kolorach motywu (Windows) – nad menu; wyłączony w Ustawieniach / w testach: menu
        self.title_bar = TB.install(self, self._menu_bar, self.settings)
        self._build_toolbars()
        self._build_status()
        # etap 22: foldery synchronizowane – jeden obiekt na bibliotekę, skan po pokazaniu okna
        from studio_hd.ui.folder_watch import FolderWatcher
        self.folder_sync = FolderWatcher(self.lib, self)
        self.lib.folder_watcher = self.folder_sync
        self.folder_sync.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        self._sync_started = False
        self.updates = UpdateChecker(self)              # Pomoc → „Sprawdź aktualizacje…” i sprawdzanie po starcie
        self.updates.found.connect(self._update_found)
        self.updates.up_to_date.connect(self._update_none)
        self.updates.failed.connect(self._update_failed)
        self._update_dialog_shown = False
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self._autosave)
        self._apply_settings()
        geo = self.settings.value("geometry")
        if geo:
            self.restoreGeometry(geo)
        st = self.settings.value("window_state")
        if st:
            self.restoreState(st)
        # wybrane panele Grafiki są ustawieniem – window_state niesie tylko ich układ (np. sprzed tej poprawki
        # mógł zapisać wszystkie schowane)
        self._apply_gfx_docks()
        for d in self._docks():
            d.toggleViewAction().toggled.connect(self._remember_gfx_docks)

    # ================================================================ construction
    def _build_center(self):
        center = QWidget()
        lay = QVBoxLayout(center)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.canvas = CanvasArea()
        self.view = self.canvas.view
        lay.addWidget(self.canvas, 1)
        tabs_row = QWidget()
        tabs_row.setObjectName("TabsRow")
        tl = QVBoxLayout(tabs_row)
        tl.setContentsMargins(8, 4, 8, 0)
        self.tabs = QTabBar()
        self.tabs.setObjectName("ArtboardTabs")
        self.tabs.setExpanding(False)
        self.tabs.setMovable(False)
        self.tabs.setDocumentMode(True)
        self.tabs.currentChanged.connect(self._on_tab)
        self.tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.customContextMenuRequested.connect(self._tab_menu)
        row = QWidget()
        from PySide6.QtWidgets import QHBoxLayout
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.tabs)
        add = QToolButton()
        add.setIcon(icon("plus"))
        set_tip(add, "Nowa grafika")
        add.clicked.connect(lambda: self.new_artboard())
        self.add_artboard_btn = add
        rl.addWidget(add)
        rl.addStretch(1)
        tl.addWidget(row)
        lay.addWidget(tabs_row)
        # tryb Grafika (strona 0) i tryb Wideo (strona 1, tworzona przy pierwszym wejściu)
        self.mode = "graphics"
        self.video = None
        self.center_stack = QStackedWidget()
        self.center_stack.addWidget(center)
        self.setCentralWidget(self.center_stack)
        v = self.view
        v.request_text_edit.connect(self._edit_text)
        v.request_fill_placeholder.connect(self.fill_placeholder_dialog)
        v.color_picked.connect(self._on_color_picked)
        v.files_dropped.connect(self._on_files_dropped)
        v.assets_dropped.connect(self._on_assets_dropped)
        v.context_requested.connect(self._canvas_menu)
        v.geometry_live.connect(lambda: self.props.refresh_geometry())
        v.committed.connect(self._after_commit)
        v.zoom_changed.connect(self._on_zoom)
        v.cursor_moved.connect(lambda p: self.pos_label.setText(f"x {p.x():.0f}   y {p.y():.0f}"))
        v.tool_changed.connect(self._on_tool_changed)

    def _dock(self, title: str, widget: QWidget, area, name: str) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setObjectName(name)
        d.setWidget(widget)
        d.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable
                      | QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(area, d)
        return d

    def _build_docks(self):
        self.assets = AssetBrowser(self.lib)
        self.assets.insert_requested.connect(lambda aid: self.insert_asset(aid))
        self.assets.media_requested.connect(lambda aid: self.insert_asset(aid))
        self.assets.remove_bg_requested.connect(self.remove_bg_asset)
        self.assets.set_background_requested.connect(lambda aid: self.insert_asset(aid, as_background=True))
        self.assets.apply_style_requested.connect(self.apply_text_style_dict)
        self.assets.palette_requested.connect(self._add_palette)
        self.assets.font_apply_requested.connect(self.apply_font_family)
        self.assets.status.connect(lambda m: self.statusBar().showMessage(m, 3000))
        self.layouts = LayoutsGallery()
        self.layouts.apply_requested.connect(self.apply_layout)
        left = QTabWidget()
        left.addTab(self.assets, icon("image"), tr("Biblioteka"))
        left.addTab(self.layouts, icon("layout"), tr("Layouty"))
        self.left_tabs = left
        self.dock_left = self._dock(tr("Assety"), left, Qt.DockWidgetArea.LeftDockWidgetArea, "dock_assets")
        self.dock_left.setMinimumWidth(290)

        self.props = PropertiesPanel()
        self.props.font_favorites = self.font_favorites
        self.props.action_requested.connect(self._panel_action)
        self.props.commit_requested.connect(self._commit)
        self.props.changed.connect(lambda: self.view.viewport().update())
        self.props.favorites_changed.connect(lambda fav: self.settings.setValue("font_favorites", json.dumps(fav)))
        self.props.save_style_requested.connect(self.save_text_style)
        self.props.font_import_requested.connect(self.import_fonts)
        self.props.apply_style_requested.connect(self.apply_text_style_name)
        self.filters = FiltersPanel()
        self.filters.commit_requested.connect(self._commit)
        right = QTabWidget()
        right.addTab(self.props, icon("settings"), tr("Właściwości"))
        right.addTab(self.filters, icon("wand"), tr("Filtry"))
        self.right_tabs = right
        self.dock_props = self._dock(tr("Edycja"), right, Qt.DockWidgetArea.RightDockWidgetArea, "dock_props")
        self.dock_props.setMinimumWidth(360)
        self.layers = LayersPanel()
        self.layers.commit_requested.connect(self._commit)
        self.layers.action_requested.connect(self._panel_action)
        self.dock_layers = self._dock(tr("Warstwy"), self.layers, Qt.DockWidgetArea.RightDockWidgetArea, "dock_layers")
        self.resizeDocks([self.dock_props, self.dock_layers], [620, 280], Qt.Orientation.Vertical)

    def _act(self, text: str, slot, shortcut=None, ic: str | None = None, checkable=False, tip: str | None = None) -> QAction:
        # etykiety z końcową spacją to ukryte duplikaty skrótów („Powiększ ” = Ctrl++) – tłumaczenie bez spacji
        a = QAction(tr(text.rstrip()) + text[len(text.rstrip()):], self)
        if ic:
            a.setIcon(icon(ic))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        a.setCheckable(checkable)
        tip_text = tr((tip or text).rstrip())
        if shortcut:
            tip_text += f"  ({QKeySequence(shortcut).toString()})"
        a.setToolTip(tip_text)
        from studio_hd.ui.tips import TIPS, _lookup
        k = _lookup(tip or text)
        if k:
            a.setStatusTip(tr(TIPS[k]))
        if checkable:
            a.toggled.connect(slot)
        else:
            a.triggered.connect(lambda _=False: slot())
        self.addAction(a)
        return a

    def _build_actions(self):
        A = self._act
        self.a_new = A("Nowy projekt…", self.new_project_dialog, "Ctrl+N", "new")
        self.a_open = A("Otwórz…", self.open_dialog, "Ctrl+O", "open")
        self.a_obs = A("Odcinki z OBS…", self.obs_episodes_dialog, None, "record")
        self.a_save = A("Zapisz", self.save, "Ctrl+S", "save")
        self.a_save_as = A("Zapisz jako…", self.save_as, "Ctrl+Shift+S")
        self.a_export = A("Eksportuj…", self.export_dialog, "Ctrl+E", "export")
        self.a_quick_export = A("Szybki eksport PNG bieżącego", self.quick_export, "Ctrl+Shift+E")
        self.a_publish = A("Opublikuj…", self.publish, None, "upload")
        self.a_undo = A("Cofnij", self.undo, "Ctrl+Z", "undo")
        self.a_redo = A("Ponów", self.redo, "Ctrl+Y", "redo")
        self.a_redo2 = A("Ponów ", self.redo, "Ctrl+Shift+Z")
        self.a_copy = A("Kopiuj", self.copy, "Ctrl+C")
        self.a_cut = A("Wytnij", self.cut, "Ctrl+X")
        self.a_paste = A("Wklej", self.paste, "Ctrl+V")
        self.a_dup = A("Duplikuj", self.duplicate, "Ctrl+D", "duplicate")
        self.a_del = A("Usuń", self.delete_selected, QKeySequence.StandardKey.Delete, "trash")
        self.a_del2 = A("Usuń ", self.delete_selected, "Backspace")
        self.a_all = A("Zaznacz wszystko", self.select_all, "Ctrl+A")
        self.a_group = A("Grupuj / rozgrupuj", self.toggle_group, "Ctrl+G", "group")
        self.a_front = A("Na wierzch", lambda: self.arrange("to_front"), "Ctrl+Shift+]", "front")
        self.a_fwd = A("Wyżej", lambda: self.arrange("forward"), "Ctrl+]")
        self.a_bwd = A("Niżej", lambda: self.arrange("backward"), "Ctrl+[")
        self.a_back = A("Na spód", lambda: self.arrange("to_back"), "Ctrl+Shift+[", "back")
        self.a_lock = A("Zablokuj / odblokuj", self.toggle_lock, "Ctrl+L", "lock")
        self.a_save_element = A("Zapisz zaznaczenie jako asset…", self.save_selection_as_asset, "Ctrl+Alt+S", "layers")
        self.a_flip_h = A("Odbij poziomo", lambda: self.flip("h"), None, "flip_h")
        self.a_flip_v = A("Odbij pionowo", lambda: self.flip("v"), None, "flip_v")
        self.a_zoom_in = A("Powiększ", lambda: self.view.zoom_by(1.25), "Ctrl+=", "zoom_in")
        self.a_zoom_in2 = A("Powiększ ", lambda: self.view.zoom_by(1.25), "Ctrl++")
        self.a_zoom_out = A("Pomniejsz", lambda: self.view.zoom_by(0.8), "Ctrl+-", "zoom_out")
        self.a_fit = A("Dopasuj do okna", self.view.fit_artboard, "Ctrl+0", "fit")
        self.a_100 = A("Rozmiar 100%", lambda: self.view.set_zoom(1.0), "Ctrl+1")
        self.a_zoom_sel = A("Zoom do zaznaczenia", self.view.zoom_to_selection, "Ctrl+2", "search")
        self.a_sections = A("Pokaż sekcje", self._toggle_sections, None, "section", checkable=True)
        self.a_safe = A("Strefy bezpieczne platformy", self._toggle_safe, None, "safe", checkable=True)
        self.a_grid = A("Siatka", self._toggle_grid, "Ctrl+'", "grid", checkable=True)
        self.a_snap = A("Przyciąganie", self._toggle_snap, None, "magnifier", checkable=True)
        self.a_rulers = A("Linijki", self._toggle_rulers, None, None, checkable=True)
        self.a_preview = A("Podgląd w feedzie…", self.feed_preview, "F5", "monitor")
        self.a_new_artboard = A("Nowa grafika…", lambda: self.new_artboard(), None, "plus")
        self.a_variants = A("Generuj warianty formatów…", self.generate_variants, None, "formats")
        self.a_regen = A("Przelicz wariant z Mastera", self.regenerate_variant, None, "refresh")
        self.a_set_master = A("Ustaw jako Master", self.set_master)
        self.a_save_layout = A("Zapisz jako layout…", self.save_as_layout, None, "layout")
        self.a_img = A("Obraz z pliku…", self.insert_image_dialog, "Ctrl+Shift+I", "image")
        self.a_text = A("Tekst", self.insert_text, None, "text")
        self.a_emoji = A("Naklejka emoji…", self.insert_emoji, None, "emoji")
        self.a_settings = A("Ustawienia…", self.settings_dialog, None, "settings")
        self.a_import = A("Importuj do biblioteki…", self.assets.import_files_dialog, None, "plus")
        self.a_import_fonts = A("Importuj czcionki…", self.import_fonts, None, "text")
        self.a_collections = A("Zarządzaj kolekcjami…", self.assets.manage_collections, None, "settings")
        self.a_batch = A("Konwerter / kompresja obrazów…", lambda: BatchToolsDialog(self).exec(), None, "tools")
        self.a_shortcuts = A("Skróty klawiszowe", self.show_shortcuts, "F1")
        self.a_about = A("O programie", self.about)
        self.a_mode_gfx = A("Tryb Grafika", lambda on: on and self.set_mode("graphics"), None, "image", checkable=True)
        self.a_mode_video = A("Tryb Wideo", lambda on: on and self.set_mode("video"), None, "film", checkable=True)
        mode_grp = QActionGroup(self)
        mode_grp.addAction(self.a_mode_gfx)
        mode_grp.addAction(self.a_mode_video)
        self.a_mode_gfx.setChecked(True)
        self.tool_actions: dict[str, QAction] = {}
        grp = QActionGroup(self)
        for tool, label, key, ic in (("select", "Zaznaczanie", "V", "select"), ("hand", "Rączka", "H", "hand"),
                                     ("shape", "Kształty", "U", "shape"), ("text", "Tekst", "T", "text"),
                                     ("pen", "Pisak", "P", "pen"), ("eraser", "Gumka (usuwa rysunki)", "E", "eraser"),
                                     ("eyedropper", "Pipeta", "I", "eyedropper"), ("section", "Sekcja", "S", "section"),
                                     ("crop", "Kadrowanie obrazu", "C", "crop")):
            a = QAction(icon(ic), tr(label), self)
            a.setCheckable(True)
            a.setShortcut(QKeySequence(key))
            a.setToolTip(f"{tr(label)}  ({key})")
            a.triggered.connect(lambda _=False, t=tool: self.set_tool(t))
            grp.addAction(a)
            self.addAction(a)
            self.tool_actions[tool] = a
        self.tool_actions["select"].setChecked(True)

    def menuBar(self) -> QMenuBar:  # noqa: N802 - API Qt
        """Pasek menu – także gdy leży pod własnym paskiem tytułu (``setMenuWidget``: QMainWindow.menuBar
        utworzyłby wtedy nowy, pusty pasek)."""
        mb = getattr(self, "_menu_bar", None)
        return mb if mb is not None else super().menuBar()

    def nativeEvent(self, event_type, message):  # noqa: N802 - API Qt
        """Komunikaty Windows dla własnego paska tytułu (ramka, przeciąganie, krawędzie, maksymalizacja)."""
        frame = getattr(self, "title_frame", None)
        if frame is not None:
            try:
                r = frame.native_event(message)
            except Exception:                      # błąd w obsłudze ramki nie może zatrzymać okna
                log.exception("Pasek tytułu: błąd obsługi komunikatu Windows")
                r = None
            if r is not None:
                return r
        return False, 0

    def _build_menus(self):
        mb = self._menu_bar = QMenuBar(self)
        m = mb.addMenu(tr("Plik"))
        for a in (self.a_new, self.a_open):
            m.addAction(a)
        self.recent_menu = m.addMenu(tr("Ostatnie"))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addAction(self.a_obs)
        m.addSeparator()
        for a in (self.a_save, self.a_save_as):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.a_import)
        m.addAction(self.a_import_fonts)
        relink = m.addAction(icon("search"), tr("Odszukaj brakujące pliki wideo/audio…"), self.relink_project_media)
        set_tip(relink, "Odszukaj brakujące pliki")
        m.aboutToShow.connect(lambda: relink.setEnabled(bool(self.project and self.project.media.missing())))
        m.addSeparator()
        m.addAction(self.a_export)
        m.addAction(self.a_quick_export)
        m.addAction(self.a_publish)
        m.addSeparator()
        m.addAction(tr("Zakończ"), self.close)
        m = self.edit_menu = mb.addMenu(tr("Edycja"))
        self.video_edit_actions: list = []          # etap 20: schowek klipów – widoczne tylko w Trybie Wideo
        for a in (self.a_undo, self.a_redo, None, self.a_cut, self.a_copy, self.a_paste, self.a_dup, self.a_del, None,
                  self.a_all):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu(tr("Wstaw"))
        self.gfx_menus = [m]
        m.addAction(self.a_img)
        m.addAction(self.a_text)
        sm = m.addMenu(icon("shape"), tr("Kształt"))
        for k, label in SHAPE_KINDS.items():
            sm.addAction(icon(k), tr(label), lambda kk=k: self.insert_shape(kk))
        m.addAction(self.a_emoji)
        sec = m.addMenu(icon("section"), tr("Sekcja / placeholder"))
        for k, (label, _c) in ROLES.items():
            if k:
                sec.addAction(tr(label), lambda kk=k: self.insert_section(kk))
        m = mb.addMenu(tr("Obiekt"))
        self.gfx_menus.append(m)
        al = m.addMenu(tr("Wyrównaj"))
        for key, label, ic in (("left", "Do lewej", "align_left"), ("hcenter", "Środek poziomo", "align_hcenter"),
                               ("right", "Do prawej", "align_right"), ("top", "Do góry", "align_top"),
                               ("vcenter", "Środek pionowo", "align_vcenter"), ("bottom", "Do dołu", "align_bottom")):
            al.addAction(icon(ic), tr(label), lambda k=key: self.align(k))
        al.addSeparator()
        al.addAction(icon("dist_h"), tr("Rozłóż poziomo"), lambda: self.distribute("h"))
        al.addAction(icon("dist_v"), tr("Rozłóż pionowo"), lambda: self.distribute("v"))
        for a in (self.a_front, self.a_fwd, self.a_bwd, self.a_back, None, self.a_group, self.a_lock,
                  self.a_save_element, None, self.a_flip_h, self.a_flip_v):
            m.addSeparator() if a is None else m.addAction(a)
        rm = m.addMenu(tr("Nadaj rolę"))
        for k, (label, _c) in ROLES.items():
            rm.addAction(tr(label), lambda kk=k: self.set_role(kk))
        self.video_menu = mb.addMenu(tr("Wideo"))
        self.video_menu.menuAction().setVisible(False)
        m = mb.addMenu(tr("Widok"))
        m.addAction(self.a_mode_gfx)
        m.addAction(self.a_mode_video)
        m.addSeparator()
        for a in (self.a_zoom_in, self.a_zoom_out, self.a_fit, self.a_100, self.a_zoom_sel, None, self.a_sections,
                  self.a_safe, self.a_grid, self.a_snap, self.a_rulers, None, self.a_preview):
            m.addSeparator() if a is None else m.addAction(a)
        m.addSeparator()
        for d in (self.dock_left, self.dock_props, self.dock_layers):
            m.addAction(d.toggleViewAction())
        # doki Grafiki – w Trybie Wideo ich przełączniki znikają (etap 12)
        self.gfx_dock_toggles = [d.toggleViewAction() for d in self._docks()]
        m = mb.addMenu(tr("Formaty"))
        self.gfx_menus.append(m)
        for a in (self.a_new_artboard, None, self.a_variants, self.a_regen, self.a_set_master, None,
                  self.a_save_layout):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu(tr("Narzędzia"))
        # narzędzia działające na zaznaczeniu na płótnie Grafiki – w Trybie Wideo schowane
        self.gfx_tool_actions = [
            m.addAction(icon("scissors"), tr("Usuń tło zaznaczonego obrazu (AI)"), self.remove_bg_selected),
            m.addAction(icon("magnifier"), tr("Lupa – powiększenie fragmentu"), self.magnifier),
            m.addAction(icon("palette"), tr("Wyciągnij paletę z obrazu"), self.extract_palette_selected)]
        m.addAction(self.a_batch)
        m.addAction(self.a_import_fonts)
        m.addAction(self.a_collections)
        m.addSeparator()
        m.addAction(self.a_settings)
        m = mb.addMenu(tr("Pomoc"))
        m.addAction(self.a_shortcuts)
        m.addAction(icon("film"), tr("Pierwsze kroki w Trybie Wideo"), lambda: self.show_shortcuts("start"))
        m.addAction(icon("folder_plus"), tr("Otwórz folder z logami"), self.open_logs_folder)
        m.addAction(icon("flag"), tr("Zgłoś problem…"), self.report_problem)
        m.addAction(icon("refresh"), tr("Sprawdź aktualizacje…"), self.check_updates)
        m.addAction(self.a_about)

    def _build_toolbars(self):
        top = self.top_bar = QToolBar(tr("Główny pasek"))
        top.setObjectName("TopBar")
        top.setMovable(False)
        top.setIconSize(QSize(20, 20))
        for a in (self.a_mode_gfx, self.a_mode_video):
            b = QToolButton()
            b.setDefaultAction(a)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            top.addWidget(b)
        top.addSeparator()
        for a in (self.a_new, self.a_open, self.a_save, None, self.a_undo, self.a_redo, None, self.a_img, self.a_text,
                  self.a_emoji, None, self.a_sections, self.a_safe, self.a_grid, None, self.a_variants, self.a_preview):
            top.addSeparator() if a is None else top.addAction(a)
        spacer = QWidget()
        from PySide6.QtWidgets import QSizePolicy
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        top.addWidget(spacer)
        top.addAction(self.a_zoom_out)
        self.zoom_combo = QComboBox()
        self.zoom_combo.setEditable(True)
        for z in (25, 50, 75, 100, 150, 200, 400):
            self.zoom_combo.addItem(f"{z}%", z / 100)
        self.zoom_combo.setFixedWidth(84)
        self.zoom_combo.activated.connect(lambda i: self.view.set_zoom(self.zoom_combo.itemData(i)))
        self.zoom_combo.lineEdit().returnPressed.connect(self._zoom_from_combo)
        self.zoom_combo_action = top.addWidget(self.zoom_combo)
        top.addAction(self.a_zoom_in)
        top.addAction(self.a_fit)
        top.addSeparator()
        exp = QToolButton()
        exp.setDefaultAction(self.a_export)
        exp.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        exp.setObjectName("ExportBtn")              # akcent z motywu (theme.qss)
        self.export_btn_action = top.addWidget(exp)
        pub = QToolButton()
        pub.setDefaultAction(self.a_publish)
        pub.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.publish_btn_action = top.addWidget(pub)
        self._sync_publish()
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, top)
        self.addToolBarBreak()
        self.opts_bar = QToolBar(tr("Opcje narzędzia"))
        self.opts_bar.setObjectName("OptionsBar")
        self.opts_bar.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.opts_bar)
        tools = QToolBar(tr("Narzędzia"))
        self.tools_bar = tools
        tools.setObjectName("ToolsBar")
        tools.setMovable(False)
        tools.setIconSize(QSize(22, 22))
        tools.setOrientation(Qt.Orientation.Vertical)
        for t, a in self.tool_actions.items():
            tools.addAction(a)
            if t in ("hand", "pen", "eyedropper"):
                tools.addSeparator()
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, tools)
        self._build_options("select")

    def _build_status(self):
        sb = self.statusBar()
        self.size_label = QLabel()
        self.pos_label = QLabel()
        self.zoom_label = QLabel("100%")
        # nagranie z OBS bez projektu – przycisk zamiast okna, które wyskakiwałoby w trakcie montażu
        self.obs_btn = QToolButton()
        self.obs_btn.setIcon(icon("record"))
        self.obs_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        set_tip(self.obs_btn, "Utwórz projekt z nagrania OBS")
        self.obs_btn.clicked.connect(lambda: self.obs_episodes_dialog())
        self.obs_btn.setVisible(False)
        # nagranie dołożone w OBS do otwartego projektu – jedno kliknięcie wstawia je na oś
        self.obs_add_btn = QToolButton()
        self.obs_add_btn.setIcon(icon("plus"))
        self.obs_add_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        set_tip(self.obs_add_btn, "Wstaw nowe nagranie z OBS")
        self.obs_add_btn.clicked.connect(lambda: self.add_obs_recordings())
        self.obs_add_btn.setVisible(False)
        self._obs_seen: set[str] = set()
        self._obs_timer = QTimer(self)
        self._obs_timer.setInterval(OBS_POLL_MS)
        self._obs_timer.timeout.connect(self.check_obs_episodes)
        sb.addPermanentWidget(self.obs_add_btn)
        sb.addPermanentWidget(self.obs_btn)
        sb.addPermanentWidget(self.size_label)
        sb.addPermanentWidget(self.pos_label)
        sb.addPermanentWidget(self.zoom_label)

    def _apply_settings(self):
        s = self.settings
        snap = s.value("snap", True) in (True, "true")
        rulers = s.value("rulers", True) in (True, "true")
        self.a_snap.setChecked(snap)
        self.view.snap_enabled = snap
        self.a_rulers.setChecked(rulers)
        self.canvas.set_rulers_visible(rulers)
        self.a_sections.blockSignals(True)
        self.a_sections.setChecked(True)
        self.a_sections.blockSignals(False)
        mins = int(s.value("autosave_min", 2))
        if mins > 0:
            self._autosave_timer.start(mins * 60_000)
        else:
            self._autosave_timer.stop()
        self.props.text_styles = list(BUILTIN_TEXT_STYLES) + [a.name for a in self.lib.search(kind="textstyle")]

    # ================================================================ tool options bar
    def _build_options(self, tool: str):
        bar = self.opts_bar
        bar.clear()
        lab = QLabel("  " + tr({"select": "Zaznaczanie", "hand": "Rączka", "shape": "Kształty", "text": "Tekst",
                                "pen": "Pisak", "eraser": "Gumka", "eyedropper": "Pipeta", "section": "Sekcja",
                                "crop": "Kadrowanie"}.get(tool, tool)) + "  ")
        lab.setObjectName("OptionsTitle")
        bar.addWidget(lab)
        if tool == "shape":
            for k, label in SHAPE_KINDS.items():
                a = QAction(icon(k), tr(label), bar)
                a.setCheckable(True)
                a.setChecked(self.view.shape_kind == k)
                a.triggered.connect(lambda _=False, kk=k: self._set_shape_kind(kk))
                bar.addAction(a)
            bar.addSeparator()
            bar.addWidget(QLabel(tr("Kolor:")))
            cb = ColorButton(self.view.shape_defaults.get("fill", "#7c5cff"))
            cb.color_changed.connect(lambda c: self.view.shape_defaults.__setitem__("fill", c))
            bar.addWidget(cb)
            bar.addWidget(QLabel("  " + tr("Przeciągnij na płótnie (Shift = proporcje) albo kliknij.")))
        elif tool == "pen":
            for k, label in PEN_KINDS.items():
                a = QAction(tr(label), bar)
                a.setCheckable(True)
                a.setChecked(self.view.pen_props["kind"] == k)
                a.triggered.connect(lambda _=False, kk=k: (self.view.pen_props.__setitem__("kind", kk), self._build_options("pen")))
                bar.addAction(a)
            bar.addSeparator()
            cb = ColorButton(self.view.pen_props["color"])
            cb.color_changed.connect(lambda c: self.view.pen_props.__setitem__("color", c))
            bar.addWidget(cb)
            bar.addWidget(QLabel("  " + tr("Grubość:")))
            sl = SliderSpin(1, 80, 1)
            sl.setFixedWidth(200)
            sl.set_value(self.view.pen_props["width"])
            sl.value_changed.connect(lambda v: self.view.pen_props.__setitem__("width", v))
            bar.addWidget(sl)
            if self.view.pen_props["kind"] == "arrow":
                bar.addWidget(QLabel("  " + tr("Groty:")))
                heads = QComboBox()
                for k, label in ARROW_HEADS.items():
                    heads.addItem(tr(label), k)
                heads.setCurrentIndex(max(0, heads.findData(self.view.pen_props.get("heads", "end"))))
                heads.currentIndexChanged.connect(
                    lambda _i, c=heads: self.view.pen_props.__setitem__("heads", c.currentData()))
                bar.addWidget(heads)
                bar.addWidget(QLabel("  " + tr("Grot:")))
                hs = SliderSpin(40, 250, 5)
                hs.setFixedWidth(160)
                hs.set_value(self.view.pen_props.get("head_size", 100))
                hs.value_changed.connect(lambda v: self.view.pen_props.__setitem__("head_size", v))
                bar.addWidget(hs)
                bar.addWidget(QLabel("  " + tr("Narysuj ogon od początku do miejsca grota – grot doda się sam.")))
        elif tool == "section":
            bar.addWidget(QLabel(tr("Rola:")))
            combo = QComboBox()
            for k, (label, _c) in ROLES.items():
                if k:
                    combo.addItem(tr(label), k)
            combo.setCurrentIndex(max(0, combo.findData(self.view.section_role)))
            combo.currentIndexChanged.connect(lambda _i: setattr(self.view, "section_role", combo.currentData()))
            bar.addWidget(combo)
            bar.addWidget(QLabel("  " + tr("Zaznacz obszar. Elementy w sekcji dostaną jej rolę przy przekształcaniu formatów.")))
        elif tool == "text":
            bar.addWidget(QLabel(tr("Styl:")))
            combo = QComboBox()
            for name in BUILTIN_TEXT_STYLES:
                combo.addItem(tr(name), name)
            combo.currentIndexChanged.connect(lambda _i: self._set_text_default_style(combo.currentData()))
            bar.addWidget(combo)
            bar.addWidget(QLabel("  " + tr("Kliknij na płótnie, aby dodać tekst.")))
        elif tool == "crop":
            bar.addWidget(QLabel(tr("Przeciągaj, aby przesunąć obraz w ramce. Kółko myszy = zoom. "
                                    "Uchwyty boczne przycinają ramkę. Enter / Esc = koniec.")))
            b = QToolButton()
            b.setText(tr("Gotowe"))
            b.clicked.connect(self.view.exit_crop)
            bar.addWidget(b)
        elif tool == "eyedropper":
            bar.addWidget(QLabel(tr("Kliknij na płótnie, aby pobrać kolor do zaznaczonego elementu.")))
        elif tool == "eraser":
            bar.addWidget(QLabel(tr("Przeciągnij po rysunkach pisakiem, aby je usunąć.")))
        else:
            for key, ic, tip in (("left", "align_left", "Do lewej"), ("hcenter", "align_hcenter", "Środek poziomo"),
                                 ("right", "align_right", "Do prawej"), ("top", "align_top", "Do góry"),
                                 ("vcenter", "align_vcenter", "Środek pionowo"), ("bottom", "align_bottom", "Do dołu")):
                a = QAction(icon(ic), tr(tip), bar)
                a.triggered.connect(lambda _=False, k=key: self.align(k))
                bar.addAction(a)
            a = QAction(icon("dist_h"), tr("Rozłóż poziomo"), bar)
            a.triggered.connect(lambda: self.distribute("h"))
            bar.addAction(a)
            a = QAction(icon("dist_v"), tr("Rozłóż pionowo"), bar)
            a.triggered.connect(lambda: self.distribute("v"))
            bar.addAction(a)
            bar.addSeparator()
            for a in (self.a_front, self.a_back, self.a_group, self.a_save_element, self.a_lock, self.a_flip_h,
                      self.a_flip_v, self.a_dup, self.a_del):
                bar.addAction(a)

    def _set_shape_kind(self, k: str):
        self.view.shape_kind = k
        self._build_options("shape")

    def _set_text_default_style(self, name: str):
        self.last_text_style = dict(BUILTIN_TEXT_STYLES.get(name, {}))
        self.view.text_defaults = dict(self.last_text_style)

    def set_tool(self, tool: str):
        self.view.set_tool(tool)

    def _on_tool_changed(self, tool: str):
        a = self.tool_actions.get(tool)
        if a and not a.isChecked():
            a.setChecked(True)
        self._build_options(tool)

    # ================================================================ project
    def start(self, startup: bool = False) -> bool:
        """Okno powitalne (tryb → format). False = zamknięte bez wyboru (przy uruchamianiu: wyjście z programu).

        ``startup`` i wyłączone „Pokazuj okno powitalne przy starcie” (Ustawienia → Ogólne): od razu nowy projekt w
        ostatnio używanym trybie – chyba że jest autozapis do odzyskania."""
        if startup and not show_start_dialog(self.settings) and not pending_autosaves():
            if str(self.settings.value("start/mode", "graphics")) == "video":
                payload = {"mode": "video", "seq": None, "name": tr("Sekwencja 1")}
            else:
                payload = {"mode": "graphics", "format": "yt_thumb"}
            if self._start_action("new", payload):
                return True
        while True:
            parent = self if self.isVisible() else None     # przed pokazaniem okna głównego – własne okno w pasku zadań
            dlg = StartDialog(self._recent(), pending_autosaves(), parent, settings=self.settings,
                              modes=self._recent_modes())
            if not dlg.exec() or dlg.action is None:
                return False
            if self._start_action(dlg.action, dlg.payload):
                return True
            # nie udało się otworzyć projektu albo odrzucono autozapis – okno powitalne jeszcze raz

    def _start_action(self, action, payload) -> bool:
        """Wybór z okna startowego. Otwarcie / odzyskanie projektu i nowy projekt wideo trwają kilka sekund, a okno
        główne bywa jeszcze ukryte – okno wczytywania pokazuje się od razu i znika po narysowaniu okna głównego
        (etap 34)."""
        if action == "open":
            head, name = tr("Otwieranie projektu"), Path(str(payload)).name
        elif action == "recover":
            head = tr("Odzyskiwanie projektu")
            name = Path(str(payload.get("original") or payload.get("file") or "")).name
        elif action == "new" and payload.get("mode") == "video":
            head = tr("Tworzenie projektu")
            name = (payload.get("seq") or {}).get("name") or payload.get("name") or ""
        elif action == "obs_episode":
            head = tr("Tworzenie projektu")
            name = Path(payload["root"]).name
        else:
            return self._handle_start(action, payload)
        with L.loading(self, head, name) as lw:
            lw.stage(tr("Przygotowywanie…"), 0.02)
            ok = self._handle_start(action, payload)
            if ok and not self.isVisible():
                lw.stage(tr("Rysowanie okna programu…"), 0.95)
                lw.keep_until_shown(self)
        return ok

    def _handle_start(self, action, payload) -> bool:
        """Wykonuje wybór z okna startowego. True = jest nowy projekt."""
        if action == "new":
            if payload.get("mode") == "video":
                self._new_video_project(payload)
            else:
                fmt = (payload["format"], payload.get("w"), payload.get("h"))
                d = (base_artboard(self.settings, *fmt, master=True) if payload.get("base_layout", True) else None) \
                    or new_artboard_data(*fmt, master=True)
                self.set_project(Project(tr("Bez tytułu"), [d]))
                self.set_mode("graphics")
            self._welcome()
            if payload.get("episode"):
                self.setup_episode(payload["episode"])
            return True
        if action == "layout":
            self.set_project(Project(tr(payload["name"]), [layout_to_artboard(payload)]))
            self.set_mode("graphics")
            self._welcome()
            if payload.get("episode"):
                self.setup_episode(payload["episode"])
            return True
        if action == "open":
            return self.open_path(payload)
        if action == "obs_episode":
            return self.create_obs_project(payload["root"], payload.get("title", ""))
        if action in ("recover", "discard_recover"):
            if action == "recover":
                L.report(tr("Wczytywanie autozapisu…"), 0.1)
                p = Project.load(payload["file"])
                p.path = payload.get("original") or None
                p.media.resolve(p.path)
                self.set_project(p)
                self.set_mode(p.mode)
                p.mark_structure_dirty()
            Path(payload["file"]).unlink(missing_ok=True)
            Path(payload["meta"]).unlink(missing_ok=True)
            return action == "recover"
        return False

    def setup_episode(self, ep: dict) -> bool:
        """Nowy projekt w folderze odcinka: tworzy foldery z szablonu, zapisuje .shd w środku i zapamiętuje role
        (Film, Shorts, Miniatury…) w projekcie. Błąd – komunikat, projekt zostaje bez folderu."""
        from studio_hd.ui.episode_box import episode_plan
        plan = episode_plan(ep)
        if plan is None or not self.project:
            return False
        return self._save_in_episode(plan)

    def _save_in_episode(self, plan) -> bool:
        """Bieżący projekt trafia do folderu odcinka: podfoldery, plik .shd i role w projekcie."""
        from studio_hd.core import folder_templates as F
        try:
            F.create(plan)
        except OSError as e:
            log.exception("Nie udało się utworzyć folderu odcinka %s", plan.root)
            QMessageBox.warning(self, tr("Folder odcinka"),
                                tr("Nie udało się utworzyć folderu odcinka") + f":\n{plan.root}\n\n{e}")
            return False
        path = F.unique_file(plan.project)
        self.project.path = str(path)
        self.project.name = path.stem
        self.project.folders = dict(plan.roles)
        self.settings.setValue("last_dir", str(plan.root))
        if not self.save():
            return False
        log.info("Utworzono folder odcinka %s", plan.root)
        self.statusBar().showMessage(tr("Utworzono folder odcinka") + f": {plan.root}", 6000)
        return True

    # ------------------------------------------------------------ odcinki z OBS
    def check_obs_episodes(self) -> None:
        """Nagrania z OBS, które czekają na projekt → przycisk na pasku stanu (nowe – także komunikat)."""
        from studio_hd.ui import obs_episodes as OE
        eps = OE.ready(self.settings)
        self.obs_btn.setText(OE.summary(eps))
        self.obs_btn.setVisible(bool(eps))
        new = self._new_obs_recordings()
        label = new[0].stem + (f" (+{len(new) - 1})" if len(new) > 1 else "") if new else ""
        self.obs_add_btn.setText(tr("Wstaw: {name}").format(name=label))
        self.obs_add_btn.setVisible(bool(new))
        roots, files = {str(e.root) for e in eps}, {str(p) for p in new}
        if (roots | files) - self._obs_seen:
            name = label if files - self._obs_seen else OE.summary(eps)
            self.statusBar().showMessage(tr("Nowe nagranie z OBS") + f": {name}", 8000)
        self._obs_seen = roots | files

    def _new_obs_recordings(self) -> list[Path]:
        """Nagrania zrobione w OBS do otwartego projektu, których jeszcze w nim nie ma."""
        if not self.project or not self.project.path:
            return []
        from studio_hd.core.obs_targets import new_recordings
        return new_recordings(self.project.path, self.project.folder("recordings", create=False),
                              [m.path for m in self.project.media])

    def add_obs_recordings(self) -> None:
        """Nowe nagrania z OBS trafiają na koniec otwartej sekwencji (ze znacznikami). Cofnięcie – Ctrl+Z."""
        from studio_hd.core.obs_targets import mark_added
        paths = self._new_obs_recordings()
        if paths:
            self.set_mode("video")
            if self.video.seq is None and self.video.new_sequence() is None:
                return
            self.video.insert_paths([str(p) for p in paths], self.video.seq.duration)
            left = set(self._new_obs_recordings())
            for p in paths:
                if p not in left:
                    mark_added(p)
        self.check_obs_episodes()

    def obs_episodes_dialog(self) -> None:
        """Plik → „Odcinki z OBS…”: projekt w folderze odcinka, który założył OBS."""
        from studio_hd.ui.obs_episodes import ObsEpisodesDialog
        dlg = ObsEpisodesDialog(self.settings, self)
        if not dlg.exec() or not dlg.value() or not self._confirm_discard():
            return
        self._start_action("obs_episode", dlg.value())

    def create_obs_project(self, root: str, title: str = "") -> bool:
        """Projekt Trybu Wideo w folderze odcinka z OBS: tytuł w nazwie folderu, .shd w środku, nagrania po kolei na
        osi razem ze znacznikami. False – folder zniknął, ma już projekt albo OBS jeszcze w nim nagrywa."""
        from studio_hd.core import obs_bridge as OB
        ep = OB.read_episode(root)
        if ep is None or ep.busy:
            L.suspend()
            QMessageBox.warning(self, tr("Odcinki z OBS"),
                                tr("OBS jeszcze nagrywa ten odcinek. Spróbuj po zakończeniu nagrywania.") if ep
                                else tr("Ten folder nie czeka już na projekt") + f":\n{root}")
            return False
        plan = OB.claim(ep, title)
        self._new_video_project({"seq": None, "name": tr("Sekwencja 1")})
        saved = self._save_in_episode(plan)
        L.report(tr("Wstawianie nagrania…"), 0.85)
        self.video.insert_paths([str(p) for p in OB.recordings_after(ep, plan)], 0)
        if saved and self.save():
            OB.mark_done(plan.root)
        self.check_obs_episodes()
        return True

    def _new_video_project(self, payload: dict) -> None:
        """Nowy projekt Trybu Wideo: plansza miniatury (jak każdy projekt) + sekwencja w wybranym formacie albo
        „Dopasuj do nagrania” (rozmiar i kl/s pierwszego wstawionego pliku)."""
        from studio_hd.video.formats import parse_fps
        from studio_hd.video.timeline import Sequence
        thumb = base_artboard(self.settings, "yt_thumb", master=True) or new_artboard_data("yt_thumb", master=True)
        p = Project(tr("Bez tytułu"), [thumb], mode="video")
        s = payload.get("seq")
        name = (s or {}).get("name") or payload.get("name") or tr("Sekwencja 1")
        if s:
            seq = Sequence.create(name, int(s["w"]), int(s["h"]), parse_fps(s.get("fps", "60/1")))
        else:
            seq = Sequence.create(name)
        p.sequences.append(seq)
        self.set_project(p)
        self.set_mode("video")
        if not s:
            self.video.auto_match.add(seq.uid)

    def _welcome(self) -> None:
        self.statusBar().showMessage(tr(WELCOME.get(self.mode, WELCOME["graphics"])), 8000)

    def set_project(self, project: Project):
        if self.project:
            self.project.clear_autosave()
            for sc in self.project.scenes:
                self.undo_group.removeStack(sc.undo_stack)
        self.project = project
        for sc in project.scenes:
            self._wire_scene(sc)
        self._rebuild_tabs()
        self.tabs.setCurrentIndex(0)
        self._on_tab(0)
        self._update_title()
        if self.video is not None:
            self.video.set_project(project, self.undo_group)
            if self.mode == "video":
                self.undo_group.setActiveStack(self.video.doc.undo_stack if self.video.doc else None)
        self._apply_gfx_docks()                  # w Trybie Wideo nic – zrobi to powrót do Grafiki
        QTimer.singleShot(50, self.view.fit_artboard)

    # ================================================================ tryb Wideo
    def _gfx_actions(self) -> list:
        acts = [self.a_copy, self.a_cut, self.a_paste, self.a_dup, self.a_del, self.a_del2, self.a_all, self.a_group,
                self.a_front, self.a_fwd, self.a_bwd, self.a_back, self.a_lock, self.a_save_element, self.a_flip_h,
                self.a_flip_v, self.a_zoom_in, self.a_zoom_in2, self.a_zoom_out, self.a_fit, self.a_100,
                self.a_zoom_sel, self.a_sections, self.a_safe, self.a_grid, self.a_snap, self.a_rulers,
                self.a_preview, self.a_new_artboard, self.a_variants, self.a_regen, self.a_set_master,
                self.a_save_layout, self.a_img,
                self.a_text, self.a_emoji, self.a_export, self.a_quick_export, self.zoom_combo_action,
                self.export_btn_action]
        return (acts + list(self.tool_actions.values()) + [m.menuAction() for m in self.gfx_menus]
                + self.gfx_dock_toggles + self.gfx_tool_actions)

    def video_reserved_keys(self) -> dict[str, str]:
        """Skróty okna działające też w Trybie Wideo (Zapisz, Cofnij…) → nazwa polecenia. Schemat skrótów Wideo nie
        może ich użyć – Qt przy dwóch akcjach z tym samym skrótem nie wykonuje żadnej."""
        gfx = {id(a) for a in self._gfx_actions()}
        return {s.toString(): a.text().replace("&", "").strip() for a in self.actions() if id(a) not in gfx
                for s in a.shortcuts()}

    def _ensure_video(self):
        if self.video is None:
            if L.current() is None and self.isVisible():       # pierwsze przełączenie na Wideo – ok. 1–2 s
                with L.loading(self, tr("Uruchamianie Trybu Wideo")):
                    self._create_video()
            else:
                self._create_video()
        return self.video

    def _create_video(self) -> None:
        """Tryb Wideo (raz na sesję): panel, menu, przycisk eksportu; projekt, jeśli już jest."""
        L.report(tr("Uruchamianie Trybu Wideo…"), 0.35)
        from studio_hd.ui.video.workspace import VideoWorkspace
        self.video = VideoWorkspace(self.lib, self.settings, self)
        self.video.status.connect(lambda m: self.statusBar().showMessage(m, 4000))
        self.video.active_stack_changed.connect(
            lambda st: self.undo_group.setActiveStack(st) if self.mode == "video" else None)
        self.video.dirty_changed.connect(self._update_title)
        self.video.sequences_changed.connect(self._update_title)
        self.video.fill_menu(self.video_menu)
        self.video_edit_actions = self.video.fill_edit_menu(self.edit_menu)
        for a in self.video_edit_actions:
            a.setVisible(self.mode == "video")
        self.video.frame_to_graphics.connect(self._frame_to_graphics)
        self.video.library.remove_bg_requested.connect(self.remove_bg_asset)
        vexp = QToolButton()
        vexp.setDefaultAction(self.video.actions_by_id["export"])
        vexp.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        vexp.setText(tr("Eksportuj wideo"))
        vexp.setObjectName("ExportBtn")              # akcent z motywu (theme.qss)
        set_tip(vexp, "Eksportuj wideo…")
        # ▾ obok: bieżąca sekwencja / wszystkie w kolejce / wybrane polami wyboru (jak eksport w Grafice)
        vmenu = QMenu(vexp)
        va = self.video.actions_by_id
        for aid in ("export", None, "export_all", "export_pick", "batch_shorts"):
            vmenu.addSeparator() if aid is None else vmenu.addAction(va[aid])
        vmenu.setToolTipsVisible(True)
        vexp.setMenu(vmenu)
        vexp.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.video_export_menu = vmenu
        self.video_export_btn_action = self.top_bar.insertWidget(self.export_btn_action, vexp)
        self.video_export_btn_action.setVisible(self.mode == "video")
        self.center_stack.addWidget(self.video)
        if self.project is not None:
            self.video.set_project(self.project, self.undo_group)

    def _docks(self) -> tuple:
        return (self.dock_left, self.dock_props, self.dock_layers)

    def _gfx_docks_setting(self) -> dict:
        """Panele Grafiki wybrane przez użytkownika (Widok → Assety / Edycja / Warstwy): {objectName: widoczny}."""
        try:
            saved = json.loads(self.settings.value("graphics/docks", "{}") or "{}")
        except (TypeError, ValueError):
            saved = {}
        return {d.objectName(): bool(saved.get(d.objectName(), True)) for d in self._docks()}

    def _apply_gfx_docks(self) -> None:
        """Pokazuje panele Grafiki zgodnie z ustawieniem – przy starcie, nowym projekcie i powrocie z Trybu Wideo."""
        if self.mode == "video":
            return
        vis = self._gfx_docks_setting()
        self._docks_switching = True
        try:
            for d in self._docks():
                d.setVisible(vis[d.objectName()])
        finally:
            self._docks_switching = False

    def _remember_gfx_docks(self, *_args) -> None:
        """Włączenie / wyłączenie panelu przez użytkownika w Trybie Grafika zapisuje się jako ustawienie.
        Stan przełącznika, nie `isVisible`: przed pokazaniem okna i dla nieaktywnej karty doku isVisible jest
        False, a `toggled` z menu Widok przychodzi jeszcze przed `show()` doku."""
        if (self.mode == "video" or getattr(self, "_docks_switching", False) or getattr(self, "_closing", False)
                or not self.isVisible() or self.isMinimized()):
            return                       # zamknięcie / minimalizacja okna też odznacza przełączniki doków
        self.settings.setValue("graphics/docks", json.dumps(
            {d.objectName(): d.toggleViewAction().isChecked() for d in self._docks()}))

    def _frame_to_graphics(self, aid: int) -> None:
        """Klatka z filmu jako tło miniatury: przejście do trybu Grafika i wstawienie obrazu."""
        self.set_mode("graphics")
        if self.scene is not None:
            self.insert_asset(aid)
            self.statusBar().showMessage(tr("Klatka wstawiona do miniatury – jest też w bibliotece."), 5000)

    def set_mode(self, mode: str) -> None:
        """Przełącza tryb Grafika / Wideo (ten sam projekt .shd)."""
        if mode == self.mode:
            return
        video = mode == "video"
        if video:
            self.props.flush()
            self.filters.flush()
            if self.view.crop_item is not None:
                self.view.exit_crop()
            ws = self._ensure_video()
            # etap 15: Tryb Wideo bez doków (biblioteka jest w panelu Wideo) – oś czasu na całą szerokość okna;
            # po powrocie panele wracają z ustawienia „graphics/docks”, nie z chwilowej widoczności
            self._docks_switching = True
            try:
                for d in self._docks():
                    d.hide()
            finally:
                self._docks_switching = False
        else:
            ws = self.video
            if ws is not None and ws.player is not None:
                ws.player.pause()
        self.mode = mode
        if not video:
            self._apply_gfx_docks()
        for a in self._gfx_actions():
            a.setVisible(not video)
        for a in self.video_edit_actions:
            a.setVisible(video)
        self.opts_bar.setVisible(not video)
        self.tools_bar.setVisible(not video)
        self.zoom_label.setVisible(not video)
        self.pos_label.setVisible(not video)
        # Layouty (szablony miniatur) nic nie robią w Trybie Wideo
        li = self.left_tabs.indexOf(self.layouts)
        if video and self.left_tabs.currentIndex() == li:
            self.left_tabs.setCurrentWidget(self.assets)
        self.left_tabs.setTabVisible(li, not video)
        self.assets.set_video_mode(video)
        self.video_menu.menuAction().setVisible(video)
        if getattr(self, "video_export_btn_action", None) is not None:
            self.video_export_btn_action.setVisible(video)
        self.center_stack.setCurrentIndex(1 if video else 0)
        (self.a_mode_video if video else self.a_mode_gfx).setChecked(True)
        if video:
            self.undo_group.setActiveStack(ws.doc.undo_stack if ws.doc else None)
            self.size_label.setText(f"{ws.seq.width} × {ws.seq.height}" if ws.seq else "")
            ws.timeline.setFocus()
        elif self.scene is not None:
            self.undo_group.setActiveStack(self.scene.undo_stack)
            self.size_label.setText(f"{self.scene.aw} × {self.scene.ah}")

    def _wire_scene(self, sc: ArtboardScene):
        self.undo_group.addStack(sc.undo_stack)
        sc.selectionChanged.connect(self._on_selection)
        sc.changed_state.connect(self._on_scene_changed)
        sc.items_rebuilt.connect(self._on_items_rebuilt)
        sc.undo_stack.cleanChanged.connect(lambda _c: self._update_title())

    def _rebuild_tabs(self):
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        for sc in self.project.scenes:
            label = ("★ " if sc.is_master else "") + sc.name
            i = self.tabs.addTab(label)
            self.tabs.setTabToolTip(i, f"{sc.name} – {sc.aw}×{sc.ah}" + (f"\n{tr('Master – źródło wariantów')}" if sc.is_master else ""))
        self.tabs.blockSignals(False)

    def _on_tab(self, idx: int):
        if not self.project or idx < 0 or idx >= len(self.project.scenes):
            return
        self.props.flush()
        self.filters.flush()
        if self.view.crop_item is not None:
            self.view.exit_crop()
        sc = self.project.scenes[idx]
        self.scene = sc
        sc.show_sections = self.a_sections.isChecked()
        sc.show_safe = self.a_safe.isChecked()
        sc.show_grid = self.a_grid.isChecked()
        self.view.setScene(sc)
        self.undo_group.setActiveStack(sc.undo_stack)
        self.layers.set_scene(sc)
        self._on_selection()
        self.size_label.setText(f"{sc.aw} × {sc.ah}")
        QTimer.singleShot(0, self.view.fit_artboard)

    def current_index(self) -> int:
        return self.project.scenes.index(self.scene) if self.project and self.scene in self.project.scenes else 0

    def _sync_publish(self) -> None:
        """„Opublikuj…” widać tylko z zainstalowanym Publikatorem; działa dla projektu w folderze odcinka."""
        from studio_hd.core import publikator as PB
        known = PB.command() is not None
        self.a_publish.setVisible(known)
        self.publish_btn_action.setVisible(known)
        self.a_publish.setEnabled(known and PB.episode_root(self.project) is not None)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._sync_publish()                 # Publikator mógł zostać w międzyczasie uruchomiony pierwszy raz

    def publish(self) -> None:
        from studio_hd.ui.publish import publish
        if publish(self.project, self):
            self.statusBar().showMessage(tr("Otwieranie odcinka w Publikatorze…"), 5000)

    def _update_title(self):
        if not self.project:
            return
        self._sync_publish()
        dirty = "• " if self.project.is_dirty() else ""
        name = Path(self.project.path).stem if self.project.path else self.project.name
        self.setWindowTitle(f"{dirty}{name} – {APP_NAME}")

    def _recent(self) -> list[str]:
        try:
            return json.loads(self.settings.value("recent", "[]") or "[]")
        except ValueError:
            return []

    def _push_recent(self, path: str):
        r = [p for p in self._recent() if p != path]
        r.insert(0, path)
        r = r[:12]
        self.settings.setValue("recent", json.dumps(r))
        modes = self._recent_modes()
        modes[path] = self.mode
        self.settings.setValue("recent_modes", json.dumps({k: v for k, v in modes.items() if k in r}))

    def _recent_modes(self) -> dict[str, str]:
        """Tryb, w którym zapisano / otwarto ostatnie projekty (ikonka na liście okna startowego)."""
        try:
            d = json.loads(self.settings.value("recent_modes", "{}") or "{}")
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self._recent():
            if Path(p).exists():
                self.recent_menu.addAction(Path(p).name, lambda pp=p: self.open_path(pp))
        if not self.recent_menu.actions():
            a = self.recent_menu.addAction(tr("(brak)"))
            a.setEnabled(False)

    def _confirm_discard(self) -> bool:
        if not self.project or not self.project.is_dirty():
            return True
        r = QMessageBox.question(self, tr("Niezapisane zmiany"), tr("Zapisać zmiany w bieżącym projekcie?"),
                                 QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                                 | QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Save:
            return self.save()
        return r == QMessageBox.StandardButton.Discard

    def new_project_dialog(self):
        if not self._confirm_discard():
            return
        dlg = StartDialog(self._recent(), [], self, settings=self.settings, modes=self._recent_modes())
        if dlg.exec() and dlg.action:
            self._handle_start(dlg.action, dlg.payload)

    def open_dialog(self):
        if not self._confirm_discard():
            return
        f, _ = QFileDialog.getOpenFileName(self, tr("Otwórz projekt"), self.settings.value("last_dir", ""), f"Studio-HD (*{EXT})")
        if f:
            self.open_path(f)

    def open_path(self, path: str) -> bool:
        with L.loading(self, tr("Otwieranie projektu"), Path(path).name) as lw:   # etap 34: od razu widoczne
            lw.stage(tr("Wczytywanie pliku projektu…"), 0.05)

            def unpacked(i: int, total: int, _name: str) -> None:
                lw.stage(tr("Rozpakowywanie obrazów: {i} z {n}").format(i=i + 1, n=total),
                         0.05 + 0.2 * (i + 1) / max(1, total))
            try:
                p = Project.load(path, progress=unpacked)
            except Exception as e:
                log.exception("Nie udało się otworzyć projektu %s", path)
                lw.suspend()
                QMessageBox.critical(self, tr("Błąd"), tr("Nie udało się otworzyć projektu") + f":\n{e}")
                return False
            log.info("Otwarto projekt %s (%d artboardów, tryb %s)", path, len(p.scenes), p.mode)
            lw.stage(tr("Przygotowywanie grafik…"), 0.3)
            self.set_project(p)
            self.set_mode(p.mode)                  # tryb, w którym projekt zapisano (etap 13)
        self._push_recent(path)
        if p.media.missing():
            self.relink_project_media()
        self.settings.setValue("last_dir", str(Path(path).parent))
        self.check_obs_episodes()                  # nagranie dołożone do tego projektu w OBS
        return True

    def relink_project_media(self) -> None:
        """Okno odszukiwania plików wideo/audio projektu, których nie ma pod zapisaną ścieżką."""
        if not self.project or not self.project.media.missing():
            return
        L.suspend()                                # okno wczytywania nie zasłania pytania o brakujące pliki
        from studio_hd.ui.relink_dialog import RelinkDialog
        dlg = RelinkDialog(self.project.media, self)
        dlg.exec()
        if dlg.changed:
            self.project.mark_structure_dirty()

    def save(self) -> bool:
        if not self.project:
            return False
        self.props.flush()
        self.filters.flush()
        if not self.project.path:
            return self.save_as()
        self.project.mode = self.mode
        try:
            with Progress(self, tr("Zapisywanie projektu"), cancellable=False) as pr:
                pr.set_label(tr("Zapisuję") + f": {Path(self.project.path).name}")
                self.project.save(progress=pr.callback(lambda n: tr("Zapisuję obrazy") + f": {n}"))
        except Exception as e:
            log.exception("Zapis projektu %s nie powiódł się", self.project.path)
            QMessageBox.critical(self, tr("Błąd zapisu"), str(e))
            return False
        log.info("Zapisano projekt %s", self.project.path)
        self.project.clear_autosave()
        self._push_recent(self.project.path)
        self._update_title()
        self.statusBar().showMessage(tr("Zapisano") + f": {self.project.path}", 4000)
        return True

    def save_as(self) -> bool:
        if not self.project:
            return False
        start = Path(self.settings.value("last_dir", str(Path.home() / "Documents")))
        f, _ = QFileDialog.getSaveFileName(self, tr("Zapisz projekt"), str(start / f"{self.project.name}{EXT}"),
                                           f"Studio-HD (*{EXT})")
        if not f:
            return False
        self.project.path = f if f.endswith(EXT) else f + EXT
        self.project.name = Path(self.project.path).stem
        self.settings.setValue("last_dir", str(Path(f).parent))
        if self.video is not None:                # etap 28: nagrania głosu z folderu tymczasowego obok projektu
            self.video.voice.move_recordings(self.project.path)
        return self.save()

    def _autosave(self):
        if self.project and self.project.is_dirty():
            try:
                self.project.mode = self.mode
                self.project.autosave()
                self.statusBar().showMessage(tr("Autozapis wykonany"), 2000)
            except Exception:
                log.exception("Autozapis nie powiódł się")

    def showEvent(self, e):
        super().showEvent(e)
        if not self._sync_started:              # skan folderów synchronizowanych w tle, gdy okno już widać
            self._sync_started = True
            QTimer.singleShot(1500, self.folder_sync.start)
            from studio_hd.core import obs_bridge as OB
            OB.refresh(OB.load_settings(self.settings))     # skrypt OBS z tej wersji programu i jego ustawienia
            QTimer.singleShot(2000, self, self.check_obs_episodes)
            self._obs_timer.start()

    def closeEvent(self, e):
        if not self._confirm_discard():
            e.ignore()
            return
        self.folder_sync.stop()
        self._obs_timer.stop()
        if self.project:
            self.project.clear_autosave()
        if self.video is not None:
            self.video.close()
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("window_state", self._graphics_state())
        self._closing = True
        e.accept()

    def _graphics_state(self):
        """Stan doków do zapisu – w Trybie Wideo doki są schowane, więc zapisujemy ich widoczność z Grafiki."""
        if self.mode != "video":
            return self.saveState()
        vis = self._gfx_docks_setting()
        self.setUpdatesEnabled(False)
        self._docks_switching = True
        try:
            for d in self._docks():
                d.setVisible(vis[d.objectName()])
            st = self.saveState()
            for d in self._docks():
                d.hide()
        finally:
            self._docks_switching = False
            self.setUpdatesEnabled(True)
        return st

    # ================================================================ scene events
    def _commit(self, label: str = "Zmiana"):
        if self.scene and self.scene.commit(label):
            self._after_commit()

    def _after_commit(self):
        self.layers.rebuild()
        self._update_title()

    def _on_scene_changed(self):
        self._update_title()

    def _on_items_rebuilt(self):
        self.layers.rebuild()
        self._on_selection()

    def _on_selection(self):
        if not self.scene:
            return
        try:
            sel = self.scene.selected()
        except RuntimeError:  # scena niszczona przy zamykaniu aplikacji
            return
        self.props.project_palette = self.project.palette if self.project else []
        self.props.set_context(self.scene, sel)
        self.filters.set_items(sel)
        self.layers.sync_selection()
        if len(sel) > 1:
            groups = {i.props.get("group") or None for i in sel}
            what = tr("Grupa") if len(groups) == 1 and None not in groups else tr("Zaznaczono")
            self.statusBar().showMessage(
                f"{what}: {len(sel)}  •  " + tr("Ctrl/Shift+klik – dodaj/usuń, Alt+klik – element w grupie, "
                                                "narożnik ramki – skaluj, Ctrl+Alt+S – zapisz jako asset"), 6000)
        if sel and all(isinstance(i, ImageItem) for i in sel) and self.right_tabs.currentIndex() == 1:
            pass
        elif not any(isinstance(i, ImageItem) for i in sel) and self.right_tabs.currentIndex() == 1:
            self.right_tabs.setCurrentIndex(0)
        self.view.viewport().update()

    def undo(self):
        self.props.flush()
        self.filters.flush()
        self.undo_group.undo()

    def redo(self):
        self.props.flush()
        self.filters.flush()
        self.undo_group.redo()

    # ================================================================ insert
    def _center_point(self) -> QPointF:
        sc = self.scene
        vc = self.view.mapToScene(self.view.viewport().rect().center())
        if sc and sc.artboard_rect().contains(vc):
            return vc
        return QPointF(sc.aw / 2, sc.ah / 2) if sc else QPointF()

    def add_image_path(self, path: str, at: QPointF | None = None, as_background: bool = False) -> ImageItem | None:
        sc = self.scene
        if not sc:
            return None
        if at is not None and not as_background:
            sec = sc.section_at(at)
            if sec is not None and sec.props["placeholder"]:
                img = sc.fill_placeholder(sec, path)
                sc.commit("Wypełnij placeholder")
                self._after_commit()
                return img
        img = ImageItem.from_file(path, sc.aw * 0.8, sc.ah * 0.8)
        if as_background:
            img.set_geometry(0, 0, sc.aw, sc.ah)
            img.fit_cover()
            img.props["role"] = "background"
            img.setZValue(min([i.zValue() for i in sc.design_items()] + [1]) - 1)
        else:
            c = at or self._center_point()
            img.setPos(c.x() - img.w / 2, c.y() - img.h / 2)
        sc.add(img, commit="Wstaw obraz")
        if as_background:
            sc.normalize_z()
            sc.commit("Kolejność")
        self._after_commit()
        return img

    def insert_asset(self, aid: int, at: QPointF | None = None, as_background: bool = False):
        a = self.lib.get(aid)
        if a is not None and self.mode == "video" and a.kind not in ("palette", "font"):
            # w trybie Wideo obrazy, elementy i style tekstu trafiają na oś czasu jako klipy nakładek
            self.video.insert_asset(aid)
            return
        if a is not None and a.kind == "element":
            self.insert_element(aid, at)
            return
        if a is not None and a.is_media:
            # wideo i audio trafiają na oś czasu trybu Wideo (w miejscu głowicy)
            if self.mode != "video":
                self.set_mode("video")
            self.video.insert_asset(aid)
            return
        if not a or not a.path:
            return
        if a.kind == "background" and at is None and not self.scene.design_items():
            as_background = True
        self.add_image_path(a.path, at, as_background)

    def _on_assets_dropped(self, ids: list, at: QPointF):
        for n, aid in enumerate(ids):
            a = self.lib.get(aid)
            if not a:
                continue
            if a.kind == "palette":
                self._add_palette((a.json or {}).get("colors", []))
            elif a.kind == "textstyle":
                self.apply_text_style_dict(a.json or {})
            elif a.is_media:            # upuszczone na płótno grafiki – wideo trafia tylko na oś czasu
                self.statusBar().showMessage(
                    tr("Wideo i audio są w bibliotece – na oś czasu wstawisz je w trybie Wideo.") + f" ({a.name})", 5000)
            elif a.kind != "font":
                self.insert_asset(aid, at + QPointF(n * 30, n * 30))

    def _on_files_dropped(self, paths: list, at: QPointF):
        ids = self.assets.import_paths(paths)
        for n, aid in enumerate(ids):
            a = self.lib.get(aid)
            if a and a.kind != "font":
                self.insert_asset(aid, at + QPointF(n * 30, n * 30))

    def insert_image_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr("Wstaw obraz"), self.settings.value("img_dir", ""),
                                                "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff)")
        if files:
            self.settings.setValue("img_dir", str(Path(files[0]).parent))
            ids = self.assets.import_paths(files)
            for aid in ids:
                self.insert_asset(aid)

    def insert_text(self, text: str | None = None):
        sc = self.scene
        if not sc:
            return
        props = dict(self.last_text_style)
        if text:
            props["text"] = text
        props["font_size"] = max(40, round(min(sc.aw, sc.ah) * 0.13))
        t = TextItem(props)
        c = self._center_point()
        t.setPos(c.x() - t.w / 2, c.y() - t.h / 2)
        sc.add(t, commit="Dodaj tekst")
        self._after_commit()
        self._edit_text(t)

    def insert_shape(self, kind: str):
        sc = self.scene
        if not sc:
            return
        size = min(sc.aw, sc.ah) * 0.3
        w, h = (size * 1.6, size * 0.5) if kind in ("arrow", "double_arrow", "line") else (size, size)
        s = ShapeItem({"kind": kind, **self.view.shape_defaults}, w, h)
        c = self._center_point()
        s.setPos(c.x() - w / 2, c.y() - h / 2)
        sc.add(s, commit="Dodaj kształt")
        self._after_commit()

    def insert_section(self, role: str):
        sc = self.scene
        if not sc:
            return
        w, h = sc.aw * 0.4, sc.ah * 0.4
        if role == "background":
            s = SectionItem({"role": role, "placeholder": True}, sc.aw, sc.ah)
            s.setPos(0, 0)
        else:
            s = SectionItem({"role": role, "placeholder": role in ("subject", "logo", "decor")}, w, h)
            c = self._center_point()
            s.setPos(c.x() - w / 2, c.y() - h / 2)
        sc.add(s, commit="Dodaj sekcję")
        self._after_commit()

    def insert_emoji(self):
        dlg = EmojiDialog(self)
        if dlg.exec() and dlg.chosen:
            img = qimage_to_pil(render_emoji(dlg.chosen))
            from studio_hd.core.filters import trim_transparent
            aid = self.lib.add_image(trim_transparent(img), f"emoji {dlg.chosen}", kind="icon", tags=["emoji"])
            self.assets.refresh()
            a = self.lib.get(aid)
            sc = self.scene
            it = ImageItem.from_file(a.path, sc.aw * 0.22, sc.ah * 0.22)
            c = self._center_point()
            it.setPos(c.x() - it.w / 2, c.y() - it.h / 2)
            sc.add(it, commit="Wstaw emoji")
            self._after_commit()

    def _edit_text(self, item):
        self.right_tabs.setCurrentIndex(0)
        self.scene.clearSelection()
        item.setSelected(True)
        QTimer.singleShot(0, self.props.focus_text)

    def fill_placeholder_dialog(self, section: SectionItem | None = None):
        sc = self.scene
        if section is None:
            sel = sc.selected() if sc else []
            section = next((i for i in sel if isinstance(i, SectionItem)), None)
        if section is None:
            return
        f, _ = QFileDialog.getOpenFileName(self, tr("Wybierz obraz"), self.settings.value("img_dir", ""),
                                           "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if f:
            ids = self.assets.import_paths([f])
            a = self.lib.get(ids[0]) if ids else None
            path = a.path if a else f
            sc.fill_placeholder(section, path)
            sc.commit("Wypełnij placeholder")
            self._after_commit()

    # ================================================================ edit ops
    def _sel(self) -> list[BaseItem]:
        return self.scene.selected() if self.scene else []

    def copy(self) -> bool:
        """Ctrl+C: zaznaczone obiekty (i ich obraz dla innych programów). False – nic nie trafiło do schowka."""
        sel = self._sel()
        if not sel:
            return False
        raw = json.dumps([i.to_dict() for i in sorted(sel, key=lambda i: i.zValue())]).encode()
        if SCB.put(ITEMS_MIME, raw, self._selection_image(sel)):
            return True
        self.statusBar().showMessage(tr("Nie udało się skopiować – schowek jest zajęty przez inny program. "
                                        "Spróbuj jeszcze raz."), 6000)
        return False

    def _selection_image(self, sel) -> QImage | None:
        try:
            r = QRectF()
            for it in sel:
                r = r.united(it.scene_bounds())
            img = QImage(int(r.width()) + 1, int(r.height()) + 1, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            from PySide6.QtGui import QPainter
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.scene.exporting = True
            self.scene.no_background = True
            hidden = [i for i in self.scene.design_items() if i not in sel and i.isVisible()]
            for i in hidden:
                i.setVisible(False)
            for i in sel:
                i.setSelected(False)
            self.scene.render(p, QRectF(0, 0, img.width(), img.height()), r)
            for i in hidden:
                i.setVisible(True)
            for i in sel:
                i.setSelected(True)
            self.scene.exporting = False
            self.scene.no_background = False
            p.end()
            return img
        except Exception:
            self.scene.exporting = False
            self.scene.no_background = False
            return None

    def cut(self):
        if self.copy():                     # nieudane kopiowanie nie może usunąć obiektów
            self.delete_selected()

    def paste(self):
        sc = self.scene
        if not sc:
            return
        md = QGuiApplication.clipboard().mimeData()
        if md is None:
            return
        if md.hasFormat(ITEMS_MIME):
            data = SCB.read_json(ITEMS_MIME)
            if isinstance(data, list) and data:
                self._paste_dicts(data, offset=24)
            else:                                   # sama zapowiedź danych po nieudanym kopiowaniu
                self.statusBar().showMessage(tr("Nie udało się odczytać schowka – skopiuj jeszcze raz (Ctrl+C)."), 6000)
        elif md.hasImage():
            qimg = QImage(md.imageData())
            if not qimg.isNull():
                aid = self.lib.add_image(qimage_to_pil(qimg), tr("Wklejony obraz"), kind="image", tags=["schowek"])
                self.assets.refresh()
                self.insert_asset(aid)
        elif md.hasUrls():
            self._on_files_dropped([u.toLocalFile() for u in md.urls() if u.isLocalFile()], self._center_point())
        elif md.hasText() and md.text().strip():
            self.insert_text(md.text().strip()[:500])

    def _paste_dicts(self, data: list[dict], offset: float = 24):
        sc = self.scene
        sc.clearSelection()
        groups: dict[str, str] = {}
        z = sc.next_z()
        for n, d in enumerate(data):
            d = copy.deepcopy(d)
            d["x"] += offset
            d["y"] += offset
            d["z"] = z + n
            g = d["props"].get("group")
            if g:
                groups.setdefault(g, new_uid())
                d["props"]["group"] = groups[g]
            it = item_from_dict(d, new_ids=True)
            sc.addItem(it)
            it.setSelected(True)
        sc.commit("Wklej")
        self._after_commit()

    def duplicate(self):
        sel = self._sel()
        if sel:
            self._paste_dicts([i.to_dict() for i in sorted(sel, key=lambda i: i.zValue())], offset=24)

    def delete_selected(self):
        if self.view.crop_item is not None:
            return
        sel = self._sel()
        if not sel:
            return
        self.props.flush()
        self.scene.remove_items(sel)
        self.scene.commit("Usuń")
        self._after_commit()
        self._on_selection()

    def select_all(self):
        if self.scene:
            for it in self.scene.design_items():
                if it.isVisible() and not it.props.get("locked"):
                    it.setSelected(True)

    def toggle_group(self):
        sel = self._sel()
        if not sel:
            return
        if len({i.props.get("group") for i in sel}) == 1 and sel[0].props.get("group"):
            for i in sel:
                i.props["group"] = ""
            msg = tr("Rozgrupowano")
        else:
            if len(sel) < 2:
                return
            g = new_uid()
            for i in sel:
                i.props["group"] = g
            msg = tr("Zgrupowano")
        self.scene.commit("Grupowanie")
        self.statusBar().showMessage(msg, 2000)

    def arrange(self, how: str):
        sc = self.scene
        sel = self._sel()
        if not sc or not sel:
            return
        items = sc.sorted_items()
        sel_set = set(sel)
        if how == "to_front":
            items = [i for i in items if i not in sel_set] + [i for i in items if i in sel_set]
        elif how == "to_back":
            items = [i for i in items if i in sel_set] + [i for i in items if i not in sel_set]
        elif how == "forward":
            for idx in range(len(items) - 2, -1, -1):
                if items[idx] in sel_set and items[idx + 1] not in sel_set:
                    items[idx], items[idx + 1] = items[idx + 1], items[idx]
        elif how == "backward":
            for idx in range(1, len(items)):
                if items[idx] in sel_set and items[idx - 1] not in sel_set:
                    items[idx], items[idx - 1] = items[idx - 1], items[idx]
        for n, it in enumerate(items, start=1):
            it.setZValue(n)
        sc.commit("Kolejność")
        self._after_commit()

    def toggle_lock(self):
        sel = self._sel()
        if not sel:
            return
        state = not all(i.props.get("locked") for i in sel)
        for i in sel:
            i.set_prop("locked", state)
        self.scene.commit("Blokada")
        self._after_commit()
        self._on_selection()

    def flip(self, axis: str):
        sel = self._sel()
        for it in sel:
            if isinstance(it, ImageItem):
                key = "flip_h" if axis == "h" else "flip_v"
                it.set_prop(key, not it.props[key])
            elif isinstance(it, StrokeItem):
                pts = it.props["points"]
                it.props["points"] = [[it.w - x, y] if axis == "h" else [x, it.h - y] for x, y in pts]
                it.update()
            else:
                it.setRotation((-it.rotation()) % 360)
        if sel:
            self.scene.commit("Odbicie")
            self._on_selection()

    def align(self, how: str):
        sel = self._sel()
        sc = self.scene
        if not sel or not sc:
            return
        if len(sel) == 1:
            ref = sc.artboard_rect()
        else:
            ref = QRectF()
            for it in sel:
                ref = ref.united(it.scene_bounds())
        for it in sel:
            b = it.scene_bounds()
            dx = dy = 0.0
            if how == "left":
                dx = ref.left() - b.left()
            elif how == "right":
                dx = ref.right() - b.right()
            elif how == "hcenter":
                dx = ref.center().x() - b.center().x()
            elif how == "top":
                dy = ref.top() - b.top()
            elif how == "bottom":
                dy = ref.bottom() - b.bottom()
            elif how == "vcenter":
                dy = ref.center().y() - b.center().y()
            it.moveBy(dx, dy)
        sc.commit("Wyrównanie")
        self.props.refresh_geometry()

    def distribute(self, axis: str):
        sel = self._sel()
        if len(sel) < 3:
            self.statusBar().showMessage(tr("Zaznacz co najmniej 3 elementy"), 2500)
            return
        key = (lambda i: i.scene_bounds().center().x()) if axis == "h" else (lambda i: i.scene_bounds().center().y())
        items = sorted(sel, key=key)
        first, last = key(items[0]), key(items[-1])
        step = (last - first) / (len(items) - 1)
        for n, it in enumerate(items):
            target = first + step * n
            d = target - key(it)
            it.moveBy(d, 0) if axis == "h" else it.moveBy(0, d)
        self.scene.commit("Rozłożenie")

    def set_role(self, role: str):
        sel = self._sel()
        for it in sel:
            it.set_prop("role", role)
        if sel:
            self.scene.commit("Rola")
            self._after_commit()
            self._on_selection()

    def _on_color_picked(self, c: QColor):
        hexc = c.name()
        push_recent_color(hexc)
        sel = self._sel()
        applied = False
        for it in sel:
            k = it.main_color_key()
            if k:
                if k + "_grad" in it.props:
                    it.props[k + "_grad"] = None
                it.set_prop(k, hexc)
                applied = True
        if applied:
            self.scene.commit("Pipeta")
            self._on_selection()
        QGuiApplication.clipboard().setText(hexc)
        self.statusBar().showMessage(tr("Pobrano kolor") + f" {hexc.upper()} " + tr("(skopiowano do schowka)"), 4000)

    def _add_palette(self, colors: list[str]):
        if not self.project:
            return
        for c in colors:
            push_recent_color(c)
            if c not in self.project.palette:
                self.project.palette.append(c)
        self.project.mark_structure_dirty()
        self._on_selection()
        self.statusBar().showMessage(tr("Dodano kolory do palety projektu") + f": {' '.join(colors)}", 4000)

    # ================================================================ panel actions
    def _panel_action(self, act: str):
        sel = self._sel()
        img = next((i for i in sel if isinstance(i, ImageItem)), None)
        if act in ("to_front", "forward", "backward", "to_back"):
            self.arrange(act)
        elif act == "toggle_group":
            self.toggle_group()
        elif act == "duplicate":
            self.duplicate()
        elif act == "delete":
            self.delete_selected()
        elif act == "crop" and img:
            self.view.enter_crop(img)
        elif act == "fit_cover" and img:
            img.fit_cover()
            self._commit("Wypełnij ramkę")
        elif act == "reset_crop" and img:
            img.reset_crop()
            self._commit("Resetuj kadr")
            self.props.refresh_geometry()
        elif act == "remove_bg":
            self.remove_bg_selected()
        elif act == "magnifier":
            self.magnifier()
        elif act == "extract_palette":
            self.extract_palette_selected()
        elif act == "replace_image" and img:
            self.replace_image(img)
        elif act == "quick_gray" and img:
            fl = list(img.props["filters"])
            if any(f["type"] == "grayscale" for f in fl):
                fl = [f for f in fl if f["type"] != "grayscale"]
            else:
                fl.append(default_filter("grayscale"))
            img.set_prop("filters", fl)
            self._commit("Wyszarzenie")
            self.filters.set_items(sel)
        elif act == "fill_placeholder":
            self.fill_placeholder_dialog()
        elif act == "generate_variants":
            self.generate_variants()
        elif act == "regenerate_variant":
            self.regenerate_variant()
        elif act == "feed_preview":
            self.feed_preview()
        elif act == "save_layout":
            self.save_as_layout()
        elif act == "artboard_changed":
            self._rebuild_tabs()
            self.tabs.setCurrentIndex(self.current_index())
            self.size_label.setText(f"{self.scene.aw} × {self.scene.ah}")
            self.view.fit_artboard()

    def replace_image(self, img: ImageItem):
        f, _ = QFileDialog.getOpenFileName(self, tr("Zamień obraz"), self.settings.value("img_dir", ""),
                                           "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not f:
            return
        ids = self.assets.import_paths([f])
        a = self.lib.get(ids[0]) if ids else None
        img.props["src"] = img.props["original_src"] = a.path if a else f
        img.fit_cover()
        img.set_prop("src", img.props["src"])
        self._commit("Zamień obraz")

    def magnifier(self):
        sel = self._sel()
        img = next((i for i in sel if isinstance(i, ImageItem)), None)
        if not img:
            self.statusBar().showMessage(tr("Zaznacz obraz, aby utworzyć lupę"), 3000)
            return
        d = img.to_dict()
        lens = item_from_dict(d, new_ids=True)
        size = min(img.w, img.h) * 0.42
        cx, cy = img.w / 2, img.h / 2
        c = img.content_rect()
        # nowa ramka: kwadrat wokół środka, treść powiększona 2x względem środka ramki
        lens._set_size_raw(size, size)
        lens.setTransformOriginPoint(size / 2, size / 2)
        zoom = 2.0
        nc = QRectF((c.x() - cx) * zoom + size / 2, (c.y() - cy) * zoom + size / 2, c.width() * zoom, c.height() * zoom)
        lens.set_content_rect(nc)
        lens.props.update({"mask": "ellipse", "border_width": max(4.0, size * 0.03), "border_color": "#ffffff",
                           "shadow": True, "shadow_blur": 16, "name": tr("Lupa"), "role": "decor", "outline_width": 0})
        center_scene = img.mapToScene(QPointF(img.w * 0.72, img.h * 0.3))
        lens.setPos(center_scene.x() - size / 2, center_scene.y() - size / 2)
        lens.setZValue(self.scene.next_z())
        self.scene.addItem(lens)
        self.scene.clearSelection()
        lens.setSelected(True)
        self.scene.commit("Lupa")
        self._after_commit()
        self.statusBar().showMessage(tr("Lupa gotowa – dwuklik, aby przesunąć powiększony fragment."), 5000)

    def extract_palette_selected(self):
        img = next((i for i in self._sel() if isinstance(i, ImageItem)), None)
        if not img:
            return
        cols = extract_palette(load_source(img.props["src"]), 6)
        self._add_palette(cols)

    # ---------------------------------------------------------------- background removal
    def _ensure_rembg(self) -> bool:
        if bg_removal.is_available():
            return True
        QMessageBox.information(
            self, tr("Usuwanie tła (AI)"),
            tr("Moduł AI nie jest zainstalowany. Zainstaluj go poleceniem:") + f"\n\n{bg_removal.INSTALL_CMD}\n\n" +
            tr("Model (~170 MB) zostanie pobrany przy pierwszym użyciu. Potem uruchom ponownie Studio-HD."))
        return False

    def _run_bg(self, path: str, on_done):
        if not self._ensure_rembg():
            return
        prog = QProgressDialog(tr("Usuwam tło… (pierwsze uruchomienie pobiera model)"), None, 0, 0, self)
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        prog.setMinimumDuration(0)
        prog.show()
        th = QThread(self)
        w = _BgWorker(path)
        w.moveToThread(th)
        th.started.connect(w.run)

        def finished(img, src):
            prog.close()
            on_done(img, src)
            th.quit()

        def failed(msg):
            prog.close()
            QMessageBox.warning(self, tr("Usuwanie tła"), msg)
            th.quit()

        w.done.connect(finished)
        w.failed.connect(failed)
        th.finished.connect(lambda: self._threads.remove((th, w)) if (th, w) in self._threads else None)
        self._threads.append((th, w))
        th.start()

    def remove_bg_selected(self):
        img = next((i for i in self._sel() if isinstance(i, ImageItem)), None)
        if not img:
            self.statusBar().showMessage(tr("Zaznacz obraz"), 3000)
            return
        uid = img.uid
        sc = self.scene

        def done(pil, _src):
            aid = self.lib.add_image(pil, Path(img.props["src"]).stem + " (wycięty)", kind="cutout", tags=["wycięte"])
            self.assets.refresh()
            target = sc.item_by_uid(uid)
            if target:
                a = self.lib.get(aid)
                target.set_prop("src", a.path)
                sc.commit("Usuń tło")
                self._on_selection()
        self._run_bg(img.props["src"], done)

    def remove_bg_asset(self, aid: int):
        a = self.lib.get(aid)
        if not a:
            return

        def done(pil, _src):
            self.lib.add_image(pil, a.name + " (wycięty)", kind="cutout", tags=a.tags + ["wycięte"], collection=a.collection)
            self.assets.refresh()
            self.statusBar().showMessage(tr("Dodano wycięty obraz do biblioteki"), 4000)
        self._run_bg(a.path, done)

    # ---------------------------------------------------------------- elements (zapisane zestawy obiektów)
    def save_selection_as_asset(self):
        """Zapisuje zaznaczone obiekty (np. grupę) w bibliotece jako jeden asset typu „element”."""
        sel = self._sel()
        if not sel or not self.scene:
            self.statusBar().showMessage(tr("Zaznacz elementy, które chcesz zapisać jako asset"), 4000)
            return None
        self.props.flush()
        default = next((i.props.get("text", "") for i in sel if isinstance(i, TextItem)), "")
        default = " ".join(default.replace("[", "").replace("]", "").split())[:40] or tr("Element")
        groups = {i.props.get("group") or None for i in sel}
        can_group = len(sel) > 1 and not (len(groups) == 1 and None not in groups)
        dlg = SaveElementDialog(default, self.lib.collections(), self.assets.coll.currentData() or "", len(sel),
                                can_group, self)
        if not dlg.exec():
            return None
        name, coll, tags, group_now = dlg.values()
        with Progress(self, tr("Zapisywanie elementu"), cancellable=False) as pr:
            pr.set_label(tr("Kopiuję obrazy do biblioteki…"))
            data = build_element(sel, store_file=self.lib.store_file)
            img = self._selection_image(sel)
            thumb = qimage_to_pil(img) if img is not None else None
            aid = self.lib.add_element(name, data, thumb, tags=tags, collection=coll)
        if group_now:
            g = new_uid()
            for i in sel:
                i.props["group"] = g
            self.scene.commit("Grupowanie")
        self.assets.refresh_collections()
        self.assets.refresh()
        self.statusBar().showMessage(tr("Zapisano w bibliotece jako element") + f": {name}", 5000)
        return aid

    def insert_element(self, aid: int, at: QPointF | None = None):
        a = self.lib.get(aid)
        sc = self.scene
        if not a or not sc:
            return []
        c = at if at is not None else self._center_point()
        items = instantiate_element(a.json or {}, c, sc.aw * 0.9, sc.ah * 0.9, z0=sc.next_z())
        if not items:
            return []
        sc.clearSelection()
        for it in items:
            sc.addItem(it)
            it.setSelected(True)
        sc.commit("Wstaw element")
        self._after_commit()
        self._on_selection()
        missing = [Path(i.props["src"]).name for i in items if isinstance(i, ImageItem) and not Path(i.props["src"]).exists()]
        if missing:
            self.statusBar().showMessage(tr("Brakuje plików obrazów") + ": " + ", ".join(missing[:3]), 6000)
        return items

    # ---------------------------------------------------------------- fonts
    def import_fonts(self):
        """Importuje czcionki do biblioteki; jeśli zaznaczony jest tekst, od razu nadaje mu pierwszą z nich."""
        fams = self.assets.import_fonts_dialog()
        if fams and any(isinstance(i, TextItem) for i in self._sel()):
            self.apply_font_family(fams[0])

    def apply_font_family(self, family: str):
        texts = [i for i in self._sel() if isinstance(i, TextItem)]
        if not texts:
            self.statusBar().showMessage(tr("Zaznacz tekst, aby użyć czcionki") + f": {family}", 4000)
            return
        for t in texts:
            t.set_prop("font_family", family)
        self._commit("Czcionka")
        self._on_selection()
        self.statusBar().showMessage(tr("Czcionka") + f": {family}", 3000)

    # ---------------------------------------------------------------- text styles
    def save_text_style(self):
        t = next((i for i in self._sel() if isinstance(i, TextItem)), None)
        if not t:
            return
        name, ok = QInputDialog.getText(self, tr("Zapisz styl tekstu"), tr("Nazwa stylu:"))
        if ok and name.strip():
            style = {k: t.props[k] for k in STYLE_KEYS if k in t.props}
            self.lib.add_data(name.strip(), "textstyle", style, tags=["styl"])
            self.assets.refresh()
            self.props.text_styles = list(BUILTIN_TEXT_STYLES) + [a.name for a in self.lib.search(kind="textstyle")]
            self._on_selection()

    def apply_text_style_name(self, name: str):
        if name in BUILTIN_TEXT_STYLES:
            self.apply_text_style_dict(BUILTIN_TEXT_STYLES[name])
            return
        for a in self.lib.search(kind="textstyle"):
            if a.name == name:
                self.apply_text_style_dict(a.json or {})
                return

    def apply_text_style_dict(self, style: dict):
        texts = [i for i in self._sel() if isinstance(i, TextItem)]
        if not texts:
            self.last_text_style = dict(style)
            self.view.text_defaults = dict(style)
            self.statusBar().showMessage(tr("Styl ustawiony dla nowych napisów"), 3000)
            return
        for t in texts:
            size = t.props["font_size"]
            for k in STYLE_GRAD_KEYS:  # styl bez gradientu = kolory jednolite
                t.props[k] = None
            for k, v in style.items():
                if k in t.props and k != "font_size":
                    t.props[k] = copy.deepcopy(v)
            t.props["font_size"] = size
            t.set_prop("text", t.props["text"])
        self.last_text_style = {k: v for k, v in style.items() if k != "font_size"}
        self._commit("Styl tekstu")
        self._on_selection()

    # ================================================================ layouts & formats
    def apply_layout(self, layout: dict, mode: str):
        if mode == "new":
            if not self._confirm_discard():
                return
            self.set_project(Project(tr(layout["name"]), [layout_to_artboard(layout)]))
            return
        sc = self.scene
        if not sc:
            return
        ab = layout_to_artboard(layout)
        if mode == "replace":
            if sc.design_items() and QMessageBox.question(
                    self, tr("Zastosuj layout"), tr("Zastąpić zawartość bieżącego artboardu layoutem?")) != QMessageBox.StandardButton.Yes:
                return
            from studio_hd.canvas.scene import SnapshotCommand
            before = sc.snapshot()
            state = copy.deepcopy(before)
            state.update({"w": ab["w"], "h": ab["h"], "format": ab["format"], "bg_color": ab["bg_color"],
                          "items": ab["items"]})
            sc.restore(state)
            sc.undo_stack.push(SnapshotCommand(sc, before, sc.snapshot(), tr("Layout")))
        else:
            offset_z = sc.next_z()
            sx, sy = sc.aw / ab["w"], sc.ah / ab["h"]
            s = min(sx, sy)
            for d in ab["items"]:
                it = item_from_dict(d, new_ids=True)
                c = it.mapToScene(QPointF(it.w / 2, it.h / 2))
                it.scale_uniform(s)
                it.setPos(c.x() * sx - it.w / 2, c.y() * sy - it.h / 2)
                it.setZValue(offset_z + d.get("z", 0))
                sc.addItem(it)
            sc.commit("Dodaj layout")
        self._rebuild_tabs()
        self.tabs.setCurrentIndex(self.current_index())
        self.layers.rebuild()
        self.view.fit_artboard()

    def save_as_layout(self):
        if not self.scene:
            return
        self.props.flush()
        name, ok = QInputDialog.getText(self, tr("Zapisz jako layout"), tr("Nazwa layoutu:"), text=self.scene.name)
        if not ok or not name.strip():
            return
        keep = QMessageBox.question(self, tr("Zapisz jako layout"),
                                    tr("Zachować w layoucie obrazy? (Nie = zostaną tylko sekcje, teksty i kształty)")) \
            == QMessageBox.StandardButton.Yes
        save_user_layout(name.strip(), self.scene.snapshot(), keep_assets=keep)
        from studio_hd.ui import layouts_gallery
        layouts_gallery._thumb_cache.clear()
        self.layouts.refresh()
        self.left_tabs.setCurrentWidget(self.layouts)
        self.statusBar().showMessage(tr("Layout zapisany"), 3000)

    def generate_variants(self):
        if not self.project:
            return
        self.props.flush()
        existing = [s.format_key for s in self.project.scenes if not s.is_master]
        dlg = VariantsDialog(existing, self)
        if not dlg.exec():
            return
        self._make_variants(dlg.selected())

    def _make_variants(self, keys: list[str]) -> None:
        """Przelicza Mastera na formaty ``keys`` – istniejący wariant formatu jest przeliczany (z cofaniem)."""
        self.props.flush()
        master = self.project.master
        existing = {s.format_key: s for s in self.project.scenes if not s.is_master}
        last = None
        pr = Progress(self, tr("Generowanie wariantów"), len(keys), cancellable=False)
        for k in keys:
            pr.step(tr(FORMATS[k].name))
            data = reformat_artboard(master.snapshot(), FORMATS[k])
            if k in existing:
                sc = existing[k]
                data["uid"] = sc.uid
                data["name"] = sc.name
                before = sc.snapshot()
                sc.restore(data)
                from studio_hd.canvas.scene import SnapshotCommand
                sc.undo_stack.push(SnapshotCommand(sc, before, sc.snapshot(), tr("Przelicz z Mastera")))
                last = sc
            else:
                sc = self.project.add_scene(data)
                self._wire_scene(sc)
                last = sc
        pr.close()
        if keys:
            self.project.mark_structure_dirty()
            self._rebuild_tabs()
            self.tabs.setCurrentIndex(self.project.scenes.index(last))
            self.a_safe.setChecked(True)
            self.statusBar().showMessage(tr("Wygenerowano warianty") + f": {len(keys)}. " +
                                         tr("Sprawdź strefy bezpieczne i popraw szczegóły."), 6000)

    def regenerate_variant(self):
        sc = self.scene
        if not sc or not self.project:
            return
        if sc.is_master:
            self.statusBar().showMessage(tr("To jest Master – wybierz zakładkę wariantu"), 3000)
            return
        if QMessageBox.question(self, tr("Przelicz z Mastera"),
                                tr("Zastąpić zawartość tego wariantu przeliczoną wersją Mastera? (Można cofnąć)")) \
                != QMessageBox.StandardButton.Yes:
            return
        fmt = get_format(sc.format_key, sc.aw, sc.ah)
        data = reformat_artboard(self.project.master.snapshot(), fmt)
        data.update({"uid": sc.uid, "name": sc.name})
        before = sc.snapshot()
        sc.restore(data)
        from studio_hd.canvas.scene import SnapshotCommand
        sc.undo_stack.push(SnapshotCommand(sc, before, sc.snapshot(), tr("Przelicz z Mastera")))
        self.layers.rebuild()

    def set_master(self):
        if not self.project or not self.scene:
            return
        for s in self.project.scenes:
            s.is_master = s is self.scene
        self.project.mark_structure_dirty()
        self._rebuild_tabs()
        self.tabs.setCurrentIndex(self.current_index())

    def _tab_menu(self, pos):
        idx = self.tabs.tabAt(pos)
        if idx < 0:
            return
        self.tabs.setCurrentIndex(idx)
        m = QMenu(self)
        m.addAction(tr("Zmień nazwę…"), self._rename_artboard)
        m.addAction(self.a_new_artboard)
        m.addAction(icon("duplicate"), tr("Duplikuj artboard"), self._duplicate_artboard)
        m.addAction(self.a_set_master)
        m.addAction(self.a_regen)
        m.addSeparator()
        m.addAction(icon("trash", "#ff6b6b"), tr("Usuń artboard"), self._delete_artboard)
        m.exec(self.tabs.mapToGlobal(pos))

    def _rename_artboard(self):
        name, ok = QInputDialog.getText(self, tr("Zmień nazwę"), tr("Nazwa artboardu:"), text=self.scene.name)
        if ok and name.strip():
            self.scene.name = name.strip()
            self.project.mark_structure_dirty()
            self._rebuild_tabs()
            self.tabs.setCurrentIndex(self.current_index())

    def _duplicate_artboard(self, name: str | None = None):
        self.props.flush()
        d = self.scene.snapshot()
        d["uid"] = new_uid()
        d["name"] = (name or "").strip() or d["name"] + " " + tr("(kopia)")
        d["is_master"] = False
        self._add_artboard(d)

    def _add_artboard(self, data: dict):
        """Dodaje artboard na końcu projektu i przechodzi na jego zakładkę (poza historią cofania – jak duplikat)."""
        sc = self.project.add_scene(data)
        self._wire_scene(sc)
        self.project.mark_structure_dirty()
        self._rebuild_tabs()
        self.tabs.setCurrentIndex(len(self.project.scenes) - 1)
        return sc

    def new_artboard(self, run: bool = True):
        """„+” obok zakładek: okno „Nowa grafika” (pusta / wariant z Mastera / kopia bieżącej / z layoutu).
        ``run=False`` – zwraca okno bez ``exec`` (testy)."""
        if not self.project:
            return None
        self.props.flush()
        dlg = NewArtboardDialog(self.project, self.scene, self, settings=self.settings)
        if not run:
            return dlg
        if dlg.exec():
            self.apply_new_artboard(dlg.choice())
        return None

    def apply_new_artboard(self, choice: tuple):
        """Wykonuje wybór z okna „Nowa grafika” (``NewArtboardDialog.choice()``)."""
        if not self.project or not choice:
            return None
        kind = choice[0]
        if kind == "variants":
            if choice[1]:
                self._make_variants(list(choice[1]))
            return self.scene
        if kind == "duplicate":
            if self.scene is not None:
                self._duplicate_artboard(choice[1] if len(choice) > 1 else None)
            return self.scene
        if kind == "layout":
            lt = choice[1]
            if not lt:
                return None
            d = layout_to_artboard(lt, name=self.project.unique_scene_name(tr(lt["name"])), master=False)
            sc = self._add_artboard(d)
        else:
            _k, key, w, h, name, bg, *rest = choice           # 7. element: True = zacznij od layoutu bazowego
            from studio_hd.ui.new_artboard_dialog import format_name
            name = name or self.project.unique_scene_name(format_name(key, w, h))
            d = base_artboard(self.settings, key, w, h, name=name) if rest and rest[0] else None
            sc = self._add_artboard(d or new_artboard_data(key, w, h, name=name, bg=bg))
        self.layers.rebuild()
        self.statusBar().showMessage(tr("Dodano grafikę") + f": {sc.name}", 3000)
        return sc

    def _delete_artboard(self):
        if len(self.project.scenes) <= 1:
            return
        if QMessageBox.question(self, tr("Usuń artboard"), tr("Usunąć ten artboard?")) != QMessageBox.StandardButton.Yes:
            return
        sc = self.scene
        self.undo_group.removeStack(sc.undo_stack)
        self.project.remove_scene(sc)
        self.project.mark_structure_dirty()
        self._rebuild_tabs()
        self.tabs.setCurrentIndex(0)
        self._on_tab(0)

    # ================================================================ export & preview
    def _thumbs_dir(self) -> str | None:
        """Folder „Miniatury” odcinka (szablon folderów) albo None."""
        from studio_hd.core.folder_templates import project_dir
        return project_dir(self.project, "thumbs")

    def export_dialog(self):
        if not self.project:
            return
        self.props.flush()
        self.filters.flush()
        thumbs = self._thumbs_dir()
        dlg = ExportDialog(self.project.scenes, self.scene, self.project.name,
                           thumbs or self.settings.value("export_dir", ""), self)
        if not dlg.exec():
            return
        o = dlg.options()
        if not thumbs:                      # folder odcinka nie zastępuje ostatniego folderu innych projektów
            self.settings.setValue("export_dir", o["dir"])
        results = []
        with Progress(self, tr("Eksport"), len(o["scenes"]), show_now=True) as pr:
            for n, sc in enumerate(o["scenes"], start=1):
                name = build_name(o["pattern"], self.project.name, sc.name, sc.format_key, sc.aw, sc.ah, n)
                if not pr.step(tr("Eksportuję") + f": {name}.{o['fmt']}"):
                    break
                r = export_scene(sc, str(Path(o["dir"]) / f"{name}.{o['fmt']}"), o["fmt"], o["quality"], o["scale"],
                                 o["max_bytes"])
                results.append(r)
            cancelled = pr.cancelled
        if cancelled:
            self.statusBar().showMessage(tr("Eksport przerwany") + f" ({len(results)}/{len(o['scenes'])})", 5000)
        msg = "\n".join(f"✔ {Path(r.path).name} – {r.size / 1024:.0f} KB" + (f" ({tr(r.note)})" if r.note else "") for r in results)
        box = QMessageBox(self)
        box.setWindowTitle(tr("Eksport zakończony"))
        box.setText(msg or tr("Nic nie wybrano"))
        open_btn = box.addButton(tr("Otwórz folder"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() is open_btn:
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl.fromLocalFile(o["dir"]))

    def quick_export(self):
        if not self.scene:
            return
        start = self._thumbs_dir() or self.settings.value("export_dir", str(Path.home()))
        f, _ = QFileDialog.getSaveFileName(self, tr("Eksport PNG"), str(Path(start) /
                                                                     f"{self.project.name}_{self.scene.name}.png"), "PNG (*.png)")
        if f:
            r = export_scene(self.scene, f, "png")
            self.statusBar().showMessage(tr("Zapisano") + f": {r.path} ({r.size / 1024:.0f} KB)", 5000)

    def feed_preview(self):
        if not self.scene:
            return
        self.props.flush()
        img = self.scene.render_image(1.0)
        FeedPreviewDialog(img, self.scene.format_key, self).exec()

    # ================================================================ view toggles
    def _toggle_sections(self, on: bool):
        if self.scene:
            self.scene.show_sections = on
            self.scene.update()

    def _toggle_safe(self, on: bool):
        if self.scene:
            self.scene.show_safe = on
            self.scene.update()

    def _toggle_grid(self, on: bool):
        if self.scene:
            self.scene.show_grid = on
            self.scene.update()

    def _toggle_snap(self, on: bool):
        self.view.snap_enabled = on
        self.settings.setValue("snap", on)

    def _toggle_rulers(self, on: bool):
        self.canvas.set_rulers_visible(on)
        self.settings.setValue("rulers", on)

    def _on_zoom(self, z: float):
        self.zoom_label.setText(f"{z * 100:.0f}%")
        if hasattr(self, "zoom_combo") and not self.zoom_combo.lineEdit().hasFocus():
            self.zoom_combo.setEditText(f"{z * 100:.0f}%")

    def _zoom_from_combo(self):
        try:
            v = float(self.zoom_combo.currentText().replace("%", "").strip()) / 100
            self.view.set_zoom(v)
        except ValueError:
            pass

    # ================================================================ context menu
    def _canvas_menu(self, gpos, item):
        m = QMenu(self)
        sel = self._sel()
        if sel:
            m.addAction(self.a_cut)
            m.addAction(self.a_copy)
        m.addAction(self.a_paste)
        if sel:
            m.addAction(self.a_dup)
            m.addAction(self.a_del)
            m.addSeparator()
            for a in (self.a_front, self.a_fwd, self.a_bwd, self.a_back):
                m.addAction(a)
            m.addSeparator()
            m.addAction(self.a_group)
            m.addAction(self.a_save_element)
            m.addAction(self.a_lock)
            rm = m.addMenu(tr("Nadaj rolę"))
            for k, (label, _c) in ROLES.items():
                rm.addAction(tr(label), lambda kk=k: self.set_role(kk))
            if any(isinstance(i, ImageItem) for i in sel):
                m.addSeparator()
                m.addAction(icon("crop"), tr("Kadruj"), lambda: self._panel_action("crop"))
                m.addAction(icon("scissors"), tr("Usuń tło (AI)"), self.remove_bg_selected)
                m.addAction(icon("magnifier"), tr("Lupa"), self.magnifier)
                m.addAction(tr("Ustaw jako tło"), self._make_background)
            if any(isinstance(i, SectionItem) for i in sel):
                m.addAction(icon("image"), tr("Wstaw obraz do sekcji…"), self.fill_placeholder_dialog)
        else:
            ins = m.addMenu(tr("Wstaw"))
            ins.addAction(self.a_img)
            ins.addAction(self.a_text)
            ins.addAction(self.a_emoji)
            m.addAction(self.a_all)
        m.exec(gpos.toPoint())

    def _make_background(self):
        img = next((i for i in self._sel() if isinstance(i, ImageItem)), None)
        sc = self.scene
        if not img:
            return
        img.set_geometry(0, 0, sc.aw, sc.ah, 0)
        img.fit_cover()
        img.props["role"] = "background"
        img.setZValue(min(i.zValue() for i in sc.design_items()) - 1)
        sc.normalize_z()
        sc.commit("Ustaw jako tło")
        self._after_commit()
        self._on_selection()

    # ================================================================ misc dialogs
    def settings_dialog(self, page: str | None = None, focus=None):
        """Okno Ustawień (etap 17): Zastosuj / OK wołają ``apply_settings_now``."""
        dlg = SettingsDialog(self.settings, self)
        if page:
            dlg.show_page(page, focus)
        dlg.exec()

    def apply_settings_now(self) -> None:
        """Ustawienia zapisane w QSettings → motyw, płótno, autozapis, Tryb Wideo (bez restartu)."""
        from studio_hd.ui.theme import apply_from_settings
        apply_from_settings(QApplication.instance(), self.settings)
        self._apply_settings()
        self.check_obs_episodes()                   # folder odcinków z OBS mógł się zmienić
        if self.video is not None:                  # pliki podglądowe, schemat skrótów, długość przejścia
            self.video.apply_video_settings()

    def show_shortcuts(self, page: str | None = None):
        """F1: pomoc – skróty trybu Grafika i Trybu Wideo (wszystkie schematy), pierwsze kroki w Trybie Wideo."""
        from studio_hd.ui.help_dialog import HelpDialog
        from studio_hd.ui.video import keymap as KM
        scheme = KM.find(self.settings)
        page = page or ("video" if self.mode == "video" else "graphics")
        HelpDialog(SHORTCUTS_HELP, scheme, page, self).exec()

    def open_logs_folder(self):
        from studio_hd.diagnostics import logs_dir, open_folder
        open_folder(logs_dir())

    def report_problem(self):
        """Pomoc → „Zgłoś problem…”: formularz na stronie z wersją, systemem i końcówką logu (bez kodu błędu)."""
        from studio_hd.report_link import open_report
        opened, cut = open_report(None)
        if not opened:
            self.statusBar().showMessage(tr("Nie udało się otworzyć przeglądarki – link do formularza zgłoszenia "
                                            "skopiowano do schowka."), 8000)
        elif cut:
            self.statusBar().showMessage(tr("Pełny raport skopiowano do schowka – możesz go wkleić w opis "
                                            "zgłoszenia."), 8000)

    # ------------------------------------------------------------ aktualizacje
    def auto_check_updates(self):
        """Start programu: sprawdzenie w tle, najwyżej raz na dobę."""
        if U.auto_due(self.settings):
            self.updates.check(manual=False)

    def check_updates(self):
        """Pomoc → „Sprawdź aktualizacje…”: wynik zawsze w oknie (także „masz najnowszą wersję” i błąd)."""
        self.statusBar().showMessage(tr("Sprawdzanie aktualizacji…"), 10000)
        self.updates.check(manual=True)

    def _update_found(self, rel, manual: bool):
        modal = QApplication.activeModalWidget()
        start = modal if isinstance(modal, StartDialog) else None       # okno powitalne – pokazujemy nad nim
        if not manual:
            U.mark_checked(self.settings)
            if not U.should_notify(rel, self.settings, manual=False) or self._update_dialog_shown:
                return
            if (modal is not None and start is None) or L.current() is not None:
                # np. okno eksportu albo otwieranie projektu – zapytamy, gdy się skończy
                QTimer.singleShot(3000, self, lambda: self._update_found(rel, False))
                return
        self.statusBar().clearMessage()
        self._update_dialog_shown = True
        dlg = UpdateDialog(rel, start or self)
        dlg.exec()
        if dlg.choice == "skip":
            U.skip_version(self.settings, rel.version)
        elif dlg.choice == "install":
            self._install_update(rel, dlg.installer, start)

    def _install_update(self, rel, installer: Path, start: StartDialog | None):
        """Zamyka program; instalator uruchomi ``launch.py`` po jego zakończeniu."""
        try:
            U.schedule_install(rel, installer)
        except OSError as e:
            log.exception("Zlecenie aktualizacji")
            QMessageBox.critical(self, tr("Błąd"), str(e))
            return
        if start is not None:
            start.reject()                     # przed pokazaniem okna głównego zamknięcie powitalnego kończy program
        if self.isVisible() and not self.close():               # „Anuluj” w pytaniu o niezapisany projekt
            U.cancel_install()
            self.statusBar().showMessage(tr("Aktualizacja {v} jest pobrana – dokończysz ją przez Pomoc → „Sprawdź "
                                            "aktualizacje…”.").format(v=rel.version), 10000)

    def _update_none(self, rel, manual: bool):
        if not manual:
            U.mark_checked(self.settings)
            return
        self.statusBar().clearMessage()
        QMessageBox.information(self, tr("Aktualizacje"), tr("Masz najnowszą wersję {app} ({v}).").format(
            app=APP_NAME, v=__version__))

    def _update_failed(self, err: str, manual: bool):
        if not manual:                              # bez sieci przy starcie – spróbujemy przy następnym
            return
        self.statusBar().clearMessage()
        box = QMessageBox(QMessageBox.Icon.Warning, tr("Aktualizacje"),
                          tr("Nie udało się sprawdzić aktualizacji ({err}). Sprawdź połączenie z internetem "
                             "albo zajrzyj na stronę wydań.").format(err=err), parent=self)
        page = box.addButton(tr("Otwórz stronę wydań"), QMessageBox.ButtonRole.ActionRole)
        set_tip(page, "Otwórz stronę wydań")
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is page:
            QDesktopServices.openUrl(QUrl(U.RELEASES_URL))

    def about(self):
        from studio_hd.ui.help_dialog import AboutDialog
        AboutDialog(str(self.lib.root), _logs_path(), self).exec()


def _logs_path() -> str:
    from studio_hd.diagnostics import logs_dir
    return str(logs_dir())


__all__ = ["MainWindow", "work_dir", "QWidgetAction", "pil_to_qimage"]
