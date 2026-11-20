"""Panel „Właściwości” zaznaczonego klipu: tekst i styl napisu, położenie, skala, obrót, krycie, kadr, maska,
obrys, cień. Zmiany w polach liczbowych łączą się w jeden wpis cofania (strzałki, kółko myszy)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import ColorButton, SliderSpin
from studio_hd.video import edit
from studio_hd.video.elements import single_text, with_text
from studio_hd.video.transform import (MASKS, clip_rect, cropped_size, fit_clip, is_element, normalized_crop,
                                       scaled_about_center, vprop)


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
        form.addRow(tr("X / Y"), xy)
        self.scale = SliderSpin(1, 400, 1, 0, " %")
        set_tip(self.scale.spin, "Skala klipu")
        set_tip(self.scale.slider, "Skala klipu")
        form.addRow(tr("Skala"), self.scale)
        self.rot = SliderSpin(-180, 180, 1, 1, "°")
        set_tip(self.rot.spin, "Obrót klipu")
        set_tip(self.rot.slider, "Obrót klipu")
        form.addRow(tr("Obrót"), self.rot)
        self.opacity = SliderSpin(0, 100, 1, 0, " %")
        set_tip(self.opacity.spin, "Krycie klipu")
        set_tip(self.opacity.slider, "Krycie klipu")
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
        cg.addWidget(self.b_facecam, 2, 0, 1, 4)
        lay.addWidget(self.g_crop)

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
        lay.addWidget(self.g_look)
        lay.addStretch(1)

        self.x.valueChanged.connect(lambda _v: self._apply_pos())
        self.y.valueChanged.connect(lambda _v: self._apply_pos())
        self.scale.value_changed.connect(self._apply_scale)
        self.rot.value_changed.connect(lambda v: self._set("rot", v))
        self.opacity.value_changed.connect(lambda v: self._set("opacity", v))
        self.refresh()

    # ------------------------------------------------------------------ odczyt
    def clip(self):
        if self.uid is None or self.ws.doc is None:
            return None
        return edit.find_clip(self.ws.seq, self.uid)[1]

    def refresh(self) -> None:
        c = self.ws.selected_visual_clip() if self.ws.doc is not None else None
        self.uid = c.uid if c is not None else None
        groups = (self.g_text, self.g_pos, self.g_crop, self.g_look)
        self.empty.setVisible(c is None)
        if c is None:
            self.title.setText("")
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
            if txt is not None:
                if self.text.toPlainText() != txt["props"].get("text", "") and not self.text.hasFocus():
                    self.text.setPlainText(txt["props"].get("text", ""))
                self.text_color.set_color(txt["props"].get("color", "#ffffff"))
                self._fill_styles()
            r = clip_rect(seq, c, pool)
            self.x.setValue(r[0] + r[2] / 2)
            self.y.setValue(r[1] + r[3] / 2)
            nat_w, _nh = cropped_size(c, pool)
            self.scale.set_value(round(100 * r[2] / nat_w, 1))
            self.rot.set_value(float(vprop(c, "rot")))
            self.opacity.set_value(float(vprop(c, "opacity")))
            for s, v in zip(self.crop, vprop(c, "crop")):
                s.setValue(float(v) * 100)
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
            r = clip_rect(self.ws.seq, c, self.ws.doc.pool)
            c.props["rect"] = [cx - r[2] / 2, cy - r[3] / 2, r[2], r[3]]
        self._edit("pos", fn)

    def _apply_scale(self, pct: float) -> None:
        def fn(c):
            r = clip_rect(self.ws.seq, c, self.ws.doc.pool)
            nat_w, _nh = cropped_size(c, self.ws.doc.pool)
            c.props["rect"] = scaled_about_center(r, (pct / 100 * nat_w) / r[2])
        self._edit("scale", fn)

    def _apply_crop(self, _i: int) -> None:
        vals = normalized_crop([s.value() / 100 for s in self.crop])

        def fn(c):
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
            r = clip_rect(seq, c, self.ws.doc.pool)
            c.props["rect"] = [(seq.width - r[2]) / 2, (seq.height - r[3]) / 2, r[2], r[3]]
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
        if c is not None and not is_element(c):
            self.facecam_requested.emit(c.media)
