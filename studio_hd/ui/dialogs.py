"""Okna dialogowe: ekran startowy, eksport, warianty, podgląd w feedzie, ustawienia, narzędzia."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSpinBox,
                               QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from studio_hd.core.formats import FORMATS, get_format
from studio_hd.core.project import read_mode
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon, pixmap
from studio_hd.ui.layouts_gallery import LayoutsGallery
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
    """Karta formatu: kształt proporcji (albo ikona), nazwa i rozmiar. Klik / Enter → ``clicked(key)``,
    dwuklik → ``double_clicked(key)``."""
    clicked = Signal(str)
    double_clicked = Signal(str)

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

    def mouseDoubleClickEvent(self, e):
        self.double_clicked.emit(self.key)

    def keyPressEvent(self, e):
        if _is_activate_key(e):
            self.clicked.emit(self.key)
            return
        super().keyPressEvent(e)

    def set_selected(self, on: bool) -> None:
        """Zaznaczenie karty (obramowanie w kolorze akcentu – reguła ``QFrame#Card[selected]``)."""
        self.setProperty("selected", bool(on))
        self.style().unpolish(self)
        self.style().polish(self)


class _FormatCard(_SizeCard):
    """Format Grafiki (``core/formats.FORMATS``)."""

    def __init__(self, key: str):
        f = FORMATS[key]
        super().__init__(key, tr(f.name), f"{f.w} × {f.h}", f.w, f.h)
        self.setProperty("format_key", key)


class FormatPicker(QWidget):
    """Siatka formatów Grafiki + własny rozmiar (okno powitalne i „Nowa grafika”).

    ``selectable=False`` (okno powitalne): klik karty od razu wybiera format, przy własnym rozmiarze jest przycisk
    „Utwórz”. ``selectable=True``: klik zaznacza kartę, zmiana pól własnego rozmiaru zaznacza „własny”, dwuklik
    karty = wybór. Sygnał ``picked(key, w, h)`` – wybór gotowy (``key == "custom"`` dla własnego rozmiaru).
    """
    picked = Signal(str, int, int)
    selection_changed = Signal(str)

    def __init__(self, selectable: bool = False, columns: int = 5, parent=None):
        super().__init__(parent)
        self.selectable = selectable
        self.current = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        grid.setSpacing(12)
        self.cards: dict[str, _FormatCard] = {}
        for n, key in enumerate(FORMATS):
            c = _FormatCard(key)
            set_tip(c, "Format grafiki")
            c.clicked.connect(self._card_clicked)
            if selectable:
                c.double_clicked.connect(lambda k: self.picked.emit(k, *self.size_of(k)))
            self.cards[key] = c
            grid.addWidget(c, n // columns, n % columns)
        gl = QHBoxLayout()
        gl.addLayout(grid)
        gl.addStretch(1)
        lay.addLayout(gl)
        cust = QHBoxLayout()
        cust.addWidget(QLabel(tr("Własny rozmiar:")))
        self.cw, self.ch = QSpinBox(), QSpinBox()
        for s, v, tip in ((self.cw, 1920, "Szerokość własnego formatu"), (self.ch, 1080, "Wysokość własnego formatu")):
            s.setRange(16, 8000)
            s.setValue(v)
            s.setSuffix(" px")
            set_tip(s, tip)
            cust.addWidget(s)
            if selectable:
                s.valueChanged.connect(lambda _v: self.select("custom"))
        self.create_btn = None
        if not selectable:
            self.create_btn = QPushButton(tr("Utwórz"))
            set_tip(self.create_btn, "Utwórz grafikę w tym rozmiarze")
            self.create_btn.clicked.connect(lambda: self.picked.emit("custom", self.cw.value(), self.ch.value()))
            cust.addWidget(self.create_btn)
        cust.addStretch(1)
        lay.addLayout(cust)

    def size_of(self, key: str) -> tuple[int, int]:
        if key == "custom" or key not in FORMATS:
            return self.cw.value(), self.ch.value()
        return FORMATS[key].w, FORMATS[key].h

    def _card_clicked(self, key: str) -> None:
        if self.selectable:
            self.select(key)
        else:
            self.picked.emit(key, *self.size_of(key))

    def select(self, key: str, w: int | None = None, h: int | None = None) -> None:
        """Zaznacza format (``custom`` – z rozmiarem ``w × h``, jeśli podany)."""
        if key not in FORMATS:
            key = "custom"
            for s, v in ((self.cw, w), (self.ch, h)):
                if v:
                    s.blockSignals(True)
                    s.setValue(int(v))
                    s.blockSignals(False)
        for k, c in self.cards.items():
            c.set_selected(k == key)
        changed = key != self.current
        self.current = key
        if changed or key == "custom":
            self.selection_changed.emit(key)

    def value(self) -> tuple[str, int, int]:
        """Zaznaczony format: ``(key, w, h)``."""
        return (self.current or "custom", *self.size_of(self.current))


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

    Wynik w atrybutach ``action`` ('new' | 'layout' | 'open' | 'obs_episode' | 'recover' | 'discard_recover') i
    ``payload``. Dla 'obs_episode' (nagranie z OBS bez projektu): ``{"root": folder odcinka, "title"}``.
    Dla 'new': ``{"mode": "graphics", "format": k, "w"?, "h"?}`` albo
    ``{"mode": "video", "seq": {"w", "h", "fps": "60/1", "name"} | None (= dopasuj do nagrania), "name"}``.
    """

    SIZES = {"mode": (760, 500), "graphics": (1080, 780), "video": (640, 720)}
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
        # folder odcinka (szablon folderów) – wspólny dla Grafiki i Wideo, widoczny w kroku 2
        from studio_hd.ui.episode_box import EpisodeBox
        self.episode = EpisodeBox(self.settings)
        self.episode.setVisible(False)
        lay.addWidget(self.episode)
        self.confirm_open = self._ask_open_existing   # testy podmieniają (QMessageBox w testach wisi)
        self.warn = lambda text: QMessageBox.warning(self, tr("Folder odcinka"), text)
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
        self.obs_bar = self._obs_bar()
        if self.obs_bar is not None:
            lay.addWidget(self.obs_bar)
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

    def _obs_bar(self) -> QFrame | None:
        """Pasek „Nowe nagranie z OBS” – gdy skrypt OBS założył folder odcinka, a projektu jeszcze nie ma."""
        if self.settings is None:
            return None
        from studio_hd.ui import obs_episodes as OE
        eps = OE.ready(self.settings)
        if not eps:
            return None
        bar = QFrame()
        bar.setObjectName("Card")
        hb = QHBoxLayout(bar)
        ic = QLabel()
        ic.setPixmap(pixmap("record", "#7c5cff", 18))
        hb.addWidget(ic)
        hb.addWidget(QLabel(tr("Nowe nagranie z OBS") + f": {OE.summary(eps)}"))
        hb.addStretch(1)
        b = QPushButton(tr("Utwórz projekt…"))
        b.setObjectName("Primary")
        set_tip(b, "Utwórz projekt z nagrania OBS")
        b.clicked.connect(self._obs_episode)
        hb.addWidget(b)
        return bar

    def _obs_episode(self) -> None:
        from studio_hd.ui.obs_episodes import ObsEpisodesDialog
        dlg = ObsEpisodesDialog(self.settings, self)
        if dlg.exec() and dlg.value():
            self._done("obs_episode", dlg.value())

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
        self.formats = FormatPicker()
        self.formats.picked.connect(self._graphics_done)
        self.format_cards = self.formats.cards
        self.cw, self.ch = self.formats.cw, self.formats.ch
        nv.addWidget(self.formats)
        from studio_hd.core.base_layout import any_set
        self.use_base = QCheckBox(tr("Zacznij od layoutu bazowego (Ustawienia → Grafika)"))
        self.use_base.setChecked(True)
        set_tip(self.use_base, "Zacznij od layoutu bazowego")
        self.use_base.setVisible(any_set(self.settings))
        nv.addWidget(self.use_base)
        nv.addStretch(1)
        tabs.addTab(new, icon("new"), tr("Format"))
        gal = LayoutsGallery(compact=False)
        gal.apply_requested.connect(lambda lt, _m: self._done("layout", lt))
        tabs.addTab(gal, icon("layout"), tr("Z layoutu"))
        lay.addWidget(tabs, 1)
        return page

    def _graphics_done(self, key: str, w: int, h: int) -> None:
        payload = {"mode": "graphics", "format": key}
        if key == "custom":
            payload.update(w=w, h=h)
        if not self.use_base.isChecked():
            payload["base_layout"] = False
        self._done("new", payload)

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
        self.episode.setVisible(step != "mode")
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

    def _ask_open_existing(self, path: Path) -> bool:
        return QMessageBox.question(
            self, tr("Folder odcinka"),
            tr("W tym folderze jest już projekt „{name}”. Otworzyć go zamiast tworzyć nowy?").format(name=path.name)
        ) == QMessageBox.StandardButton.Yes

    def _done(self, action, payload):
        if action in ("new", "layout") and self.step != "mode":
            ep = self.episode.value()
            if ep is not None:
                bad = self.episode.problem()
                if bad:
                    self.warn(bad)
                    return
                plan = self.episode.plan()
                if plan is not None and plan.project.exists():
                    if self.confirm_open(plan.project):
                        self.episode.remember()
                        self._done("open", str(plan.project))
                    return
                payload = dict(payload, episode=ep)
            self.episode.remember()
        self.action = action
        self.payload = payload
        self.accept()


# ---------------------------------------------------------------- variants
class VariantsList(QWidget):
    """Pola wyboru formatów wariantów z Mastera (okno „Generuj warianty” i karta „Wariant z Mastera”)."""
    changed = Signal()

    def __init__(self, current_formats: list[str], parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(hint(tr("Studio-HD przeniesie elementy z Mastera do wybranych formatów na podstawie sekcji i ról "
                              "(tło, główny obiekt, tytuł…). Każdy wariant możesz potem dowolnie poprawić.")))
        self.checks: dict[str, QCheckBox] = {}
        for k, f in FORMATS.items():
            cb = QCheckBox(f"{tr(f.name)}  ({f.w}×{f.h})")
            cb.setProperty("format_key", k)
            if k in current_formats:
                cb.setText(cb.text() + "  – " + tr("istnieje (zostanie przeliczony)"))
            cb.setChecked(k in ("ig_reel",) and k not in current_formats)
            cb.toggled.connect(lambda _on: self.changed.emit())
            self.checks[k] = cb
            lay.addWidget(cb)
        lay.addStretch(1)

    def selected(self) -> list[str]:
        return [k for k, cb in self.checks.items() if cb.isChecked()]


class VariantsDialog(QDialog):
    def __init__(self, current_formats: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Generuj warianty formatów"))
        self.resize(460, 520)
        lay = QVBoxLayout(self)
        self.variants = VariantsList(current_formats)
        self.checks = self.variants.checks
        lay.addWidget(self.variants, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Generuj"))
        bb.button(QDialogButtonBox.StandardButton.Ok).setObjectName("Primary")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def selected(self) -> list[str]:
        return self.variants.selected()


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


def __getattr__(name):
    """Zgodność: okno Ustawień przeniesione do ``ui/settings_dialog.py`` (etap 17)."""
    if name == "SettingsDialog":
        from studio_hd.ui.settings_dialog import SettingsDialog
        return SettingsDialog
    raise AttributeError(name)
