"""Motywy aplikacji (Fusion + paleta + QSS): Ciemny, Grafitowy, Jasny, Wysoki kontrast (etap 17).

Bieżący motyw: ``current()``. Zmianę ogłasza ``notifier.changed`` – widżety rysowane ręcznie (oś czasu, płótno,
podgląd, kafelki biblioteki) odświeżają się w slocie. Stałe ``BG``, ``TEXT``… to motyw „dark” – tylko dla
zgodności; nowy kod czyta ``current().bg`` itd.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

BG = "#1b1b21"
BG2 = "#23232b"
BG3 = "#2c2c36"
BORDER = "#34343f"
TEXT = "#e7e7ee"
TEXT_DIM = "#9a9aab"
DEFAULT_ACCENT = "#7c5cff"
DEFAULT_THEME = "dark"
DEFAULT_FONT_PX = 13
FONT_SIZES = (12, 13, 14)

ACCENTS = {"Fiolet": "#7c5cff", "Niebieski": "#3d8bff", "Róż": "#ff3d8b", "Zieleń": "#19c37d",
           "Pomarańcz": "#ff8a3d"}


@dataclass(frozen=True)
class Theme:
    """Kolory interfejsu. Kolory treści (klipy na osi, znaczniki, domyślne kolory napisów) nie należą do motywu."""
    key: str
    name: str                 # etykieta (przez tr)
    bg: str
    bg2: str
    bg3: str
    border: str
    text: str
    text_dim: str
    disabled: str = "#666"            # tekst wyłączonych przycisków
    menu_disabled: str = "#5d5d6b"    # wyłączone pozycje menu, ikony wyłączone
    scroll: str = "#3e3e4a"           # uchwyt paska przewijania
    handle: str = "white"             # uchwyt suwaka
    canvas_bg: str = "#17171c"        # tło wokół planszy Grafiki
    title_bar: str = "#141419"        # własny pasek tytułu okna (ciemniejszy niż menu) i pasek dialogów Windows 11
    canvas_ruler: str = "#1f1f25"     # linijki płótna
    canvas_ruler_text: str = "#5a5a66"
    checker: tuple = ("#3a3a40", "#2c2c31")    # szachownica przezroczystej planszy
    timeline_bg: str = BG
    lane: str = BG2                   # pas ścieżki (nieparzysty)
    lane_alt: str = "#1f1f26"         # pas ścieżki (parzysty)
    ruler_bg: str = BG2               # linijka osi czasu
    track_header: str = BG3
    track_header_audio: str = BG2
    grid: str = BORDER                # linie podziału ścieżek
    preview_bg: str = "#101014"       # tło podglądu wideo (pasy wokół kadru)
    tile: str = "#2c2c36"             # tło kafelków biblioteki
    tile2: str = "#25252e"
    tile_text: str = "#ffffff"
    icon: str = "#e7e7ee"
    icon_active: str = "#ffffff"
    icon_dim: str = TEXT_DIM
    dark: bool = True
    extra: str = ""                   # dodatkowe reguły QSS (dopisywane na końcu arkusza)


def _build_themes() -> dict[str, Theme]:
    return {
        "dark": Theme("dark", "Ciemny", BG, BG2, BG3, BORDER, TEXT, TEXT_DIM),
        "graphite": Theme(
            "graphite", "Grafitowy", "#262626", "#2e2e2e", "#3a3a3a", "#474747", "#e8e8e8", "#a3a3a3",
            disabled="#707070", menu_disabled="#6a6a6a", scroll="#555555", canvas_bg="#1e1e1e",
            title_bar="#1d1d1d",
            canvas_ruler="#2a2a2a", canvas_ruler_text="#6e6e6e", checker=("#444444", "#363636"),
            timeline_bg="#262626", lane="#2e2e2e", lane_alt="#2a2a2a", ruler_bg="#2e2e2e", track_header="#3a3a3a",
            track_header_audio="#2e2e2e", grid="#474747", preview_bg="#141414", tile="#3a3a3a", tile2="#333333",
            icon="#e8e8e8", icon_dim="#a3a3a3"),
        "light": Theme(
            "light", "Jasny", "#f1f1f5", "#fbfbfd", "#e3e3ea", "#c9c9d4", "#1d1d26", "#5c5c6e",
            disabled="#a3a3ae", menu_disabled="#a8a8b4", scroll="#bdbdc9", handle="#ffffff", canvas_bg="#d9d9e0",
            title_bar="#e4e4eb",
            canvas_ruler="#e9e9ef", canvas_ruler_text="#7a7a88", checker=("#ffffff", "#e3e3e8"),
            timeline_bg="#f1f1f5", lane="#fbfbfd", lane_alt="#f4f4f8", ruler_bg="#fbfbfd", track_header="#e3e3ea",
            track_header_audio="#ececf1", grid="#d4d4dd", preview_bg="#1c1c22", tile="#e3e3ea", tile2="#ececf1",
            tile_text="#1d1d26", icon="#2b2b36", icon_active="#000000", icon_dim="#5c5c6e", dark=False,
            extra="QSlider::handle:horizontal { border: 1px solid #a8a8b4; }\n"),
        "contrast": Theme(
            "contrast", "Wysoki kontrast", "#000000", "#0b0b0b", "#1c1c1c", "#bdbdbd", "#ffffff", "#f0f0f0",
            disabled="#8c8c8c", menu_disabled="#8c8c8c", scroll="#a0a0a0", canvas_bg="#000000",
            title_bar="#000000",
            canvas_ruler="#0b0b0b", canvas_ruler_text="#d0d0d0", checker=("#4a4a4a", "#2a2a2a"),
            timeline_bg="#000000", lane="#0b0b0b", lane_alt="#141414", ruler_bg="#0b0b0b",
            track_header="#1c1c1c", track_header_audio="#121212", grid="#7a7a7a", preview_bg="#000000",
            tile="#1c1c1c", tile2="#141414", icon="#ffffff", icon_active="#ffff00", icon_dim="#e0e0e0",
            extra="QToolButton:hover, QPushButton:hover { border: 1px solid #ffff00; }\n"
                  "QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus "
                  "{ border: 2px solid #ffff00; }\n"),
    }


THEMES: dict[str, Theme] = _build_themes()
THEME_KEYS = tuple(THEMES)


class _Notifier(QObject):
    changed = Signal()


notifier = _Notifier()
_state = {"theme": THEMES[DEFAULT_THEME], "accent": DEFAULT_ACCENT, "font": DEFAULT_FONT_PX}


def current() -> Theme:
    return _state["theme"]


def current_accent() -> str:
    return _state["accent"]


def current_font() -> int:
    return _state["font"]


def get(key: str | None) -> Theme:
    return THEMES.get(str(key or ""), THEMES[DEFAULT_THEME])


# ---------------------------------------------------------------- odczyt ustawień (QSettings)
def theme_key(settings) -> str:
    k = str(settings.value("theme", DEFAULT_THEME) or DEFAULT_THEME)
    return k if k in THEMES else DEFAULT_THEME


def accent_of(settings) -> str:
    a = str(settings.value("accent", DEFAULT_ACCENT) or DEFAULT_ACCENT)
    return a if QColor(a).isValid() else DEFAULT_ACCENT


def font_px(settings) -> int:
    try:
        v = int(settings.value("ui/font_px", DEFAULT_FONT_PX))
    except (TypeError, ValueError):
        v = DEFAULT_FONT_PX
    return v if v in FONT_SIZES else DEFAULT_FONT_PX


def apply_from_settings(app: QApplication, settings) -> None:
    apply_theme(app, accent_of(settings), theme_key(settings), font_px(settings))


# ---------------------------------------------------------------- arkusz
def qss(accent: str, theme: Theme | str | None = None, font: int = DEFAULT_FONT_PX) -> str:
    t = theme if isinstance(theme, Theme) else get(theme)
    bg, bg2, bg3, border, text, dim = t.bg, t.bg2, t.bg3, t.border, t.text, t.text_dim
    a = QColor(accent)
    a_hover = a.lighter(115).name()
    soft = f"rgba({a.red()},{a.green()},{a.blue()},0.22)"
    return f"""
