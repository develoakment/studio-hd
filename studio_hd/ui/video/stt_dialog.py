"""Okno „Generuj napisy z głosu” (etap 29): zakres (klip / ścieżka głosu / zakres I/O), model, język, czas.

Wynik ``options()``: ``{"scope", "model", "language", "output", "translate_model"}``. Bez zainstalowanego modelu –
„Pobierz modele…” (Ustawienia → Mowa i napisy) i wyłączony przycisk Generuj.

Etap 30: „Język napisów” – jak w nagraniu / angielski (Whisper tłumaczy, ścieżka „… (EN)” z własnymi czasami) / oba
(dwa przebiegi). Model bez tłumaczenia (large-v3 turbo) → do angielskiego najlepszy zainstalowany, który tłumaczy;
żadnego – pytanie o pobranie medium (``ask_download``).
"""
from __future__ import annotations

from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video import stt_jobs as J
from studio_hd.video import stt
from studio_hd.video import stt_models as SM
from studio_hd.video import stt_whisper as W

SCOPES = {"clip": "Ten klip", "track": "Cała ścieżka głosu", "range": "Zakres I/O"}
OUTPUTS = {"orig": "Jak w nagraniu", "en": "Angielski", "both": "Oba (nagranie i angielski)"}
SUGGESTED = "medium"                  # do pobrania, gdy żaden zainstalowany model nie tłumaczy


