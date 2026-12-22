"""Edytor miejsc bazowych animacji social media: przykładowy kadr 16:9 albo 9:16, na którym przeciągasz animację
i zmieniasz jej rozmiar (Ustawienia → Social media). Logika i zapis: ``studio_hd.video.cta`` (``base_rect``…)."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from studio_hd.core.formats import FORMATS
from studio_hd.i18n import tr
from studio_hd.ui import theme as T
from studio_hd.ui.tips import set_tip
from studio_hd.video import cta as C

HANDLE = 9.0            # połowa pola chwytu narożnika (px ekranu)
SNAP = 6.0              # przyciąganie środka do osi kadru (px ekranu)


class PlaceCanvas(QWidget):
    """Przykładowy kadr z animacją: przeciąganie przesuwa, narożniki zmieniają rozmiar (proporcje stałe)."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.canvas = "landscape"
        self.template = C.DEFAULT_TEMPLATE
        self.spec: dict = {}
        self.place = C.default_place(self.canvas, self.template)
        self._drag = None
        self._img: tuple | None = None
        self.setFixedHeight(360)
        self.setMinimumWidth(320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def show_place(self, canvas: str, template: str, spec: dict, place) -> None:
        self.canvas, self.template, self.spec, self.place = canvas, template, spec, tuple(place)
        self._img = None
        self.update()

    # ------------------------------------------------------------ geometria
    def frame(self) -> QRectF:
        W, H = C.CANVASES[self.canvas][1]
        s = min((self.width() - 2) / W, (self.height() - 2) / H)
        return QRectF((self.width() - W * s) / 2, (self.height() - H * s) / 2, W * s, H * s)

    def item_rect(self) -> QRectF:
        f = self.frame()
        x, y, w, h = C.place_rect(self.place, self.template, f.width(), f.height())
        return QRectF(f.x() + x, f.y() + y, w, h)

    def _corners(self) -> dict[str, QPointF]:
        r = self.item_rect()
        return {"tl": r.topLeft(), "tr": r.topRight(), "bl": r.bottomLeft(), "br": r.bottomRight()}

    def _hit(self, pos: QPointF) -> str | None:
        for k, q in self._corners().items():
            if abs(q.x() - pos.x()) <= HANDLE and abs(q.y() - pos.y()) <= HANDLE:
                return k
        return "move" if self.item_rect().contains(pos) else None

    def _set_rect(self, x: float, y: float, w: float, h: float) -> None:
        """Prostokąt względem kadru (px ekranu) → miejsce przycięte do kadru."""
        f = self.frame()
        raw = C.rect_place((x, y, w, h), f.width(), f.height())
        self.place = C.rect_place(C.place_rect(raw, self.template, f.width(), f.height()), f.width(), f.height())
        self.update()
        self.changed.emit()

    # ------------------------------------------------------------ mysz
    def mousePressEvent(self, e):
        hit = self._hit(e.position()) if e.button() == Qt.MouseButton.LeftButton else None
        if hit:
            self._drag = (hit, e.position(), self.item_rect())
            self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._drag is None:
            hit = self._hit(pos)
            self.setCursor({"move": Qt.CursorShape.SizeAllCursor, "tl": Qt.CursorShape.SizeFDiagCursor,
                            "br": Qt.CursorShape.SizeFDiagCursor, "tr": Qt.CursorShape.SizeBDiagCursor,
                            "bl": Qt.CursorShape.SizeBDiagCursor}.get(hit, Qt.CursorShape.ArrowCursor))
            return
        kind, start, r0 = self._drag
        f = self.frame()
        if kind == "move":
            r = r0.translated(pos - start)
            if abs(r.center().x() - f.center().x()) < SNAP:
                r.translate(f.center().x() - r.center().x(), 0)
            if abs(r.center().y() - f.center().y()) < SNAP:
                r.translate(0, f.center().y() - r.center().y())
            self._set_rect(r.x() - f.x(), r.y() - f.y(), r.width(), r.height())
            return
        # narożnik: przeciwny stoi w miejscu, rozmiar do krawędzi kadru
        left, top = "l" in kind, kind.startswith("t")
        ax, ay = (r0.right() if left else r0.left()), (r0.bottom() if top else r0.top())
        ratio = r0.width() / r0.height()
        w = max((ax - pos.x()) if left else (pos.x() - ax), ((ay - pos.y()) if top else (pos.y() - ay)) * ratio)
        room_w = (ax - f.left()) if left else (f.right() - ax)
        room_h = (ay - f.top()) if top else (f.bottom() - ay)
        w = min(max(w, C.MIN_PLACE_W * f.width()), room_w, room_h * ratio)
        h = w / ratio
        self._set_rect((ax - w if left else ax) - f.x(), (ay - h if top else ay) - f.y(), w, h)

    def mouseReleaseEvent(self, _e):
        self._drag = None
        self.update()

    # ------------------------------------------------------------ rysowanie
    def _scenery(self, p: QPainter, f: QRectF) -> None:
        """Umowny kadr z gry – tylko po to, żeby ocenić położenie i czytelność."""
        sky = QLinearGradient(f.topLeft(), f.bottomLeft())
        sky.setColorAt(0, QColor("#33507a"))
        sky.setColorAt(1, QColor("#c98f6b"))
        p.fillRect(f, sky)
        p.setPen(Qt.PenStyle.NoPen)

        def poly(color: str, pts) -> None:
            p.setBrush(QColor(color))
            p.drawPolygon(QPolygonF([QPointF(f.x() + a * f.width(), f.y() + b * f.height()) for a, b in pts]))
        poly("#3f4f6b", ((0, .62), (.18, .40), (.34, .58), (.55, .34), (.78, .57), (1, .42), (1, 1), (0, 1)))
        poly("#2b3a3f", ((0, .74), (.3, .66), (.62, .73), (1, .64), (1, 1), (0, 1)))
        poly("#1c2629", ((0, .88), (.45, .82), (1, .87), (1, 1), (0, 1)))

    def _covered(self, p: QPainter, f: QRectF) -> None:
        """9:16 – obszary, które w aplikacji zasłaniają przyciski i opis."""
        if self.canvas != "portrait":
            return
        fmt = FORMATS["yt_short"]
        s = f.width() / fmt.w
        font = p.font()
        font.setPixelSize(9)
        p.setFont(font)
        for x, y, w, h, label in fmt.covered:
            r = QRectF(f.x() + x * s, f.y() + y * s, w * s, h * s)
            p.fillRect(r, QColor(0, 0, 0, 95))
            if r.width() < 60:                   # wąski pas przycisków – podpis by się nie zmieścił
                continue
            p.setPen(QColor(255, 255, 255, 170))
            p.drawText(r.adjusted(2, 2, -2, -2), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                       tr(label))

    def _image(self, w: float, h: float) -> tuple[QImage, float, float]:
        dpr = self.devicePixelRatioF()
        key = (max(1, round(w * dpr)), max(1, round(h * dpr)))
        if self._img is None or self._img[0] != key:
            img, mx, my = C.render_frame(self.spec, C.still_time(self.spec), C.TEMPLATES[self.template].dur, *key)
            img.setDevicePixelRatio(dpr)
            self._img = (key, (img, mx / dpr, my / dpr))
        return self._img[1]

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        f, r = self.frame(), self.item_rect()
        self._scenery(p, f)
        self._covered(p, f)
        accent = QColor(T.current_accent())
        if self._drag is not None:                  # osie kadru, gdy środek na nich leży
            p.setPen(QPen(accent, 1, Qt.PenStyle.DashLine))
            if abs(r.center().x() - f.center().x()) < 0.5:
                p.drawLine(QPointF(f.center().x(), f.top()), QPointF(f.center().x(), f.bottom()))
            if abs(r.center().y() - f.center().y()) < 0.5:
                p.drawLine(QPointF(f.left(), f.center().y()), QPointF(f.right(), f.center().y()))
        if self.spec:
            img, mx, my = self._image(r.width(), r.height())
            p.save()
            p.setClipRect(f)
            p.drawImage(QPointF(r.x() - mx, r.y() - my), img)
            p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(T.current().border), 1))
        p.drawRect(f)
        p.setPen(QPen(accent, 1.5))
        p.drawRect(r)
        p.setBrush(QColor("#ffffff"))
        for q in self._corners().values():
            p.drawRect(QRectF(q.x() - 4, q.y() - 4, 8, 8))


