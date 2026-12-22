"""Okno „Nowa grafika” (etap 23): pusta grafika, wariant z Mastera, kopia bieżącej albo grafika z layoutu."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QTabWidget, QVBoxLayout,
                               QWidget)

from studio_hd.core.base_layout import base_layout
from studio_hd.core.formats import FORMATS, get_format
from studio_hd.i18n import tr
from studio_hd.ui.dialogs import FormatPicker, VariantsList
from studio_hd.ui.icons import icon
from studio_hd.ui.layouts_gallery import LayoutsGallery
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import ColorButton, hint

MODE_KEY = "artboard/new_mode"
MODES = ("blank", "variants", "duplicate", "layout")
DEFAULT_MODE = "blank"
THUMB = 300                       # dłuższy bok miniatury bieżącej grafiki (karta „Kopia bieżącej”)


def last_mode(settings) -> str:
    """Ostatnio wybrana karta okna (``artboard/new_mode``), domyślnie „Pusta”."""
    v = str(settings.value(MODE_KEY, DEFAULT_MODE)) if settings is not None else DEFAULT_MODE
    return v if v in MODES else DEFAULT_MODE


def format_name(key: str, w: int, h: int) -> str:
    """Domyślna nazwa pustej grafiki: nazwa formatu albo „Własny 800×600”."""
    if key in FORMATS:
        return tr(FORMATS[key].name)
    return f"{tr('Własny')} {w}×{h}"


class NewArtboardDialog(QDialog):
    """Wybór sposobu dodania artboardu. Wynik – ``choice()``:

    ``("blank", fmt_key, w, h, name, bg[, True])`` (True = od layoutu bazowego) / ``("variants", keys)`` / ``("duplicate", name)`` / ``("layout", layout)``.
    """

    LABELS = {"blank": "Utwórz", "variants": "Generuj", "duplicate": "Duplikuj", "layout": "Utwórz z layoutu"}

    def __init__(self, project, scene, parent=None, settings=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Nowa grafika"))
        self.project = project
        self.scene = scene
        self.settings = settings if settings is not None else getattr(parent, "settings", None)
        self._auto_name = ""
        self._picked_layout = None
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.pages: dict[str, QWidget] = {}
        for key, ic, label, make in (("blank", "new", "Pusta", self._blank_page),
                                     ("variants", "formats", "Wariant z Mastera", self._variants_page),
                                     ("duplicate", "duplicate", "Kopia bieżącej", self._duplicate_page),
                                     ("layout", "layout", "Z layoutu", self._layout_page)):
            pg = make()
            self.pages[key] = pg
            self.tabs.addTab(pg, icon(ic), tr(label))
        lay.addWidget(self.tabs, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setObjectName("Primary")
        set_tip(self.ok, "Dodaj grafikę do projektu")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.tabs.currentChanged.connect(lambda _i: self._update_ok())
        self.set_mode(last_mode(self.settings))
        self.resize(960, 680)

    # ------------------------------------------------------------ karty
    def _blank_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setMaximumWidth(360)
        set_tip(self.name, "Nazwa nowej grafiki")
        self.name.textEdited.connect(lambda _t: setattr(self, "_auto_name", ""))
        form.addRow(tr("Nazwa"), self.name)
        self.bg = ColorButton("#ffffff")
        set_tip(self.bg, "Kolor tła nowej grafiki")
        form.addRow(tr("Tło"), self.bg)
        self.use_base = QCheckBox()                      # widoczne, gdy ta orientacja ma layout bazowy
        self.use_base.setChecked(True)
        set_tip(self.use_base, "Zacznij od layoutu bazowego")
        self.use_base.toggled.connect(lambda _on: self._base_state())
        form.addRow(self.use_base)
        self._base = None
        lay.addLayout(form)
        self.formats = FormatPicker(selectable=True)
        self.formats.selection_changed.connect(self._format_selected)
        self.formats.picked.connect(lambda *_a: self._accept_if("blank"))
        lay.addWidget(self.formats)
        lay.addStretch(1)
        sc = self.scene
        if sc is not None:
            self.formats.select(sc.format_key if sc.format_key in FORMATS else "custom", sc.aw, sc.ah)
        else:
            self.formats.select("yt_thumb")
        self._base_state()
        return page

    def _base_state(self) -> None:
        """Layout bazowy orientacji wybranego formatu; jego tło zastępuje pole „Tło”."""
        self._base = base_layout(self.settings, get_format(*self.formats.value()).orientation)
        self.use_base.setVisible(self._base is not None)
        if self._base is not None:
            self.use_base.setText(tr("Zacznij od layoutu bazowego: {name}").format(name=tr(self._base["name"])))
        self.bg.setEnabled(not self.with_base())

    def with_base(self) -> bool:
        return self._base is not None and self.use_base.isChecked()

    def _variants_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        existing = [s.format_key for s in self.project.scenes if not s.is_master] if self.project else []
        self.variants = VariantsList(existing)
        self.variants.changed.connect(self._update_ok)
        lay.addWidget(self.variants, 1)
        return page

    def _duplicate_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        sc = self.scene
        self.thumb = QLabel()
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setMinimumHeight(THUMB // 2)
        self.dup_name = QLineEdit()
        self.dup_name.setMaximumWidth(360)
        set_tip(self.dup_name, "Nazwa kopii")
        if sc is not None:
            scale = THUMB / max(1, sc.aw, sc.ah)
            self.thumb.setPixmap(QPixmap.fromImage(sc.render_image(scale)))
            lay.addWidget(hint(tr("Kopia grafiki „{name}” ({w}×{h}) ze wszystkimi elementami. Master się nie "
                                  "zmienia.").format(name=sc.name, w=sc.aw, h=sc.ah)))
            self.dup_name.setText(f"{sc.name} {tr('(kopia)')}")
        lay.addWidget(self.thumb)
        form = QFormLayout()
        form.addRow(tr("Nazwa"), self.dup_name)
        lay.addLayout(form)
        lay.addStretch(1)
        return page

    def _layout_page(self) -> QWidget:
        self.gallery = LayoutsGallery(compact=False, hint_text=tr("Dwuklik = nowa grafika z layoutu."),
                                      menu_label=tr("Nowa grafika z layoutu"))
        self.gallery.list.currentItemChanged.connect(lambda *_a: self._update_ok())
        self.gallery.apply_requested.connect(self._layout_chosen)
        return self.gallery

    # ------------------------------------------------------------ stan
    def mode(self) -> str:
        return MODES[self.tabs.currentIndex()]

    def set_mode(self, mode: str) -> None:
        self.tabs.setCurrentIndex(MODES.index(mode if mode in MODES else DEFAULT_MODE))
        self._update_ok()

    def _format_selected(self, key: str) -> None:
        self._base_state()
        # nazwa podąża za formatem, dopóki użytkownik jej nie wpisał
        if self.name.text() and self.name.text() != self._auto_name:
            return
        k, w, h = self.formats.value()
        base = format_name(k, w, h)
        self._auto_name = self.project.unique_scene_name(base) if self.project else base
        self.name.setText(self._auto_name)

    def _layout_chosen(self, layout: dict, _mode: str) -> None:
        self._picked_layout = layout
        self._update_ok()
        self._accept_if("layout")

    def _accept_if(self, mode: str) -> None:
        if self.mode() == mode and self.ok.isEnabled():
            self.accept()

    def _update_ok(self) -> None:
        m = self.mode()
        self.ok.setText(tr(self.LABELS[m]))
        if m == "variants":
            on = bool(self.variants.selected())
        elif m == "duplicate":
            on = self.scene is not None
        elif m == "layout":
            on = self.gallery.current_layout() is not None or self._picked_layout is not None
        else:
            on = True
        self.ok.setEnabled(on)

    def choice(self) -> tuple:
        m = self.mode()
        if m == "variants":
            return ("variants", self.variants.selected())
        if m == "duplicate":
            return ("duplicate", self.dup_name.text().strip())
        if m == "layout":
            lt = self._picked_layout or self.gallery.current_layout()
            return ("layout", lt)
        key, w, h = self.formats.value()
        blank = ("blank", key, w, h, self.name.text().strip(), self.bg.color())
        return (*blank, True) if self.with_base() else blank

    def accept(self) -> None:
        if self.settings is not None:
            self.settings.setValue(MODE_KEY, self.mode())
        super().accept()
