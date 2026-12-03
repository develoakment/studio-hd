"""Nagrywanie głosu (etap 28): zakładka „Głos” w bibliotece Trybu Wideo i kontroler nagrywania.

- ``VoicePanel`` – mikrofon, wskaźnik poziomu, czułość, „Test mikrofonu”, tryb dubli, opcje (I/O, odliczanie,
  wyciszenie, normalizacja, Voice to text – wyszarzone), duży przycisk ● Nagraj / ■ Zatrzymaj,
- ``VoiceRecording`` (``ws.voice``) – stan (idle / countdown / recording / testing), ● przy lecącym filmie – start od
  razu, bez odliczania (klip w miejscu mowy – zegar podglądu), przy zatrzymanym – odliczanie i odtwarzanie od głowicy
  albo od In − 2 s (zakres I/O); ● / Spacja kończą komentarz (Spacja – też pauza), Esc odrzuca; skok głowicy kończy
  komentarz przed skokiem. Wstawianie – ``ws.insert_take`` (jeden krok „Nagraj głos”).

Ustawienia (QSettings): ``video/rec_device``, ``video/rec_dir``, ``video/rec_bits``, ``video/rec_latency_ms``,
``video/rec_norm``, ``video/rec_mode``, ``video/rec_countdown``, ``video/rec_mute``, ``video/rec_mute_all``,
``video/rec_io``, ``video/rec_gain``, ``video/rec_tip``, ``video/rec_stt``.
"""
from __future__ import annotations

import math
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QToolButton, QVBoxLayout,
                               QWidget)

from studio_hd.i18n import tr
from studio_hd.ui import theme as _theme
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.video import recorder as R
from studio_hd.video import stt
from studio_hd.video.timeline import TICKS_PER_SECOND, s_to_ticks

REC_COLOR = "#ff4d4f"
PREROLL_S = 2.0                # zakres I/O: odtwarzanie od In − 2 s, zapis od In
COUNTDOWN = 3
LOUD = 0.99                    # szczyt przesterowania („Za głośno”)
REC_MODES = {"new": "Nowa ścieżka (duble zostają)", "replace": "Nadpisz fragment"}
BITS = {16: "WAV 48 kHz mono 16-bit", 24: "WAV 48 kHz mono 24-bit"}
DEFAULTS = {"video/rec_device": "", "video/rec_dir": "", "video/rec_bits": 16, "video/rec_latency_ms": 0,
            "video/rec_norm": True, "video/rec_mode": "new", "video/rec_countdown": True, "video/rec_mute": True,
            "video/rec_mute_all": False, "video/rec_io": False, "video/rec_gain": 100, "video/rec_tip": True,
            "video/rec_stt": False}
SILENT_TEXT = ("Mikrofon nic nie słyszy. Sprawdź, czy nie jest wyciszony, i ustawienia prywatności Windows: "
               "Ustawienia → Prywatność i zabezpieczenia → Mikrofon → „Zezwalaj aplikacjom klasycznym na dostęp "
               "do mikrofonu”.")
HEADPHONES_TEXT = ("Nagrywaj w słuchawkach – inaczej dźwięk filmu z głośników nagra się razem z głosem (albo zaznacz "
                   "„Wycisz cały dźwięk”).")


# ---------------------------------------------------------------- ustawienia

def _b(v) -> bool:
    return v in (True, "true", "True", "1", 1)


def rec_opt(settings, key: str):
    """Wartość ustawienia nagrywania (``video/rec_…``) z typem jak w ``DEFAULTS``."""
    d = DEFAULTS[key]
    v = settings.value(key, d) if settings is not None else d
    if v is None:
        return d
    if isinstance(d, bool):
        return _b(v)
    if isinstance(d, int):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return d
    return str(v)


def rec_bits(settings) -> int:
    return 24 if rec_opt(settings, "video/rec_bits") == 24 else 16


def rec_mode(settings) -> str:
    m = rec_opt(settings, "video/rec_mode")
    return m if m in REC_MODES else "new"