* {{ font-family: 'Segoe UI', 'Inter', sans-serif; font-size: {font}px; color: {text}; }}
QMainWindow, QDialog {{ background: {bg}; }}
QWidget#Panel, QDockWidget > QWidget {{ background: {bg2}; }}
QDockWidget {{ titlebar-close-icon: none; }}
QDockWidget::title {{ background: {bg}; padding: 7px 10px; font-weight: 600; color: {dim};
    text-transform: uppercase; border-bottom: 1px solid {border}; }}
QToolTip {{ background: {bg3}; color: {text}; border: 1px solid {border}; padding: 5px 8px; border-radius: 6px; }}
QMenuBar {{ background: {bg}; border-bottom: 1px solid {border}; }}
QMenuBar::item {{ padding: 6px 10px; background: transparent; border-radius: 5px; }}
QMenuBar::item:selected {{ background: {bg3}; }}
QMenu {{ background: {bg2}; border: 1px solid {border}; padding: 5px; border-radius: 8px; }}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {soft}; }}
QMenu::item:disabled {{ color: {t.menu_disabled}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 5px 8px; }}
QToolBar {{ background: {bg}; border: none; spacing: 3px; padding: 4px; }}
QToolBar#ToolsBar {{ border-right: 1px solid {border}; padding: 6px 4px; }}
QToolBar#TopBar {{ border-bottom: 1px solid {border}; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 5px; }}
QToolButton:hover {{ background: {bg3}; }}
QToolButton:checked {{ background: {soft}; border: 1px solid {accent}; }}
QToolButton:pressed {{ background: {bg3}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QPushButton {{ background: {bg3}; border: 1px solid {border}; border-radius: 7px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {accent}; }}
QPushButton:pressed {{ background: {bg}; }}
QPushButton:disabled {{ color: {t.disabled}; }}
QPushButton#Primary {{ background: {accent}; border: 1px solid {accent}; color: white; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {a_hover}; }}
QPushButton#Flat {{ background: transparent; border: none; text-align: left; padding: 5px 8px; }}
QPushButton#Flat:hover {{ background: {bg3}; }}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QFontComboBox {{
    background: {bg}; border: 1px solid {border}; border-radius: 6px; padding: 4px 7px; selection-background-color: {accent}; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {accent}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{ background: {bg2}; border: 1px solid {border}; selection-background-color: {soft}; outline: 0; }}
QSlider::groove:horizontal {{ height: 4px; background: {bg3}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t.handle}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {border}; background: {bg}; }}
QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 7px 14px; color: {dim}; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {text}; border-bottom: 2px solid {accent}; }}
QTabBar::tab:hover {{ color: {text}; }}
QTabBar#ArtboardTabs::tab {{ background: {bg2}; border: 1px solid {border}; border-bottom: none; border-radius: 0;
    border-top-left-radius: 7px; border-top-right-radius: 7px; margin-right: 2px; padding: 6px 14px; }}
