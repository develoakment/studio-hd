"""Zakładki Właściwości z etapu 7, od etapu 16 jako strony panelu: „Przejście” (rodzaj, kierunek, długość),
„Efekty” (lista z kolejnością, włącz/wyłącz, parametry, klatka kluczowa siły; kluczowanie koloru – green screen)
i „Kolor” (presety + suwaki filtrów z trybu Grafika, w dwóch kolumnach).

Każda zmiana idzie przez ``ws.doc`` (cofanie); pola liczbowe łączą się w jeden wpis (``edit_merge``)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFormLayout, QHBoxLayout, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.color_pick import PickButton
from studio_hd.ui.video.prop_form import Page, PropForm, hint, spin
from studio_hd.ui.widgets import ColorButton, SliderSpin
from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video import transitions as TR
from studio_hd.video import vfilters as VF
from studio_hd.video import vfx as VFX
from studio_hd.video.timeline import s_to_ticks, ticks_to_s
from studio_hd.video.transform import is_element

KF_ON = "#ffd43b"
# suwaki zakładki „Kolor”: (typ filtru, parametr, etykieta, podpowiedź, min, max, krok)
COLOR_ROWS = [
    ("brightness", "value", "Jasność", "Jasność klipu", -100, 100, 1),
    ("contrast", "value", "Kontrast", "Kontrast klipu", -100, 100, 1),
    ("saturation", "value", "Nasycenie", "Nasycenie klipu", -100, 100, 1),
    ("exposure", "value", "Ekspozycja", "Ekspozycja klipu", -100, 100, 1),
    ("temperature", "value", "Temperatura", "Temperatura barw klipu", -100, 100, 1),
    ("hue", "value", "Odcień", "Odcień klipu", -180, 180, 1),
    ("grayscale", "amount", "Czarno-biały", "Czarno-biały klip", 0, 100, 1),
    ("sepia", "amount", "Sepia", "Sepia klipu", 0, 100, 1),
    ("vignette", "amount", "Winieta", "Winieta klipu", 0, 100, 1),
    ("vignette", "size", "Rozmiar winiety", "Rozmiar winiety", 0, 100, 1),
    ("sharpen", "amount", "Wyostrzenie", "Wyostrzenie klipu", 0, 100, 1),
    ("blur", "radius", "Rozmycie", "Rozmycie klipu (filtr)", 0, 60, 0.5),
]


# ---------------------------------------------------------------- przejście

class TransitionTab(Page):
    key, label = "trans", "Przejście"

    def __init__(self, ins, parent=None):
        super().__init__(ins, parent)
        self.uid: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        f = self.form = PropForm(columns=1)
        lay.addWidget(f)
        f.section(tr("Przejście"))
        self.kind = QComboBox()
        for k, d in TR.KINDS.items():
            self.kind.addItem(tr(d.label), k)
        set_tip(self.kind, "Rodzaj przejścia")
        self.kind.activated.connect(lambda _i: self._set(kind=self.kind.currentData()))
        f.row(tr("Rodzaj"), self.kind)
        self.dir = QComboBox()
        for k, label in TR.DIRS.items():
            self.dir.addItem(tr(label), k)
        set_tip(self.dir, "Kierunek przejścia")
        self.dir.activated.connect(lambda _i: self._set(dir=self.dir.currentData()))
        f.row(tr("Kierunek"), self.dir)
        self.dur = spin(0.05, 30, 0.1, 2, " s")
        self.dur.setMaximumWidth(120)
        set_tip(self.dur, "Długość przejścia")
        self.dur.valueChanged.connect(lambda v: self._set(dur=s_to_ticks(v)))
        f.row(tr("Długość"), self.dur)
        self.info = hint("")
        f.row("", self.info)
        self.b_remove = QPushButton(icon("trash"), tr("Usuń przejście"))
        set_tip(self.b_remove, "Usuń przejście")
        self.b_remove.clicked.connect(self._remove)
        row = QHBoxLayout()
        row.addWidget(self.b_remove)
        row.addStretch(1)
        f.row("", row)
        f.end()

    def applies_to(self, ctx) -> bool:
        return ctx.trans is not None

    def load(self, ctx) -> None:
        self.uid = ctx.trans
        track, c = edit.find_clip(self.ws.seq, self.uid)
        tr_ = TR.trans_of(c) if c is not None else None
        if tr_ is None:
            return
        self._loading = True
        try:
            self.kind.setCurrentIndex(max(0, self.kind.findData(tr_["kind"])))
            self.dir.setEnabled(TR.KINDS[tr_["kind"]].dirs)
            self.dir.setCurrentIndex(max(0, self.dir.findData(tr_.get("dir", TR.DEFAULT_DIR))))
            lft = TR.left_of(track, c)
            if lft is not None:
                self.dur.setMaximum(max(0.05, ticks_to_s(TR.max_dur(lft, c))))
                self.info.setText(tr("Najdłużej {s} s (połowa krótszego klipu z każdej strony cięcia).").format(
                    s=f"{ticks_to_s(TR.max_dur(lft, c)):.2f}".replace(".", ",")))
            self.dur.setValue(ticks_to_s(int(tr_["dur"])))
        finally:
            self._loading = False

    def _set(self, **fields) -> None:
        key = "trans:" + ",".join(sorted(fields))
        uid = self.uid
        if self._loading or uid is None:
            return
        self.ws.doc.edit_merge(tr("Właściwości przejścia"), f"{uid}:{key}",
                               lambda: edit.set_transition(self.ws.seq, uid, **fields))

    def reset_uids(self) -> list[str]:
        return [self.uid] if self.uid else []

    def reset(self) -> bool:
        """Rodzaj, kierunek i długość domyślne (długość z zakładki Przejścia w bibliotece)."""
        uid = self.uid
        if uid is None or self.ws.doc is None:
            return False
        dur = s_to_ticks(float(getattr(self.ws, "trans_dur_s", 0.5)))
        self.ws.doc.edit(tr("Resetuj: {tab}").format(tab=tr(self.label)), lambda: edit.set_transition(
            self.ws.seq, uid, kind=TR.DEFAULT_KIND, dur=dur, dir=TR.DEFAULT_DIR))
        return True

    def _remove(self) -> None:
        if self.uid is not None:
            self.ws.remove_transition(self.uid)


# ---------------------------------------------------------------- efekty klipu

class FxTab(Page):
    key, label = "fx", "Efekty"

    def __init__(self, ins, parent=None):
        super().__init__(ins, parent)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 8)
        outer.setSpacing(14)
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setMinimumWidth(170)
        self.list.setMaximumWidth(240)
        self.list.currentRowChanged.connect(self._on_row)
        self.list.itemChanged.connect(self._item_toggled)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.b_add = QToolButton()
        self.b_add.setIcon(icon("plus"))
        self.b_add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        set_tip(self.b_add, "Dodaj efekt")
        m = QMenu(self.b_add)
        for k in VFX.FX_ORDER:
            m.addAction(tr(VFX.FX[k].label), lambda k=k: self.ws.apply_effect(k, [self.ins.uid] if self.ins.uid
                                                                                else None))
        self.b_add.setMenu(m)
        self.b_up, self.b_down, self.b_del = QToolButton(), QToolButton(), QToolButton()
        self.b_up.setIcon(icon("chevron_up"))
        self.b_down.setIcon(icon("chevron_down"))
        self.b_del.setIcon(icon("trash"))
        set_tip(self.b_up, "Efekt wyżej")
        set_tip(self.b_down, "Efekt niżej")
        set_tip(self.b_del, "Usuń efekt")
        self.b_up.clicked.connect(lambda: self._move(-1))
        self.b_down.clicked.connect(lambda: self._move(1))
        self.b_del.clicked.connect(self._remove)
        for b in (self.b_add, self.b_up, self.b_down, self.b_del):
            b.setAutoRaise(True)
            row.addWidget(b)
        row.addStretch(1)
        left.addLayout(row)
        outer.addLayout(left)
        right = QVBoxLayout()
        self.empty = hint(tr("Klip nie ma efektów. Dodaj efekt przyciskiem + albo przeciągnij kafelek z zakładki "
                             "„Efekty” w bibliotece na klip na osi czasu. Kluczowanie koloru usuwa zielone (albo "
                             "niebieskie) tło nagrania."))
        right.addWidget(self.empty)
        self.params = QWidget()                               # ramka; pola efektu są w ``_body``
        box = QVBoxLayout(self.params)
        box.setContentsMargins(0, 0, 0, 0)
        self._body: QWidget | None = None
        right.addWidget(self.params)
        right.addStretch(1)
        outer.addLayout(right, 1)
        self._kinds: list | None = None                       # rodzaje efektów na liście
        self._built: tuple | None = None                      # czyje pola stoją: (uid klipu, nr efektu, rodzaj)
        self._param_widgets: dict[str, object] = {}
        self._kf_btn: QToolButton | None = None
        self._pick_btn: PickButton | None = None              # pipeta koloru bieżącego efektu (etap 21)

    @property
    def uid(self):
        return self.ins.uid

    def load(self, ctx) -> None:
        lst = VFX.fx_list(ctx.visual)
        kinds = [f.get("kind") for f in lst]
        self._loading = True
        try:
            if kinds != self._kinds:
                row = self.list.currentRow()
                self.list.clear()
                for k in kinds:
                    d = VFX.FX.get(k)
                    it = QListWidgetItem(tr(d.label) if d else str(k))
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    self.list.addItem(it)
                self.list.setCurrentRow(min(max(row, 0), len(kinds) - 1))
                self._kinds = kinds
            for i, f in enumerate(lst):
                self.list.item(i).setCheckState(Qt.CheckState.Checked if f.get("on", True)
                                                else Qt.CheckState.Unchecked)
        finally:
            self._loading = False
        self.empty.setVisible(not lst)
        self._build_params()

    def _on_row(self, _row: int) -> None:
        if not self._loading:                                 # ``load`` buduje pola raz, na końcu
            self._build_params()

    def select_last(self) -> None:
        if self.list.count():
            self.list.setCurrentRow(self.list.count() - 1)

    def reset_clip(self, c) -> None:
        VFX.clear_fx(c)

    def _clear_params(self) -> QFormLayout:
        """Pusty formularz w miejsce poprzedniego. Stare pola znikają przez ``deleteLater``, nigdy od razu
        (``QFormLayout.removeRow``): przebudowa bywa skutkiem zdarzenia jednego z nich, a Qt po obsłudze klawisza
        albo myszy wraca do tego samego obiektu – usunięty kończył program „access violation”."""
        if self._body is not None:
            self.params.layout().removeWidget(self._body)
            self._body.hide()
            self._body.deleteLater()
        self._body = QWidget()
        form = QFormLayout(self._body)
        form.setContentsMargins(0, 0, 0, 0)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(10)
        self.params.layout().addWidget(self._body)
        self._param_widgets.clear()
        self._kf_btn = None
        self._pick_btn = None
        return form

    def _build_params(self) -> None:
        """Pola zaznaczonego efektu. Te same co poprzednio (zmiana wartości, cofnięcie) zostają i dostają tylko nowe
        wartości – inaczej pole traciłoby fokus po każdej cyfrze, a suwak uchwyt w trakcie przeciągania."""
        c, i = self.clip(), self.list.currentRow()
        n = self.list.count()
        self.b_up.setEnabled(i > 0)
        self.b_down.setEnabled(0 <= i < n - 1)
        self.b_del.setEnabled(i >= 0)
        lst = VFX.fx_list(c) if c is not None else []
        f = lst[i] if 0 <= i < len(lst) else None
        d = VFX.FX.get(f.get("kind")) if f is not None else None
        built = (c.uid, i, f.get("kind")) if d is not None else None
        if built is not None and built == self._built:
            self._sync_params(c, i, f, d)
            return
        form = self._clear_params()
        self._built = built
        if d is None:
            self.params.setVisible(False)
            return
        self.params.setVisible(True)
        self._loading = True
        try:
            for p in d.params:
                if p.kind == "color":
                    w = ColorButton(str(f.get(p.key, p.default)))
                    set_tip(w, "Kolor tła do usunięcia" if f.get("kind") == "chroma" else "Kolor efektu")
                    w.color_changed.connect(lambda col, k=p.key: self._set_param(k, col))
                    row = QHBoxLayout()
                    row.addWidget(w)
                    keyed = f.get("kind") == "chroma"        # kolor klucza: próbka klipu bez kluczowania
                    pick = PickButton(self.ws, lambda col, i=i, k=p.key: self._pick_param(i, k, col),
                                      (lambda: self.ins.uid) if keyed else None,
                                      "Pobierz kolor tła z podglądu" if keyed else "Pobierz kolor z podglądu")
                    row.addWidget(pick)
                    self._pick_btn = pick
                    if f.get("kind") == "chroma":            # najczęstsze płótna jednym kliknięciem
                        for text, name, col in ((tr("Zielone tło"), "Zielone tło", "#00b140"),
                                                (tr("Niebieskie tło"), "Niebieskie tło", "#0047bb")):
                            b = QPushButton(text)
                            set_tip(b, name)
                            b.clicked.connect(lambda _c=False, col=col: self._set_param("color", col))
                            row.addWidget(b)
                    row.addStretch(1)
                    box = QWidget()
                    row.setContentsMargins(0, 0, 0, 0)
                    box.setLayout(row)
                    form.addRow(tr(p.label), box)
                else:
                    dec = 2 if p.step < 0.1 else 1 if p.step < 1 else 0
                    w = SliderSpin(p.min, p.max, p.step, dec)
                    w.set_value(float(VFX.param(c, i, p.key, self._trel(c))))
                    set_tip(w.spin, "Parametr efektu")
                    set_tip(w.slider, "Parametr efektu")
                    w.value_changed.connect(lambda v, k=p.key: self._set_param(k, v))
                    if p.key == "amount":
                        kb = QToolButton()
                        kb.setAutoRaise(True)
                        kb.setCheckable(True)
                        kb.setFixedWidth(26)
                        set_tip(kb, "Klatka kluczowa")
                        kb.clicked.connect(lambda _c=False, k=p.key: self._toggle_kf(k))
                        w.layout().addWidget(kb)
                        self._kf_btn = kb
                    else:                                        # wyrównanie z wierszem z przyciskiem ◆
                        pad = QWidget()
                        pad.setFixedWidth(26)
                        w.layout().addWidget(pad)
                    form.addRow(tr(p.label), w)
                self._param_widgets[p.key] = w
        finally:
            self._loading = False
        self._update_kf_btn()

    def _sync_params(self, c, i: int, f: dict, d) -> None:
        for p in d.params:
            w = self._param_widgets[p.key]
            if p.kind == "color":
                w.set_color(str(f.get(p.key, p.default)))
            else:
                w.set_value(float(VFX.param(c, i, p.key, self._trel(c))))
        self._update_kf_btn()

    def _update_kf_btn(self) -> None:
        c, i = self.clip(), self.list.currentRow()
        if self._kf_btn is None or c is None or i < 0:
            return
        on = KF.kf_index(c, VFX.kf_key(i, "amount"), self._trel(c), self._tol()) is not None
        self._kf_btn.setChecked(on)
        self._kf_btn.setIcon(icon("diamond", KF_ON) if on else icon("diamond"))

    def refresh_time(self) -> None:
        c, i = self.clip(), self.list.currentRow()
        if c is None or i < 0 or i >= len(VFX.fx_list(c)) or not KF.has_kf(c, VFX.kf_key(i, "amount")):
            return
        w = self._param_widgets.get("amount")
        if w is not None and not w.spin.hasFocus():
            self._loading = True
            try:
                w.set_value(float(VFX.param(c, i, "amount", self._trel(c))))
            finally:
                self._loading = False
        self._update_kf_btn()

    def _set_param(self, key: str, value) -> None:
        i = self.list.currentRow()
        if i < 0:
            return
        tol = self._tol()

        def fn(c):
            lst = [dict(f) for f in VFX.fx_list(c)]
            if not 0 <= i < len(lst):
                return
            kk = VFX.kf_key(i, key)
            v = round(float(value), 3) if not isinstance(value, str) else value
            if not isinstance(value, str) and KF.has_kf(c, kk):
                KF.set_kf(c, kk, self._trel(c), v, tol=tol)          # auto-klucz
            else:
                lst[i][key] = v
                c.props["fx"] = lst
        self._edit(f"fx:{i}:{key}", fn, "Parametr efektu")

    def _pick_param(self, i: int, key: str, color: str) -> None:
        """Kolor z pipety – osobny krok cofania (kolejne próbki się nie łączą)."""
        def fn(c):
            lst = [dict(f) for f in VFX.fx_list(c)]
            if 0 <= i < len(lst):
                lst[i][key] = color
                c.props["fx"] = lst
        self._edit("", fn, "Kolor z podglądu", merge=False)

    def _toggle_kf(self, key: str) -> None:
        c, i = self.clip(), self.list.currentRow()
        if c is None or i < 0:
            return
        rel, tol, kk = self._trel(c), self._tol(), VFX.kf_key(i, key)
        exists = KF.kf_index(c, kk, rel, tol) is not None
        value = float(VFX.param(c, i, key, rel))

        def fn(k):
            if exists:
                KF.remove_kf(k, rel, (kk,), tol)
            else:
                KF.set_kf(k, kk, rel, value, tol=tol)
        self._edit("", fn, "Usuń klatkę kluczową" if exists else "Dodaj klatkę kluczową", merge=False)

    def _item_toggled(self, item: QListWidgetItem) -> None:
        if self._loading:
            return
        i, on = self.list.row(item), item.checkState() == Qt.CheckState.Checked

        def fn(c):
            lst = [dict(f) for f in VFX.fx_list(c)]
            if 0 <= i < len(lst):
                lst[i]["on"] = on
                c.props["fx"] = lst
        self._edit("", fn, "Włącz / wyłącz efekt", merge=False)

    def _move(self, d: int) -> None:
        i = self.list.currentRow()
        j = i + d
        self._edit("", lambda c: VFX.move_fx(c, i, j), "Kolejność efektów", merge=False)
        if 0 <= j < self.list.count():
            self.list.setCurrentRow(j)

    def _remove(self) -> None:
        i = self.list.currentRow()
        if i >= 0:
            self._edit("", lambda c: VFX.remove_fx(c, i), "Usuń efekt", merge=False)


# ---------------------------------------------------------------- kolor

class ColorTab(Page):
    key, label = "color", "Kolor"

    def __init__(self, ins, parent=None):
        super().__init__(ins, parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        f = self.form = PropForm(columns=2)
        lay.addWidget(f)
        f.section(tr("Preset"))
        self.preset = QComboBox()
        self.preset.addItem(tr("Własne / brak"), "")
        for name in VF.PRESETS:
            self.preset.addItem(tr(name), name)
        set_tip(self.preset, "Preset kolorystyczny")
        self.preset.activated.connect(lambda _i: self._apply_preset(self.preset.currentData() or ""))
        f.row(tr("Preset"), self.preset)
        f.section(tr("Korekcja"))
        self.sliders: dict[tuple[str, str], SliderSpin] = {}
        pending = []
        for ftype, key, label, tip, mn, mx, step in COLOR_ROWS:
            s = SliderSpin(mn, mx, step, 1 if step < 1 else 0)
            set_tip(s.spin, tip)
            set_tip(s.slider, tip)
            s.slider.setMinimumWidth(60)
            s.value_changed.connect(lambda v, ft=ftype, k=key: self._set(ft, k, v))
            self.sliders[(ftype, key)] = s
            pending.append((tr(label), s))
            if len(pending) == 2:
                f.row2(pending[0][0], pending[0][1], pending[1][0], pending[1][1])
                pending = []
        f.end()

    def applies_to(self, ctx) -> bool:
        return ctx.visual is not None and ctx.trans is None and not is_element(ctx.visual)

    def load(self, ctx) -> None:
        c = ctx.visual
        lst = VF.color_list(c)
        self._loading = True
        try:
            for (ftype, key), s in self.sliders.items():
                f = next((x for x in lst if x.get("type") == ftype and x.get("enabled", True)), None)
                d = next(p for p in VF.FILTERS[ftype].params if p.key == key)
                if f is None:
                    v = 0.0 if key in ("value", "amount", "radius") else float(d.default)
                else:
                    v = float(f.get(key, d.default))
                s.set_value(v)
            vign = self.sliders[("vignette", "amount")].value() > 0
            self.sliders[("vignette", "size")].setEnabled(vign)
            self.preset.setCurrentIndex(max(0, self.preset.findData(VF.preset_of(c))))
        finally:
            self._loading = False

    def reset_clip(self, c) -> None:
        c.props.pop("color", None)

    def _set(self, ftype: str, key: str, v: float) -> None:
        self._edit(f"color:{ftype}:{key}", lambda c: VF.set_value(c, ftype, key, round(float(v), 2)), "Kolor klipu")

    def _apply_preset(self, name: str) -> None:
        self._edit("", lambda c: VF.apply_preset(c, name), "Preset kolorystyczny", merge=False)
