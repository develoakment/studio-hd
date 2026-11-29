"""Zakładka „Social” we Właściwościach: animacja CTA (szablon, platforma, teksty, kolory, przełączniki, chwila
kliknięcia, profil kanału). Każda zmiana to wpis cofania; pola tekstowe i liczbowe łączą się w jeden wpis."""
from __future__ import annotations

import copy

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton, QVBoxLayout

from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.prop_form import Page, PropForm, hint, spin
from studio_hd.ui.widgets import ColorButton
from studio_hd.video import cta as C
from studio_hd.video.transform import clip_rect, is_element

ACTION = ("button", "button_minimal", "card", "combo")         # przycisk ze stanem „przed / po”
BELL = ("button", "card", "combo")
GLYPH = ("button", "button_minimal", "card", "combo")
LIKE_ICON = ("like", "combo")
COUNTER = ("like", "card")
PROFILE = ("card", "avatar_follow", "comment")
NO_TEXT = ("avatar_follow", "comment", "combo")
TOGGLES = (("cursor", "Kursor"), ("bell", "Dzwonek"), ("counter", "Licznik"), ("glyph", "Ikona platformy"),
           ("dark", "Ciemne tło"))
LIKE_ICONS = {"thumb": "Kciuk", "heart": "Serce"}


