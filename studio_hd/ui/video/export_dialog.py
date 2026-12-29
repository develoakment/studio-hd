"""Okno eksportu wideo: plik, zakres, rozdzielczość, jakość, koder, limit rozmiaru; postęp i anulowanie."""
from __future__ import annotations

import inspect
import re
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QToolButton, QVBoxLayout,
                               QWidget)

from studio_hd import diagnostics as diag
from studio_hd.core import folder_templates as FT
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.publish import publish_button, sync_button
from studio_hd.ui.tips import set_tip
from studio_hd.video import export as E
from studio_hd.video.media import format_duration
from studio_hd.video.timeline import MediaPool, Sequence, ticks_to_s


def _fmt_size(n: int) -> str:
    if n >= 1_000_000_000:
        return f"{n / 1e9:.2f} GB".replace(".", ",")
    return f"{n / 1e6:.0f} MB" if n >= 10_000_000 else f"{n / 1e6:.1f} MB".replace(".", ",")


def _clock(seconds: float) -> str:
    s = int(max(0, seconds) + 0.5)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def safe_name(text: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", text).strip(" .") or "film"


# ---------------------------------------------------------------- nazwy plików (wspólny wzorzec)
NAME_KEY = "video/name_pattern"
NAME_PATTERN = "{projekt} - {nazwa}"
_OLD_BATCH_PATTERN = "{sekwencja} – {highlight}"        # dawna wartość domyślna eksportu wsadowego
NAME_VARS = {"projekt": "projekt", "project": "projekt", "nazwa": "nazwa", "name": "nazwa",
             "źródło": "źródło", "zrodlo": "źródło", "source": "źródło", "sekwencja": "źródło",
             "highlight": "highlight"}


def name_pattern(settings: QSettings) -> str:
    """Wzorzec nazw plików eksportu (Ustawienia → Wideo → Eksport). Własny wzorzec eksportu wsadowego sprzed
    wspólnego ustawienia przechodzi tutaj; dawna wartość domyślna – nie."""
    p = str(settings.value(NAME_KEY, "") or "").strip()
    if p:
        return p
    old = str(settings.value("video/batch_pattern", "") or "").strip()
    return old if old and old != _OLD_BATCH_PATTERN else NAME_PATTERN


def file_base(seq: Sequence, project: str = "", pattern: str = NAME_PATTERN) -> str:
    """Nazwa pliku bez rozszerzenia: {projekt}, {nazwa} (sekwencja), {źródło} (film źródłowy Shorta),
    {highlight} (bez highlightu – nazwa sekwencji). Pusta zmienna znika razem z separatorem."""
    o = seq.origin or {}
    values = {"projekt": (project or "").strip(), "nazwa": seq.name,
              "źródło": (o.get("seq_name") or "").strip(), "highlight": (o.get("name") or "").strip() or seq.name}
    return FT.render((pattern or "").strip() or NAME_PATTERN, values, NAME_VARS) or safe_name(seq.name)


def default_dir(settings: QSettings) -> str:
    d = settings.value("video/export_dir", "") or ""
    if d and Path(d).is_dir():
        return d
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation) or str(Path.home())


def fallback_text(bad: str, nxt: str) -> str:
    """Komunikat o zmianie kodera po błędzie."""
    lab = lambda n: tr(E.ENCODER_BY_NAME[n].label) if n in E.ENCODER_BY_NAME else n  # noqa: E731
    return tr("Koder {bad} nie zadziałał na tym komputerze – eksport zaczął się od nowa z koderem {next}.").format(
        bad=lab(bad), next=lab(nxt))


