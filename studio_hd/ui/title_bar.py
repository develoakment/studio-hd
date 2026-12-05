"""Własny pasek tytułu okna głównego (Windows): w kolorach motywu i niższy od systemowego.

Okno zostaje pełnoprawnym oknem Windows (``WS_CAPTION | WS_THICKFRAME``), więc działają: przyciąganie do krawędzi
(Aero Snap), układy przyciągania Windows 11 po najechaniu na „Maksymalizuj”, animacje minimalizacji, cień, menu
systemowe (Alt+Spacja, prawy przycisk na pasku, klik w ikonę) i minimalizacja kliknięciem w ikonę na pasku zadań.
Systemowy pasek znika w ``WM_NCCALCSIZE`` (cały prostokąt okna to obszar klienta), a ``WM_NCHITTEST`` mówi Windows,
gdzie jest pasek (``HTCAPTION``), krawędzie do zmiany rozmiaru i przycisk maksymalizacji (``HTMAXBUTTON``).

Qt widzi okno jako ``FramelessWindowHint`` (marginesy ramki = 0, maksymalizacja do obszaru roboczego ekranu) – styl
okna Windows uzupełniamy sami po utworzeniu uchwytu (``WinIdChange`` / ``Show``). Pozostałe okna (dialogi,
Scenariusz) mają systemowy pasek, ale w kolorach motywu (``paint_caption`` – atrybuty DWM Windows 11).
Ustawienia → Wygląd → „Własny pasek tytułu okna” (``ui/custom_titlebar``) wraca do paska Windows.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QApplication, QHBoxLayout, QLabel, QMainWindow, QMenuBar,
                               QVBoxLayout, QWidget)

from studio_hd.ui import theme
from studio_hd.ui.tips import set_tip

BAR_H = 28                      # systemowy pasek Windows ma ~31 px (przy 100 %)
BUTTON_W = 46                   # szerokość przycisków jak w Windows 11
EDGE = 5                        # strefa zmiany rozmiaru przy krawędzi okna (px logiczne)
CORNER = 16                     # róg – łatwiej złapać po skosie
SETTING = "ui/custom_titlebar"

# --------------------------------------------------------------------------- Win32
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCLBUTTONDBLCLK = 0x00A3
WM_NCMOUSELEAVE = 0x02A2
HTCLIENT, HTCAPTION, HTSYSMENU, HTMAXBUTTON = 1, 2, 3, 9
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT, HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = range(10, 18)
GWL_STYLE = -16
WS_CAPTION, WS_THICKFRAME, WS_SYSMENU = 0x00C00000, 0x00040000, 0x00080000
WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00020000, 0x00010000
SWP_FLAGS = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020      # NOSIZE | NOMOVE | NOZORDER | NOACTIVATE | FRAMECHANGED
MONITOR_DEFAULTTONEAREST = 2
ABM_GETSTATE, ABM_GETAUTOHIDEBAREX, ABS_AUTOHIDE = 0x4, 0xB, 0x1
ABE_LEFT, ABE_TOP, ABE_RIGHT, ABE_BOTTOM = range(4)
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36
DWMWCP_ROUND = 2


class _NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class _APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


class _MARGINS(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int), ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


def _win32():
    """(user32, dwmapi, shell32) z typami argumentów – albo None poza Windows."""
    if sys.platform != "win32":
        return None
    if not hasattr(_win32, "libs"):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, wintypes.UINT]
        user32.IsZoomed.argtypes = [wintypes.HWND]
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
        dwmapi = ctypes.WinDLL("dwmapi")
        dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwmapi.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.POINTER(_MARGINS)]
        shell32 = ctypes.WinDLL("shell32")
        shell32.SHAppBarMessage.restype = ctypes.c_size_t
        shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(_APPBARDATA)]
        _win32.libs = (user32, dwmapi, shell32)
    return _win32.libs


def supported() -> bool:
    """Własny pasek tylko w prawdziwym Windows (nie w testach na platformie ``offscreen``)."""
    return sys.platform == "win32" and QGuiApplication.platformName() == "windows"


def enabled(settings) -> bool:
    v = settings.value(SETTING, True) if settings is not None else True
    return str(v).lower() not in ("false", "0", "no")


def _colorref(color: str) -> wintypes.DWORD:
    c = QColor(color)
    return wintypes.DWORD(c.red() | (c.green() << 8) | (c.blue() << 16))


def _dwm_set(hwnd: int, attr: int, value) -> None:
    libs = _win32()
    if libs is None:
        return
    try:
        libs[1].DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
    except OSError:                                   # starszy Windows – atrybut nieznany
        pass


def paint_caption(w: QWidget, bar_color: str | None = None) -> None:
    """Systemowy pasek / ramka okna w kolorach motywu (Windows 11; Windows 10 – tylko ciemny tryb)."""
    if not supported() or w is None:
        return
    try:
        hwnd = int(w.winId())
    except RuntimeError:
        return
    t = theme.current()
    _dwm_set(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.c_int(1 if t.dark else 0))
    _dwm_set(hwnd, DWMWA_CAPTION_COLOR, _colorref(bar_color or t.title_bar))
    _dwm_set(hwnd, DWMWA_TEXT_COLOR, _colorref(t.text))
    _dwm_set(hwnd, DWMWA_BORDER_COLOR, _colorref(t.border))


def _has_caption(w: QWidget) -> bool:
    """Okno z systemowym paskiem (okno, dialog) – bez menu, podpowiedzi, okien bez ramki i okna z własnym paskiem."""
    return (w.isWindow() and w.windowType() in (Qt.WindowType.Window, Qt.WindowType.Dialog)
            and not w.windowFlags() & Qt.WindowType.FramelessWindowHint
            and getattr(w, "title_frame", None) is None)


class CaptionPainter(QObject):
    """Filtr aplikacji: każde okno z systemowym paskiem (dialog, Scenariusz) dostaje pasek w barwach motywu."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        app.installEventFilter(self)
        theme.notifier.changed.connect(self.repaint_all)

    def eventFilter(self, obj, e):  # noqa: N802 - API Qt
        if e.type() != QEvent.Type.Show:
            return False
        try:
            if isinstance(obj, QWidget) and _has_caption(obj):
                paint_caption(obj)        # Show przychodzi przed pokazaniem okna – bez mignięcia białego paska
        except RuntimeError:              # obiekt usunięty w trakcie
            pass
        return False

    def repaint_all(self) -> None:
        for w in QApplication.topLevelWidgets():
            if w.isVisible() and _has_caption(w):
                paint_caption(w)