QTabBar#ArtboardTabs::tab:selected {{ background: {bg3}; border-color: {accent}; color: {text}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t.scroll}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {t.scroll}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QListView, QListWidget, QTreeView {{ background: {bg2}; border: none; outline: 0; }}
QListView::item, QListWidget::item {{ border-radius: 6px; padding: 3px; }}
QListView::item:selected, QListWidget::item:selected {{ background: {soft}; color: {text}; }}
QListView::item:hover, QListWidget::item:hover {{ background: {bg3}; }}
QGroupBox {{ border: 1px solid {border}; border-radius: 8px; margin-top: 14px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {dim}; }}
QStatusBar {{ background: {bg}; border-top: 1px solid {border}; color: {dim}; }}
QStatusBar QLabel {{ color: {dim}; padding: 0 8px; }}
QSplitter::handle {{ background: {border}; }}
QLabel#Heading {{ font-size: 20px; font-weight: 700; }}
QLabel#SubHeading {{ font-size: 14px; font-weight: 600; color: {dim}; }}
QLabel#Hint {{ color: {dim}; }}
QLabel#SectionTitle {{ color: {dim}; font-weight: 700; font-size: 11px; letter-spacing: 1px; padding: 8px 2px 2px 2px; }}
QFrame#Card {{ background: {bg2}; border: 1px solid {border}; border-radius: 10px; }}
QFrame#Card:hover, QFrame#Card:focus {{ border-color: {accent}; }}
QFrame#ModeCard {{ background: {bg2}; border: 2px solid {border}; border-radius: 14px; }}
QFrame#ModeCard:hover, QFrame#ModeCard:focus {{ border-color: {accent}; background: {soft}; }}
QFrame#Sep {{ background: {border}; max-height: 1px; }}
QWidget#LibraryPanel {{ background: {bg2}; }}
QToolButton#LibraryTab {{ border: none; border-bottom: 2px solid transparent; border-radius: 0; padding: 5px 12px 4px 12px;
    color: {dim}; font-size: 12px; }}
