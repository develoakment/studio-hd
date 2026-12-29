"""Wspólne kontrolki UI."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QColorDialog, QDoubleSpinBox, QFontComboBox, QFrame, QHBoxLayout, QLabel,
                               QSizePolicy, QSlider, QToolButton, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon

RECENT_COLORS: list[str] = ["#ffffff", "#000000", "#ffd400", "#ff2d2d", "#7c5cff", "#00e5ff"]


def push_recent_color(c: str) -> None:
    c = c.lower()
    if c in RECENT_COLORS:
        RECENT_COLORS.remove(c)
    RECENT_COLORS.insert(0, c)
    del RECENT_COLORS[16:]


def swatch_icon(color: str, size: int = 18) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QColor("#55555f"))
    p.setBrush(QColor(color))
    p.drawRoundedRect(1, 1, size * 2 - 2, size * 2 - 2, 7, 7)
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


class ColorButton(QToolButton):
    color_changed = Signal(str)

    def __init__(self, color: str = "#ffffff", parent=None):
        super().__init__(parent)
        self._color = color
        self.setIconSize(QSize(18, 18))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._pick)
        self._refresh()

    def color(self) -> str:
        return self._color

    def set_color(self, c: str, emit: bool = False) -> None:
        self._color = c
        self._refresh()
        if emit:
            self.color_changed.emit(c)

    def _refresh(self):
        self.setIcon(swatch_icon(self._color))
        self.setText(self._color.upper())

    def _pick(self):
        for i, c in enumerate(RECENT_COLORS[:16]):
            QColorDialog.setCustomColor(i, QColor(c))
        dlg = QColorDialog(QColor(self._color), self.window())
        dlg.setWindowTitle(tr("Wybierz kolor"))
        dlg.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        dlg.currentColorChanged.connect(lambda c: self._live(c))
        old = self._color
        if dlg.exec():
            c = dlg.selectedColor().name()
            push_recent_color(c)
            self.set_color(c, emit=True)
        else:
            self.set_color(old, emit=True)

    def _live(self, c: QColor):
        if c.isValid():
            self.set_color(c.name(), emit=True)


class SliderSpin(QWidget):
    value_changed = Signal(float)

    def __init__(self, mn: float, mx: float, step: float = 1.0, decimals: int = 0, suffix: str = "", parent=None):
        super().__init__(parent)
        self._scale = 1 / step if step < 1 else 1
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(int(mn * self._scale), int(mx * self._scale))
        self.spin = QDoubleSpinBox()
        self.spin.setRange(mn, mx * 20 if mx > 0 else mx)
        self.spin.setDecimals(decimals)
        self.spin.setSingleStep(step)
        self.spin.setSuffix(suffix)
        self.spin.setFixedWidth(70)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self._block = False

    def _from_slider(self, v: int):
        if self._block:
            return
        self._block = True
        self.spin.setValue(v / self._scale)
        self._block = False
        self.value_changed.emit(v / self._scale)

    def _from_spin(self, v: float):
        if self._block:
            return
        self._block = True
        self.slider.setValue(int(round(v * self._scale)))
        self._block = False
        self.value_changed.emit(v)

    def value(self) -> float:
        return self.spin.value()

    def set_value(self, v: float) -> None:
        self._block = True
        if self.spin.value() != round(float(v), self.spin.decimals()):   # ta sama – nie ruszaj wpisywanego tekstu
            self.spin.setValue(float(v))
        self.slider.setValue(int(round(float(v) * self._scale)))
        self._block = False


class FontPicker(QWidget):
    font_changed = Signal(str)
    favorites_changed = Signal()
    import_requested = Signal()

    def __init__(self, favorites: list[str], parent=None):
        super().__init__(parent)
        self.favorites = favorites
        self.combo = QFontComboBox()
        self.combo.setMaxVisibleItems(18)
        self.combo.setEditable(True)
        # lista czcionek nie może rozpychać panelu (Ignored = bierz dostępne miejsce, min. 90 px)
        self.combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.combo.setMinimumWidth(90)
        self.star = QToolButton()
        self.star.setCheckable(True)
        self.star.setIcon(icon("star"))
        self.star.setToolTip(tr("Dodaj / usuń z ulubionych czcionek"))
        self.fav = QToolButton()
        self.fav.setText("♥")
        self.fav.setToolTip(tr("Ulubione czcionki"))
        self.fav.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.imp = QToolButton()
        self.imp.setIcon(icon("plus"))
        self.imp.setToolTip(tr("Importuj czcionkę"))
        self.imp.setProperty("tip_key", "Importuj czcionkę")
        self.imp.clicked.connect(self.import_requested.emit)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.setSpacing(2)
        lay.addWidget(self.combo, 1)
        for btn in (self.star, self.fav, self.imp):
            btn.setFixedWidth(26)
            lay.addWidget(btn)
        self.combo.currentFontChanged.connect(self._changed)
        self.star.toggled.connect(self._toggle_fav)
        self._block = False
        self._rebuild_menu()

    def _rebuild_menu(self):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        if not self.favorites:
            a = m.addAction(tr("Brak ulubionych – kliknij gwiazdkę"))
            a.setEnabled(False)
        for fam in self.favorites:
            a = m.addAction(fam)
            f = QFont(fam)
            f.setPointSize(11)
            a.setFont(f)
            a.triggered.connect(lambda _=False, x=fam: self.set_family(x, emit=True))
        self.fav.setMenu(m)

    def _changed(self, f: QFont):
        if self._block:
            return
        self._sync_star()
        self.font_changed.emit(f.family())

    def _sync_star(self):
        self._block = True
        self.star.setChecked(self.combo.currentFont().family() in self.favorites)
        self._block = False

    def _toggle_fav(self, on: bool):
        if self._block:
            return
        fam = self.combo.currentFont().family()
        if on and fam not in self.favorites:
            self.favorites.append(fam)
        elif not on and fam in self.favorites:
            self.favorites.remove(fam)
        self._rebuild_menu()
        self.favorites_changed.emit()

    def set_family(self, fam: str, emit: bool = False):
        self._block = not emit
        self.combo.setCurrentFont(QFont(fam))
        self._block = False
        self._sync_star()
        if emit:
            self.font_changed.emit(fam)


class Collapsible(QWidget):
    def __init__(self, title: str, expanded: bool = True, parent=None):
        super().__init__(parent)
        self.btn = QToolButton()
        self.btn.setText(title.upper())
        self.btn.setCheckable(True)
        self.btn.setChecked(expanded)
        self.btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn.setObjectName("SectionToggle")                 # wygląd w theme.qss (etap 17)
        self.btn.setProperty("collapsible", title)
        self.btn.setIcon(icon("chevron_down" if expanded else "chevron_up", "dim"))
        # body musi mieć rodzica zanim zmienimy widoczność – inaczej Qt pokazuje go jako osobne okno
        self.body = QWidget(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(2)
        lay.addWidget(self.btn)
        lay.addWidget(self.body)
        self.body.setVisible(expanded)
        line = QFrame()
        line.setObjectName("Sep")
        line.setFrameShape(QFrame.Shape.HLine)
        lay.addWidget(line)
        self.btn.toggled.connect(self._toggle)

    def _toggle(self, on: bool):
        self.body.setVisible(on)
        self.btn.setIcon(icon("chevron_down" if on else "chevron_up", "dim"))


def link_hint(text: str, link: str, callback) -> QLabel:
    """Podpowiedź z odnośnikiem: ``{link}`` w ``text`` staje się klikalnym tekstem ``link``."""
    from html import escape

    from studio_hd.ui import theme as T
    a = f"<a href='#' style='color:{T.current_accent()}'>{escape(link)}</a>"
    lb = hint(escape(text).replace("{link}", a))
    lb.setTextFormat(Qt.TextFormat.RichText)
    lb.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                               | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
    lb.linkActivated.connect(lambda _l: callback())
    return lb


def hint(text: str) -> QLabel:
    lb = QLabel(text)
    lb.setObjectName("Hint")
    lb.setWordWrap(True)
    return lb
