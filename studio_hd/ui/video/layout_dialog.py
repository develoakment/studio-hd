"""Okna szablonów pionowych: zaznaczenie kamerki w nagraniu i utworzenie sekwencji 9:16."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.theme import set_role
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import link_hint
from studio_hd.video import shorts_defaults as SDF
from studio_hd.video.layouts import DEFAULT_FACECAM, TEMPLATES

ACCENT = QColor("#7c5cff")


class RectPicker(QWidget):
    """Klatka nagrania z prostokątem do przesuwania (środek), skalowania (narożniki) albo narysowania od nowa."""

    changed = Signal()

    def __init__(self, image: QImage, rect: list[float], parent=None):
        super().__init__(parent)
        self.image = image
        self.rect_n = list(rect)                    # [x, y, w, h] w ułamkach klatki
        self._drag = None
        self.setMinimumSize(560, 315)
        self.setMouseTracking(True)

    def frame(self) -> QRectF:
        iw, ih = max(1, self.image.width()), max(1, self.image.height())
        s = min(self.width() / iw, self.height() / ih)
        w, h = iw * s, ih * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _wrect(self) -> QRectF:
        f = self.frame()
        x, y, w, h = self.rect_n
        return QRectF(f.x() + x * f.width(), f.y() + y * f.height(), w * f.width(), h * f.height())

    def _norm(self, p: QPointF) -> tuple[float, float]:
        f = self.frame()
        return (min(1.0, max(0.0, (p.x() - f.x()) / f.width())), min(1.0, max(0.0, (p.y() - f.y()) / f.height())))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#101014"))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        f = self.frame()
        p.drawImage(f, self.image)
        r = self._wrect()
        p.fillRect(f, QColor(0, 0, 0, 110))
        p.drawImage(r, self.image, QRectF(self.rect_n[0] * self.image.width(), self.rect_n[1] * self.image.height(),
                                          self.rect_n[2] * self.image.width(), self.rect_n[3] * self.image.height()))
        p.setPen(QPen(ACCENT, 2))
        p.drawRect(r)
        p.setBrush(QColor("white"))
        for q in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
            p.drawRect(QRectF(q.x() - 5, q.y() - 5, 10, 10))

    def mousePressEvent(self, e):
        pos = e.position()
        r = self._wrect()
        corners = {"tl": r.topLeft(), "tr": r.topRight(), "bl": r.bottomLeft(), "br": r.bottomRight()}
        hit = next((k for k, q in corners.items() if abs(q.x() - pos.x()) < 9 and abs(q.y() - pos.y()) < 9), None)
        if hit:
            self._drag = ("corner", hit)
        elif r.contains(pos):
            self._drag = ("move", self._norm(pos), list(self.rect_n))
        else:
            x, y = self._norm(pos)
            self._drag = ("new", (x, y))
            self.rect_n = [x, y, 0.01, 0.01]

    def mouseMoveEvent(self, e):
        if self._drag is None:
            return
        x, y = self._norm(e.position())
        kind = self._drag[0]
        rx, ry, rw, rh = self.rect_n
        if kind == "move":
            (sx, sy), r0 = self._drag[1], self._drag[2]
            nx = min(max(0.0, r0[0] + x - sx), 1 - r0[2])
            ny = min(max(0.0, r0[1] + y - sy), 1 - r0[3])
            self.rect_n = [nx, ny, r0[2], r0[3]]
        else:
            if kind == "new":
                ax, ay = self._drag[1]
            else:
                c = self._drag[1]
                ax = rx + rw if "l" in c else rx
                ay = ry + rh if c.startswith("t") else ry
            x0, x1 = sorted((ax, x))
            y0, y1 = sorted((ay, y))
            self.rect_n = [x0, y0, max(0.02, x1 - x0), max(0.02, y1 - y0)]
        self.update()
        self.changed.emit()

    def mouseReleaseEvent(self, _e):
        self._drag = None


class FacecamDialog(QDialog):
    """Zaznaczenie kamerki w nagraniu (zapamiętywane w medium – dla wszystkich szablonów i sekwencji)."""

    def __init__(self, image: QImage, rect: list[float] | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Zaznacz kamerkę w nagraniu"))
        lay = QVBoxLayout(self)
        info = QLabel(tr("Przeciągnij prostokąt na obraz z kamerki. Ustawiasz to raz – szablon pionowy wytnie "
                         "kamerkę z tego miejsca w każdym klipie z tego nagrania."))
        info.setWordWrap(True)
        lay.addWidget(info)
        self.picker = RectPicker(image, rect or DEFAULT_FACECAM)
        lay.addWidget(self.picker, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(820, 560)

    def value(self) -> list[float]:
        return [round(v, 4) for v in self.picker.rect_n]


class VerticalDialog(QDialog):
    """Wybór szablonu pionowego dla nowej sekwencji 9:16 utworzonej z bieżącej – całej albo z highlightu.

    ``ranges`` (etap 8): highlighty [{"uid", "name", "start", "end"}] w sekundach. Jeden – zakres do poprawienia
    w polach „Zakres”. Kilka – „Utwórz” skleja je w **jednego** Shorta (kolejność na osi, ``joined``), a przycisk
    „Osobny Short z każdego” robi Shorta z każdego (``all_selected``).

    ``defaults`` – wartości początkowe z Ustawień (``shorts_defaults.load``), ``project`` – nazwa projektu do wzoru
    nazwy Shorta; ``ranges`` mogą mieć ``"nr"`` – numer highlightu w filmie.
    """

    facecam_requested = Signal()
    settings_requested = Signal()            # odnośnik „Ustawienia → Tryb Wideo”

    def __init__(self, source_name: str, styles: list[str], parent=None, has_facecam: bool = False,
                 ranges: list[dict] | None = None, duration_s: float = 0.0, warn_s: float = 60.0,
                 defaults: dict | None = None, project: str = ""):
        super().__init__(parent)
        self.setWindowTitle(tr("Szablon pionowy (Shorts)"))
        self.ranges = list(ranges or [])
        self.all_selected = False            # „Osobny Short z każdego”
        self.joined = len(self.ranges) > 1   # kilka highlightów – domyślnie jeden sklejony Short
        self.warn_s = warn_s
        self.source_name, self.project_name = source_name, project
        self.defaults = dict(defaults or SDF.defaults())
        form = QFormLayout(self)
        if self.ranges:
            r0 = self.ranges[0]
            head = tr("Short 1080×1920 z highlightu „{name}”.").format(name=r0["name"]) if len(self.ranges) == 1 else                 tr("Jeden Short 1080×1920 z {n} highlightów sklejonych w kolejności na osi.").format(n=len(self.ranges))
            form.addRow(QLabel(head))
        else:
            form.addRow(QLabel(tr("Nowa sekwencja 1080×1920 z sekwencji „{name}”.").format(name=source_name)))
        self.template = QComboBox()
        for k, label in TEMPLATES.items():
            self.template.addItem(tr(label), k)
        set_tip(self.template, "Szablon pionowy")
        form.addRow(tr("Szablon"), self.template)
        self.share = QSpinBox()
        self.share.setRange(20, 60)
        self.share.setSuffix(" %")
        set_tip(self.share, "Wysokość kamerki")
        form.addRow(tr("Kamerka – wysokość"), self.share)
        self.b_cam = QPushButton(tr("Zaznacz kamerkę w nagraniu…"))
        set_tip(self.b_cam, "Zaznacz kamerkę w nagraniu")
        self.b_cam.clicked.connect(self.facecam_requested.emit)
        self.cam_state = QLabel()
        self.set_facecam_state(has_facecam)
        form.addRow(self.b_cam, self.cam_state)
        self.top = QLineEdit()
        set_tip(self.top, "Napis u góry")
        self.bottom = QLineEdit()
        set_tip(self.bottom, "Napis na dole")
        self.style = QComboBox()
        for s in styles:
            self.style.addItem(s)
        set_tip(self.style, "Styl napisów")
        form.addRow(tr("Napis u góry"), self.top)
        form.addRow(tr("Napis na dole"), self.bottom)
        form.addRow(tr("Styl napisów"), self.style)
        self.blur_bg = QCheckBox(tr("Rozmyte tło zamiast czarnych pasów"))
        set_tip(self.blur_bg, "Rozmyte tło zamiast czarnych pasów")
        form.addRow(self.blur_bg)
        self.top_from_name = QCheckBox(tr("Napis u góry = nazwa highlightu"))
        set_tip(self.top_from_name, "Napis u góry = nazwa highlightu")
        self._own_top = ""                   # własny napis u góry – wraca po odznaczeniu pola
        self.top_from_name.toggled.connect(self._top_mode)
        self.range_start = QDoubleSpinBox()
        self.range_end = QDoubleSpinBox()
        for sp, key in ((self.range_start, "Początek zakresu Shorta"), (self.range_end, "Koniec zakresu Shorta")):
            sp.setDecimals(2)
            sp.setSingleStep(0.5)
            sp.setRange(0.0, max(0.01, duration_s))
            sp.setSuffix(" s")
            set_tip(sp, key)
            sp.valueChanged.connect(self._range_info)
        self.range_len = QLabel()
        if self.joined:
            form.addRow(self.top_from_name)
            form.addRow(tr("Długość"), self.range_len)
            self._joined_info()
        elif self.ranges:
            form.addRow(self.top_from_name)
            self.range_start.setValue(self.ranges[0]["start"])
            self.range_end.setValue(self.ranges[0]["end"])
            row = QHBoxLayout()
            row.addWidget(self.range_start)
            row.addWidget(QLabel("–"))
            row.addWidget(self.range_end)
            row.addWidget(self.range_len, 1)
            form.addRow(tr("Zakres"), row)
            self._range_info()
        self.name = QLineEdit()
        form.addRow(tr("Nazwa"), self.name)
        form.addRow(link_hint(tr("Szablon bazowy, napisy i wzór nazwy Shorta ustawisz w {link}."),
                              tr("Ustawienia → Tryb Wideo → Shortsy"), self.settings_requested.emit))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Utwórz"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.b_all = None
        if self.joined:
            self.b_all = QPushButton(tr("Osobny Short z każdego ({n})").format(n=len(self.ranges)))
            set_tip(self.b_all, "Osobny Short z każdego")
            self.b_all.clicked.connect(self._accept_all)
            bb.addButton(self.b_all, QDialogButtonBox.ButtonRole.ActionRole)
        form.addRow(bb)
        self._rows = form
        self.template.currentIndexChanged.connect(self._sync)
        self.set_defaults(self.defaults)
        self._sync()

    def set_defaults(self, d: dict) -> None:
        """Wartości z Ustawień → Tryb Wideo → Shortsy (otwarcie okna i powrót z Ustawień po zmianie)."""
        self.defaults = dict(d)
        self.template.setCurrentIndex(max(0, self.template.findData(d["template"])))
        self.share.setValue(d["facecam_share"])
        self.bottom.setText(d["bottom_text"])
        self.style.setCurrentIndex(max(0, self.style.findText(d["style"])))
        self.blur_bg.setChecked(d["blur_bg"])
        self.top_from_name.setChecked(False)
        self.top.setText(d["top_text"])
        self.top_from_name.setChecked(bool(self.ranges) and d["top_from_name"])
        self.name.setText(self.default_name())

    def _top_mode(self, from_name: bool) -> None:
        if from_name:
            self._own_top = self.top.text()
        self.top.setText(self.highlight_name() if from_name else self._own_top)
        self.top.setEnabled(not from_name)

    def highlight_name(self) -> str:
        """Nazwa highlightu (kilku sklejonych – „H1 + H2…”)."""
        return self.default_joined_name() if len(self.ranges) > 1 else self.ranges[0]["name"] if self.ranges else ""

    def auto_name(self, r: dict) -> str:
        """Nazwa Shorta z jednego highlightu według wzoru z Ustawień."""
        return SDF.short_name(self.defaults["name_pattern"], r["name"], self.source_name, self.project_name,
                              r.get("nr") or self.ranges.index(r) + 1)

    def default_name(self) -> str:
        if not self.ranges:
            return tr("{name} – Shorts").format(name=self.source_name)
        first = min(self.ranges, key=lambda r: r["start"])
        return self.auto_name(first) if len(self.ranges) == 1 else SDF.short_name(
            self.defaults["name_pattern"], self.highlight_name(), self.source_name, self.project_name,
            first.get("nr") or 1)

    def _accept_all(self) -> None:
        self.all_selected, self.joined = True, False
        self.accept()

    def joined_length(self) -> float:
        """Długość Shorta z połączonych highlightów (sekundy; nachodzące zakresy liczone raz)."""
        total, end = 0.0, float("-inf")
        for a, b in sorted((r["start"], r["end"]) for r in self.ranges):
            a = max(a, end)
            if b > a:
                total += b - a
            end = max(end, b)
        return total

    def default_joined_name(self) -> str:
        """„H1 + H2…” w kolejności na osi."""
        return " + ".join(r["name"] for r in sorted(self.ranges, key=lambda r: r["start"]) if r["name"])

    def joined_name(self) -> str:
        """Nazwa połączonego Shorta: z pola „Nazwa” (puste – według wzoru, domyślnie „H1 + H2…”)."""
        return self.name.text().strip() or self.default_name()

    def _joined_info(self) -> None:
        total = self.joined_length()
        txt = f"{total:.1f} s".replace(".", ",")
        if total > self.warn_s:
            self.range_len.setText(txt + "  ·  " + tr("ponad 60 s – za długi na klasycznego Shorta"))
            set_role(self.range_len, "Warn")
        else:
            self.range_len.setText(txt)
            set_role(self.range_len, "Dim")

    def span(self) -> tuple[float, float]:
        """Poprawiony zakres pierwszego highlightu (sekundy)."""
        a, b = self.range_start.value(), self.range_end.value()
        return (a, b) if b > a else (b, a)

    def _range_info(self, *_a) -> None:
        a, b = self.span()
        txt = f"{b - a:.1f} s".replace(".", ",")
        if b - a > self.warn_s:
            self.range_len.setText(txt + "  ·  " + tr("ponad 60 s – za długi na klasycznego Shorta"))
            set_role(self.range_len, "Warn")
        else:
            self.range_len.setText(txt)
            set_role(self.range_len, "Dim")

    def set_facecam_state(self, ok: bool) -> None:
        self.cam_state.setText(tr("ustawiona") if ok else tr("domyślnie: prawy górny róg"))

    def _sync(self) -> None:
        cam = self.template.currentData() == "facecam"
        for w in (self.share, self.b_cam, self.cam_state):
            w.setVisible(cam)
            lab = self._rows.labelForField(w)
            if lab is not None:
                lab.setVisible(cam)
        self.blur_bg.setVisible(not cam)
        self.top_from_name.setVisible(not cam and bool(self.ranges))
        for w in (self.top, self.bottom, self.style):
            w.setVisible(not cam)
            lab = self._rows.labelForField(w)
            if lab is not None:
                lab.setVisible(not cam)
        self.adjustSize()