QToolButton#LibraryTab:hover {{ background: {bg3}; color: {text}; }}
QToolButton#LibraryTab:checked {{ background: transparent; border: none; border-bottom: 2px solid {accent}; color: {text};
    font-weight: 600; }}
QTreeWidget#LibraryCategories {{ background: {bg}; border-right: 1px solid {border}; padding-top: 4px; }}
QTreeWidget#LibraryCategories::item {{ padding: 4px 2px; border-radius: 5px; }}
QTreeWidget#LibraryCategories::item:selected {{ background: {soft}; color: {text}; }}
QProgressBar {{ background: {bg}; border: 1px solid {border}; border-radius: 6px; text-align: center; }}
QProgressBar::chunk {{ background: {accent}; border-radius: 6px; }}
QWidget#Line {{ background: {border}; }}
QLabel#Dim {{ color: {dim}; }}
QLabel#DimPad {{ color: {dim}; padding: 12px; }}
QLabel#Warn {{ color: #ffb020; }}
QLabel#TimeLabel {{ font-family: Consolas, monospace; font-size: 13px; color: {text}; }}
QLabel#DurLabel {{ font-family: Consolas, monospace; font-size: 12px; color: {dim}; }}
QLabel#OptionsTitle {{ font-weight: 700; color: {dim}; }}
QWidget#TabsRow {{ background: {bg}; }}
QToolButton#ExportBtn {{ background: {accent}; color: white; font-weight: 600; padding: 5px 12px; }}
QToolButton#ExportBtn:hover {{ background: {a_hover}; }}
QToolButton#SectionToggle {{ background: transparent; border: none; font-weight: 700; font-size: 11px; color: {dim}; padding: 6px 2px; }}
QToolButton#SectionToggle:hover {{ color: {text}; background: transparent; }}
QListWidget#SettingsNav {{ background: {bg}; border: 1px solid {border}; border-radius: 8px; padding: 4px; }}
QListWidget#SettingsNav::item {{ padding: 7px 8px; }}
QScrollArea#SettingsPage, QWidget#SettingsPageBody {{ background: transparent; border: none; }}
QGroupBox#SettingsGroup {{ font-weight: 600; padding-top: 10px; }}
QGroupBox#SettingsGroup::title {{ color: {text}; }}
QFrame#ThemeTile {{ background: transparent; border: 2px solid transparent; border-radius: 10px; }}
QFrame#ThemeTile:hover {{ border-color: {border}; }}
QFrame#ThemeTile[selected="true"] {{ border-color: {accent}; background: {soft}; }}
QToolButton#RateBtn {{ font-weight: 600; padding: 2px 6px; min-width: 34px; }}
QToolButton#RateBtnOn {{ font-weight: 700; color: {accent}; padding: 2px 6px; min-width: 34px; }}
QFrame#Card[selected="true"] {{ border: 2px solid {accent}; background: {soft}; }}
QWidget#SeqTabsRow {{ background: {bg}; }}
QTabBar#SeqTabs::tab {{ background: {bg2}; border: 1px solid {border}; border-top: none; border-radius: 0;
    border-bottom-left-radius: 7px; border-bottom-right-radius: 7px; margin-right: 2px; padding: 5px 8px 5px 12px; }}
