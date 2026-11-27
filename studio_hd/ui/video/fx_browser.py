"""Kafelki biblioteki Trybu Wideo (jak w Filmorze): Tytuły, Przejścia, Efekty – siatka z miniaturą.

Kafelek przeciągnięty na oś czasu: przejście – na cięcie między klipami (cięcie pod kursorem się podświetla),
efekt / kolor – na klip, tytuł – napis w miejscu upuszczenia. Kliknięcie kafelka: przejście na cięciach
zaznaczonego klipu (albo najbliższym głowicy), efekt / kolor – na zaznaczone klipy, tytuł – napis w miejscu głowicy.
Przejścia i efekty niosą własny typ MIME (``FX_MIME``), tytuły – ``ITEM_MIME`` („title:<preset>”).

Etap 15: kafelki układają się w kolumny według szerokości panelu (``FlowLayout``), panele mają kategorie i filtr
tekstu (``TilePanel.apply_filter``) dla wspólnego panelu biblioteki (``library_panel.py``).
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QMimeData, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QDoubleSpinBox, QLabel, QLayout, QScrollArea, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from studio_hd.canvas.view import ITEM_MIME
from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip
from studio_hd.video import transitions as TR
from studio_hd.video import vfilters as VF
from studio_hd.video import vfx as VFX

FX_MIME = "application/x-studiohd-fx"
THUMB = QSize(96, 54)
THUMB_LARGE = QSize(144, 81)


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


def decode_items(md) -> list[str]:
    """Klucze kafelków spoza bazy assetów (``ITEM_MIME``): „seq:<uid>”, „ref:<uid>”, „shape:<rodzaj>”, „title:<id>”."""
    if md is None or not md.hasFormat(ITEM_MIME):
        return []
    keys = bytes(md.data(ITEM_MIME)).decode("utf-8").split(",")
    return [k for k in keys if k.split(":", 1)[0] in ("seq", "ref", "shape", "title") and ":" in k]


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
    if kind == "chroma":                             # zielona ziemia znika – pod spodem szachownica
        arr, alpha = VFX.chroma_key(base, (0x2f, 0x9e, 0x44), 0.4, 0.2, 0.5)
        out = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        p = QPainter(out)
        for y in range(0, h, 9):
            for x in range(0, w, 9):
                p.fillRect(x, y, 9, 9, QColor("#3a3a46") if (x // 9 + y // 9) % 2 else QColor("#24242c"))
        arr = np.ascontiguousarray(arr)
        arr[..., 3] = alpha
        p.drawImage(0, 0, _qimg(arr))
        p.end()
        return out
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


def title_thumbnail(preset: str, w: int = 192, h: int = 108) -> QImage:
    """Napis „Tytuł” w chwili animacji presetu (wejście w 55 %, pętla w 0,3 s) na ciemnym tle."""
    from studio_hd.video.presets import PRESETS
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    bg = QLinearGradient(0, 0, w, h)
    bg.setColorAt(0, QColor("#2a2440"))
    bg.setColorAt(1, QColor("#14141a"))
    p = QPainter(img)
    p.fillRect(0, 0, w, h, bg)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    pr = PRESETS[preset]
    rect = [w * 0.15, h * 0.3, w * 0.7, h * 0.4]
    try:
        d = pr.fn(0.3 if "loop" in pr.kinds else 0.55, {"w": w, "h": h, "rect": rect}) or {}
    except Exception:  # noqa: BLE001 – miniatura to tylko podpowiedź
        d = {}
    text = tr("Tytuł")
    rev = d.get("reveal")
    if isinstance(rev, (int, float)) and 0 <= rev < 1:
        text = text[:max(1, int(round(len(text) * rev)))]
    elif isinstance(rev, (tuple, list)) and rev and isinstance(rev[0], (int, float)) and rev[0] < 1:
        text = text[:max(1, int(round(len(text) * rev[0])))]
    f = QFont("Segoe UI")
    f.setPixelSize(int(h * 0.3))
    f.setBold(True)
    path = QPainterPath()
    path.addText(0, 0, f, text)
    br = path.boundingRect()
    p.translate(w / 2 + float(d.get("dx", 0) or 0) * 0.3, h / 2 + float(d.get("dy", 0) or 0) * 0.3)
    p.rotate(float(d.get("rot", 0) or 0))
    sc = float(d.get("scale", 1) or 1)
    p.scale(sc, sc)
    p.translate(-br.center())
    p.setOpacity(max(0.15, min(1.0, float(d.get("opacity", 1) if d.get("opacity") is not None else 1))))
    glow = float(d.get("glow", 0) or 0)
    if glow:
        p.setPen(QPen(QColor(124, 92, 255, 160), 6))
        p.drawPath(path)
    p.setPen(QPen(QColor("#000000"), 3))
    p.drawPath(path)
    p.fillPath(path, QColor("#ffffff"))
    p.end()
    return img


# ---------------------------------------------------------------- układ płynący

class FlowLayout(QLayout):
    """Elementy w wierszach, zawijane do szerokości (przykład Qt „Flow Layout”)."""

    def __init__(self, parent=None, spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._space = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, r):
        super().setGeometry(r)
        self._do(r, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do(self, r: QRect, test: bool) -> int:
        m = self.contentsMargins()
        x, y = r.x() + m.left(), r.y() + m.top()
        right = r.right() - m.right()
        line = 0
        for it in self._items:
            wid = it.widget()
            if wid is not None and wid.isHidden():
                continue
            hint = it.sizeHint()
            nx = x + hint.width() + self._space
            if nx - self._space > right and line > 0:
                x = r.x() + m.left()
                y += line + self._space
                nx = x + hint.width() + self._space
                line = 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x = nx
            line = max(line, hint.height())
        return y + line - r.y() + m.bottom()


# ---------------------------------------------------------------- kafelek

class Tile(QToolButton):
    """Kafelek z miniaturą i podpisem; przeciągnięcie niesie ``payload`` (``mime``, domyślnie FX_MIME)."""

    def __init__(self, image: QImage, label: str, payload: bytes | None, parent=None, mime: str = FX_MIME):
        super().__init__(parent)
        self.payload, self.mime = payload, mime
        self.image = image
        self.setIcon(QIcon(QPixmap.fromImage(image)))
        self.setText(label)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setAutoRaise(True)
        self.set_large(False)
        self._press: QPoint | None = None

    def set_large(self, on: bool) -> None:
        sz = THUMB_LARGE if on else THUMB
        self.setIconSize(sz)
        text_w = self.fontMetrics().horizontalAdvance(self.text()) + 18     # podpis bez „…”, ale z limitem
        self.setFixedWidth(max(sz.width() + 18, min(text_w, sz.width() + 110)))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.payload is not None and self._press is not None and \
                (e.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance():
            self._press = None
            self.setDown(False)
            md = QMimeData()
            md.setData(self.mime, self.payload)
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


class TilePanel(QWidget):
    """Kafelki z podpowiedzią u góry, w układzie płynącym; kategorie i filtr tekstu dla panelu biblioteki.

    ``CATEGORIES`` – [(klucz, etykieta)] w kolejności drzewa; kafelek należy do jednej kategorii."""

    CATEGORIES: list[tuple[str, str]] = []

    def __init__(self, info: str, parent=None):
        super().__init__(parent)
        lay0 = QVBoxLayout(self)
        lay0.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        lay0.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        self.body_layout = lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        self.info = QLabel(info)
        self.info.setWordWrap(True)
        self.info.setStyleSheet("color:#9a9aab;")
        lay.addWidget(self.info)
        self.flow_host = QWidget()
        self.flow_host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.flow = FlowLayout(self.flow_host, 4)
        lay.addWidget(self.flow_host)
        self.empty = QLabel(tr("Nic nie pasuje do wyszukiwania."))
        self.empty.setStyleSheet("color:#9a9aab;")
        self.empty.setVisible(False)
        lay.addWidget(self.empty)
        lay.addStretch(1)
        self.entries: list[tuple[QWidget, str, str]] = []   # (kafelek, kategoria, tekst do wyszukiwania)
        self.category: str | None = None
        self.text = ""

    def add_tile(self, tile: QWidget, category: str, text: str) -> None:
        self.flow.addWidget(tile)
        self.entries.append((tile, category, text.lower()))

    def bar_widgets(self) -> list[QWidget]:
        """Dodatkowe pola w pasku nad siatką (np. długość przejścia)."""
        return []

    def categories(self) -> list[tuple[str, str, int, str | None]]:
        counts: dict[str, int] = {}
        for _t, cat, _x in self.entries:
            counts[cat] = counts.get(cat, 0) + 1
        out = [("", tr("Wszystkie"), len(self.entries), None)]
        return out + [(k, tr(label), counts[k], None) for k, label in self.CATEGORIES if counts.get(k)]

    def apply_filter(self, category: str | None, text: str) -> None:
        self.category, self.text = category or None, (text or "").strip().lower()
        shown = 0
        for tile, cat, txt in self.entries:
            vis = (self.category is None or cat == self.category) and all(w in txt for w in self.text.split())
            tile.setVisible(vis)
            shown += vis
        self.empty.setVisible(shown == 0)
        self.flow.invalidate()

    def visible_tiles(self) -> list[QWidget]:
        return [t for t, _c, _x in self.entries if not t.isHidden()]

    def set_large(self, on: bool) -> None:
        for tile, _c, _x in self.entries:
            if isinstance(tile, Tile):
                tile.set_large(on)
        self.flow.invalidate()


class TransitionsPanel(TilePanel):
    """Zakładka „Przejścia”."""
    chosen = Signal(str, str)              # rodzaj, kierunek
    duration_changed = Signal(float)       # domyślna długość (s)

    CATEGORIES = [(k, d.label) for k, d in TR.KINDS.items()]

    def __init__(self, duration_s: float = TR.DEFAULT_DUR_S, parent=None):
        super().__init__(tr("Przeciągnij przejście na cięcie między dwoma klipami albo kliknij, aby dodać je na "
                            "cięciach zaznaczonego klipu (bez zaznaczenia – na cięciu najbliższym głowicy)."), parent)
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.1, 5.0)
        self.duration.setSingleStep(0.1)
        self.duration.setDecimals(1)
        self.duration.setSuffix(" s")
        self.duration.setPrefix(tr("Długość") + " ")
        self.duration.setValue(duration_s)
        set_tip(self.duration, "Domyślna długość przejścia")
        self.duration.valueChanged.connect(self.duration_changed.emit)
        self.tiles: dict[tuple[str, str], Tile] = {}
        for kind, d in TR.TILES:
            label = tr(TR.KINDS[kind].label) + (" " + TR.tile_label(kind, d).split(" ")[-1] if d else "")
            t = Tile(TR.thumbnail(kind, d, THUMB_LARGE.width(), THUMB_LARGE.height()), label, encode("trans", kind, d))
            set_tip(t, trans_tip(kind))
            t.clicked.connect(lambda _c=False, k=kind, dd=d: self.chosen.emit(k, dd))
            self.tiles[(kind, d)] = t
            self.add_tile(t, kind, label)

    def bar_widgets(self) -> list[QWidget]:
        return [self.duration]


class EffectsPanel(TilePanel):
    """Zakładka „Efekty”: efekty klipu i presety kolorystyczne."""
    effect_chosen = Signal(str)
    color_chosen = Signal(str)

    CATEGORIES = [("fx", "Efekty"), ("color", "Kolor")]

    def __init__(self, parent=None):
        super().__init__(tr("Przeciągnij efekt albo kolor na klip na osi czasu albo kliknij, aby dodać go do "
                            "zaznaczonych klipów. Ustawienia zmienisz w panelu Właściwości."), parent)
        self.fx_tiles: dict[str, Tile] = {}
        for kind in VFX.FX_ORDER:
            t = Tile(fx_thumbnail(kind), tr(VFX.FX[kind].label), encode("fx", kind))
            set_tip(t, fx_tip(kind))
            t.clicked.connect(lambda _c=False, k=kind: self.effect_chosen.emit(k))
            self.fx_tiles[kind] = t
            self.add_tile(t, "fx", tr(VFX.FX[kind].label))
        self.color_tiles: dict[str, Tile] = {}
        for name in VF.PRESETS:
            t = Tile(color_thumbnail(name), tr(name), encode("color", name))
            set_tip(t, color_tip(name))
            t.clicked.connect(lambda _c=False, n=name: self.color_chosen.emit(n))
            self.color_tiles[name] = t
            self.add_tile(t, "color", tr(name))
