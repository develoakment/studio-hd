"""Grupy panelu „Właściwości” z etapu 7: przejście (rodzaj, kierunek, długość), efekty klipu (lista z kolejnością,
włącz/wyłącz, parametry, klatka kluczowa siły) i kolor (presety + suwaki filtrów z trybu Grafika).

Każda zmiana idzie przez ``ws.doc`` (cofanie); pola liczbowe łączą się w jeden wpis (``edit_merge``)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import ColorButton, SliderSpin
from studio_hd.video import edit
from studio_hd.video import keyframes as KF
from studio_hd.video import transitions as TR
from studio_hd.video import vfilters as VF
from studio_hd.video import vfx as VFX
from studio_hd.video.timeline import frame_ticks, s_to_ticks, ticks_to_s

KF_ON = "#ffd43b"
# suwaki grupy „Kolor”: (typ filtru, parametr, etykieta, podpowiedź, min, max, krok)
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


class _Group(QGroupBox):
    def __init__(self, title: str, ws, parent=None):
        super().__init__(title, parent)
        self.ws = ws
        self.uid: str | None = None
        self._loading = False

    def clip(self):
        if self.uid is None or self.ws.doc is None:
            return None
        return edit.find_clip(self.ws.seq, self.uid)[1]

    def _edit(self, text: str, key: str, fn, merge: bool = True) -> None:
        if self._loading or self.uid is None or self.ws.doc is None:
            return
        uid = self.uid

        def run():
            c = edit.find_clip(self.ws.seq, uid)[1]
            if c is not None:
                fn(c)
        if merge:
            self.ws.doc.edit_merge(tr(text), f"{uid}:{key}", run)
        else:
            self.ws.doc.edit(tr(text), run)


# ---------------------------------------------------------------- przejście

class TransitionGroup(_Group):
    def __init__(self, ws, parent=None):
        super().__init__(tr("Przejście"), ws, parent)
        form = QFormLayout(self)
        self.kind = QComboBox()
        for k, d in TR.KINDS.items():
            self.kind.addItem(tr(d.label), k)
        set_tip(self.kind, "Rodzaj przejścia")
        self.kind.activated.connect(lambda _i: self._set(kind=self.kind.currentData()))
        form.addRow(tr("Rodzaj"), self.kind)
        self.dir = QComboBox()
        for k, label in TR.DIRS.items():
            self.dir.addItem(tr(label), k)
        set_tip(self.dir, "Kierunek przejścia")
        self.dir.activated.connect(lambda _i: self._set(dir=self.dir.currentData()))
        form.addRow(tr("Kierunek"), self.dir)
        self.dur = QDoubleSpinBox()
        self.dur.setRange(0.05, 30)
        self.dur.setDecimals(2)
        self.dur.setSingleStep(0.1)
        self.dur.setSuffix(" s")
        self.dur.setKeyboardTracking(False)
        set_tip(self.dur, "Długość przejścia")
        self.dur.valueChanged.connect(lambda v: self._set(dur=s_to_ticks(v)))
        form.addRow(tr("Długość"), self.dur)
        self.info = QLabel()
        self.info.setStyleSheet("color:#9a9aab;")
        self.info.setWordWrap(True)
        form.addRow(self.info)
        self.b_remove = QPushButton(icon("trash"), tr("Usuń przejście"))
        set_tip(self.b_remove, "Usuń przejście")
        self.b_remove.clicked.connect(self._remove)
        form.addRow(self.b_remove)

    def load(self, uid: str) -> None:
        self.uid = uid
        track, c = edit.find_clip(self.ws.seq, uid)
        tr_ = TR.trans_of(c) if c is not None else None
        if tr_ is None:
            return
        self._loading = True
        try:
            self.kind.setCurrentIndex(max(0, self.kind.findData(tr_["kind"])))
            has_dir = TR.KINDS[tr_["kind"]].dirs
            self.dir.setEnabled(has_dir)
            self.dir.setCurrentIndex(max(0, self.dir.findData(tr_.get("dir", TR.DEFAULT_DIR))))
            self.dur.setValue(ticks_to_s(int(tr_["dur"])))
            lft = TR.left_of(track, c)
            if lft is not None:
                self.dur.setMaximum(max(0.05, ticks_to_s(TR.max_dur(lft, c))))
                self.info.setText(tr("Najdłużej {s} s (połowa krótszego klipu z każdej strony cięcia).").format(
                    s=f"{ticks_to_s(TR.max_dur(lft, c)):.2f}".replace(".", ",")))
        finally:
            self._loading = False

    def _set(self, **fields) -> None:
        key = "trans:" + ",".join(sorted(fields))
        uid = self.uid
        if self._loading or uid is None:
            return
        self.ws.doc.edit_merge(tr("Właściwości przejścia"), f"{uid}:{key}",
                               lambda: edit.set_transition(self.ws.seq, uid, **fields))
        self.load(uid)

    def _remove(self) -> None:
        if self.uid is not None:
            self.ws.remove_transition(self.uid)


# ---------------------------------------------------------------- efekty klipu

class EffectsGroup(_Group):
    def __init__(self, ws, parent=None):
        super().__init__(tr("Efekty"), ws, parent)
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setMaximumHeight(96)
        self.list.currentRowChanged.connect(lambda _r: self._build_params())
        self.list.itemChanged.connect(self._item_toggled)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        self.b_add = QToolButton()
        self.b_add.setIcon(icon("plus"))
        self.b_add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        set_tip(self.b_add, "Dodaj efekt")
        m = QMenu(self.b_add)
        for k in VFX.FX_ORDER:
            m.addAction(tr(VFX.FX[k].label), lambda k=k: self.ws.apply_effect(k, [self.uid] if self.uid else None))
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
        lay.addLayout(row)
        self.params = QWidget()
        self.form = QFormLayout(self.params)
        self.form.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.params)
        self._param_widgets: dict[str, object] = {}
        self._kf_btn: QToolButton | None = None

    def load(self, c) -> None:
        self.uid = c.uid
        self._loading = True
        try:
            row = self.list.currentRow()
            self.list.clear()
            for f in VFX.fx_list(c):
                d = VFX.FX.get(f.get("kind"))
                it = QListWidgetItem(tr(d.label) if d else str(f.get("kind")))
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if f.get("on", True) else Qt.CheckState.Unchecked)
                self.list.addItem(it)
            n = self.list.count()
            self.list.setCurrentRow(min(max(row, 0), n - 1) if n else -1)
        finally:
            self._loading = False
        self._build_params()

    def select_last(self) -> None:
        if self.list.count():
            self.list.setCurrentRow(self.list.count() - 1)

    def _trel(self, c) -> int:
        return max(0, min(self.ws._t() - c.start, c.duration - 1))

    def _tol(self) -> int:
        return int(frame_ticks(self.ws.seq.fps)) // 2

    def _build_params(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        self._param_widgets.clear()
        self._kf_btn = None
        c, i = self.clip(), self.list.currentRow()
        n = self.list.count()
        self.b_up.setEnabled(i > 0)
        self.b_down.setEnabled(0 <= i < n - 1)
        self.b_del.setEnabled(i >= 0)
        if c is None or not 0 <= i < len(VFX.fx_list(c)):
            self.params.setVisible(False)
            return
        f = VFX.fx_list(c)[i]
        d = VFX.FX.get(f.get("kind"))
        if d is None:
            self.params.setVisible(False)
            return
        self.params.setVisible(True)
        self._loading = True
        try:
            for p in d.params:
                if p.kind == "color":
                    w = ColorButton(str(f.get(p.key, p.default)))
                    set_tip(w, "Kolor efektu")
                    w.color_changed.connect(lambda col, k=p.key: self._set_param(k, col))
                    self.form.addRow(tr(p.label), w)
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
                        set_tip(kb, "Klatka kluczowa")
                        kb.clicked.connect(lambda _c=False, k=p.key: self._toggle_kf(k))
                        w.layout().addWidget(kb)
                        self._kf_btn = kb
                    self.form.addRow(tr(p.label), w)
                self._param_widgets[p.key] = w
        finally:
            self._loading = False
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
        if c is None or i < 0 or not KF.has_kf(c, VFX.kf_key(i, "amount")):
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
        self._edit("Parametr efektu", f"fx:{i}:{key}", fn)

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
        self._edit("Usuń klatkę kluczową" if exists else "Dodaj klatkę kluczową", "", fn, merge=False)

    def _item_toggled(self, item: QListWidgetItem) -> None:
        if self._loading:
            return
        i, on = self.list.row(item), item.checkState() == Qt.CheckState.Checked

        def fn(c):
            lst = [dict(f) for f in VFX.fx_list(c)]
            if 0 <= i < len(lst):
                lst[i]["on"] = on
                c.props["fx"] = lst
        self._edit("Włącz / wyłącz efekt", "", fn, merge=False)

    def _move(self, d: int) -> None:
        i = self.list.currentRow()
        j = i + d
        self._edit("Kolejność efektów", "", lambda c: VFX.move_fx(c, i, j), merge=False)
        if 0 <= j < self.list.count():
            self.list.setCurrentRow(j)

    def _remove(self) -> None:
        i = self.list.currentRow()
        if i >= 0:
            self._edit("Usuń efekt", "", lambda c: VFX.remove_fx(c, i), merge=False)


# ---------------------------------------------------------------- kolor

class ColorGroup(_Group):
    def __init__(self, ws, parent=None):
        super().__init__(tr("Kolor"), ws, parent)
        form = QFormLayout(self)
        row = QHBoxLayout()
        self.preset = QComboBox()
        self.preset.addItem(tr("Własne / brak"), "")
        for name in VF.PRESETS:
            self.preset.addItem(tr(name), name)
        set_tip(self.preset, "Preset kolorystyczny")
        self.preset.activated.connect(lambda _i: self._apply_preset(self.preset.currentData() or ""))
        row.addWidget(self.preset, 1)
        self.b_reset = QToolButton()
        self.b_reset.setIcon(icon("refresh"))
        self.b_reset.setAutoRaise(True)
        set_tip(self.b_reset, "Resetuj kolor")
        self.b_reset.clicked.connect(lambda: self._apply_preset(""))
        row.addWidget(self.b_reset)
        form.addRow(tr("Preset"), row)
        self.sliders: dict[tuple[str, str], SliderSpin] = {}
        for ftype, key, label, tip, mn, mx, step in COLOR_ROWS:
            s = SliderSpin(mn, mx, step, 1 if step < 1 else 0)
            set_tip(s.spin, tip)
            set_tip(s.slider, tip)
            s.slider.setMinimumWidth(60)
            s.value_changed.connect(lambda v, ft=ftype, k=key: self._set(ft, k, v))
            form.addRow(tr(label), s)
            self.sliders[(ftype, key)] = s

    def load(self, c) -> None:
        self.uid = c.uid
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

    def _set(self, ftype: str, key: str, v: float) -> None:
        self._edit("Kolor klipu", f"color:{ftype}:{key}", lambda c: VF.set_value(c, ftype, key, round(float(v), 2)))

    def _apply_preset(self, name: str) -> None:
        self._edit("Preset kolorystyczny", "", lambda c: VF.apply_preset(c, name), merge=False)