QTabBar#SeqTabs::tab:selected {{ background: {bg3}; border-color: {accent}; color: {text}; }}
QToolButton#SeqTabClose {{ border: none; background: transparent; padding: 0; }}
QToolButton#SeqTabClose:hover {{ background: {border}; border-radius: 3px; }}
QPushButton#RecBtn {{ font-weight: 700; font-size: 14px; padding: 8px 18px; }}
QFrame#TaskTray {{ background: {bg2}; border: 1px solid {border}; border-radius: 8px; }}
QLabel#TaskTrayTitle {{ font-weight: 700; }}
QLabel#TaskTitle {{ font-weight: 600; }}
QProgressBar#TaskBar {{ background: {bg3}; border: none; border-radius: 3px; }}
QProgressBar#TaskBar::chunk {{ background: {accent}; border-radius: 3px; }}
QWidget#TitleBar {{ background: {t.title_bar}; }}
QLabel#TitleBarText {{ color: {text}; }}
QLabel#TitleBarText[active="false"] {{ color: {dim}; }}
QFrame#LoadingCard {{ background: {bg2}; border: 1px solid {border}; }}
QLabel#LoadingApp {{ font-weight: 700; }}
QLabel#LoadingHeadline {{ font-size: {font + 5}px; font-weight: 600; }}
QToolButton#ExportBtn[popupMode="1"] {{ padding-right: 26px; }}
QToolButton#ExportBtn::menu-button {{ width: 20px; border: none; border-left: 1px solid rgba(255,255,255,0.35);
    border-top-right-radius: 7px; border-bottom-right-radius: 7px; }}
QToolButton#ExportBtn::menu-button:hover {{ background: {a_hover}; }}
""" + t.extra


def set_role(w, name: str) -> None:
    """Zmienia ``objectName`` (reguła w ``qss``) i od razu odświeża wygląd widżetu."""
    if w.objectName() != name:
        w.setObjectName(name)
        w.style().unpolish(w)
        w.style().polish(w)
        w.update()


def palette(accent: str, theme: Theme) -> QPalette:
    t = theme
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(t.bg))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(t.text))
    pal.setColor(QPalette.ColorRole.Base, QColor(t.bg))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(t.bg2))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(t.bg3))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(t.text))
    pal.setColor(QPalette.ColorRole.Text, QColor(t.text))
    pal.setColor(QPalette.ColorRole.Button, QColor(t.bg3))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(t.text))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(accent))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(t.text_dim))
    pal.setColor(QPalette.ColorRole.Mid, QColor(t.border))
    pal.setColor(QPalette.ColorRole.Dark, QColor(t.bg))
    pal.setColor(QPalette.ColorRole.Light, QColor(t.bg3))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(t.disabled))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(t.disabled))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(t.disabled))
    return pal


def apply_theme(app: QApplication, accent: str = DEFAULT_ACCENT, theme_key: str | None = DEFAULT_THEME,
                font: int = DEFAULT_FONT_PX) -> None:
    """Ustawia motyw i akcent całej aplikacji – od razu, bez restartu. Emituje ``notifier.changed``."""
    t = get(theme_key)
    accent = accent if QColor(accent).isValid() else DEFAULT_ACCENT
    font = font if font in FONT_SIZES else DEFAULT_FONT_PX
    same = (_state["theme"] is t and _state["accent"] == accent and _state["font"] == font
            and app.property("studio_theme_applied"))
    _state.update(theme=t, accent=accent, font=font)
    if same:
        return
    if app.style().name().lower() != "fusion":
        app.setStyle("Fusion")
    app.setPalette(palette(accent, t))
    app.setStyleSheet(qss(accent, t, font))
    app.setProperty("studio_theme_applied", True)
    try:
        from studio_hd.ui import icons
        icons.theme_changed()
    except Exception:  # noqa: BLE001 - ikony bez QtSvg (nie powinno się zdarzyć) nie blokują motywu
        pass
    notifier.changed.emit()
