"""Zakładki „Przejścia” i „Efekty” (jak biblioteka w Filmorze): siatka kafelków z miniaturą.

Kafelek przeciągnięty na oś czasu: przejście – na cięcie między klipami (cięcie pod kursorem się podświetla),
efekt / kolor – na klip. Kliknięcie kafelka: przejście na cięciach zaznaczonego klipu (albo najbliższym głowicy),
efekt / kolor – na zaznaczone klipy. Przeciąganie niesie własny typ MIME (``FX_MIME``), nie asset biblioteki.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QMimeData, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QIcon, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QScrollArea,
                               QToolButton, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip
from studio_hd.video import transitions as TR
from studio_hd.video import vfilters as VF
from studio_hd.video import vfx as VFX

FX_MIME = "application/x-studiohd-fx"
THUMB = QSize(96, 54)


def encode(*parts: str) -> bytes:
    """„trans|slide|left”, „fx|shake”, „color|Kino”."""
    return "|".join(parts).encode("utf-8")


def decode(md) -> tuple[str, ...] | None:
    if md is None or not md.hasFormat(FX_MIME):
        return None
    parts = tuple(bytes(md.data(FX_MIME)).decode("utf-8").split("|"))
    if len(parts) < 2 or parts[0] not in ("trans", "fx", "color"):
        return None
    return parts


def trans_tip(kind: str) -> str:
    return "Przejście – " + TR.KINDS[kind].label


def fx_tip(kind: str) -> str:
    return "Efekt – " + VFX.FX[kind].label


def color_tip(name: str) -> str:
    return "Kolor – " + name


# ---------------------------------------------------------------- miniatury

def sample_scene(w: int = THUMB.width(), h: int = THUMB.height()) -> np.ndarray:
    """Mała scena BGRA (niebo, słońce, ziemia) do podglądu efektów i kolorów."""
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    sky = QLinearGradient(0, 0, 0, h * 0.65)
    sky.setColorAt(0, QColor("#2b6cd4"))
    sky.setColorAt(1, QColor("#9ad0f5"))
    p.fillRect(0, 0, w, int(h * 0.65) + 1, sky)
    p.setBrush(QColor("#ffd43b"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPoint(int(w * 0.72), int(h * 0.3)), int(h * 0.14), int(h * 0.14))
    p.fillRect(0, int(h * 0.65), w, h, QColor("#2f9e44"))
    p.setBrush(QColor("#e8590c"))
    p.drawRect(int(w * 0.15), int(h * 0.45), int(w * 0.18), int(h * 0.3))
    p.end()
    ptr = img.constBits()
    return np.frombuffer(ptr, np.uint8, count=img.bytesPerLine() * h).reshape(h, img.bytesPerLine() // 4, 4)[:, :w].copy()


def _qimg(arr: np.ndarray) -> QImage:
    return QImage(arr.data, arr.shape[1], arr.shape[0], arr.strides[0], QImage.Format.Format_ARGB32).copy()


def fx_thumbnail(kind: str) -> QImage:
    base = sample_scene()
    h, w = base.shape[:2]
    if kind == "glitch":
        return _qimg(VFX.glitch(base, 0.9, 7))
    img = _qimg(base)
    if kind == "blur":
        return TR.blurred(img, 5.0)
    out = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(QColor(0, 0, 0))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if kind == "shake":
        p.translate(w / 2, h / 2)
        p.rotate(-4)
        p.scale(1.08, 1.08)
        p.translate(-w / 2 + 3, -h / 2 - 2)
        p.drawImage(0, 0, img)
    else:                                            # błysk
        p.drawImage(0, 0, img)
        p.fillRect(0, 0, w, h, QColor(255, 255, 255, 170))
    p.end()
    return out


def color_thumbnail(name: str) -> QImage:
    from PySide6.QtCore import QRectF
    base = sample_scene()
    arr, vign = VF.apply(base, VF.PRESETS[name])
    img = _qimg(np.ascontiguousarray(arr))
    if vign:
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        for a, s in vign:
            p.drawImage(QRectF(0, 0, img.width(), img.height()), VF.vignette_mask(a, s))
        p.end()
    return img


# ---------------------------------------------------------------- kafelek

class Tile(QToolButton):
    """Kafelek z miniaturą i podpisem; przeciągnięcie niesie ``payload`` (FX_MIME)."""

    def __init__(self, image: QImage, label: str, payload: bytes, parent=None):
        super().__init__(parent)
        self.payload = payload
        self.setIcon(QIcon(QPixmap.fromImage(image)))
        self.setIconSize(THUMB)
        self.setText(label)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setAutoRaise(True)
        self.setFixedWidth(THUMB.width() + 18)
        self._press: QPoint | None = None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press is not None and (e.position().toPoint() - self._press).manhattanLength() >= \
                QApplication.startDragDistance():
            self._press = None
            self.setDown(False)
            md = QMimeData()
            md.setData(FX_MIME, self.payload)
            drag = QDrag(self)
            drag.setMimeData(md)
            drag.setPixmap(self.icon().pixmap(THUMB))
            drag.setHotSpot(QPoint(THUMB.width() // 2, THUMB.height() // 2))
            drag.exec(Qt.DropAction.CopyAction)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press = None
        super().mouseReleaseEvent(e)


def _grid_panel(info: str) -> tuple[QWidget, QVBoxLayout]:
    outer = QWidget()
    ol = QVBoxLayout(outer)
    ol.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    ol.addWidget(scroll)
    body = QWidget()
    scroll.setWidget(body)
    lay = QVBoxLayout(body)
    lay.setContentsMargins(8, 8, 8, 8)
    lab = QLabel(info)
    lab.setWordWrap(True)
    lab.setStyleSheet("color:#9a9aab;")
    lay.addWidget(lab)
    return outer, lay


def _add_grid(lay: QVBoxLayout, tiles: list[QWidget], cols: int = 2) -> None:
    grid = QGridLayout()
    grid.setSpacing(4)
    for i, t in enumerate(tiles):
        grid.addWidget(t, i // cols, i % cols)
    lay.addLayout(grid)


class TransitionsPanel(QWidget):
    """Zakładka „Przejścia”."""
    chosen = Signal(str, str)              # rodzaj, kierunek
    duration_changed = Signal(float)       # domyślna długość (s)

    def __init__(self, duration_s: float = TR.DEFAULT_DUR_S, parent=None):
        super().__init__(parent)
        lay0 = QVBoxLayout(self)
        lay0.setContentsMargins(0, 0, 0, 0)
        panel, lay = _grid_panel(tr("Przeciągnij przejście na cięcie między dwoma klipami albo kliknij, aby dodać je "
                                    "na cięciach zaznaczonego klipu (bez zaznaczenia – na cięciu najbliższym "
                                    "głowicy)."))
        lay0.addWidget(panel)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Długość")))
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.1, 5.0)
        self.duration.setSingleStep(0.1)
        self.duration.setDecimals(1)
        self.duration.setSuffix(" s")
        self.duration.setValue(duration_s)
        set_tip(self.duration, "Domyślna długość przejścia")
        self.duration.valueChanged.connect(self.duration_changed.emit)
        row.addWidget(self.duration)
        row.addStretch(1)
        lay.addLayout(row)
        self.tiles: dict[tuple[str, str], Tile] = {}
        tiles = []
        for kind, d in TR.TILES:
            t = Tile(TR.thumbnail(kind, d, THUMB.width(), THUMB.height()), tr(TR.KINDS[kind].label) +
                     (" " + TR.tile_label(kind, d).split(" ")[-1] if d else ""), encode("trans", kind, d))
            set_tip(t, trans_tip(kind))
            t.clicked.connect(lambda _c=False, k=kind, dd=d: self.chosen.emit(k, dd))
            self.tiles[(kind, d)] = t
            tiles.append(t)
        _add_grid(lay, tiles)
        lay.addStretch(1)


class EffectsPanel(QWidget):
    """Zakładka „Efekty”: efekty klipu i presety kolorystyczne."""
    effect_chosen = Signal(str)
    color_chosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay0 = QVBoxLayout(self)
        lay0.setContentsMargins(0, 0, 0, 0)
        panel, lay = _grid_panel(tr("Przeciągnij efekt albo kolor na klip na osi czasu albo kliknij, aby dodać go do "
                                    "zaznaczonych klipów. Ustawienia zmienisz w panelu Właściwości."))
        lay0.addWidget(panel)
        self.fx_tiles: dict[str, Tile] = {}
        tiles = []
        for kind in VFX.FX_ORDER:
            t = Tile(fx_thumbnail(kind), tr(VFX.FX[kind].label), encode("fx", kind))
            set_tip(t, fx_tip(kind))
            t.clicked.connect(lambda _c=False, k=kind: self.effect_chosen.emit(k))
            self.fx_tiles[kind] = t
            tiles.append(t)
        _add_grid(lay, tiles)
        head = QLabel(tr("Kolor"))
        head.setStyleSheet("font-weight:600; margin-top:8px;")
        lay.addWidget(head)
        self.color_tiles: dict[str, Tile] = {}
        tiles = []
        for name in VF.PRESETS:
            t = Tile(color_thumbnail(name), tr(name), encode("color", name))
            set_tip(t, color_tip(name))
            t.clicked.connect(lambda _c=False, n=name: self.color_chosen.emit(n))
            self.color_tiles[name] = t
            tiles.append(t)
        _add_grid(lay, tiles)
        lay.addStretch(1)