class ExportRunner(QObject):
    """Eksport w zwykłym wątku Pythona (Media Foundation wymaga COM w trybie MTA – inaczej niż wątek GUI Qt)."""

    progress = Signal(int, int, float, float)       # klatka, wszystkie, pozostało (s), kl/s
    stage = Signal(str, float)                      # etap przed obrazem (odszumianie, pomiar głośności), ułamek
    finished = Signal(object)                       # ExportResult
    failed = Signal(str)
    cancelled = Signal()
    notice = Signal(str, str)                       # koder, który zawiódł → następny (etap 10)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancel_event = threading.Event()
        self.thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, fn, *args) -> None:
        self.cancel_event.clear()

        kw = {"progress": lambda *a: self.progress.emit(*a), "cancel": self.cancel_event}
        try:
            params = inspect.signature(fn).parameters
            if "stage" in params:
                kw["stage"] = lambda text, frac: self.stage.emit(text, float(frac))
            if "notice" in params:
                kw["notice"] = lambda bad, nxt: self.notice.emit(bad, nxt)
        except (TypeError, ValueError):
            pass

        job = next((a for a in args if isinstance(a, E.ExportJob)), None)
        if job is not None:                       # raport błędu: co eksportowano i którym koderem (etap 11)
            diag.note("video", export=f"{job.encoder or 'auto'} {job.quality} {job.height or 'seq'}p → {job.path}")

        def run():
            try:
                res = fn(*args, **kw)
            except E.ExportCancelled:
                self.cancelled.emit()
            except E.ExportError as e:
                diag.note("video", export_result=f"{tr('błąd')}: {e}")
                self.failed.emit(tr(str(e)))
            except Exception as e:  # noqa: BLE001
                diag.note("video", export_result=f"{type(e).__name__}: {e}")
                self.failed.emit(f"{type(e).__name__}: {e}")
            else:
                enc = getattr(res, "encoder", "")
                if enc:
                    diag.note("video", export_result=f"OK {enc}", encoder=enc)
                self.finished.emit(res)
        self.thread = threading.Thread(target=run, name="studiohd-export", daemon=True)
        self.thread.start()

    def cancel(self, wait: float = 10.0) -> None:
        self.cancel_event.set()
        if self.thread is not None:
            self.thread.join(wait)


