"""Okno Ustawień jak w OBS (etap 17): kategorie po lewej, przewijane strony z grupami, OK / Anuluj / Zastosuj.

Nowe ustawienie dopisuje się w jednym miejscu: pole na właściwej stronie (``load`` / ``save``), domyślna wartość w
``DEFAULTS``, podpowiedź w ``tips.TIPS``, tłumaczenie w ``i18n/en.json``. Rejestr stron: ``PAGES``.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout,
                               QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSpinBox, QStackedWidget, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from studio_hd import update_check as U
from studio_hd.i18n import LANGUAGES, tr
from studio_hd.ui import theme as T
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip


# ---------------------------------------------------------------- domyślne wartości („Przywróć domyślne”)
def _defaults() -> dict:
    from studio_hd.ui.video.keymap import DEFAULT_SCHEME
    return {
        "language": "pl", "autosave_min": 2, "start/show_dialog": True,
        "theme": T.DEFAULT_THEME, "accent": T.DEFAULT_ACCENT, "ui/font_px": T.DEFAULT_FONT_PX,
        "snap": True, "rulers": True, "video/import_to_episode": "ask",
        "video/keymap": DEFAULT_SCHEME, "video/trans_dur": 0.5, "video/normalize": "1", "video/limit_mb": 0,
        "video/name_pattern": "{projekt} - {nazwa}",                       # nazwy plików eksportu
        "video/wave_style": "bottom", "video/wave_scale": "linear",          # etap 19
        "video/play_rate": 1.0,                                              # etap 18
        "video/anim_in": "", "video/anim_in_dur": 0, "video/anim_out": "", "video/anim_out_dur": 0,  # nowe napisy
        "video/proxy_mode": None, "video/proxy_cache_gb": None,     # None = wartość domyślna z proxy_jobs
        **{f"social/{p}/{k}": "" for p in ("default", *_social_platforms())     # profil do animacji CTA
           for k in ("name", "handle", "count", "avatar")},
        # miejsca bazowe animacji (social/place/…), domyślne wartości Shortsów (shorts/…) i layouty bazowe
        # (graphics/base_layout/…) nie mają tu wpisów: brak klucza = wartość domyślna
        "social/lang": "",                                  # język animacji CTA ("" = jak interfejs)
        **_rec_defaults(),                                  # etap 28: nagrywanie głosu
        **_stt_defaults(),                                  # etap 29: mowa i napisy
        **_update_defaults(),                               # sprawdzanie aktualizacji
        **_obs_defaults(),                                  # skrypt OBS: znaczniki i odcinki
    }


def _obs_defaults() -> dict:
    from studio_hd.core.obs_bridge import DEFAULTS
    return dict(DEFAULTS)


def _update_defaults() -> dict:
    from studio_hd.update_check import DEFAULTS
    return dict(DEFAULTS)


def _stt_defaults() -> dict:
    from studio_hd.ui.video.stt_jobs import DEFAULTS
    return dict(DEFAULTS)


def _rec_defaults() -> dict:
    from studio_hd.ui.video.voice_panel import DEFAULTS
    return dict(DEFAULTS)


def _social_platforms() -> tuple[str, ...]:
    from studio_hd.video.cta import PLATFORMS
    return tuple(PLATFORMS)


class _DefaultsView:
    """Udaje QSettings z samymi wartościami domyślnymi – strony wczytują z niego „Przywróć domyślne”."""

    def __init__(self):
        self.d = _defaults()

    def value(self, key, default=None, type=None):  # noqa: A002 - sygnatura jak QSettings.value
        v = self.d.get(key)
        return default if v is None else v


def _bool(v) -> bool:
    return v in (True, "true", "True", "1", 1)


def show_start_dialog(settings) -> bool:
    """Ogólne → „Pokazuj okno powitalne przy starcie” (domyślnie tak)."""
    return _bool(settings.value("start/show_dialog", True))


# ---------------------------------------------------------------- strona – baza
class SettingsPage(QWidget):
    """Strona okna Ustawień: grupy z formularzem. ``changed`` włącza „Zastosuj”."""

    changed = Signal()
    key = ""

    def __init__(self, dlg: "SettingsDialog"):
        super().__init__()
        self.dlg = dlg
        self.setObjectName("SettingsPageBody")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(4, 0, 10, 8)
        self._lay.setSpacing(10)
        self.build()
        self._lay.addStretch(1)

    def build(self) -> None:
        raise NotImplementedError

    def group(self, title: str) -> QFormLayout:
        box = QGroupBox(title)
        box.setObjectName("SettingsGroup")
        f = QFormLayout(box)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        f.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        f.setContentsMargins(14, 14, 14, 12)
        f.setHorizontalSpacing(14)
        f.setVerticalSpacing(9)
        self._lay.addWidget(box)
        return f

    def watch(self, *widgets) -> None:
        """Zmiana pola = sygnał ``changed``."""
        emit = lambda *_a: self.changed.emit()  # noqa: E731 - sygnały pól niosą wartość, changed – nie
        for w in widgets:
            if isinstance(w, QComboBox):
                w.currentIndexChanged.connect(emit)
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
                w.valueChanged.connect(emit)
            elif isinstance(w, QAbstractButton):
                w.toggled.connect(emit)
            elif isinstance(w, QLineEdit):
                w.textChanged.connect(emit)

    def load(self, s) -> None:
        pass

    def save(self, s) -> None:
        pass

    def focus_on(self, focus) -> None:
        """Odnośnik z innego okna: pokaż na stronie konkretne ustawienie (``SettingsDialog.show_page``)."""


def _hint(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("Hint")
    lab.setWordWrap(True)
    return lab


def _combo_set(cb: QComboBox, data) -> None:
    cb.setCurrentIndex(max(0, cb.findData(data)))


# ---------------------------------------------------------------- Ogólne
class GeneralPage(SettingsPage):
    key = "general"

    def build(self) -> None:
        f = self.group(tr("Ogólne"))
        self.lang = QComboBox()
        for k, v in LANGUAGES.items():
            self.lang.addItem(v, k)
        set_tip(self.lang, "Język interfejsu")
        f.addRow(tr("Język (po restarcie)"), self.lang)
        self.autosave = QSpinBox()
        self.autosave.setRange(0, 60)
        self.autosave.setSuffix(" min")
        set_tip(self.autosave, "Autozapis")
        f.addRow(tr("Autozapis co (0 = wył.)"), self.autosave)
        f2 = self.group(tr("Uruchamianie"))
        self.show_start = QCheckBox(tr("Pokazuj okno powitalne przy starcie"))
        set_tip(self.show_start, "Pokazuj okno powitalne przy starcie")
        f2.addRow(self.show_start)
        f2.addRow(_hint(tr("Wyłączone: program od razu otwiera nowy projekt w ostatnio używanym trybie (Grafika "
                           "albo Wideo). Gdy jest autozapis do odzyskania, okno powitalne pojawi się i tak.")))
        f3 = self.group(tr("Aktualizacje"))
        self.auto_update = QCheckBox(tr("Sprawdzaj aktualizacje przy starcie (raz na dobę)"))
        set_tip(self.auto_update, "Sprawdzaj aktualizacje przy starcie")
        f3.addRow(self.auto_update)
        f3.addRow(_hint(tr("Gdy wyjdzie nowa wersja, przy starcie zobaczysz, co się zmieniło, i zdecydujesz: "
                           "zaktualizować, przypomnieć później albo pominąć tę wersję. Program pobiera z GitHuba tylko "
                           "numer najnowszej wersji i listę zmian – nie wysyła żadnych danych o Tobie ani "
                           "o projektach. Ręcznie: Pomoc → „Sprawdź aktualizacje…”.")))
        self.watch(self.lang, self.autosave, self.show_start, self.auto_update)

    def load(self, s) -> None:
        _combo_set(self.lang, s.value("language", "pl"))
        self.autosave.setValue(int(s.value("autosave_min", 2)))
        self.show_start.setChecked(show_start_dialog(s))
        self.auto_update.setChecked(_bool(s.value(U.KEY_AUTO, U.DEFAULTS[U.KEY_AUTO])))

    def save(self, s) -> None:
        s.setValue("language", self.lang.currentData())
        s.setValue("autosave_min", self.autosave.value())
        s.setValue("start/show_dialog", self.show_start.isChecked())
        s.setValue(U.KEY_AUTO, self.auto_update.isChecked())


# ---------------------------------------------------------------- Wygląd
def theme_preview(t: T.Theme, accent: str, w: int = 128, h: int = 80) -> QPixmap:
    """Miniatura okna w barwach motywu: pasek menu, panel boczny, płótno, przycisk w akcencie."""
    ratio = 2
    pm = QPixmap(w * ratio, h * ratio)
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), 7, 7)
    p.setClipPath(clip)
    p.fillRect(QRectF(0, 0, w, h), QColor(t.bg))
    p.fillRect(QRectF(0, 0, w, 12), QColor(t.bg))
    p.fillRect(QRectF(0, 12, w, 1), QColor(t.border))
    for i in range(3):
        p.fillRect(QRectF(7 + i * 18, 4.5, 12, 3), QColor(t.text_dim))
    p.fillRect(QRectF(0, 13, 38, h - 13), QColor(t.bg2))
    p.fillRect(QRectF(38, 13, 1, h - 13), QColor(t.border))
    for i in range(4):
        p.fillRect(QRectF(6, 20 + i * 11, 26 - (i % 2) * 8, 4), QColor(t.text if i == 0 else t.text_dim))
    p.fillRect(QRectF(39, 13, w - 39, h - 13 - 24), QColor(t.canvas_bg))
    p.fillRect(QRectF(56, 21, w - 74, h - 13 - 24 - 16), QColor("#ffffff") if t.dark else QColor(t.bg2))
    p.fillRect(QRectF(39, h - 24, w - 39, 24), QColor(t.timeline_bg))
    p.fillRect(QRectF(39, h - 24, w - 39, 1), QColor(t.border))
    p.fillRect(QRectF(46, h - 18, 34, 6), QColor("#4c6ef5"))
    p.fillRect(QRectF(82, h - 18, 22, 6), QColor("#ae3ec9"))
    p.fillRect(QRectF(46, h - 10, 58, 5), QColor("#2f9e44"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(accent))
    p.drawRoundedRect(QRectF(w - 40, 17, 32, 9), 3, 3)
    p.setClipping(False)
    p.setPen(QColor(t.border))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 7, 7)
    p.end()
    return pm


class ThemeTile(QFrame):
    """Kafelek motywu: miniatura + podpis. Klik wybiera motyw."""

    clicked = Signal(str)

    def __init__(self, t: T.Theme, accent: str):
        super().__init__()
        self.theme = t
        self.setObjectName("ThemeTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        self.pic = QLabel()
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.pic)
        self.label = QLabel(tr(t.name))
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.label)
        self.setToolTip(tr(t.name))
        self.set_accent(accent)

    def set_accent(self, accent: str) -> None:
        self.pic.setPixmap(theme_preview(self.theme, accent))

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.theme.key)
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.clicked.emit(self.theme.key)
            return
        super().keyPressEvent(e)


def _swatch(color: str, size: int = 22) -> QPixmap:
    ratio = 2
    pm = QPixmap(size * ratio, size * ratio)
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    p.end()
    return pm


class AppearancePage(SettingsPage):
    key = "appearance"

    def build(self) -> None:
        self._loading = True
        f = self.group(tr("Motyw"))
        row = QHBoxLayout()
        row.setSpacing(2)
        self.tiles: dict[str, ThemeTile] = {}
        for k, t in T.THEMES.items():
            tile = ThemeTile(t, T.current_accent())
            tile.clicked.connect(self._pick_theme)
            self.tiles[k] = tile
            row.addWidget(tile)
        row.addStretch(1)
        f.addRow(row)
        self.theme_key = T.current().key
        for tile in self.tiles.values():
            set_tip(tile, "Motyw wyglądu")
        f2 = self.group(tr("Kolor akcentu"))
        arow = QHBoxLayout()
        arow.setSpacing(4)
        self.accent_group = QButtonGroup(self)
        self.accent_group.setExclusive(True)
        self.accent_btns: dict[str, QToolButton] = {}
        for name, col in T.ACCENTS.items():
            b = QToolButton()
            b.setCheckable(True)
            b.setIcon(_swatch(col))
            b.setIconSize(QSize(22, 22))
            b.setToolTip(tr(name))
            set_tip(b, "Kolor akcentu")
            b.setProperty("accent", col)
            b.setText(tr(name))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            self.accent_group.addButton(b)
            self.accent_btns[col] = b
            arow.addWidget(b)
        self.accent_name = QLabel()
        self.accent_name.setObjectName("Hint")
        arow.addSpacing(8)
        arow.addWidget(self.accent_name)
        arow.addStretch(1)
        f2.addRow(arow)
        self.accent_group.buttonToggled.connect(self._accent_toggled)
        f3 = self.group(tr("Tekst"))
        self.font = QComboBox()
        for px in T.FONT_SIZES:
            self.font.addItem(tr("{px} px").format(px=px) + ("  " + tr("(domyślnie)") if px == T.DEFAULT_FONT_PX
                                                              else ""), px)
        set_tip(self.font, "Wielkość czcionki interfejsu")
        self.font.currentIndexChanged.connect(lambda *_a: self._live())
        f3.addRow(tr("Wielkość czcionki interfejsu"), self.font)
        f4 = self.group(tr("Okno"))
        self.title_bar = QCheckBox(tr("Własny pasek tytułu okna (ciemny, w kolorach motywu)"))
        set_tip(self.title_bar, "Własny pasek tytułu okna")
        f4.addRow(self.title_bar)
        f4.addRow(_hint(tr("Zmiana paska tytułu działa po ponownym uruchomieniu programu.")))
        self._lay.addWidget(_hint(tr("Zmiany widać od razu. „Anuluj” przywraca wygląd sprzed otwarcia okna.")))
        self.watch(self.font, self.title_bar)
        self._loading = False

    def accent(self) -> str:
        b = self.accent_group.checkedButton()
        return str(b.property("accent")) if b is not None else T.DEFAULT_ACCENT

    def _pick_theme(self, key: str) -> None:
        if key == self.theme_key:
            return
        self._set_theme(key)
        self.changed.emit()
        self._live()

    def _set_theme(self, key: str) -> None:
        self.theme_key = key if key in T.THEMES else T.DEFAULT_THEME
        for k, tile in self.tiles.items():
            tile.set_selected(k == self.theme_key)

    def _accent_toggled(self, b, on: bool) -> None:
        if not on:
            return
        self.accent_name.setText(b.text())
        for tile in self.tiles.values():
            tile.set_accent(self.accent())
        if not self._loading:
            self.changed.emit()
            self._live()

    def _live(self) -> None:
        """Podgląd na żywo – cała aplikacja w wybranym motywie (Anuluj wraca do poprzedniego)."""
        if self._loading:
            return
        T.apply_theme(QApplication.instance(), self.accent(), self.theme_key, int(self.font.currentData()))

    def load(self, s) -> None:
        self._loading = True
        try:
            self._set_theme(T.theme_key(s))
            acc = T.accent_of(s)
            b = self.accent_btns.get(acc) or self.accent_btns.get(T.DEFAULT_ACCENT)
            b.setChecked(True)
            self.accent_name.setText(b.text())
            for tile in self.tiles.values():
                tile.set_accent(self.accent())
            _combo_set(self.font, T.font_px(s))
            from studio_hd.ui.title_bar import enabled
            self.title_bar.setChecked(enabled(s))
        finally:
            self._loading = False

    def save(self, s) -> None:
        s.setValue("theme", self.theme_key)
        s.setValue("accent", self.accent())
        s.setValue("ui/font_px", int(self.font.currentData()))
        from studio_hd.ui.title_bar import SETTING
        s.setValue(SETTING, self.title_bar.isChecked())


# ---------------------------------------------------------------- Grafika
class GraphicsPage(SettingsPage):
    key = "graphics"

    def build(self) -> None:
        f = self.group(tr("Płótno"))
        self.snap = QCheckBox(tr("Przyciąganie do krawędzi i środków"))
        set_tip(self.snap, "Przyciąganie do krawędzi i środków")
        f.addRow(self.snap)
        self.rulers = QCheckBox(tr("Pokaż linijki"))
        set_tip(self.rulers, "Pokaż linijki")
        f.addRow(self.rulers)
        self.watch(self.snap, self.rulers)
        from studio_hd.core.base_layout import ORIENTATIONS
        from studio_hd.ui.base_layout_field import BaseLayoutField
        f2 = self.group(tr("Layout bazowy nowych grafik"))
        f2.addRow(_hint(tr("Nowa grafika zaczyna się od tego layoutu zamiast pustej kartki – osobno dla formatów "
                           "poziomych, pionowych i kwadratowych. Przy tworzeniu grafiki możesz go wyłączyć, a później "
                           "zmienić w zakładce Layouty.")))
        self.base: dict[str, BaseLayoutField] = {}
        for k, label in ORIENTATIONS.items():
            self.base[k] = BaseLayoutField(k)
            self.base[k].changed.connect(self.changed.emit)
            f2.addRow(tr(label), self.base[k])

    def load(self, s) -> None:
        from studio_hd.core.base_layout import key
        self.snap.setChecked(_bool(s.value("snap", True)))
        self.rulers.setChecked(_bool(s.value("rulers", True)))
        for k, field in self.base.items():
            field.set_value(str(s.value(key(k), "") or ""))

    def save(self, s) -> None:
        from studio_hd.core.base_layout import key
        for k, field in self.base.items():
            if field.value:
                s.setValue(key(k), field.value)
            else:
                s.remove(key(k))
        s.setValue("snap", self.snap.isChecked())
        s.setValue("rulers", self.rulers.isChecked())


# ---------------------------------------------------------------- Tryb Wideo
class VideoPage(SettingsPage):
    key = "video"

    def build(self) -> None:
        f = self.group(tr("Montaż"))
        self.scheme = QComboBox()
        self._fill_schemes()
        set_tip(self.scheme, "Schemat skrótów")
        self.b_keys = QPushButton(icon("settings"), tr("Edytuj skróty…"))
        set_tip(self.b_keys, "Edytuj skróty…")
        self.b_keys.clicked.connect(lambda: self.edit_shortcuts())
        krow = QHBoxLayout()
        krow.addWidget(self.scheme, 1)
        krow.addWidget(self.b_keys)
        f.addRow(tr("Schemat skrótów"), krow)
        self.trans_dur = QDoubleSpinBox()
        self.trans_dur.setRange(0.1, 5.0)
        self.trans_dur.setSingleStep(0.1)
        self.trans_dur.setDecimals(1)
        self.trans_dur.setSuffix(" s")
        set_tip(self.trans_dur, "Domyślna długość przejścia")
        f.addRow(tr("Domyślna długość przejścia"), self.trans_dur)
        from studio_hd.ui.video.visuals import WAVE_SCALES, WAVE_STYLES
        ft = self.group(tr("Oś czasu"))                  # etap 19: wygląd fali dźwięku
        self.wave_style = QComboBox()
        for k, label in WAVE_STYLES.items():
            self.wave_style.addItem(tr(label), k)
        set_tip(self.wave_style, "Fala dźwięku")
        ft.addRow(tr("Fala dźwięku"), self.wave_style)
        self.wave_scale = QComboBox()
        for k, label in WAVE_SCALES.items():
            self.wave_scale.addItem(tr(label), k)
        set_tip(self.wave_scale, "Skala fali")
        ft.addRow(tr("Skala fali"), self.wave_scale)
        ft.addRow(_hint(tr("Decybele: ciche fragmenty są lepiej widoczne (zakres 48 dB).")))
        from studio_hd.video.presets import PRESETS, presets_for
        fa = self.group(tr("Nowe napisy"))               # domyślna animacja wejścia / wyjścia nowych napisów
        self.anim: dict[str, QComboBox] = {}
        self.anim_dur: dict[str, QDoubleSpinBox] = {}
        for kind, label in (("in", "Animacja wejścia"), ("out", "Animacja wyjścia")):
            combo = QComboBox()
            combo.addItem(tr("Brak"), "")
            for pid in presets_for(kind):
                combo.addItem(tr(PRESETS[pid].label), pid)
            set_tip(combo, "Domyślna animacja wejścia" if kind == "in" else "Domyślna animacja wyjścia")
            dur = QDoubleSpinBox()
            dur.setRange(0.0, 10.0)
            dur.setSingleStep(0.1)
            dur.setDecimals(2)
            dur.setSuffix(" s")
            dur.setSpecialValueText(tr("jak w animacji"))
            set_tip(dur, "Czas domyślnej animacji")
            combo.currentIndexChanged.connect(lambda _i, c=combo, d=dur: d.setEnabled(bool(c.currentData())))
            row = QHBoxLayout()
            row.addWidget(combo, 1)
            row.addWidget(dur)
            fa.addRow(tr(label), row)
            self.anim[kind], self.anim_dur[kind] = combo, dur
        fa.addRow(_hint(tr("Dostaje ją każdy nowy napis: Ctrl+T, T / G scenariusza, wklejony tekst. Ustawisz ją "
                           "też we Właściwościach → Animacja przyciskiem „Ustaw jako domyślną”.")))
        from studio_hd.ui.video.visuals import SCRIPT_DUR_RANGE
        self.script_dur = QDoubleSpinBox()
        self.script_dur.setRange(*SCRIPT_DUR_RANGE)
        self.script_dur.setSingleStep(0.5)
        self.script_dur.setDecimals(1)
        self.script_dur.setSuffix(" s")
        set_tip(self.script_dur, "Długość napisu scenariusza")
        fa.addRow(tr("Długość napisu scenariusza"), self.script_dur)
        self._build_shorts()
        f2 = self.group(tr("Eksport"))
        self.normalize = QCheckBox(tr("Normalizuj głośność (−14 LUFS)"))
        set_tip(self.normalize, "Normalizuj głośność (−14 LUFS)")
        f2.addRow(self.normalize)
        self.limit = QSpinBox()
        self.limit.setRange(0, 100_000)
        self.limit.setSingleStep(50)
        self.limit.setSuffix(" MB")
        self.limit.setSpecialValueText(tr("bez limitu"))
        set_tip(self.limit, "Limit rozmiaru pliku wideo")
        f2.addRow(tr("Limit rozmiaru pliku"), self.limit)
        from studio_hd.ui.video.export_dialog import NAME_PATTERN
        self.name_pattern = QLineEdit()
        self.name_pattern.setPlaceholderText(NAME_PATTERN)
        set_tip(self.name_pattern, "Wzorzec nazwy pliku")
        f2.addRow(tr("Nazwa pliku"), self.name_pattern)
        f2.addRow(_hint(tr("Domyślne wartości okna eksportu – można je zmienić przy każdym eksporcie. Nazwa pliku: "
                           "{projekt} – nazwa projektu, {nazwa} – sekwencja, {źródło} – film źródłowy Shorta, "
                           "{highlight} – nazwa highlightu; ta sama nazwa trafia do klatek, głosu i napisów.")))
        from studio_hd.ui.video.voice_panel import BITS
        from studio_hd.video import recorder as R
        fr = self.group(tr("Nagrywanie głosu"))           # etap 28
        self.rec_device = QComboBox()
        self.rec_device.addItem(tr("Domyślny mikrofon systemu"), "")
        for dev_id, name, _default in R.input_devices():
            self.rec_device.addItem(name, dev_id)
        set_tip(self.rec_device, "Mikrofon")
        fr.addRow(tr("Mikrofon"), self.rec_device)
        row = QHBoxLayout()
        self.rec_dir = QLineEdit()
        self.rec_dir.setPlaceholderText(tr("obok projektu („<nazwa> – nagrania”)"))
        set_tip(self.rec_dir, "Folder nagrań")
        row.addWidget(self.rec_dir, 1)
        self.b_rec_dir = QPushButton(icon("folder_open"), "")
        set_tip(self.b_rec_dir, "Wybierz folder nagrań")
        self.b_rec_dir.clicked.connect(self._pick_rec_dir)
        row.addWidget(self.b_rec_dir)
        fr.addRow(tr("Folder nagrań"), row)
        self.rec_bits = QComboBox()
        for b, label in BITS.items():
            self.rec_bits.addItem(tr(label), b)
        set_tip(self.rec_bits, "Format nagrania")
        fr.addRow(tr("Format nagrania"), self.rec_bits)
        self.rec_latency = QSpinBox()
        self.rec_latency.setRange(-500, 500)
        self.rec_latency.setSingleStep(5)
        self.rec_latency.setSuffix(" ms")
        set_tip(self.rec_latency, "Opóźnienie mikrofonu")
        fr.addRow(tr("Opóźnienie mikrofonu"), self.rec_latency)
        self.rec_tip = QCheckBox(tr("Przypominaj o słuchawkach przed nagraniem"))
        set_tip(self.rec_tip, "Przypominaj o słuchawkach przed nagraniem")
        fr.addRow(self.rec_tip)
        fr.addRow(_hint(tr("Puste pole folderu: nagrania trafiają obok pliku projektu. Opóźnienie przesuwa nagrania "
                           "względem obrazu – dodatnie, gdy głos na osi jest za późno.")))
        self.watch(self.scheme, self.trans_dur, self.wave_style, self.wave_scale, self.normalize, self.limit,
                   self.name_pattern, self.script_dur, *self.anim.values(), *self.anim_dur.values(), self.rec_device,
                   self.rec_dir, self.rec_bits, self.rec_latency, self.rec_tip)

    def _pick_rec_dir(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        d = QFileDialog.getExistingDirectory(self, tr("Folder nagrań"), self.rec_dir.text())
        if d:
            self.rec_dir.setText(d)

    def _build_shorts(self) -> None:
        """Domyślne wartości okna „Szablon pionowy” (cały film i Short z highlightu)."""
        from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
        from studio_hd.video import shorts_defaults as SDF
        from studio_hd.video.layouts import TEMPLATES
        f = self.group(tr("Shortsy (szablon pionowy)"))
        self.shorts_box = f.parentWidget()
        self.sh_template = QComboBox()
        for k, label in TEMPLATES.items():
            self.sh_template.addItem(tr(label), k)
        set_tip(self.sh_template, "Szablon pionowy")
        f.addRow(tr("Szablon bazowy"), self.sh_template)
        self.sh_top_from_name = QCheckBox(tr("Napis u góry = nazwa highlightu"))
        set_tip(self.sh_top_from_name, "Napis u góry = nazwa highlightu")
        f.addRow(self.sh_top_from_name)
        self.sh_top = QLineEdit()
        set_tip(self.sh_top, "Napis u góry")
        f.addRow(tr("Napis u góry"), self.sh_top)
        self.sh_bottom = QLineEdit()
        set_tip(self.sh_bottom, "Napis na dole")
        f.addRow(tr("Napis na dole"), self.sh_bottom)
        self.sh_style = QComboBox()
        for name in BUILTIN_TEXT_STYLES:
            self.sh_style.addItem(name, name)
        set_tip(self.sh_style, "Styl napisów")
        f.addRow(tr("Styl napisów"), self.sh_style)
        self.sh_blur = QCheckBox(tr("Rozmyte tło zamiast czarnych pasów"))
        set_tip(self.sh_blur, "Rozmyte tło zamiast czarnych pasów")
        f.addRow(self.sh_blur)
        self.sh_share = QSpinBox()
        self.sh_share.setRange(20, 60)
        self.sh_share.setSuffix(" %")
        set_tip(self.sh_share, "Wysokość kamerki")
        f.addRow(tr("Kamerka – wysokość"), self.sh_share)
        self.sh_name = QLineEdit()
        self.sh_name.setPlaceholderText(SDF.NAME_PATTERN)
        set_tip(self.sh_name, "Wzorzec nazwy Shorta")
        f.addRow(tr("Nazwa Shorta"), self.sh_name)
        self.sh_example = QLabel()
        self.sh_example.setObjectName("Dim")
        f.addRow("", self.sh_example)
        self.sh_name.textChanged.connect(self._short_example)
        self._short_example()
        f.addRow(_hint(tr("Od tych wartości zaczyna okno „Szablon pionowy” – przy każdym Shorcie możesz je zmienić. "
                          "Nazwa Shorta z highlightu: {highlight} – nazwa highlightu, {nr} – jego numer w filmie, "
                          "{źródło} – sekwencja źródłowa, {projekt} – nazwa projektu.")))
        self.watch(self.sh_template, self.sh_top_from_name, self.sh_top, self.sh_bottom, self.sh_style, self.sh_blur,
                   self.sh_share, self.sh_name)

    def _short_example(self, *_a) -> None:
        from studio_hd.video.shorts_defaults import short_name
        self.sh_example.setText(tr("np. {name}").format(
            name=short_name(self.sh_name.text(), "Boss", tr("Odcinek 12"), tr("Moja gra"), 3)))

    def _load_shorts(self, s) -> None:
        from studio_hd.video import shorts_defaults as SDF
        d = SDF.load(s)
        _combo_set(self.sh_template, d["template"])
        self.sh_top_from_name.setChecked(d["top_from_name"])
        self.sh_top.setText(d["top_text"])
        self.sh_bottom.setText(d["bottom_text"])
        _combo_set(self.sh_style, d["style"])
        self.sh_blur.setChecked(d["blur_bg"])
        self.sh_share.setValue(d["facecam_share"])
        self.sh_name.setText(d["name_pattern"])

    def _fill_schemes(self) -> None:
        from studio_hd.ui.video import keymap as KM
        self.scheme.blockSignals(True)
        self.scheme.clear()
        for sch in KM.all_schemes(self.dlg.settings):
            self.scheme.addItem(sch.name, sch.sid)
        self.scheme.blockSignals(False)

    def edit_shortcuts(self, run: bool = True):
        """Edytor schematów. Jego OK zapisuje schematy od razu, a wybór schematu – dopiero Zastosuj / OK Ustawień."""
        from studio_hd.ui.video.keymap_dialog import KeymapDialog
        par = self.dlg.parent()
        reserved = par.video_reserved_keys() if hasattr(par, "video_reserved_keys") else {}
        d = KeymapDialog(self.dlg.settings, self.scheme.currentData(), reserved, self.dlg)
        d.accepted.connect(lambda: self._schemes_edited(d.scheme.sid))
        if run:
            d.exec()
        return d

    def _schemes_edited(self, sid: str) -> None:
        self._fill_schemes()
        _combo_set(self.scheme, sid)
        ws = self.dlg.workspace()
        if ws is not None:                       # bieżący schemat mógł dostać inne klawisze albo zniknąć
            ws.apply_scheme(ws.scheme)
        self.changed.emit()

    def _save_shorts(self, s) -> None:
        from studio_hd.video import shorts_defaults as SDF
        SDF.save(s, {"template": self.sh_template.currentData(), "top_from_name": self.sh_top_from_name.isChecked(),
                     "top_text": self.sh_top.text().strip(), "bottom_text": self.sh_bottom.text().strip(),
                     "style": self.sh_style.currentData(), "blur_bg": self.sh_blur.isChecked(),
                     "facecam_share": self.sh_share.value(),
                     "name_pattern": self.sh_name.text().strip() or SDF.NAME_PATTERN})

    def focus_on(self, focus) -> None:
        if focus != "shorts":
            return
        area = self.dlg.stack.currentWidget()
        # po ułożeniu strony (okno mogło się jeszcze nie pokazać)
        QTimer.singleShot(0, self, lambda: area.verticalScrollBar().setValue(self.shorts_box.y()))

    def load(self, s) -> None:
        self._load_shorts(s)
        from studio_hd.ui.video import keymap as KM
        from studio_hd.ui.video.visuals import wave_scale, wave_style
        sid = str(s.value(KM.KEY_ACTIVE, KM.DEFAULT_SCHEME) or KM.DEFAULT_SCHEME)
        _combo_set(self.scheme, KM.LEGACY.get(sid, sid))
        _combo_set(self.wave_style, wave_style(s))
        _combo_set(self.wave_scale, wave_scale(s))
        try:
            self.trans_dur.setValue(float(s.value("video/trans_dur", 0.5) or 0.5))
        except (TypeError, ValueError):
            self.trans_dur.setValue(0.5)
        self.normalize.setChecked(str(s.value("video/normalize", "1")) not in ("0", "false", "False"))
        self.limit.setValue(int(float(s.value("video/limit_mb", 0) or 0)))
        from studio_hd.ui.video.export_dialog import name_pattern
        self.name_pattern.setText(name_pattern(s))
        from studio_hd.ui.video.visuals import default_anim, script_duration
        self.script_dur.setValue(script_duration(s))
        for kind, combo in self.anim.items():
            d = default_anim(s, kind)
            _combo_set(combo, d[0] if d else "")
            try:
                sec = float(s.value(f"video/anim_{kind}_dur", 0) or 0) if d else 0.0
            except (TypeError, ValueError):
                sec = 0.0
            self.anim_dur[kind].setValue(sec)
            self.anim_dur[kind].setEnabled(bool(d))
        from studio_hd.ui.video.voice_panel import rec_bits, rec_opt
        dev = rec_opt(s, "video/rec_device")
        if dev and self.rec_device.findData(dev) < 0:
            self.rec_device.addItem(tr("(niepodłączony)") + " " + dev[:24], dev)
        _combo_set(self.rec_device, dev)
        self.rec_dir.setText(rec_opt(s, "video/rec_dir"))
        _combo_set(self.rec_bits, rec_bits(s))
        self.rec_latency.setValue(rec_opt(s, "video/rec_latency_ms"))
        self.rec_tip.setChecked(rec_opt(s, "video/rec_tip"))

    def save(self, s) -> None:
        self._save_shorts(s)
        s.setValue("video/keymap", self.scheme.currentData())
        s.setValue("video/trans_dur", round(self.trans_dur.value(), 1))
        s.setValue("video/wave_style", self.wave_style.currentData())
        s.setValue("video/wave_scale", self.wave_scale.currentData())
        s.setValue("video/normalize", "1" if self.normalize.isChecked() else "0")
        s.setValue("video/limit_mb", self.limit.value())
        from studio_hd.ui.video.export_dialog import NAME_KEY, NAME_PATTERN
        s.setValue(NAME_KEY, self.name_pattern.text().strip() or NAME_PATTERN)
        s.setValue("video/script_dur", round(self.script_dur.value(), 1))
        from studio_hd.ui.video.visuals import set_default_anim
        for kind, combo in self.anim.items():
            set_default_anim(s, kind, combo.currentData(), self.anim_dur[kind].value())
        s.setValue("video/rec_device", self.rec_device.currentData() or "")
        s.setValue("video/rec_dir", self.rec_dir.text().strip())
        s.setValue("video/rec_bits", int(self.rec_bits.currentData() or 16))
        s.setValue("video/rec_latency_ms", self.rec_latency.value())
        s.setValue("video/rec_tip", self.rec_tip.isChecked())


# ---------------------------------------------------------------- Podgląd i sprzęt (etap 10)
class PreviewPage(SettingsPage):
    key = "preview"

    def build(self) -> None:
        from studio_hd.ui.video.proxy_jobs import HwCheckJob, hw_result
        from studio_hd.video import proxy as P
        from studio_hd.video.playback import RATES, rate_label
        from studio_hd.i18n import language
        fp = self.group(tr("Odtwarzanie"))               # etap 18: prędkość podglądu (Spacja / Odtwórz)
        self.play_rate = QComboBox()
        for r in RATES:
            self.play_rate.addItem(rate_label(r, language() == "pl"), r)
        set_tip(self.play_rate, "Prędkość odtwarzania")
        fp.addRow(tr("Prędkość odtwarzania"), self.play_rate)
        fp.addRow(_hint(tr("Zmienia się też przyciskiem „1×” pod podglądem. Do 2× dźwięk gra z zachowaną "
                           "wysokością, przy większej prędkości jest wyciszony. J / L działają jak dotąd.")))
        f = self.group(tr("Pliki podglądowe (proxy)"))
        self.proxy_mode = QComboBox()
        for m in P.MODES:
            self.proxy_mode.addItem(tr(P.MODE_LABELS[m]), m)
        set_tip(self.proxy_mode, "Pliki podglądowe")
        f.addRow(tr("Pliki podglądowe (proxy)"), self.proxy_mode)
        row = QHBoxLayout()
        self.proxy_limit = QSpinBox()
        self.proxy_limit.setRange(1, 2000)
        self.proxy_limit.setSuffix(" GB")
        set_tip(self.proxy_limit, "Limit cache plików podglądowych")
        row.addWidget(self.proxy_limit)
        self.cache_label = QLabel()
        self.cache_label.setObjectName("Hint")
        row.addWidget(self.cache_label, 1)
        self.b_clear_cache = QPushButton(icon("trash"), tr("Wyczyść cache"))
        set_tip(self.b_clear_cache, "Wyczyść cache plików podglądowych")
        self.b_clear_cache.clicked.connect(self._clear_proxy_cache)
        row.addWidget(self.b_clear_cache)
        f.addRow(tr("Limit cache"), row)
        f2 = self.group(tr("Sprzęt"))
        self.hw_label = QLabel()
        self.hw_label.setWordWrap(True)
        self.hw_label.setMinimumWidth(320)
        self.b_hwcheck = QPushButton(tr("Oceń ponownie"))
        set_tip(self.b_hwcheck, "Oceń sprzęt ponownie")
        self.b_hwcheck.clicked.connect(self._rerun_hwcheck)
        hw_row = QVBoxLayout()
        hw_row.addWidget(self.hw_label)
        hw_row.addWidget(self.b_hwcheck, 0, Qt.AlignmentFlag.AlignLeft)
        f2.addRow(tr("Ocena sprzętu"), hw_row)
        self.hwjob = HwCheckJob(self.dlg.settings, self)
        self.hwjob.stage.connect(lambda text, frac: self.hw_label.setText(f"{tr(text)}  {int(100 * frac)} %"))
        self.hwjob.finished.connect(self._hw_finished)
        self._update_cache_label()
        self._show_hw(hw_result(self.dlg.settings))
        self.watch(self.play_rate, self.proxy_mode, self.proxy_limit)

    def load(self, s) -> None:
        from studio_hd.ui.video.preview import play_rate
        from studio_hd.ui.video.proxy_jobs import proxy_limit_gb, proxy_mode
        _combo_set(self.play_rate, play_rate(s))
        _combo_set(self.proxy_mode, proxy_mode(s))
        self.proxy_limit.setValue(int(round(proxy_limit_gb(s))))

    def save(self, s) -> None:
        s.setValue("video/play_rate", float(self.play_rate.currentData()))
        s.setValue("video/proxy_mode", self.proxy_mode.currentData())
        s.setValue("video/proxy_cache_gb", self.proxy_limit.value())

    def _update_cache_label(self) -> None:
        from studio_hd.video import proxy as P
        n = P.cache_size()
        self.cache_label.setText(tr("zajęte: {size}").format(
            size=f"{n / 1024 ** 3:.1f} GB".replace(".", ",") if n >= 1024 ** 3 else f"{n / 1024 ** 2:.0f} MB"))

    def _clear_proxy_cache(self) -> None:
        from studio_hd.video import proxy as P
        ws = self.dlg.workspace()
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
        ws = self.dlg.workspace()
        if ws is not None and res:
            ws._apply_hw_defaults(res)
            ws.proxies.evaluate()

    def stop(self) -> None:
        self.hwjob.stop()


# ---------------------------------------------------------------- Biblioteka
class LibraryPage(SettingsPage):
    key = "library"

    def build(self) -> None:
        f = self.group(tr("Biblioteka"))
        self.lib_path = QLineEdit(self._path())
        self.lib_path.setReadOnly(True)
        set_tip(self.lib_path, "Folder biblioteki")
        self.b_open = QPushButton(icon("open"), tr("Otwórz folder biblioteki"))
        set_tip(self.b_open, "Otwórz folder biblioteki")
        self.b_open.clicked.connect(self._open)
        f.addRow(tr("Folder"), self.lib_path)
        f.addRow("", self.b_open)
        f.addRow(_hint(tr("Obrazy, nagrania i dźwięki dodane do biblioteki są przechowywane w tym folderze. "
                          "Nagrania wideo w projektach są tylko linkowane.")))
        self._build_synced()

    # ------------------------------------------------------------ foldery synchronizowane (etap 22)
    def _build_synced(self) -> None:
        f = self.group(tr("Foldery synchronizowane"))
        self.folders = QTreeWidget()
        self.folders.setRootIsDecorated(False)
        self.folders.setUniformRowHeights(True)
        self.folders.setHeaderLabels([tr("Folder"), tr("Kolekcja"), tr("Z podfolderami"),
                                      tr("Ostatnia synchronizacja")])
        self.folders.setMinimumHeight(150)
        self.folders.setTextElideMode(Qt.TextElideMode.ElideMiddle)      # długie ścieżki skracane w środku
        head = self.folders.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3):
            head.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        set_tip(self.folders, "Foldery synchronizowane")
        self.folders.itemDoubleClicked.connect(lambda *_a: self.edit_folder())
        self.folders.currentItemChanged.connect(lambda *_a: self._update_buttons())
        f.addRow(self.folders)
        row = QHBoxLayout()
        self.b_add = QPushButton(icon("folder_plus"), tr("Dodaj folder…"))
        set_tip(self.b_add, "Dodaj folder synchronizowany")
        self.b_add.clicked.connect(lambda: self.add_folder())
        self.b_edit = QPushButton(icon("settings"), tr("Zmień…"))
        set_tip(self.b_edit, "Zmień folder synchronizowany")
        self.b_edit.clicked.connect(lambda: self.edit_folder())
        self.b_remove = QPushButton(icon("trash"), tr("Usuń z listy…"))
        set_tip(self.b_remove, "Usuń folder z listy")
        self.b_remove.clicked.connect(lambda: self.remove_folder())
        for b in (self.b_add, self.b_edit, self.b_remove):
            row.addWidget(b)
        row.addStretch(1)
        f.addRow(row)
        row2 = QHBoxLayout()
        self.b_sync = QPushButton(icon("sync"), tr("Synchronizuj teraz"))
        set_tip(self.b_sync, "Synchronizuj teraz")
        self.b_sync.clicked.connect(self.sync_now)
        self.b_resync = QPushButton(icon("refresh"), tr("Synchronizuj od nowa"))
        set_tip(self.b_resync, "Synchronizuj od nowa")
        self.b_resync.clicked.connect(self.resync)
        self.b_reveal = QPushButton(icon("open"), tr("Otwórz w Eksploratorze"))
        set_tip(self.b_reveal, "Otwórz w Eksploratorze")
        self.b_reveal.clicked.connect(self.reveal)
        for b in (self.b_sync, self.b_resync, self.b_reveal):
            row2.addWidget(b)
        row2.addStretch(1)
        f.addRow(row2)
        f.addRow(_hint(tr("Nowe pliki z tych folderów trafiają do biblioteki same, a pliki usunięte z dysku znikają z "
                          "niej (w otwartym projekcie zostają jako brakujące). Plik usunięty z biblioteki nie wraca – "
                          "„Synchronizuj od nowa” przywraca takie pliki. Zmiany na tej liście działają od razu.")))
        w = self._watcher()
        if w is not None:
            w.finished.connect(self.refresh_folders)
        self.refresh_folders()

    def _lib(self):
        return getattr(self.dlg.parent(), "lib", None)

    def _watcher(self):
        from studio_hd.ui.folder_watch import watcher_of
        return watcher_of(self._lib())

    def refresh_folders(self, *_a) -> None:
        import time
        lib = self._lib()
        cur = self.current_path()
        self.folders.clear()
        for fo in (lib.synced_folders() if lib is not None else []):
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(fo.last_scan)) if fo.last_scan else "—"
            sub = tr("nie")
            if fo.recursive:
                sub = tr("tak, jako podkolekcje") if fo.nested and fo.collection else tr("tak")
            it = QTreeWidgetItem([fo.path, fo.collection or "—", sub, when])
            it.setData(0, Qt.ItemDataRole.UserRole, fo.path)
            it.setToolTip(0, fo.path)
            self.folders.addTopLevelItem(it)
            if fo.path == cur:
                self.folders.setCurrentItem(it)
        if self.folders.currentItem() is None and self.folders.topLevelItemCount():
            self.folders.setCurrentItem(self.folders.topLevelItem(0))
        self.b_add.setEnabled(lib is not None)
        self._update_buttons()

    def _update_buttons(self) -> None:
        on = self.current_path() is not None
        for b in (self.b_edit, self.b_remove, self.b_sync, self.b_resync, self.b_reveal):
            b.setEnabled(on)

    def current_path(self) -> str | None:
        it = self.folders.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None

    def add_folder(self, path: str | None = None, collection: str | None = None, recursive: bool | None = None,
                   nested: bool = True):
        """Dodaje folder; bez argumentów – okno wyboru folderu i jego ustawień. Pliki dochodzą w tle."""
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog
        from studio_hd.ui.folder_watch import SyncFolderDialog
        lib = self._lib()
        if lib is None:
            return None
        if path is None:
            path = QFileDialog.getExistingDirectory(self, tr("Wybierz folder"))
            if not path:
                return None
        if collection is None or recursive is None:
            dlg = SyncFolderDialog(path, lib.collections(), self, edit=True)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            collection, recursive, nested = dlg.collection(), dlg.recursive.isChecked(), dlg.nested_on()
        fo = lib.add_synced_folder(path, collection, recursive, nested)
        w = self._watcher()
        if w is not None:
            w.sync_now(fo.path)
        self.refresh_folders()
        for i in range(self.folders.topLevelItemCount()):
            if self.folders.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == fo.path:
                self.folders.setCurrentItem(self.folders.topLevelItem(i))
        return Path(fo.path)

    def edit_folder(self, collection: str | None = None, recursive: bool | None = None,
                    nested: bool | None = None) -> bool:
        from studio_hd.ui.folder_watch import SyncFolderDialog
        lib, path = self._lib(), self.current_path()
        fo = lib.synced_folder(path) if lib is not None and path else None
        if fo is None:
            return False
        if collection is None or recursive is None:
            dlg = SyncFolderDialog(fo.path, lib.collections(), self, collection=fo.collection,
                                   recursive=fo.recursive, edit=True, nested=fo.nested)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return False
            collection, recursive, nested = dlg.collection(), dlg.recursive.isChecked(), dlg.nested_on()
        lib.update_synced_folder(fo.path, collection, recursive, nested)
        w = self._watcher()
        if w is not None and (recursive != fo.recursive or nested is not None and nested != fo.nested):
            w.sync_now(fo.path)                      # podkolekcje według podfolderów ustawia skan
        self.refresh_folders()
        return True

    def remove_folder(self, delete_assets: bool | None = None) -> bool:
        """Usuwa folder z listy – pyta, czy jego pliki zostają w bibliotece."""
        lib, path = self._lib(), self.current_path()
        fo = lib.synced_folder(path) if lib is not None and path else None
        if fo is None:
            return False
        if delete_assets is None:
            n = len(lib.folder_assets(fo))
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle(tr("Usuń folder z listy"))
            box.setText(tr("Przestać synchronizować folder") + f" „{fo.name}”?")
            box.setInformativeText(tr("Plików z tego folderu w bibliotece") + f": {n}.")
            keep = box.addButton(tr("Zostaw pliki w bibliotece"), QMessageBox.ButtonRole.AcceptRole)
            drop = box.addButton(tr("Usuń je z biblioteki"), QMessageBox.ButtonRole.DestructiveRole) if n else None
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is keep:
                delete_assets = False
            elif drop is not None and box.clickedButton() is drop:
                delete_assets = True
            else:
                return False
        lib.remove_synced_folder(fo.path, delete_assets)
        self.refresh_folders()
        return True

    def sync_now(self) -> None:
        w, path = self._watcher(), self.current_path()
        if w is not None and path:
            w.sync_now(path)

    def resync(self) -> None:
        w, path = self._watcher(), self.current_path()
        if w is not None and path:
            w.resync(path)

    def reveal(self) -> None:
        from studio_hd.diagnostics import open_folder
        path = self.current_path()
        if path:
            open_folder(path)

    def _path(self) -> str:
        from studio_hd.paths import data_root
        par = self.dlg.parent()
        lib = getattr(par, "lib", None)
        root = getattr(lib, "root", None)
        return str(root) if root else str(data_root() / "library")

    def _open(self) -> None:
        from studio_hd.diagnostics import open_folder
        open_folder(self._path())


# ---------------------------------------------------------------- Szablony folderów (odcinki)
class FolderTemplatesPage(SettingsPage):
    """Szablony folderów odcinka: lista (wbudowany tylko do odczytu) + edytor wzorów i podfolderów z rolami."""
    key = "folders"

    def build(self) -> None:
        from studio_hd.core import folder_templates as F
        self.F = F
        self.templates: list = []
        self._deleted: set[str] = set()
        self._loaded = False
        self._loading = False
        f = self.group(tr("Szablony folderów"))
        f.addRow(_hint(tr("Szablon wybierasz w oknie nowego projektu (sekcja „Folder odcinka”). Studio-HD tworzy folder "
                          "odcinka z podfolderami i zapisuje w nim projekt; eksport filmu, Shortsów, miniatur, napisów "
                          "i głosu od razu proponuje właściwy podfolder.")))
        body = QHBoxLayout()
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setMinimumWidth(190)
        self.list.setMaximumWidth(240)
        set_tip(self.list, "Lista szablonów folderów")
        self.list.currentRowChanged.connect(self._select)
        left.addWidget(self.list, 1)
        lb = QHBoxLayout()
        self.b_new = QToolButton()
        self.b_new.setIcon(icon("plus"))
        set_tip(self.b_new, "Nowy szablon folderów")
        self.b_new.clicked.connect(lambda: self.new_template())
        self.b_dup = QToolButton()
        self.b_dup.setIcon(icon("duplicate"))
        set_tip(self.b_dup, "Duplikuj szablon folderów")
        self.b_dup.clicked.connect(lambda: self.duplicate_template())
        self.b_del = QToolButton()
        self.b_del.setIcon(icon("trash"))
        set_tip(self.b_del, "Usuń szablon folderów")
        self.b_del.clicked.connect(lambda: self.delete_template())
        for b in (self.b_new, self.b_dup, self.b_del):
            lb.addWidget(b)
        lb.addStretch(1)
        left.addLayout(lb)
        body.addLayout(left)

        ed = QVBoxLayout()
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.ro_hint = _hint(tr("Szablon wbudowany – kliknij „Duplikuj”, aby zrobić własną wersję."))
        ed.addWidget(self.ro_hint)
        self.name = QLineEdit()
        set_tip(self.name, "Nazwa szablonu folderów")
        form.addRow(tr("Nazwa"), self.name)
        self.pattern = QLineEdit()
        set_tip(self.pattern, "Wzór nazwy folderu odcinka")
        form.addRow(tr("Folder odcinka"), self.pattern)
        self.digits = QSpinBox()
        self.digits.setRange(1, 6)
        self.digits.setMaximumWidth(90)
        set_tip(self.digits, "Cyfry numeru odcinka")
        form.addRow(tr("Cyfry numeru"), self.digits)
        self.proj = QLineEdit()
        set_tip(self.proj, "Wzór nazwy pliku projektu")
        form.addRow(tr("Plik projektu"), self.proj)
        ed.addLayout(form)
        ed.addWidget(_hint(tr("Zmienne: {nr} – numer odcinka (następny wolny), {tytuł}, {data} (RRRR-MM-DD), w nazwie "
                              "pliku także {folder}. Pusta zmienna znika razem z separatorem przed nią.")))
        self.sub = QTreeWidget()
        self.sub.setRootIsDecorated(False)
        self.sub.setHeaderLabels([tr("Podfolder"), tr("Rola")])
        self.sub.setMinimumHeight(170)
        head = self.sub.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        set_tip(self.sub, "Podfoldery szablonu")
        self.sub.itemChanged.connect(lambda *_a: self._edited())
        ed.addWidget(self.sub)
        sb = QHBoxLayout()
        self.b_sub_add = QToolButton()
        self.b_sub_add.setIcon(icon("folder_plus"))
        set_tip(self.b_sub_add, "Dodaj podfolder")
        self.b_sub_add.clicked.connect(lambda: self.add_subfolder())
        self.b_sub_del = QToolButton()
        self.b_sub_del.setIcon(icon("trash"))
        set_tip(self.b_sub_del, "Usuń podfolder")
        self.b_sub_del.clicked.connect(lambda: self.remove_subfolder())
        self.b_sub_up = QToolButton()
        self.b_sub_up.setIcon(icon("chevron_up"))
        set_tip(self.b_sub_up, "Podfolder wyżej")
        self.b_sub_up.clicked.connect(lambda: self.move_subfolder(-1))
        self.b_sub_down = QToolButton()
        self.b_sub_down.setIcon(icon("chevron_down"))
        set_tip(self.b_sub_down, "Podfolder niżej")
        self.b_sub_down.clicked.connect(lambda: self.move_subfolder(1))
        for b in (self.b_sub_add, self.b_sub_del, self.b_sub_up, self.b_sub_down):
            sb.addWidget(b)
        sb.addStretch(1)
        ed.addLayout(sb)
        ed.addWidget(_hint(tr("Podfolder może być zagnieżdżony („Gotowe/Film”). Rola mówi, co Studio-HD tam zapisuje; "
                              "każda rola raz.")))
        self.preview = QLabel()
        self.preview.setObjectName("Hint")
        self.preview.setWordWrap(True)
        ed.addWidget(self.preview)
        body.addLayout(ed, 1)
        f.addRow(body)
        for w in (self.name, self.pattern, self.proj):
            w.textChanged.connect(lambda *_a: self._edited())
        self.digits.valueChanged.connect(lambda *_a: self._edited())

        f2 = self.group(tr("Nagrania w odcinku"))
        self.import_mode = QComboBox()
        for k, label in (("ask", "Pytaj przy imporcie"), ("link", "Zostaw na miejscu (tylko link)"),
                         ("copy", "Kopiuj do folderu Nagrania"), ("move", "Przenieś do folderu Nagrania")):
            self.import_mode.addItem(tr(label), k)
        set_tip(self.import_mode, "Import nagrań spoza odcinka")
        self.watch(self.import_mode)
        f2.addRow(tr("Plik spoza folderu odcinka"), self.import_mode)

    # ------------------------------------------------------------ lista
    def _fill(self, select: str | None = None) -> None:
        self._loading = True
        self.list.clear()
        for t in self.templates:
            it = QListWidgetItem(icon("folder_open"), t.name + ("  🔒" if t.builtin else ""))
            it.setData(Qt.ItemDataRole.UserRole, t.uid)
            self.list.addItem(it)
        uids = [t.uid for t in self.templates]
        self._loading = False
        self.list.setCurrentRow(uids.index(select) if select in uids else 0)

    def current(self):
        r = self.list.currentRow()
        return self.templates[r] if 0 <= r < len(self.templates) else None

    def new_template(self) -> None:
        F = self.F
        t = F.FolderTemplate.from_dict({"name": tr("Nowy szablon"), "folders": [{"path": tr("Film"), "role": "film"}]})
        self.templates.append(t)
        self._fill(t.uid)
        self.changed.emit()

    def duplicate_template(self) -> None:
        cur = self.current()
        if cur is None:
            return
        t = cur.copy(cur.name + " " + tr("(kopia)"))
        self.templates.append(t)
        self._fill(t.uid)
        self.changed.emit()

    def delete_template(self) -> None:
        cur = self.current()
        if cur is None or cur.builtin:
            return
        self._deleted.add(cur.uid)
        self.templates.remove(cur)
        self._fill()
        self.changed.emit()

    # ------------------------------------------------------------ edytor
    def _select(self, *_a) -> None:
        if self._loading:
            return
        t = self.current()
        self._loading = True
        ro = t is None or t.builtin
        self.ro_hint.setVisible(t is not None and t.builtin)
        for w in (self.name, self.pattern, self.digits, self.proj, self.sub, self.b_sub_add, self.b_sub_del,
                  self.b_sub_up, self.b_sub_down):
            w.setEnabled(not ro)
        self.b_del.setEnabled(not ro)
        self.b_dup.setEnabled(t is not None)
        self.name.setText(t.name if t else "")
        self.pattern.setText(t.folder_pattern if t else "")
        self.digits.setValue(t.nr_digits if t else 3)
        self.proj.setText(t.project_pattern if t else "")
        self.sub.clear()
        for fo in (t.folders if t else []):
            self._add_row(fo.get("path", ""), fo.get("role"), not ro)
        self._loading = False
        self._preview()

    def _add_row(self, path: str, role, editable: bool = True) -> QTreeWidgetItem:
        it = QTreeWidgetItem([path, ""])
        if editable:
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self.sub.addTopLevelItem(it)
        cb = QComboBox()
        cb.addItem(tr("— bez roli"), "")
        for r in self.F.ROLES:
            cb.addItem(self.F.role_label(r), r)
        _combo_set(cb, role or "")
        cb.setEnabled(editable)
        set_tip(cb, "Rola podfolderu")
        cb.currentIndexChanged.connect(lambda *_a, c=cb: self._role_changed(c))
        self.sub.setItemWidget(it, 1, cb)
        return it

    def _role_of(self, it: QTreeWidgetItem) -> str:
        cb = self.sub.itemWidget(it, 1)
        return (cb.currentData() or "") if cb is not None else ""

    def _role_changed(self, cb: QComboBox) -> None:
        role = cb.currentData()
        if role and not self._loading:          # każda rola raz – ta sama w innym wierszu znika
            self._loading = True
            for i in range(self.sub.topLevelItemCount()):
                other = self.sub.itemWidget(self.sub.topLevelItem(i), 1)
                if other is not None and other is not cb and other.currentData() == role:
                    other.setCurrentIndex(0)
            self._loading = False
        self._edited()

    def _rows(self) -> list[dict]:
        out = []
        for i in range(self.sub.topLevelItemCount()):
            it = self.sub.topLevelItem(i)
            out.append({"path": it.text(0).strip(), "role": self._role_of(it) or None})
        return out

    def add_subfolder(self, path: str | None = None, role: str | None = None) -> None:
        it = self._add_row(path or tr("Nowy folder"), role)
        self.sub.setCurrentItem(it)
        if role:
            self._role_changed(self.sub.itemWidget(it, 1))      # rola zabrana innemu wierszowi
        self._edited()
        if path is None:
            self.sub.editItem(it, 0)

    def remove_subfolder(self) -> None:
        it = self.sub.currentItem()
        if it is None:
            return
        self.sub.takeTopLevelItem(self.sub.indexOfTopLevelItem(it))
        self._edited()

    def move_subfolder(self, step: int) -> None:
        it = self.sub.currentItem()
        t = self.current()
        if it is None or t is None or t.builtin:
            return
        rows = self._rows()
        i = self.sub.indexOfTopLevelItem(it)
        j = i + step
        if not 0 <= j < len(rows):
            return
        rows[i], rows[j] = rows[j], rows[i]
        t.folders = [r for r in rows if r["path"]]
        self._select()
        self.sub.setCurrentItem(self.sub.topLevelItem(j))
        self.changed.emit()

    def _edited(self) -> None:
        if self._loading:
            return
        t = self.current()
        if t is None or t.builtin:
            return
        t.name = self.name.text().strip() or tr("Szablon")
        t.folder_pattern = self.pattern.text().strip() or self.F.DEFAULT_FOLDER_PATTERN
        t.nr_digits = self.digits.value()
        t.project_pattern = self.proj.text().strip() or self.F.DEFAULT_PROJECT_PATTERN
        t.folders = [r for r in self._rows() if r["path"]]
        it = self.list.currentItem()
        if it is not None:
            it.setText(t.name)
        self._preview()
        self.changed.emit()

    def _preview(self) -> None:
        t = self.current()
        if t is None:
            self.preview.setText("")
            return
        p = self.F.plan(t, "…", self.F.values_for(13 if t.uses_number() else None, "Boss fight", t))
        self.preview.setText(tr("Przykład:") + "\n" + "\n".join(p.tree_lines()))

    # ------------------------------------------------------------ zapis
    def load(self, s) -> None:
        if not self._loaded:                     # szablony z dysku – „Przywróć domyślne” ich nie rusza
            self._loaded = True
            self.templates = self.F.all_templates()
            self._fill()
        _combo_set(self.import_mode, str(s.value("video/import_to_episode", "ask") or "ask"))

    def save(self, s) -> None:
        s.setValue("video/import_to_episode", self.import_mode.currentData() or "ask")
        for uid in self._deleted:
            self.F.delete_template(uid)
        self._deleted.clear()
        for t in self.templates:
            if not t.builtin:
                self.F.save_template(t)


# ---------------------------------------------------------------- OBS
class ObsPage(SettingsPage):
    """Skrypt do OBS-a (instalacja), foldery odcinków zakładane przez OBS i znaczniki z nagrań."""
    key = "obs"

    def build(self) -> None:
        from studio_hd.core import folder_templates as F, obs_bridge as OB
        self.F, self.OB = F, OB
        f = self.group(tr("Skrypt do OBS-a"))
        f.addRow(_hint(tr("Skrypt dodaje w OBS klawisze: znacznik, highlight (początek / koniec) i rozdział. Naciśnięte "
                          "w trakcie nagrywania trafią na oś czasu razem z nagraniem. Są też „Nagraj nowy odcinek” "
                          "i „Nagraj w wybranym projekcie…” – jako klawisze i przyciski w oknie skryptu.")))
        row = QHBoxLayout()
        self.b_install = QPushButton(icon("save"), tr("Zapisz skrypt"))
        set_tip(self.b_install, "Zapisz skrypt OBS")
        self.b_install.clicked.connect(self.install)
        self.b_copy = QPushButton(icon("copy"), tr("Kopiuj ścieżkę"))
        set_tip(self.b_copy, "Kopiuj ścieżkę skryptu OBS")
        self.b_copy.clicked.connect(self.copy_path)
        self.b_show = QPushButton(icon("folder_open"), tr("Pokaż w folderze"))
        set_tip(self.b_show, "Pokaż skrypt OBS w folderze")
        self.b_show.clicked.connect(self._reveal)
        for b in (self.b_install, self.b_copy, self.b_show):
            row.addWidget(b)
        row.addStretch(1)
        f.addRow(row)
        self.state = _hint("")
        self.state.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f.addRow(self.state)

        f2 = self.group(tr("Odcinki"))
        self.episodes = QCheckBox(tr("OBS zakłada folder odcinka przy starcie nagrywania"))
        set_tip(self.episodes, "OBS zakłada folder odcinka")
        f2.addRow(self.episodes)
        self.template = QComboBox()
        set_tip(self.template, "Szablon odcinków z OBS")
        f2.addRow(tr("Szablon"), self.template)
        brow = QHBoxLayout()
        self.base = QLineEdit()
        set_tip(self.base, "Folder bazowy odcinków z OBS")
        brow.addWidget(self.base, 1)
        self.b_browse = QToolButton()
        self.b_browse.setIcon(icon("folder_open"))
        set_tip(self.b_browse, "Wybierz folder bazowy")
        self.b_browse.clicked.connect(self._browse)
        brow.addWidget(self.b_browse)
        f2.addRow(tr("Folder bazowy"), brow)
        self.preview = _hint("")
        f2.addRow(self.preview)
        f2.addRow(_hint(tr("Nagranie dostaje ten sam numer co odcinek i trafia do podfolderu nagrań. Projekt utworzysz "
                           "jednym kliknięciem: okno startowe, Plik → „Odcinki z OBS…” albo przycisk na pasku stanu. "
                           "Folder nagrań ustawiony w OBS zostaje bez zmian.")))

        f3 = self.group(tr("Znaczniki"))
        self.markers = QCheckBox(tr("Wstawiaj znaczniki z OBS razem z nagraniem"))
        set_tip(self.markers, "Wstawiaj znaczniki z OBS")
        f3.addRow(self.markers)
        self.watch(self.episodes, self.template, self.base, self.markers)
        for sig in (self.episodes.toggled, self.template.currentIndexChanged, self.base.textChanged):
            sig.connect(lambda *_a: self._refresh())

    def options(self):
        """Ustawienia z pól strony (puste pole = wartość z okna nowego projektu)."""
        s = self.dlg.settings
        base = self.base.text().strip() or str(s.value("start/episode_base", "") or "")
        tpl = self.template.currentData() or str(s.value("start/folder_template", "") or "")
        return self.OB.ObsSettings(self.episodes.isChecked(), base, tpl if self.F.get(tpl) else self.F.BUILTIN_UID,
                                   self.markers.isChecked())

    def _refresh(self) -> None:
        on = self.episodes.isChecked()
        for w in (self.template, self.base, self.b_browse):
            w.setEnabled(on)
        o = self.options()
        self.base.setPlaceholderText(str(self.dlg.settings.value("start/episode_base", "") or "")
                                     or tr("np. D:\\YouTube\\Elden Ring"))
        if not on:
            self.preview.setText("")
        elif not o.base:
            self.preview.setText(tr("Wybierz folder bazowy odcinków."))
        elif not Path(o.base).is_dir():
            self.preview.setText(tr("Folder bazowy nie istnieje: {path}").format(path=o.base))
        else:
            t = self.F.get(o.template) or self.F.builtin_template()
            nr = self.F.next_number(o.base, t) if t.uses_number() else None
            p = self.F.plan(t, o.base, self.F.values_for(nr, "", t))
            rec = p.root / p.roles.get("recordings", "") / p.root.name
            self.preview.setText(tr("Następne nagranie:") + f" {rec}")
        inst = self.OB.installed()
        self.b_copy.setEnabled(inst)
        self.b_show.setEnabled(inst)
        if inst:
            self.state.setText(str(self.OB.script_path()) + "\n" + tr(
                "W OBS: Narzędzia → Skrypty → „+” → wklej tę ścieżkę. Potem Ustawienia → Skróty klawiszowe → "
                "„Studio-HD” i wybierz klawisze."))
        else:
            self.state.setText(tr("Skrypt nie jest jeszcze zapisany."))

    def install(self) -> None:
        try:
            self.OB.install_script(self.options())
        except OSError as e:
            QMessageBox.warning(self, tr("Skrypt do OBS-a"), tr("Nie udało się zapisać skryptu") + f":\n{e}")
            return
        self.copy_path()
        self._refresh()

    def copy_path(self) -> None:
        QApplication.clipboard().setText(str(self.OB.script_path()))

    def _reveal(self) -> None:
        from studio_hd.diagnostics import open_folder
        open_folder(self.OB.obs_dir())

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Folder bazowy odcinków"), self.options().base)
        if d:
            self.base.setText(str(Path(d)))

    def load(self, s) -> None:
        self.template.clear()
        self.template.addItem(tr("Jak w oknie nowego projektu"), "")
        for t in self.F.all_templates():
            self.template.addItem(icon("folder_open"), t.name, t.uid)
        _combo_set(self.template, str(s.value(self.OB.KEY_TEMPLATE, "") or ""))
        self.episodes.setChecked(_bool(s.value(self.OB.KEY_EPISODES, True)))
        self.base.setText(str(s.value(self.OB.KEY_BASE, "") or ""))
        self.markers.setChecked(_bool(s.value(self.OB.KEY_MARKERS, True)))
        self._refresh()

    def save(self, s) -> None:
        s.setValue(self.OB.KEY_EPISODES, self.episodes.isChecked())
        s.setValue(self.OB.KEY_TEMPLATE, self.template.currentData() or "")
        s.setValue(self.OB.KEY_BASE, self.base.text().strip())
        s.setValue(self.OB.KEY_MARKERS, self.markers.isChecked())
        self.OB.refresh(self.OB.load_settings(s))


# ---------------------------------------------------------------- Zaawansowane
class AdvancedPage(SettingsPage):
    key = "advanced"

    def build(self) -> None:
        from studio_hd.paths import data_root
        f = self.group(tr("Dane programu"))
        self.data_path = QLineEdit(str(data_root()))
        self.data_path.setReadOnly(True)
        set_tip(self.data_path, "Folder danych programu")
        self.b_data = QPushButton(icon("open"), tr("Otwórz"))
        set_tip(self.b_data, "Otwórz folder danych programu")
        self.b_data.clicked.connect(lambda: self._open(data_root()))
        row = QHBoxLayout()
        row.addWidget(self.data_path, 1)
        row.addWidget(self.b_data)
        f.addRow(tr("Folder danych"), row)
        f2 = self.group(tr("Diagnostyka"))
        self.b_logs = QPushButton(icon("folder_plus"), tr("Otwórz folder z logami"))
        set_tip(self.b_logs, "Otwórz folder z logami")
        self.b_logs.clicked.connect(self._open_logs)
        self.b_copy = QPushButton(icon("duplicate"), tr("Kopiuj informacje o systemie"))
        set_tip(self.b_copy, "Kopiuj informacje o systemie")
        self.b_copy.clicked.connect(self.copy_info)
        row2 = QHBoxLayout()
        row2.addWidget(self.b_logs)
        row2.addWidget(self.b_copy)
        row2.addStretch(1)
        f2.addRow(row2)
        self.copied = _hint("")
        f2.addRow(self.copied)
        f3 = self.group(tr("Przywracanie"))
        self.b_reset = QPushButton(icon("refresh"), tr("Przywróć ustawienia domyślne…"))
        set_tip(self.b_reset, "Przywróć ustawienia domyślne")
        self.b_reset.clicked.connect(lambda: self.dlg.restore_defaults())
        f3.addRow(self.b_reset)
        f3.addRow(_hint(tr("Dotyczy tylko ustawień z tego okna – lista ostatnich projektów, układ okna i biblioteka "
                           "zostają. Zmiany zapisują się po „Zastosuj” albo „OK”.")))

    def _open(self, path) -> None:
        from studio_hd.diagnostics import open_folder
        open_folder(path)

    def _open_logs(self) -> None:
        from studio_hd.diagnostics import logs_dir
        self._open(logs_dir())

    def info_text(self) -> str:
        from studio_hd import __version__
        from studio_hd.diagnostics import encoder_summary, format_info, system_info
        parts = [f"Studio-HD {__version__}", format_info(system_info())]
        try:
            enc = encoder_summary()
            if enc:
                parts.append(enc)
        except Exception:  # noqa: BLE001 - informacja pomocnicza
            pass
        return "\n".join(parts)

    def copy_info(self) -> None:
        QGuiApplication.clipboard().setText(self.info_text())
        self.copied.setText(tr("Skopiowano do schowka."))


# ---------------------------------------------------------------- Social media (animacje CTA)
class AvatarField(QWidget):
    """Okrągły podgląd awatara, „Wybierz awatar…” i „Usuń”. Wybrany obraz jest kopiowany (kwadrat do 512 px)
    do folderu danych programu – nie zginie po przeniesieniu oryginału."""

    changed = Signal()
    SIZE = 52

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ""
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.preview = QLabel()
        self.preview.setFixedSize(self.SIZE, self.SIZE)
        lay.addWidget(self.preview)
        self.b_pick = QPushButton(tr("Wybierz awatar…"))
        set_tip(self.b_pick, "Wybierz awatar")
        self.b_pick.clicked.connect(self.pick)
        lay.addWidget(self.b_pick)
        self.b_clear = QToolButton()
        self.b_clear.setIcon(icon("trash"))
        set_tip(self.b_clear, "Usuń awatar")
        self.b_clear.clicked.connect(lambda: self.set_path("", True))
        lay.addWidget(self.b_clear)
        lay.addStretch(1)
        self.set_path("")

    def set_path(self, path: str, user: bool = False) -> None:
        import os
        self.path = path if path and os.path.isfile(path) else ""
        pm = QPixmap(self.SIZE * 2, self.SIZE * 2)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addEllipse(QRectF(2, 2, pm.width() - 4, pm.height() - 4))
        if self.path:
            src = QPixmap(self.path)
            p.setClipPath(clip)
            p.drawPixmap(pm.rect(), src.scaled(pm.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                               Qt.TransformationMode.SmoothTransformation))
        else:
            p.fillPath(clip, QColor(T.current().bg3))
            p.setPen(QColor(T.current().text_dim))
            f = p.font()
            f.setPixelSize(self.SIZE)
            p.setFont(f)
            p.drawText(pm.rect(), int(Qt.AlignmentFlag.AlignCenter), "?")
        p.end()
        pm.setDevicePixelRatio(2.0)
        self.preview.setPixmap(pm)
        self.b_clear.setEnabled(bool(self.path))
        if user:
            self.changed.emit()

    def pick(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        path, _f = QFileDialog.getOpenFileName(self, tr("Wybierz awatar"), "",
                                               tr("Obrazy") + " (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not path:
            return
        saved = import_avatar(path, self.objectName() or "avatar")
        if saved:
            self.set_path(saved, True)
        else:
            QMessageBox.warning(self, tr("Awatar"), tr("Nie udało się wczytać obrazu."))


def import_avatar(src: str, key: str = "avatar") -> str:
    """Kopia obrazu jako kwadrat (najwyżej 512×512) PNG w folderze danych programu (``avatars``); "" – błąd.

    Każdy wybór to nowy plik: animacje wstawione wcześniej zachowują dawny awatar."""
    import time
    from PySide6.QtGui import QImage
    from studio_hd.paths import sub_dir
    img = QImage(src)
    if img.isNull():
        return ""
    side = min(img.width(), img.height())
    img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
    if side > 512:
        img = img.scaled(512, 512, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    safe = "".join(ch for ch in key if ch.isalnum() or ch in "-_") or "avatar"
    out = sub_dir("avatars") / f"{safe}_{int(time.time() * 1000)}.png"
    return str(out) if img.save(str(out), "PNG") else ""


class SocialPage(SettingsPage):
    """Profil kanału do animacji z zakładki Social (karta kanału, awatar z plusem, komentarz) – osobno dla platform."""

    key = "social"
    FIELDS = ("name", "handle", "count")

    def build(self) -> None:
        from studio_hd.video import cta as C
        from studio_hd.ui.social_place import PlaceEditor
        from studio_hd.video.cta import PLATFORMS
        f = self.group(tr("Miejsce bazowe animacji"))
        f.addRow(_hint(tr("Tu pojawia się każda nowa animacja – wstawiona z zakładki Social i rozłożona co X minut. "
                          "Film 16:9 i pionowy Short 9:16 mają osobne miejsca. Przeciągnij animację na przykładowym "
                          "kadrze, a rozmiar zmień narożnikiem. Wstawione animacje się nie przesuwają – rozłożone co "
                          "X minut przeniesiesz przyciskiem „Zastąp” w oknie „Co X minut…”.")))
        self.place = PlaceEditor(self.dlg.settings)
        self.place.changed.connect(self.changed.emit)
        f.addRow(self.place)
        self._lay.addWidget(_hint(tr("Awatar, nazwa kanału i @handle trafiają do animacji z zakładki Social w Trybie "
                                     "Wideo (karta kanału, awatar z plusem, komentarz). Puste pole platformy bierze "
                                     "wartość z profilu wspólnego. Zmiana dotyczy nowo wstawianych animacji – "
                                     "w już wstawionych kliknij „Pobierz profil z Ustawień” we Właściwościach.")))
        # ---- wersje językowe tekstów animacji
        f = self.group(tr("Teksty animacji – wersje językowe"))
        self.lang = QComboBox()
        for key, name in C.LANGS.items():
            self.lang.addItem(name, key)
        set_tip(self.lang, "Język nowych animacji")
        self.watch(self.lang)
        f.addRow(tr("Język nowych animacji"), self.lang)
        self.edit_lang = QComboBox()
        for key, name in C.LANGS.items():
            self.edit_lang.addItem(name, key)
        set_tip(self.edit_lang, "Edytowana wersja językowa")
        self.edit_lang.currentIndexChanged.connect(self._show_lang)
        f.addRow(tr("Edytuj teksty"), self.edit_lang)
        self._texts: dict[str, dict[str, str]] = {lang: {} for lang in C.LANGS}
        self._shown = ""
        self.texts: dict[str, QLineEdit] = {}
        for k, label in C.TEXT_KEYS.items():
            e = QLineEdit()
            set_tip(e, "Tekst wersji językowej")
            e.textChanged.connect(lambda _t: None if self._filling else self.changed.emit())
            f.addRow(tr(label), e)
            self.texts[k] = e
        self._filling = False
        f.addRow("", _hint(tr("Puste pole = tekst wbudowany (widoczny w polu). Każda animacja ma własny język – "
                              "zmienisz go we Właściwościach → Social, także dla wszystkich animacji naraz.")))
        self.presets_info = QLabel()
        self.presets_info.setWordWrap(True)
        self.presets_info.setObjectName("Dim")
        self.b_presets = QPushButton(tr("Usuń zapisane domyślne animacji"))
        set_tip(self.b_presets, "Usuń wszystkie zapisane domyślne animacji")
        self.b_presets.clicked.connect(self._clear_presets)
        f.addRow(tr("Zapisane domyślne"), self.presets_info)
        f.addRow("", self.b_presets)
        self._clear = False
        self._n_presets = 0
        self.rows: dict[str, dict] = {}
        for plat, title in (("default", tr("Wspólny profil")), *((k, v.label) for k, v in PLATFORMS.items())):
            f = self.group(title)
            av = AvatarField()
            av.setObjectName(plat)
            av.changed.connect(self.changed.emit)
            f.addRow(tr("Awatar"), av)
            row: dict = {"avatar": av}
            for k, label, ph in (("name", "Nazwa kanału", "np. Studio HD Gaming"),
                                 ("handle", "@handle", "np. @studiohd"),
                                 ("count", "Subskrybenci / obserwujący", "np. 12,3 tys.")):
                e = QLineEdit()
                e.setPlaceholderText(tr("jak w profilu wspólnym") if plat != "default" else tr(ph))
                set_tip(e, label)
                f.addRow(tr(label), e)
                self.watch(e)
                row[k] = e
            self.rows[plat] = row

    def load(self, s) -> None:
        from studio_hd.video import cta as C
        self.place.load(s)
        for plat, row in self.rows.items():
            for k in self.FIELDS:
                row[k].setText(str(s.value(f"social/{plat}/{k}", "") or ""))
            row["avatar"].set_path(str(s.value(f"social/{plat}/avatar", "") or ""))
        lang = str(s.value("social/lang", "") or "")
        self.lang.setCurrentIndex(max(0, self.lang.findData(lang if lang in C.LANGS else C.default_lang())))
        self._texts = {lg: {k: str(s.value(f"social/texts/{lg}/{k}", "") or "").strip() for k in C.TEXT_KEYS}
                       for lg in C.LANGS}
        self._shown = ""
        if self.edit_lang.currentData() != self.lang.currentData():
            self.edit_lang.setCurrentIndex(self.lang.currentIndex())
        else:
            self._show_lang()
        self._clear = isinstance(s, _DefaultsView)          # „Przywróć domyślne” usuwa też zapisane domyślne
        if not self._clear:
            self._n_presets = C.preset_count(s)
        self._presets_label()

    def save(self, s) -> None:
        from studio_hd.video import cta as C
        self.place.save(s)
        for plat, row in self.rows.items():
            for k in self.FIELDS:
                s.setValue(f"social/{plat}/{k}", row[k].text().strip())
            s.setValue(f"social/{plat}/avatar", row["avatar"].path)
        s.setValue("social/lang", str(self.lang.currentData() or ""))
        self._keep_shown()
        for lg, vals in self._texts.items():
            for k in C.TEXT_KEYS:
                v = vals.get(k, "").strip()
                if v:
                    s.setValue(f"social/texts/{lg}/{k}", v)
                else:
                    s.remove(f"social/texts/{lg}/{k}")
        if self._clear:
            C.clear_all_presets(s)
            self._clear, self._n_presets = False, 0
            self._presets_label()

    def focus_on(self, focus) -> None:
        """``focus`` = (płótno, szablon) – miejsce bazowe tej animacji (grupa jest na górze strony)."""
        self.place.select(*focus)

    # ------------------------------------------------------------ wersje językowe
    def _keep_shown(self) -> None:
        if self._shown:
            self._texts[self._shown] = {k: e.text().strip() for k, e in self.texts.items()}

    def _show_lang(self, _i: int = 0) -> None:
        """Pola tekstów pokazują wybraną wersję językową (zmiany poprzedniej zostają w pamięci do „Zastosuj”)."""
        from studio_hd.video import cta as C
        self._keep_shown()
        lang = str(self.edit_lang.currentData() or C.default_lang())
        base = C.builtin_texts(lang)
        self._filling = True
        try:
            for k, e in self.texts.items():
                e.setPlaceholderText(base.get(k, ""))
                e.setText(self._texts.get(lang, {}).get(k, ""))
        finally:
            self._filling = False
        self._shown = lang

    def _clear_presets(self) -> None:
        self._clear = True
        self._presets_label()
        self.changed.emit()

    def _presets_label(self) -> None:
        if self._clear and self._n_presets:
            txt = tr("{n} – zostaną usunięte po „Zastosuj”.").format(n=self._n_presets)
        elif self._n_presets:
            txt = tr("{n} animacji (Właściwości → Social → Zapisz jako domyślne).").format(n=self._n_presets)
        else:
            txt = tr("brak")
        self.presets_info.setText(txt)
        self.b_presets.setEnabled(bool(self._n_presets) and not self._clear)


# ---------------------------------------------------------------- Mowa i napisy (etap 29)
def _stars(n: int) -> str:
    n = max(0, min(5, int(n)))
    return "★" * n + "☆" * (5 - n)


class SpeechPage(SettingsPage):
    """Modele rozpoznawania mowy (Whisper offline) – pobieranie / anulowanie / usuwanie od razu (bez „Zastosuj”),
    Pakiet przyspieszenia NVIDIA, folder modeli; opcje rozpoznawania – jak inne ustawienia (``stt/…``)."""
    key = "speech"
    COLS = ("Model", "Rozmiar", "Jakość PL", "Szybkość", "Tłumaczy na EN", "Stan", "")

    def build(self) -> None:
        from studio_hd.ui.video import stt_jobs as J
        from studio_hd.video import stt as S
        from studio_hd.video import stt_models as SM
        self.J, self.SM = J, SM
        self.ask = lambda title, text: QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes
        self.pick_dir = self._pick_dir_dialog
        lang = "en" if str(self.dlg.settings.value("language", "pl")) == "en" else "pl"
        self.lang = lang
        fm = self.group(tr("Modele rozpoznawania mowy"))
        fm.addRow(_hint(tr("Rozpoznawanie działa na tym komputerze, bez internetu i bez opłat (Whisper). Pobierz "
                           "przynajmniej jeden model – większy to lepsza jakość polskiego, ale wolniejsze "
                           "rozpoznawanie.")))
        self.table = QTreeWidget()
        self.table.setObjectName("SttModels")
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels([tr(c) if c else "" for c in self.COLS])
        self.table.setMinimumHeight(220)
        h = self.table.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, len(self.COLS)):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.rows: dict[str, tuple[QTreeWidgetItem, dict[str, QPushButton]]] = {}
        for m in SM.models():
            it = QTreeWidgetItem([m["name"], J.human_size(m["size_bytes"]), _stars(m["quality"]),
                                  _stars(m["speed"]), tr("tak") if m["translate"] else tr("nie"), ""])
            it.setToolTip(0, SM.text(m["desc"], lang))
            it.setData(0, Qt.ItemDataRole.UserRole, m["id"])
            self.table.addTopLevelItem(it)
            self.table.setItemWidget(it, 6, self._buttons(m["id"]))
            self.rows[m["id"]] = (it, self._last_buttons)
        fm.addRow(self.table)
        self.usage = QLabel()
        self.usage.setObjectName("Hint")
        fm.addRow(self.usage)
        drow = QHBoxLayout()
        self.dir_label = QLineEdit()
        self.dir_label.setReadOnly(True)
        set_tip(self.dir_label, "Folder modeli")
        drow.addWidget(self.dir_label, 1)
        self.b_open_dir = QPushButton(icon("folder_open"), "")
        set_tip(self.b_open_dir, "Otwórz folder modeli")
        self.b_open_dir.clicked.connect(self.open_dir)
        drow.addWidget(self.b_open_dir)
        self.b_move_dir = QPushButton(tr("Zmień…"))
        set_tip(self.b_move_dir, "Zmień folder modeli")
        self.b_move_dir.clicked.connect(lambda: self.move_dir())
        drow.addWidget(self.b_move_dir)
        fm.addRow(tr("Folder modeli"), drow)
        # karta graficzna
        fg = self.group(tr("Karta graficzna"))
        self.device = QComboBox()
        for k, label in J.DEVICES.items():
            self.device.addItem(tr(label), k)
        set_tip(self.device, "Urządzenie rozpoznawania")
        fg.addRow(tr("Urządzenie"), self.device)
        self.gpu_info = QLabel()
        self.gpu_info.setWordWrap(True)
        fg.addRow(self.gpu_info)
        prow = QHBoxLayout()
        self.pack_state = QLabel()
        prow.addWidget(self.pack_state, 1)
        self.pack_buttons = self._buttons("cuda")
        prow.addWidget(self.pack_buttons)
        fg.addRow(tr("Pakiet NVIDIA"), prow)
        pk = SM.pack("cuda") or {}
        fg.addRow(_hint(SM.text(pk.get("desc", ""), lang) + " " + tr("Na dysku: {size}.").format(
            size=J.human_size(pk.get("installed_bytes", 0)))))
        # rozpoznawanie
        fr = self.group(tr("Rozpoznawanie"))
        self.model = QComboBox()
        self.model.addItem(tr("Automatycznie (turbo z kartą NVIDIA, small bez)"), "")
        for m in SM.models():
            self.model.addItem(m["name"], m["id"])
        set_tip(self.model, "Model domyślny")
        fr.addRow(tr("Model domyślny"), self.model)
        self.language = QComboBox()
        for code, label in S.LANGUAGES:
            self.language.addItem(tr(label), code)
        set_tip(self.language, "Język nagrania")
        fr.addRow(tr("Język nagrania"), self.language)
        self.glossary = QLineEdit()
        self.glossary.setPlaceholderText(tr("np. Baldur's Gate 3, Astarion, Elden Ring"))
        set_tip(self.glossary, "Słownik")
        fr.addRow(tr("Słownik"), self.glossary)
        self.words = QCheckBox(tr("Dziel napisy po słowach (dokładniejsze cięcia)"))
        set_tip(self.words, "Dziel napisy po słowach")
        fr.addRow(self.words)
        self.after_rec = QCheckBox(tr("Twórz napisy po nagraniu komentarza"))
        set_tip(self.after_rec, "Voice to text")
        fr.addRow(self.after_rec)
        self.auto_voice = QCheckBox(tr("Rozpoznawaj ścieżkę mikrofonu w nagraniach z OBS"))
        set_tip(self.auto_voice, "Rozpoznawaj ścieżkę mikrofonu")
        fr.addRow(self.auto_voice)
        fr.addRow(_hint(tr("Słownik: nazwy gier, postaci i nicki po przecinku – model zapisze je poprawnie. Napisy "
                           "trafiają na ścieżkę „Napisy – Głos” nad obrazem (styl „Narracja”).")))
        fr.addRow(_hint(tr("Ścieżka mikrofonu: nagranie z kilkoma ścieżkami dźwięku, w którym ścieżka nazywa się np. "
                           "„Mikrofon”, „Mikro”, „Mic” albo „Głos”, trafia na ścieżkę z głosem (ikona mikrofonu). "
                           "Ręcznie: ikona mikrofonu w nagłówku ścieżki albo prawy klik → „Ścieżka z głosem”.")))
        # tłumaczenie przez czat z AI (etap 30)
        from studio_hd.video import translate as TL
        self.TL = TL
        ft = self.group(tr("Tłumaczenie przez czat z AI"))
        self.chat = QComboBox()
        for k, (name, _url) in TL.CHATS.items():
            self.chat.addItem(name, k)
        set_tip(self.chat, "Czat do tłumaczenia")
        ft.addRow(tr("Czat do tłumaczenia"), self.chat)
        self.prompt = QPlainTextEdit()
        self.prompt.setMinimumHeight(120)
        set_tip(self.prompt, "Polecenie tłumaczenia")
        ft.addRow(tr("Polecenie"), self.prompt)
        self.prompt_reset = QPushButton(icon("refresh"), tr("Przywróć domyślne polecenie"))
        set_tip(self.prompt_reset, "Przywróć domyślne polecenie")
        self.prompt_reset.clicked.connect(lambda: self.prompt.setPlainText(tr(TL.PROMPT)))
        ft.addRow("", self.prompt_reset)
        ft.addRow(_hint(tr("{lang} – język docelowy, {glossary} – słownik z pola wyżej (nazwy, których czat ma nie "
                           "tłumaczyć). Za poleceniem program dokleja napisy w blokach „## 1”, „## 2”…")))
        self.prompt.textChanged.connect(lambda: self.changed.emit())
        self.watch(self.device, self.model, self.language, self.glossary, self.words, self.after_rec, self.chat)
        dl = J.downloads()
        dl.progress.connect(self._dl_progress)
        dl.finished.connect(self._dl_finished)
        self.refresh()

    def _buttons(self, iid: str) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(4)
        b = {"get": QPushButton(icon("export"), tr("Pobierz")), "cancel": QPushButton(tr("Anuluj")),
             "remove": QPushButton(icon("trash"), "")}
        set_tip(b["get"], "Pobierz model")
        set_tip(b["cancel"], "Anuluj pobieranie")
        set_tip(b["remove"], "Usuń model")
        b["get"].clicked.connect(lambda: self.download(iid))
        b["cancel"].clicked.connect(lambda: self.J.downloads().cancel(iid))
        b["remove"].clicked.connect(lambda: self.remove(iid))
        for x in b.values():
            lay.addWidget(x)
        self._last_buttons = b
        if iid == "cuda":
            self._pack_btns = b
        return w

    # ------------------------------------------------------------ stan
    def _state(self, iid: str) -> tuple[str, bool, bool]:
        """(opis stanu, zainstalowany, pobierany)."""
        J, SM = self.J, self.SM
        dl = J.downloads()
        if dl.active(iid):
            d, n = dl.state.get(iid, (0, 1))
            return tr("Pobieranie {p} %").format(p=int(100 * d / max(1, n))), False, True
        if SM.is_installed(iid):
            return tr("Zainstalowany"), True, False
        part = SM.partial_bytes(iid)
        if part:
            return tr("Przerwane ({size}) – pobierz, aby wznowić").format(size=J.human_size(part)), False, False
        return tr("Nie pobrany"), False, False

    def _set_buttons(self, b: dict, inst: bool, busy: bool) -> None:
        b["get"].setVisible(not inst and not busy)
        b["cancel"].setVisible(busy)
        b["remove"].setVisible(inst)

    def refresh(self, *_a) -> None:
        J, SM = self.J, self.SM
        for iid, (it, b) in self.rows.items():
            text, inst, busy = self._state(iid)
            it.setText(5, text)
            self._set_buttons(b, inst, busy)
        text, inst, busy = self._state("cuda")
        gpu = SM.detect_gpu()
        self.pack_state.setText(text)
        self._set_buttons(self._pack_btns, inst, busy)
        self.pack_buttons.setEnabled(bool(gpu["count"]) or inst)
        if gpu["count"]:
            acc = tr("zainstalowany") if inst else (tr("biblioteki CUDA z systemu") if SM.system_cuda()
                                                    else tr("niezainstalowany"))
            self.gpu_info.setText(tr("Wykryto: {gpu}. Pakiet przyspieszenia: {state}.").format(gpu=gpu["name"],
                                                                                              state=acc))
        else:
            self.gpu_info.setText(tr("Nie wykryto karty NVIDIA – rozpoznawanie na procesorze (działa wszędzie, "
                                     "wolniej)."))
        self.usage.setText(tr("Zajęte miejsce: {size}").format(size=J.human_size(SM.usage())))
        self.dir_label.setText(str(SM.root()))

    def _dl_progress(self, iid: str, d: int, n: int) -> None:
        text = tr("Pobieranie {p} %").format(p=int(100 * d / max(1, n)))
        if iid == "cuda":
            self.pack_state.setText(text)
        elif iid in self.rows:
            self.rows[iid][0].setText(5, text)

    def _dl_finished(self, iid: str, err: str) -> None:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self, self.refresh)           # stan pobierania zdjęty po tym sygnale
        if err and err != "cancelled" and self.isVisible():
            QMessageBox.warning(self, tr("Pobieranie modelu"), tr(err))
        if not err:
            self.J.configure(self.dlg.settings)

    # ------------------------------------------------------------ działania (od razu)
    def download(self, iid: str) -> bool:
        try:
            self.SM.check_space(iid)
        except self.SM.NoSpaceError as e:
            QMessageBox.warning(self, tr("Pobieranie modelu"), str(e))
            return False
        ok = self.J.downloads().start(iid)
        self.refresh()
        return ok

    def remove(self, iid: str) -> bool:
        it = self.SM.item(iid)
        name = self.SM.text(it["name"], self.lang) if isinstance(it["name"], dict) else it["name"]
        if not self.ask(tr("Usuń model"), tr("Usunąć „{name}” z dysku ({size})? Można go pobrać ponownie.").format(
                name=name, size=self.J.human_size(self.SM.dir_size(self.SM.item_dir(iid))))):
            return False
        self.SM.remove(iid)
        self.refresh()
        return True

    def open_dir(self) -> None:
        from studio_hd.diagnostics import open_folder
        d = self.SM.root()
        d.mkdir(parents=True, exist_ok=True)
        open_folder(d)

    def _pick_dir_dialog(self) -> str:
        from PySide6.QtWidgets import QFileDialog
        return QFileDialog.getExistingDirectory(self, tr("Folder modeli"), str(self.SM.root()))

    def move_dir(self, target: str | None = None) -> bool:
        """Nowy folder modeli – pliki przenoszone od razu, ustawienie ``stt/models_dir`` zapisane."""
        if self.J.downloads().active():
            QMessageBox.information(self, tr("Folder modeli"), tr("Poczekaj na koniec pobierania."))
            return False
        target = target if target is not None else self.pick_dir()
        if not target:
            return False
        from pathlib import Path
        old, new = self.SM.root(), Path(target)
        try:
            self.SM.move_root(old, new)
        except OSError as e:
            QMessageBox.warning(self, tr("Folder modeli"), str(e))
            return False
        default = self.SM.paths.models_dir()
        self.dlg.settings.setValue("stt/models_dir", "" if new.resolve() == default.resolve() else str(new))
        self.J.configure(self.dlg.settings)
        self.refresh()
        return True

    # ------------------------------------------------------------ ustawienia
    def load(self, s) -> None:
        J = self.J
        _combo_set(self.device, J.stt_opt(s, "stt/device"))
        _combo_set(self.model, J.stt_opt(s, "stt/model"))
        _combo_set(self.language, J.stt_opt(s, "stt/language"))
        self.glossary.setText(J.stt_opt(s, "stt/glossary"))
        self.words.setChecked(J.stt_opt(s, "stt/words"))
        self.auto_voice.setChecked(J.stt_opt(s, "stt/auto_voice"))
        from studio_hd.ui.video.voice_panel import rec_opt
        self.after_rec.setChecked(rec_opt(s, "video/rec_stt"))
        _combo_set(self.chat, J.stt_opt(s, "translate/chat"))
        self.prompt.setPlainText(J.stt_opt(s, "translate/prompt") or tr(self.TL.PROMPT))

    def save(self, s) -> None:
        s.setValue("stt/device", self.device.currentData() or "auto")
        s.setValue("stt/model", self.model.currentData() or "")
        s.setValue("stt/language", self.language.currentData() or "")
        s.setValue("stt/glossary", self.glossary.text().strip())
        s.setValue("stt/words", self.words.isChecked())
        s.setValue("stt/auto_voice", self.auto_voice.isChecked())
        s.setValue("video/rec_stt", self.after_rec.isChecked())
        s.setValue("translate/chat", self.chat.currentData() or self.TL.DEFAULT_CHAT)
        p = self.prompt.toPlainText().strip()
        s.setValue("translate/prompt", "" if p in (tr(self.TL.PROMPT).strip(), self.TL.PROMPT.strip()) else p)
        self.J.configure(s)


# ---------------------------------------------------------------- rejestr stron
PAGES: list[tuple[str, str, str, type]] = [
    ("general", "Ogólne", "settings", GeneralPage),
    ("folders", "Szablony folderów", "folder_open", FolderTemplatesPage),
    ("obs", "OBS", "record", ObsPage),              # po szablonach – zapis bierze już zapisane szablony
    ("appearance", "Wygląd", "palette", AppearancePage),
    ("graphics", "Grafika", "image", GraphicsPage),
    ("video", "Tryb Wideo", "film", VideoPage),
    ("speech", "Mowa i napisy", "mic", SpeechPage),
    ("preview", "Podgląd i sprzęt", "monitor", PreviewPage),
    ("library", "Biblioteka", "layers", LibraryPage),
    ("social", "Social media", "heart", SocialPage),
    ("advanced", "Zaawansowane", "tools", AdvancedPage),
]


class SettingsDialog(QDialog):
    """Ustawienia aplikacji. Zastosuj / OK zapisują strony i wołają ``parent.apply_settings_now()``."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Ustawienia"))
        self.settings = settings
        self._orig_look = (T.current().key, T.current_accent(), T.current_font())
        self._lang = str(settings.value("language", "pl"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)
        body = QHBoxLayout()
        body.setSpacing(10)
        self.nav = QListWidget()
        self.nav.setObjectName("SettingsNav")
        self.nav.setIconSize(QSize(20, 20))
        self.nav.setFixedWidth(200)
        self.stack = QStackedWidget()
        self.pages: dict[str, SettingsPage] = {}
        for key, label, ic, cls in PAGES:
            page = cls(self)
            page.changed.connect(self._dirty)
            self.pages[key] = page
            sc = QScrollArea()
            sc.setObjectName("SettingsPage")
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setWidget(page)
            self.stack.addWidget(sc)
            it = QListWidgetItem(icon(ic), tr(label))
            it.setData(Qt.ItemDataRole.UserRole, key)
            it.setSizeHint(QSize(180, 34))
            self.nav.addItem(it)
        self.nav.currentRowChanged.connect(self._page_changed)
        body.addWidget(self.nav)
        body.addWidget(self.stack, 1)
        lay.addLayout(body, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
                                        | QDialogButtonBox.StandardButton.Apply)
        self.b_apply = self.buttons.button(QDialogButtonBox.StandardButton.Apply)
        self.b_apply.setText(tr("Zastosuj"))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("OK"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.b_apply.clicked.connect(self.apply_now)
        lay.addWidget(self.buttons)
        self.load(settings)
        keys = [k for k, *_ in PAGES]
        last = str(settings.value("settings/page", "general") or "general")
        self.nav.setCurrentRow(keys.index(last) if last in keys else 0)
        size = settings.value("settings/size")
        try:
            w, h = (int(v) for v in str(size).split("x")) if size else (880, 600)
        except ValueError:
            w, h = 880, 600
        self.resize(max(640, w), max(440, h))

    # ------------------------------------------------------------ strony
    def page(self, key: str) -> SettingsPage:
        return self.pages[key]

    def workspace(self):
        par = self.parent()
        return getattr(par, "video", None) if par is not None else None

    def _page_changed(self, row: int) -> None:
        self.stack.setCurrentIndex(row)
        it = self.nav.item(row)
        if it is not None:
            self.settings.setValue("settings/page", it.data(Qt.ItemDataRole.UserRole))

    def show_page(self, key: str, focus=None) -> None:
        """Strona ``key``; ``focus`` – konkretne ustawienie na niej (``SettingsPage.focus_on``)."""
        self.nav.setCurrentRow([k for k, *_ in PAGES].index(key))
        if focus is not None:
            self.pages[key].focus_on(focus)

    def load(self, s) -> None:
        for page in self.pages.values():
            page.load(s)
        self.b_apply.setEnabled(False)

    def _dirty(self) -> None:
        self.b_apply.setEnabled(True)

    @property
    def dirty(self) -> bool:
        return self.b_apply.isEnabled()

    # ------------------------------------------------------------ zapis
    def apply(self) -> None:
        """Zapis wszystkich stron do QSettings (bez stosowania – to robi ``apply_now``)."""
        for page in self.pages.values():
            page.save(self.settings)

    def apply_now(self) -> None:
        """„Zastosuj”: zapis + to samo, co po OK (motyw, płótno, Tryb Wideo)."""
        self.apply()
        par = self.parent()
        if par is not None and hasattr(par, "apply_settings_now"):
            par.apply_settings_now()
        else:
            T.apply_from_settings(QApplication.instance(), self.settings)
        self._orig_look = (T.current().key, T.current_accent(), T.current_font())
        self.b_apply.setEnabled(False)
        lang = str(self.settings.value("language", "pl"))
        if lang != self._lang:
            self._lang = lang
            QMessageBox.information(self, tr("Język"),
                                    tr("Zmiana języka zostanie zastosowana po ponownym uruchomieniu."))

    def restore_defaults(self, ask: bool = True) -> None:
        if ask and QMessageBox.question(
                self, tr("Przywróć ustawienia domyślne"),
                tr("Przywrócić domyślne wartości wszystkich ustawień z tego okna? Zmiany zapiszą się po "
                   "„Zastosuj” albo „OK”.")) != QMessageBox.StandardButton.Yes:
            return
        d = _DefaultsView()
        for page in self.pages.values():
            page.load(d)
        self.pages["appearance"]._live()
        self._dirty()

    # ------------------------------------------------------------ zamykanie
    def accept(self) -> None:
        if self.dirty:
            self.apply_now()
        super().accept()

    def reject(self) -> None:
        look = (T.current().key, T.current_accent(), T.current_font())
        if look != self._orig_look:                 # podgląd na żywo – wracamy do wyglądu sprzed otwarcia
            k, a, f = self._orig_look
            T.apply_theme(QApplication.instance(), a, k, f)
        super().reject()

    def done(self, r):
        self.settings.setValue("settings/size", f"{self.width()}x{self.height()}")
        self.pages["preview"].stop()
        super().done(r)
