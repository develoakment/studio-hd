"""Panel „Właściwości” klipu – od etapu 16 zakładki jak w Filmorze: Tekst, Wideo, Efekty, Dźwięk, Kolor, Animacja,
Prędkość (Przejście – jako jedyna, gdy na osi zaznaczono przejście). Każda zakładka to strona (``Page``) z
``applies_to`` / ``load`` / ``refresh_time`` / ``reset``; widoczne są tylko te, które pasują do zaznaczenia, a ostatnio
wybrana zakładka jest pamiętana (``video/props_tab``).

Zmiany w polach liczbowych łączą się w jeden wpis cofania (strzałki, kółko myszy w polu z fokusem). Klatki kluczowe
(jak w Camtasii): przycisk ◆ przy właściwości dodaje / usuwa klatkę w miejscu głowicy, strzałki przeskakują do
poprzedniej / następnej. Gdy właściwość ma klatki, każda zmiana w panelu i na podglądzie tworzy albo aktualizuje
klatkę w głowicy (auto-klucz); bez klatek zmienia się wartość stała.

Para obraz + dźwięk (jedno wstawienie): zakładki obrazu edytują klip wideo, zakładka Dźwięk – jego klipy dźwięku.
„Resetuj” (stopka strony Właściwości) przywraca wartości domyślne tylko bieżącej zakładki, jednym krokiem cofania."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QStackedWidget,
                               QTabBar, QToolButton, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.fx_browser import FlowLayout, title_thumbnail
from studio_hd.ui.video.fx_inspector import ColorTab, FxTab, TransitionTab
from studio_hd.ui.video.prop_form import (Ctx, DbControl, FrameSpin, LevelMeter, Page, PanDial, PropForm,
                                          SpeedSlider, hint,
                                          spin)
from studio_hd.ui.video.color_pick import PickButton
from studio_hd.ui.video.visuals import default_anim, set_default_anim
from studio_hd.ui.widgets import ColorButton, SliderSpin
from studio_hd.video import audiofx as AFX
from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video import presets as P
from studio_hd.video import script as SC
from studio_hd.video import timemap as TM
from studio_hd.video import vfx as VFX
from studio_hd.video.elements import single_text, with_text
from studio_hd.video.timeline import frame_ticks, s_to_ticks, ticks_to_s
from studio_hd.video.transform import (MASKS, VISUAL_DEFAULTS, clip_opacity, clip_rect, clip_rot, crop_of,
                                       cropped_size, fit_clip, is_element, is_visual, normalized_crop,
                                       scaled_about_center, vprop)

KF_ON = "#ffd43b"
ORDER = ("cta", "text", "video", "fx", "audio", "color", "anim", "speed", "trans")
# etykiety zakładek (tłumaczone w locie – tabela w ``tests/test_i18n.ui_tables``)
TAB_LABELS = {"cta": "Social", "text": "Tekst", "video": "Wideo", "fx": "Efekty", "audio": "Dźwięk", "color": "Kolor",
              "anim": "Animacja", "speed": "Prędkość", "trans": "Przejście"}
TAB_ICONS = {"text": "text", "video": "image", "audio": "volume", "trans": "layers"}
# nazwy właściwości z klatkami kluczowymi (lista w zakładce Animacja)
KF_LABELS = {"rect": "Położenie i skala", "rot": "Obrót", "opacity": "Krycie", "crop": "Kadr", "volume": "Głośność"}
VIDEO_KF = ("rect", "rot", "opacity", "crop")


def _hbox(*items, stretch: bool = False) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    for it in items:
        if isinstance(it, QHBoxLayout):
            row.addLayout(it)
        else:
            row.addWidget(it)
    if stretch:
        row.addStretch(1)
    return row


class _KfMixin:
    """Przyciski ◆ / ‹ / › klatek kluczowych przy polu (wspólne dla Wideo i Dźwięku)."""

    def _kf_row(self, key: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(1)
        row.setContentsMargins(0, 0, 0, 0)
        prev, add, nxt = QToolButton(), QToolButton(), QToolButton()
        prev.setIcon(icon("chevron_left"))
        add.setIcon(icon("diamond"))
        nxt.setIcon(icon("chevron_right"))
        add.setCheckable(True)
        set_tip(prev, "Poprzednia klatka kluczowa")
        set_tip(add, "Klatka kluczowa")
        set_tip(nxt, "Następna klatka kluczowa")
        prev.clicked.connect(lambda: self._jump_kf(key, -1))
        nxt.clicked.connect(lambda: self._jump_kf(key, 1))
        add.clicked.connect(lambda: self._toggle_kf(key))
        for b in (prev, add, nxt):
            b.setAutoRaise(True)
            row.addWidget(b)
        self.kf_btns[key] = (prev, add, nxt)
        return row

    def _kf_target(self, key: str):
        return self.clip(), [self.ins.uid] if self.ins.uid else []

    def _value(self, c, key: str):
        seq, pool, t = self.ws.seq, self.ws.doc.pool, c.start + self._trel(c)
        if key == "volume":
            return float(KF.value_at(c, "volume", t - c.start, float(c.props.get("volume", 1.0))))
        if key == "rect":
            return clip_rect(seq, c, pool, t)
        if key == "rot":
            return clip_rot(c, t)
        if key == "opacity":
            return clip_opacity(c, t)
        return crop_of(c, t)

    def _kf_state(self, c, key: str) -> None:
        prev, add, nxt = self.kf_btns[key]
        rel, tol = self._trel(c), self._tol()
        times = [int(e[0]) for e in KF.kf_list(c, key)]
        on = KF.kf_index(c, key, rel, tol) is not None
        add.setChecked(on)
        add.setIcon(icon("diamond", KF_ON) if on else icon("diamond"))
        prev.setEnabled(any(x < rel - tol and x >= 0 for x in times))
        nxt.setEnabled(any(x > rel + tol and x < c.duration for x in times))

    def _toggle_kf(self, key: str) -> None:
        c, uids = self._kf_target(key)
        if c is None:
            return
        rel, tol = self._trel(c), self._tol()
        exists = KF.kf_index(c, key, rel, tol) is not None
        value = self._value(c, key)

        def fn():
            for u in uids:
                k = edit.find_clip(self.ws.seq, u)[1]
                if k is None:
                    continue
                if exists:
                    KF.remove_kf(k, rel, (key,), tol)
                else:
                    if not KF.has_kf(k, key):      # pierwsza klatka: wartość stała staje się animowana
                        k.props[key] = value
                    KF.set_kf(k, key, rel, value, tol=tol)
        self.ws.doc.edit(tr("Usuń klatkę kluczową") if exists else tr("Dodaj klatkę kluczową"), fn)

    def _jump_kf(self, key: str, direction: int) -> None:
        c, _uids = self._kf_target(key)
        if c is None:
            return
        rel, tol = self._trel(c), self._tol()
        times = [int(e[0]) for e in KF.kf_list(c, key) if 0 <= int(e[0]) < c.duration]
        cand = [x for x in times if (x > rel + tol if direction > 0 else x < rel - tol)]
        if cand:
            self.ws.seek(c.start + (min(cand) if direction > 0 else max(cand)))


# ================================================================ Tekst

class TextTab(Page):
    key, label = "text", "Tekst"
    can_reset = False

    def __init__(self, ins, parent=None):
        super().__init__(ins, parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        f = self.form = PropForm(columns=1)
        lay.addWidget(f)
        f.section(tr("Napis"))
        self.text = QPlainTextEdit()
        self.text.setMinimumHeight(90)
        self.text.setMaximumHeight(150)
        set_tip(self.text, "Treść napisu")
        self._text_timer = QTimer(self)
        self._text_timer.setSingleShot(True)
        self._text_timer.setInterval(350)
        self._text_timer.timeout.connect(self._apply_text)
        self.text.textChanged.connect(lambda: None if self._loading else self._text_timer.start())
        f.row(tr("Treść"), self.text)
        self.style = QComboBox()
        set_tip(self.style, "Styl napisu")
        self.style.activated.connect(self._apply_style)
        f.row(tr("Styl"), self.style)
        self.text_color = ColorButton("#ffffff")
        set_tip(self.text_color, "Kolor napisu")
        self.text_color.color_changed.connect(self._apply_text_color)
        self.pick_color = PickButton(self.ws, self._pick_text_color)
        f.row(tr("Kolor"), _hbox(self.text_color, self.pick_color, stretch=True))
        self.script_style = QComboBox()                   # napis scenariusza (etap 24)
        set_tip(self.script_style, "Styl scenariusza")
        self.script_style.activated.connect(self._apply_script_style)
        self._script_row = f.row(tr("Styl scenariusza"), self.script_style)
        f.row("", hint(tr("Położenie, skalę i obrót napisu zmienisz w zakładce Wideo albo uchwytami na podglądzie; "
                          "dwuklik na napisie na podglądzie też otwiera tę zakładkę.")))
        f.end()

    def applies_to(self, ctx) -> bool:
        c = ctx.visual
        return c is not None and ctx.trans is None and is_element(c) and \
            single_text(c.props.get("element") or {}) is not None

    def load(self, ctx) -> None:
        txt = single_text(ctx.visual.props.get("element") or {})
        self._loading = True
        try:
            if self.text.toPlainText() != txt["props"].get("text", "") and not self.text.hasFocus():
                self.text.setPlainText(txt["props"].get("text", ""))
            self.text_color.set_color(txt["props"].get("color", "#ffffff"))
            self._fill_styles()
            self._fill_script_styles(ctx.visual)
        finally:
            self._loading = False

    def _fill_styles(self) -> None:
        from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
        names = list(BUILTIN_TEXT_STYLES)
        lib = getattr(self.ws, "lib", None)
        if lib is not None:
            names += [a.name for a in lib.search(kind="textstyle")]
        if [self.style.itemText(i) for i in range(1, self.style.count())] != names:
            self.style.clear()
            self.style.addItem(tr("Zmień styl…"))
            for n in names:
                self.style.addItem(n)
        self.style.setCurrentIndex(0)

    def _fill_script_styles(self, c) -> None:
        from studio_hd.ui.video.script_window import style_icon
        on = SC.is_script(c)
        self.script_style.clear()
        if on:
            for st in SC.styles_of(self.ws.seq):
                self.script_style.addItem(style_icon(st), st.get("name", ""), st["id"])
            self.script_style.addItem(tr("Zwykły napis (poza scenariuszem)"), "")
            i = self.script_style.findData(SC.style(self.ws.seq, SC.style_id(c))["id"])
            self.script_style.setCurrentIndex(max(0, i))
        else:
            self.script_style.addItem(tr("— (zwykły napis)"), None)
            for st in SC.styles_of(self.ws.seq):
                self.script_style.addItem(style_icon(st), tr("Zmień w napis: {name}").format(name=st.get("name", "")),
                                          st["id"])

    def _apply_script_style(self, i: int) -> None:
        sid = self.script_style.itemData(i)
        if sid is None:
            return

        def fn(c):
            if sid == "":
                c.props.pop("script", None)
            elif SC.style_id(c) != sid:
                SC.restyle(self.ws.seq, c, SC.style(self.ws.seq, sid))
        self._edit("script", fn, "Styl scenariusza", merge=False)

    def focus_text(self) -> None:
        self.text.setFocus()
        self.text.selectAll()

    def _replace_element(self, key: str, make, text: str = "Właściwości klipu", merge: bool = True) -> None:
        def fn(c):
            # skala elementu zostaje, środek też (napis scenariusza – krawędź ze stylu, etap 24)
            new = make(c.props.get("element") or {})
            SC.replace_element(self.ws.seq, self.ws.doc.pool, c, new)
            if key == "text":
                SC.mark_edited(c)                         # etap 28: ręczna poprawka napisu z głosu zostaje
                txt = single_text(new)
                c.name = (txt["props"]["text"].replace("\n", " ")[:40] if txt else c.name)
        self._edit(key, fn, text, merge)

    def _apply_text(self) -> None:
        text = self.text.toPlainText()
        self._replace_element("text", lambda d: with_text(d, text=text))

    def _apply_text_color(self, color: str) -> None:
        self._replace_element("color", lambda d: with_text(d, props={"color": color, "color_grad": None,
                                                                      "fill_type": "solid"}))

    def _pick_text_color(self, color: str) -> None:
        """Kolor napisu z pipety (etap 21) – osobny krok cofania."""
        self.text_color.set_color(color)
        self._replace_element("color", lambda d: with_text(d, props={"color": color, "color_grad": None,
                                                                      "fill_type": "solid"}),
                              "Kolor z podglądu", merge=False)

    def _apply_style(self, i: int) -> None:
        if i <= 0:
            return
        from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
        name = self.style.itemText(i)
        style = BUILTIN_TEXT_STYLES.get(name)
        if style is None and getattr(self.ws, "lib", None) is not None:
            a = next((a for a in self.ws.lib.search(kind="textstyle") if a.name == name), None)
            style = (a.json or {}) if a is not None else None
        if style:
            self._replace_element("style", lambda d: with_text(d, style=style))
        self.style.setCurrentIndex(0)


# ================================================================ Wideo

class VideoTab(_KfMixin, Page):
    key, label = "video", "Wideo"
    LOOK_KEYS = tuple(VISUAL_DEFAULTS) + ("dim",)

    def __init__(self, ins, parent=None):
        super().__init__(ins, parent)
        self.kf_btns: dict[str, tuple] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        f = self.form = PropForm(columns=2)
        lay.addWidget(f)
        # ---- przekształcenie
        f.section(tr("Przekształcenie"), "pos")
        self.scale = SliderSpin(1, 400, 1, 0, " %")
        set_tip(self.scale.spin, "Skala klipu")
        set_tip(self.scale.slider, "Skala klipu")
        f.row(tr("Skala"), self.scale)
        self.x = spin(-20000, 20000, 1, 0, " px")
        self.y = spin(-20000, 20000, 1, 0, " px")
        self.x.setMaximumWidth(160)
        self.y.setMaximumWidth(160)
        set_tip(self.x, "Środek klipu w poziomie")
        set_tip(self.y, "Środek klipu w pionie")
        f.row2(tr("Pozycja X"), _hbox(self.x, stretch=True), tr("Y"), _hbox(self.y, self._kf_row("rect")))
        self.rot = SliderSpin(-180, 180, 1, 1, "°")
        set_tip(self.rot.spin, "Obrót klipu")
        set_tip(self.rot.slider, "Obrót klipu")
        self.rot.layout().addLayout(self._kf_row("rot"))
        f.row(tr("Obrót"), self.rot)
        self.opacity = SliderSpin(0, 100, 1, 0, " %")
        set_tip(self.opacity.spin, "Krycie klipu")
        set_tip(self.opacity.slider, "Krycie klipu")
        self.opacity.layout().addLayout(self._kf_row("opacity"))
        f.row(tr("Krycie"), self.opacity)
        self.b_fit = QPushButton(icon("fit"), tr("Dopasuj"))
        self.b_fill = QPushButton(tr("Wypełnij"))
        self.b_center = QPushButton(tr("Na środek"))
        self.b_reset = QPushButton(tr("Resetuj położenie"))
        for b, tip, fn in ((self.b_fit, "Dopasuj do kadru", lambda: self._fit("fit")),
                           (self.b_fill, "Wypełnij kadr", lambda: self._fit("fill")),
                           (self.b_center, "Wyśrodkuj klip", self._center),
                           (self.b_reset, "Resetuj położenie", lambda: self._fit("reset"))):
            set_tip(b, tip)
            b.clicked.connect(fn)
        f.row("", _hbox(self.b_fit, self.b_fill, self.b_center, self.b_reset, stretch=True))
        # ---- kadrowanie
        f.section(tr("Kadrowanie"), "crop")
        self.crop = []
        for label, tip in (("Lewo", "Kadr z lewej"), ("Góra", "Kadr od góry"), ("Prawo", "Kadr z prawej"),
                           ("Dół", "Kadr od dołu")):
            s = spin(0, 98, 0.5, 1, " %")
            s.setMaximumWidth(160)
            set_tip(s, tip)
            s.valueChanged.connect(lambda _v, i=len(self.crop): self._apply_crop(i))
            self.crop.append(s)
        f.row2(tr("Lewo"), _hbox(self.crop[0], stretch=True), tr("Prawo"), _hbox(self.crop[2], stretch=True))
        f.row2(tr("Góra"), _hbox(self.crop[1], stretch=True), tr("Dół"), _hbox(self.crop[3], self._kf_row("crop"),
                                                                              stretch=True))
        self.b_facecam = QPushButton(icon("image"), tr("Zaznacz kamerkę w nagraniu…"))
        set_tip(self.b_facecam, "Zaznacz kamerkę w nagraniu")
        self.b_facecam.clicked.connect(self._facecam)
        self.b_zoom = QPushButton(icon("zoom_region"), tr("Zoom na fragment…"))
        set_tip(self.b_zoom, "Zoom na fragment")
        self.b_zoom.clicked.connect(lambda: self.ws.zoom_region())
        f.row("", _hbox(self.b_facecam, self.b_zoom, stretch=True))
        f.row("", hint(tr("Kadr zmienisz też na podglądzie: Alt + uchwyt.")))
        # ---- wygląd
        f.section(tr("Wygląd"), "look")
        self.mask = QComboBox()
        for k, label in MASKS.items():
            self.mask.addItem(tr(label), k)
        set_tip(self.mask, "Kształt klipu")
        self.mask.currentIndexChanged.connect(lambda _i: self._set("mask", self.mask.currentData()))
        self.radius = spin(0, 2000, 2, 0, " px")
        set_tip(self.radius, "Zaokrąglenie rogów")
        self.radius.valueChanged.connect(lambda v: self._set("radius", v))
        f.row2(tr("Maska"), self.mask, tr("Zaokrąglenie"), self.radius)
        self.border = spin(0, 200, 1, 0, " px")
        set_tip(self.border, "Grubość obrysu")
        self.border.valueChanged.connect(lambda v: self._set("border_width", v))
        self.border_color = ColorButton("#ffffff")
        set_tip(self.border_color, "Kolor obrysu")
        self.border_color.color_changed.connect(lambda c: self._set("border_color", c))
        self.pick_border = PickButton(self.ws, lambda col: self._pick("border_color", self.border_color, col))
        f.row2(tr("Obrys"), self.border, tr("Kolor"), _hbox(self.border_color, self.pick_border, stretch=True))
        self.shadow = QCheckBox(tr("Cień"))
        set_tip(self.shadow, "Cień klipu")
        self.shadow.toggled.connect(lambda on: self._set("shadow", on))
        self.shadow_blur = spin(0, 200, 1, 0, " px")
        set_tip(self.shadow_blur, "Rozmycie cienia")
        self.shadow_blur.valueChanged.connect(lambda v: self._set("shadow_blur", v))
        self.shadow_op = spin(0, 100, 5, 0, " %")
        set_tip(self.shadow_op, "Krycie cienia")
        self.shadow_op.valueChanged.connect(lambda v: self._set("shadow_opacity", v))
        f.row2(tr("Cień"), _hbox(self.shadow, self.shadow_blur), tr("Krycie"), self.shadow_op)
        self.shadow_color = ColorButton("#000000")
        set_tip(self.shadow_color, "Kolor cienia")
        self.shadow_color.color_changed.connect(lambda c: self._set("shadow_color", c))
        self.pick_shadow = PickButton(self.ws, lambda col: self._pick("shadow_color", self.shadow_color, col))
        f.row(tr("Kolor cienia"), _hbox(self.shadow_color, self.pick_shadow, stretch=True))
        self.dim = SliderSpin(0, 100, 1, 0, " %")
        set_tip(self.dim.spin, "Przyciemnienie klipu")
        set_tip(self.dim.slider, "Przyciemnienie klipu")
        self.dim.value_changed.connect(lambda v: self._edit("dim", lambda c: c.props.__setitem__("dim", round(v, 1))
                                                            if v > 0 else c.props.pop("dim", None)))
        f.row(tr("Przyciemnienie"), self.dim)
        self.b_blur_bg = QPushButton(icon("layers"), tr("Rozmyte tło pod klipem"))
        set_tip(self.b_blur_bg, "Rozmyte tło pod klipem")
        self.b_blur_bg.clicked.connect(lambda: self.ws.add_blur_background())
        f.row("", _hbox(self.b_blur_bg, stretch=True))
        f.end()
        self.x.valueChanged.connect(lambda _v: self._apply_pos())
        self.y.valueChanged.connect(lambda _v: self._apply_pos())
        self.scale.value_changed.connect(self._apply_scale)
        self.rot.value_changed.connect(lambda v: self._set_timed("rot", v))
        self.opacity.value_changed.connect(lambda v: self._set_timed("opacity", v))

    def load(self, ctx) -> None:
        c = ctx.visual
        el = is_element(c)
        self.form.show_section("crop", not el)
        self.form.show_section("look", not el)
        self._loading = True
        try:
            self.dim.set_value(float(c.props.get("dim", 0) or 0))
            self._load_timed(c)
            self.mask.setCurrentIndex(max(0, self.mask.findData(vprop(c, "mask"))))
            self.radius.setValue(float(vprop(c, "radius")))
            self.radius.setEnabled(vprop(c, "mask") == "rounded")
            self.border.setValue(float(vprop(c, "border_width")))
            self.border_color.set_color(str(vprop(c, "border_color")))
            self.shadow.setChecked(bool(vprop(c, "shadow")))
            self.shadow_blur.setValue(float(vprop(c, "shadow_blur")))
            self.shadow_op.setValue(float(vprop(c, "shadow_opacity")))
            self.shadow_blur.setEnabled(bool(vprop(c, "shadow")))
            self.shadow_op.setEnabled(bool(vprop(c, "shadow")))
            self.shadow_color.set_color(str(vprop(c, "shadow_color")))
            for w in (self.shadow_color, self.pick_shadow):
                w.setEnabled(bool(vprop(c, "shadow")))
            self.b_facecam.setEnabled(not c.nested)
        finally:
            self._loading = False

    def _load_timed(self, c) -> None:
        """Wartości zależne od czasu (klatki kluczowe) w chwili głowicy."""
        seq, pool = self.ws.seq, self.ws.doc.pool
        t = c.start + self._trel(c)
        r = clip_rect(seq, c, pool, t)
        self.x.setValue(r[0] + r[2] / 2)
        self.y.setValue(r[1] + r[3] / 2)
        nat_w, _nh = cropped_size(c, pool)
        self.scale.set_value(round(100 * r[2] / nat_w, 1))
        self.rot.set_value(clip_rot(c, t))
        self.opacity.set_value(clip_opacity(c, t))
        for s, v in zip(self.crop, crop_of(c, t)):
            s.setValue(float(v) * 100)
        for key in self.kf_btns:
            self._kf_state(c, key)

    def refresh_time(self) -> None:
        c = self.clip()
        if c is None or not KF.has_kf(c):
            return
        if any(w.hasFocus() for w in (self.x, self.y, self.scale.spin, self.rot.spin, self.opacity.spin, *self.crop)):
            return
        self._loading = True
        try:
            self._load_timed(c)
        finally:
            self._loading = False

    def reset_clip(self, c) -> None:
        fit_clip(self.ws.seq, c, self.ws.doc.pool, "reset")      # rect / rot / crop i ich klatki
        for k in VIDEO_KF:
            KF.clear_kf(c, k)
        for k in self.LOOK_KEYS:
            c.props.pop(k, None)

    # -- zapis
    def _set(self, key: str, value) -> None:
        if isinstance(value, float):
            value = round(value, 3)
        self._edit(key, lambda c: c.props.__setitem__(key, value))

    def _pick(self, key: str, button: ColorButton, color: str) -> None:
        """Kolor z pipety (etap 21) – osobny krok cofania."""
        button.set_color(color)
        self._edit(key, lambda c: c.props.__setitem__(key, color), "Kolor z podglądu", merge=False)

    def _set_timed(self, key: str, value: float) -> None:
        """Obrót / krycie: auto-klucz w głowicy albo wartość stała."""
        def fn(c):
            KF.apply_value(c, key, round(float(value), 3), self._trel(c), self._tol())
        self._edit(key, fn)

    def _apply_pos(self) -> None:
        cx, cy = self.x.value(), self.y.value()

        def fn(c):
            r = self._value(c, "rect")
            KF.apply_value(c, "rect", [cx - r[2] / 2, cy - r[3] / 2, r[2], r[3]], self._trel(c), self._tol())
        self._edit("pos", fn)

    def _apply_scale(self, pct: float) -> None:
        def fn(c):
            r = self._value(c, "rect")
            nat_w, _nh = cropped_size(c, self.ws.doc.pool)
            KF.apply_value(c, "rect", scaled_about_center(r, (pct / 100 * nat_w) / r[2]), self._trel(c),
                           self._tol())
        self._edit("scale", fn)

    def _apply_crop(self, _i: int) -> None:
        vals = normalized_crop([s.value() / 100 for s in self.crop])

        def fn(c):
            if KF.has_kf(c, "crop"):                 # kadr animowany (np. zoom): prostokąt zostaje
                KF.apply_value(c, "crop", vals, self._trel(c), self._tol())
                return
            # kadr zmienia proporcje: prostokąt zachowuje środek i szerokość, wysokość wynika z nowego kadru
            r = clip_rect(self.ws.seq, c, self.ws.doc.pool)
            old_w, _ = cropped_size(c, self.ws.doc.pool)
            c.props["crop"] = vals
            new_w, new_h = cropped_size(c, self.ws.doc.pool)
            s = r[2] / old_w
            cx, cy = r[0] + r[2] / 2, r[1] + r[3] / 2
            c.props["rect"] = [cx - new_w * s / 2, cy - new_h * s / 2, new_w * s, new_h * s]
        self._edit("crop", fn)

    def _fit(self, mode: str) -> None:
        uid = self.ins.uid
        if uid is None:
            return
        self.ws.doc.edit(tr("Dopasuj klip"), lambda: fit_clip(self.ws.seq, edit.find_clip(self.ws.seq, uid)[1],
                                                              self.ws.doc.pool, mode))

    def _center(self) -> None:
        seq = self.ws.seq

        def fn(c):
            r = self._value(c, "rect")
            KF.apply_value(c, "rect", [(seq.width - r[2]) / 2, (seq.height - r[3]) / 2, r[2], r[3]],
                           self._trel(c), self._tol())
        self._edit("center", fn)

    def _facecam(self) -> None:
        c = self.clip()
        if c is not None and not is_element(c) and not c.nested:
            self.ins.facecam_requested.emit(c.media)


# ================================================================ Dźwięk

class AudioTab(_KfMixin, Page):
    key, label = "audio", "Dźwięk"
    KEYS = ("volume", "pan", "fade_in", "fade_out", "denoise", "gain_norm", "muted")
    DENOISE_DEFAULT = 50

    def __init__(self, ins, parent=None):
        super().__init__(ins, parent)
        self.kf_btns: dict[str, tuple] = {}
        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 8, 4, 8)
        outer.setSpacing(6)
        # ---- lewa kolumna: panorama, wskaźnik poziomu, głośność w dB
        left = QVBoxLayout()
        left.setSpacing(4)
        cap = QLabel(tr("Panorama"))
        cap.setObjectName("Dim")
        left.addWidget(cap, 0, Qt.AlignmentFlag.AlignHCenter)
        self.pan = PanDial()
        set_tip(self.pan.dial, "Panorama")
        set_tip(self.pan.spin, "Panorama")
        self.pan.value_changed.connect(lambda v: self._edit_audio("pan", lambda c: c.props.__setitem__(
            "pan", round(v / 100, 3)) if abs(v) > 0.01 else c.props.pop("pan", None)))
        left.addWidget(self.pan, 0, Qt.AlignmentFlag.AlignHCenter)
        self.meter = LevelMeter()
        set_tip(self.meter, "Poziom ścieżki")
        left.addWidget(self.meter, 1, Qt.AlignmentFlag.AlignHCenter)
        self.volume = DbControl(self)
        set_tip(self.volume.spin, "Głośność klipu")
        set_tip(self.volume.slider, "Głośność klipu")
        self.volume.value_changed.connect(self._apply_volume)
        left.addWidget(self.volume.spin, 0, Qt.AlignmentFlag.AlignHCenter)
        self.track_label = QLabel()
        self.track_label.setObjectName("Dim")
        left.addWidget(self.track_label, 0, Qt.AlignmentFlag.AlignHCenter)
        box = QWidget()
        box.setLayout(left)
        box.setFixedWidth(120)
        outer.addWidget(box)
        # ---- formularz
        f = self.form = PropForm(columns=1)
        outer.addWidget(f, 1)
        f.section(tr("Dźwięk"))
        self.fade_in = SliderSpin(0, 10, 0.05, 2, " s")
        self.fade_out = SliderSpin(0, 10, 0.05, 2, " s")
        for w, tip in ((self.fade_in, "Wejście dźwięku"), (self.fade_out, "Wyjście dźwięku")):
            set_tip(w.spin, tip)
            set_tip(w.slider, tip)
        self.fade_in.value_changed.connect(lambda v: self._apply_fade(v, None))
        self.fade_out.value_changed.connect(lambda v: self._apply_fade(None, v))
        f.row(tr("Wejście"), self.fade_in)
        f.row(tr("Wyjście"), self.fade_out)
        f.row(tr("Głośność"), _hbox(self.volume.slider, self._kf_row("volume")))
        # ---- ściszanie pod głosem (cała ścieżka)
        self.music = QCheckBox(tr("Ściszaj pod głosem (muzyka)"))
        set_tip(self.music, "Ścieżka z muzyką")
        self.music.toggled.connect(lambda on: self._set_track_flag("music", on))
        self.voice = QCheckBox(tr("Ścieżka z głosem"))
        set_tip(self.voice, "Ścieżka z głosem")
        self.voice.toggled.connect(lambda on: self._set_track_flag("voice", on))
        f.row(tr("Ściszanie"), _hbox(self.music, self.voice, stretch=True))
        self.duck_hint = hint("")
        f.row("", self.duck_hint)
        # ---- normalizacja
        self.norm = QCheckBox(tr("Normalizacja głośności (−14 LUFS)"))
        set_tip(self.norm, "Normalizuj klip")
        self.norm.toggled.connect(self._toggle_norm)
        self.norm_label = QLabel()
        self.norm_label.setObjectName("Dim")
        f.row(tr("Głośność auto"), _hbox(self.norm, self.norm_label, stretch=True))
        # ---- odszumianie
        self.dn_on = QCheckBox(tr("Odszumianie"))
        set_tip(self.dn_on, "Odszumianie")
        self.dn_on.toggled.connect(self._toggle_denoise)
        self.denoise = SliderSpin(1, 100, 1, 0, " %")
        self.denoise.spin.setMaximum(100)
        set_tip(self.denoise.spin, "Siła odszumiania")
        set_tip(self.denoise.slider, "Siła odszumiania")
        self.denoise.slider.setMinimumWidth(80)
        self.denoise.value_changed.connect(self._apply_denoise)
        weak, strong = QLabel(tr("słabe")), QLabel(tr("mocne"))
        for lab in (weak, strong):
            lab.setObjectName("Dim")
        self.denoise.layout().insertWidget(0, weak)
        self.denoise.layout().insertWidget(2, strong)
        f.row(tr("Szum tła"), _hbox(self.dn_on, self.denoise))
        self.dn_bar = QProgressBar()
        self.dn_bar.setRange(0, 1000)
        self.dn_bar.setTextVisible(True)
        self.dn_bar.setFormat(tr("Odszumianie w tle… %p%"))
        self.dn_bar.setMaximumHeight(14)
        self.dn_bar.setVisible(False)
        f.row("", self.dn_bar)
        # ---- wyciszenie, odłączenie
        self.mute = QCheckBox(tr("Wycisz dźwięk"))
        set_tip(self.mute, "Wycisz dźwięk klipu")
        self.mute.toggled.connect(lambda on: None if self._loading else self.ws.set_clip_muted(on))
        self.b_unlink = QPushButton(icon("link_off"), tr("Odłącz od obrazu"))
        set_tip(self.b_unlink, "Odłącz dźwięk od obrazu")
        self.b_unlink.clicked.connect(lambda: self.ws.unlink_clips())
        f.row("", _hbox(self.mute, self.b_unlink, stretch=True))
        f.end()

    def applies_to(self, ctx) -> bool:
        return bool(ctx.audio) and ctx.trans is None

    def reset_uids(self) -> list[str]:
        return list(self.ins.audio_uids)

    def reset_clip(self, c) -> None:
        for k in self.KEYS:
            c.props.pop(k, None)
        KF.clear_kf(c, "volume")

    def _kf_target(self, key: str):
        return self.ins.audio_clip(), list(self.ins.audio_uids)

    def audio_track(self):
        a = self.ins.audio_clip()
        return edit.find_clip(self.ws.seq, a.uid)[0] if a is not None else None

    def load(self, ctx) -> None:
        audio = ctx.audio
        a = audio[0]
        self._loading = True
        try:
            self._load_timed(a)
            self.pan.set_value(round(float(a.props.get("pan", 0.0) or 0.0) * 100))
            fi, fo = AFX.fade_ticks(a)
            self.fade_in.set_value(ticks_to_s(fi))
            self.fade_out.set_value(ticks_to_s(fo))
            dn = float(a.props.get("denoise", 0) or 0)
            self.dn_on.setChecked(dn > 0)
            self.denoise.set_value(round(dn * 100) if dn > 0 else self.DENOISE_DEFAULT)
            g = float(a.props.get("gain_norm", 0.0) or 0.0)
            self.norm.setChecked(bool(g))
            self.norm_label.setText(tr("korekta {g}").format(g=AFX.format_db(AFX.db_to_gain(g))) if g else "")
            self.mute.setChecked(all(x.props.get("muted") for x in audio))
            self.b_unlink.setEnabled(any(x.link for x in audio))
            track = self.audio_track()
            if track is not None:
                from studio_hd.ui.video.timeline_view import track_label
                name = track_label(self.ws.seq, track)
                self.track_label.setText(name)
                self.music.setChecked(bool(track.music))
                self.voice.setChecked(bool(track.voice))
                self.music.setEnabled(not track.locked)
                self.voice.setEnabled(not track.locked)
                self.duck_hint.setText(tr("Dotyczy całej ścieżki „{name}”: muzyka cichnie, gdy na ścieżce z głosem "
                                          "ktoś mówi.").format(name=name))
        finally:
            self._loading = False
        self.refresh_denoise()
        self.update_meter()

    def _load_timed(self, a) -> None:
        self.volume.set_value(AFX.ui_db(self._value(a, "volume")))
        self._kf_state(a, "volume")

    def refresh_time(self) -> None:
        a = self.ins.audio_clip()
        if a is not None and KF.has_kf(a, "volume") and not self.volume.spin.hasFocus():
            self._loading = True
            try:
                self._load_timed(a)
            finally:
                self._loading = False

    def update_meter(self) -> None:
        track = self.audio_track()
        lv = self.ws.timeline.levels.get(track.uid, (0.0, 0.0)) if track is not None else (0.0, 0.0)
        self.meter.set_levels(float(lv[0]), float(lv[1]) if len(lv) > 1 else 0.0)

    def refresh_denoise(self) -> None:
        """Pasek postępu odszumiania w tle dla zaznaczonego klipu."""
        a = self.ins.audio_clip()
        ref = self.ws.doc.pool.get(a.media) if a is not None and self.ws.doc is not None else None
        jobs = getattr(self.ws, "denoise", None)
        if ref is None or jobs is None or float(a.props.get("denoise", 0) or 0) <= 0:
            self.dn_bar.setVisible(False)
            return
        k = jobs.key(ref, a.audio_track)
        if k in jobs.state:
            self.dn_bar.setVisible(True)
            self.dn_bar.setValue(int(1000 * jobs.state.get(k, 0.0)))
        else:
            self.dn_bar.setVisible(False)

    # -- zapis
    def _edit_audio(self, key: str, fn) -> None:
        if self._loading or not self.ins.audio_uids or self.ws.doc is None:
            return
        uids = list(self.ins.audio_uids)

        def run():
            for u in uids:
                c = edit.find_clip(self.ws.seq, u)[1]
                if c is not None:
                    fn(c)
        self.ws.doc.edit_merge(tr("Dźwięk klipu"), "audio:" + ",".join(uids) + ":" + key, run)

    def _apply_volume(self, db: float) -> None:
        gain = round(AFX.from_ui_db(db), 5)

        def fn(c):
            if KF.has_kf(c, "volume"):
                KF.apply_value(c, "volume", gain, self._trel(c), self._tol())
            elif abs(gain - 1.0) < 1e-6:
                c.props.pop("volume", None)
            else:
                c.props["volume"] = gain
        self._edit_audio("volume", fn)

    def _apply_fade(self, fi: float | None, fo: float | None) -> None:
        def fn(c):
            edit.set_fades(c, s_to_ticks(fi) if fi is not None else None, s_to_ticks(fo) if fo is not None else None)
        self._edit_audio("fade_in" if fi is not None else "fade_out", fn)

    def _toggle_denoise(self, on: bool) -> None:
        if self._loading:
            return
        self._write_denoise(self.denoise.value() if on else 0.0)

    def _apply_denoise(self, pct: float) -> None:
        if self._loading:
            return
        if not self.dn_on.isChecked():               # ruch suwaka włącza odszumianie
            self._loading = True
            self.dn_on.setChecked(True)
            self._loading = False
        self._write_denoise(pct)

    def _write_denoise(self, pct: float) -> None:
        def fn(c):
            if pct <= 0:
                c.props.pop("denoise", None)
            else:
                c.props["denoise"] = round(pct / 100, 2)
        self._edit_audio("denoise", fn)
        if pct > 0:
            self.ws.ensure_denoise()
            self.refresh_denoise()

    def _toggle_norm(self, on: bool) -> None:
        if self._loading:
            return
        if on:
            if not self.ws.normalize_clips(list(self.ins.audio_uids)):
                self.ins.refresh()                      # pomiar nieudany / anulowany – pole wraca
        else:
            self._reset_norm()

    def _reset_norm(self) -> None:
        uids = list(self.ins.audio_uids)
        if uids:
            self.ws.doc.edit(tr("Usuń korektę głośności"), lambda: [edit.find_clip(self.ws.seq, u)[1].props.pop(
                "gain_norm", None) for u in uids if edit.find_clip(self.ws.seq, u)[1] is not None])

    def _set_track_flag(self, attr: str, on: bool) -> None:
        track = self.audio_track()
        if self._loading or track is None or self.ws.doc is None:
            return
        uid = track.uid
        names = {"voice": "Ścieżka z głosem", "music": "Ścieżka z muzyką"}

        def fn():
            t = self.ws.doc.track(uid)
            if t is not None:
                setattr(t, attr, on)
                if on:                                   # głos i muzyka wykluczają się
                    setattr(t, "music" if attr == "voice" else "voice", False)
        self.ws.doc.edit(tr(names[attr]), fn)


# ================================================================ Animacja

def _none_thumb(w: int = 96, h: int = 54) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#1d1d24"))
    return img


class AnimTab(Page):
    key, label = "anim", "Animacja"
    TILE = (96, 54)

    def __init__(self, ins, parent=None):
        super().__init__(ins, parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        f = self.form = PropForm(columns=1)
        lay.addWidget(f)
        self.anim_tiles: dict[str, dict[str, QToolButton]] = {}
        self.anim_dur: dict[str, FrameSpin] = {}
        self.anim_frames: dict[str, QLabel] = {}          # dopisek „30 kl.” przy polu długości
        self._groups: list[QButtonGroup] = []
        self.def_btn: dict[str, QPushButton] = {}
        self.def_label: dict[str, QLabel] = {}
        thumbs = {pid: QPixmap.fromImage(title_thumbnail(pid, *self.TILE)) for pid in P.PRESETS}
        none = QPixmap.fromImage(_none_thumb(*self.TILE))
        for kind, title, tip, tip_d in (("in", "Wejście", "Animacja wejścia", "Czas animacji wejścia"),
                                        ("loop", "W trakcie", "Animacja w trakcie", None),
                                        ("out", "Wyjście", "Animacja wyjścia", "Czas animacji wyjścia")):
            f.section(tr(title), kind)
            box = QWidget()
            flow = FlowLayout(box, 6)
            group = QButtonGroup(self)
            group.setExclusive(True)
            self._groups.append(group)
            tiles: dict[str, QToolButton] = {}
            for pid in [""] + P.presets_for(kind):
                b = QToolButton()
                b.setCheckable(True)
                b.setAutoRaise(True)
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                b.setIcon(QIcon(none if not pid else thumbs[pid]))
                b.setIconSize(none.size())
                b.setText(tr(P.PRESETS[pid].label) if pid else tr("Brak"))
                b.setObjectName("AnimTile")
                set_tip(b, tip)
                text_w = b.fontMetrics().horizontalAdvance(b.text()) + 16      # podpis bez „…”
                b.setFixedWidth(max(self.TILE[0] + 18, min(text_w, self.TILE[0] + 70)))
                b.clicked.connect(lambda _c=False, k=kind, p=pid: self._choose(k, p))
                group.addButton(b)
                flow.addWidget(b)
                tiles[pid] = b
            f.full(box)
            self.anim_tiles[kind] = tiles
            if tip_d:
                dur = FrameSpin()                    # etap 19: 2 miejsca po przecinku, krok = 1 klatka
                dur.setMaximumWidth(110)
                set_tip(dur, tip_d)
                dur.valueChanged.connect(lambda _v, k=kind: self._apply_anim(k))
                frames = hint("")
                frames.setWordWrap(False)
                f.row(tr("Czas trwania"), _hbox(dur, frames, stretch=True))
                self.anim_dur[kind] = dur
                self.anim_frames[kind] = frames
                # domyślna animacja nowych napisów (Ustawienia → Tryb Wideo)
                b_def = QPushButton(tr("Ustaw jako domyślną"))
                set_tip(b_def, "Domyślna animacja wejścia" if kind == "in" else "Domyślna animacja wyjścia")
                b_def.clicked.connect(lambda _c=False, k=kind: self.set_default(k))
                lab = hint("")
                lab.setWordWrap(True)
                f.full(_hbox(b_def, lab, stretch=True))
                self.def_btn[kind] = b_def
                self.def_label[kind] = lab
        # ---- klatki kluczowe
        f.section(tr("Klatki kluczowe"), "kf")
        self.kf_list = QListWidget()
        self.kf_list.setMaximumHeight(130)
        set_tip(self.kf_list, "Klatki kluczowe klipu")
        self.kf_list.itemClicked.connect(self._kf_clicked)
        f.full(self.kf_list)
        self.b_kf_prev = QPushButton(icon("chevron_left"), tr("Poprzednia"))
        self.b_kf_next = QPushButton(icon("chevron_right"), tr("Następna"))
        self.b_kf_del = QPushButton(icon("trash"), tr("Usuń klatkę"))
        set_tip(self.b_kf_prev, "Poprzednia klatka kluczowa")
        set_tip(self.b_kf_next, "Następna klatka kluczowa")
        set_tip(self.b_kf_del, "Usuń klatki kluczowe w tej chwili")
        self.b_kf_prev.clicked.connect(lambda: self._jump(-1))
        self.b_kf_next.clicked.connect(lambda: self._jump(1))
        self.b_kf_del.clicked.connect(self._delete_kf)
        f.full(_hbox(self.b_kf_prev, self.b_kf_next, self.b_kf_del, stretch=True))
        self.kf_hint = hint(tr("Klatki dodajesz przyciskiem ◆ przy polach w zakładkach Wideo, Efekty i Dźwięk."))
        f.full(self.kf_hint)
        f.end()

    def _ft(self):
        return frame_ticks(self.ws.seq.fps)

    def _limits(self, c) -> None:
        """Krok i maksimum pól długości: klatka sekwencji; wejście + wyjście ≤ długość klipu (etap 19)."""
        ft = self._ft()
        fps = float(self.ws.seq.fps)
        di, do = P.anim_spans(c)
        total = int(c.duration // ft)
        for kind, other in (("in", do), ("out", di)):
            dur = self.anim_dur[kind]
            dur.set_fps(fps)
            dur.set_max_frames(max(1, total - int(round(other / ft))))

    def _show_default(self, kind: str) -> None:
        d = default_anim(self.ws.settings, kind)
        lab = self.def_label[kind]
        if d is None:
            lab.setText(tr("Domyślna dla nowych napisów: brak"))
        else:
            lab.setText(tr("Domyślna dla nowych napisów: {name} · {s} s").format(
                name=tr(P.PRESETS[d[0]].label), s=f"{d[1]:.2f}".rstrip("0").rstrip(".")))

    def set_default(self, kind: str) -> None:
        """Bieżąca animacja wejścia / wyjścia (z długością) dostaje każdy nowy napis; „Brak” czyści domyślną."""
        pid = self.preset(kind)
        dur = self.anim_dur[kind]
        set_default_anim(self.ws.settings, kind, pid, dur.frames() / float(self.ws.seq.fps))
        self._show_default(kind)
        self.ws.status.emit(tr("Domyślna animacja nowych napisów zapisana.") if pid else
                            tr("Nowe napisy bez domyślnej animacji."))

    def _show_frames(self, kind: str) -> None:
        lab = self.anim_frames.get(kind)
        dur = self.anim_dur.get(kind)
        if lab is not None and dur is not None:
            lab.setText(tr("{n} kl.").format(n=dur.frames()))

    def load(self, ctx) -> None:
        c = ctx.visual
        self._loading = True
        try:
            self._limits(c)
            di, do = P.anim_spans(c)
            ft = self._ft()
            for kind, tiles in self.anim_tiles.items():
                a = c.props.get("anim_" + kind) or {}
                b = tiles.get(a.get("preset", "")) or tiles[""]
                b.setChecked(True)
                dur = self.anim_dur.get(kind)
                if dur is not None:
                    span = (di if kind == "in" else do) if a.get("preset") in P.PRESETS else                         P.default_dur(a.get("preset", ""))
                    dur.set_frames(max(1, int(round(span / ft))))
                    dur.setEnabled(bool(a.get("preset")))
                    self._show_frames(kind)
                if kind in self.def_label:
                    self._show_default(kind)
        finally:
            self._loading = False
        self._fill_kf(c)

    def preset(self, kind: str) -> str:
        return next((p for p, b in self.anim_tiles[kind].items() if b.isChecked()), "")

    def _choose(self, kind: str, pid: str) -> None:
        self.anim_tiles[kind][pid].setChecked(True)
        self._apply_anim(kind, preset_changed=True)

    def _apply_anim(self, kind: str, preset_changed: bool = False) -> None:
        if self._loading:
            return
        pid = self.preset(kind)
        dur = self.anim_dur.get(kind)
        ft = self._ft()
        if preset_changed and dur is not None and pid:
            self._loading = True
            dur.set_frames(max(1, int(round(P.default_dur(pid) / ft))))
            self._loading = False
        if dur is not None:
            dur.setEnabled(bool(pid))
            self._show_frames(kind)
        ticks = int(round(dur.frames() * ft)) if dur is not None else 0      # wyrównane do klatki

        def fn(c):
            if not pid:
                c.props.pop("anim_" + kind, None)
            elif kind == "loop":
                c.props["anim_loop"] = {"preset": pid}
            else:
                c.props["anim_" + kind] = {"preset": pid, "dur": ticks}
        self._edit("anim_" + kind, fn)

    def reset_clip(self, c) -> None:
        """Animacje wejścia / w trakcie / wyjścia i wszystkie klatki kluczowe klipu (wartości stałe zostają)."""
        for k in ("anim_in", "anim_out", "anim_loop"):
            c.props.pop(k, None)
        c.props.pop("kf", None)

    # -- klatki kluczowe
    @staticmethod
    def _key_label(key: str) -> str:
        if key.startswith("fx."):
            _fx, _i, param = key.split(".", 2)
            return tr("Efekt: {p}").format(p=tr({"amount": "Siła"}.get(param, param)))
        return tr(KF_LABELS.get(key, key))

    def _fill_kf(self, c) -> None:
        from studio_hd.ui.video.timeline_view import format_ruler
        self.kf_list.clear()
        fps = float(self.ws.seq.fps)
        kf = c.props.get("kf") or {}
        by_t: dict[int, list[str]] = {}
        for key, lst in kf.items():
            for e in lst:
                t = int(e[0])
                if 0 <= t < c.duration:
                    by_t.setdefault(t, []).append(self._key_label(key))
        for t in sorted(by_t):
            it = QListWidgetItem(f"{format_ruler(ticks_to_s(c.start + t), fps, True)}   " + ", ".join(by_t[t]))
            it.setData(Qt.ItemDataRole.UserRole, t)
            self.kf_list.addItem(it)
        self.kf_hint.setVisible(not by_t)
        self._kf_buttons()

    def _times(self) -> list[int]:
        return [int(self.kf_list.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.kf_list.count())]

    def _kf_buttons(self) -> None:
        c = self.clip()
        times = self._times()
        if c is None:
            return
        rel, tol = self._trel(c), self._tol()
        self.b_kf_prev.setEnabled(any(x < rel - tol for x in times))
        self.b_kf_next.setEnabled(any(x > rel + tol for x in times))
        self.b_kf_del.setEnabled(any(abs(x - rel) <= tol for x in times) or self.kf_list.currentItem() is not None)
        for i, x in enumerate(times):                    # podświetlenie klatki w głowicy
            self.kf_list.item(i).setSelected(abs(x - rel) <= tol)

    def refresh_time(self) -> None:
        self._kf_buttons()

    def _kf_clicked(self, item: QListWidgetItem) -> None:
        c = self.clip()
        if c is not None:
            self.ws.seek(c.start + int(item.data(Qt.ItemDataRole.UserRole)))

    def _jump(self, direction: int) -> None:
        c = self.clip()
        if c is None:
            return
        rel, tol = self._trel(c), self._tol()
        cand = [x for x in self._times() if (x > rel + tol if direction > 0 else x < rel - tol)]
        if cand:
            self.ws.seek(c.start + (min(cand) if direction > 0 else max(cand)))

    def _delete_kf(self) -> None:
        c = self.clip()
        if c is None:
            return
        rel, tol = self._trel(c), self._tol()
        at = next((x for x in self._times() if abs(x - rel) <= tol), None)
        if at is None and self.kf_list.currentItem() is not None:
            at = int(self.kf_list.currentItem().data(Qt.ItemDataRole.UserRole))
        if at is not None:
            self._edit("", lambda k: KF.remove_kf(k, at, None, tol), "Usuń klatkę kluczową", merge=False)


# ================================================================ Prędkość

class SpeedTab(Page):
    key, label = "speed", "Prędkość"

    def __init__(self, ins, parent=None):
        super().__init__(ins, parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        f = self.form = PropForm(columns=1)
        lay.addWidget(f)
        f.section(tr("Stała prędkość"))
        self.speed_btns: list[tuple[float, QPushButton]] = []
        row = QHBoxLayout()
        for sp in TM.SPEED_PRESETS:
            b = QPushButton(TM.speed_label(sp))
            b.setCheckable(True)
            set_tip(b, "Prędkość klipu")
            b.clicked.connect(lambda _c=False, sp=sp: self._set_speed(sp))
            row.addWidget(b)
            self.speed_btns.append((sp, b))
        row.addStretch(1)
        f.row(tr("Szybki wybór"), row)
        self.speed = SpeedSlider(TM.MIN_SPEED, TM.MAX_SPEED)
        self.speed.set_tips("Dowolna prędkość")
        self.speed.value_changed.connect(lambda v: None if self._loading else self._set_speed(v))
        f.row(tr("Prędkość"), self.speed)
        self.dur = spin(0.05, 36000, 0.1, 2, " s")
        self.dur.setMaximumWidth(130)
        set_tip(self.dur, "Czas trwania klipu")
        self.dur.valueChanged.connect(self._apply_duration)
        f.row(tr("Czas trwania"), _hbox(self.dur, stretch=True))
        self.stretch = QCheckBox(tr("Rozciągnij górne bloczki do następnego"))
        set_tip(self.stretch, "Rozciągnij górne bloczki do następnego")
        self.stretch.toggled.connect(lambda on: None if self._loading else self.ws.set_speed_stretch(on))
        f.row("", self.stretch)
        self.b_stretch = QPushButton(icon("double_arrow"), tr("Rozciągnij teraz"))
        set_tip(self.b_stretch, "Rozciągnij do następnego")
        self.b_stretch.clicked.connect(lambda: self.ws.stretch_to_next())
        f.row("", _hbox(self.b_stretch, stretch=True))
        self.reverse = QCheckBox(tr("Odwróć"))
        set_tip(self.reverse, "Odwróć klip")
        self.reverse.toggled.connect(lambda on: None if self._loading else self.ws.set_reverse(on))
        f.row("", self.reverse)
        f.section(tr("Stopklatka"))
        self.b_freeze = QPushButton(icon("freeze"), tr("Stopklatka w miejscu głowicy"))
        set_tip(self.b_freeze, "Stopklatka")
        self.b_freeze.clicked.connect(lambda: self.ws.freeze_frame())
        f.row("", _hbox(self.b_freeze, stretch=True))
        self.info = hint("")
        f.row("", self.info)
        f.end()

    def target(self):
        c = self.ins.clip() or self.ins.audio_clip()
        if c is None:                                # kilka klipów: klip filmu, za którym jadą napisy
            c = next((g for g in self.ins._ctx.group if not is_element(g)), None)
        return c

    def applies_to(self, ctx) -> bool:
        if ctx.trans is not None:
            return False
        if ctx.group:
            return any(not is_element(c) for c in ctx.group)
        if ctx.visual is not None:
            return not is_element(ctx.visual)
        return bool(ctx.audio)

    def reset_uids(self) -> list[str]:
        if self.ins._ctx.group:                      # napisy wracają razem z filmem
            return [g.uid for g in self.ins._ctx.group]
        c = self.target()
        return [c.uid] if c is not None else []

    def load(self, ctx) -> None:
        c = self.target()
        if c is None:
            return
        self._loading = True
        try:
            sp = TM.speed(c)
            freeze = TM.is_freeze(c)
            for v, b in self.speed_btns:
                b.setChecked(not freeze and abs(v - sp) < 1e-6)
                b.setEnabled(not freeze)
            self.speed.set_value(sp if not freeze else 1.0)
            self.speed.setEnabled(not freeze)
            self.dur.setValue(ticks_to_s(c.duration))
            self.dur.setEnabled(not freeze)
            self.reverse.setChecked(TM.is_reversed(c))
            self.reverse.setEnabled(not freeze and not c.nested)
            self.b_freeze.setEnabled(c.stream == "video")
            texts = [g for g in ctx.group if is_element(g)]
            self.stretch.setChecked(self.ws.speed_stretch())
            self.stretch.setVisible(bool(texts))
            self.b_stretch.setVisible(bool(texts))
            if freeze:
                info = tr("To stopklatka – jej długość zmienisz, przeciągając krawędź klipu na osi czasu.")
            else:
                info = tr("Materiał: {s} s. Zmiana czasu trwania zmienia prędkość klipu.").format(
                    s=f"{ticks_to_s(c.src_out - c.src_in):.2f}".replace(".", ","))
                if texts:
                    info += " " + tr("Zaznaczone napisy ({n}) zostają w tych samych chwilach nagrania.").format(
                        n=len(texts))
            self.info.setText(info)
        finally:
            self._loading = False

    def _set_speed(self, sp: float) -> None:
        if not self._loading:
            self.ws.set_speed(sp)                    # przy błędzie workspace odświeża panel i pisze dlaczego

    def _apply_duration(self, seconds: float) -> None:
        c = self.target()
        if self._loading or c is None or seconds <= 0:
            return
        sp = (c.src_out - c.src_in) / max(1, s_to_ticks(seconds))
        self._set_speed(max(TM.MIN_SPEED, min(TM.MAX_SPEED, sp)))

    def reset(self) -> bool:
        """Prędkość 1× i bez odwrócenia – przez ``edit.set_speed`` / ``set_reverse`` (długość, przejścia)."""
        uids = self.reset_uids()
        if not uids or self.ws.doc is None:
            return False
        seq, pool = self.ws.seq, self.ws.doc.pool
        t = self.target()
        main = t.uid if t is not None else uids[0]

        def fn():
            c = edit.find_clip(seq, main)[1]
            ok = True
            if c is not None and abs(TM.speed(c) - 1.0) > 1e-9 and not TM.is_freeze(c):
                ok = edit.set_speed(seq, uids, 1.0, pool)
            edit.set_reverse(seq, uids, False)
            return ok
        if not self.ws.doc.edit(tr("Resetuj: {tab}").format(tab=tr(self.label)), fn):
            self.ws.status.emit(tr("Nie można zmienić prędkości – wydłużony klip nachodziłby na następny. "
                                   "Zrób miejsce za klipem i spróbuj ponownie."))
        return True


# ================================================================ panel z zakładkami

class ClipInspector(QWidget):
    facecam_requested = Signal(str)          # uid medium – ustawienie prostokąta kamerki
    tab_changed = Signal(str)

    def __init__(self, ws, parent=None):
        super().__init__(parent)
        self.ws = ws
        self.uid: str | None = None
        self.audio_uids: list[str] = []
        self.trans_uid: str | None = None
        self.want: str | None = None         # zakładka żądana przez ``show_properties(tab)``
        self._keys: list[str] = []
        self._auto = False
        self._ctx = Ctx()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.tabs = QTabBar()
        self.tabs.setObjectName("PropTabs")
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.currentChanged.connect(self._on_tab)
        lay.addWidget(self.tabs)
        line = QWidget()
        line.setFixedHeight(1)
        line.setObjectName("Line")
        lay.addWidget(line)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.empty = QLabel(tr("Zaznacz klip na osi czasu (dwuklik otwiera Właściwości), aby zmienić jego położenie, "
                               "rozmiar, kadr, wygląd, dźwięk, kolor, animację i prędkość."))
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.empty.setObjectName("DimPad")
        self.stack.addWidget(self.empty)
        from studio_hd.ui.video.cta_inspector import CtaTab
        self.p_cta = CtaTab(self)                 # animacja social media (Subskrybuj, like, dzwonek…)
        self.p_text = TextTab(self)
        self.p_video = VideoTab(self)
        self.p_fx = FxTab(self)
        self.p_audio = AudioTab(self)
        self.p_color = ColorTab(self)
        self.p_anim = AnimTab(self)
        self.p_speed = SpeedTab(self)
        self.p_trans = TransitionTab(self)
        self.pages: dict[str, Page] = {p.key: p for p in (self.p_cta, self.p_text, self.p_video, self.p_fx, self.p_audio,
                                                          self.p_color, self.p_anim, self.p_speed, self.p_trans)}
        self._scrolls: dict[str, QScrollArea] = {}
        for k in ORDER:
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QScrollArea.Shape.NoFrame)
            sc.setWidget(self.pages[k])
            self.stack.addWidget(sc)
            self._scrolls[k] = sc
        self.refresh()

    # ------------------------------------------------------------------ zaznaczenie
    def context(self) -> Ctx:
        ws = self.ws
        if ws.doc is None:
            return Ctx()
        trans = ws.selected_transition()
        if trans is not None:
            return Ctx(trans=trans)
        vis = ws.selected_visual_clip()
        audio = ws.selected_audio_clips()
        if vis is None and audio and audio[0].link:      # kliknięty dźwięk pary obraz + dźwięk: obraz też
            a, sel = audio[0], ws.timeline.selection
            cand = [c for t, c in edit.all_clips(ws.seq) if c.uid in sel and c.link == a.link and is_visual(c, t)]
            if len(cand) == 1:
                vis = cand[0]
        if vis is None and not audio:                    # kilka klipów obrazu: prędkość całości (etap 35)
            sel = ws.timeline.selection
            many = [c for t, c in edit.all_clips(ws.seq) if c.uid in sel and is_visual(c, t)]
            if len(many) > 1:
                return Ctx(group=many)
        return Ctx(vis, audio)

    def clip(self):
        if self.uid is None or self.ws.doc is None:
            return None
        return edit.find_clip(self.ws.seq, self.uid)[1]

    def audio_clip(self):
        if not self.audio_uids or self.ws.doc is None:
            return None
        return edit.find_clip(self.ws.seq, self.audio_uids[0])[1]

    def tab_keys(self) -> list[str]:
        return list(self._keys)

    def current_tab(self) -> str | None:
        i = self.tabs.currentIndex()
        return self.tabs.tabData(i) if i >= 0 else None

    def page(self, key: str | None = None) -> Page | None:
        key = key or self.current_tab()
        return self.pages.get(key) if key else None

    def set_tab(self, key: str) -> bool:
        if key not in self._keys:
            return False
        self.tabs.setCurrentIndex(self._keys.index(key))
        return True

    def _remembered(self) -> str:
        return str(self.ws.settings.value("video/props_tab", "") or "") if hasattr(self.ws, "settings") else ""

    def _on_tab(self, i: int) -> None:
        key = self.tabs.tabData(i) if i >= 0 else None
        if key is None:
            self.stack.setCurrentWidget(self.empty)
            return
        self.stack.setCurrentWidget(self._scrolls[key])
        if not self._auto and hasattr(self.ws, "settings"):
            self.ws.settings.setValue("video/props_tab", key)
        self.tab_changed.emit(key)

    def refresh(self) -> None:
        ctx = self._ctx = self.context()
        self.uid = ctx.visual.uid if ctx.visual is not None else None
        self.audio_uids = [a.uid for a in ctx.audio]
        self.trans_uid = ctx.trans
        keys = [k for k in ORDER if self.pages[k].applies_to(ctx)]
        for k in keys:
            self.pages[k].load(ctx)
        cur = self.current_tab()
        want, self.want = self.want, None
        if keys != self._keys:
            self.tabs.blockSignals(True)
            while self.tabs.count():
                self.tabs.removeTab(0)
            for k in keys:
                i = self.tabs.addTab(tr(TAB_LABELS[k]))
                self.tabs.setTabData(i, k)
            self.tabs.setCurrentIndex(-1)
            self.tabs.blockSignals(False)
            self._keys = keys
        self.tabs.setVisible(bool(keys))
        # kolejność: zakładka żądana → ostatnio wybrana przez użytkownika → bieżąca → pierwsza dostępna
        pick = next((k for k in (want, self._remembered(), cur) if k and k in keys), keys[0] if keys else None)
        if pick is None:
            self.stack.setCurrentWidget(self.empty)
            return
        self._auto = pick != want                    # wybór automatyczny nie nadpisuje zapamiętanej zakładki
        try:
            if self.current_tab() == pick:
                self.stack.setCurrentWidget(self._scrolls[pick])
            else:
                self.set_tab(pick)
        finally:
            self._auto = False

    def refresh_time(self) -> None:
        """Głowica się przesunęła: odświeża pola zależne od czasu (klatki kluczowe)."""
        for k in self._keys:
            self.pages[k].refresh_time()

    # ------------------------------------------------------------------ stopka, pomocnicze dla workspace
    def can_reset(self) -> bool:
        p = self.page()
        return p is not None and p.can_reset

    def reset_tab(self) -> bool:
        p = self.page()
        return bool(p is not None and p.can_reset and p.reset())

    def focus_text(self) -> None:
        if self.set_tab("text"):
            self.p_text.focus_text()

    def show_last_fx(self) -> None:
        if self.set_tab("fx"):
            self.p_fx.select_last()

    def refresh_denoise(self) -> None:
        if "audio" in self._keys:
            self.p_audio.refresh_denoise()

    def update_meter(self) -> None:
        if self.current_tab() == "audio":
            self.p_audio.update_meter()

    def title_icon(self) -> str:
        """Nazwa ikony rodzaju klipu (tytuł strony Właściwości)."""
        c = self._ctx.visual
        if self._ctx.trans is not None:
            return TAB_ICONS["trans"]
        if c is None:
            return TAB_ICONS["audio"] if self._ctx.audio else ""
        if is_element(c):
            if self.p_cta.applies_to(self._ctx):
                return "heart"
            return "text" if self.p_text.applies_to(self._ctx) else "shape"
        return "image"
