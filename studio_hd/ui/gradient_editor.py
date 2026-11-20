"""Wybór koloru z gradientem / tęczą: przycisk do panelu właściwości i edytor gradientu."""
from __future__ import annotations

import copy

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from studio_hd.core.paint import (GRAD_TYPES, GRADIENT_PRESETS, first_color, is_gradient, make_gradient_brush,
                                  normalize, preset_spec, reversed_spec)
from studio_hd.i18n import tr
from studio_hd.ui.widgets import ColorButton, SliderSpin


def _checker(p: QPainter, r: QRectF, cell: float = 5) -> None:
    p.save()
    p.setClipRect(r)
    p.fillRect(r, QColor("#d0d0d6"))
    y = r.top()
    row = 0
    while y < r.bottom():
        x = r.left() + (cell if row % 2 else 0)
        while x < r.right():
            p.fillRect(QRectF(x, y, cell, cell), QColor("#9a9aa6"))
            x += 2 * cell
        y += cell
        row += 1
    p.restore()


def gradient_icon(spec, w: int = 36, h: int = 18, flat: bool = False) -> QIcon:
    """Podgląd gradientu jako ikona. ``flat`` = pasek liniowy niezależnie od typu."""
    pm = QPixmap(w * 2, h * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = QRectF(1, 1, w * 2 - 2, h * 2 - 2)
    s = normalize(spec)
    if s and flat:
        s = dict(s, type="linear", angle=0)
    path = QPainterPath()
    path.addRoundedRect(r, 7, 7)
    p.setClipPath(path)
    _checker(p, r)
    brush = make_gradient_brush(r, s) if s else None
    if brush is not None:
        p.fillRect(r, brush)
    p.setClipping(False)
    p.setPen(QColor("#55555f"))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


def rainbow_icon(size: int = 18) -> QIcon:
    return gradient_icon(preset_spec("Tęcza wokół"), size, size)


class GradientBar(QWidget):
    """Pasek gradientu z uchwytami punktów koloru.

    Klik w pasek = nowy punkt, przeciągnięcie uchwytu = zmiana pozycji, dwuklik = wybór koloru,
    przeciągnięcie uchwytu w dół poza pasek lub Delete = usunięcie."""
    changed = Signal()
    selection_changed = Signal(int)
    color_requested = Signal(int)

    BAR_H = 26
    HANDLE = 9

    def __init__(self, stops: list, parent=None):
        super().__init__(parent)
        self.stops: list[list] = [list(s) for s in stops]
        self.current = 0
        self._drag: int | None = None
        self.setMinimumHeight(self.BAR_H + self.HANDLE * 2 + 8)
        self.setMinimumWidth(260)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("Kliknij pasek, aby dodać kolor. Przeciągnij uchwyt, aby go przesunąć, "
                           "dwuklik zmienia kolor, Delete usuwa."))

    def _bar(self) -> QRectF:
        return QRectF(self.HANDLE, 2, self.width() - 2 * self.HANDLE, self.BAR_H)

    def _x(self, pos: float) -> float:
        b = self._bar()
        return b.left() + pos * b.width()

    def _pos(self, x: float) -> float:
        b = self._bar()
        return max(0.0, min(1.0, (x - b.left()) / max(1.0, b.width())))

    def color_at(self, pos: float) -> str:
        st = sorted(self.stops, key=lambda s: s[0])
        if pos <= st[0][0]:
            return st[0][1]
        for (p0, c0), (p1, c1) in zip(st, st[1:]):
            if p0 <= pos <= p1:
                t = (pos - p0) / (p1 - p0) if p1 > p0 else 0
                a, b = QColor(c0), QColor(c1)
                return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                              int(a.blue() + (b.blue() - a.blue()) * t)).name()
        return st[-1][1]

    def _hit(self, pt: QPointF) -> int | None:
        best, dist = None, 1e9
        for i, (pos, _) in enumerate(self.stops):
            d = abs(self._x(pos) - pt.x())
            if d < dist and d <= self.HANDLE + 2 and pt.y() >= self.BAR_H - 4:
                best, dist = i, d
        return best

    def set_current(self, i: int) -> None:
        self.current = max(0, min(len(self.stops) - 1, i))
        self.selection_changed.emit(self.current)
        self.update()

    def remove_current(self) -> None:
        if len(self.stops) <= 2:
            return
        del self.stops[self.current]
        self.set_current(min(self.current, len(self.stops) - 1))
        self.changed.emit()

    # ------------------------------------------------------------ events
    def paintEvent(self, _ev):  # noqa: N802 - API Qt
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        b = self._bar()
        path = QPainterPath()
        path.addRoundedRect(b, 5, 5)
        p.setClipPath(path)
        _checker(p, b)
        brush = make_gradient_brush(b, {"type": "linear", "angle": 0, "stops": self.stops})
        if brush is not None:
            p.fillRect(b, brush)
        p.setClipping(False)
        p.setPen(QColor("#55555f"))
        p.drawPath(path)
        for i, (pos, col) in enumerate(self.stops):
            x = self._x(pos)
            top = b.bottom() + 1
            tri = QPolygonF([QPointF(x, top), QPointF(x - self.HANDLE, top + self.HANDLE),
                             QPointF(x - self.HANDLE, top + self.HANDLE * 2), QPointF(x + self.HANDLE, top + self.HANDLE * 2),
                             QPointF(x + self.HANDLE, top + self.HANDLE)])
            sel = i == self.current
            p.setPen(QPen(QColor("#ffffff" if sel else "#1b1b22"), 2 if sel else 1.2))
            p.setBrush(QColor(col))
            p.drawPolygon(tri)
        p.end()

    def mousePressEvent(self, ev):  # noqa: N802
        pt = ev.position()
        i = self._hit(pt)
        if i is None:
            pos = self._pos(pt.x())
            self.stops.append([round(pos, 4), self.color_at(pos)])
            i = len(self.stops) - 1
            self.changed.emit()
        self.set_current(i)
        self._drag = i

    def mouseMoveEvent(self, ev):  # noqa: N802
        if self._drag is None:
            return
        self.stops[self._drag][0] = round(self._pos(ev.position().x()), 4)
        self.update()
        self.changed.emit()
        self.selection_changed.emit(self.current)

    def mouseReleaseEvent(self, ev):  # noqa: N802
        if self._drag is not None and ev.position().y() > self.height() + 30 and len(self.stops) > 2:
            self.current = self._drag
            self.remove_current()
        self._drag = None

    def mouseDoubleClickEvent(self, ev):  # noqa: N802
        i = self._hit(ev.position())
        if i is not None:
            self.set_current(i)
            self.color_requested.emit(i)

    def keyPressEvent(self, ev):  # noqa: N802
        if ev.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove_current()
            return
        super().keyPressEvent(ev)


class GradientPreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.spec: dict | None = None
        self.setMinimumSize(120, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_spec(self, spec) -> None:
        self.spec = spec
        self.update()

    def paintEvent(self, _ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) - 4
        r = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        p.setClipPath(path)
        _checker(p, r, 8)
        brush = make_gradient_brush(r, self.spec)
        if brush is not None:
            p.fillRect(r, brush)
        p.setClipping(False)
        p.setPen(QColor("#55555f"))
        p.drawPath(path)
        p.end()


class GradientDialog(QDialog):
    """Edytor gradientu z podglądem na żywo (sygnał ``spec_changed``)."""
    spec_changed = Signal(dict)

    def __init__(self, spec: dict | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Gradient / tęcza"))
        s = normalize(spec) or preset_spec("Tęcza")
        self._block = False
        root = QVBoxLayout(self)

        root.addWidget(QLabel(tr("Gotowe wzory")))
        presets = QGridLayout()
        presets.setSpacing(4)
        for n, name in enumerate(GRADIENT_PRESETS):
            b = QToolButton()
            b.setIcon(gradient_icon(preset_spec(name), 44, 22))
            b.setIconSize(QSize(44, 22))
            b.setToolTip(tr(name))
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, nm=name: self._load_preset(nm))
            presets.addWidget(b, n // 8, n % 8)
        root.addLayout(presets)

        body = QHBoxLayout()
        left = QVBoxLayout()
        self.bar = GradientBar(s["stops"])
        left.addWidget(self.bar)
        stop_row = QHBoxLayout()
        self.stop_color = ColorButton(s["stops"][0][1])
        self.stop_pos = QDoubleSpinBox()
        self.stop_pos.setRange(0, 100)
        self.stop_pos.setDecimals(0)
        self.stop_pos.setSuffix("%")
        self.del_btn = QPushButton(tr("Usuń kolor"))
        self.del_btn.setObjectName("Flat")
        rev = QPushButton(tr("Odwróć"))
        rev.setObjectName("Flat")
        stop_row.addWidget(self.stop_color, 1)
        stop_row.addWidget(self.stop_pos)
        stop_row.addWidget(self.del_btn)
        stop_row.addWidget(rev)
        left.addLayout(stop_row)

        form = QFormLayout()
        self.type_combo = QComboBox()
        for k, v in GRAD_TYPES.items():
            self.type_combo.addItem(tr(v), k)
        self.angle = SliderSpin(0, 360, 1, 0, "°")
        self.repeat = SliderSpin(1, 24, 1, 0, "×")
        self.hard = QCheckBox(tr("Ostre pasy (bez przejść)"))
        form.addRow(tr("Typ"), self.type_combo)
        self.angle_label = QLabel(tr("Kąt"))
        form.addRow(self.angle_label, self.angle)
        form.addRow(tr("Powtórzenia"), self.repeat)
        form.addRow("", self.hard)
        left.addLayout(form)
        body.addLayout(left, 3)
        self.preview = GradientPreview()
        body.addWidget(self.preview, 2)
        root.addLayout(body)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("OK"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

        self.bar.changed.connect(self._emit)
        self.bar.selection_changed.connect(self._sync_stop)
        self.bar.color_requested.connect(lambda _i: self.stop_color.click())
        self.stop_color.color_changed.connect(self._set_stop_color)
        self.stop_pos.valueChanged.connect(self._set_stop_pos)
        self.del_btn.clicked.connect(self.bar.remove_current)
        rev.clicked.connect(self._reverse)
        self.type_combo.currentIndexChanged.connect(lambda _i: self._emit())
        self.angle.value_changed.connect(lambda _v: self._emit())
        self.repeat.value_changed.connect(lambda _v: self._emit())
        self.hard.toggled.connect(lambda _v: self._emit())
        self._load(s)
        self.resize(640, 360)

    # ------------------------------------------------------------ state
    def spec(self) -> dict:
        return normalize({"type": self.type_combo.currentData(), "angle": self.angle.value(),
                          "stops": self.bar.stops, "repeat": int(self.repeat.value()),
                          "hard": self.hard.isChecked()}) or preset_spec("Tęcza")

    def _load(self, s: dict) -> None:
        self._block = True
        self.bar.stops = [list(x) for x in s["stops"]]
        self.type_combo.setCurrentIndex(max(0, self.type_combo.findData(s["type"])))
        self.angle.set_value(s["angle"])
        self.repeat.set_value(s["repeat"])
        self.hard.setChecked(s["hard"])
        self._block = False
        self.bar.set_current(0)
        self._emit()

    def _load_preset(self, name: str) -> None:
        self._load(preset_spec(name))

    def _reverse(self) -> None:
        self._load(reversed_spec(self.spec()))

    def _sync_stop(self, i: int) -> None:
        if not self.bar.stops:
            return
        pos, col = self.bar.stops[i]
        self._block = True
        self.stop_color.set_color(col)
        self.stop_pos.setValue(pos * 100)
        self._block = False
        self.del_btn.setEnabled(len(self.bar.stops) > 2)

    def _set_stop_color(self, c: str) -> None:
        if self._block:
            return
        self.bar.stops[self.bar.current][1] = c
        self.bar.update()
        self._emit()

    def _set_stop_pos(self, v: float) -> None:
        if self._block:
            return
        self.bar.stops[self.bar.current][0] = v / 100.0
        self.bar.update()
        self._emit()

    def _emit(self) -> None:
        if self._block:
            return
        s = self.spec()
        conic = s["type"] == "conic"
        radial = s["type"] == "radial"
        self.angle.setEnabled(not radial)
        self.angle_label.setText(tr("Początek") if conic else tr("Kąt"))
        self.preview.set_spec(s)
        self.del_btn.setEnabled(len(self.bar.stops) > 2)
        self.spec_changed.emit(s)


class PaintButton(QWidget):
    """Kolor jednolity albo gradient / tęcza. Sygnał: ``paint_changed(kolor, gradient | None)``."""
    paint_changed = Signal(str, object)

    def __init__(self, color: str = "#ffffff", grad=None, default_type: str = "linear", parent=None):
        super().__init__(parent)
        self._color = color or "#ffffff"
        self._grad = normalize(grad)
        self.default_type = default_type
        self.color_btn = ColorButton(self._color)
        self.grad_btn = QToolButton()
        self.grad_btn.setIconSize(QSize(36, 18))
        self.grad_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.grad_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.grad_btn.setToolTip(tr("Edytuj gradient"))
        self.grad_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.mode_btn = QToolButton()
        self.mode_btn.setIcon(rainbow_icon())
        self.mode_btn.setToolTip(tr("Gradient / tęcza"))
        self.mode_btn.setProperty("tip_key", "Gradient / tęcza")
        self.mode_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.mode_btn.setFixedWidth(30)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        lay.addWidget(self.color_btn, 1)
        lay.addWidget(self.grad_btn, 1)
        lay.addWidget(self.mode_btn)
        self.color_btn.color_changed.connect(self._on_color)
        self.grad_btn.clicked.connect(self.edit_gradient)
        self._build_menu()
        self._refresh()

    # ------------------------------------------------------------ public
    def color(self) -> str:
        return self._color

    def gradient(self) -> dict | None:
        return copy.deepcopy(self._grad)

    def set_color(self, c) -> None:
        if isinstance(c, str) and c:
            self._color = c
            self.color_btn.set_color(c)

    def set_gradient(self, g) -> None:
        self._grad = normalize(g)
        self._refresh()

    def set_paint(self, color: str, grad, emit: bool = True) -> None:
        self.set_color(color)
        self.set_gradient(grad)
        if emit:
            self.paint_changed.emit(self._color, self.gradient())

    # ------------------------------------------------------------ ui
    def _build_menu(self) -> None:
        m = QMenu(self)
        a = m.addAction(tr("Jednolity kolor"))
        a.triggered.connect(lambda: self.set_paint(self._color, None))
        a = m.addAction(rainbow_icon(), tr("Własny gradient…"))
        a.triggered.connect(self.edit_gradient)
        m.addSeparator()
        for name in GRADIENT_PRESETS:
            act = m.addAction(gradient_icon(preset_spec(name), 32, 14), tr(name))
            act.triggered.connect(lambda _=False, nm=name: self._apply_preset(nm))
        self.mode_btn.setMenu(m)

    def _apply_preset(self, name: str) -> None:
        colors, opts = GRADIENT_PRESETS[name]
        spec = preset_spec(name)
        if "type" not in opts:
            spec["type"] = self.default_type
        self.set_paint(first_color(spec, self._color), spec)

    def _refresh(self) -> None:
        g = self._grad is not None
        self.color_btn.setVisible(not g)
        self.grad_btn.setVisible(g)
        if g:
            self.grad_btn.setIcon(gradient_icon(self._grad, 36, 18))
            self.grad_btn.setText(tr(GRAD_TYPES[self._grad["type"]]))

    def _on_color(self, c: str) -> None:
        self._color = c
        if self._grad is None:
            self.paint_changed.emit(c, None)

    def edit_gradient(self) -> None:
        old = (self._color, self.gradient())
        start = self._grad
        if start is None:
            start = preset_spec("Tęcza")
            start["type"] = self.default_type
        dlg = GradientDialog(start, self.window())
        dlg.spec_changed.connect(lambda s: self.set_paint(first_color(s, self._color), s))
        if dlg.exec():
            s = dlg.spec()
            self.set_paint(first_color(s, self._color), s)
        else:
            self.set_paint(old[0], old[1])


__all__ = ["PaintButton", "GradientDialog", "GradientBar", "gradient_icon", "is_gradient"]