class ExportSettings(QWidget):
    """Wspólne ustawienia eksportu (okno jednego filmu i eksport seryjny): rozdzielczość, jakość, koder, limit
    rozmiaru, normalizacja głośności i szacowany rozmiar.

    ``size=None`` (etap 27 – eksport wielu sekwencji): rozdzielczość i kl/s każdego pliku z jego sekwencji,
    do wyboru tylko „jak każda sekwencja” albo krótszy bok 1080 / 720 px."""

    changed = Signal()

    def __init__(self, size: tuple[int, int] | None, fps, settings: QSettings, parent=None):
        super().__init__(parent)
        self.mixed = size is None
        self.size_wh = (1920, 1080) if size is None else (int(size[0]), int(size[1]))
        self.fps = fps or 60
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.form = form
        self.res = QComboBox()
        w0, h0 = self.size_wh
        from studio_hd.video.formats import fps_label
        if self.mixed:
            self.res.addItem(tr("Jak każda sekwencja"), None)
            for hh in (1080, 720):
                self.res.addItem(tr("{h}p – krótszy bok {h} px").format(h=hh), hh)
            fps_text = tr("jak każda sekwencja")
        else:
            self.res.addItem(tr("Jak sekwencja") + f" – {w0}×{h0}", None)
            for hh in (2160, 1440, 1080, 720):
                if hh < min(w0, h0):
                    w, h = self._size_for(hh)
                    self.res.addItem(f"{w}×{h}", hh)
            fps_text = f"{fps_label(fps)} " + tr("(jak sekwencja)")
        set_tip(self.res, "Rozdzielczość pliku")
        form.addRow(tr("Rozdzielczość"), self.res)
        form.addRow(tr("Klatki na sekundę"), QLabel(fps_text))

        self.quality = QComboBox()
        for q in E.QUALITIES:
            self.quality.addItem(tr(E.QUALITY_LABELS[q]), q)
        self.quality.setCurrentIndex(max(0, self.quality.findData(settings.value("video/quality", "high"))))
        set_tip(self.quality, "Jakość eksportu")
        form.addRow(tr("Jakość"), self.quality)

        self.encoder = QComboBox()
        self.names = E.available_encoders()
        best = self.names[0] if self.names else None
        self.encoder.addItem(tr("Automatycznie") + (f" – {E.ENCODER_BY_NAME[best].label}" if best else ""), None)
        for n in self.names:
            self.encoder.addItem(tr(E.ENCODER_BY_NAME[n].label), n)
        set_tip(self.encoder, "Koder wideo")
        form.addRow(tr("Koder"), self.encoder)

        lim_row = QHBoxLayout()
        self.limit_on = QCheckBox(tr("Limit rozmiaru pliku"))
        set_tip(self.limit_on, "Limit rozmiaru pliku wideo")
        self.limit = QDoubleSpinBox()
        self.limit.setRange(1, 100_000)
        self.limit.setDecimals(0)
        self.limit.setSuffix(" MB")
        lim = float(settings.value("video/limit_mb", 0) or 0)
        self.limit.setValue(lim or 500)
        self.limit_on.setChecked(lim > 0)
        self.limit.setEnabled(lim > 0)
        self.limit_on.toggled.connect(self.limit.setEnabled)
        lim_row.addWidget(self.limit_on)
        lim_row.addWidget(self.limit)
        lim_row.addStretch(1)
        form.addRow("", lim_row)
        self.estimate = QLabel()
        self.estimate.setObjectName("Dim")
        self.estimate.setWordWrap(True)
        form.addRow(tr("Szacowany rozmiar"), self.estimate)
        form.addRow(tr("Dźwięk"), QLabel("AAC 192 kb/s, 48 kHz " + tr("stereo")))
        self.normalize = QCheckBox(tr("Normalizuj głośność (−14 LUFS)"))
        set_tip(self.normalize, "Normalizuj głośność (−14 LUFS)")
        self.normalize.setChecked(str(settings.value("video/normalize", "1")) not in ("0", "false", "False"))
        form.addRow("", self.normalize)
        for w in (self.res, self.quality):
            w.currentIndexChanged.connect(self.changed)
        self.limit_on.toggled.connect(self.changed)
        self.limit.valueChanged.connect(self.changed)
        self.widgets = [self.res, self.quality, self.encoder, self.limit_on, self.limit, self.normalize]
        if not self.names:
            self.estimate.setText(tr("Nie znaleziono działającego kodera H.264."))

    def _size_for(self, height: int | None) -> tuple[int, int]:
        return E.output_size(Sequence("", "", self.size_wh[0], self.size_wh[1]), height)

    def output_size(self) -> tuple[int, int]:
        return self._size_for(self.res.currentData())

    def limit_mb(self) -> float:
        return self.limit.value() if self.limit_on.isChecked() else 0.0

    def apply(self, job: E.ExportJob) -> E.ExportJob:
        """Ustawienia z okna → zadanie eksportu."""
        job.height, job.quality, job.encoder = self.res.currentData(), self.quality.currentData(), \
            self.encoder.currentData()
        job.limit_mb, job.normalize = self.limit_mb(), self.normalize.isChecked()
        return job

    def update_estimate(self, seconds: float, files: int = 1) -> None:
        """Szacowany rozmiar dla ``seconds`` filmu (z limitem – limit × liczba plików)."""
        if not self.names:
            return
        w, h = self.output_size()
        self._show_estimate([(w, h, self.fps, seconds)] if files == 1 else
                            [(w, h, self.fps, seconds / max(1, files))] * files)

    def update_estimate_many(self, items) -> None:
        """Szacowany rozmiar wielu plików ``[(szer., wys., kl/s, sekundy)]`` – każdy w rozmiarze swojej sekwencji."""
        if not self.names:
            return
        hh = self.res.currentData()
        self._show_estimate([(*E.output_size(Sequence("", "", int(w), int(h)), hh), fps, sec)
                             for w, h, fps, sec in items])

    def _show_estimate(self, items) -> None:
        lim = self.limit_mb()
        seconds = sum(sec for *_x, sec in items)
        est = int(lim * 1_000_000 * len(items)) if lim else \
            sum(E.estimate_bytes(w, h, float(fps), sec, self.quality.currentData()) for w, h, fps, sec in items)
        txt = ("≤ " if lim else "≈ ") + _fmt_size(est) + f"  ·  {format_duration(seconds)}"
        if not lim:
            txt += "  ·  " + tr("przybliżony – zależy od treści")
        self.estimate.setText(txt)

    def remember(self, settings: QSettings) -> None:
        settings.setValue("video/quality", self.quality.currentData())
        settings.setValue("video/normalize", "1" if self.normalize.isChecked() else "0")

    def set_enabled(self, on: bool) -> None:
        for w in self.widgets:
            w.setEnabled(on)
        if on:
            self.limit.setEnabled(self.limit_on.isChecked())


