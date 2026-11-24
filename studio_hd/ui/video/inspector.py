"""Panel „Właściwości” zaznaczonego klipu: tekst i styl napisu, położenie, skala, obrót, krycie, kadr, maska,
obrys, cień, animacje (wejście / wyjście / w trakcie) i prędkość. Zmiany w polach liczbowych łączą się w jeden
wpis cofania (strzałki, kółko myszy).

Klatki kluczowe (jak w Camtasii): przycisk ◆ przy właściwości dodaje / usuwa klatkę w miejscu głowicy, strzałki
przeskakują do poprzedniej / następnej. Gdy właściwość ma klatki, każda zmiana w panelu i na podglądzie tworzy
albo aktualizuje klatkę w głowicy (auto-klucz); bez klatek zmienia się wartość stała.

Grupa „Dźwięk” (etap 6) – dla klipu audio i dla klipu wideo z połączonym dźwiękiem (zmiany dotyczą wszystkich
jego klipów dźwięku): głośność w dB (z obwiednią ◆), panorama, wejście/wyjście, odszumianie, normalizacja.

Etap 7: grupy „Przejście” (zaznaczone przejście na osi – wtedy tylko ona), „Efekty” i „Kolor”
(``fx_inspector.py``), w „Wyglądzie” przyciemnienie i „Rozmyte tło pod klipem”."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QToolButton, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.fx_inspector import ColorGroup, EffectsGroup, TransitionGroup
from studio_hd.ui.widgets import ColorButton, SliderSpin
from studio_hd.video import audiofx as AFX
from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video import presets as P
from studio_hd.video import timemap as TM
from studio_hd.video.elements import single_text, with_text
from studio_hd.video.timeline import frame_ticks, s_to_ticks, ticks_to_s
from studio_hd.video.transform import (MASKS, clip_opacity, clip_rect, clip_rot, crop_of, cropped_size, fit_clip,
                                       is_element, normalized_crop, scaled_about_center, vprop)

KF_ON = "#ffd43b"


def _spin(mn: float, mx: float, step: float = 1.0, decimals: int = 0, suffix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(mn, mx)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


class ClipInspector(QWidget):
    facecam_requested = Signal(str)          # uid medium – ustawienie prostokąta kamerki

    def __init__(self, ws, parent=None):
        super().__init__(parent)
        self.ws = ws
        self.uid: str | None = None
        self._loading = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        self.title = QLabel()
        self.title.setStyleSheet("font-weight:600;")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.empty = QLabel(tr("Zaznacz klip na osi czasu albo kliknij go na podglądzie, aby zmienić jego położenie, "
                               "rozmiar, kadr i wygląd."))
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet("color:#9a9aab;")
        lay.addWidget(self.empty)
        self.g_trans = TransitionGroup(ws)
        lay.addWidget(self.g_trans)

        # ---- napis
        self.g_text = QGroupBox(tr("Napis"))
        tl = QVBoxLayout(self.g_text)
        self.text = QPlainTextEdit()
        self.text.setMaximumHeight(84)
        set_tip(self.text, "Treść napisu")
        self.text.textChanged.connect(lambda: None if self._loading else self._text_timer.start())
        self._text_timer = QTimer(self)
        self._text_timer.setSingleShot(True)
        self._text_timer.setInterval(350)
        self._text_timer.timeout.connect(self._apply_text)
        tl.addWidget(self.text)
        row = QHBoxLayout()
        self.style = QComboBox()
        set_tip(self.style, "Styl napisu")
        self.style.activated.connect(self._apply_style)
        row.addWidget(self.style, 1)
        self.text_color = ColorButton("#ffffff")
        set_tip(self.text_color, "Kolor napisu")
        self.text_color.color_changed.connect(self._apply_text_color)
        row.addWidget(self.text_color)
        tl.addLayout(row)
        lay.addWidget(self.g_text)

        # ---- położenie
        self.g_pos = QGroupBox(tr("Położenie i rozmiar"))
        form = QFormLayout(self.g_pos)
        xy = QHBoxLayout()
        self.x = _spin(-20000, 20000, 1, 0, " px")
        self.y = _spin(-20000, 20000, 1, 0, " px")
        set_tip(self.x, "Środek klipu w poziomie")
        set_tip(self.y, "Środek klipu w pionie")
        xy.addWidget(self.x)
        xy.addWidget(self.y)
        self.kf_btns: dict[str, tuple] = {}
        xy.addLayout(self._kf_row("rect"))
        form.addRow(tr("X / Y"), xy)
        self.scale = SliderSpin(1, 400, 1, 0, " %")
        set_tip(self.scale.spin, "Skala klipu")
        set_tip(self.scale.slider, "Skala klipu")
        form.addRow(tr("Skala"), self.scale)
        self.rot = SliderSpin(-180, 180, 1, 1, "°")
        set_tip(self.rot.spin, "Obrót klipu")
        set_tip(self.rot.slider, "Obrót klipu")
        self.rot.layout().addLayout(self._kf_row("rot"))
        form.addRow(tr("Obrót"), self.rot)
        self.opacity = SliderSpin(0, 100, 1, 0, " %")
        set_tip(self.opacity.spin, "Krycie klipu")
        set_tip(self.opacity.slider, "Krycie klipu")
        self.opacity.layout().addLayout(self._kf_row("opacity"))
        form.addRow(tr("Krycie"), self.opacity)
        btns = QGridLayout()
        self.b_fit = QPushButton(icon("fit"), tr("Dopasuj"))
        self.b_fill = QPushButton(tr("Wypełnij"))
        self.b_center = QPushButton(tr("Na środek"))
        self.b_reset = QPushButton(tr("Resetuj"))
        for i, (b, tip, fn) in enumerate(((self.b_fit, "Dopasuj do kadru", lambda: self._fit("fit")),
                                          (self.b_fill, "Wypełnij kadr", lambda: self._fit("fill")),
                                          (self.b_center, "Wyśrodkuj klip", self._center),
                                          (self.b_reset, "Resetuj położenie", lambda: self._fit("reset")))):
            set_tip(b, tip)
            b.clicked.connect(fn)
            btns.addWidget(b, i // 2, i % 2)
        form.addRow(btns)
        lay.addWidget(self.g_pos)

        # ---- kadr
        self.g_crop = QGroupBox(tr("Kadrowanie (Alt + uchwyt na podglądzie)"))
        cg = QGridLayout(self.g_crop)
        self.crop = []
        for i, (label, tip) in enumerate((("Lewo", "Kadr z lewej"), ("Góra", "Kadr od góry"),
                                          ("Prawo", "Kadr z prawej"), ("Dół", "Kadr od dołu"))):
            s = _spin(0, 98, 0.5, 1, " %")
            set_tip(s, tip)
            s.valueChanged.connect(lambda _v, i=i: self._apply_crop(i))
            cg.addWidget(QLabel(tr(label)), i // 2, (i % 2) * 2)
            cg.addWidget(s, i // 2, (i % 2) * 2 + 1)
            self.crop.append(s)
        self.b_facecam = QPushButton(icon("image"), tr("Zaznacz kamerkę w nagraniu…"))
        set_tip(self.b_facecam, "Zaznacz kamerkę w nagraniu")
        self.b_facecam.clicked.connect(self._facecam)
        cg.addWidget(self.b_facecam, 2, 0, 1, 3)
        cg.addLayout(self._kf_row("crop"), 2, 3)
        self.b_zoom = QPushButton(icon("zoom_region"), tr("Zoom na fragment…"))
        set_tip(self.b_zoom, "Zoom na fragment")
        self.b_zoom.clicked.connect(lambda: self.ws.zoom_region())
        cg.addWidget(self.b_zoom, 3, 0, 1, 4)
        lay.addWidget(self.g_crop)

        # ---- animacja (wejście / wyjście / w trakcie)
        self.g_anim = QGroupBox(tr("Animacja"))
        af = QFormLayout(self.g_anim)
        self.anim: dict[str, tuple] = {}
        for kind, label, tip, tip_d in (("in", "Wejście", "Animacja wejścia", "Czas animacji wejścia"),
                                        ("out", "Wyjście", "Animacja wyjścia", "Czas animacji wyjścia"),
                                        ("loop", "W trakcie", "Animacja w trakcie", None)):
            row = QHBoxLayout()
            combo = QComboBox()
            combo.addItem(tr("Brak"), "")
            for pid in P.presets_for(kind):
                combo.addItem(tr(P.PRESETS[pid].label), pid)
            set_tip(combo, tip)
            row.addWidget(combo, 1)
            dur = None
            if tip_d:
                dur = _spin(0.1, 10, 0.1, 1, " s")
                set_tip(dur, tip_d)
                row.addWidget(dur)
                dur.valueChanged.connect(lambda _v, k=kind: self._apply_anim(k))
            combo.activated.connect(lambda _i, k=kind: self._apply_anim(k, preset_changed=True))
            self.anim[kind] = (combo, dur)
            af.addRow(tr(label), row)
        lay.addWidget(self.g_anim)

        # ---- prędkość
        self.g_speed = QGroupBox(tr("Prędkość"))
        sl = QVBoxLayout(self.g_speed)
        grid = QGridLayout()
        self.speed_btns: list[tuple[float, QPushButton]] = []
        for i, sp in enumerate(TM.SPEED_PRESETS):
            b = QPushButton(TM.speed_label(sp))
            b.setCheckable(True)
            set_tip(b, "Prędkość klipu")
            b.clicked.connect(lambda _c=False, sp=sp: self.ws.set_speed(sp))
            grid.addWidget(b, i // 3, i % 3)
            self.speed_btns.append((sp, b))
        sl.addLayout(grid)
        srow2 = QHBoxLayout()
        self.speed = _spin(TM.MIN_SPEED, TM.MAX_SPEED, 0.05, 2, " ×")
        set_tip(self.speed, "Dowolna prędkość")
        self.speed.valueChanged.connect(lambda v: None if self._loading else self.ws.set_speed(v))
        srow2.addWidget(QLabel(tr("Własna")))
        srow2.addWidget(self.speed)
        srow2.addStretch(1)
        sl.addLayout(srow2)
        crow = QHBoxLayout()
        self.reverse = QCheckBox(tr("Odwróć"))
        set_tip(self.reverse, "Odwróć klip")
        self.reverse.toggled.connect(lambda on: None if self._loading else self.ws.set_reverse(on))
        crow.addWidget(self.reverse)
        crow.addStretch(1)
        sl.addLayout(crow)
        self.b_freeze = QPushButton(icon("freeze"), tr("Stopklatka w miejscu głowicy"))
        set_tip(self.b_freeze, "Stopklatka")
        self.b_freeze.clicked.connect(lambda: self.ws.freeze_frame())
        sl.addWidget(self.b_freeze)
        lay.addWidget(self.g_speed)

        # ---- wygląd
        self.g_look = QGroupBox(tr("Wygląd"))
        lf = QFormLayout(self.g_look)
        mrow = QHBoxLayout()
        self.mask = QComboBox()
        for k, label in MASKS.items():
            self.mask.addItem(tr(label), k)
        set_tip(self.mask, "Kształt klipu")
        self.mask.currentIndexChanged.connect(lambda _i: self._set("mask", self.mask.currentData()))
        self.radius = _spin(0, 2000, 2, 0, " px")
        set_tip(self.radius, "Zaokrąglenie rogów")
        self.radius.valueChanged.connect(lambda v: self._set("radius", v))
        mrow.addWidget(self.mask, 1)
        mrow.addWidget(self.radius)
        lf.addRow(tr("Maska"), mrow)
        brow = QHBoxLayout()
        self.border = _spin(0, 200, 1, 0, " px")
        set_tip(self.border, "Grubość obrysu")
        self.border.valueChanged.connect(lambda v: self._set("border_width", v))
        self.border_color = ColorButton("#ffffff")
        set_tip(self.border_color, "Kolor obrysu")
        self.border_color.color_changed.connect(lambda c: self._set("border_color", c))
        brow.addWidget(self.border)
        brow.addWidget(self.border_color)
        brow.addStretch(1)
        lf.addRow(tr("Obrys"), brow)
        srow = QHBoxLayout()
        self.shadow = QCheckBox(tr("Cień"))
        set_tip(self.shadow, "Cień klipu")
        self.shadow.toggled.connect(lambda on: self._set("shadow", on))
        self.shadow_blur = _spin(0, 200, 1, 0, " px")
        set_tip(self.shadow_blur, "Rozmycie cienia")
        self.shadow_blur.valueChanged.connect(lambda v: self._set("shadow_blur", v))
        self.shadow_op = _spin(0, 100, 5, 0, " %")
        set_tip(self.shadow_op, "Krycie cienia")
        self.shadow_op.valueChanged.connect(lambda v: self._set("shadow_opacity", v))
        srow.addWidget(self.shadow)
        srow.addWidget(self.shadow_blur)
        srow.addWidget(self.shadow_op)
        lf.addRow("", srow)
        self.dim = SliderSpin(0, 100, 1, 0, " %")
        set_tip(self.dim.spin, "Przyciemnienie klipu")
        set_tip(self.dim.slider, "Przyciemnienie klipu")
        self.dim.slider.setMinimumWidth(60)
        self.dim.value_changed.connect(lambda v: self._edit("dim", lambda c: c.props.__setitem__("dim", round(v, 1))
                                                            if v > 0 else c.props.pop("dim", None)))
        lf.addRow(tr("Przyciemnienie"), self.dim)
        self.b_blur_bg = QPushButton(icon("layers"), tr("Rozmyte tło pod klipem"))
        set_tip(self.b_blur_bg, "Rozmyte tło pod klipem")
        self.b_blur_bg.clicked.connect(lambda: self.ws.add_blur_background())
        lf.addRow(self.b_blur_bg)
        lay.addWidget(self.g_look)
        self.g_fx = EffectsGroup(ws)
        lay.addWidget(self.g_fx)
        self.g_color = ColorGroup(ws)
        lay.addWidget(self.g_color)

        # ---- dźwięk
        self.audio_uids: list[str] = []
        self.g_audio = QGroupBox(tr("Dźwięk"))
        df = QFormLayout(self.g_audio)
        self.volume = SliderSpin(AFX.SILENT_DB, AFX.MAX_DB, 0.5, 1, " dB")
        self.volume.spin.setRange(AFX.SILENT_DB, AFX.MAX_DB)
        self.volume.spin.setSpecialValueText("−∞ dB")
        self.volume.spin.setFixedWidth(70)
        set_tip(self.volume.spin, "Głośność klipu")
        set_tip(self.volume.slider, "Głośność klipu")
        self.volume.value_changed.connect(self._apply_volume)
        self.volume.slider.setMinimumWidth(40)
        self.volume.layout().addLayout(self._kf_row("volume", audio=True))
        df.addRow(tr("Głośność"), self.volume)
        self.pan = SliderSpin(-100, 100, 1, 0, "")
        set_tip(self.pan.spin, "Panorama")
        set_tip(self.pan.slider, "Panorama")
        self.pan.slider.setMinimumWidth(60)
        self.pan.value_changed.connect(lambda v: self._edit_audio("pan", lambda c: c.props.__setitem__(
            "pan", round(v / 100, 3)) if abs(v) > 0.01 else c.props.pop("pan", None)))
        df.addRow(tr("Panorama"), self.pan)
        self.fade_in = _spin(0, 600, 0.1, 2, " s")
        self.fade_out = _spin(0, 600, 0.1, 2, " s")
        set_tip(self.fade_in, "Wejście dźwięku")
        set_tip(self.fade_out, "Wyjście dźwięku")
        self.fade_in.setMaximumWidth(110)
        self.fade_out.setMaximumWidth(110)
        self.fade_in.valueChanged.connect(lambda v: self._apply_fade(v, None))
        self.fade_out.valueChanged.connect(lambda v: self._apply_fade(None, v))
        df.addRow(tr("Wejście"), self.fade_in)
        df.addRow(tr("Wyjście"), self.fade_out)
        self.denoise = SliderSpin(0, 100, 1, 0, " %")
        set_tip(self.denoise.spin, "Odszumianie")
        set_tip(self.denoise.slider, "Odszumianie")
        self.denoise.slider.setMinimumWidth(60)
        self.denoise.value_changed.connect(self._apply_denoise)
        df.addRow(tr("Odszumianie"), self.denoise)
        self.dn_bar = QProgressBar()
        self.dn_bar.setRange(0, 1000)
        self.dn_bar.setTextVisible(True)
        self.dn_bar.setFormat(tr("Odszumianie w tle… %p%"))
        self.dn_bar.setMaximumHeight(14)
        self.dn_bar.setVisible(False)
        df.addRow(self.dn_bar)
        nrow = QHBoxLayout()
        self.b_norm = QPushButton(icon("volume"), tr("Normalizuj klip"))
        set_tip(self.b_norm, "Normalizuj klip")
        self.b_norm.clicked.connect(lambda: self.ws.normalize_clips())
        self.norm_label = QLabel()
        self.norm_label.setStyleSheet("color:#9a9aab;")
        self.b_norm_reset = QToolButton()
        self.b_norm_reset.setIcon(icon("close"))
        self.b_norm_reset.setAutoRaise(True)
        set_tip(self.b_norm_reset, "Usuń korektę głośności")
        self.b_norm_reset.clicked.connect(self._reset_norm)
        nrow.addWidget(self.b_norm)
        nrow.addWidget(self.norm_label, 1)
        nrow.addWidget(self.b_norm_reset)
        df.addRow(nrow)
        mrow = QHBoxLayout()
        self.mute = QCheckBox(tr("Wycisz dźwięk"))
        set_tip(self.mute, "Wycisz dźwięk klipu")
        self.mute.toggled.connect(lambda on: None if self._loading else self.ws.set_clip_muted(on))
        self.b_unlink = QPushButton(icon("link_off"), tr("Odłącz od obrazu"))
        set_tip(self.b_unlink, "Odłącz dźwięk od obrazu")
        self.b_unlink.clicked.connect(lambda: self.ws.unlink_clips())
        mrow.addWidget(self.mute)
        mrow.addStretch(1)
        mrow.addWidget(self.b_unlink)
        df.addRow(mrow)
        lay.addWidget(self.g_audio)
        lay.addStretch(1)

        self.x.valueChanged.connect(lambda _v: self._apply_pos())
        self.y.valueChanged.connect(lambda _v: self._apply_pos())
        self.scale.value_changed.connect(self._apply_scale)
        self.rot.value_changed.connect(lambda v: self._set_timed("rot", v))
        self.opacity.value_changed.connect(lambda v: self._set_timed("opacity", v))
        self.refresh()

    # ------------------------------------------------------------------ klatki kluczowe
    def _kf_row(self, key: str, audio: bool = False) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(1)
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
        if audio:
            self.audio_kf_btns = (prev, add, nxt)
        else:
            self.kf_btns[key] = (prev, add, nxt)
        return row

    def audio_clip(self):
        if not self.audio_uids or self.ws.doc is None:
            return None
        return edit.find_clip(self.ws.seq, self.audio_uids[0])[1]

    def _kf_clip(self, key: str):
        return self.audio_clip() if key == "volume" else self.clip()

    def _trel(self, c) -> int:
        """Czas głowicy względem początku klipu (w granicach klipu)."""
        return max(0, min(self.ws._t() - c.start, c.duration - 1))

    def _tol(self) -> int:
        return int(frame_ticks(self.ws.seq.fps)) // 2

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
        rel, tol = t - c.start, self._tol()
        for key, (prev, add, nxt) in self.kf_btns.items():
            times = [int(e[0]) for e in KF.kf_list(c, key)]
            on = KF.kf_index(c, key, rel, tol) is not None
            add.setChecked(on)
            add.setIcon(icon("diamond", KF_ON) if on else icon("diamond"))
            prev.setEnabled(any(x < rel - tol and x >= 0 for x in times))
            nxt.setEnabled(any(x > rel + tol and x < c.duration for x in times))

    def refresh_time(self) -> None:
        """Głowica się przesunęła: odświeża tylko pola zależne od czasu (gdy klip ma klatki kluczowe)."""
        if self._loading:
            return
        a = self.audio_clip()
        if a is not None and KF.has_kf(a, "volume") and not self.volume.spin.hasFocus():
            self._loading = True
            try:
                self._load_audio_timed(a)
            finally:
                self._loading = False
        c = self.clip()
        if c is not None and self.g_fx.isVisible():
            self.g_fx.refresh_time()
        if c is None or not KF.has_kf(c):
            return
        if any(w.hasFocus() for w in (self.x, self.y, self.scale.spin, self.rot.spin, self.opacity.spin, *self.crop)):
            return
        self._loading = True
        try:
            self._load_timed(c)
        finally:
            self._loading = False

    def _load_audio_timed(self, a) -> None:
        rel, tol = self._trel(a), self._tol()
        self.volume.set_value(AFX.ui_db(self._value(a, "volume")))
        prev, add, nxt = self.audio_kf_btns
        times = [int(e[0]) for e in KF.kf_list(a, "volume")]
        on = KF.kf_index(a, "volume", rel, tol) is not None
        add.setChecked(on)
        add.setIcon(icon("diamond", KF_ON) if on else icon("diamond"))
        prev.setEnabled(any(x < rel - tol and x >= 0 for x in times))
        nxt.setEnabled(any(x > rel + tol and x < a.duration for x in times))

    def _toggle_kf(self, key: str) -> None:
        c = self._kf_clip(key)
        if c is None:
            return
        rel, tol, uid = self._trel(c), self._tol(), c.uid
        exists = KF.kf_index(c, key, rel, tol) is not None
        value = self._value(c, key)

        uids = self.audio_uids if key == "volume" else [uid]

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
        self.refresh()

    def _jump_kf(self, key: str, direction: int) -> None:
        c = self._kf_clip(key)
        if c is None:
            return
        rel, tol = self._trel(c), self._tol()
        times = [int(e[0]) for e in KF.kf_list(c, key) if 0 <= int(e[0]) < c.duration]
        cand = [x for x in times if (x > rel + tol if direction > 0 else x < rel - tol)]
        if cand:
            self.ws.seek(c.start + (min(cand) if direction > 0 else max(cand)))

    def _set_timed(self, key: str, value: float) -> None:
        """Obrót / krycie: auto-klucz w głowicy albo wartość stała."""
        def fn(c):
            KF.apply_value(c, key, round(float(value), 3), self._trel(c), self._tol())
        self._edit(key, fn)

    # ------------------------------------------------------------------ animacje
    def _apply_anim(self, kind: str, preset_changed: bool = False) -> None:
        if self._loading:
            return
        combo, dur = self.anim[kind]
        pid = combo.currentData() or ""
        if preset_changed and dur is not None and pid:
            self._loading = True
            dur.setValue(ticks_to_s(P.default_dur(pid)))
            self._loading = False
        if dur is not None:
            dur.setEnabled(bool(pid))
        seconds = dur.value() if dur is not None else 0.0

        def fn(c):
            if not pid:
                c.props.pop("anim_" + kind, None)
            elif kind == "loop":
                c.props["anim_loop"] = {"preset": pid}
            else:
                c.props["anim_" + kind] = {"preset": pid, "dur": s_to_ticks(seconds)}
        self._edit("anim_" + kind, fn)

    # ------------------------------------------------------------------ odczyt
    def clip(self):
        if self.uid is None or self.ws.doc is None:
            return None
        return edit.find_clip(self.ws.seq, self.uid)[1]

    def refresh(self) -> None:
        groups = (self.g_text, self.g_pos, self.g_crop, self.g_look, self.g_anim, self.g_speed, self.g_fx,
                  self.g_color)
        trans = self.ws.selected_transition() if self.ws.doc is not None else None
        self.g_trans.setVisible(trans is not None)
        if trans is not None:                        # zaznaczone przejście: tylko jego ustawienia
            self.uid, self.audio_uids = None, []
            self.title.setText(tr("Przejście"))
            self.empty.setVisible(False)
            self.g_audio.setVisible(False)
            for g in groups:
                g.setVisible(False)
            self.g_trans.load(trans)
            return
        c = self.ws.selected_visual_clip() if self.ws.doc is not None else None
        self.uid = c.uid if c is not None else None
        audio = self.ws.selected_audio_clips() if self.ws.doc is not None else []
        self.audio_uids = [a.uid for a in audio]
        self.empty.setVisible(c is None and not audio)
        self.g_audio.setVisible(bool(audio))
        if audio:
            self._load_audio(audio)
        if c is None:
            self.title.setText(audio[0].name or tr("Dźwięk") if audio else "")
            for g in groups:
                g.setVisible(False)
            return
        self._loading = True
        try:
            seq, pool = self.ws.seq, self.ws.doc.pool
            el = is_element(c)
            txt = single_text(c.props.get("element") or {}) if el else None
            self.title.setText(c.name or (tr("Napis") if txt else tr("Klip")))
            self.g_text.setVisible(txt is not None)
            self.g_crop.setVisible(not el)
            self.g_look.setVisible(not el)
            self.g_pos.setVisible(True)
            self.g_anim.setVisible(True)
            self.g_speed.setVisible(not el)
            self.g_fx.setVisible(True)
            self.g_fx.load(c)
            self.g_color.setVisible(not el)
            if not el:
                self.g_color.load(c)
            self.dim.set_value(float(c.props.get("dim", 0) or 0))
            if txt is not None:
                if self.text.toPlainText() != txt["props"].get("text", "") and not self.text.hasFocus():
                    self.text.setPlainText(txt["props"].get("text", ""))
                self.text_color.set_color(txt["props"].get("color", "#ffffff"))
                self._fill_styles()
            self._load_timed(c)
            for kind, (combo, dur) in self.anim.items():
                a = c.props.get("anim_" + kind) or {}
                combo.setCurrentIndex(max(0, combo.findData(a.get("preset", ""))))
                if dur is not None:
                    dur.setValue(ticks_to_s(int(a.get("dur") or P.default_dur(a.get("preset", "")))))
                    dur.setEnabled(bool(a.get("preset")))
            sp = TM.speed(c)
            freeze = TM.is_freeze(c)
            for v, b in self.speed_btns:
                b.setChecked(not freeze and abs(v - sp) < 1e-6)
                b.setEnabled(not freeze)
            self.speed.setValue(sp if not freeze else 1.0)
            self.speed.setEnabled(not freeze)
            self.reverse.setChecked(TM.is_reversed(c))
            self.reverse.setEnabled(not freeze)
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
        finally:
            self._loading = False

    # ------------------------------------------------------------------ dźwięk
    def _load_audio(self, audio: list) -> None:
        a = audio[0]
        self._loading = True
        try:
            self._load_audio_timed(a)
            self.pan.set_value(round(float(a.props.get("pan", 0.0) or 0.0) * 100))
            fi, fo = AFX.fade_ticks(a)
            self.fade_in.setValue(ticks_to_s(fi))
            self.fade_out.setValue(ticks_to_s(fo))
            self.denoise.set_value(round(float(a.props.get("denoise", 0) or 0) * 100))
            g = float(a.props.get("gain_norm", 0.0) or 0.0)
            self.norm_label.setText(tr("korekta {g}").format(g=AFX.format_db(AFX.db_to_gain(g))) if g else "")
            self.b_norm_reset.setVisible(bool(g))
            self.mute.setChecked(all(x.props.get("muted") for x in audio))
            self.b_unlink.setEnabled(any(x.link for x in audio))
        finally:
            self._loading = False
        self.refresh_denoise()

    def refresh_denoise(self) -> None:
        """Pasek postępu odszumiania w tle dla zaznaczonego klipu."""
        a = self.audio_clip()
        ref = self.ws.doc.pool.get(a.media) if a is not None else None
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

    def _edit_audio(self, key: str, fn) -> None:
        if self._loading or not self.audio_uids or self.ws.doc is None:
            return
        uids = list(self.audio_uids)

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

    def _apply_denoise(self, pct: float) -> None:
        def fn(c):
            if pct <= 0:
                c.props.pop("denoise", None)
            else:
                c.props["denoise"] = round(pct / 100, 2)
        self._edit_audio("denoise", fn)
        if pct > 0 and not self._loading:
            self.ws.ensure_denoise()
            self.refresh_denoise()

    def _reset_norm(self) -> None:
        if self.audio_uids:
            uids = list(self.audio_uids)
            self.ws.doc.edit(tr("Usuń korektę głośności"), lambda: [edit.find_clip(self.ws.seq, u)[1].props.pop(
                "gain_norm", None) for u in uids if edit.find_clip(self.ws.seq, u)[1] is not None])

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

    def focus_text(self) -> None:
        if self.g_text.isVisible():
            self.text.setFocus()
            self.text.selectAll()

    # ------------------------------------------------------------------ zapis
    def _edit(self, key: str, fn) -> None:
        if self._loading or self.uid is None or self.ws.doc is None:
            return
        uid = self.uid

        def run():
            c = edit.find_clip(self.ws.seq, uid)[1]
            if c is not None:
                fn(c)
        self.ws.doc.edit_merge(tr("Właściwości klipu"), f"{uid}:{key}", run)

    def _set(self, key: str, value) -> None:
        if isinstance(value, float):
            value = round(value, 3)
        self._edit(key, lambda c: c.props.__setitem__(key, value))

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
        if self.uid is None:
            return
        uid = self.uid
        self.ws.doc.edit(tr("Dopasuj klip"), lambda: fit_clip(self.ws.seq, edit.find_clip(self.ws.seq, uid)[1],
                                                              self.ws.doc.pool, mode))

    def _center(self) -> None:
        seq = self.ws.seq

        def fn(c):
            r = self._value(c, "rect")
            KF.apply_value(c, "rect", [(seq.width - r[2]) / 2, (seq.height - r[3]) / 2, r[2], r[3]],
                           self._trel(c), self._tol())
        self._edit("center", fn)

    def _replace_element(self, key: str, make) -> None:
        def fn(c):
            data = c.props.get("element") or {}
            new = make(data)
            r = clip_rect(self.ws.seq, c, self.ws.doc.pool)
            s = r[2] / float(data.get("w") or 1)               # skala elementu zostaje, środek też
            cx, cy = r[0] + r[2] / 2, r[1] + r[3] / 2
            w, h = new["w"] * s, new["h"] * s
            c.props["element"] = new
            c.props["rect"] = [cx - w / 2, cy - h / 2, w, h]
            if key == "text":
                txt = single_text(new)
                c.name = (txt["props"]["text"].replace("\n", " ")[:40] if txt else c.name)
        self._edit(key, fn)

    def _apply_text(self) -> None:
        text = self.text.toPlainText()
        self._replace_element("text", lambda d: with_text(d, text=text))

    def _apply_text_color(self, color: str) -> None:
        self._replace_element("color", lambda d: with_text(d, props={"color": color, "color_grad": None,
                                                                      "fill_type": "solid"}))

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

    def _facecam(self) -> None:
        c = self.clip()
        if c is not None and not is_element(c) and not c.nested:
            self.facecam_requested.emit(c.media)
