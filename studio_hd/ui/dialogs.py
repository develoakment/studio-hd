"""Okna dialogowe: ekran startowy, eksport, warianty, podgląd w feedzie, ustawienia, narzędzia."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox,
                               QTabWidget, QVBoxLayout, QWidget)

from studio_hd.core.formats import FORMATS, get_format
from studio_hd.core.project import read_preview
from studio_hd.i18n import LANGUAGES, tr
from studio_hd.ui.icons import icon, pixmap
from studio_hd.ui.layouts_gallery import LayoutsGallery
from studio_hd.ui.theme import ACCENTS
from studio_hd.ui.widgets import SliderSpin, hint


# ---------------------------------------------------------------- start screen
class _FormatCard(QFrame):
    clicked = Signal(str)

    def __init__(self, key: str):
        super().__init__()
        self.key = key
        f = FORMATS[key]
        self.setObjectName("Card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(150, 150)
        self.setProperty("format_key", key)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        shape = QLabel()
        s = 60 / max(f.w, f.h)
        pm = QPixmap(70, 70)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor("#7c5cff"))
        p.setBrush(QColor(124, 92, 255, 50))
        w, h = f.w * s, f.h * s
        p.drawRoundedRect(QRectF((70 - w) / 2, (70 - h) / 2, w, h), 4, 4)
        p.end()
        shape.setPixmap(pm)
        shape.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(shape)
        n = QLabel(tr(f.name))
        n.setWordWrap(True)
        n.setAlignment(Qt.AlignmentFlag.AlignCenter)
        n.setStyleSheet("font-weight:600;background:transparent;")
        lay.addWidget(n)
        d = QLabel(f"{f.w} × {f.h}")
        d.setObjectName("Hint")
        d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(d)

    def mousePressEvent(self, e):
        self.clicked.emit(self.key)


class StartDialog(QDialog):
    """Zwraca wynik w atrybutach: action ('new'|'layout'|'open'|'recover'), payload."""

    def __init__(self, recent: list[str], autosaves: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Studio-HD")
        self.resize(1080, 720)
        self.action = None
        self.payload = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 22, 26, 18)
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(pixmap("sparkles", "#7c5cff", 34))
        head.addWidget(logo)
        t = QLabel("Studio-HD")
        t.setObjectName("Heading")
        head.addWidget(t)
        sub = QLabel(tr("Miniatury i grafiki social media"))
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
        tabs = QTabWidget()
        # --- nowy
        new = QWidget()
        nv = QVBoxLayout(new)
        nv.addWidget(self._title(tr("Wybierz format")))
        grid = QGridLayout()
        grid.setSpacing(12)
        for n, key in enumerate(FORMATS):
            c = _FormatCard(key)
            c.clicked.connect(lambda k: self._done("new", {"format": k}))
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
        cb.clicked.connect(lambda: self._done("new", {"format": "custom", "w": self.cw.value(), "h": self.ch.value()}))
        cust.addWidget(cb)
        cust.addStretch(1)
        nv.addLayout(cust)
        nv.addStretch(1)
        tabs.addTab(new, icon("new"), tr("Nowy projekt"))
        # --- layouty
        gal = LayoutsGallery(compact=False)
        gal.apply_requested.connect(lambda lt, _m: self._done("layout", lt))
        tabs.addTab(gal, icon("layout"), tr("Z layoutu"))
        # --- ostatnie
        rec = QListWidget()
        rec.setViewMode(QListWidget.ViewMode.IconMode)
        rec.setIconSize(QSize(240, 135))
        rec.setGridSize(QSize(260, 180))
        rec.setResizeMode(QListWidget.ResizeMode.Adjust)
        rec.setMovement(QListWidget.Movement.Static)
        for path in recent:
            if not Path(path).exists():
                continue
            data = read_preview(path)
            pm = QPixmap()
            if data:
                pm.loadFromData(data)
            li = QListWidgetItem(Path(path).stem)
            if not pm.isNull():
                from PySide6.QtGui import QIcon
                li.setIcon(QIcon(pm))
            li.setData(Qt.ItemDataRole.UserRole, path)
            li.setToolTip(path)
            rec.addItem(li)
        rec.itemDoubleClicked.connect(lambda li: self._done("open", li.data(Qt.ItemDataRole.UserRole)))
        tabs.addTab(rec, icon("open"), tr("Ostatnie projekty"))
        if recent and any(Path(p).exists() for p in recent):
            tabs.setCurrentIndex(0)
        lay.addWidget(tabs, 1)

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