def install_caption_painter(app: QApplication) -> CaptionPainter | None:
    if not supported():
        return None
    if getattr(app, "_studio_caption_painter", None) is None:
        app._studio_caption_painter = CaptionPainter(app)
    return app._studio_caption_painter


# --------------------------------------------------------------------------- widżety
class CaptionButton(QAbstractButton):
    """Przycisk paska: minimalizuj / maksymalizuj (przywróć) / zamknij – znak rysowany liniami jak w Windows 11."""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.nc_hover = False            # najechanie zgłoszone przez Windows (HTMAXBUTTON – Qt go nie widzi)
        self.nc_down = False
        self.maximized = False
        self.setObjectName("CaptionButton")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(BUTTON_W, BAR_H)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_nc(self, hover: bool | None = None, down: bool | None = None) -> None:
        old = (self.nc_hover, self.nc_down)
        if hover is not None:
            self.nc_hover = hover
        if down is not None:
            self.nc_down = down
        if (self.nc_hover, self.nc_down) != old:
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(BUTTON_W, BAR_H)

    def paintEvent(self, _e):
        t = theme.current()
        p = QPainter(self)
        hover = self.underMouse() or self.nc_hover
        down = self.isDown() or self.nc_down
        fg = QColor(t.text)
        if self.kind == "close" and (hover or down):
            p.fillRect(self.rect(), QColor("#b0271a" if down else "#c42b1c"))
            fg = QColor("#ffffff")
        elif hover or down:
            c = QColor(t.text)
            c.setAlphaF(0.16 if down else 0.09)
            p.fillRect(self.rect(), c)
        if not hover and not self.window().isActiveWindow():
            fg = QColor(t.text_dim)
        p.setPen(QPen(fg, 1.0))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, self.kind == "close")
        s = 10.0
        x0 = round(self.width() / 2 - s / 2) + 0.5          # pół piksela – linie 1 px są ostre
        y0 = round(self.height() / 2 - s / 2) + 0.5
        x1, y1 = x0 + s, y0 + s
        if self.kind == "min":
            p.drawLine(QPointF(x0, y0 + s / 2), QPointF(x1, y0 + s / 2))
        elif self.kind == "max" and self.maximized:          # „przywróć”: dwa nakładające się okienka
            d = 2.0
            p.drawRect(QRectF(x0, y0 + d, s - d, s - d))
            p.drawPolyline([QPointF(x0 + d, y0 + d), QPointF(x0 + d, y0), QPointF(x1, y0), QPointF(x1, y1 - d),
                            QPointF(x1 - d, y1 - d)])
        elif self.kind == "max":
            p.drawRect(QRectF(x0, y0, s, s))
        else:
            p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
            p.drawLine(QPointF(x1, y0), QPointF(x0, y1))
        p.end()


