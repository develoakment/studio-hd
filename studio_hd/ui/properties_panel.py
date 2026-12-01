"""Kontekstowy panel właściwości budowany z deklaratywnych specyfikacji pól."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QToolButton,
                               QVBoxLayout, QWidget)

from studio_hd.canvas.items import BLEND_MODES, ROLES, BaseItem, ImageItem, SectionItem, ShapeItem, StrokeItem, TextItem
from studio_hd.canvas.items.image import MASKS
from studio_hd.canvas.items.shape import FILL_TYPES, SHAPE_KINDS, STROKE_STYLES
from studio_hd.canvas.items.stroke import ARROW_HEADS, PEN_KINDS
from studio_hd.canvas.items.text import ALIGNS, TEXT_FILL_TYPES
from studio_hd.core.formats import FORMATS
from studio_hd.i18n import tr
from studio_hd.ui.gradient_editor import PaintButton
from studio_hd.ui.icons import icon
from studio_hd.ui.widgets import RECENT_COLORS, Collapsible, ColorButton, FontPicker, SliderSpin, hint, swatch_icon


@dataclass
class F:
    key: str
    label: str
    kind: str = "slider"  # slider|spin|color|paint|bool|choice|text|multiline|font
    mn: float = 0
    mx: float = 100
    step: float = 1
    decimals: int = 0
    choices: dict | None = None
    when: Callable[[dict], bool] | None = None
    suffix: str = ""
    grad: str = "linear"  # domyślny typ gradientu dla pól "paint"


@dataclass
class Sec:
    title: str
    fields: list[F]
    expanded: bool = True
    buttons: list[tuple[str, str, str]] = field(default_factory=list)  # (icon, label, action)


def _choices(d: dict) -> dict:
    return {k: (v[0] if isinstance(v, tuple) else v) for k, v in d.items()}


COMMON_SECS = [
    Sec("Wygląd", [
        F("opacity", "Krycie", mx=100, suffix="%"),
        F("blend", "Tryb mieszania", "choice", choices=_choices(BLEND_MODES)),
        F("role", "Rola (formaty)", "choice", choices=_choices(ROLES)),
    ]),
    Sec("Cień", [
        F("shadow", "Włącz cień", "bool"),
        F("shadow_color", "Kolor", "paint", when=lambda p: p["shadow"]),
        F("shadow_opacity", "Krycie", when=lambda p: p["shadow"], suffix="%"),
        F("shadow_dx", "Przesunięcie X", mn=-80, mx=80, when=lambda p: p["shadow"]),
        F("shadow_dy", "Przesunięcie Y", mn=-80, mx=80, when=lambda p: p["shadow"]),
        F("shadow_blur", "Rozmycie", mx=80, when=lambda p: p["shadow"]),
    ], expanded=False),
    Sec("Poświata", [
        F("glow", "Włącz poświatę", "bool"),
        F("glow_color", "Kolor", "paint", when=lambda p: p["glow"], grad="conic"),
        F("glow_size", "Rozmiar", mx=80, when=lambda p: p["glow"]),
        F("glow_opacity", "Krycie", when=lambda p: p["glow"], suffix="%"),
    ], expanded=False),
]

SHAPE_SECS = [
    Sec("Kształt", [
        F("kind", "Rodzaj", "choice", choices=SHAPE_KINDS),
        F("radius", "Zaokrąglenie", mx=300, when=lambda p: p["kind"] in ("rect", "bubble")),
        F("points", "Ramiona", mn=3, mx=40, when=lambda p: p["kind"] in ("star", "burst")),
        F("inner", "Wcięcie", mn=5, mx=95, when=lambda p: p["kind"] in ("star", "burst"), suffix="%"),
        F("sides", "Boki", mn=3, mx=16, when=lambda p: p["kind"] == "polygon"),
        F("shaft", "Grubość trzonu", mn=5, mx=100, when=lambda p: p["kind"] in ("arrow", "double_arrow"), suffix="%"),
    ]),
    Sec("Wypełnienie", [
        F("fill_type", "Typ", "choice", choices=FILL_TYPES, when=lambda p: p["kind"] != "line"),
        F("fill", "Kolor", "paint", when=lambda p: p["kind"] != "line" and p["fill_type"] != "none"),
        F("fill2", "Kolor 2", "color", when=lambda p: p["kind"] != "line" and p["fill_type"] in ("linear", "radial")
          and not p.get("fill_grad")),
        F("grad_angle", "Kąt gradientu", mn=0, mx=360, when=lambda p: p["kind"] != "line" and p["fill_type"] == "linear"
          and not p.get("fill_grad"), suffix="°"),
    ]),
    Sec("Obrys", [
        F("stroke_width", "Grubość", mx=60, step=0.5, decimals=1),
        F("stroke_color", "Kolor", "paint", grad="conic"),
        F("stroke_style", "Styl", "choice", choices=STROKE_STYLES),
    ]),
]

TEXT_SECS = [
    Sec("Tekst", [
        F("text", "Treść", "multiline"),
        F("font_family", "Czcionka", "font"),
        F("font_size", "Rozmiar", mn=6, mx=400, step=1),
        F("weight", "Grubość czcionki", "choice", choices={100: "Cienka", 300: "Lekka", 400: "Normalna", 500: "Średnia",
                                                    600: "Półgruba", 700: "Gruba", 800: "Bardzo gruba", 900: "Czarna"}),
        F("italic", "Kursywa", "bool"),
        F("underline", "Podkreślenie", "bool"),
        F("uppercase", "WERSALIKI", "bool"),
        F("align", "Wyrównanie", "choice", choices=ALIGNS),
        F("letter_spacing", "Odstęp liter", mn=-20, mx=60, step=0.5, decimals=1),
        F("line_height", "Interlinia", mn=0.6, mx=2.5, step=0.05, decimals=2),
        F("box_width", "Szer. zawijania (0=brak)", "spin", mn=0, mx=5000),
    ]),
    Sec("Kolor tekstu", [
        F("fill_type", "Wypełnienie", "choice", choices=TEXT_FILL_TYPES),
        F("color", "Kolor", "paint"),
        F("color2", "Kolor 2", "color", when=lambda p: p["fill_type"] == "linear" and not p.get("color_grad")),
        F("grad_angle", "Kąt gradientu", mn=0, mx=360, when=lambda p: p["fill_type"] == "linear"
          and not p.get("color_grad"), suffix="°"),
        F("highlight_color", "Wyróżnienie [ ]", "paint"),
    ]),
    Sec("Obrysy", [
        F("outline1_width", "Obrys 1", mx=40, step=0.5, decimals=1),
        F("outline1_color", "Kolor 1", "paint", when=lambda p: p["outline1_width"] > 0),
        F("outline2_width", "Obrys 2", mx=40, step=0.5, decimals=1),
        F("outline2_color", "Kolor 2", "paint", when=lambda p: p["outline2_width"] > 0),
        F("outline3_width", "Obrys 3", mx=40, step=0.5, decimals=1),
        F("outline3_color", "Kolor 3", "paint", when=lambda p: p["outline3_width"] > 0),
    ]),
    Sec("Tło napisu", [
        F("bg", "Ramka pod tekstem", "bool"),
        F("bg_color", "Kolor", "paint", when=lambda p: p["bg"]),
        F("bg_opacity", "Krycie", when=lambda p: p["bg"], suffix="%"),
        F("bg_padding", "Margines", mx=120, when=lambda p: p["bg"]),
        F("bg_radius", "Zaokrąglenie", mx=120, when=lambda p: p["bg"]),
    ], expanded=False),
]

IMAGE_SECS = [
    Sec("Obraz", [
        F("mask", "Maska", "choice", choices=MASKS),
        F("radius", "Zaokrąglenie", mx=600, when=lambda p: p["mask"] == "rounded"),
        F("flip_h", "Odbicie poziome", "bool"),
        F("flip_v", "Odbicie pionowe", "bool"),
        F("border_width", "Ramka", mx=60, step=0.5, decimals=1),
        F("border_color", "Kolor ramki", "paint", when=lambda p: p["border_width"] > 0, grad="conic"),
        F("outline_width", "Obrys naklejki", mx=60, step=0.5, decimals=1),
        F("outline_color", "Kolor obrysu", "paint", when=lambda p: p["outline_width"] > 0, grad="conic"),
    ], buttons=[("crop", "Kadruj / przesuń treść", "crop"), ("fit", "Wypełnij ramkę", "fit_cover"),
                ("refresh", "Resetuj kadr", "reset_crop"), ("scissors", "Usuń tło (AI)", "remove_bg"),
                ("magnifier", "Lupa – powiększ fragment", "magnifier"), ("palette", "Paleta z obrazu", "extract_palette"),
                ("image", "Zamień obraz…", "replace_image"), ("eye", "Szybkie wyszarzenie", "quick_gray")]),
]

STROKE_SECS = [
    Sec("Pisak", [
        F("kind", "Rodzaj", "choice", choices=PEN_KINDS),
        F("color", "Kolor", "paint"),
        F("width", "Grubość", mn=1, mx=120, step=0.5, decimals=1),
        F("heads", "Groty", "choice", choices=ARROW_HEADS, when=lambda p: p["kind"] == "arrow"),
        F("head_size", "Wielkość grotu", mn=40, mx=250, step=5, when=lambda p: p["kind"] == "arrow", suffix="%"),
    ]),
]

SECTION_SECS = [
    Sec("Sekcja", [
        F("role", "Rola", "choice", choices=_choices(ROLES)),
        F("label", "Etykieta", "text"),
        F("placeholder", "Placeholder na obraz", "bool"),
    ], buttons=[("image", "Wstaw obraz z pliku…", "fill_placeholder")]),
]


def specs_for(item: BaseItem) -> list[Sec]:
    if isinstance(item, TextItem):
        return TEXT_SECS + COMMON_SECS
    if isinstance(item, ShapeItem):
        return SHAPE_SECS + COMMON_SECS
    if isinstance(item, ImageItem):
        return IMAGE_SECS + COMMON_SECS
    if isinstance(item, StrokeItem):
        return STROKE_SECS + COMMON_SECS
    if isinstance(item, SectionItem):
        return SECTION_SECS
    return COMMON_SECS


class PropertiesPanel(QScrollArea):
    action_requested = Signal(str)
    changed = Signal()          # wartość zmieniona (bez zatwierdzenia)
    commit_requested = Signal(str)
    favorites_changed = Signal(list)
    save_style_requested = Signal()
    font_import_requested = Signal()
    apply_style_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items: list[BaseItem] = []
        self.scene = None
        self.font_favorites: list[str] = []
        self.text_styles: list[str] = []
        self._setters: dict[str, Callable] = {}
        self._rows: list[tuple[F, QWidget, QWidget]] = []
        self._geo: dict[str, QDoubleSpinBox] = {}
        self._block = False
        self._commit_timer = QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.setInterval(450)
        self._commit_timer.timeout.connect(lambda: self.commit_requested.emit("Zmiana właściwości"))
        self._text_edit: QPlainTextEdit | None = None
        self.rebuild()

    # ------------------------------------------------------------ public
    def set_context(self, scene, items: list[BaseItem]) -> None:
        self.flush()
        self.scene = scene
        self.items = list(items)
        self.rebuild()

    def flush(self) -> None:
        if self._commit_timer.isActive():
            self._commit_timer.stop()
            self.commit_requested.emit("Zmiana właściwości")

    def focus_text(self) -> None:
        if self._text_edit is not None:
            self._text_edit.setFocus()
            self._text_edit.selectAll()

    def refresh_geometry(self) -> None:
        if len(self.items) != 1 or not self._geo:
            return
        it = self.items[0]
        self._block = True
        vals = {"x": it.pos().x(), "y": it.pos().y(), "w": it.w, "h": it.h, "rotation": it.rotation()}
        for k, sp in self._geo.items():
            if not sp.hasFocus():
                sp.setValue(vals[k])
        self._block = False

    def refresh_values(self) -> None:
        if not self.items:
            return
        p = self.items[0].props
        self._block = True
        for key, setter in self._setters.items():
            if key in p:
                setter(p[key])
        self._block = False
        self._update_visibility()
        self.refresh_geometry()

    # ------------------------------------------------------------ build
    def rebuild(self) -> None:
        self._setters = {}
        self._rows = []
        self._geo = {}
        self._text_edit = None
        root = QWidget()
        root.setObjectName("Panel")
        lay = QVBoxLayout(root)
        lay.setContentsMargins(10, 6, 10, 10)
        lay.setSpacing(4)
        if not self.items:
            self._build_artboard(lay)
        else:
            self._build_items(lay)
        lay.addStretch(1)
        # kompaktowe minimalne szerokości, żeby panel mieścił się w wąskim docku
        for cb in root.findChildren(QComboBox):
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(6)
        for sp in root.findChildren(QDoubleSpinBox):
            sp.setMinimumWidth(52)
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        self.setWidget(root)

    def _build_artboard(self, lay: QVBoxLayout) -> None:
        sc = self.scene
        if sc is None:
            lay.addWidget(hint(tr("Brak otwartego projektu")))
            return
        sec = Collapsible(tr("Artboard"))
        form = QFormLayout(sec.body)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        name = QLineEdit(sc.name)
        name.editingFinished.connect(lambda: self._set_artboard("name", name.text()))
        form.addRow(tr("Nazwa"), name)
        fmt = QComboBox()
        fmt.addItem(tr("Własny rozmiar"), "custom")
        for k, f in FORMATS.items():
            fmt.addItem(f"{tr(f.name)}  ({f.w}×{f.h})", k)
        idx = fmt.findData(sc.format_key)
        fmt.setCurrentIndex(max(0, idx))
        fmt.currentIndexChanged.connect(lambda _i: self._set_artboard("format", fmt.currentData()))
        form.addRow(tr("Format"), fmt)
        wh = QWidget()
        hl = QHBoxLayout(wh)
        hl.setContentsMargins(0, 0, 0, 0)
        ws, hs = QDoubleSpinBox(), QDoubleSpinBox()
        for s, v in ((ws, sc.aw), (hs, sc.ah)):
            s.setRange(16, 8000)
            s.setDecimals(0)
            s.setValue(v)
            hl.addWidget(s)
        ws.editingFinished.connect(lambda: self._set_artboard("size", (int(ws.value()), int(hs.value()))))
        hs.editingFinished.connect(lambda: self._set_artboard("size", (int(ws.value()), int(hs.value()))))
        form.addRow(tr("Szer. × wys."), wh)
        bg = ColorButton(sc.bg_color)
        bg.color_changed.connect(lambda c: self._set_artboard("bg_color", c))
        form.addRow(tr("Kolor tła"), bg)
        tr_cb = QCheckBox(tr("Przezroczyste tło"))
        tr_cb.setChecked(sc.bg_transparent)
        tr_cb.toggled.connect(lambda v: self._set_artboard("bg_transparent", v))
        form.addRow("", tr_cb)
        lay.addWidget(sec)
        sec2 = Collapsible(tr("Formaty i warianty"))
        v = QVBoxLayout(sec2.body)
        v.addWidget(hint(tr("Oznacz sekcje (narzędzie S) albo nadaj elementom role, a potem wygeneruj warianty "
                            "dla innych platform jednym kliknięciem.")))
        for ic, label, act in (("formats", "Generuj warianty formatów…", "generate_variants"),
                               ("refresh", "Przelicz z Mastera", "regenerate_variant"),
                               ("monitor", "Podgląd w feedzie…", "feed_preview"),
                               ("layout", "Zapisz jako layout…", "save_layout")):
            b = QPushButton(icon(ic), tr(label))
            b.setObjectName("Flat")
            b.clicked.connect(lambda _=False, a=act: self.action_requested.emit(a))
            v.addWidget(b)
        lay.addWidget(sec2)
        lay.addWidget(hint(tr("Wskazówka: kliknij element, aby edytować jego właściwości. "
                              "Dwuklik na obrazie = kadrowanie, na tekście = edycja treści.")))

    def _set_artboard(self, key: str, value) -> None:
        if self._block or self.scene is None:
            return
        sc = self.scene
        if key == "name":
            sc.name = value
        elif key == "format":
            if value != "custom":
                f = FORMATS[value]
                sc.set_size(f.w, f.h, value)
            else:
                sc.format_key = "custom"
            self.rebuild()
        elif key == "size":
            sc.set_size(value[0], value[1], "custom" if (value[0], value[1]) != (sc.fmt.w, sc.fmt.h) else sc.format_key)
        elif key == "bg_color":
            sc.bg_color = value
            sc.update()
        elif key == "bg_transparent":
            sc.bg_transparent = value
            sc.update()
        self.commit_requested.emit("Zmiana artboardu")
        self.action_requested.emit("artboard_changed")

    def _build_items(self, lay: QVBoxLayout) -> None:
        items = self.items
        first = items[0]
        title = QLabel(first.display_name() if len(items) == 1 else f"{len(items)} {tr('zaznaczone elementy')}")
        title.setObjectName("SubHeading")
        lay.addWidget(title)
        if len(items) == 1:
            self._build_geometry(lay, first)
        same_type = all(type(i) is type(first) for i in items)
        secs = specs_for(first) if same_type else COMMON_SECS
        if isinstance(first, TextItem) and same_type:
            self._build_text_styles(lay)
        for s in secs:
            box = Collapsible(tr(s.title), s.expanded)
            form = QFormLayout(box.body)
            form.setContentsMargins(0, 0, 0, 0)
            form.setVerticalSpacing(6)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            for f in s.fields:
                w = self._make_field(f, first.props.get(f.key))
                if w is None:
                    continue
                lbl = QLabel(tr(f.label))
                if f.kind in ("multiline",):
                    form.addRow(w)
                    lbl = w
                elif f.kind == "bool":
                    form.addRow("", w)
                    lbl = w
                else:
                    form.addRow(lbl, w)
                self._rows.append((f, lbl, w))
            if s.buttons and len(items) == 1:
                grid = QGridLayout()
                grid.setSpacing(4)
                for n, (ic, label, act) in enumerate(s.buttons):
                    b = QPushButton(icon(ic), tr(label))
                    b.setObjectName("Flat")
                    b.clicked.connect(lambda _=False, a=act: self.action_requested.emit(a))
                    grid.addWidget(b, n // 1, 0)
                form.addRow(grid)
            lay.addWidget(box)
        if isinstance(first, (TextItem, ShapeItem, StrokeItem)):
            lay.addWidget(self._recent_colors_row(first))
        self._update_visibility()

    def _build_geometry(self, lay: QVBoxLayout, it: BaseItem) -> None:
        box = Collapsible(tr("Pozycja i rozmiar"))
        grid = QGridLayout(box.body)
        grid.setContentsMargins(0, 0, 0, 0)
        vals = {"x": it.pos().x(), "y": it.pos().y(), "w": it.w, "h": it.h, "rotation": it.rotation()}
        labels = {"x": "X", "y": "Y", "w": "Szer.", "h": "Wys.", "rotation": "Obrót"}
        pos = {"x": (0, 0), "y": (0, 2), "w": (1, 0), "h": (1, 2), "rotation": (2, 0)}
        for k, (r, c) in pos.items():
            sp = QDoubleSpinBox()
            sp.setRange(-20000, 20000)
            sp.setDecimals(0 if k != "rotation" else 1)
            sp.setValue(vals[k])
            if k == "rotation":
                sp.setSuffix("°")
            sp.editingFinished.connect(lambda key=k, s=sp: self._set_geometry(key, s.value()))
            grid.addWidget(QLabel(tr(labels[k])), r, c)
            grid.addWidget(sp, r, c + 1)
            self._geo[k] = sp
        lock = QToolButton()
        lock.setCheckable(True)
        lock.setChecked(bool(it.props.get("locked")))
        lock.setIcon(icon("lock" if it.props.get("locked") else "unlock"))
        lock.setToolTip(tr("Zablokuj element"))
        lock.toggled.connect(lambda v: (lock.setIcon(icon("lock" if v else "unlock")), self._apply("locked", v)))
        grid.addWidget(lock, 2, 3)
        lay.addWidget(box)

    def _build_text_styles(self, lay: QVBoxLayout) -> None:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 4, 0, 4)
        combo = QComboBox()
        combo.addItem(tr("Zastosuj styl…"), "")
        for name in self.text_styles:
            combo.addItem(name, name)
        combo.activated.connect(lambda i: combo.itemData(i) and self.apply_style_requested.emit(combo.itemData(i)))
        save = QToolButton()
        save.setIcon(icon("save"))
        save.setToolTip(tr("Zapisz bieżący styl tekstu"))
        save.clicked.connect(self.save_style_requested.emit)
        h.addWidget(combo, 1)
        h.addWidget(save)
        lay.addWidget(row)

    def _recent_colors_row(self, it: BaseItem) -> QWidget:
        box = Collapsible(tr("Ostatnie kolory"), True)
        grid = QGridLayout(box.body)
        grid.setSpacing(3)
        key = it.main_color_key()
        palette = list(dict.fromkeys(RECENT_COLORS + (getattr(self, "project_palette", []) or [])))
        for n, c in enumerate(palette[:24]):
            b = QToolButton()
            b.setIcon(swatch_icon(c, 16))
            b.setToolTip(c)
            b.setProperty("swatch", c)
            b.clicked.connect(lambda _=False, col=c: key and self._apply_paint(key, col, None, refresh=True))
            grid.addWidget(b, n // 8, n % 8)
        return box

    def _make_field(self, f: F, value) -> QWidget | None:
        k = f.key
        if f.kind == "slider":
            w = SliderSpin(f.mn, f.mx, f.step, f.decimals, f.suffix)
            w.set_value(value if value is not None else 0)
            w.value_changed.connect(lambda v, key=k, fl=f: self._apply(key, v if fl.decimals else int(round(v))))
            self._setters[k] = w.set_value
        elif f.kind == "spin":
            w = QDoubleSpinBox()
            w.setRange(f.mn, f.mx)
            w.setDecimals(f.decimals)
            w.setValue(float(value or 0))
            w.valueChanged.connect(lambda v, key=k: self._apply(key, v))
            self._setters[k] = lambda v, ww=w: ww.setValue(float(v or 0))
        elif f.kind == "color":
            w = ColorButton(value or "#000000")
            w.color_changed.connect(lambda c, key=k: self._apply(key, c))
            self._setters[k] = lambda v, ww=w: ww.set_color(v)
        elif f.kind == "paint":
            props = self.items[0].props if self.items else {}
            w = PaintButton(value or "#000000", props.get(k + "_grad"), f.grad)
            w.paint_changed.connect(lambda c, g, key=k: self._apply_paint(key, c, g))
            self._setters[k] = w.set_color
            self._setters[k + "_grad"] = w.set_gradient
        elif f.kind == "bool":
            w = QCheckBox(tr(f.label))
            w.setChecked(bool(value))
            w.toggled.connect(lambda v, key=k: self._apply(key, v, refresh=True))
            self._setters[k] = lambda v, ww=w: ww.setChecked(bool(v))
        elif f.kind == "choice":
            w = QComboBox()
            for val, label in (f.choices or {}).items():
                w.addItem(tr(label), val)
            idx = w.findData(value)
            w.setCurrentIndex(max(0, idx))
            w.currentIndexChanged.connect(lambda _i, key=k, ww=w: self._apply(key, ww.currentData(), refresh=True))
            self._setters[k] = lambda v, ww=w: ww.setCurrentIndex(max(0, ww.findData(v)))
        elif f.kind == "text":
            w = QLineEdit(str(value or ""))
            w.textChanged.connect(lambda t, key=k: self._apply(key, t))
            self._setters[k] = lambda v, ww=w: ww.setText(str(v)) if ww.text() != str(v) else None
        elif f.kind == "multiline":
            w = QPlainTextEdit(str(value or ""))
            w.setPlaceholderText(tr("Wpisz tekst. Słowa w [nawiasach] dostaną kolor wyróżnienia."))
            w.setFixedHeight(84)
            w.textChanged.connect(lambda key=k, ww=w: self._apply(key, ww.toPlainText()))
            self._setters[k] = lambda v, ww=w: ww.setPlainText(str(v)) if ww.toPlainText() != str(v) else None
            self._text_edit = w
        elif f.kind == "font":
            w = FontPicker(self.font_favorites)
            w.set_family(value or "Arial")
            w.font_changed.connect(lambda fam, key=k: self._apply(key, fam))
            w.favorites_changed.connect(lambda: self.favorites_changed.emit(list(self.font_favorites)))
            w.import_requested.connect(self.font_import_requested.emit)
            self._setters[k] = lambda v, ww=w: ww.set_family(v)
        else:
            return None
        return w

    def _update_visibility(self) -> None:
        if not self.items:
            return
        p = self.items[0].props
        for f, lbl, w in self._rows:
            vis = f.when(p) if f.when else True
            w.setVisible(vis)
            if lbl is not w:
                lbl.setVisible(vis)

    # ------------------------------------------------------------ apply
    def _apply(self, key: str, value, refresh: bool = False) -> None:
        if self._block:
            return
        for it in self.items:
            if key in it.props:
                it.set_prop(key, value)
        self._update_visibility()
        if key == "text" or key == "font_size":
            self.refresh_geometry()
        self.changed.emit()
        self._commit_timer.start()

    def _apply_paint(self, key: str, color: str, grad, refresh: bool = False) -> None:
        """Kolor + towarzyszący mu gradient (``<klucz>_grad``) jako jedna zmiana."""
        if self._block:
            return
        for it in self.items:
            if key in it.props:
                if key + "_grad" in it.props or grad is not None:
                    it.props[key + "_grad"] = grad
                it.set_prop(key, color)
        if refresh:
            self.refresh_values()
        self._update_visibility()
        self.changed.emit()
        self._commit_timer.start()

    def _set_geometry(self, key: str, value: float) -> None:
        if self._block or len(self.items) != 1:
            return
        it = self.items[0]
        if key == "x":
            it.setPos(value, it.pos().y())
        elif key == "y":
            it.setPos(it.pos().x(), value)
        elif key == "rotation":
            it.setRotation(value)
        elif key in ("w", "h"):
            sx = value / it.w if key == "w" else 1.0
            sy = value / it.h if key == "h" else 1.0
            if isinstance(it, (ImageItem,)) and key in ("w", "h"):
                s = sx if key == "w" else sy
                it.on_resize(s, s, "br", 0, 0)
            else:
                it.on_resize(sx, sy, "r" if key == "w" else "b", 0, 0)
        self.refresh_geometry()
        self.changed.emit()
        self.commit_requested.emit("Zmiana geometrii")