class VideoExportDialog(QDialog):
    def __init__(self, seq: Sequence, pool: MediaPool, project_name: str, settings: QSettings, parent=None,
                 project=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Eksport wideo"))
        self.setMinimumWidth(560)
        self.seq, self.pool, self.settings = seq, pool, settings
        self.result_info: E.ExportResult | None = None
        self.project = project               # etap 27: udany eksport całej sekwencji → ``project.record_export``
        # folder odcinka (Film / Shorts) ma pierwszeństwo przed ostatnim folderem eksportu
        self.episode_dir = FT.sequence_dir(project, seq)
        self.runner = ExportRunner(self)
        self.runner.progress.connect(self._on_progress)
        self.runner.finished.connect(self._on_finished)
        self.runner.failed.connect(self._on_failed)
        self.runner.cancelled.connect(self._on_cancelled)
        self.runner.stage.connect(self._on_stage)
        self.runner.notice.connect(self._on_notice)
        self._t0 = 0.0
        self._notices: list[str] = []

        lay = QVBoxLayout(self)
        form = QFormLayout()
        row = QHBoxLayout()
        name = file_base(seq, project_name, name_pattern(settings))
        self.path = QLineEdit(str(Path(self.episode_dir or default_dir(settings)) / f"{name}.mp4"))
        row.addWidget(self.path, 1)
        self.b_browse = QToolButton()
        self.b_browse.setIcon(icon("open"))
        set_tip(self.b_browse, "Wybierz plik wideo")
        self.b_browse.clicked.connect(self._browse)
        row.addWidget(self.b_browse)
        form.addRow(tr("Plik"), row)

        self.range = QComboBox()
        self.range.addItem(tr("Cała sekwencja") + f"  ({format_duration(ticks_to_s(seq.duration))})", "all")
        has_range = seq.in_point is not None or seq.out_point is not None
        a, b_ = self._io()
        self.range.addItem(tr("Zakres I/O") + (f"  ({format_duration(ticks_to_s(b_ - a))})" if has_range else ""), "io")
        if not has_range:
            self.range.model().item(1).setEnabled(False)
        else:
            self.range.setCurrentIndex(1)
        set_tip(self.range, "Zakres eksportu")
        form.addRow(tr("Zakres"), self.range)
        self.chapters = QCheckBox(tr("Zapisz rozdziały YouTube (.txt) obok filmu"))
        set_tip(self.chapters, "Zapisz rozdziały obok filmu")
        self.chapters.setChecked(str(settings.value("video/chapters_txt", "0")) in ("1", "true", "True"))
        self.chapters.setVisible(bool(seq.markers))
        form.addRow("", self.chapters)
        lay.addLayout(form)
        self.opts = ExportSettings((seq.width, seq.height), seq.fps, settings)
        self.res, self.quality, self.encoder = self.opts.res, self.opts.quality, self.opts.encoder
        self.limit_on, self.limit, self.estimate = self.opts.limit_on, self.opts.limit, self.opts.estimate
        self.normalize = self.opts.normalize
        names = self.opts.names
        lay.addWidget(self.opts)
        self.range.currentIndexChanged.connect(self._update_estimate)
        self.opts.changed.connect(self._update_estimate)

        self.progress_box = QWidget()
        pl = QVBoxLayout(self.progress_box)
        pl.setContentsMargins(0, 8, 0, 0)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.status = QLabel()
        self.status.setWordWrap(True)
        pl.addWidget(self.bar)
        pl.addWidget(self.status)
        self.progress_box.setVisible(False)
        lay.addWidget(self.progress_box)

        btns = QHBoxLayout()
        self.b_folder = QPushButton(icon("folder_open"), tr("Pokaż w folderze"))
        set_tip(self.b_folder, "Pokaż w folderze")
        self.b_folder.clicked.connect(self._reveal)
        self.b_open = QPushButton(icon("play"), tr("Odtwórz film"))
        set_tip(self.b_open, "Odtwórz film")
        self.b_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.result_info.path)))
        for b in (self.b_folder, self.b_open):
            b.setVisible(False)
            btns.addWidget(b)
        self.b_publish = publish_button(project, self)
        btns.addWidget(self.b_publish)
        btns.addStretch(1)
        self.b_export = QPushButton(icon("export"), tr("Eksportuj"))
        self.b_export.setObjectName("Primary")
        set_tip(self.b_export, "Eksportuj wideo")
        self.b_export.clicked.connect(self.start)
        self.b_close = QPushButton(tr("Anuluj"))
        set_tip(self.b_close, "Anuluj eksport")
        self.b_close.clicked.connect(self._close_or_cancel)
        btns.addWidget(self.b_export)
        btns.addWidget(self.b_close)
        lay.addLayout(btns)
        self._form_widgets = [self.path, self.range, self.b_browse, self.chapters]
        self._update_estimate()
        if not names:
            self.b_export.setEnabled(False)
            self.estimate.setText(tr("Nie znaleziono działającego kodera H.264."))

    # ------------------------------------------------------------------ ustawienia
    def _io(self) -> tuple[int, int]:
        a = self.seq.in_point or 0
        b = self.seq.out_point if self.seq.out_point is not None else self.seq.duration
        return a, max(a, min(b, self.seq.duration))

    def span(self) -> tuple[int, int]:
        return self._io() if self.range.currentData() == "io" else (0, self.seq.duration)

    def job(self) -> E.ExportJob:
        a, b = self.span()
        return self.opts.apply(E.ExportJob(self.seq, self.pool, self.path.text().strip(), a, b))

    def _update_estimate(self, *_a) -> None:
        a, b = self.span()
        self.opts.update_estimate(ticks_to_s(b - a))

    def _browse(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, tr("Eksport wideo"), self.path.text(), "MP4 (*.mp4)")
        if p:
            if not p.lower().endswith(".mp4"):
                p += ".mp4"
            self.path.setText(p)

    # ------------------------------------------------------------------ eksport
    def start(self) -> None:
        path = self.path.text().strip()
        if not path:
            return
        if not path.lower().endswith(".mp4"):
            path += ".mp4"
            self.path.setText(path)
        if Path(path).exists() and QMessageBox.question(
                self, tr("Eksport wideo"), tr("Plik już istnieje. Zastąpić go?")) != QMessageBox.StandardButton.Yes:
            return
        if not (self.episode_dir and FT.is_inside(path, Path(self.project.path).parent)):
            self.settings.setValue("video/export_dir", str(Path(path).parent))
        self.opts.remember(self.settings)
        if self.seq.markers:
            self.settings.setValue("video/chapters_txt", "1" if self.chapters.isChecked() else "0")
        for w in self._form_widgets:
            w.setEnabled(False)
        self.opts.set_enabled(False)
        self.b_export.setEnabled(False)
        self.b_folder.setVisible(False)
        self.b_open.setVisible(False)
        self.b_publish.setVisible(False)
        self.b_close.setText(tr("Anuluj"))
        self.progress_box.setVisible(True)
        self.bar.setValue(0)
        self.status.setText(tr("Przygotowanie…"))
        self._t0 = time.perf_counter()
        self._notices = []
        self.runner.start(E.export_with_fallback, self.job())

    def _on_notice(self, bad: str, nxt: str) -> None:
        """Koder zawiódł – eksport zaczyna się od nowa na następnym (komunikat zostaje też w podsumowaniu)."""
        msg = fallback_text(bad, nxt)
        self._notices.append(msg)
        self.bar.setValue(0)
        self.status.setText(msg)

    def _on_stage(self, text: str, frac: float) -> None:
        self.bar.setValue(int(1000 * frac))
        self.status.setText(f"{tr(text)}  {int(round(100 * frac))} %")

    def _on_progress(self, frame: int, total: int, eta: float, fps: float) -> None:
        self.bar.setValue(int(1000 * frame / max(1, total)))
        speed = fps / float(self.seq.fps) if self.seq.fps else 0
        self.status.setText(tr("Klatka {f} z {n}  ·  {speed}× czasu rzeczywistego  ·  zostało ok. {eta}").format(
            f=frame, n=total, speed=f"{speed:.1f}".replace(".", ","), eta=_clock(eta)))

    def _finish_ui(self) -> None:
        for w in self._form_widgets:
            w.setEnabled(True)
        self.opts.set_enabled(True)
        self.b_export.setEnabled(True)
        self.b_close.setText(tr("Zamknij"))

    def _on_finished(self, res: E.ExportResult) -> None:
        self.result_info = res
        if self.project is not None and self.span() == (0, self.seq.duration):
            self.project.record_export(self.seq, res.path)
        self._finish_ui()
        self.bar.setValue(1000)
        speed = res.duration / res.seconds if res.seconds else 0
        txt = tr("Gotowe: {name} – {size}, {w}×{h}, wyeksportowano w {t} ({speed}× czasu rzeczywistego, {enc}).").format(
            name=Path(res.path).name, size=_fmt_size(res.size), w=res.width, h=res.height,
            t=_clock(res.seconds), speed=f"{speed:.1f}".replace(".", ","), enc=E.ENCODER_BY_NAME[res.encoder].label)
        if res.lufs_in is not None and res.lufs_in != float("-inf"):
            txt += " " + tr("Głośność: {a} → −14 LUFS (korekta {g}).").format(
                a=f"{res.lufs_in:.1f}".replace(".", ",").replace("-", "−"),
                g=f"{res.gain_db:+.1f} dB".replace(".", ",").replace("-", "−"))
        cp = self.write_chapters(res.path)
        if cp:
            txt += " " + tr("Rozdziały: {name}").format(name=Path(cp).name)
        if self._notices:
            txt = " ".join(self._notices) + "\n" + txt
        self.status.setText(txt)
        self.b_folder.setVisible(True)
        self.b_open.setVisible(True)
        sync_button(self.b_publish, self.project, [res.path])
        self.setMinimumWidth(max(self.minimumWidth(), self.layout().totalMinimumSize().width()))   # pięć przycisków

    def write_chapters(self, video_path: str) -> str | None:
        """Rozdziały YouTube obok filmu (czasy względem początku eksportowanego zakresu)."""
        if not self.seq.markers or not self.chapters.isChecked():
            return None
        from studio_hd.ui.video.chapters_dialog import chapters_for
        from studio_hd.video import chapters as CH
        a, b = self.span()
        chs = chapters_for(self.seq, a, b)
        if not chs:
            return None
        out = Path(video_path).with_name(Path(video_path).stem + " – " + tr("rozdziały") + ".txt")
        try:
            out.write_text(CH.text(chs), encoding="utf-8")
        except OSError:
            return None
        return str(out)

    def _on_failed(self, msg: str) -> None:
        self._finish_ui()
        txt = tr("Eksport nie powiódł się: {msg}").format(msg=msg)
        if self._notices:
            txt = " ".join(self._notices) + "\n" + txt
        self.status.setText(txt)

    def _on_cancelled(self) -> None:
        self._finish_ui()
        self.bar.setValue(0)
        self.status.setText(tr("Eksport anulowany – niedokończony plik został usunięty."))

    def _close_or_cancel(self) -> None:
        if self.runner.running:
            self.status.setText(tr("Anulowanie…"))
            self.runner.cancel()
            return
        self.reject()

    def _reveal(self) -> None:
        if self.result_info:
            from studio_hd.ui.asset_browser import reveal_in_explorer
            reveal_in_explorer(self.result_info.path)

    def closeEvent(self, e):
        if self.runner.running:
            if QMessageBox.question(self, tr("Eksport wideo"), tr("Przerwać eksport?")) != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.runner.cancel()
        super().closeEvent(e)

    def reject(self):
        if self.runner.running:
            self._close_or_cancel()
            return
        super().reject()

    def wait(self, timeout: float = 120.0) -> bool:
        """Do testów: czeka na koniec eksportu (przetwarzając zdarzenia)."""
        from PySide6.QtWidgets import QApplication
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QApplication.processEvents()
            if not self.runner.running:
                QApplication.processEvents()
                return True
            time.sleep(0.01)
        return False