class TitleBar(QWidget):
    """Pasek: ikona, tytuł okna (śledzi ``windowTitle``), przyciski. Przeciąganie i dwuklik obsługuje Windows
    (``FramelessFrame``); bez niego (testy) – przyciski działają, pasek tylko wygląda."""

    def __init__(self, win: QWidget, parent: QWidget | None = None):
        super().__init__(parent or win)
        self.win = win
        self.setObjectName("TitleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(BAR_H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 0, 0)
        lay.setSpacing(0)
        self.icon = QLabel()
        self.icon.setObjectName("TitleBarIcon")
        self.icon.setFixedSize(16, 16)
        lay.addWidget(self.icon)
        lay.addSpacing(8)
        self.title = QLabel()
        self.title.setObjectName("TitleBarText")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.title, 1)
        self.b_min = CaptionButton("min")
        self.b_max = CaptionButton("max")
        self.b_close = CaptionButton("close")
        set_tip(self.b_min, "Minimalizuj")
        set_tip(self.b_max, "Maksymalizuj")
        set_tip(self.b_close, "Zamknij okno")
        for b in (self.b_min, self.b_max, self.b_close):
            lay.addWidget(b)
        self.b_min.clicked.connect(win.showMinimized)
        self.b_max.clicked.connect(self.toggle_max)
        self.b_close.clicked.connect(win.close)
        win.windowTitleChanged.connect(self.title.setText)
        win.windowIconChanged.connect(lambda _i: self._set_icon())
        self.title.setText(win.windowTitle())
        self._set_icon()
        win.installEventFilter(self)
        self.sync_state()

    def _set_icon(self) -> None:
        ic = self.win.windowIcon()
        if ic.isNull():
            ic = QApplication.windowIcon()
        self.icon.setPixmap(ic.pixmap(QSize(16, 16), self.devicePixelRatioF()))

    def toggle_max(self) -> None:
        if self.win.isMaximized():
            self.win.showNormal()
        else:
            self.win.showMaximized()

    def sync_state(self) -> None:
        """Ikona maksymalizacji / przywrócenia, przygaszenie w nieaktywnym oknie, brak paska w pełnym ekranie."""
        maxi = self.win.isMaximized()
        self.b_max.maximized = maxi
        set_tip(self.b_max, "Przywróć okno" if maxi else "Maksymalizuj")
        self.setVisible(not self.win.isFullScreen())
        active = "true" if self.win.isActiveWindow() else "false"
        if self.title.property("active") != active:
            self.title.setProperty("active", active)
            self.title.style().unpolish(self.title)
            self.title.style().polish(self.title)
        for b in (self.b_min, self.b_max, self.b_close):
            b.update()

    def eventFilter(self, obj, e):  # noqa: N802 - API Qt
        if obj is self.win and e.type() in (QEvent.Type.WindowStateChange, QEvent.Type.ActivationChange):
            self.sync_state()
        return False

    def caption_hit(self, pos: QPoint) -> int:
        """Kod trafienia Windows dla punktu paska (współrzędne paska): przycisk maksymalizacji, ikona – menu
        systemowe, pozostałe przyciski – zwykły klik w Qt, reszta – przeciąganie okna."""
        if self.b_max.geometry().contains(pos):
            return HTMAXBUTTON
        if self.b_min.geometry().contains(pos) or self.b_close.geometry().contains(pos):
            return HTCLIENT
        if pos.x() < self.icon.geometry().right() + 6:
            return HTSYSMENU
        return HTCAPTION