def recordings_dir(settings, project) -> Path:
    """Folder nagrań: „Głos” odcinka (szablon folderów), z Ustawień, inaczej obok projektu „<nazwa> – nagrania”,
    a niezapisany projekt – dane programu."""
    from studio_hd.core.folder_templates import project_dir
    voice = project_dir(project, "voice")
    if voice:
        return Path(voice)
    custom = rec_opt(settings, "video/rec_dir")
    if custom:
        return Path(custom)
    path = getattr(project, "path", None)
    if path:
        p = Path(path)
        return p.parent / f"{p.stem} – nagrania"
    from studio_hd.paths import data_dir
    return data_dir() / "recordings"


def temp_recordings_dir() -> Path:
    from studio_hd.paths import data_root
    return data_root() / "recordings"


def fmt_clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}" if s < 3600 else f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


# ---------------------------------------------------------------- wskaźnik

class MicMeter(QWidget):
    """Poziomy wskaźnik poziomu (−60…0 dBFS): zielony, żółty od −18 dB, czerwony od −6 dB; kreska – szczyt."""

    LO = -60.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.peak = self.rms = 0.0
        self.hold = 0.0
        self._hold_t = 0.0
        self.setFixedHeight(16)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    @classmethod
    def frac(cls, v: float) -> float:
        if v <= 1e-6:
            return 0.0
        return max(0.0, min(1.0, (20 * math.log10(v) - cls.LO) / -cls.LO))

    def set_levels(self, peak: float, rms: float) -> None:
        now = time.perf_counter()
        if peak >= self.hold or now - self._hold_t > 1.2:
            self.hold, self._hold_t = peak, now
        self.peak, self.rms = float(peak), float(rms)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0, 3, 0, -3)
        p.fillRect(r, QColor("#15151a"))
        w = r.width()
        f = self.frac(self.peak)
        for lo, hi, color in ((0.0, self.frac(10 ** (-18 / 20)), "#2f9e44"),
                              (self.frac(10 ** (-18 / 20)), self.frac(10 ** (-6 / 20)), "#f59f00"),
                              (self.frac(10 ** (-6 / 20)), 1.0, "#fa5252")):
            if f > lo:
                p.fillRect(QRectF(r.left() + w * lo, r.top(), w * (min(f, hi) - lo), r.height()), QColor(color))
        if self.hold > 0:
            x = r.left() + w * self.frac(self.hold)
            p.fillRect(QRectF(x - 1, r.top(), 2, r.height()), QColor("#ffffff"))
        p.setPen(QColor("#4a4a58"))
        for db in (-48, -24, -12, -6):
            x = r.left() + w * (db - self.LO) / -self.LO
            p.drawLine(int(x), int(r.bottom()), int(x), int(r.bottom() - 3))
        p.end()


# ---------------------------------------------------------------- panel

