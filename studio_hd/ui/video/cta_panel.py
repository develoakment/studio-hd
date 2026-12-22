"""Zakładka „Social”: animowane CTA – Subskrybuj / Obserwuj z kursorem, karta kanału z awatarem, reakcje (like,
komentarz, udostępnij, zapisz, dzwonek) i pasek Like + Subskrybuj + Dzwonek.

Klik wstawia animację w miejscu głowicy, przeciągnięcie na oś – w miejscu upuszczenia (``ITEM_MIME``
„cta:<szablon>:<platforma>”). Miniatury pokazują profil z Ustawień → Social media, wybrany język napisów
i zapisane „domyślne” każdej animacji; po najechaniu kafelek odtwarza animację w pętli.
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QComboBox, QPushButton

from studio_hd.canvas.view import ITEM_MIME
from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.fx_browser import Tile, TilePanel
from studio_hd.ui.widgets import link_hint
from studio_hd.video import cta as C

THUMB_W, THUMB_H = 192, 108
HOVER_FPS = 20


def cta_thumbnail(template: str, platform: str, spec: dict | None, t: float | None = None) -> QImage:
    """Kafelek: klatka animacji na ciemnym tle (jak miniatury Tytułów)."""
    img = QImage(THUMB_W, THUMB_H, QImage.Format.Format_ARGB32_Premultiplied)
    bg = QLinearGradient(0, 0, THUMB_W, THUMB_H)
    bg.setColorAt(0, QColor("#2c3442"))
    bg.setColorAt(1, QColor("#14141a"))
    p = QPainter(img)
    p.fillRect(0, 0, THUMB_W, THUMB_H, bg)
    try:
        frame = C.thumbnail(spec or C.make_spec(template, platform), THUMB_W - 8, THUMB_H - 8, t)
        p.drawImage(4, 4, frame)
    except Exception:  # noqa: BLE001 – miniatura to tylko podpowiedź
        pass
    p.end()
    return img


class CtaTile(Tile):
    """Kafelek z animacją po najechaniu (panel prowadzi wspólny zegar)."""

    def __init__(self, panel: "CtaPanel", template: str, image: QImage, label: str):
        super().__init__(image, label, None, mime=ITEM_MIME)
        self.panel, self.template = panel, template

    def enterEvent(self, e):
        self.panel.hover(self)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.panel.hover(None)
        super().leaveEvent(e)


class CtaPanel(TilePanel):
    cta_chosen = Signal(str, str)            # szablon, platforma
    schedule_requested = Signal()            # „Co X minut…” – animacje rozłożone przez cały film
    place_requested = Signal()               # odnośnik do miejsc bazowych w Ustawieniach

    CATEGORIES = C.CATEGORIES

    def __init__(self, spec_fn=None, settings=None, parent=None):
        super().__init__(tr("Kliknij animację, aby wstawić ją w miejscu głowicy, albo przeciągnij ją na oś czasu. "
                            "Awatar, nazwę kanału i @handle ustawisz w Ustawieniach → Social media; teksty, kolory "
                            "i chwilę kliknięcia – we Właściwościach (zakładka Social), gdzie zapiszesz je też "
                            "jako domyślne na tym komputerze."), parent)
        self.place_info = link_hint(tr("Miejsce i rozmiar, w którym pojawia się każda animacja (osobno 16:9 i 9:16), "
                                       "ustawisz w {link}."), tr("Ustawienia → Social media → Miejsce bazowe"),
                                    self.place_requested.emit)
        self.body_layout.insertWidget(1, self.place_info)
        self.spec_fn = spec_fn or (lambda t, p, lang=None: C.make_spec(t, p, None, lang))
        self.settings = settings
        self._specs: dict[str, dict] = {}
        self.lang_box = QComboBox()
        for key, name in C.LANGS.items():
            self.lang_box.addItem(name, key)
        set_tip(self.lang_box, "Język animacji")
        self._sync_lang()
        self.lang_box.currentIndexChanged.connect(self._lang_changed)
        self.b_schedule = QPushButton(tr("Co X minut…"))
        set_tip(self.b_schedule, "Animacje social media co X minut")
        self.b_schedule.clicked.connect(self.schedule_requested.emit)
        self.platform_box = QComboBox()
        for key, plat in C.PLATFORMS.items():
            self.platform_box.addItem(plat.label, key)
        set_tip(self.platform_box, "Platforma animacji")
        last = str(settings.value("video/cta_platform", C.DEFAULT_PLATFORM) or "") if settings is not None else ""
        self.platform_box.setCurrentIndex(max(0, self.platform_box.findData(last)))
        self.platform_box.currentIndexChanged.connect(self._platform_changed)
        self.buttons: dict[str, CtaTile] = {}
        for tid, tpl in C.TEMPLATES.items():
            b = CtaTile(self, tid, QImage(THUMB_W, THUMB_H, QImage.Format.Format_ARGB32_Premultiplied), tr(tpl.label))
            set_tip(b, "Animacja: " + tpl.label)
            b.clicked.connect(lambda _c=False, tid=tid: self.cta_chosen.emit(tid, self.platform()))
            self.buttons[tid] = b
            self.add_tile(b, tpl.category, tr(tpl.label))
        self._hover_tile: CtaTile | None = None
        self._hover_t = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / HOVER_FPS))
        self._timer.timeout.connect(self._tick)
        self.refresh()

    # ------------------------------------------------------------ platforma i miniatury
    def platform(self) -> str:
        return str(self.platform_box.currentData() or C.DEFAULT_PLATFORM)

    def set_platform(self, key: str) -> None:
        i = self.platform_box.findData(key)
        if i >= 0:
            self.platform_box.setCurrentIndex(i)

    def lang(self) -> str:
        return str(self.lang_box.currentData() or C.default_lang())

    def set_lang(self, key: str) -> None:
        i = self.lang_box.findData(key)
        if i >= 0:
            self.lang_box.setCurrentIndex(i)

    def _sync_lang(self) -> None:
        """Język z Ustawień (social/lang) – wspólny z Ustawieniami → Social media."""
        cur = C.current_lang(self.settings)
        if self.lang_box.currentData() != cur:
            self.lang_box.blockSignals(True)
            self.lang_box.setCurrentIndex(max(0, self.lang_box.findData(cur)))
            self.lang_box.blockSignals(False)

    def _lang_changed(self, _i: int) -> None:
        if self.settings is not None:
            self.settings.setValue("social/lang", self.lang())
        self.refresh()

    def bar_widgets(self):
        return [self.platform_box, self.lang_box, self.b_schedule]

    def _platform_changed(self, _i: int) -> None:
        if self.settings is not None:
            self.settings.setValue("video/cta_platform", self.platform())
        self.refresh()

    def refresh(self) -> None:
        """Miniatury od nowa (zmiana platformy albo profilu w Ustawieniach)."""
        self._sync_lang()
        plat, lang = self.platform(), self.lang()
        self._specs = {}
        for tid, b in self.buttons.items():
            b.payload = f"cta:{tid}:{plat}".encode("utf-8")
            self._specs[tid] = spec = self.spec_fn(tid, plat, lang)
            img = cta_thumbnail(tid, plat, spec)
            b.image = img
            b.setIcon(QIcon(QPixmap.fromImage(img)))

    # ------------------------------------------------------------ animacja po najechaniu
    def hover(self, tile: CtaTile | None) -> None:
        if tile is self._hover_tile:
            return
        old = self._hover_tile
        self._hover_tile = tile
        if old is not None:                       # kafelek wraca do miniatury
            old.setIcon(QIcon(QPixmap.fromImage(old.image)))
        if tile is None:
            self._timer.stop()
            return
        self._hover_t = 0.0
        self._timer.start()
        self._tick()

    def _tick(self) -> None:
        tile = self._hover_tile
        if tile is None or not tile.isVisible():
            self._timer.stop()
            return
        tpl = C.TEMPLATES[tile.template]
        img = cta_thumbnail(tile.template, self.platform(), self._specs.get(tile.template), self._hover_t)
        tile.setIcon(QIcon(QPixmap.fromImage(img)))
        self._hover_t += 1.0 / HOVER_FPS
        if self._hover_t > tpl.dur + 0.4:         # krótka pauza i od początku
            self._hover_t = 0.0
