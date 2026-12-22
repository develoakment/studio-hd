"""Okno „Animacje social media co X minut”: wybór animacji (po kolei w kółko), platformy, języka, odstępu, pierwszej
animacji i zapasu przed końcem – z podglądem, kiedy się pokażą. Ostatni wzór zapamiętuje się na tym komputerze."""
from __future__ import annotations

import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout)

from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import link_hint
from studio_hd.video import cta as C
from studio_hd.video import cta_schedule as CS

SETTINGS_KEY = "social/auto"
PREVIEW_MAX = 8


def saved_pattern(settings) -> dict | None:
    raw = settings.value(SETTINGS_KEY, "") if settings is not None else ""
    try:
        data = json.loads(raw) if isinstance(raw, str) and raw else None
    except ValueError:
        return None
    return CS.norm_pattern(data) if isinstance(data, dict) else None


def save_pattern(settings, pattern: dict) -> None:
    settings.setValue(SETTINGS_KEY, json.dumps(CS.norm_pattern(pattern), ensure_ascii=False, sort_keys=True))


def _spin(lo: float, hi: float, step: float, dec: int, suffix: str) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setDecimals(dec)
    s.setSuffix(suffix)
    return s


class SocialScheduleDialog(QDialog):
    """``result_action``: "apply" (Wstaw), "remove" (Usuń rozłożone) albo None; wzór – ``pattern()``."""

    place_requested = Signal()               # odnośnik do miejsc bazowych w Ustawieniach

    def __init__(self, pattern: dict | None, end_s: float, existing: int = 0, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Animacje social media co X minut"))
        self.end_s = end_s
        self.result_action: str | None = None
        p = CS.norm_pattern(pattern)
        lay = QVBoxLayout(self)
        info = QLabel(tr("Animacje pojawią się same w stałym rytmie przez cały film – na osobnej ścieżce „Social”. "
                         "Kilka zaznaczonych animacji idzie po kolei w kółko (np. Subskrybuj, Like, Dzwonek…). "
                         "Ponowne „Wstaw” (np. po dograniu materiału) zastępuje poprzednio rozłożone; ręcznie "
                         "wstawione animacje zostają bez zmian."))
        info.setWordWrap(True)
        lay.addWidget(info)
        form = QFormLayout()
        self.templates = QListWidget()
        set_tip(self.templates, "Animacje we wzorze")
        for tid, tpl in C.TEMPLATES.items():
            it = QListWidgetItem(tr(tpl.label))
            it.setData(Qt.ItemDataRole.UserRole, tid)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if tid in p["templates"] else Qt.CheckState.Unchecked)
            self.templates.addItem(it)
        self.templates.setMaximumHeight(200)
        self.templates.itemChanged.connect(lambda _i: self._update())
        form.addRow(tr("Animacje"), self.templates)
        self.platform = QComboBox()
        for key, plat in C.PLATFORMS.items():
            self.platform.addItem(plat.label, key)
        self.platform.setCurrentIndex(max(0, self.platform.findData(p["platform"])))
        set_tip(self.platform, "Platforma animacji")
        form.addRow(tr("Platforma"), self.platform)
        self.lang = QComboBox()
        for key, name in C.LANGS.items():
            self.lang.addItem(name, key)
        self.lang.setCurrentIndex(max(0, self.lang.findData(p["lang"])))
        set_tip(self.lang, "Język animacji")
        form.addRow(tr("Język napisów"), self.lang)
        self.every = _spin(CS.MIN_EVERY_S / 60, 240.0, 0.5, 2, " " + tr("min"))
        self.every.setValue(p["every_s"] / 60)
        set_tip(self.every, "Co ile minut")
        form.addRow(tr("Co"), self.every)
        self.first = _spin(0.0, 240.0, 0.25, 2, " " + tr("min"))
        self.first.setValue(p["first_s"] / 60)
        set_tip(self.first, "Pierwsza animacja po")
        form.addRow(tr("Pierwsza po"), self.first)
        self.end_gap = _spin(0.0, 3600.0, 5.0, 0, " s")
        self.end_gap.setValue(p["end_gap_s"])
        set_tip(self.end_gap, "Zapas przed końcem filmu")
        form.addRow(tr("Bez animacji na ostatnie"), self.end_gap)
        for w in (self.every, self.first, self.end_gap):
            w.valueChanged.connect(lambda _v: self._update())
        lay.addLayout(form)
        self.place_info = link_hint(tr("Animacje pojawią się w swoich miejscach bazowych – osobnych dla filmu 16:9 "
                                       "i Shorta 9:16. Ustawisz je w {link}."),
                                    tr("Ustawienia → Social media → Miejsce bazowe"), self.place_requested.emit)
        lay.addWidget(self.place_info)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setObjectName("Dim")
        lay.addWidget(self.preview)
        row = QHBoxLayout()
        self.b_remove = QPushButton(tr("Usuń rozłożone ({n})").format(n=existing))
        set_tip(self.b_remove, "Usuń rozłożone animacje")
        self.b_remove.setEnabled(existing > 0)
        self.b_remove.clicked.connect(lambda: self._done("remove"))
        row.addWidget(self.b_remove)
        row.addStretch(1)
        self.b_cancel = QPushButton(tr("Anuluj"))
        set_tip(self.b_cancel, "Anuluj")
        self.b_cancel.clicked.connect(self.reject)
        row.addWidget(self.b_cancel)
        self.b_apply = QPushButton(tr("Zastąp") if existing else tr("Wstaw"))
        set_tip(self.b_apply, "Wstaw animacje co X minut")
        self.b_apply.setDefault(True)
        self.b_apply.clicked.connect(lambda: self._done("apply"))
        row.addWidget(self.b_apply)
        lay.addLayout(row)
        self.resize(520, 560)
        self._update()

    def chosen_templates(self) -> list[str]:
        out = []
        for i in range(self.templates.count()):
            it = self.templates.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(it.data(Qt.ItemDataRole.UserRole))
        return out

    def pattern(self) -> dict:
        return CS.norm_pattern({"templates": self.chosen_templates(), "platform": self.platform.currentData(),
                                "lang": self.lang.currentData(), "every_s": self.every.value() * 60,
                                "first_s": self.first.value() * 60, "end_gap_s": self.end_gap.value()})

    def _update(self) -> None:
        if not self.chosen_templates():
            self.preview.setText(tr("Zaznacz co najmniej jedną animację."))
            self.b_apply.setEnabled(False)
            return
        times = CS.plan(self.pattern(), self.end_s)
        self.b_apply.setEnabled(bool(times))
        if not times:
            self.preview.setText(tr("Film ({len}) jest za krótki na ten wzór – zmniejsz „Pierwsza po” albo zapas "
                                    "przed końcem.").format(len=CS.format_time(self.end_s)))
            return
        shown = ", ".join(f"{CS.format_time(t)} {tr(C.TEMPLATES[tpl].label)}" for t, tpl in times[:PREVIEW_MAX])
        more = "…" if len(times) > PREVIEW_MAX else ""
        self.preview.setText(tr("Wstawi {n} animacji w filmie o długości {len}: {list}{more}").format(
            n=len(times), len=CS.format_time(self.end_s), list=shown, more=more))

    def _done(self, action: str) -> None:
        self.result_action = action
        self.accept()