def make_header(win: QMainWindow, menu_bar: QMenuBar) -> tuple[QWidget, TitleBar]:
    """Pasek tytułu nad menu – jeden widżet ``setMenuWidget`` okna głównego."""
    box = QWidget(win)
    box.setObjectName("TitleHeader")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    bar = TitleBar(win, box)
    lay.addWidget(bar)
    lay.addWidget(menu_bar)
    return box, bar


# --------------------------------------------------------------------------- ramka Windows
class FramelessFrame(QObject):
    """Natywna część paska: styl okna, ``WM_NCCALCSIZE`` / ``WM_NCHITTEST`` i przycisk maksymalizacji
    (Windows 11 pokazuje układy przyciągania tylko dla ``HTMAXBUTTON``). ``native_event`` woła ``nativeEvent``
    okna; zwraca ``(True, wynik)`` albo None (Qt obsługuje komunikat jak zwykle)."""

    def __init__(self, win: QWidget, bar: TitleBar):
        super().__init__(win)
        self.win, self.bar = win, bar
        self.libs = _win32()
        self.hwnd = 0
        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(120)
        self._hover_timer.timeout.connect(self._check_hover)
        win.installEventFilter(self)
        theme.notifier.changed.connect(self.apply_colors)

    def eventFilter(self, obj, e):  # noqa: N802 - API Qt
        if obj is self.win and e.type() in (QEvent.Type.WinIdChange, QEvent.Type.Show):
            self.apply_style()
        return False

    def apply_style(self) -> None:
        """Przywraca okno Windows z ramką (Qt utworzył je bez ramki) – po każdym (ponownym) utworzeniu uchwytu."""
        if self.libs is None:
            return
        try:
            hwnd = int(self.win.winId())
        except RuntimeError:
            return
        user32 = self.libs[0]
        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        want = style | WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        if hwnd == self.hwnd and want == style:
            return
        self.hwnd = hwnd
        if want != style:
            user32.SetWindowLongPtrW(hwnd, GWL_STYLE, want)
        m = _MARGINS(0, 0, 1, 0)                               # cień i zaokrąglone rogi rysuje Windows
        try:
            self.libs[1].DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(m))
        except OSError:
            pass
        _dwm_set(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.c_int(DWMWCP_ROUND))
        self.apply_colors()
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FLAGS)

    def apply_colors(self) -> None:
        if self.hwnd:
            paint_caption(self.win, theme.current().title_bar)
            self.bar.update()

    # ------------------------------------------------------------------ komunikaty
    def native_event(self, message):
        if not self.hwnd:
            return None
        msg = wintypes.MSG.from_address(int(message))
        m = msg.message
        if m == WM_NCCALCSIZE:
            return True, self._calc_size(msg)
        if m == WM_NCHITTEST:
            return True, self._hit_test(msg)
        if m == WM_NCMOUSEMOVE:
            on = msg.wParam == HTMAXBUTTON
            self.bar.b_max.set_nc(hover=on, down=None if on else False)
            if on:
                self._hover_timer.start()
            return None
        if m == WM_NCMOUSELEAVE:
            self.bar.b_max.set_nc(hover=False, down=False)
            return None
        if msg.wParam == HTMAXBUTTON and m in (WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK):
            self.bar.b_max.set_nc(hover=True, down=True)       # bez DefWindowProc – nie rysuje starego przycisku
            return True, 0
        if m == WM_NCLBUTTONUP:
            was = self.bar.b_max.nc_down
            self.bar.b_max.set_nc(down=False)
            if msg.wParam == HTMAXBUTTON:
                if was:
                    QTimer.singleShot(0, self.bar.toggle_max)
                return True, 0
        return None

    def _check_hover(self) -> None:
        """Windows nie zawsze przysyła WM_NCMOUSELEAVE – zdejmujemy podświetlenie, gdy kursor opuści przycisk."""
        b = self.bar.b_max
        if not (b.isVisible() and b.rect().contains(b.mapFromGlobal(QCursor.pos()))):
            b.set_nc(hover=False, down=False)
            self._hover_timer.stop()

    def _calc_size(self, msg) -> int:
        """Obszar klienta = całe okno; zmaksymalizowane – przycięte do obszaru roboczego monitora (Windows wysuwa
        maksymalizowane okno o grubość ramki poza ekran). Pasek zadań ukrywany automatycznie – 1 px odstępu, żeby
        dało się go wysunąć myszą."""
        if not msg.wParam:
            return 0
        user32, _dwm, shell32 = self.libs
        if not user32.IsZoomed(msg.hWnd):
            return 0
        r = _NCCALCSIZE_PARAMS.from_address(msg.lParam).rgrc[0]
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        if not user32.GetMonitorInfoW(user32.MonitorFromWindow(msg.hWnd, MONITOR_DEFAULTTONEAREST), ctypes.byref(mi)):
            return 0
        w = mi.rcWork
        r.left, r.top = max(r.left, w.left), max(r.top, w.top)
        r.right, r.bottom = min(r.right, w.right), min(r.bottom, w.bottom)
        abd = _APPBARDATA()
        abd.cbSize = ctypes.sizeof(_APPBARDATA)
        if not shell32.SHAppBarMessage(ABM_GETSTATE, ctypes.byref(abd)) & ABS_AUTOHIDE:
            return 0
        for edge in (ABE_BOTTOM, ABE_TOP, ABE_LEFT, ABE_RIGHT):
            q = _APPBARDATA()
            q.cbSize = ctypes.sizeof(_APPBARDATA)
            q.uEdge = edge
            q.rc = mi.rcMonitor
            if shell32.SHAppBarMessage(ABM_GETAUTOHIDEBAREX, ctypes.byref(q)):
                if edge == ABE_BOTTOM:
                    r.bottom -= 1
                elif edge == ABE_TOP:
                    r.top += 1
                elif edge == ABE_LEFT:
                    r.left += 1
                else:
                    r.right -= 1
                break
        return 0

    def _hit_test(self, msg) -> int:
        x = ctypes.c_short(msg.lParam & 0xFFFF).value
        y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
        user32 = self.libs[0]
        win = self.win
        dpr = win.devicePixelRatioF() or 1.0
        if not (user32.IsZoomed(msg.hWnd) or win.isFullScreen()):
            wr = wintypes.RECT()
            user32.GetWindowRect(msg.hWnd, ctypes.byref(wr))
            e, c = max(2, round(EDGE * dpr)), max(2, round(CORNER * dpr))
            left, right = x < wr.left + e, x >= wr.right - e
            top, bottom = y < wr.top + e, y >= wr.bottom - e
            if top or bottom or left or right:
                near_l, near_r = x < wr.left + c, x >= wr.right - c
                near_t, near_b = y < wr.top + c, y >= wr.bottom - c
                if (top and near_l) or (left and near_t):
                    return HTTOPLEFT
                if (top and near_r) or (right and near_t):
                    return HTTOPRIGHT
                if (bottom and near_l) or (left and near_b):
                    return HTBOTTOMLEFT
                if (bottom and near_r) or (right and near_b):
                    return HTBOTTOMRIGHT
                return HTTOP if top else HTBOTTOM if bottom else HTLEFT if left else HTRIGHT
        bar = self.bar
        if bar.isVisible():
            pt = wintypes.POINT(x, y)
            user32.ScreenToClient(msg.hWnd, ctypes.byref(pt))     # piksele fizyczne względem obszaru klienta
            p = bar.mapFrom(win, QPoint(int(pt.x / dpr), int(pt.y / dpr)))
            if bar.rect().contains(p):
                return bar.caption_hit(p)
        return HTCLIENT


def install(win: QMainWindow, menu_bar: QMenuBar, settings=None) -> TitleBar | None:
    """Pasek tytułu w oknie głównym (przed pierwszym pokazaniem). Poza Windows / wyłączony w Ustawieniach – None
    i zwykły pasek menu (systemowy pasek dostaje kolory motywu przez ``CaptionPainter``)."""
    if not supported() or not enabled(settings):
        win.setMenuBar(menu_bar)
        return None
    header, bar = make_header(win, menu_bar)
    win.setMenuWidget(header)
    win.setWindowFlags(win.windowFlags() | Qt.WindowType.FramelessWindowHint)
    win.title_frame = FramelessFrame(win, bar)
    return bar