class SttDialog(QDialog):
    def __init__(self, ws, clip_uid: str, parent=None):
        super().__init__(parent or ws)
        self.ws = ws
        self.clip_uid = clip_uid
        self.settings = ws.settings
        self.setWindowTitle(tr("Generuj napisy z głosu"))
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        lay.addLayout(form)
        # zakres
        self.counts = ws.stt_scope_counts(clip_uid)
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        self.scope = QButtonGroup(self)
        self.scope_btn: dict[str, QRadioButton] = {}
        for k, label in SCOPES.items():
            n, secs = self.counts.get(k, (0, 0.0))
            b = QRadioButton(tr(label) + (f"  ({n}, {J.human_time(secs)})" if n else ""))
            b.setEnabled(n > 0)
            set_tip(b, "Zakres napisów z głosu")
            self.scope.addButton(b)
            self.scope_btn[k] = b
            bl.addWidget(b)
        self.scope_btn["clip"].setChecked(True)
        form.addRow(tr("Zakres"), box)
        # model
        row = QHBoxLayout()
        self.model = QComboBox()
        set_tip(self.model, "Model rozpoznawania mowy")
        row.addWidget(self.model, 1)
        self.b_get = QPushButton(icon("export"), tr("Pobierz modele…"))
        set_tip(self.b_get, "Pobierz modele…")
        self.b_get.clicked.connect(self._open_settings)
        row.addWidget(self.b_get)
        form.addRow(tr("Model"), row)
        self.model.currentIndexChanged.connect(lambda _i: self._update())
        # język
        self.language = QComboBox()
        for code, label in stt.LANGUAGES:
            self.language.addItem(tr(label), code)
        self.language.setCurrentIndex(max(0, self.language.findData(J.stt_opt(self.settings, "stt/language"))))
        set_tip(self.language, "Język nagrania")
        form.addRow(tr("Język nagrania"), self.language)
        # język napisów – etap 30
        self.output = QComboBox()
        for k, label in OUTPUTS.items():
            self.output.addItem(tr(label), k)
        set_tip(self.output, "Język napisów")
        self.output_label = QLabel(tr("Język napisów"))
        form.addRow(self.output_label, self.output)
        self.output.currentIndexChanged.connect(lambda _i: self._update())
        self.info = QLabel()
        self.info.setObjectName("Hint")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.b_ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.b_ok.setText(tr("Generuj"))
        set_tip(self.b_ok, "Generuj napisy z głosu")
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText(tr("Anuluj"))
        set_tip(cancel, "Anuluj")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self._fill_models()
        for b in self.scope_btn.values():
            b.toggled.connect(lambda _on: self._update())

    def _fill_models(self) -> None:
        cur = self.model.currentData() or W.effective_model()
        self.model.blockSignals(True)
        self.model.clear()
        for mid in SM.installed():
            m = SM.model(mid) or {}
            self.model.addItem(m.get("name", mid), mid)
        self.model.setCurrentIndex(max(0, self.model.findData(cur)))
        self.model.blockSignals(False)
        self._update()

    def _open_settings(self) -> None:
        self.ws.open_settings("speech")
        J.configure(self.settings)
        self._fill_models()

    def scope_key(self) -> str:
        return next((k for k, b in self.scope_btn.items() if b.isChecked()), "clip")

    def output_key(self) -> str:
        return self.output.currentData() or "orig"

    def translate_model(self) -> str:
        """Model do przebiegu „angielski” (decyzja 3: wybrany, gdy tłumaczy, inaczej najlepszy, który tłumaczy)."""
        return W.translate_model(self.model.currentData() or "")

    def _update(self) -> None:
        has = self.model.count() > 0
        self.model.setEnabled(has)
        self.b_ok.setEnabled(has and stt.engine().available())
        if not has:
            self.info.setText(tr(stt.NO_MODEL) + ".")
            return
        mid = self.model.currentData()
        out = self.output_key()
        dev = W.resolve_device(J.stt_opt(self.settings, "stt/device"))[0]
        secs = self.counts.get(self.scope_key(), (0, 0.0))[1]
        tmid = self.translate_model() if out != "orig" else ""
        runs = ([mid] if out != "en" else []) + ([tmid or SUGGESTED] if out != "orig" else [])
        t, measured = 0.0, True
        for m in runs:
            ti, me = J.estimate(self.settings, m, dev, secs)
            t, measured = t + ti, measured and me
        where = tr("na karcie NVIDIA") if dev == "cuda" else tr("na procesorze")
        txt = tr("Szacowany czas: ok. {t} {where}").format(t=J.human_time(t), where=where)
        if not measured:
            txt += " " + tr("(dokładniej po pierwszym użyciu)")
        txt += ". "
        if out == "orig":
            txt += tr("Napisy trafią na ścieżkę „Napisy – Głos” nad obrazem; poprawione ręcznie nie zostaną "
                      "nadpisane.")
        else:
            if not tmid:
                txt += tr("Żaden zainstalowany model nie tłumaczy na angielski – program zaproponuje pobranie "
                          "modelu medium (1,5 GB).") + " "
            elif tmid != mid:
                name = (SM.model(tmid) or {}).get("name", tmid)
                txt += tr("{model} nie tłumaczy – angielski zrobi {other}.").format(
                    model=(SM.model(mid) or {}).get("name", mid), other=name) + " "
            txt += tr("Angielski trafi na osobną ścieżkę „Napisy – Głos (EN)” z własnymi czasami (Whisper dzieli "
                      "zdania po swojemu).")
            if out == "both":
                txt += " " + tr("Ścieżka EN powstanie ukryta – włączysz ją okiem w nagłówku ścieżki.")
        self.info.setText(txt)

    def ask_download(self) -> bool:
        """Pytanie o pobranie modelu do tłumaczenia (testy podmieniają)."""
        m = SM.model(SUGGESTED) or {}
        size = J.human_size(float(m.get("size_bytes") or 0))
        return QMessageBox.question(self, tr("Tłumaczenie na angielski"), tr(
            "Żaden zainstalowany model nie tłumaczy na angielski (large-v3 turbo tego nie umie). Pobrać model "
            "{name} ({size})? Pobieranie widać w Ustawieniach → Mowa i napisy; potem wygeneruj napisy jeszcze "
            "raz.").format(name=m.get("name", SUGGESTED), size=size)) == QMessageBox.StandardButton.Yes

    def accept(self) -> None:
        if self.output_key() != "orig" and not self.translate_model():
            if self.ask_download():
                J.downloads().start(SUGGESTED)
                self.ws.open_settings("speech")
                J.configure(self.settings)
                self._fill_models()
            if not self.translate_model():
                return
        super().accept()

    def options(self) -> dict:
        return {"scope": self.scope_key(), "model": self.model.currentData() or "",
                "language": self.language.currentData() or "", "output": self.output_key(),
                "translate_model": self.translate_model() if self.output_key() != "orig" else ""}