class VoicePanel(QWidget):
    """Zakładka „Głos” (``ws.voice_panel``). Opcje zapisują się w ustawieniach od razu."""

    def __init__(self, ctl: "VoiceRecording", parent=None):
        super().__init__(parent)
        self.ctl = ctl
        s = ctl.settings
        outer = QVBoxLayout(self)                     # przewijane – panel nie zabiera wysokości osi czasu
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("SettingsPage")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("SettingsPageBody")
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Mikrofon")))
        self.device = QComboBox()
        self.device.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.device.setMinimumContentsLength(12)
        set_tip(self.device, "Mikrofon")
        self.device.currentIndexChanged.connect(self._device_changed)
        row.addWidget(self.device, 1)
        self.refresh_btn = QToolButton()
        self.refresh_btn.setIcon(icon("refresh"))
        self.refresh_btn.setAutoRaise(True)
        set_tip(self.refresh_btn, "Odśwież listę mikrofonów")
        self.refresh_btn.clicked.connect(self.refresh_devices)
        row.addWidget(self.refresh_btn)
        lay.addLayout(row)
        mrow = QHBoxLayout()
        self.meter = MicMeter()
        mrow.addWidget(self.meter, 1)
        self.loud = QLabel("● " + tr("Za głośno"))
        _theme.set_role(self.loud, "Warn")
        self.loud.setVisible(False)
        mrow.addWidget(self.loud)
        lay.addLayout(mrow)
        grow = QHBoxLayout()
        grow.addWidget(QLabel(tr("Czułość")))
        self.gain = QSlider(Qt.Orientation.Horizontal)
        self.gain.setRange(25, 400)
        self.gain.setValue(rec_opt(s, "video/rec_gain"))
        set_tip(self.gain, "Czułość mikrofonu")
        self.gain.valueChanged.connect(self._gain_changed)
        grow.addWidget(self.gain, 1)
        self.gain_label = QLabel(f"{self.gain.value()} %")
        self.gain_label.setMinimumWidth(40)
        grow.addWidget(self.gain_label)
        self.test_btn = QPushButton(icon("volume"), tr("Test mikrofonu"))
        self.test_btn.setCheckable(True)
        set_tip(self.test_btn, "Test mikrofonu")
        self.test_btn.toggled.connect(ctl.set_testing)
        grow.addWidget(self.test_btn)
        lay.addLayout(grow)
        line = QWidget()
        line.setFixedHeight(1)
        line.setObjectName("Line")
        lay.addWidget(line)
        mrow2 = QHBoxLayout()
        mrow2.addWidget(QLabel(tr("Duble")))
        self.mode = QComboBox()
        for k, label in REC_MODES.items():
            self.mode.addItem(tr(label), k)
        self.mode.setCurrentIndex(max(0, self.mode.findData(rec_mode(s))))
        set_tip(self.mode, "Tryb dubli")
        self.mode.currentIndexChanged.connect(lambda _i: self._save("video/rec_mode", self.mode.currentData()))
        mrow2.addWidget(self.mode, 1)
        lay.addLayout(mrow2)
        self.checks: dict[str, QCheckBox] = {}
        for key, label, tip in (
                ("video/rec_io", "Nagrywaj tylko w zakresie I/O", "Nagrywaj tylko w zakresie I/O"),
                ("video/rec_countdown", "Odliczanie 3 s", "Odliczanie przed nagraniem"),
                ("video/rec_mute", "Wycisz ścieżki z głosem podczas nagrywania", "Wycisz ścieżki z głosem"),
                ("video/rec_mute_all", "Wycisz cały dźwięk (nagrywanie bez słuchawek)", "Wycisz cały dźwięk"),
                ("video/rec_norm", "Normalizuj po nagraniu (−14 LUFS)", "Normalizuj po nagraniu"),
                ("video/rec_stt", "Twórz napisy z nagrania (Voice to text)", "Voice to text")):
            cb = QCheckBox(tr(label))
            cb.setChecked(rec_opt(s, key))
            set_tip(cb, tip)
            cb.toggled.connect(lambda on, k=key: self._save(k, on))
            lay.addWidget(cb)
            self.checks[key] = cb
        self.stt_box = self.checks["video/rec_stt"]
        lay.addSpacing(4)
        self.rec_btn = QPushButton(icon("record", REC_COLOR), tr("Nagraj"))
        self.rec_btn.setObjectName("RecBtn")
        self.rec_btn.setMinimumHeight(38)
        set_tip(self.rec_btn, "Nagraj głos")
        self.rec_btn.clicked.connect(ctl.toggle)
        lay.addWidget(self.rec_btn)
        info = QHBoxLayout()
        self.time_label = QLabel("0:00")
        self.time_label.setObjectName("TimeLabel")
        info.addWidget(self.time_label)
        self.file_label = QLabel("")
        self.file_label.setObjectName("Dim")
        info.addWidget(self.file_label, 1)
        lay.addLayout(info)
        self.warn = QLabel("")
        self.warn.setWordWrap(True)
        _theme.set_role(self.warn, "Warn")
        self.warn.setVisible(False)
        lay.addWidget(self.warn)
        hint = QLabel(tr("● przy lecącym filmie – komentarz od razu, w miejscu mowy. ● / Spacja – koniec (Spacja "
                         "zatrzymuje też film), Esc – odrzuć."))
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self._build_stt(lay)
        lay.addStretch(1)
        ctl.level.connect(self.set_level)
        ctl.state_changed.connect(self.update_state)
        ctl.warning.connect(self.show_warning)
        self._loud_t = 0.0
        self.refresh_devices()
        self.update_state(ctl.state)

    # --- napisy z głosu (etap 29)
    def _build_stt(self, lay) -> None:
        line = QWidget()
        line.setFixedHeight(1)
        line.setObjectName("Line")
        lay.addWidget(line)
        self.stt_btn = QPushButton(icon("text"), tr("Generuj napisy z głosu…"))
        set_tip(self.stt_btn, "Generuj napisy z głosu")
        self.stt_btn.clicked.connect(self.generate_captions)
        lay.addWidget(self.stt_btn)
        self.stt_row = QWidget()
        prow = QHBoxLayout(self.stt_row)
        prow.setContentsMargins(0, 0, 0, 0)
        self.stt_bar = QProgressBar()
        self.stt_bar.setRange(0, 1000)
        self.stt_bar.setFormat(tr("Rozpoznawanie mowy") + " %p%")
        prow.addWidget(self.stt_bar, 1)
        self.stt_cancel = QToolButton()
        self.stt_cancel.setIcon(icon("close"))
        self.stt_cancel.setAutoRaise(True)
        set_tip(self.stt_cancel, "Anuluj rozpoznawanie mowy")
        prow.addWidget(self.stt_cancel)
        self.stt_row.setVisible(False)
        lay.addWidget(self.stt_row)
        jobs = getattr(self.ctl.ws, "stt", None)
        if jobs is not None:
            self.stt_cancel.clicked.connect(jobs.cancel_all)
            jobs.started.connect(lambda _k: self._stt_state())
            jobs.finished.connect(lambda _k, _r: self._stt_state())     # po SttJobs._next (połączony pierwszy)
            jobs.progress.connect(lambda _k, f: self.stt_bar.setValue(int(1000 * f)))

    def _stt_state(self) -> None:
        jobs = getattr(self.ctl.ws, "stt", None)
        busy = jobs is not None and jobs.busy
        self.stt_row.setVisible(busy)
        if busy:
            self.stt_bar.setValue(int(1000 * jobs.fraction))

    def generate_captions(self) -> None:
        """Zaznaczony klip głosu – okno dla klipu; bez zaznaczenia – cała pierwsza ścieżka głosu."""
        ws = self.ctl.ws
        seq = ws.seq
        if seq is None:
            return
        voices = [t for t in seq.audio_stack() if t.voice and t.clips]
        sel = [c for t in voices for c in t.clips if c.uid in ws.timeline.selection]
        if sel:
            ws.voice_to_text(sel[0].uid)
        elif voices:
            ws.voice_to_text(min(voices[0].clips, key=lambda c: c.start).uid, scope="track")
        else:
            ws.status.emit(tr("Brak klipów na ścieżce głosu – nagraj komentarz albo oznacz ścieżkę ikoną "
                              "mikrofonu."))

    # --- urządzenia
    def refresh_devices(self) -> None:
        devs = self.ctl.devices()
        want = rec_opt(self.ctl.settings, "video/rec_device")
        self.device.blockSignals(True)
        self.device.clear()
        self.device.addItem(tr("Domyślny mikrofon systemu"), "")
        for did, name, default in devs:
            self.device.addItem(name + (" ★" if default else ""), did)
        i = self.device.findData(want)
        if want and i < 0:                                   # zapamiętany mikrofon odłączony
            self.show_warning(tr("Mikrofon „{name}” niedostępny – użyto domyślnego.").format(name=want))
        self.device.setCurrentIndex(max(0, i))
        self.device.blockSignals(False)
        self.update_state(self.ctl.state)

    def _device_changed(self, _i: int) -> None:
        self._save("video/rec_device", self.device.currentData() or "")
        if self.ctl.state == "testing":                      # test na nowym urządzeniu
            self.ctl.set_testing(False)
            self.ctl.set_testing(True)

    def _gain_changed(self, v: int) -> None:
        self.gain_label.setText(f"{v} %")
        self._save("video/rec_gain", int(v))
        self.ctl.set_gain(v / 100.0)

    def _save(self, key: str, value) -> None:
        self.ctl.settings.setValue(key, value)

    def load(self) -> None:
        """Ponowne wczytanie opcji (Ustawienia → Zastosuj)."""
        s = self.ctl.settings
        for key, cb in self.checks.items():
            cb.blockSignals(True)
            cb.setChecked(rec_opt(s, key))
            cb.blockSignals(False)
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(max(0, self.mode.findData(rec_mode(s))))
        self.mode.blockSignals(False)
        self.refresh_devices()

    # --- stan
    def set_level(self, peak: float, rms: float) -> None:
        self.meter.set_levels(peak, rms)
        now = time.perf_counter()
        if peak >= LOUD:
            self._loud_t = now
        self.loud.setVisible(now - self._loud_t < 1.5 and self._loud_t > 0)

    def show_warning(self, text: str) -> None:
        self.warn.setText(text)
        self.warn.setVisible(bool(text))

    def update_state(self, state: str) -> None:
        has = self.ctl.available()
        rec = state in ("recording", "countdown")
        self.rec_btn.setText(tr("Zatrzymaj") if rec else tr("Nagraj"))
        self.rec_btn.setIcon(icon("stop" if rec else "record", REC_COLOR))
        self.rec_btn.setEnabled(has or rec)
        set_tip(self.rec_btn, "Zatrzymaj nagrywanie" if rec else
                ("Nagraj głos" if has else "Nie znaleziono mikrofonu"))
        self.test_btn.setEnabled(has and not rec)
        self.test_btn.blockSignals(True)
        self.test_btn.setChecked(state == "testing")
        self.test_btn.blockSignals(False)
        self.device.setEnabled(not rec)
        eng = stt.engine()
        avail = eng.available()
        self.stt_box.setEnabled(avail)
        set_tip(self.stt_box, "Voice to text" if avail else "Voice to text – niedostępne")
        if state == "idle":
            self.meter.set_levels(0.0, 0.0)

    def set_time(self, seconds: float, name: str = "") -> None:
        self.time_label.setText(fmt_clock(seconds))
        if name:
            self.file_label.setText(name)


