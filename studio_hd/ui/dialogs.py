"""Okna dialogowe: ekran startowy, eksport, warianty, podgląd w feedzie, ustawienia, narzędzia."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSpinBox,
                               QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from studio_hd.core.formats import FORMATS, get_format
from studio_hd.core.project import read_mode
from studio_hd.i18n import LANGUAGES, tr
from studio_hd.ui.icons import icon, pixmap
from studio_hd.ui.layouts_gallery import LayoutsGallery
from studio_hd.ui.theme import ACCENTS
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import SliderSpin, hint


# ---------------------------------------------------------------- start screen
def _shape_pixmap(w: int, h: int, size: int = 70) -> QPixmap:
    """Prostokąt w proporcjach formatu (karty formatów Grafiki i sekwencji)."""
    s = (size - 10) / max(1, w, h)
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QColor("#7c5cff"))
    p.setBrush(QColor(124, 92, 255, 50))
    rw, rh = w * s, h * s
    p.drawRoundedRect(QRectF((size - rw) / 2, (size - rh) / 2, rw, rh), 4, 4)
    p.end()
    return pm


def _is_activate_key(e) -> bool:
    return e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)


class _SizeCard(QFrame):
    """Karta formatu: kształt proporcji (albo ikona), nazwa i rozmiar. Klik / Enter → ``clicked(key)``."""
    clicked = Signal(str)

    def __init__(self, key: str, title: str, detail: str, w: int = 0, h: int = 0, icon_name: str = ""):
        super().__init__()
        self.key = key
        self.setObjectName("Card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(150, 150)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        shape = QLabel()
        shape.setPixmap(pixmap(icon_name, "#7c5cff", 44) if icon_name else _shape_pixmap(w, h))
        shape.setAlignment(Qt.AlignmentFlag.AlignCenter)
        shape.setMinimumHeight(70)
        shape.setStyleSheet("background:transparent;")
        lay.addWidget(shape)
        n = QLabel(title)
        n.setWordWrap(True)
        n.setAlignment(Qt.AlignmentFlag.AlignCenter)
        n.setStyleSheet("font-weight:600;background:transparent;")
        lay.addWidget(n)
        d = QLabel(detail)
        d.setObjectName("Hint")
        d.setWordWrap(True)
        d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        d.setStyleSheet("background:transparent;")
        lay.addWidget(d)

    def mousePressEvent(self, e):
        self.clicked.emit(self.key)

    def keyPressEvent(self, e):
        if _is_activate_key(e):
            self.clicked.emit(self.key)
            return
        super().keyPressEvent(e)


class _FormatCard(_SizeCard):
    """Format Grafiki (``core/formats.FORMATS``)."""

    def __init__(self, key: str):
        f = FORMATS[key]
        super().__init__(key, tr(f.name), f"{f.w} × {f.h}", f.w, f.h)
        self.setProperty("format_key", key)


class _ModeCard(QFrame):
    """Duża karta trybu w pierwszym kroku okna startowego."""
    clicked = Signal(str)

    def __init__(self, mode: str, icon_name: str, title: str, sub: str, tip: str):
        super().__init__()
        self.mode = mode
        self.setObjectName("ModeCard")
        self.setProperty("start_card", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(290, 190)
        set_tip(self, tip)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(pixmap(icon_name, "#7c5cff", 56))
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic.setStyleSheet("background:transparent;")
        lay.addWidget(ic)
        t = QLabel(title)
        t.setObjectName("Heading")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t.setStyleSheet("background:transparent;")
        lay.addWidget(t)
        s = QLabel(sub)
        s.setObjectName("Hint")
        s.setWordWrap(True)
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s.setStyleSheet("background:transparent;")
        lay.addWidget(s)

    def mousePressEvent(self, e):
        self.clicked.emit(self.mode)

    def keyPressEvent(self, e):
        if _is_activate_key(e):
            self.clicked.emit(self.mode)
            return
        super().keyPressEvent(e)


def _video_preset_title(label: str) -> str:
    """„YouTube 16:9 – 1080p 60 kl/s” → „YouTube 16:9” (rozmiar i kl/s są w drugim wierszu karty)."""
    return tr(label).split(" – ")[0]


class StartDialog(QDialog):
    """Okno startowe w dwóch krokach: tryb (Grafika / Wideo) → format.

    Wynik w atrybutach ``action`` ('new' | 'layout' | 'open' | 'recover' | 'discard_recover') i ``payload``.
    Dla 'new': ``{"mode": "graphics", "format": k, "w"?, "h"?}`` albo
    ``{"mode": "video", "seq": {"w", "h", "fps": "60/1", "name"} | None (= dopasuj do nagrania), "name"}``.
    """

    SIZES = {"mode": (760, 500), "graphics": (1080, 720), "video": (600, 560)}
    RECENT_COUNT = 5

    def __init__(self, recent: list[str], autosaves: list[dict], parent=None, settings=None,
                 modes: dict[str, str] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Studio-HD")
        self.action = None
        self.payload = None
        self.settings = settings if settings is not None else getattr(parent, "settings", None)
        self.modes = modes or {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 22, 26, 18)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.pages = {"mode": self._mode_page(recent, autosaves), "graphics": self._graphics_page(),
                      "video": self._video_page()}
        for pg in self.pages.values():
            self.stack.addWidget(pg)
        self.step = "mode"
        self._fit_pages("mode")
        self.resize(*self.SIZES["mode"])
        last = str(self.settings.value("start/mode", "graphics")) if self.settings is not None else "graphics"
        self._focus = self.mode_cards.get(last, self.mode_cards["graphics"])
        self._focus.setFocus()

    # ------------------------------------------------------------ krok 1 – tryb
    def _mode_page(self, recent, autosaves) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(pixmap("sparkles", "#7c5cff", 34))
        head.addWidget(logo)
        t = QLabel("Studio-HD")
        t.setObjectName("Heading")
        head.addWidget(t)
        sub = QLabel(tr("Miniatury, grafiki i montaż wideo"))
        sub.setObjectName("Hint")
        head.addWidget(sub)
        head.addStretch(1)
        open_btn = QPushButton(icon("open"), tr("Otwórz projekt…"))
        open_btn.clicked.connect(self._open)
        head.addWidget(open_btn)
        lay.addLayout(head)
        if autosaves:
            a = autosaves[0]
            bar = QFrame()
            bar.setObjectName("Card")
            hb = QHBoxLayout(bar)
            hb.addWidget(QLabel("⚠ " + tr("Znaleziono niezapisaną pracę po awarii") + f": {a.get('name', '')}"))
            hb.addStretch(1)
            rb = QPushButton(tr("Przywróć"))
            rb.setObjectName("Primary")
            rb.clicked.connect(lambda: self._done("recover", a))
            hb.addWidget(rb)
            db = QPushButton(tr("Odrzuć"))
            db.clicked.connect(lambda: self._done("discard_recover", a))
            hb.addWidget(db)
            lay.addWidget(bar)
        lay.addWidget(self._title(tr("Co chcesz zrobić?")))
        row = QHBoxLayout()
        row.setSpacing(18)
        row.addStretch(1)
        self.mode_cards: dict[str, _ModeCard] = {}
        for mode, ic, title, sub_, tip in (
                ("graphics", "image", tr("Grafika"), tr("Miniatury YouTube, posty, banery"), "Tryb Grafika"),
                ("video", "film", tr("Wideo"), tr("Montaż nagrań z gier, filmy i Shortsy"), "Tryb Wideo")):
            c = _ModeCard(mode, ic, title, sub_, tip)
            c.clicked.connect(self.choose_mode)
            self.mode_cards[mode] = c
            row.addWidget(c)
        row.addStretch(1)
        lay.addLayout(row)
        self.recent_list = QListWidget()
        self.recent_list.setIconSize(QSize(18, 18))
        for path in [p for p in recent if Path(p).exists()][:self.RECENT_COUNT]:
            mode = self.modes.get(path) or read_mode(path) or "graphics"
            when = datetime.fromtimestamp(Path(path).stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            li = QListWidgetItem(icon("film" if mode == "video" else "image"), f"{Path(path).stem}    ·    {when}")
            li.setData(Qt.ItemDataRole.UserRole, path)
            li.setData(Qt.ItemDataRole.UserRole + 1, mode)
            li.setToolTip(path + "\n" + (tr("Tryb Wideo") if mode == "video" else tr("Tryb Grafika")))
            self.recent_list.addItem(li)
        self.recent_list.itemActivated.connect(lambda li: self._done("open", li.data(Qt.ItemDataRole.UserRole)))
        rows = max(1, self.recent_list.count())
        self.recent_list.setFixedHeight(min(rows, self.RECENT_COUNT) * 26 + 8)
        rec_title = self._title(tr("Ostatnie projekty"))
        lay.addWidget(rec_title)
        lay.addWidget(self.recent_list)
        rec_title.setVisible(self.recent_list.count() > 0)
        self.recent_list.setVisible(self.recent_list.count() > 0)
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------ krok 2 – Grafika
    def _step_head(self, title: str, sub: str) -> QHBoxLayout:
        head = QHBoxLayout()
        back = QPushButton("← " + tr("Wstecz"))
        set_tip(back, "Wstecz")
        back.clicked.connect(self.back)
        head.addWidget(back)
        head.addSpacing(10)
        t = QLabel(title)
        t.setObjectName("Heading")
        head.addWidget(t)
        s = QLabel(sub)
        s.setObjectName("Hint")
        head.addWidget(s)
        head.addStretch(1)
        return head

    def _graphics_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self._step_head(tr("Grafika"), tr("Wybierz format albo gotowy layout")))
        tabs = QTabWidget()
        new = QWidget()
        nv = QVBoxLayout(new)
        nv.addWidget(self._title(tr("Wybierz format")))
        grid = QGridLayout()
        grid.setSpacing(12)
        self.format_cards: dict[str, _FormatCard] = {}
        for n, key in enumerate(FORMATS):
            c = _FormatCard(key)
            c.clicked.connect(lambda k: self._done("new", {"mode": "graphics", "format": k}))
            self.format_cards[key] = c
            grid.addWidget(c, n // 5, n % 5)
        nv.addLayout(grid)
        cust = QHBoxLayout()
        cust.addWidget(QLabel(tr("Własny rozmiar:")))
        self.cw, self.ch = QSpinBox(), QSpinBox()
        for s, v in ((self.cw, 1920), (self.ch, 1080)):
            s.setRange(16, 8000)
            s.setValue(v)
            cust.addWidget(s)
        cb = QPushButton(tr("Utwórz"))
        cb.clicked.connect(lambda: self._done("new", {"mode": "graphics", "format": "custom",
                                                      "w": self.cw.value(), "h": self.ch.value()}))
        cust.addWidget(cb)
        cust.addStretch(1)
        nv.addLayout(cust)
        nv.addStretch(1)
        tabs.addTab(new, icon("new"), tr("Format"))
        gal = LayoutsGallery(compact=False)
        gal.apply_requested.connect(lambda lt, _m: self._done("layout", lt))
        tabs.addTab(gal, icon("layout"), tr("Z layoutu"))
        lay.addWidget(tabs, 1)
        return page

    # ------------------------------------------------------------ krok 2 – Wideo
    def _video_page(self) -> QWidget:
        from studio_hd.video.formats import FPS_CHOICES, SEQ_PRESETS, fps_label
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addLayout(self._step_head(tr("Wideo"), tr("Wybierz format sekwencji")))
        lay.addWidget(self._title(tr("Format sekwencji")))
        grid = QGridLayout()
        grid.setSpacing(12)
        self.seq_cards: dict[str, _SizeCard] = {}
        cards = [_SizeCard("match", tr("Dopasuj do nagrania"), tr("rozmiar i kl/s pierwszego wstawionego pliku"),
                           icon_name="magic")]
        set_tip(cards[0], "Dopasuj do nagrania")
        for i, (label, w, h, fps) in enumerate(SEQ_PRESETS):
            c = _SizeCard(str(i), _video_preset_title(label), f"{w}×{h} · {fps_label(fps)} " + tr("kl/s"), w, h)
            set_tip(c, "Sekwencja w tym formacie")
            cards.append(c)
        for n, c in enumerate(cards):
            c.setProperty("start_card", True)
            c.clicked.connect(self._video_done)
            self.seq_cards[c.key] = c
            grid.addWidget(c, n // 3, n % 3)
        gl = QHBoxLayout()
        gl.addLayout(grid)
        gl.addStretch(1)
        lay.addLayout(gl)
        form = QFormLayout()
        self.seq_name = QLineEdit()
        self.seq_name.setPlaceholderText(tr("Sekwencja 1"))
        self.seq_name.setMaximumWidth(320)
        form.addRow(tr("Nazwa sekwencji"), self.seq_name)
        cust = QHBoxLayout()
        self.vw, self.vh = QSpinBox(), QSpinBox()
        for s, v in ((self.vw, 1920), (self.vh, 1080)):
            s.setRange(16, 7680)
            s.setSingleStep(2)
            s.setValue(v)
        cust.addWidget(self.vw)
        cust.addWidget(QLabel("×"))
        cust.addWidget(self.vh)
        self.vfps = QComboBox()
        for label, v in FPS_CHOICES:
            self.vfps.addItem(label, v)
        self.vfps.setCurrentIndex(self.vfps.count() - 1)          # 60
        cust.addWidget(self.vfps)
        cust.addWidget(QLabel(tr("kl/s")))
        vb = QPushButton(tr("Utwórz"))
        set_tip(vb, "Utwórz sekwencję")
        vb.clicked.connect(lambda: self._video_done("custom"))
        cust.addWidget(vb)
        cust.addStretch(1)
        form.addRow(tr("Własny rozmiar:"), cust)
        lay.addLayout(form)
        lay.addStretch(1)
        return page

    def _video_done(self, key: str) -> None:
        from studio_hd.video.formats import SEQ_PRESETS, fps_text
        name = self.seq_name.text().strip() or tr("Sekwencja 1")
        if key == "match":
            seq = None
        else:
            if key == "custom":
                w, h, fps = self.vw.value(), self.vh.value(), self.vfps.currentData()
            else:
                _label, w, h, fps = SEQ_PRESETS[int(key)]
            seq = {"w": int(w), "h": int(h), "fps": fps_text(fps), "name": name}
        self._done("new", {"mode": "video", "seq": seq, "name": name})

    # ------------------------------------------------------------ przejścia
    def choose_mode(self, mode: str) -> None:
        """Krok 1 → krok 2 wybranego trybu (zapamiętany na następny start)."""
        if self.settings is not None:
            self.settings.setValue("start/mode", mode)
        self._go(mode)

    def back(self) -> None:
        self._go("mode")

    def _go(self, step: str) -> None:
        self.step = step
        self.stack.setCurrentWidget(self.pages[step])
        self._fit_pages(step)
        self.resize(*self.SIZES[step])
        self._recenter()
        if step == "mode":
            self._focus = self.mode_cards.get(self._last_mode(), self.mode_cards["graphics"])
        elif step == "video":
            self._focus = self.seq_cards["match"]
        else:
            self._focus = next(iter(self.format_cards.values()))
        self._focus.setFocus()

    def _fit_pages(self, step: str) -> None:
        """Minimalny rozmiar okna liczony tylko z bieżącego kroku (ukryte strony stosu go nie powiększają)."""
        for k, pg in self.pages.items():
            pol = QSizePolicy.Policy.Preferred if k == step else QSizePolicy.Policy.Ignored
            pg.setSizePolicy(pol, pol)
        self.stack.updateGeometry()
        self.layout().invalidate()
        self.layout().activate()                  # nowe minimum od razu – inaczej resize() trzyma stare

    def _last_mode(self) -> str:
        return str(self.settings.value("start/mode", "graphics")) if self.settings is not None else "graphics"

    def _recenter(self) -> None:
        if not self.isVisible():
            return
        par = self.parentWidget()
        if par is not None and par.isVisible():
            center = par.window().frameGeometry().center()
        else:
            scr = self.screen()
            if scr is None:
                return
            center = scr.availableGeometry().center()
        fg = self.frameGeometry()
        fg.moveCenter(center)
        scr = self.screen()
        if scr is not None:                       # nie wychodź poza ekran
            ag = scr.availableGeometry()
            fg.moveLeft(max(ag.left(), min(fg.left(), ag.right() - fg.width())))
            fg.moveTop(max(ag.top(), min(fg.top(), ag.bottom() - fg.height())))
        self.move(fg.topLeft())

    def showEvent(self, e):
        super().showEvent(e)
        self._focus.setFocus()

    def keyPressEvent(self, e):
        # Esc w kroku 2 wraca do wyboru trybu (w kroku 1 zamyka okno)
        if e.key() == Qt.Key.Key_Escape and self.step != "mode":
            self.back()
            return
        super().keyPressEvent(e)

    def _title(self, t: str) -> QLabel:
        lb = QLabel(t)
        lb.setObjectName("SubHeading")
        return lb

    def _open(self):
        from studio_hd.core.project import EXT
        f, _ = QFileDialog.getOpenFileName(self, tr("Otwórz projekt"), "", f"Studio-HD (*{EXT})")
        if f:
            self._done("open", f)

    def _done(self, action, payload):
        self.action = action
        self.payload = payload
        self.accept()


# ---------------------------------------------------------------- variants
class VariantsDialog(QDialog):
    def __init__(self, current_formats: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Generuj warianty formatów"))
        self.resize(460, 520)
        lay = QVBoxLayout(self)
        lay.addWidget(hint(tr("Studio-HD przeniesie elementy z Mastera do wybranych formatów na podstawie sekcji i ról "
                              "(tło, główny obiekt, tytuł…). Każdy wariant możesz potem dowolnie poprawić.")))
        self.checks: dict[str, QCheckBox] = {}
        for k, f in FORMATS.items():
            cb = QCheckBox(f"{tr(f.name)}  ({f.w}×{f.h})")
            cb.setProperty("format_key", k)
            if k in current_formats:
                cb.setText(cb.text() + "  – " + tr("istnieje (zostanie przeliczony)"))
            cb.setChecked(k in ("ig_reel",) and k not in current_formats)
            self.checks[k] = cb
            lay.addWidget(cb)
        lay.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Generuj"))
        bb.button(QDialogButtonBox.StandardButton.Ok).setObjectName("Primary")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def selected(self) -> list[str]:
        return [k for k, cb in self.checks.items() if cb.isChecked()]


# ---------------------------------------------------------------- export
class ExportDialog(QDialog):
    def __init__(self, scenes, current, project_name: str, last_dir: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Eksport"))
        self.resize(520, 560)
        self.scenes = scenes
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(tr("Artboardy do eksportu:")))
        self.list = QListWidget()
        for sc in scenes:
            li = QListWidgetItem(f"{sc.name}  ({sc.aw}×{sc.ah})")
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            li.setCheckState(Qt.CheckState.Checked if sc is current else Qt.CheckState.Unchecked)
            self.list.addItem(li)
        self.list.setFixedHeight(150)
        lay.addWidget(self.list)
        form = QFormLayout()
        self.fmt = QComboBox()
        for k, label in (("png", "PNG (bezstratny, przezroczystość)"), ("jpg", "JPG (mały plik)"), ("webp", "WebP")):
            self.fmt.addItem(tr(label), k)
        self.fmt.setCurrentIndex(1)
        form.addRow(tr("Format pliku"), self.fmt)
        self.quality = SliderSpin(30, 100, 1)
        self.quality.set_value(92)
        form.addRow(tr("Jakość"), self.quality)
        self.scale = QComboBox()
        for s in (0.5, 1.0, 1.5, 2.0):
            self.scale.addItem(f"{s:g}×", s)
        self.scale.setCurrentIndex(1)
        form.addRow(tr("Skala"), self.scale)
        self.limit_on = QCheckBox(tr("Limit rozmiaru pliku (YouTube: 2 MB)"))
        self.limit_on.setChecked(True)
        self.limit = QDoubleSpinBox()
        self.limit.setRange(0.1, 50)
        self.limit.setValue(2.0)
        self.limit.setSuffix(" MB")
        lr = QHBoxLayout()
        lr.addWidget(self.limit_on)
        lr.addWidget(self.limit)
        form.addRow("", lr)
        self.pattern = QLineEdit("{project}_{artboard}")
        self.pattern.setToolTip(tr("Dostępne: {project} {artboard} {format} {w} {h} {n}"))
        form.addRow(tr("Nazwa pliku"), self.pattern)
        dr = QHBoxLayout()
        self.dir = QLineEdit(last_dir or str(Path.home() / "Pictures"))
        b = QPushButton(icon("open"), "")
        b.setToolTip(tr("Wybierz folder"))
        b.setProperty("tip_key", "Wybierz folder docelowy")
        b.clicked.connect(self._pick_dir)
        dr.addWidget(self.dir, 1)
        dr.addWidget(b)
        form.addRow(tr("Folder"), dr)
        lay.addLayout(form)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.result_label = hint("")
        lay.addWidget(self.result_label)
        lay.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Eksportuj"))
        bb.button(QDialogButtonBox.StandardButton.Ok).setObjectName("Primary")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Zamknij"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, tr("Folder eksportu"), self.dir.text())
        if d:
            self.dir.setText(d)

    def options(self) -> dict:
        chosen = [sc for i, sc in enumerate(self.scenes) if self.list.item(i).checkState() == Qt.CheckState.Checked]
        return {"scenes": chosen, "fmt": self.fmt.currentData(), "quality": int(self.quality.value()),
                "scale": self.scale.currentData(), "max_bytes": int(self.limit.value() * 1024 * 1024) if self.limit_on.isChecked() else 0,
                "pattern": self.pattern.text(), "dir": self.dir.text()}


# ---------------------------------------------------------------- feed preview
class FeedPreview(QWidget):
    def __init__(self, image: QImage, fmt_key: str, dark: bool = True):
        super().__init__()
        self.image = image
        self.fmt = get_format(fmt_key, image.width(), image.height())
        self.dark = dark
        self.setMinimumSize(900, 560)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        bg = QColor("#0f0f0f") if self.dark else QColor("#ffffff")
        fg = QColor("#f1f1f1") if self.dark else QColor("#0f0f0f")
        dim = QColor("#3a3a3a") if self.dark else QColor("#e5e5e5")
        p.fillRect(self.rect(), bg)
        if self.fmt.orientation == "landscape":
            self._paint_yt(p, fg, dim)
        else:
            self._paint_grid(p, fg, dim)
        p.end()

    def _thumb(self, p, rect: QRectF, radius: float, duration: bool = True):
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        p.save()
        p.setClipPath(path)
        p.drawImage(rect, self.image)
        p.restore()
        if duration:
            f = QFont("Segoe UI")
            f.setPixelSize(max(9, int(rect.height() * 0.07)))
            f.setBold(True)
            p.setFont(f)
            tw = rect.width() * 0.13
            th = rect.height() * 0.11
            r = QRectF(rect.right() - tw - rect.width() * 0.02, rect.bottom() - th - rect.height() * 0.03, tw, th)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 200))
            p.drawRoundedRect(r, 3, 3)
            p.setPen(QColor("white"))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "12:34")

    def _meta(self, p, x, y, w, fg, dim, big=True):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(dim)
        if big:
            p.drawEllipse(QRectF(x, y, 36, 36))
            x += 48
            w -= 48
        p.setBrush(fg)
        f = QFont("Segoe UI")
        f.setPixelSize(14 if big else 12)
        f.setBold(True)
        p.setFont(f)
        p.setPen(fg)
        p.drawText(QRectF(x, y, w, 40), Qt.TextFlag.TextWordWrap, tr("Tytuł Twojego filmu, który przyciąga uwagę widzów"))
        p.setPen(QColor("#aaaaaa"))
        f.setBold(False)
        f.setPixelSize(12)
        p.setFont(f)
        p.drawText(QRectF(x, y + 42, w, 18), tr("Twój kanał • 12 tys. wyświetleń • 2 dni temu"))

    def _paint_yt(self, p, fg, dim):
        x0, y0 = 30, 50
        f = QFont("Segoe UI")
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor("#aaaaaa"))
        p.drawText(x0, 30, tr("Strona główna (desktop)"))
        tw = 360
        for i in range(2):
            r = QRectF(x0 + i * (tw + 24), y0, tw, tw * 9 / 16)
            if i == 0:
                self._thumb(p, r, 12)
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dim)
                p.drawRoundedRect(r, 12, 12)
            self._meta(p, r.x(), r.bottom() + 12, tw, fg, dim)
        sx = x0 + 2 * (tw + 24)
        p.setPen(QColor("#aaaaaa"))
        p.setFont(f)
        p.drawText(int(sx), 30, tr("Polecane (mała)"))
        for i in range(4):
            r = QRectF(sx, y0 + i * 108, 168, 94)
            if i == 1:
                self._thumb(p, r, 8)
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dim)
                p.drawRoundedRect(r, 8, 8)
        p.setPen(QColor("#aaaaaa"))
        p.drawText(x0, 380, tr("Wyniki na telefonie"))
        r = QRectF(x0, 395, 240, 135)
        self._thumb(p, r, 10)
        self._meta(p, r.right() + 14, r.y(), 300, fg, dim, big=False)

    def _paint_grid(self, p, fg, dim):
        f = QFont("Segoe UI")
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor("#aaaaaa"))
        p.drawText(30, 30, tr("Siatka profilu (kadr 3:4)"))
        cw = 150
        chh = cw * 4 / 3
        for i in range(6):
            r = QRectF(30 + (i % 3) * (cw + 3), 45 + (i // 3) * (chh + 3), cw, chh)
            if i == 1:
                # kadr 3:4 ze środka grafiki 9:16
                img = self.image
                src_h = img.width() * 4 / 3
                src = QRectF(0, max(0, (img.height() - src_h) / 2), img.width(), min(img.height(), src_h))
                p.drawImage(r, img, src)
            else:
                p.fillRect(r, dim)
        p.setPen(QColor("#aaaaaa"))
        p.drawText(560, 30, tr("Pełny ekran"))
        h = 500
        w = h * self.image.width() / self.image.height()
        r = QRectF(560, 45, w, h)
        p.drawImage(r, self.image)
        p.setBrush(QColor(255, 60, 60, 40))
        p.setPen(Qt.PenStyle.NoPen)
        s = h / self.image.height()
        for (x, y, cw2, ch2, _l) in self.fmt.covered:
            p.drawRect(QRectF(r.x() + x * s, r.y() + y * s, cw2 * s, ch2 * s))


class FeedPreviewDialog(QDialog):
    def __init__(self, image: QImage, fmt_key: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Podgląd w feedzie"))
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.dark = QCheckBox(tr("Ciemny motyw platformy"))
        self.dark.setChecked(True)
        row.addWidget(self.dark)
        row.addStretch(1)
        lay.addLayout(row)
        self.view = FeedPreview(image, fmt_key)
        self.dark.toggled.connect(lambda v: (setattr(self.view, "dark", v), self.view.update()))
        lay.addWidget(self.view, 1)
        lay.addWidget(hint(tr("Sprawdź, czy tytuł jest czytelny w małym rozmiarze i czy nic ważnego nie chowa się "
                              "pod czasem trwania lub interfejsem.")))


# ---------------------------------------------------------------- settings
class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Ustawienia"))
        self.settings = settings
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.lang = QComboBox()
        for k, v in LANGUAGES.items():
            self.lang.addItem(v, k)
        self.lang.setCurrentIndex(max(0, self.lang.findData(settings.value("language", "pl"))))
        form.addRow(tr("Język (po restarcie)"), self.lang)
        self.accent = QComboBox()
        for name, col in ACCENTS.items():
            self.accent.addItem(tr(name), col)
        self.accent.setCurrentIndex(max(0, self.accent.findData(settings.value("accent", "#7c5cff"))))
        form.addRow(tr("Kolor akcentu"), self.accent)
        self.autosave = QSpinBox()
        self.autosave.setRange(0, 60)
        self.autosave.setSuffix(" min")
        self.autosave.setValue(int(settings.value("autosave_min", 2)))
        form.addRow(tr("Autozapis co (0 = wył.)"), self.autosave)
        self.snap = QCheckBox(tr("Przyciąganie do krawędzi i środków"))
        self.snap.setChecked(settings.value("snap", True) in (True, "true"))
        form.addRow("", self.snap)
        self.rulers = QCheckBox(tr("Pokaż linijki"))
        self.rulers.setChecked(settings.value("rulers", True) in (True, "true"))
        form.addRow("", self.rulers)
        self.video_limit = QSpinBox()
        self.video_limit.setRange(0, 100_000)
        self.video_limit.setSingleStep(50)
        self.video_limit.setSuffix(" MB")
        self.video_limit.setSpecialValueText(tr("bez limitu"))
        self.video_limit.setValue(int(float(settings.value("video/limit_mb", 0) or 0)))
        self.video_limit.setToolTip(tr("Domyślny limit rozmiaru pliku przy eksporcie wideo (0 = bez limitu). "
                                       "Można go zmienić w oknie eksportu."))
        form.addRow(tr("Eksport wideo – limit rozmiaru"), self.video_limit)
        lay.addLayout(form)
        lay.addWidget(self._video_box(settings))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    # ---------------------------------------------------------------- Tryb Wideo (etap 10)
    def _workspace(self):
        par = self.parent()
        return getattr(par, "video", None) if par is not None else None

    def _video_box(self, settings) -> QWidget:
        """Pliki podglądowe (proxy) i ocena sprzętu."""
        from PySide6.QtWidgets import QGroupBox
        from studio_hd.ui.tips import set_tip
        from studio_hd.ui.video.proxy_jobs import HwCheckJob, hw_result, proxy_limit_gb, proxy_mode
        from studio_hd.video import proxy as P
        box = QGroupBox(tr("Tryb Wideo – podgląd i sprzęt"))
        f = QFormLayout(box)
        self.proxy_mode = QComboBox()
        for m in P.MODES:
            self.proxy_mode.addItem(tr(P.MODE_LABELS[m]), m)
        self.proxy_mode.setCurrentIndex(max(0, self.proxy_mode.findData(proxy_mode(settings))))
        set_tip(self.proxy_mode, "Pliki podglądowe")
        f.addRow(tr("Pliki podglądowe (proxy)"), self.proxy_mode)
        row = QHBoxLayout()
        self.proxy_limit = QSpinBox()
        self.proxy_limit.setRange(1, 2000)
        self.proxy_limit.setSuffix(" GB")
        self.proxy_limit.setValue(int(round(proxy_limit_gb(settings))))
        set_tip(self.proxy_limit, "Limit cache plików podglądowych")
        row.addWidget(self.proxy_limit)
        self.cache_label = QLabel()
        self.cache_label.setStyleSheet("color:#9a9aab;")
        row.addWidget(self.cache_label, 1)
        self.b_clear_cache = QPushButton(icon("trash"), tr("Wyczyść cache"))
        set_tip(self.b_clear_cache, "Wyczyść cache plików podglądowych")
        self.b_clear_cache.clicked.connect(self._clear_proxy_cache)
        row.addWidget(self.b_clear_cache)
        f.addRow(tr("Limit cache"), row)
        self.hw_label = QLabel()
        self.hw_label.setWordWrap(True)
        self.hw_label.setMinimumWidth(380)
        self.b_hwcheck = QPushButton(tr("Oceń ponownie"))
        set_tip(self.b_hwcheck, "Oceń sprzęt ponownie")
        self.b_hwcheck.clicked.connect(self._rerun_hwcheck)
        hw_row = QVBoxLayout()
        hw_row.addWidget(self.hw_label)
        hw_row.addWidget(self.b_hwcheck, 0, Qt.AlignmentFlag.AlignLeft)
        f.addRow(tr("Ocena sprzętu"), hw_row)
        self.hwjob = HwCheckJob(settings, self)
        self.hwjob.stage.connect(lambda text, frac: self.hw_label.setText(f"{tr(text)}  {int(100 * frac)} %"))
        self.hwjob.finished.connect(self._hw_finished)
        self._update_cache_label()
        self._show_hw(hw_result(settings))
        return box

    def _update_cache_label(self) -> None:
        from studio_hd.video import proxy as P
        n = P.cache_size()
        self.cache_label.setText(tr("zajęte: {size}").format(
            size=f"{n / 1024 ** 3:.1f} GB".replace(".", ",") if n >= 1024 ** 3 else f"{n / 1024 ** 2:.0f} MB"))

    def _clear_proxy_cache(self) -> None:
        from studio_hd.video import proxy as P
        ws = self._workspace()
        done, skipped = ws.clear_proxy_cache() if ws is not None else P.clear()
        self._update_cache_label()
        msg = tr("Usunięto plików podglądowych: {n}.").format(n=done)
        if skipped:
            msg += " " + tr("Pominięte (w użyciu): {n}.").format(n=skipped)
        self.cache_label.setToolTip(msg)
        self.cache_label.setText(self.cache_label.text() + "  ·  " + msg)

    def _show_hw(self, res) -> None:
        from studio_hd.video import hwcheck as HW
        self.hw_label.setText(HW.summary(res))

    def _rerun_hwcheck(self) -> None:
        from studio_hd.video import export as E
        E.reset_encoder_state()                       # np. nowe sterowniki – zawodne kodery próbujemy znowu
        if self.hwjob.start():
            self.b_hwcheck.setEnabled(False)
            self.hw_label.setText(tr("Ocena w toku…"))

    def _hw_finished(self, res) -> None:
        self.b_hwcheck.setEnabled(True)
        self._show_hw(res)
        ws = self._workspace()
        if ws is not None and res:
            ws._apply_hw_defaults(res)
            ws.proxies.evaluate()

    def done(self, r):
        if getattr(self, "hwjob", None) is not None:
            self.hwjob.stop()
        super().done(r)

    def apply(self):
        s = self.settings
        s.setValue("language", self.lang.currentData())
        s.setValue("accent", self.accent.currentData())
        s.setValue("autosave_min", self.autosave.value())
        s.setValue("snap", self.snap.isChecked())
        s.setValue("rulers", self.rulers.isChecked())
        s.setValue("video/limit_mb", self.video_limit.value())
        s.setValue("video/proxy_mode", self.proxy_mode.currentData())
        s.setValue("video/proxy_cache_gb", self.proxy_limit.value())


# ---------------------------------------------------------------- batch tools
class BatchToolsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Konwerter i kompresja obrazów"))
        self.resize(560, 520)
        self.files: list[str] = []
        lay = QVBoxLayout(self)
        lay.addWidget(hint(tr("Zmień rozmiar, format i wagę wielu obrazów naraz (np. przed wrzuceniem na stronę).")))
        row = QHBoxLayout()
        add = QPushButton(icon("plus"), tr("Dodaj pliki…"))
        add.clicked.connect(self._add)
        row.addWidget(add)
        clr = QPushButton(tr("Wyczyść"))
        clr.clicked.connect(lambda: (self.files.clear(), self.list.clear()))
        row.addWidget(clr)
        row.addStretch(1)
        lay.addLayout(row)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        form = QFormLayout()
        self.maxdim = QSpinBox()
        self.maxdim.setRange(0, 10000)
        self.maxdim.setValue(1920)
        self.maxdim.setSuffix(" px")
        form.addRow(tr("Maks. dłuższy bok (0 = bez zmian)"), self.maxdim)
        self.fmt = QComboBox()
        for k in ("jpg", "png", "webp"):
            self.fmt.addItem(k.upper(), k)
        form.addRow(tr("Format"), self.fmt)
        self.quality = SliderSpin(30, 100)
        self.quality.set_value(85)
        form.addRow(tr("Jakość"), self.quality)
        self.limit = QDoubleSpinBox()
        self.limit.setRange(0, 50)
        self.limit.setValue(0)
        self.limit.setSuffix(" MB")
        form.addRow(tr("Limit rozmiaru (0 = brak)"), self.limit)
        dr = QHBoxLayout()
        self.out = QLineEdit(str(Path.home() / "Pictures" / "Studio-HD"))
        b = QPushButton(icon("open"), "")
        b.setToolTip(tr("Wybierz folder"))
        b.setProperty("tip_key", "Wybierz folder docelowy")
        b.clicked.connect(lambda: (d := QFileDialog.getExistingDirectory(self, tr("Folder"), self.out.text())) and self.out.setText(d))
        dr.addWidget(self.out, 1)
        dr.addWidget(b)
        form.addRow(tr("Folder wyjściowy"), dr)
        lay.addLayout(form)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(90)
        lay.addWidget(self.log)
        run = QPushButton(tr("Przetwórz"))
        run.setObjectName("Primary")
        run.clicked.connect(self._run)
        lay.addWidget(run)

    def _add(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr("Obrazy"), "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)")
        for f in files:
            if f not in self.files:
                self.files.append(f)
                self.list.addItem(f)

    def _run(self):
        from PIL import Image, ImageOps
        from studio_hd.core.export import encode_limited
        out = Path(self.out.text())
        out.mkdir(parents=True, exist_ok=True)
        fmt = self.fmt.currentData()
        from studio_hd.ui.progress import Progress
        pr = Progress(self, tr("Konwerter / kompresja obrazów"), len(self.files), show_now=True)
        for f in self.files:
            if not pr.step(tr("Przetwarzam") + f": {Path(f).name}"):
                self.log.appendPlainText("■ " + tr("przerwano"))
                break
            try:
                img = ImageOps.exif_transpose(Image.open(f)).convert("RGBA")
                md = self.maxdim.value()
                if md and max(img.size) > md:
                    img.thumbnail((md, md), Image.Resampling.LANCZOS)
                data, real, q, note = encode_limited(img, fmt, int(self.quality.value()), int(self.limit.value() * 1024 * 1024))
                dest = out / (Path(f).stem + "." + real)
                dest.write_bytes(data)
                self.log.appendPlainText(f"✔ {dest.name}  {len(data) / 1024:.0f} KB {note}")
            except Exception as e:  # pragma: no cover - zależne od pliku
                self.log.appendPlainText(f"✖ {Path(f).name}: {e}")
        pr.close()


# ---------------------------------------------------------------- zapis elementu jako asset
class SaveElementDialog(QDialog):
    """Zapis zaznaczonych obiektów (np. grupy) w bibliotece jako jeden asset."""

    def __init__(self, name: str, collections: list[str], collection: str, count: int, can_group: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Zapisz jako asset"))
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.addWidget(hint(tr("Zaznaczone obiekty") + f" ({count}) " +
                           tr("trafią do biblioteki jako jeden asset. Wstawisz je dwuklikiem albo przeciągając na "
                              "płótno – w dowolnym projekcie i formacie. Użyte obrazy zostaną skopiowane do biblioteki.")))
        form = QFormLayout()
        self.name = QLineEdit(name)
        self.name.selectAll()
        form.addRow(tr("Nazwa"), self.name)
        self.coll = QComboBox()
        self.coll.setEditable(True)
        self.coll.addItem("")
        self.coll.addItems(collections)
        self.coll.setCurrentText(collection)
        self.coll.lineEdit().setPlaceholderText(tr("(bez kolekcji – wpisz nazwę, aby utworzyć)"))
        form.addRow(tr("Kolekcja"), self.coll)
        self.tags = QLineEdit()
        self.tags.setPlaceholderText(tr("np. intro, napis, strzałka"))
        form.addRow(tr("Tagi"), self.tags)
        lay.addLayout(form)
        self.group_cb = QCheckBox(tr("Zgrupuj zaznaczone elementy na płótnie"))
        self.group_cb.setChecked(can_group)
        self.group_cb.setVisible(can_group)
        lay.addWidget(self.group_cb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Save).setText(tr("Zapisz w bibliotece"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _ok(self):
        if self.name.text().strip():
            self.accept()
        else:
            self.name.setFocus()

    def values(self) -> tuple[str, str, list[str], bool]:
        tags = [t.strip().lstrip("#") for t in self.tags.text().split(",") if t.strip()]
        return (self.name.text().strip(), self.coll.currentText().strip(), tags,
                self.group_cb.isVisible() and self.group_cb.isChecked())


# ---------------------------------------------------------------- emoji / stickers
EMOJI = ("😀 😂 🤣 😍 😎 🤯 😱 😡 🥶 🤔 🙄 😴 🤑 🥳 😭 👀 👍 👎 👉 👈 👆 👇 ✋ 🙏 💪 🔥 💯 ⚡ ⭐ 🌟 ✨ 💥 "
         "❤️ 💔 💰 💸 🎁 🎯 🏆 🥇 🚀 📈 📉 ⏰ ❌ ✅ ⚠️ ❓ ❗ 🔴 🟢 🔵 🟡 ⬆️ ⬇️ ➡️ ⬅️ 🎮 🎬 🎵 📸 💡 🧠 🍕 ☕").split()


class EmojiDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Naklejki emoji"))
        self.chosen: str | None = None
        lay = QVBoxLayout(self)
        lay.addWidget(hint(tr("Kliknij emoji, aby wstawić je jako naklejkę (obraz w wysokiej rozdzielczości).")))
        grid = QGridLayout()
        for n, e in enumerate(EMOJI):
            b = QPushButton(e)
            b.setFixedSize(46, 46)
            b.setStyleSheet("font-size:24px;font-family:'Segoe UI Emoji';padding:0;")
            b.setProperty("emoji", e)
            b.clicked.connect(lambda _=False, x=e: self._pick(x))
            grid.addWidget(b, n // 10, n % 10)
        lay.addLayout(grid)

    def _pick(self, e: str):
        self.chosen = e
        self.accept()


def render_emoji(e: str, size: int = 512) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    f = QFont("Segoe UI Emoji")
    f.setPixelSize(int(size * 0.8))
    p.setFont(f)
    p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, e)
    p.end()
    return img
