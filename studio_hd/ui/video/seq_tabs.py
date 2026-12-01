"""Zakładki sekwencji pod osią czasu (etap 25): kilka filmów w jednym projekcie, jak plansze w Grafice.

``SequenceTabs`` tylko pokazuje stan i zgłasza zamiary sygnałami – otwieranie, zamykanie, kolejność i zapis
stanu robi ``VideoWorkspace`` (``Project.open_sequences`` / ``active_sequence`` / ``seq_views``). ``tabData`` to
uid sekwencji (kolejność zakładek ≠ kolejność ``project.sequences``).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QMenu, QTabBar, QToolButton, QToolTip, QWidget

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.video.formats import fps_label
from studio_hd.video.media import format_duration
from studio_hd.video.timeline import ticks_to_s

DIRTY = " •"


def seq_kind(seq, nested: set[str] | frozenset = frozenset()) -> str:
    """Rodzaj sekwencji: ``"nested"`` (użyta jako klip w innej), ``"short"`` (pionowa), ``"film"``."""
    if seq.uid in nested:
        return "nested"
    return "short" if seq.height > seq.width else "film"


KIND_ICON = {"film": "film", "short": "phone", "nested": "group"}


def seq_tip(seq) -> str:
    """„nazwa · 1080×1920 · 60 kl/s · 0:42” – podpowiedź zakładki i pozycji listy ▾."""
    return " · ".join((seq.name, f"{seq.width}×{seq.height}", tr("{fps} kl/s").format(fps=fps_label(seq.fps)),
                       format_duration(ticks_to_s(seq.duration))))


class SeqTabBar(QTabBar):
    """Pasek zakładek: dwuklik – zmiana nazwy, środkowy przycisk – zamknij, podpowiedź liczona przy najechaniu."""
    double_clicked = Signal(int)
    middle_clicked = Signal(int)

    def __init__(self, owner: "SequenceTabs"):
        super().__init__(owner)
        self.owner = owner

    def mouseDoubleClickEvent(self, e):
        i = self.tabAt(e.position().toPoint())
        if i >= 0 and e.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(i)
            return
        super().mouseDoubleClickEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton:
            i = self.tabAt(e.position().toPoint())
            if i >= 0:
                self.middle_clicked.emit(i)
                return
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        i = self.owner.index_of(self.owner.drop_target) if self.owner.drop_target else -1
        if i < 0:
            return
        from studio_hd.ui import theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        acc = QColor(theme.current_accent())
        fill = QColor(acc)
        fill.setAlpha(60)
        p.setPen(QPen(acc, 2))
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(self.tabRect(i)).adjusted(1, 1, -1, -1), 4, 4)
        p.end()

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            i = self.tabAt(e.pos())
            seq = self.owner.seq_at(i)
            if seq is not None:
                QToolTip.showText(e.globalPos(), seq_tip(seq), self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)


class SequenceTabs(QWidget):
    activated = Signal(str)                  # klik zakładki / pozycji listy ▾ – przejdź (otwórz, gdy zamknięta)
    close_requested = Signal(str)
    moved = Signal(list)                     # nowa kolejność uid zakładek
    menu_requested = Signal(str, QPoint)     # prawy przycisk na zakładce (pozycja globalna)
    new_requested = Signal(str)              # "new" | "vertical" | "duplicate"
    rename_requested = Signal(str)
    open_shorts_requested = Signal()
    close_others_requested = Signal(str)
    payload_dropped = Signal(str, object)    # kafelek biblioteki / plik upuszczony na zakładkę (etap 26)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SeqTabsRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._seqs: list = []
        self._open: list[str] = []
        self._current: str | None = None
        self._nested: set[str] = set()
        self._kinds: dict[str, str] = {}
        self.is_dirty = lambda uid: False          # workspace podmienia: niezapisane zmiany sekwencji
        self.drop_target: str | None = None        # zakładka podświetlona przy przeciąganiu (etap 26)
        self.setAcceptDrops(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 8, 4)
        lay.setSpacing(2)
        self.bar = SeqTabBar(self)
        self.bar.setObjectName("SeqTabs")
        self.bar.setShape(QTabBar.Shape.RoundedSouth)
        self.bar.setMovable(True)
        self.bar.setExpanding(False)
        self.bar.setUsesScrollButtons(True)
        self.bar.setElideMode(Qt.TextElideMode.ElideRight)
        self.bar.setDocumentMode(True)
        self.bar.setDrawBase(False)
        self.bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.bar.currentChanged.connect(self._on_current)
        self.bar.tabMoved.connect(lambda *_a: self.moved.emit(self.uids()))
        self.bar.customContextMenuRequested.connect(self._on_menu)
        self.bar.double_clicked.connect(lambda i: self._emit_at(self.rename_requested, i))
        self.bar.middle_clicked.connect(lambda i: self._emit_at(self.close_requested, i))
        lay.addWidget(self.bar, 0, Qt.AlignmentFlag.AlignTop)
        self.add_btn = QToolButton()
        self.add_btn.setIcon(icon("plus"))
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_btn.setAutoRaise(True)
        set_tip(self.add_btn, "Nowa sekwencja w zakładce")
        m = QMenu(self.add_btn)
        m.addAction(icon("film"), tr("Nowa sekwencja…"), lambda: self.new_requested.emit("new"))
        m.addAction(icon("phone"), tr("Nowa sekwencja pionowa 9:16…"), lambda: self.new_requested.emit("vertical"))
        m.addAction(icon("duplicate"), tr("Duplikuj bieżącą"), lambda: self.new_requested.emit("duplicate"))
        self.add_menu = m
        self.add_btn.setMenu(m)
        lay.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.list_btn = QToolButton()
        self.list_btn.setIcon(icon("chevron_down"))
        self.list_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.list_btn.setAutoRaise(True)
        set_tip(self.list_btn, "Wszystkie sekwencje projektu")
        self.list_menu = QMenu(self.list_btn)
        self.list_menu.aboutToShow.connect(lambda: self.fill_list_menu(self.list_menu))
        self.list_btn.setMenu(self.list_menu)
        lay.addWidget(self.list_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addStretch(1)

    # ------------------------------------------------------------ stan
    def set_tabs(self, seqs, open_uids, current_uid: str | None, nested=()) -> None:
        """Przebudowa zakładek bez sygnałów. ``seqs`` – wszystkie sekwencje projektu (lista ▾)."""
        self._seqs = list(seqs)
        by_uid = {s.uid: s for s in self._seqs}
        self._open = [u for u in open_uids if u in by_uid]
        self._current = current_uid
        self._nested = set(nested)
        self._kinds: dict[str, str] = {}             # ikona rodzaju ustawiona na zakładce danego uid
        self.bar.blockSignals(True)
        while self.bar.count() > len(self._open):
            self.bar.removeTab(self.bar.count() - 1)
        for i, u in enumerate(self._open):
            if i >= self.bar.count():
                self.bar.addTab("")
                self._add_close(i)
            self.bar.setTabData(i, u)
        self.refresh_labels()
        if current_uid in self._open:
            self.bar.setCurrentIndex(self._open.index(current_uid))
        self.bar.blockSignals(False)

    def _add_close(self, i: int) -> None:
        b = QToolButton(self.bar)
        b.setIcon(icon("close", "dim"))
        b.setAutoRaise(True)
        b.setFixedSize(16, 16)
        b.setIconSize(b.size() * 0.75)
        b.setObjectName("SeqTabClose")
        set_tip(b, "Zamknij zakładkę")
        b.clicked.connect(lambda _=False, b=b: self._close_clicked(b))
        self.bar.setTabButton(i, QTabBar.ButtonPosition.RightSide, b)

    def _close_clicked(self, b) -> None:
        for i in range(self.bar.count()):
            if self.bar.tabButton(i, QTabBar.ButtonPosition.RightSide) is b:
                self._emit_at(self.close_requested, i)
                return

    def refresh_labels(self) -> None:
        """Nazwa, „•” przy niezapisanych zmianach i ikona rodzaju – po zmianie nazwy, cofnięciu, zapisie."""
        for i in range(self.bar.count()):
            seq = self.seq_at(i)
            if seq is None:
                continue
            text = seq.name + (DIRTY if self.is_dirty(seq.uid) else "")
            if self.bar.tabText(i) != text:
                self.bar.setTabText(i, text)
            kind = seq_kind(seq, self._nested)
            if self._kinds.get(seq.uid) != kind:
                self.bar.setTabIcon(i, icon(KIND_ICON[kind]))
                self._kinds[seq.uid] = kind

    def clean_changed(self, *_a) -> None:
        self.refresh_labels()

    def uids(self) -> list[str]:
        return [self.bar.tabData(i) for i in range(self.bar.count())]

    def seq_at(self, i: int):
        if not 0 <= i < self.bar.count():
            return None
        uid = self.bar.tabData(i)
        return next((s for s in self._seqs if s.uid == uid), None)

    def index_of(self, uid: str) -> int:
        return self.uids().index(uid) if uid in self.uids() else -1

    def tab_text(self, uid: str) -> str:
        i = self.index_of(uid)
        return self.bar.tabText(i) if i >= 0 else ""

    # ------------------------------------------------------------ przeciąganie na zakładkę (etap 26)
    def tab_at_global(self, gpos) -> str | None:
        """uid zakładki pod punktem ekranu (przeciąganie klipów z osi – mysz „złapana” przez oś)."""
        p = self.bar.mapFromGlobal(QPoint(int(gpos.x()), int(gpos.y())))
        if not self.bar.rect().contains(p):
            return None
        i = self.bar.tabAt(p)
        return self.bar.tabData(i) if i >= 0 else None

    def set_drop_target(self, uid: str | None) -> None:
        if uid != self.drop_target:
            self.drop_target = uid
            self.bar.update()

    @staticmethod
    def _payload(md):
        from studio_hd.ui.video.timeline_view import TimelineCanvas
        pl = TimelineCanvas._payload(md)
        return pl if pl is not None and pl[0] != "fx" else None

    def _tab_under(self, pos) -> str | None:
        return self.tab_at_global(self.mapToGlobal(pos.toPoint()))

    def dragEnterEvent(self, e):
        if self._payload(e.mimeData()) is not None:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        uid = self._tab_under(e.position())
        self.set_drop_target(uid)
        if uid and self._payload(e.mimeData()) is not None:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self.set_drop_target(None)

    def dropEvent(self, e):
        uid = self._tab_under(e.position())
        pl = self._payload(e.mimeData())
        self.set_drop_target(None)
        if uid and pl is not None:
            e.acceptProposedAction()
            self.payload_dropped.emit(uid, pl)
        else:
            e.ignore()

    # ------------------------------------------------------------ zdarzenia
    def _emit_at(self, sig, i: int) -> None:
        uid = self.bar.tabData(i)
        if uid:
            sig.emit(uid)

    def _on_current(self, i: int) -> None:
        uid = self.bar.tabData(i) if i >= 0 else None
        if uid and uid != self._current:
            self._current = uid
            self.activated.emit(uid)

    def _on_menu(self, pos) -> None:
        i = self.bar.tabAt(pos)
        if i >= 0:
            self.menu_requested.emit(self.bar.tabData(i), self.bar.mapToGlobal(pos))

    # ------------------------------------------------------------ lista ▾
    def fill_list_menu(self, m: QMenu) -> QMenu:
        """Wszystkie sekwencje w grupach Filmy / Shortsy / Zagnieżdżone; ✓ – otwarte; klik – otwórz i przejdź."""
        m.clear()
        groups = (("film", tr("Filmy")), ("short", tr("Shortsy")), ("nested", tr("Zagnieżdżone")))
        for kind, title in groups:
            seqs = [s for s in self._seqs if seq_kind(s, self._nested) == kind]
            if not seqs:
                continue
            m.addSection(title)
            for s in seqs:
                label = s.name
                origin = s.origin if isinstance(getattr(s, "origin", None), dict) else None
                if kind == "short" and origin and origin.get("seq_name"):
                    label = tr("{name}  ·  z: {src}").format(name=s.name, src=origin["seq_name"])
                a = m.addAction(icon(KIND_ICON[kind]), label, lambda u=s.uid: self.activated.emit(u))
                a.setCheckable(True)
                a.setChecked(s.uid in self._open)
                a.setToolTip(seq_tip(s))
                a.setProperty("seq_uid", s.uid)
                if s.uid == self._current:
                    f = a.font()
                    f.setBold(True)
                    a.setFont(f)
        m.addSeparator()
        a = m.addAction(icon("phone"), tr("Otwórz wszystkie Shortsy"), self.open_shorts_requested.emit)
        a.setEnabled(any(seq_kind(s, self._nested) == "short" and s.uid not in self._open for s in self._seqs))
        a = m.addAction(icon("close"), tr("Zamknij wszystkie oprócz bieżącej"),
                        lambda: self._current and self.close_others_requested.emit(self._current))
        a.setEnabled(len(self._open) > 1)
        m.setToolTipsVisible(True)
        return m