def _percent(lo: float, tip: str) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, 100.0)
    s.setDecimals(1)
    s.setSingleStep(0.5)
    s.setSuffix(" %")
    set_tip(s, tip)
    return s


class PlaceEditor(QWidget):
    """Płótno + animacja → miejsce i rozmiar. ``places`` trzyma tylko miejsca zmienione względem domyślnych."""

    changed = Signal()

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.places: dict[tuple[str, str], tuple[float, float, float]] = {}
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        form = QFormLayout()
        self.canvas_box = QComboBox()
        for k, (label, _size) in C.CANVASES.items():
            self.canvas_box.addItem(tr(label), k)
        set_tip(self.canvas_box, "Płótno miejsca bazowego")
        form.addRow(tr("Płótno"), self.canvas_box)
        self.template_box = QComboBox()
        for k, tpl in C.TEMPLATES.items():
            self.template_box.addItem(tr(tpl.label), k)
        set_tip(self.template_box, "Animacja miejsca bazowego")
        self.b_reset = QPushButton(tr("Domyślne miejsce"))
        set_tip(self.b_reset, "Domyślne miejsce")
        self.b_reset.clicked.connect(self.reset)
        pick = QHBoxLayout()
        pick.addWidget(self.template_box, 1)
        pick.addWidget(self.b_reset)
        form.addRow(tr("Animacja"), pick)
        lay.addLayout(form)
        self.view = PlaceCanvas()
        self.view.changed.connect(self._dragged)
        lay.addWidget(self.view)
        row = QHBoxLayout()
        self.x = _percent(0.0, "Środek w poziomie")
        self.y = _percent(0.0, "Środek w pionie")
        self.w = _percent(C.MIN_PLACE_W * 100, "Szerokość animacji")
        for label, s in ((tr("Środek X"), self.x), (tr("Środek Y"), self.y), (tr("Szerokość"), self.w)):
            row.addWidget(QLabel(label))
            row.addWidget(s)
            s.valueChanged.connect(self._typed)
        row.addStretch(1)
        lay.addLayout(row)
        self.canvas_box.currentIndexChanged.connect(lambda _i: self.refresh())
        self.template_box.currentIndexChanged.connect(lambda _i: self.refresh())
        self.refresh()

    def key(self) -> tuple[str, str]:
        return self.canvas_box.currentData(), self.template_box.currentData()

    def select(self, canvas: str | None = None, template: str | None = None) -> None:
        for box, v in ((self.canvas_box, canvas), (self.template_box, template)):
            i = box.findData(v) if v else -1
            if i >= 0:
                box.setCurrentIndex(i)

    def refresh(self) -> None:
        canvas, template = self.key()
        platform = str(self.settings.value("video/cta_platform", "") or "") if self.settings is not None else ""
        spec = C.spec_from_settings(self.settings, template, platform if platform in C.PLATFORMS else
                                    C.DEFAULT_PLATFORM)
        self.view.show_place(canvas, template, spec, self.places.get(self.key()) or C.default_place(canvas, template))
        self._show_values()

    def _show_values(self) -> None:
        self._loading = True
        for s, v in zip((self.x, self.y, self.w), self.view.place):
            s.setValue(v * 100)
        self._loading = False
        self.b_reset.setEnabled(self.key() in self.places)

    def _dragged(self) -> None:
        self.places[self.key()] = self.view.place
        self._show_values()
        self.changed.emit()

    def _typed(self, _v: float) -> None:
        if self._loading:
            return
        canvas, template = self.key()
        size = C.CANVASES[canvas][1]
        raw = (self.x.value() / 100, self.y.value() / 100, self.w.value() / 100)
        self.view.place = C.rect_place(C.place_rect(raw, template, *size), *size)     # nie wychodzi poza kadr
        self.view.update()
        self._dragged()

    def reset(self) -> None:
        if self.places.pop(self.key(), None) is not None:
            self.refresh()
            self.changed.emit()

    # ------------------------------------------------------------ ustawienia
    def load(self, s) -> None:
        found = {(c, t): C.load_place(s, c, t) for c in C.CANVASES for t in C.TEMPLATES}
        self.places = {k: v for k, v in found.items() if v}
        self.refresh()

    def save(self, s) -> None:
        for c in C.CANVASES:
            for t in C.TEMPLATES:
                C.save_place(s, c, t, self.places.get((c, t)))
