"""Ciemny motyw aplikacji (Fusion + paleta + QSS)."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

BG = "#1b1b21"
BG2 = "#23232b"
BG3 = "#2c2c36"
BORDER = "#34343f"
TEXT = "#e7e7ee"
TEXT_DIM = "#9a9aab"
DEFAULT_ACCENT = "#7c5cff"

ACCENTS = {"Fiolet": "#7c5cff", "Niebieski": "#3d8bff", "Róż": "#ff3d8b", "Zieleń": "#19c37d",
           "Pomarańcz": "#ff8a3d"}


def qss(accent: str) -> str:
    a = QColor(accent)
    a_hover = a.lighter(115).name()
    a_soft = QColor(a)
    a_soft.setAlpha(60)
    soft = f"rgba({a.red()},{a.green()},{a.blue()},0.22)"
    return f"""
* {{ font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#Panel, QDockWidget > QWidget {{ background: {BG2}; }}
QDockWidget {{ titlebar-close-icon: none; }}
QDockWidget::title {{ background: {BG}; padding: 7px 10px; font-weight: 600; color: {TEXT_DIM};
    text-transform: uppercase; border-bottom: 1px solid {BORDER}; }}
QToolTip {{ background: {BG3}; color: {TEXT}; border: 1px solid {BORDER}; padding: 5px 8px; border-radius: 6px; }}
QMenuBar {{ background: {BG}; border-bottom: 1px solid {BORDER}; }}
QMenuBar::item {{ padding: 6px 10px; background: transparent; border-radius: 5px; }}
QMenuBar::item:selected {{ background: {BG3}; }}
QMenu {{ background: {BG2}; border: 1px solid {BORDER}; padding: 5px; border-radius: 8px; }}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {soft}; }}
QMenu::item:disabled {{ color: #5d5d6b; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}
QToolBar {{ background: {BG}; border: none; spacing: 3px; padding: 4px; }}
QToolBar#ToolsBar {{ border-right: 1px solid {BORDER}; padding: 6px 4px; }}
QToolBar#TopBar {{ border-bottom: 1px solid {BORDER}; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 5px; }}
QToolButton:hover {{ background: {BG3}; }}
QToolButton:checked {{ background: {soft}; border: 1px solid {accent}; }}
QToolButton:pressed {{ background: {BG3}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QPushButton {{ background: {BG3}; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {accent}; }}
QPushButton:pressed {{ background: {BG}; }}
QPushButton:disabled {{ color: #666; }}
QPushButton#Primary {{ background: {accent}; border: 1px solid {accent}; color: white; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {a_hover}; }}
QPushButton#Flat {{ background: transparent; border: none; text-align: left; padding: 5px 8px; }}
QPushButton#Flat:hover {{ background: {BG3}; }}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QFontComboBox {{
    background: {BG}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px 7px; selection-background-color: {accent}; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {accent}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{ background: {BG2}; border: 1px solid {BORDER}; selection-background-color: {soft}; outline: 0; }}
QSlider::groove:horizontal {{ height: 4px; background: {BG3}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: white; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {BORDER}; background: {BG}; }}
QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 7px 14px; color: {TEXT_DIM}; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {accent}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar#ArtboardTabs::tab {{ background: {BG2}; border: 1px solid {BORDER}; border-bottom: none; border-radius: 0;
    border-top-left-radius: 7px; border-top-right-radius: 7px; margin-right: 2px; padding: 6px 14px; }}
QTabBar#ArtboardTabs::tab:selected {{ background: {BG3}; border-color: {accent}; color: {TEXT}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #3e3e4a; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #3e3e4a; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QListView, QListWidget, QTreeView {{ background: {BG2}; border: none; outline: 0; }}
QListView::item, QListWidget::item {{ border-radius: 6px; padding: 3px; }}
QListView::item:selected, QListWidget::item:selected {{ background: {soft}; color: {TEXT}; }}
QListView::item:hover, QListWidget::item:hover {{ background: {BG3}; }}
QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {TEXT_DIM}; }}
QStatusBar {{ background: {BG}; border-top: 1px solid {BORDER}; color: {TEXT_DIM}; }}
QStatusBar QLabel {{ color: {TEXT_DIM}; padding: 0 8px; }}
QSplitter::handle {{ background: {BORDER}; }}
QLabel#Heading {{ font-size: 20px; font-weight: 700; }}
QLabel#SubHeading {{ font-size: 14px; font-weight: 600; color: {TEXT_DIM}; }}
QLabel#Hint {{ color: {TEXT_DIM}; }}
QLabel#SectionTitle {{ color: {TEXT_DIM}; font-weight: 700; font-size: 11px; letter-spacing: 1px; padding: 8px 2px 2px 2px; }}
QFrame#Card {{ background: {BG2}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#Card:hover, QFrame#Card:focus {{ border-color: {accent}; }}
QFrame#ModeCard {{ background: {BG2}; border: 2px solid {BORDER}; border-radius: 14px; }}
QFrame#ModeCard:hover, QFrame#ModeCard:focus {{ border-color: {accent}; background: {soft}; }}
QFrame#Sep {{ background: {BORDER}; max-height: 1px; }}
QWidget#LibraryPanel {{ background: {BG2}; }}
QToolButton#LibraryTab {{ border: none; border-bottom: 2px solid transparent; border-radius: 0; padding: 5px 12px 4px 12px;
    color: {TEXT_DIM}; font-size: 12px; }}
QToolButton#LibraryTab:hover {{ background: {BG3}; color: {TEXT}; }}
QToolButton#LibraryTab:checked {{ background: transparent; border: none; border-bottom: 2px solid {accent}; color: {TEXT};
    font-weight: 600; }}
QTreeWidget#LibraryCategories {{ background: {BG}; border-right: 1px solid {BORDER}; padding-top: 4px; }}
QTreeWidget#LibraryCategories::item {{ padding: 4px 2px; border-radius: 5px; }}
QTreeWidget#LibraryCategories::item:selected {{ background: {soft}; color: {TEXT}; }}
QProgressBar {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 6px; text-align: center; }}
QProgressBar::chunk {{ background: {accent}; border-radius: 6px; }}
"""


def apply_theme(app: QApplication, accent: str = DEFAULT_ACCENT) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Base, QColor(BG))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(BG2))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(BG3))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(BG3))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(accent))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(TEXT_DIM))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#666"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#666"))
    app.setPalette(pal)
    app.setStyleSheet(qss(accent))