class CtaTab(Page):
    key, label = "cta", "Social"

    def __init__(self, ins, parent=None):
        super().__init__(ins, parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        f = self.form = PropForm(columns=1)
        lay.addWidget(f)
        f.section(tr("Animacja"))
        self.template = QComboBox()
        for tid, tpl in C.TEMPLATES.items():
            self.template.addItem(tr(tpl.label), tid)
        set_tip(self.template, "Szablon animacji")
        self.template.activated.connect(self._apply_template)
        f.row(tr("Szablon"), self.template)
        self.platform = QComboBox()
        for key, plat in C.PLATFORMS.items():
            self.platform.addItem(plat.label, key)
        set_tip(self.platform, "Platforma animacji")
        self.platform.activated.connect(self._apply_platform)
        f.row(tr("Platforma"), self.platform)
        self.text = QLineEdit()
        set_tip(self.text, "Tekst animacji")
        self.r_text = f.row(tr("Tekst"), self.text)
        self.done = QLineEdit()
        set_tip(self.done, "Tekst po kliknięciu")
        self.r_done = f.row(tr("Po kliknięciu"), self.done)
        self.comment = QLineEdit()
        set_tip(self.comment, "Treść komentarza")
        self.r_comment = f.row(tr("Komentarz"), self.comment)
        self._timers: dict[str, QTimer] = {}
        for k, w in (("text", self.text), ("done", self.done), ("comment", self.comment)):
            tm = QTimer(self)
            tm.setSingleShot(True)
            tm.setInterval(300)
            tm.timeout.connect(lambda k=k, w=w: self._set(k, w.text()))
            w.textChanged.connect(lambda _t, tm=tm: None if self._loading else tm.start())
            self._timers[k] = tm
        self.click_at = spin(0.5, 600.0, 0.1, 2, " s")
        set_tip(self.click_at, "Chwila kliknięcia")
        self.click_at.valueChanged.connect(lambda v: self._set("click_at", round(float(v), 2)))
        f.row(tr("Kliknięcie po"), self.click_at)
        f.section(tr("Wygląd"))
        self.colors: dict[str, ColorButton] = {}
        rows = {}
        for k, label in (("accent", "Kolor platformy"), ("fg", "Kolor tekstu i ikon"),
                         ("done_color", "Kolor po kliknięciu")):
            b = ColorButton("#ffffff")
            set_tip(b, label)
            b.color_changed.connect(lambda c, k=k: self._set(k, c, merge=False))
            self.colors[k] = b
            rows[k] = f.row(tr(label), b)
        self.r_done_color = rows["done_color"]
        self.like_icon = QComboBox()
        for k, label in LIKE_ICONS.items():
            self.like_icon.addItem(tr(label), k)
        set_tip(self.like_icon, "Ikona like")
        self.like_icon.activated.connect(lambda _i: self._set("icon", self.like_icon.currentData(), merge=False))
        self.r_like_icon = f.row(tr("Ikona like"), self.like_icon)
        self.likes = spin(0, 999_999_999, 1, 0)
        set_tip(self.likes, "Licznik startowy")
        self.likes.valueChanged.connect(lambda v: self._set("likes", int(v)))
        self.r_likes = f.row(tr("Licznik startowy"), self.likes)
        self.toggles: dict[str, QCheckBox] = {}
        self.r_toggles: dict[str, object] = {}
        for k, label in TOGGLES:
            cb = QCheckBox(tr(label))
            set_tip(cb, "Animacja – " + label)
            cb.toggled.connect(lambda on, k=k: self._set(k, bool(on), merge=False))
            self.toggles[k] = cb
            self.r_toggles[k] = f.row("", cb)
        f.section(tr("Profil kanału"))
        self.profile_info = QLabel()
        self.profile_info.setWordWrap(True)
        self.profile_info.setObjectName("Dim")
        f.row(tr("Profil"), self.profile_info)
        self.b_profile = QPushButton(tr("Pobierz profil z Ustawień"))
        set_tip(self.b_profile, "Pobierz profil z Ustawień")
        self.b_profile.clicked.connect(self._refresh_profile)
        f.row("", self.b_profile)
        self.b_avatar = QPushButton(tr("Inny awatar dla tego klipu…"))
        set_tip(self.b_avatar, "Inny awatar dla tego klipu")
        self.b_avatar.clicked.connect(self._pick_avatar)
        f.row("", self.b_avatar)
        f.row("", hint(tr("Awatar, nazwę kanału i @handle ustawisz raz w Ustawieniach → Social media (osobno dla "
                          "każdej platformy). Położenie i skalę zmienisz w zakładce Wideo albo uchwytami na "
                          "podglądzie, wejście i wyjście – w zakładce Animacja.")))
        f.end()

    # ------------------------------------------------------------ Page
    def applies_to(self, ctx) -> bool:
        c = ctx.visual
        return c is not None and ctx.trans is None and is_element(c) and isinstance(c.props.get("cta"), dict)

    def _spec(self) -> dict:
        c = self.clip()
        return (c.props.get("cta") or {}) if c is not None else {}

    def load(self, ctx) -> None:
        s = ctx.visual.props.get("cta") or {}
        tid = s.get("template", C.DEFAULT_TEMPLATE)
        self._loading = True
        try:
            self.template.setCurrentIndex(max(0, self.template.findData(tid)))
            self.platform.setCurrentIndex(max(0, self.platform.findData(s.get("platform", C.DEFAULT_PLATFORM))))
            for k, w in (("text", self.text), ("done", self.done), ("comment", self.comment)):
                if w.text() != str(s.get(k, "")) and not w.hasFocus():
                    w.setText(str(s.get(k, "")))
            self.click_at.setValue(float(s.get("click_at", 1.2) or 1.2))
            for k, b in self.colors.items():
                b.set_color(str(s.get(k) or "#ffffff"))
            self.like_icon.setCurrentIndex(max(0, self.like_icon.findData(s.get("icon", "heart"))))
            self.likes.setValue(int(s.get("likes", 0) or 0))
            for k, cb in self.toggles.items():
                cb.setChecked(bool(s.get(k, k != "bell")))
            prof = s.get("profile") or {}
            parts = [str(prof.get("name") or ""), C.handle_text(prof), str(prof.get("count") or "")]
            info = " · ".join(p for p in parts if p) or tr("brak – ustaw go w Ustawieniach → Social media")
            if prof.get("avatar"):
                info += "\n" + tr("z awatarem")
            self.profile_info.setText(info)
        finally:
            self._loading = False
        self._visibility(tid)

    def _visibility(self, tid: str) -> None:
        def show(w, on: bool):
            w.setVisible(on)
            lab = w.property("form_label")
            if lab is not None:
                lab.setVisible(on)
        show(self.r_text, tid not in NO_TEXT)
        show(self.r_done, tid in ACTION)
        show(self.r_comment, tid == "comment")
        show(self.r_done_color, tid in ACTION)
        show(self.r_like_icon, tid in LIKE_ICON)
        show(self.r_likes, tid == "like")
        show(self.r_toggles["bell"], tid in BELL)
        show(self.r_toggles["counter"], tid in COUNTER)
        show(self.r_toggles["glyph"], tid in GLYPH)
        for w in (self.b_avatar,):
            w.setEnabled(tid in PROFILE)

    def reset_clip(self, c) -> None:
        s = c.props.get("cta") or {}
        c.props["cta"] = C.make_spec(s.get("template", C.DEFAULT_TEMPLATE), s.get("platform", C.DEFAULT_PLATFORM),
                                     s.get("profile"))

    # ------------------------------------------------------------ zmiany
    def _set(self, key: str, value, merge: bool = True) -> None:
        if self._loading:
            return

        def fn(c):
            spec = copy.deepcopy(c.props.get("cta") or {})
            spec[key] = value
            c.props["cta"] = spec
        self._edit(f"cta_{key}", fn, "Animacja social media", merge)

    def _apply_template(self, _i: int) -> None:
        tid = self.template.currentData()
        seq, pool = self.ws.seq, self.ws.doc.pool if self.ws.doc is not None else None

        def fn(c):
            old = c.props.get("cta") or {}
            if old.get("template") == tid:
                return
            r = clip_rect(seq, c, pool)
            ow = float((c.props.get("element") or {}).get("w") or 1)
            c.props["cta"] = C.with_template(old, tid)
            el = C.element_data(tid)
            c.props["element"] = el
            s = r[2] / ow                                # skala zostaje, środek też
            w, h = el["w"] * s, el["h"] * s
            c.props["rect"] = [r[0] + r[2] / 2 - w / 2, r[1] + r[3] / 2 - h / 2, w, h]
            c.name = C.label(c.props["cta"])
        self._edit("cta_template", fn, "Animacja social media", merge=False)

    def _apply_platform(self, _i: int) -> None:
        plat = self.platform.currentData()
        prof = self.ws.social_profile(plat) if hasattr(self.ws, "social_profile") else None

        def fn(c):
            c.props["cta"] = C.with_platform(c.props.get("cta") or {}, plat, prof)
            c.name = C.label(c.props["cta"])
        self._edit("cta_platform", fn, "Animacja social media", merge=False)

    def _refresh_profile(self) -> None:
        plat = self._spec().get("platform", C.DEFAULT_PLATFORM)
        self._set("profile", self.ws.social_profile(plat), merge=False)

    def _pick_avatar(self) -> None:
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        from studio_hd.ui.settings_dialog import import_avatar
        path, _f = QFileDialog.getOpenFileName(self, tr("Wybierz awatar"), "",
                                               tr("Obrazy") + " (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not path:
            return
        saved = import_avatar(path, "clip")
        if not saved:
            QMessageBox.warning(self, tr("Awatar"), tr("Nie udało się wczytać obrazu."))
            return
        prof = dict(self._spec().get("profile") or C.empty_profile())
        prof["avatar"] = saved
        self._set("profile", prof, merge=False)