# ---------------------------------------------------------------- kontroler

class VoiceRecording(QObject):
    """Stan nagrywania głosu dla obszaru roboczego (``ws.voice``)."""

    state_changed = Signal(str)
    level = Signal(float, float)
    warning = Signal(str)

    def __init__(self, ws):
        super().__init__(ws)
        self.ws = ws
        self.settings = ws.settings
        self.state = "idle"
        self.recorder: R.Recorder | None = None
        self.ask = None                              # testy: funkcja(tytuł, tekst) -> bool zamiast okna
        self.last_take: R.Take | None = None
        self.last_clips: list = []
        self._count = 0
        self._go = None
        self._t0 = 0.0
        self._head = 0                               # głowica w chwili startu (bez zegara)
        self._seq_uid = ""
        self._path: Path | None = None
        self._levels: list[float] = []
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)
        self._cd = QTimer(self)
        self._cd.setInterval(1000)
        self._cd.timeout.connect(self._countdown_step)
        self._filter_on = False

    # --- urządzenia
    def devices(self) -> list[tuple[str, str, bool]]:
        if R.Recorder.source_factory is not None:
            return [("fake", "Sztuczny mikrofon", True)]
        return R.input_devices()

    def available(self) -> bool:
        return bool(self.devices())

    def _rec(self) -> R.Recorder:
        if self.recorder is None:
            self.recorder = R.Recorder(self)
            self.recorder.level.connect(self._on_level)
            self.recorder.failed.connect(self._on_failed)
            self.recorder.reached.connect(self._on_reached)
            self.recorder.opened.connect(self._on_opened)
        return self.recorder

    @property
    def busy(self) -> bool:
        return self.state in ("recording", "countdown")

    def _set_state(self, st: str) -> None:
        if st != self.state:
            self.state = st
            self.state_changed.emit(st)
        self.ws.transport.set_recording(st == "recording", st == "countdown")
        self._install_filter(st in ("recording", "countdown"))

    # --- test mikrofonu
    def set_testing(self, on: bool) -> None:
        if on and self.state == "idle" and self.available():
            self.warning.emit("")
            self._rec().start(None, rec_opt(self.settings, "video/rec_device") or None,
                              gain=rec_opt(self.settings, "video/rec_gain") / 100.0)
            self._set_state("testing")
        elif not on and self.state == "testing":
            self._rec().cancel()
            self._set_state("idle")

    def set_gain(self, g: float) -> None:
        if self.recorder is not None:
            self.recorder.set_gain(g)

    # --- start / stop
    def toggle(self) -> None:
        if self.state == "recording":
            self.finish()
        elif self.state == "countdown":
            self.cancel_countdown()
        else:
            self.start()

    def start(self) -> bool:
        ws = self.ws
        if ws.doc is None or ws.player is None:
            return False
        if not self.available():
            ws.status.emit(tr("Nie znaleziono mikrofonu – podłącz go i odśwież listę w zakładce Głos."))
            return False
        if self.state == "testing":
            self.set_testing(False)
        ws.cancel_color_pick()
        player = ws.player
        if player.rate != 1.0:
            ws.set_play_rate(1.0)
            ws.status.emit(tr("Nagrywanie głosu – podgląd przełączony na prędkość 1×."))
        if rec_opt(self.settings, "video/rec_tip") and not _b(self.settings.value("video/rec_tip_shown", False)):
            self.settings.setValue("video/rec_tip_shown", True)
            self.warning.emit(tr(HEADPHONES_TEXT))
        else:
            self.warning.emit("")
        seq = ws.seq
        io = (rec_opt(self.settings, "video/rec_io") and seq.in_point is not None and seq.out_point is not None
              and seq.out_point > seq.in_point)
        if io:
            a, b = seq.in_point, seq.out_point
            frm = max(0, a - s_to_ticks(PREROLL_S))
            go = lambda: self._play_and_record(frm, a, b)                  # noqa: E731
        elif player.playing and player.speed > 0:
            self._begin(None, None)                      # komentarz na żywo: od razu, bez odliczania i bez seek
            return True
        else:
            frm = player.position
            go = lambda: self._play_and_record(frm, None, None)            # noqa: E731
        if player.playing:
            player.pause()
        if rec_opt(self.settings, "video/rec_countdown"):
            self._go = go
            self._count = COUNTDOWN
            ws.preview.set_countdown(self._count)
            self._cd.start()
            self._set_state("countdown")
        else:
            go()
        return True

    def _countdown_step(self) -> None:
        self._count -= 1
        if self._count > 0:
            self.ws.preview.set_countdown(self._count)
            return
        self._cd.stop()
        self.ws.preview.set_countdown(None)
        go, self._go = self._go, None
        if go is not None and self.state == "countdown":
            go()

    def cancel_countdown(self) -> None:
        if self.state != "countdown":
            return
        self._cd.stop()
        self._go = None
        self.ws.preview.set_countdown(None)
        self._set_state("idle")
        self.ws.status.emit(tr("Nagrywanie przerwane."))

    def _play_and_record(self, frm: int, start_at, stop_at) -> None:
        p = self.ws.player
        p.seek(frm)
        p.free_run = stop_at is None
        p.play(keep=True)
        self._begin(start_at, stop_at)

    def _begin(self, start_at, stop_at) -> None:
        ws = self.ws
        p = ws.player
        folder = recordings_dir(self.settings, ws.project)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path = R.next_take_path(folder)
        except OSError as e:
            QMessageBox.warning(ws, tr("Nagraj głos"), tr("Nie można utworzyć folderu nagrań:") + f"\n{folder}\n{e}")
            self._set_state("idle")
            return
        self._path = path
        self._seq_uid = ws.seq.uid
        self._head = p.position
        self._levels = []
        self._t0 = time.perf_counter()
        voices = {t.uid for t in ws.seq.audio_stack() if t.voice}
        p.set_mute(voices if rec_opt(self.settings, "video/rec_mute") else (),
                   rec_opt(self.settings, "video/rec_mute_all"))
        if stop_at is None:
            p.free_run = True
        clock = p.clock_at if p.playing else None
        self._rec().start(path, rec_opt(self.settings, "video/rec_device") or None, clock,
                          rec_opt(self.settings, "video/rec_latency_ms"), start_at, stop_at, rec_bits(self.settings),
                          rec_opt(self.settings, "video/rec_gain") / 100.0)
        p.jump_guard = self._before_jump
        ws.timeline.rec_guard = self._guard_click
        self._set_state("recording")
        self._timer.start()
        self._tick()
        ws.status.emit(tr("Nagrywanie: {name}").format(name=path.stem))

    def _cleanup(self) -> None:
        ws = self.ws
        self._timer.stop()
        p = ws.player
        if p is not None:
            p.jump_guard = None
            p.free_run = False
            p.set_mute((), False)
        ws.timeline.rec_guard = None
        ws.timeline.set_rec_pending(None)
        ws.preview.set_rec_badge(None)
        self._set_state("idle")

    def finish(self) -> list:
        """Koniec komentarza: plik zamknięty, klip na osi (jeden krok „Nagraj głos”); film leci dalej."""
        if self.state != "recording":
            return []
        take = self._rec().stop()
        head = self._head
        self._cleanup()
        self.last_take = take
        self.last_clips = []
        if take is None:
            self.ws.status.emit(tr("Za krótkie nagranie – pominięte."))
            return []
        seq = self.ws._find_seq(self._seq_uid) if self._seq_uid else None
        if seq is None:
            return []
        start = take.start if take.start is not None else head
        clips = self.ws.insert_take(take, rec_mode(self.settings), rec_opt(self.settings, "video/rec_norm"),
                                    start=start, seq=seq)
        self.last_clips = clips
        if clips:
            self.ws.status.emit(tr("Nagrano: {name} ({dur})").format(
                name=Path(take.path).stem, dur=fmt_clock(take.samples / take.rate)))
            if rec_opt(self.settings, "video/rec_stt") and stt.engine().available():
                QTimer.singleShot(0, lambda u=clips[0].uid, q=seq: self.ws.generate_captions([u], seq=q, auto=True))
        return clips

    def discard(self) -> None:
        """Esc: bieżący komentarz odrzucony (plik usunięty), film leci dalej."""
        if self.state == "countdown":
            self.cancel_countdown()
            return
        if self.state != "recording":
            return
        self._rec().cancel()
        self._cleanup()
        self.ws.status.emit(tr("Nagranie odrzucone."))

    def on_paused(self) -> None:
        """Pauza odtwarzania (Spacja, koniec sekwencji, zmiana zakładki) = koniec komentarza."""
        if self.state == "recording":
            self.finish()

    def _before_jump(self) -> None:
        if self.state == "recording":
            self.finish()

    def _guard_click(self) -> bool:
        """Klik na osi w trakcie nagrywania: pytanie „Zatrzymać nagrywanie?” – tak = koniec i klik działa dalej."""
        if self.state != "recording":
            return True
        if not self.confirm_stop():
            return False
        self.finish()
        return True

    def confirm_stop(self) -> bool:
        title, text = tr("Nagraj głos"), tr("Zatrzymać nagrywanie? Nagrany fragment trafi na oś czasu.")
        if self.ask is not None:
            return bool(self.ask(title, text))
        return QMessageBox.question(self.ws, title, text) == QMessageBox.StandardButton.Yes

    def close(self) -> None:
        if self.state == "recording":
            self._rec().cancel()
            self._cleanup()
        elif self.state == "countdown":
            self.cancel_countdown()
        elif self.state == "testing":
            self.set_testing(False)
        if self.recorder is not None:
            self.recorder.close()
            self.recorder = None

    # --- w trakcie
    def _on_level(self, peak: float, rms: float) -> None:
        self.level.emit(peak, rms)
        if self.state == "recording":
            self._levels.append(peak)

    def _on_failed(self, why: str) -> None:
        if why == "silent":
            self.warning.emit(tr(SILENT_TEXT))
            return
        if why.startswith("open:"):
            if self.state == "recording":
                self._cleanup()
            elif self.state == "testing":
                self._set_state("idle")
            self.ws.status.emit(tr("Nie udało się otworzyć mikrofonu.") + " " + why[5:])
            self.warning.emit(tr("Nie udało się otworzyć mikrofonu.") + " " + why[5:])

    def _on_opened(self, name: str, fallback: bool) -> None:
        if fallback:
            self.warning.emit(tr("Mikrofon „{name}” niedostępny – użyto domyślnego.").format(
                name=rec_opt(self.settings, "video/rec_device")))

    def _on_reached(self) -> None:
        """Koniec zakresu I/O: nagranie i odtwarzanie stają same."""
        if self.state == "recording":
            self.finish()
            if self.ws.player is not None:
                self.ws.player.pause()

    def _tick(self) -> None:
        if self.state != "recording":
            return
        ws = self.ws
        el = time.perf_counter() - self._t0
        txt = "● REC " + fmt_clock(el)
        ws.preview.set_rec_badge(txt)
        ws.transport.set_recording(True, False, fmt_clock(el))
        panel = getattr(ws, "voice_panel", None)
        if panel is not None:
            panel.set_time(el, self._path.name if self._path else "")
        cap = self.recorder.capture if self.recorder is not None else None
        start = cap.start if cap is not None and cap.start is not None else None
        now = ws.player.position if ws.player is not None else 0
        if start is None:
            start = self._head if cap is None or cap.start_at is None else cap.start_at
        ws.timeline.set_rec_pending((self._target_track(start, now), start, max(start, now)), self._levels)

    def _target_track(self, a: int, b: int) -> str | None:
        """Ścieżka, na którą trafi nagranie (podgląd na osi); None – nowa ścieżka pod spodem."""
        seq = self.ws.seq
        voices = [t for t in seq.audio_stack() if t.voice and not t.locked] if seq is not None else []
        if rec_mode(self.settings) == "replace" and voices:
            return voices[0].uid
        for t in voices:
            if not t.overlaps(a, max(b, a + 1)):
                return t.uid
        return None

    # --- Esc w całym oknie
    def _install_filter(self, on: bool) -> None:
        app = QApplication.instance()
        if app is None or on == self._filter_on:
            return
        self._filter_on = on
        if on:
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)

    def eventFilter(self, obj, e):
        t = e.type()
        if t in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and e.key() == Qt.Key.Key_Escape \
                and self.busy and isinstance(obj, QWidget) and obj.window() is self.ws.window():
            if t == QEvent.Type.KeyPress:
                self.discard()
            e.accept()
            return True
        return False

    # --- folder nagrań przy pierwszym zapisie
    def move_recordings(self, project_path: str, ask: bool = True) -> int:
        """Nagrania z folderu tymczasowego (projekt bez pliku) przeniesione obok projektu. Zwraca liczbę plików."""
        ws = self.ws
        from studio_hd.core.folder_templates import project_dir
        voice = project_dir(ws.project, "voice") if ws.project is not None else None
        if ws.project is None or (rec_opt(self.settings, "video/rec_dir") and not voice):
            return 0
        tmp = temp_recordings_dir().resolve()
        refs = [r for r in ws.project.media if not r.missing and _inside(r.path, tmp)]
        if not refs:
            return 0
        p = Path(project_path)
        dest = Path(voice) if voice else p.parent / f"{p.stem} – nagrania"
        if ask:
            txt = tr("Przenieść nagrania głosu ({n}) do folderu obok projektu?\n{folder}").format(n=len(refs),
                                                                                                 folder=dest)
            if self.ask is not None:
                if not self.ask(tr("Nagrania głosu"), txt):
                    return 0
            elif QMessageBox.question(ws, tr("Nagrania głosu"), txt) != QMessageBox.StandardButton.Yes:
                return 0
        if ws.player is not None:
            ws.player.reset_readers()                   # Windows nie przeniesie otwartego pliku
        import shutil
        moved = 0
        dest.mkdir(parents=True, exist_ok=True)
        for r in refs:
            src = Path(r.path)
            target = dest / src.name
            if target.exists():
                target = R.next_take_path(dest, src.stem.rsplit(" ", 1)[0] or "Głos")
            try:
                shutil.move(str(src), str(target))
            except OSError:
                continue
            r.path = str(target.resolve())
            moved += 1
        if moved:
            ws.project.mark_structure_dirty()
            if ws.player is not None:
                ws.player.refresh()
        return moved


def _inside(path: str, folder: Path) -> bool:
    try:
        Path(path).resolve().relative_to(folder)
        return True
    except (ValueError, OSError):
        return False
