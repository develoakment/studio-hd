"""Obszar roboczy trybu Wideo: podgląd + transport, znaczniki, pasek narzędzi i oś czasu."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from fractions import Fraction
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QImage, QKeySequence
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
                               QMessageBox, QPlainTextEdit, QProgressDialog, QSizePolicy, QSpinBox, QSplitter,
                               QStackedWidget, QTextEdit, QToolBar, QToolButton, QVBoxLayout, QWidget)

from studio_hd import diagnostics as diag
from studio_hd.i18n import tr
from studio_hd.ui import loading as L
from studio_hd.ui import sys_clipboard as SCB
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.inspector import ClipInspector
from studio_hd.ui.video import keymap as KM
from studio_hd.ui.video.keymap import KEYS
from studio_hd.ui.video.markers_panel import MarkersPanel
from studio_hd.ui.video.preview import PLAY_RATE_KEY, FullscreenPreview, PreviewWidget, TransportBar, play_rate
from studio_hd.ui.video.preview_edit import PreviewEditor
from studio_hd.ui.video.script_window import style_icon
from studio_hd.ui.video.proxy_jobs import HwCheckJob, ProxyJobs, hw_result, proxy_limit_gb
from studio_hd.ui.video.timeline_view import NEW_AUDIO, NEW_VISUAL, TimelinePanel, track_label
from studio_hd.ui.video.visuals import MediaVisuals, default_anims, script_duration, wave_scale, wave_style
from studio_hd.video import audiofx as AFX
from studio_hd.video import clipboard as CB
from studio_hd.video import edit
from studio_hd.video import nesting
from studio_hd.video import presets as P
from studio_hd.video import hwcheck as HW
from studio_hd.video import proxy
from studio_hd.video import script as SC
from studio_hd.video import export as vexport
from studio_hd.video import elements as velements
from studio_hd.video import timemap as TM
from studio_hd.video.compositor import Compositor
from studio_hd.video.transform import is_visual
from studio_hd.video.document import SequenceDocument
from studio_hd.video.media import MediaError, format_duration
from studio_hd.video.playback import Player, step_rate
from studio_hd.video.timeline import Clip, MediaRef, Sequence, frame_ticks, s_to_ticks, snap_to_frame, ticks_to_s

# presety sekwencji – w lekkim module (okno startowe nie importuje workspace.py)
from studio_hd.video.formats import FPS_CHOICES, SEQ_PRESETS, fps_label  # noqa: E402,F401


def find_data(combo: QComboBox, value) -> int:
    """Indeks pozycji z danymi == value. ``QComboBox.findData`` nie porównuje obiektów Pythona (Fraction, krotki)."""
    for i in range(combo.count()):
        if combo.itemData(i) == value:
            return i
    return -1


class SequenceDialog(QDialog):
    """Nowa sekwencja albo jej ustawienia (nazwa, rozdzielczość, klatki na sekundę)."""

    def __init__(self, parent=None, seq: Sequence | None = None, name: str = ""):
        super().__init__(parent)
        self.setWindowTitle(tr("Ustawienia sekwencji") if seq else tr("Nowa sekwencja"))
        form = QFormLayout(self)
        self.name = QLineEdit(seq.name if seq else name)
        form.addRow(tr("Nazwa"), self.name)
        self.preset = QComboBox()
        self.preset.addItem(tr("Własne"), None)
        for label, w, h, fps in SEQ_PRESETS:
            self.preset.addItem(tr(label), (w, h, fps))
        set_tip(self.preset, "Format sekwencji")
        form.addRow(tr("Format"), self.preset)
        self.w = QSpinBox()
        self.h = QSpinBox()
        for s in (self.w, self.h):
            s.setRange(16, 7680)
            s.setSingleStep(2)
        row = QHBoxLayout()
        row.addWidget(self.w)
        row.addWidget(self.h)
        form.addRow(tr("Rozdzielczość"), row)
        self.fps = QComboBox()
        for label, v in FPS_CHOICES:
            self.fps.addItem(label, v)
        form.addRow(tr("Klatki na sekundę"), self.fps)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.preset.currentIndexChanged.connect(self._apply_preset)
        if seq:
            self.w.setValue(seq.width)
            self.h.setValue(seq.height)
            self._set_fps(seq.fps)
            self._match_preset()
        else:
            self.preset.setCurrentIndex(1)
        self.w.valueChanged.connect(self._match_preset)
        self.h.valueChanged.connect(self._match_preset)
        self.fps.currentIndexChanged.connect(self._match_preset)

    def _set_fps(self, fps: Fraction) -> None:
        i = find_data(self.fps, fps)
        if i < 0:
            self.fps.addItem(fps_label(fps), fps)
            i = self.fps.count() - 1
        self.fps.setCurrentIndex(i)

    def _apply_preset(self, i: int) -> None:
        d = self.preset.itemData(i)
        if d:
            w, h, fps = d
            for s in (self.w, self.h, self.fps):
                s.blockSignals(True)
            self.w.setValue(w)
            self.h.setValue(h)
            self._set_fps(fps)
            for s in (self.w, self.h, self.fps):
                s.blockSignals(False)

    def _match_preset(self, *_a) -> None:
        cur = (self.w.value(), self.h.value(), self.fps.currentData())
        self.preset.blockSignals(True)
        i = find_data(self.preset, cur)
        self.preset.setCurrentIndex(i if i >= 0 else 0)
        self.preset.blockSignals(False)

    def values(self) -> tuple[str, int, int, Fraction]:
        w, h = self.w.value(), self.h.value()
        return (self.name.text().strip() or tr("Sekwencja"), w - w % 2, h - h % 2, self.fps.currentData())



GRAPHICS_MIME = "application/x-studiohd-items"      # obiekty z płótna Grafiki (``main_window.ITEMS_MIME``)


class PasteAttributesDialog(QDialog):
    """„Wklej atrybuty” (Ctrl+Alt+V): które grupy właściwości klipu ze schowka przenieść na zaznaczone klipy."""

    def __init__(self, available: dict[str, bool], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Wklej atrybuty"))
        lay = QVBoxLayout(self)
        hint = QLabel(tr("Wybrane właściwości klipu ze schowka zastąpią właściwości zaznaczonych klipów."))
        hint.setWordWrap(True)
        hint.setObjectName("Hint")
        lay.addWidget(hint)
        self.checks: dict[str, QCheckBox] = {}
        for key, (label, _keys, _kf) in CB.ATTR_GROUPS.items():
            if key not in available:
                continue
            cb = QCheckBox(tr(label))
            cb.setChecked(bool(available[key]))
            set_tip(cb, label)
            self.checks[key] = cb
            lay.addWidget(cb)
        if not self.checks:
            lay.addWidget(QLabel(tr("Klip w schowku nie ma atrybutów do wklejenia.")))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Wklej"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def groups(self) -> list[str]:
        return [k for k, cb in self.checks.items() if cb.isChecked()]

def _loading(frac: float) -> None:
    """Etap 34: pasek okna wczytywania przesuwa się w trakcie budowy Trybu Wideo (tylko przerysowanie)."""
    L.report(tr("Uruchamianie Trybu Wideo…"), frac, pump=False)


class DenoiseJobs(QObject):
    """Odszumianie ścieżek w tle (jedna na raz). Mikser sam zauważa gotowy plik w cache."""

    progress = Signal(str, float)            # klucz „sygnatura:ścieżka”, ułamek
    finished = Signal(str, bool)             # klucz, czy się udało

    def __init__(self, parent=None):
        super().__init__(parent)
        self.queue: list[tuple] = []
        self.running: str | None = None
        self.state: dict[str, float] = {}    # klucz → postęp (0–1) dla zadań w kolejce i w toku
        self.cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.finished.connect(self._next)

    @staticmethod
    def key(ref, track: int) -> str:
        return f"{ref.signature}:{track}"

    def add(self, ref, track: int) -> None:
        k = self.key(ref, track)
        if k in self.state or AFX.denoise_path(ref.signature, track).exists():
            return
        self.state[k] = 0.0
        self.queue.append((ref, track))
        if self.running is None:
            self._next()

    def _next(self, *_a) -> None:
        if self.running is not None and self.running in self.state:
            self.state.pop(self.running, None)
        self.running = None
        if not self.queue or self.cancel.is_set():
            return
        ref, track = self.queue.pop(0)
        k = self.key(ref, track)
        self.running = k

        def run():
            ok = True
            try:
                AFX.build_denoised(ref, track, lambda d, n: self.progress.emit(k, d / max(1, n)), self.cancel)
            except Exception:  # noqa: BLE001 – uszkodzony plik / anulowanie: miks zostaje z oryginałem
                ok = False
            self.finished.emit(k, ok)
        self._thread = threading.Thread(target=run, name="studiohd-denoise", daemon=True)
        self._thread.start()

    def wait(self, timeout: float = 60.0) -> bool:
        """Do testów: czeka, aż kolejka się opróżni (przetwarzając zdarzenia)."""
        import time
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            QApplication.processEvents()
            if self.running is None and not self.queue:
                return True
            time.sleep(0.01)
        return False

    def stop(self) -> None:
        self.cancel.set()
        self.queue.clear()
        if self._thread is not None:
            self._thread.join(5)


class VideoWorkspace(QWidget):
    status = Signal(str)
    active_stack_changed = Signal(object)        # QUndoStack bieżącej sekwencji
    dirty_changed = Signal()
    sequences_changed = Signal()                 # dodanie/usunięcie sekwencji (zmiana struktury projektu)
    frame_to_graphics = Signal(int)              # id assetu z klatką – główne okno wstawia ją do miniatury

    def __init__(self, lib=None, settings: QSettings | None = None, parent=None, audio: bool | None = None):
        super().__init__(parent)
        self.lib = lib
        self.settings = settings or QSettings("StudioHD", "StudioHD")
        self.audio = (os.environ.get("STUDIOHD_NO_AUDIO") != "1") if audio is None else audio
        self.project = None
        self.undo_group = None
        self.docs: dict[str, SequenceDocument] = {}
        self._trail: list[str] = []          # uid sekwencji nadrzędnych (otwarcie zagnieżdżonej dwuklikiem)
        self.doc: SequenceDocument | None = None
        self.player: Player | None = None
        self.visuals = MediaVisuals(self)
        self.auto_match: set[str] = set()       # sekwencje utworzone automatycznie – dopasowanie bez pytania
        self.ask_match = True
        self._fullscreen: FullscreenPreview | None = None
        self._resume_after_scrub = False
        self._hl_start: int | None = None        # początek highlightu po pierwszym H
        self.scheme = KM.find(self.settings).sid
        self.actions_by_id: dict[str, QAction] = {}
        self.script_window = None              # okno Scenariusza (etap 24), tworzone przy pierwszym otwarciu
        # etap 27: „zmieniona od eksportu” – numer zmiany stosu cofania każdej sekwencji i skrót liczony raz na zmianę
        self._rev: dict[str, int] = {}
        self._sig_cache: dict[str, tuple] = {}
        self.denoise = DenoiseJobs(self)
        self.denoise.finished.connect(self._denoise_done)
        from studio_hd.ui.video import stt_jobs as STJ      # etap 29: rozpoznawanie mowy w osobnym procesie
        STJ.configure(self.settings)
        self.stt = STJ.SttJobs(self)
        self.stt.finished.connect(self._stt_done)
        self.stt.info.connect(self._stt_info)
        self._stt_pending: dict[str, dict] = {}
        # etap 10: pliki podglądowe i ocena sprzętu w tle
        self.proxies = ProxyJobs(self.settings, self)
        self.proxies.changed.connect(self._proxies_changed)
        self.proxies.progress.connect(lambda *_a: self.timeline.update())
        self.proxies.finished.connect(self._proxy_done)
        self.hwjob = HwCheckJob(self.settings, self)
        self.hwjob.finished.connect(self._hw_done)
        self.hw_box: QMessageBox | None = None
        from studio_hd.ui.video import task_tray as TT     # etap 33: bloczek „Zadania w tle”
        self.tasks = TT.TaskCenter(self)
        self._note_diagnostics()
        self.meter_timer = QTimer(self)
        self.meter_timer.setInterval(33)
        self.meter_timer.timeout.connect(self._update_meters)
        self._build_ui()
        _loading(0.6)
        self._build_actions()
        self._build_toolbar()
        _loading(0.65)
        self.timeline.proxy_jobs = self.proxies
        self._apply_hw_defaults(hw_result(self.settings))
        self.sequences_changed.connect(self.library.schedule_refresh)
        self.task_tray = TT.wire(self)

    # ================================================================ budowa
    def _build_ui(self) -> None:
        """Układ jak w Filmorze (etap 15): u góry [biblioteka / Właściwości | podgląd], na dole pasek i oś czasu
        na całą szerokość. Rozmiary splitterów – ``video/split_main``, ``video/split_top``."""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.split = QSplitter(Qt.Orientation.Vertical)
        top = QSplitter(Qt.Orientation.Horizontal)
        self.top_split = top
        pv = QWidget()
        pl = QVBoxLayout(pv)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        self.preview = PreviewWidget()
        self.preview.double_clicked.connect(self.toggle_fullscreen)
        self.transport = TransportBar()
        self.transport.play_toggled.connect(lambda: self.player and self.player.toggle())
        self.transport.step.connect(lambda n: self.player and self.player.step(n))
        self.transport.go_start.connect(lambda: self.seek(0))
        self.transport.go_end.connect(self.go_end)
        self.transport.quality_changed.connect(lambda s: self.player and self.player.set_scale(s))
        self.transport.rate_changed.connect(self.set_play_rate)
        self.transport.set_rate(play_rate(self.settings))
        self.transport.fullscreen.connect(self.toggle_fullscreen)
        self.transport.record_toggled.connect(self.toggle_record)          # etap 28: ● nagraj głos
        pl.addWidget(self.preview, 1)
        pl.addWidget(self.transport)
        _loading(0.4)
        self.inspector = ClipInspector(self)
        self.inspector.facecam_requested.connect(self.edit_facecam)
        self.markers = MarkersPanel()
        self.markers.seek_requested.connect(self.seek)
        self.markers.range_activated.connect(self.activate_marker)
        self.markers.short_requested.connect(lambda uids: self.short_from_highlights(uids))
        self.markers.export_requested.connect(self.export_marker_range)
        self.markers.io_requested.connect(self.io_from_marker)
        self.markers.highlight_menu = self.add_highlight_menu
        self.markers.chapters_requested.connect(self.show_chapters)
        self.markers.short_name = self._sequence_name
        self.markers.short_done = self._short_done                     # etap 27
        self.markers.short_open_requested.connect(self.open_short)
        self.markers.done_requested.connect(self.set_markers_done)
        from studio_hd.ui.video.titles_panel import TitlesPanel
        self.titles = TitlesPanel()
        self.titles.preset_chosen.connect(self.add_animated_text)
        from studio_hd.ui.video.fx_browser import EffectsPanel, TransitionsPanel
        try:
            self.trans_dur_s = float(self.settings.value("video/trans_dur", 0.5) or 0.5)
        except (TypeError, ValueError):
            self.trans_dur_s = 0.5
        self.transitions = TransitionsPanel(self.trans_dur_s)
        self.transitions.chosen.connect(lambda k, d: self.apply_transition(k, d))
        self.transitions.duration_changed.connect(self._set_trans_dur)
        self.effects = EffectsPanel()
        self.effects.effect_chosen.connect(lambda k: self.apply_effect(k))
        self.effects.color_chosen.connect(lambda n: self.apply_color(n))
        # lewa góra: biblioteka z zakładkami (strona 0) albo Właściwości klipu (strona 1)
        from studio_hd.ui.video.library_panel import PropertiesPage, VideoLibraryPanel
        from studio_hd.ui.video.cta_panel import CtaPanel
        self.social = CtaPanel(self.cta_spec, self.settings)     # animacje Subskrybuj / Like / Dzwonek
        self.social.cta_chosen.connect(lambda tid, plat: self.add_cta(tid, plat))
        self.social.schedule_requested.connect(self.social_schedule_dialog)
        self.social.place_requested.connect(lambda: self.social_place_settings())
        from studio_hd.ui.video.voice_panel import VoicePanel, VoiceRecording
        self.voice = VoiceRecording(self)                 # etap 28: nagrywanie głosu (stan) + zakładka „Głos”
        self.voice_panel = VoicePanel(self.voice)
        _loading(0.47)
        self.library = VideoLibraryPanel(self, self.titles, self.transitions, self.effects, self.markers, self.social,
                                         voice=self.voice_panel)
        self.library.status.connect(self.status)
        self.library.layouts.chosen.connect(lambda k: self.make_vertical(k))
        self.library.layouts.facecam_requested.connect(lambda: self.edit_facecam())
        self.props_page = PropertiesPage(self.inspector)
        self.props_page.closed.connect(lambda: self.show_library())
        self.left_stack = QStackedWidget()
        self.left_stack.addWidget(self.library)
        self.left_stack.addWidget(self.props_page)
        self.left_stack.setMinimumWidth(300)
        top.addWidget(self.left_stack)
        self.preview_editor = PreviewEditor(self.preview, self)
        self.preview_editor.text_edit_requested.connect(self._edit_text)
        top.addWidget(pv)
        top.setStretchFactor(0, 1)
        top.setStretchFactor(1, 1)
        top.setChildrenCollapsible(False)
        self.split.addWidget(top)
        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self.toolbar = QToolBar()
        self.toolbar.setIconSize(self.toolbar.iconSize() * 0.85)
        bl.addWidget(self.toolbar)
        _loading(0.53)
        self.timeline_panel = TimelinePanel(self.visuals)
        self.timeline = self.timeline_panel.canvas
        self.timeline.set_wave_style(wave_style(self.settings), wave_scale(self.settings))     # etap 19
        bl.addWidget(self.timeline_panel, 1)
        from studio_hd.ui.video.seq_tabs import SequenceTabs
        self.seq_tabs = SequenceTabs()                   # etap 25: zakładki sekwencji pod osią czasu
        self.seq_tabs.is_dirty = self._seq_dirty
        self.seq_tabs.export_of = self.export_state                    # etap 27: ✓ / ↻ i podpowiedź eksportu
        self.seq_tabs.activated.connect(self._tab_activated)
        self.seq_tabs.close_requested.connect(self.close_tab)
        self.seq_tabs.moved.connect(self._tabs_moved)
        self.seq_tabs.menu_requested.connect(lambda u, pos: self.tab_menu(u).exec(pos))
        self.seq_tabs.new_requested.connect(self._tab_new)
        self.seq_tabs.rename_requested.connect(lambda u: self.rename_sequence(u))
        self.seq_tabs.open_shorts_requested.connect(self.open_all_shorts)
        self.seq_tabs.close_others_requested.connect(self.close_other_tabs)
        bl.addWidget(self.seq_tabs)
        self.split.addWidget(bottom)
        self.split.setStretchFactor(0, 11)
        self.split.setStretchFactor(1, 9)
        self.split.setChildrenCollapsible(False)
        self._restore_splits()
        self.split.splitterMoved.connect(lambda *_a: self._save_splits())
        top.splitterMoved.connect(lambda *_a: self._save_splits())
        lay.addWidget(self.split)
        t = self.timeline
        t.seek_requested.connect(self.seek)
        t.peek_requested.connect(lambda tt: self.player and self.player.peek(tt))
        t.scrub_active.connect(self._on_scrub)
        t.context_requested.connect(self._context_menu)
        t.media_dropped.connect(self._on_drop)
        t.marker_activated.connect(self.rename_marker)
        t.marker_selection_changed.connect(self.markers.select)        # zaznaczenie linijka ↔ lista Znaczniki
        self.markers.selection_changed.connect(t.set_marker_selection)
        t.fx_dropped.connect(self._on_fx_drop)
        t.transition_activated.connect(lambda _u: self.show_properties())
        t.nested_activated.connect(self.open_sequence)
        t.clip_activated.connect(self._clip_activated)
        t.anim_activated.connect(lambda _u: self.show_properties("anim"))     # etap 19: dwuklik na strefie animacji
        t.tab_probe = self._tab_probe                    # etap 26: przeciąganie klipów na zakładkę
        t.tab_hover = self.seq_tabs.set_drop_target
        t.clips_to_sequence.connect(lambda uids, dst, cp: self.transfer_clips(uids, dst, "end", move=not cp))
        self.seq_tabs.payload_dropped.connect(self._drop_on_tab)
        t.selection_changed.connect(self._update_actions)
        t.selection_changed.connect(self._on_selection)
        t.selection_changed.connect(self.preview.update)
        self.denoise.progress.connect(lambda _k, _f: self.inspector.refresh_denoise())
        self.denoise.finished.connect(lambda _k, _ok: self.inspector.refresh_denoise())

    # ================================================================ układ: biblioteka / Właściwości (etap 15)
    SPLIT_MAIN = [550, 450]          # góra ~55 % wysokości (jak w Filmorze)
    SPLIT_TOP = [700, 700]           # biblioteka ~50 % szerokości

    def _restore_splits(self) -> None:
        for sp, key, default in ((self.split, "video/split_main", self.SPLIT_MAIN),
                                 (self.top_split, "video/split_top", self.SPLIT_TOP)):
            v = self.settings.value(key)
            try:
                sizes = [int(x) for x in (v if isinstance(v, (list, tuple)) else str(v).split(","))] if v else []
            except (TypeError, ValueError):
                sizes = []
            sp.setSizes(sizes if len(sizes) == 2 and min(sizes) > 0 else default)

    def _save_splits(self) -> None:
        self.settings.setValue("video/split_main", ",".join(str(x) for x in self.split.sizes()))
        self.settings.setValue("video/split_top", ",".join(str(x) for x in self.top_split.sizes()))

    @property
    def properties_open(self) -> bool:
        return self.left_stack.currentWidget() is self.props_page

    def show_properties(self, tab: str | None = None) -> None:
        """Właściwości zaznaczonego klipu / przejścia w miejscu biblioteki; ``tab`` – zakładka (text, video, fx,
        audio, color, anim, speed, trans), gdy pasuje do klipu – inaczej ostatnio wybrana albo pierwsza."""
        self.inspector.want = tab
        self.inspector.refresh()
        self._props_title()
        self.left_stack.setCurrentWidget(self.props_page)

    def _clip_activated(self, uid: str) -> None:
        """Dwuklik na klipie: Właściwości; na dźwięku (także z pary obraz + dźwięk) – od razu zakładka Dźwięk."""
        c = edit.find_clip(self.seq, uid)[1] if self.doc is not None else None
        self.show_properties("audio" if c is not None and c.audio_track is not None else None)

    def show_library(self, tab: str | None = None) -> None:
        """Powrót do biblioteki – na ostatnio używaną zakładkę albo wskazaną (``tab``: media, audio, titles…)."""
        self.preview_editor.cancel_pick()                # zamknięte Właściwości – pipeta nie ma dokąd oddać koloru
        if tab:
            self.library.set_tab(tab)
        if self.properties_open:
            self.left_stack.setCurrentWidget(self.library)

    def _props_title(self) -> None:
        ins = self.inspector
        if ins.trans_uid is not None:
            name = tr("Przejście")
        else:
            c = ins.clip() or ins.audio_clip()
            name = (c.name or tr("Klip")) if c is not None else ""
        self.props_page.set_clip_name(name, ins.title_icon())

    def _on_selection(self) -> None:
        """Zaznaczenie na osi: Właściwości pokazują nowy klip; puste zaznaczenie – powrót do biblioteki."""
        self.preview_editor.cancel_pick()                # pipeta dotyczy poprzednio zaznaczonego klipu
        self.inspector.refresh()
        if not self.properties_open:
            return
        if not self.timeline.selection and self.timeline.trans_sel is None:
            self.show_library()
        else:
            self._props_title()

    def _va(self, aid: str, slot, ic: str | None = None, checkable: bool = False) -> QAction:
        label = KEYS[aid][0]
        a = QAction(tr(label), self)
        if ic:
            a.setIcon(icon(ic))
        a.setCheckable(checkable)
        a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        a.setProperty("tip_key", label)
        if checkable:
            a.toggled.connect(slot)
        else:
            a.triggered.connect(lambda _=False: slot())
        self.addAction(a)
        self.actions_by_id[aid] = a
        return a

    def _build_actions(self) -> None:
        V = self._va
        V("play", lambda: self.player and self.player.toggle(), "play")
        V("split", self.split_clips, "scissors")
        V("delete", lambda: self.delete_clips(False), "trash")
        V("ripple_delete", lambda: self.delete_clips(True))
        V("marker", self.add_marker, "flag")
        V("highlight", self.toggle_highlight, "star")
        V("save_highlight", self.save_io_highlight)
        V("short_from_range", lambda: self.short_from_highlights(), "phone")
        V("batch_export", self.batch_export, "export")
        V("batch_shorts", lambda: self.batch_export(scope="shorts"), "export")
        V("export_all", self.export_all_sequences, "export")
        V("export_pick", self.export_picked_sequences, "export")
        V("next_marker", lambda: self.jump_marker(1))
        V("prev_marker", lambda: self.jump_marker(-1))
        V("mark_in", lambda: self.set_range_point(0), "in_point")
        V("mark_out", lambda: self.set_range_point(1), "out_point")
        V("clear_in", lambda: self.clear_range_point(0))
        V("clear_out", lambda: self.clear_range_point(1))
        V("clear_range", self.clear_range)
        V("shuttle_back", lambda: self.player and self.player.shuttle(-1))
        V("shuttle_stop", lambda: self.player and self.player.shuttle(0))
        V("shuttle_fwd", lambda: self.player and self.player.shuttle(1))
        V("play_faster", lambda: self.set_play_rate(step_rate(self.transport.rate, 1)))
        V("play_slower", lambda: self.set_play_rate(step_rate(self.transport.rate, -1)))
        V("prev_frame", lambda: self.player and self.player.step(-1))
        V("next_frame", lambda: self.player and self.player.step(1))
        V("prev_edit", lambda: self.jump_edit(-1))
        V("next_edit", lambda: self.jump_edit(1))
        V("go_start", lambda: self.seek(0))
        V("go_end", self.go_end)
        V("zoom_in", self.timeline.zoom_in, "zoom_in")
        V("zoom_out", self.timeline.zoom_out, "zoom_out")
        V("zoom_fit", self.timeline.zoom_fit, "fit")
        V("trim_start", lambda: self.trim_to_playhead("start"))
        V("trim_end", lambda: self.trim_to_playhead("end"))
        V("snapping", self._set_snapping, "magnet", checkable=True).setChecked(True)
        V("linking", self._set_linking, "link", checkable=True).setChecked(True)
        V("unlink", self.unlink_clips, "link_off")
        V("link", self.link_clips, "link")
        V("mute_clip", self.toggle_clip_mute, "volume_off")
        V("normalize_clip", self.normalize_clips, "volume")
        V("toggle_clip", self.toggle_clips, "eye")
        V("select_all", self.select_all)
        V("select_right", lambda: self.select_beside(True))
        V("select_left", lambda: self.select_beside(False))
        V("copy", self.copy_clips, "copy")
        V("cut", self.cut_clips, "cut")
        V("paste", lambda: self.paste(), "paste")
        V("paste_insert", lambda: self.paste(insert=True), "paste")
        V("paste_attrs", lambda: self.paste_attributes(), "paste")
        V("duplicate", self.duplicate_clips, "duplicate")
        V("fullscreen", self.toggle_fullscreen, "fullscreen")
        V("export", self.export_video, "export")
        V("save_frame", self.save_frame, "image")
        V("frame_to_thumb", self.frame_to_thumbnail, "image")
        V("export_voice", self.export_voice, "mic")
        V("record_voice", self.toggle_record, "record")
        V("add_text", self.add_text, "text")
        V("script_line1", lambda: None if self._text_focus() else self.add_script_line(0), "text")
        V("script_line2", lambda: None if self._text_focus() else self.add_script_line(1), "text")
        V("script", self.show_script, "section")
        V("script_styles", lambda: self.show_script_styles(), "palette")
        V("vertical", self.make_vertical, "phone")
        V("sync_audio", self.sync_audio, "waves")
        V("freeze", self.freeze_frame, "freeze")
        V("reverse", self.toggle_reverse, "reverse")
        V("stretch_next", self.stretch_to_next, "double_arrow")
        V("zoom_region", self.zoom_region, "zoom_region")
        V("add_transition", self.add_default_transition, "magic")
        V("blur_bg", self.add_blur_background, "layers")
        V("nudge_left", lambda: self.nudge(-1))
        V("nudge_right", lambda: self.nudge(1))
        V("nudge_left10", lambda: self.nudge(-10))
        V("nudge_right10", lambda: self.nudge(10))
        V("slide_left", lambda: self.slide_to_neighbour(False))
        V("slide_right", lambda: self.slide_to_neighbour(True))
        V("chapter", lambda: self.add_marker(chapter=True), "flag")
        V("chapters", self.show_chapters, "flag")
        V("nest", self.nest_selection, "group")
        V("unnest", lambda: self.unnest_clip(), "layers")
        V("open_nested", lambda: self.open_nested(), "open")
        V("parent_seq", self.go_parent, "chevron_left")
        V("next_seq", lambda: self.next_tab(1), "chevron_right")             # etap 25: zakładki sekwencji
        V("prev_seq", lambda: self.next_tab(-1), "chevron_left")
        V("close_seq", lambda: self.seq and self.close_tab(self.seq.uid), "close")
        V("rename_seq", lambda: self.rename_sequence(), "pen")
        V("duplicate_seq", lambda: self.duplicate_sequence(), "duplicate")
        V("seq_from_sel", lambda: self.new_sequence_from(), "film")
        V("seq_from_io", self.new_sequence_from_io, "in_point")
        V("properties", lambda: self.show_properties() if self.timeline.selection or self.timeline.trans_sel
          else self.status.emit(tr("Zaznacz klip na osi czasu, aby zobaczyć jego właściwości.")), "settings")
        V("library", lambda: self.show_library(), "image")
        self.apply_scheme(self.scheme)

    def apply_scheme(self, scheme: str) -> None:
        sch = KM.find(self.settings, scheme)
        self.scheme = sch.sid
        self.settings.setValue(KM.KEY_ACTIVE, self.scheme)
        resolved = sch.resolved()
        for aid, a in self.actions_by_id.items():
            keys = [QKeySequence(k) for k in resolved[aid]]
            a.setShortcuts(keys)
            set_tip(a, KEYS[aid][0])
            if keys:
                a.setToolTip(f"{a.toolTip()}  ({keys[0].toString(QKeySequence.SequenceFormat.NativeText)})")

    def _build_toolbar(self) -> None:
        tb = self.toolbar
        self.parent_btn = QToolButton()
        self.parent_btn.setDefaultAction(self.actions_by_id["parent_seq"])
        self.parent_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        set_tip(self.parent_btn, "Wróć do sekwencji nadrzędnej")
        self._parent_act = tb.addWidget(self.parent_btn)
        self._parent_act.setVisible(False)
        b = QToolButton()
        b.setIcon(icon("settings"))
        set_tip(b, "Ustawienia sekwencji")
        b.clicked.connect(self.sequence_settings)
        tb.addWidget(b)
        tb.addSeparator()
        A = self.actions_by_id
        for aid in ("split", "delete", "unlink", None, "marker", "highlight", "mark_in", "mark_out", None, "snapping",
                    "linking",
                    None, "add_text", "script"):
            tb.addSeparator() if aid is None else tb.addAction(A[aid])
        self.shape_btn = QToolButton()
        self.shape_btn.setIcon(icon("shape"))
        self.shape_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        set_tip(self.shape_btn, "Dodaj kształt")
        self.shape_btn.setMenu(self._shape_menu())
        tb.addWidget(self.shape_btn)
        tb.addAction(A["vertical"])
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        for aid in ("zoom_out", "zoom_in", "zoom_fit"):
            tb.addAction(A[aid])
        for btn in tb.findChildren(QToolButton):
            if btn.defaultAction() is not None:
                key = btn.defaultAction().property("tip_key")
                if key:
                    set_tip(btn, key)

    def fill_menu(self, m: QMenu) -> None:
        """Menu „Wideo” w głównym oknie: pozycje pogrupowane w podmenu, a na końcu „Pokaż wszystkie” z pełną,
        płaską listą (dawny układ menu)."""
        A = self.actions_by_id

        def sub(parent: QMenu, title: str, ic: str | None, ids) -> QMenu:
            s = parent.addMenu(icon(ic), tr(title)) if ic else parent.addMenu(tr(title))
            for aid in ids:
                s.addSeparator() if aid is None else s.addAction(A[aid])
            return s

        m.addAction(A["export"])
        sub(m, "Eksport", "export", ("export", "export_all", "export_pick", "batch_export", "export_voice", None,
                                     "save_frame", "frame_to_thumb"))
        m.addSeparator()
        ins = sub(m, "Wstaw", "plus", ("add_text",))
        ins.addMenu(self._shape_menu())
        ins.addAction(A["add_transition"])
        ins.addAction(icon("heart"), tr("Animacje social media co X minut…"), self.social_schedule_dialog)
        im = ins.addMenu(icon("film"), tr("Wstaw sekwencję"))
        im.aboutToShow.connect(lambda im=im: self._fill_insert_menu(im))
        self._add_script_menu(m)
        m.addSeparator()
        sub(m, "Klip", "scissors", ("split", "delete", "ripple_delete", "trim_start", "trim_end", None, "nudge_left",
                                    "nudge_right", "slide_left", "slide_right", "toggle_clip", "select_all", "select_left", "select_right", None,
                                    "properties"))
        sub(m, "Efekty", "freeze", ("freeze", "reverse", "stretch_next", "zoom_region", "add_transition", "blur_bg"))
        snd = sub(m, "Dźwięk", "volume_off", ("record_voice", None, "mute_clip", "normalize_clip", "sync_audio", None,
                                              "unlink", "link"))
        snd.addAction(icon("mic"), tr("Panel nagrywania głosu"), lambda: self.show_library("voice"))
        sub(m, "Shorts", "phone", ("vertical", "short_from_range", "batch_shorts"))
        sub(m, "Znaczniki i zakres", "flag", ("marker", "next_marker", "prev_marker", None, "highlight",
                                              "save_highlight", None, "mark_in", "mark_out", "clear_in", "clear_out",
                                              "clear_range", None, "chapter", "chapters"))
        m.addSeparator()
        sub(m, "Odtwarzanie", "play", ("play", "shuttle_back", "shuttle_stop", "shuttle_fwd", "play_slower",
                                       "play_faster", None, "prev_edit", "next_edit", None, "fullscreen"))
        tl = sub(m, "Oś czasu", "fit", ("zoom_in", "zoom_out", "zoom_fit", None, "snapping", "linking"))
        tl.addSeparator()
        self._add_new_track_menu(tl)
        seq = m.addMenu(icon("film"), tr("Sekwencje"))
        self._add_sequence_actions(seq)
        seq.addSeparator()
        self._add_transfer_menus(seq, lazy=True)
        seq.addAction(A["seq_from_sel"])
        seq.addAction(A["seq_from_io"])
        seq.addSeparator()
        for aid in ("nest", "unnest", "open_nested", "parent_seq"):
            seq.addAction(A[aid])
        m.addSeparator()
        m.addAction(A["library"])
        self._add_scheme_menu(m)
        m.addSeparator()
        self._fill_full_menu(m.addMenu(tr("Pokaż wszystkie")))

    def _add_script_menu(self, m: QMenu) -> None:
        A = self.actions_by_id
        sm = m.addMenu(icon("section"), tr("Scenariusz"))
        for aid in ("script", "script_styles", None, "script_line1", "script_line2"):
            sm.addSeparator() if aid is None else sm.addAction(A[aid])
        more = sm.addMenu(icon("text"), tr("Wstaw napis scenariusza"))
        more.aboutToShow.connect(lambda more=more: self._fill_script_menu(more))
        sm.addSeparator()                                  # etap 30: tłumaczenie i pliki .srt
        a = sm.addAction(icon("bubble"), tr("Tłumacz z AI…"), lambda: self.translate_captions())
        set_tip(a, "Tłumacz z AI")
        a = sm.addAction(icon("open"), tr("Importuj napisy .srt…"), lambda: self.import_srt())
        set_tip(a, "Importuj napisy .srt")
        sm.setToolTipsVisible(True)

    def _add_sequence_actions(self, m: QMenu) -> None:
        A = self.actions_by_id
        m.addAction(icon("plus"), tr("Nowa sekwencja…"), self.new_sequence)
        m.addAction(icon("phone"), tr("Nowa sekwencja pionowa 9:16…"), lambda: self.new_sequence(vertical=True))
        m.addAction(A["duplicate_seq"])
        m.addAction(A["rename_seq"])
        m.addAction(icon("settings"), tr("Ustawienia sekwencji…"), self.sequence_settings)
        m.addAction(icon("trash"), tr("Usuń sekwencję…"), lambda: self.delete_sequence())
        m.addSeparator()
        for aid in ("next_seq", "prev_seq", "close_seq"):
            m.addAction(A[aid])

    def _add_new_track_menu(self, m: QMenu) -> None:
        tm = m.addMenu(tr("Dodaj ścieżkę"))
        tm.addAction(icon("layers"), tr("Ścieżka obrazu (na górze)"), lambda: self.insert_track(None, group="visual"))
        tm.addAction(icon("music"), tr("Ścieżka dźwięku (na dole)"), lambda: self.insert_track(None, group="audio"))
        m.addAction(icon("trash"), tr("Usuń puste ścieżki"), self.remove_empty_tracks)

    def _add_scheme_menu(self, m: QMenu) -> None:
        km = m.addMenu(tr("Schemat skrótów"))
        self._fill_scheme_menu(km)
        km.aboutToShow.connect(lambda: self._fill_scheme_menu(km))         # własne schematy mogły się zmienić

    def _fill_scheme_menu(self, km: QMenu) -> None:
        km.clear()
        for sch in KM.all_schemes(self.settings):
            a = km.addAction(sch.name.replace("&", "&&"), lambda k=sch.sid: self.apply_scheme(k))
            a.setCheckable(True)
            a.setChecked(self.scheme == sch.sid)
        km.addSeparator()
        a = km.addAction(icon("settings"), tr("Edytuj skróty…"), lambda: self.edit_shortcuts())
        set_tip(a, "Edytuj skróty…")

    def edit_shortcuts(self, run: bool = True):
        """Okno edycji schematów skrótów; OK zapisuje schematy i włącza wybrany."""
        from studio_hd.ui.video.keymap_dialog import KeymapDialog
        win = self.window()
        reserved = win.video_reserved_keys() if hasattr(win, "video_reserved_keys") else {}
        dlg = KeymapDialog(self.settings, self.scheme, reserved, self)
        dlg.accepted.connect(lambda: self.apply_scheme(dlg.scheme.sid))
        if run:
            dlg.exec()
        return dlg

    def _fill_full_menu(self, m: QMenu) -> None:
        """Wszystkie polecenia Trybu Wideo na jednej liście (pozycja „Pokaż wszystkie”)."""
        A = self.actions_by_id
        for aid in ("export", "batch_export", "export_voice", "save_frame", "frame_to_thumb", None, "add_text"):
            m.addSeparator() if aid is None else m.addAction(A[aid])
        self._add_script_menu(m)
        m.addMenu(self._shape_menu())
        m.addAction(icon("heart"), tr("Animacje social media co X minut…"), self.social_schedule_dialog)
        for aid in ("vertical", "short_from_range", "sync_audio", "freeze", "reverse", "stretch_next", "zoom_region", "add_transition", "blur_bg",
                    "nudge_left", "nudge_right", "slide_left", "slide_right"):
            m.addAction(A[aid])
        m.addSeparator()
        for aid in ("record_voice", "mute_clip", "normalize_clip", "unlink", "link"):
            m.addAction(A[aid])
        m.addSeparator()
        for aid in ("chapter", "chapters", None, "nest", "unnest", "open_nested", "parent_seq", None, "properties",
                    "library"):
            m.addSeparator() if aid is None else m.addAction(A[aid])
        im = m.addMenu(icon("film"), tr("Wstaw sekwencję"))
        im.aboutToShow.connect(lambda im=im: self._fill_insert_menu(im))
        m.addSeparator()
        self._add_sequence_actions(m)
        m.addSeparator()
        for aid in ("play", "shuttle_back", "shuttle_stop", "shuttle_fwd", "play_slower", "play_faster", None, "split", "delete", "ripple_delete",
                    "trim_start", "trim_end", "toggle_clip", "select_all", "select_left", "select_right", None, "marker", "highlight",
                    "save_highlight", "next_marker", "prev_marker", "mark_in", "mark_out", "clear_in", "clear_out", "clear_range", None,
                    "prev_edit", "next_edit",
                    None, "zoom_in", "zoom_out", "zoom_fit", "snapping", "linking", None, "fullscreen"):
            m.addSeparator() if aid is None else m.addAction(A[aid])
        m.addSeparator()
        self._add_new_track_menu(m)
        self._add_scheme_menu(m)

    def fill_edit_menu(self, m: QMenu) -> list[QAction]:
        """Menu „Edycja” głównego okna: schowek klipów (etap 20). Zwraca dodane pozycje – główne okno pokazuje je
        tylko w Trybie Wideo (akcje Grafiki z tymi samymi skrótami są wtedy schowane)."""
        A = self.actions_by_id
        out = [m.addSeparator()]
        for aid in ("cut", "copy", "paste", "paste_insert", "paste_attrs", "duplicate", "delete", None, "select_all", "select_left",
                    "select_right"):
            if aid is None:
                out.append(m.addSeparator())
            else:
                m.addAction(A[aid])
                out.append(A[aid])
        out.append(m.addSeparator())
        out += self._add_transfer_menus(m, lazy=True)          # etap 26
        for aid in ("seq_from_sel", "seq_from_io"):
            m.addAction(A[aid])
            out.append(A[aid])
        return out

    # ================================================================ projekt i sekwencje
    def set_project(self, project, undo_group=None) -> None:
        self.voice.close()                               # nagrywanie / test mikrofonu poprzedniego projektu
        self.stt.stop()                                  # etap 29: napisy z głosu poprzedniego projektu
        self._stt_pending.clear()
        if self.player is not None:
            self.player.close()
            self.player = None
        if self.undo_group is not None:
            for d in self.docs.values():
                self.undo_group.removeStack(d.undo_stack)
        if self.project is not None and self.project is not project:
            self.project.before_save = None
        self.project, self.undo_group = project, undo_group
        self.docs = {}
        self.doc = None
        self._trail = []
        self.auto_match = set()
        if project is None:
            self.proxies.set_pool(None)
            self.timeline.set_document(None)
            self.markers.set_document(None)
            self.seq_tabs.set_tabs([], [], None)
            self.show_library()
            self.library.refresh_project()
            return
        self.player = Player(project.media, self, audio=self.audio)
        self.player.set_scale(self.transport.quality.currentData())
        self.player.set_rate(self.transport.rate)
        self.player.position_changed.connect(self._on_position)
        self.player.frame_ready.connect(self._on_frame)
        self.player.playing_changed.connect(self.transport.set_playing)
        self.player.audio_available.connect(
            lambda ok: None if ok else self.status.emit(tr("Brak urządzenia audio – odtwarzanie bez dźwięku.")))
        self.player.playing_changed.connect(lambda on: self.meter_timer.start() if on else None)
        self.player.playing_changed.connect(lambda on: None if on else self.voice.on_paused())   # etap 28
        if not project.sequences:
            seq = Sequence.create(tr("Sekwencja 1"))
            project.sequences.append(seq)
            self.auto_match.add(seq.uid)
        L.report(tr("Otwieranie sekwencji: {n}").format(n=len(project.sequences)), 0.7, pump=False)   # etap 34
        for seq in project.sequences:
            self._add_doc(seq)
        project.before_save = self.store_view_state       # widok bieżącej zakładki trafia do pliku (etap 25)
        project.clean_tabs()
        cur = next((q for q in project.sequences if q.uid == project.active_sequence), project.sequences[0])
        L.report(tr("Otwieranie osi czasu: {name}").format(name=cur.name), 0.8, pump=False)
        self.set_current(project.active_sequence or 0)
        for seq in project.sequences:                    # cache odszumiania mógł zostać wyczyszczony
            self.ensure_denoise(seq)
        # sprawdzenie koderów (ok. 1–2 s) w tle, żeby okno eksportu otwierało się od razu
        threading.Thread(target=vexport.available_encoders, name="studiohd-encoders", daemon=True).start()
        self.proxies.set_pool(project.media)             # gotowe proxy z cache + sprawdzenie ciężkich nagrań
        QTimer.singleShot(1500, self.maybe_hwcheck)      # ocena sprzętu przy pierwszym otwarciu Trybu Wideo

    def _add_doc(self, seq: Sequence) -> SequenceDocument:
        doc = SequenceDocument(seq, self.project.media, self)
        self.docs[seq.uid] = doc
        if doc.undo_stack not in self.project.sequence_stacks:
            self.project.sequence_stacks.append(doc.undo_stack)
        if self.undo_group is not None:
            self.undo_group.addStack(doc.undo_stack)
        doc.undo_stack.cleanChanged.connect(self.dirty_changed)
        doc.undo_stack.cleanChanged.connect(self.seq_tabs.clean_changed)     # „•” – metoda widżetu (rozłącza się sama)
        doc.changed.connect(self._on_doc_changed)
        doc.undo_stack.indexChanged.connect(lambda _i, u=seq.uid: self._bump_rev(u))
        return doc

    # ================================================================ zakładki sekwencji (etap 25)
    def _seq_dirty(self, uid: str) -> bool:
        d = self.docs.get(uid)
        return d is not None and not d.undo_stack.isClean()

    def _fill_tabs(self) -> None:
        if not self.project:
            self.seq_tabs.set_tabs([], [], None)
            return
        self.project.clean_tabs()
        self.seq_tabs.set_tabs(self.project.sequences, self.project.open_sequences,
                               self.seq.uid if self.seq else None, self.project.nested_sequence_uids())

    def _seq_of(self, x) -> Sequence | None:
        """Sekwencja po uid albo po indeksie w ``project.sequences`` (zgodność ze starszym kodem i testami)."""
        if not self.project:
            return None
        if isinstance(x, str):
            return self._find_seq(x)
        if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < len(self.project.sequences):
            return self.project.sequences[x]
        return None

    def _open_tab(self, uid: str, after: str | None = None) -> None:
        """Dopisuje zakładkę (na końcu albo za ``after``); otwarta – bez zmian."""
        o = self.project.open_sequences
        if uid in o:
            return
        if after in o:
            o.insert(o.index(after) + 1, uid)
        else:
            o.append(uid)

    def open_tabs(self) -> list[str]:
        return list(self.project.open_sequences) if self.project else []

    def _save_view(self, uid: str) -> None:
        tl = self.timeline
        old = self.project.seq_views.get(uid)
        keep = {k: v for k, v in old.items() if k not in ("t", "pps", "sx", "sy", "sel")} \
            if isinstance(old, dict) else {}              # np. filtr ścieżki okna Scenariusz (etap 30)
        self.project.seq_views[uid] = {**keep, "t": int(self._t()), "pps": float(tl.pps),
                                       "sx": float(tl.scroll_x), "sy": int(tl.scroll_y), "sel": sorted(tl.selection)}

    def store_view_state(self) -> None:
        """Widok bieżącej zakładki do ``project.seq_views`` – przed zapisem / autozapisem (``Project.before_save``)."""
        if self.project is not None and self.seq is not None and self.seq.uid in self.docs:
            self._save_view(self.seq.uid)

    def _view_of(self, seq: Sequence) -> tuple[int, dict | None]:
        v = self.project.seq_views.get(seq.uid)
        if not isinstance(v, dict):
            return 0, None
        try:
            return max(0, int(v.get("t") or 0)), v
        except (TypeError, ValueError):
            return 0, None

    def _restore_view(self, seq: Sequence, v: dict | None) -> None:
        """Powiększenie, przewinięcie i zaznaczenie zapamiętane dla zakładki (bez stanu – dopasowanie osi)."""
        if not v:
            return
        try:
            self.timeline.set_view(float(v.get("pps") or 0), float(v.get("sx") or 0), int(v.get("sy") or 0))
        except (TypeError, ValueError):
            return
        alive = {c.uid for _t, c in edit.all_clips(seq)}
        sel = [u for u in v.get("sel") or [] if isinstance(u, str) and u in alive]
        if sel:
            self.timeline.select(sel)

    def _tab_activated(self, uid: str) -> None:
        if self.seq is None or uid != self.seq.uid:
            if not self._may_leave():
                self._fill_tabs()
                return
            self._pause()
            self.set_current(uid)

    def _may_leave(self) -> bool:
        """Etap 28: zmiana sekwencji w trakcie nagrywania głosu – pytanie; tak = komentarz wstawiony do bieżącej."""
        if not self.voice.busy:
            return True
        if self.voice.state == "countdown":
            self.voice.cancel_countdown()
            return True
        if not self.voice.confirm_stop():
            return False
        self.voice.finish()
        return True

    def _tabs_moved(self, uids: list) -> None:
        if self.project:
            self.project.open_sequences = [u for u in uids if u]

    def _tab_new(self, kind: str) -> None:
        if kind == "duplicate":
            self.duplicate_sequence()
        else:
            self.new_sequence(vertical=kind == "vertical")

    def next_tab(self, step: int = 1) -> None:
        """Ctrl+Tab / Ctrl+Shift+Tab – następna / poprzednia zakładka (w kółko)."""
        o = self.open_tabs()
        if len(o) < 2 or self.seq is None:
            return
        i = o.index(self.seq.uid) if self.seq.uid in o else 0
        self._pause()
        self.set_current(o[(i + step) % len(o)])

    def close_tab(self, uid: str) -> bool:
        """× / Ctrl+W: zamyka zakładkę – sekwencja zostaje w projekcie (lista ▾). Ostatniej nie zamyka."""
        p = self.project
        if not p or uid not in p.open_sequences:
            return False
        if len(p.open_sequences) < 2:
            self.status.emit(tr("To ostatnia otwarta zakładka – projekt musi mieć jedną otwartą sekwencję."))
            return False
        o = p.open_sequences
        i = o.index(uid)
        if uid in self._trail:
            self._trail = []
        if self.seq is not None and self.seq.uid == uid:
            nxt = o[i + 1] if i + 1 < len(o) else o[i - 1]
            self._pause()
            self._save_view(uid)
            o.remove(uid)
            self.set_current(nxt)
        else:
            o.remove(uid)
            self._sync_trail(self.seq)
            self._fill_tabs()
        self._update_actions()
        return True

    def close_other_tabs(self, uid: str | None = None) -> None:
        if not self.project:
            return
        uid = uid or (self.seq.uid if self.seq else None)
        if self._find_seq(uid) is None:
            return
        if self.seq is None or self.seq.uid != uid:
            self.set_current(uid)
        self.project.open_sequences = [uid]
        self._trail = []
        self._sync_trail(self.seq)
        self._fill_tabs()
        self._update_actions()

    def open_all_shorts(self) -> int:
        """Lista ▾ → „Otwórz wszystkie Shortsy”: zakładki wszystkich pionowych sekwencji (bez zagnieżdżonych)."""
        if not self.project:
            return 0
        nested = self.project.nested_sequence_uids()
        n = 0
        for s in self.project.sequences:
            if s.height > s.width and s.uid not in nested and s.uid not in self.project.open_sequences:
                self.project.open_sequences.append(s.uid)
                n += 1
        self._fill_tabs()
        self._update_actions()
        return n

    def tab_menu(self, uid: str) -> QMenu:
        """Menu zakładki (prawy przycisk) – bez ``exec`` (testy)."""
        m = QMenu(self)
        m.addAction(icon("pen"), tr("Zmień nazwę…"), lambda: self.rename_sequence(uid))
        m.addAction(icon("settings"), tr("Ustawienia sekwencji…"), lambda: self.sequence_settings(uid))
        m.addAction(icon("duplicate"), tr("Duplikuj sekwencję"), lambda: self.duplicate_sequence(uid))
        m.addAction(icon("export"), tr("Eksportuj…"), lambda: self._export_seq(uid))
        self._add_short_tab_actions(m, uid)
        m.addSeparator()
        a = m.addAction(icon("close"), tr("Zamknij"), lambda: self.close_tab(uid))
        a.setEnabled(len(self.open_tabs()) > 1)
        a = m.addAction(tr("Zamknij inne"), lambda: self.close_other_tabs(uid))
        a.setEnabled(len(self.open_tabs()) > 1)
        m.addSeparator()
        m.addAction(icon("trash"), tr("Usuń sekwencję…"), lambda: self.delete_sequence(uid))
        return m

    def _export_seq(self, uid: str) -> None:
        if self.seq is None or self.seq.uid != uid:
            self.set_current(uid)
        self.export_video()

    def rename_sequence(self, uid: str | None = None, name: str | None = None) -> bool:
        """Zmiana nazwy (dwuklik na zakładce, menu) – krok cofania tej sekwencji."""
        seq = self._find_seq(uid) if uid else self.seq
        if seq is None or seq.uid not in self.docs:
            return False
        if name is None:
            from PySide6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(self, tr("Zmień nazwę sekwencji"), tr("Nazwa"), text=seq.name)
            if not ok:
                return False
        name = (name or "").strip()
        if not name or name == seq.name:
            return False

        def fn():
            seq.name = name
        self.docs[seq.uid].edit(tr("Zmień nazwę sekwencji"), fn)
        self.seq_tabs.refresh_labels()
        if self._trail:
            self._sync_trail(self.seq)
        self.sequences_changed.emit()
        return True

    def duplicate_sequence(self, uid: str | None = None) -> Sequence | None:
        """Pełna kopia sekwencji w nowej zakładce za oryginałem (poza historią cofania, jak duplikat planszy)."""
        from studio_hd.video.subseq import duplicate_sequence
        src = self._find_seq(uid) if uid else self.seq
        if src is None or not self.project:
            return None
        self._pause()
        name = self.project.unique_sequence_name(tr("{name} (kopia)").format(name=src.name))
        dup = duplicate_sequence(src, name)
        self.project.sequences.insert(self.project.sequences.index(src) + 1, dup)
        self.project.mark_structure_dirty()
        self._add_doc(dup)
        self.store_view_state()
        view = self.project.seq_views.get(src.uid)
        if view:                                     # kopia otwiera się w tym samym miejscu co oryginał
            self.project.seq_views[dup.uid] = {**view, "sel": []}
        self._open_tab(dup.uid, after=src.uid)
        self.set_current(dup.uid)
        self.sequences_changed.emit()
        self.dirty_changed.emit()
        self.status.emit(tr("Utworzono kopię sekwencji: {name}").format(name=dup.name))
        return dup

    def set_current(self, x, keep_trail: bool = False) -> None:
        """Przejście do sekwencji ``x`` (uid albo indeks w ``project.sequences``); zamknięta – otwiera zakładkę.
        Widok poprzedniej zakładki (głowica, powiększenie, przewinięcie, zaznaczenie) zostaje zapamiętany."""
        seq = self._seq_of(x)
        if seq is None or seq.uid not in self.docs:
            return
        if self.voice.busy and (self.seq is None or seq.uid != self.seq.uid) and not self._may_leave():
            self._fill_tabs()
            return
        old = self.seq
        if old is not None and old.uid in self.docs:     # też bieżąca – ponowny wybór nie cofa widoku
            self._save_view(old.uid)
        self._open_tab(seq.uid)
        self.project.active_sequence = seq.uid
        if not keep_trail:
            self._trail = []
        self._sync_trail(seq)
        self.doc = self.docs[seq.uid]
        self._hl_start = None
        self.timeline.set_hl_pending(None)
        self.timeline.set_document(self.doc)
        t, view = self._view_of(seq)
        self._restore_view(seq, view)
        self.markers.set_document(self.doc)
        if self.script_window is not None:
            self.script_window.set_document(self.doc)
        self.inspector.refresh()
        self.show_library()
        self.library.schedule_refresh()              # sekwencje do zagnieżdżenia zależą od bieżącej
        self.timeline.set_in_out(seq.in_point, seq.out_point)
        self.player.set_sequence(seq, t)
        self.preview.set_aspect(seq.width, seq.height)
        self._fill_tabs()
        self._on_position(self.player.position)
        self._update_actions()
        self.active_stack_changed.emit(self.doc.undo_stack)

    @property
    def seq(self) -> Sequence | None:
        return self.doc.seq if self.doc else None

    def new_sequence(self, vertical: bool = False, values: tuple | None = None) -> Sequence | None:
        """Nowa sekwencja w nowej, aktywnej zakładce; ``vertical`` – okno z presetem 9:16; ``values`` – bez okna."""
        if not self.project:
            return None
        if values is None:
            base = tr("Short {n}") if vertical else tr("Sekwencja {n}")
            n = len(self.project.sequences) + 1
            dlg = SequenceDialog(self, name=self.project.unique_sequence_name(base.format(n=n)))
            if vertical:
                i = next((k for k, (_l, w, h, _f) in enumerate(SEQ_PRESETS) if h > w), -1)
                dlg.preset.setCurrentIndex(i + 1)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            values = dlg.values()
        name, w, h, fps = values
        self._pause()
        seq = Sequence.create(name, w, h, fps)
        self.project.sequences.append(seq)
        self.project.mark_structure_dirty()
        self._add_doc(seq)
        self.set_current(seq.uid)
        self.sequences_changed.emit()
        self.dirty_changed.emit()
        return seq

    def sequence_settings(self, uid: str | None = None) -> None:
        if uid and (self.seq is None or self.seq.uid != uid):
            self.set_current(uid)
        if not self.doc:
            return
        dlg = SequenceDialog(self, self.seq)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name, w, h, fps = dlg.values()

        def fn():
            s = self.seq
            s.name, s.width, s.height, s.fps_num, s.fps_den = name, w, h, fps.numerator, fps.denominator
        self.doc.edit(tr("Ustawienia sekwencji"), fn)
        self.auto_match.discard(self.seq.uid)

    def delete_sequence(self, uid: str | None = None, ask: bool = True) -> bool:
        """Usuwa sekwencję z projektu (z zakładką i zapamiętanym widokiem); bieżąca – przejście do sąsiedniej."""
        p = self.project
        seq = self._find_seq(uid) if uid else self.seq
        if not p or seq is None or seq.uid not in self.docs:
            return False
        if len(p.sequences) < 2:
            self.status.emit(tr("Projekt musi mieć co najmniej jedną sekwencję."))
            return False
        used = nesting.users(p.sequences, seq.uid)
        if used:
            text = tr("Sekwencja „{name}” jest użyta jako zagnieżdżona w: {users}. Najpierw usuń albo rozbij jej "
                      "klipy.").format(name=seq.name, users=", ".join(f"„{u.name}”" for u in used))
            if ask:
                QMessageBox.information(self, tr("Usuń sekwencję"), text)
            else:
                self.status.emit(text)
            return False
        if ask and QMessageBox.question(self, tr("Usuń sekwencję"),
                                        tr("Usunąć sekwencję „{name}”? Tej operacji nie można cofnąć.").format(
                                            name=seq.name)) != QMessageBox.StandardButton.Yes:
            return False
        for s in list(p.sequences):                  # etap 27: highlighty źródła tracą powiązanie (krok cofania źródła)
            refs = [m["uid"] for m in s.markers if m.get("short") == seq.uid] if s is not seq else []
            if refs and s.uid in self.docs:
                self.docs[s.uid].edit(tr("Usuń Shorta"),
                                      lambda s=s, refs=refs: [edit.update_marker(s, u, short=None) for u in refs])
        current = seq is self.seq
        o = p.open_sequences
        nxt = None
        if current:
            self._pause()
            if seq.uid in o:
                i = o.index(seq.uid)
                nxt = o[i + 1] if i + 1 < len(o) else (o[i - 1] if i > 0 else None)
        doc = self.docs[seq.uid]
        p.sequences.remove(seq)
        if doc.undo_stack in p.sequence_stacks:
            p.sequence_stacks.remove(doc.undo_stack)
        if self.undo_group is not None:
            self.undo_group.removeStack(doc.undo_stack)
        self.docs.pop(seq.uid, None)
        p.open_sequences = [u for u in o if u != seq.uid]
        p.seq_views.pop(seq.uid, None)
        p.exports.pop(seq.uid, None)
        p.mark_structure_dirty()
        p.clean_tabs()
        if seq.uid in self._trail:
            self._trail = []
        if current:
            self.doc = None
            self.set_current(nxt if nxt in self.docs else (p.active_sequence or 0))
        else:
            self._sync_trail(self.seq)
            self._fill_tabs()
        self.sequences_changed.emit()
        self.dirty_changed.emit()
        return True

    def add_track(self, kind: str) -> None:
        if self.doc:
            self.doc.edit(tr("Dodaj ścieżkę"), lambda: self.seq.add_track(kind))

    def insert_track(self, ref_uid: str | None, where: str = "above", group: str = "visual"):
        """„Dodaj ścieżkę powyżej / poniżej” (menu) – zawsze tworzy, bez limitu pustych (etap 14)."""
        if not self.doc:
            return None
        return self.doc.edit(tr("Dodaj ścieżkę"), lambda: edit.insert_track(self.seq, ref_uid, where, group))

    def remove_empty_tracks(self) -> int:
        if not self.doc:
            return 0
        n = self.doc.edit(tr("Usuń puste ścieżki"), lambda: edit.remove_empty_tracks(self.seq)) or 0
        self.status.emit(tr("Usunięto puste ścieżki: {n}").format(n=n) if n else tr("Brak pustych ścieżek do usunięcia"))
        return n

    def close(self) -> bool:
        self.voice.close()
        self.stt.stop()
        self.denoise.stop()
        self.proxies.stop()
        self.hwjob.stop()
        self.meter_timer.stop()
        if self._fullscreen is not None:
            self._fullscreen.close()
        if self.script_window is not None:            # samodzielne okno – bez tego trzymałoby program przy życiu
            self.script_window.close()
        if self.player is not None:
            self.player.close()
            self.player = None
        return super().close()

    # ================================================================ sekwencje zagnieżdżone
    def _sync_trail(self, seq: Sequence) -> None:
        trail = getattr(self, "_trail", [])
        self._trail = trail
        parent = self._find_seq(trail[-1]) if trail else None
        if trail and parent is None:
            self._trail = []
        btn = getattr(self, "parent_btn", None)
        if btn is not None:
            self._parent_act.setVisible(parent is not None)
            if parent is not None:
                btn.setText(parent.name)
        a = self.actions_by_id.get("parent_seq")
        if a is not None:
            a.setEnabled(parent is not None)

    def _find_seq(self, uid: str) -> Sequence | None:
        return next((s for s in self.project.sequences if s.uid == uid), None) if self.project else None

    def _selected_nested(self) -> Clip | None:
        if self.doc is None:
            return None
        uid = self.timeline.anchor if self.timeline.anchor in self.timeline.selection else None
        for t, c in edit.all_clips(self.seq):
            if c.nested and (c.uid == uid or uid is None and c.uid in self.timeline.selection):
                return c
        return None

    def open_sequence(self, uid: str) -> None:
        """Dwuklik na klipie sekwencji: edycja zagnieżdżonej; „Wróć” prowadzi do nadrzędnej."""
        sub = self._find_seq(uid)
        if sub is None or self.doc is None or sub is self.seq:
            return
        self._pause()
        trail = getattr(self, "_trail", []) + [self.seq.uid]
        self._trail = trail
        self.set_current(sub.uid, keep_trail=True)
        self.status.emit(tr("Edytujesz sekwencję zagnieżdżoną „{name}” – zmiany widać we wszystkich miejscach, "
                            "gdzie jest użyta.").format(name=sub.name))

    def open_nested(self, uid: str | None = None) -> None:
        c = self._selected_nested() if uid is None else edit.find_clip(self.seq, uid)[1]
        if c is not None and c.nested:
            self.open_sequence(c.media)

    def go_parent(self) -> None:
        trail = getattr(self, "_trail", [])
        if not trail:
            return
        parent = self._find_seq(trail.pop())
        if parent is None:
            self._trail = []
            return
        self._pause()
        self.set_current(parent.uid, keep_trail=True)

    def nest_selection(self) -> None:
        """„Zagnieźdź zaznaczone”: klipy (z połączonymi) przenosi do nowej sekwencji i wstawia ją w ich miejsce."""
        if not self.doc or not self.project:
            return
        sel = list(self.timeline.selection)
        if not sel:
            self.status.emit(tr("Zaznacz klipy do zagnieżdżenia."))
            return
        self._pause()
        n = sum(1 for s in self.project.sequences if s.name.startswith(tr("Zagnieżdżona"))) + 1
        name = tr("Zagnieżdżona {n}").format(n=n)
        made: dict = {}

        def fn():
            sub, clips = nesting.nest(self.seq, sel, self.project.media, name)
            self.project.sequences.append(sub)       # przed odświeżeniem podglądu – klip musi znaleźć sekwencję
            made["sub"], made["clips"] = sub, clips
        try:
            self.doc.edit(tr("Zagnieźdź zaznaczone"), fn)
        except nesting.NestError as e:
            self.status.emit(tr(str(e)))
            return
        sub = made["sub"]
        self.project.mark_structure_dirty()
        self._add_doc(sub)
        self._fill_tabs()                            # zagnieżdżona – bez zakładki, w liście ▾
        self.timeline.select([c.uid for c in made["clips"]])
        self.sequences_changed.emit()
        self.status.emit(tr("Utworzono sekwencję „{name}” – dwuklik na klipie otwiera ją do edycji.").format(name=name))

    def unnest_clip(self, uid: str | None = None) -> None:
        """„Rozbij”: klip sekwencji zastępują kopie jej klipów (sekwencja zostaje w projekcie)."""
        if not self.doc or not self.project:
            return
        c = self._selected_nested() if uid is None else edit.find_clip(self.seq, uid)[1]
        if c is None or not c.nested:
            self.status.emit(tr("Zaznacz klip sekwencji zagnieżdżonej."))
            return
        self._pause()
        cuid = c.uid
        out: dict = {}

        def fn():
            out["r"] = nesting.unnest(self.seq, cuid, self.project.media)
        try:
            self.doc.edit(tr("Rozbij sekwencję zagnieżdżoną"), fn)
        except nesting.NestError as e:
            self.status.emit(tr(str(e)))
            return
        uids, lossy = out["r"]
        self.timeline.select(uids)
        if lossy:
            self.status.emit(tr("Rozbito sekwencję – ustawienia klipu sekwencji (położenie, efekty, głośność) "
                                "nie zostały przeniesione na klipy."))
        else:
            self.status.emit(tr("Rozbito sekwencję ({n} klipów).").format(n=len(uids)))

    def insert_sequence(self, uid: str, at: int | None = None) -> list:
        if not self.doc or not self.project:
            return []
        sub = self._find_seq(uid)
        if sub is None:
            return []
        if not nesting.can_nest(self.seq, sub, self.project.media):
            self.status.emit(tr("Nie można wstawić sekwencji do niej samej ani do sekwencji, która ją zawiera."))
            return []
        if sub.duration <= 0:
            self.status.emit(tr("Sekwencja jest pusta – nie ma czego wstawić."))
            return []
        at = self._t() if at is None else at
        made = self.doc.edit(tr("Wstaw sekwencję"), lambda: self.seq.insert_sequence(sub, at)) or []
        self.timeline.select([c.uid for c in made])
        return made

    def _fill_insert_menu(self, m: QMenu, at: int | None = None) -> None:
        m.clear()
        if not self.project or not self.doc:
            return
        for s in self.project.sequences:
            if s is self.seq:
                continue
            a = m.addAction(f"{s.name}  ·  {format_duration(ticks_to_s(s.duration))}",
                            lambda u=s.uid: self.insert_sequence(u, at))
            a.setEnabled(s.duration > 0 and nesting.can_nest(self.seq, s, self.project.media))
        if m.isEmpty():
            m.addAction(tr("Brak innych sekwencji w projekcie")).setEnabled(False)

    # ================================================================ rozdziały YouTube
    def show_chapters(self) -> None:
        if not self.doc:
            return
        self._pause()
        from studio_hd.ui.video.chapters_dialog import ChaptersDialog
        from studio_hd.ui.video.export_dialog import default_dir
        ChaptersDialog(self.seq, self, self.episode_dir("captions") or default_dir(self.settings)).exec()

    # ================================================================ wstawianie
    def insert_asset(self, aid: int, at: int | None = None, track_uid: str | None = None, show: bool = True) -> list:
        """Asset biblioteki na oś. ``show=False`` (kafelek panelu biblioteki) – Właściwości się nie otwierają."""
        if self.lib is None or not self.project:
            return []
        a = self.lib.get(aid)
        if a is not None and not a.is_media:
            return self.insert_library_element(a, at, track_uid, show)
        if a is None:
            return []
        if a.missing:
            self.status.emit(tr("Brak pliku: {name}").format(name=a.name))
            return []
        try:
            ref = self.project.media.add(a.path, a.media_info, a.signature or None)
        except (MediaError, OSError):
            self.status.emit(tr("Nie można otworzyć pliku multimedialnego"))
            return []
        if a.name and not ref.name:
            ref.name = a.name
        return self.insert_ref(ref, at, track_uid, music=a.kind == "music")

    def insert_library_element(self, a, at: int | None = None, track_uid: str | None = None,
                               show: bool = True) -> list:
        """Obraz, zapisany element albo styl tekstu z biblioteki jako klip nakładki."""
        from studio_hd.core.assets_db import IMAGE_KINDS
        if a.kind in IMAGE_KINDS or a.kind == "sticker":
            if not a.path:
                return []
            data, name = velements.image_element(a.path), a.name
        elif a.kind == "element" and a.json:
            data, name = a.json, a.name
        elif a.kind == "textstyle":
            data, name = velements.text_element(tr("TWÓJ TEKST"), a.json or {}, self._text_size()), tr("Napis")
            return self.insert_element(data, name, at, track_uid, show=show, text=True)
        else:
            self.status.emit(tr("Tego rodzaju assetu nie można wstawić na oś czasu."))
            return []
        return self.insert_element(data, name, at, track_uid, show=show)

    def _text_size(self) -> int:
        return round(min(self.seq.width, self.seq.height) * 0.09) if self.seq else 96

    def default_anims(self) -> dict:
        """Domyślne animacje wejścia / wyjścia nowych napisów (Ustawienia → Tryb Wideo, zakładka Animacja)."""
        return default_anims(self.settings, self.seq.fps) if self.seq is not None else {}

    def script_duration(self) -> int:
        """Długość nowego napisu scenariusza w tickach (Ustawienia → Tryb Wideo → Nowe napisy)."""
        return s_to_ticks(script_duration(self.settings))

    def insert_element(self, data: dict, name: str = "", at: int | None = None, track_uid: str | None = None,
                       seconds: float = velements.ELEMENT_DURATION_S, show: bool = True, text: bool = False,
                       props: dict | None = None) -> list:
        """Element na oś; ``text=True`` – nowy napis (dostaje domyślne animacje); ``props`` – dodatkowe właściwości
        klipu (np. animacja CTA i prostokąt) w tym samym kroku cofania."""
        if self.doc is None:
            return []
        t = self._t() if at is None else at
        label = name or velements.element_label(data)

        def fn():
            if track_uid == NEW_VISUAL:                  # upuszczony nad najwyższą ścieżką obrazu – nowa ścieżka
                track = edit.ensure_free_track(self.seq, "visual")
            else:
                track = self.doc.track(track_uid) if track_uid else None
            c = self.seq.insert_element(data, t, s_to_ticks(seconds), track, label)
            if props:
                c.props.update(copy.deepcopy(props))
            if anims:
                P.apply_anims(c, anims)
            return c
        anims = self.default_anims() if text else None
        c = self.doc.edit(tr("Dodaj element"), fn)
        if c is not None:
            self.timeline.select([c.uid])
            if show:
                self.show_properties()
            self.status.emit(tr("Dodano: {name} ({dur})").format(name=label, dur=format_duration(seconds)))
            return [c]
        return []

    def add_text(self) -> None:
        if not self.doc:
            return
        new = self.insert_element(velements.text_element(tr("TWÓJ TEKST"), self._text_style(), self._text_size()),
                                  tr("Napis"), text=True)
        if new:
            self._edit_text(new[0].uid)

    # ================================================================ scenariusz (etap 24)
    def add_script_line(self, which: int | str = 0, at: int | None = None) -> Clip | None:
        """Napis scenariusza w miejscu głowicy (T – 1. styl, G – 2. styl; ``which`` – numer albo id stylu).
        Odtwarzanie trwa, Właściwości się nie otwierają – stuka się w rytm wypowiedzi, teksty wpisuje w Scenariuszu."""
        if self.doc is None:
            return None
        styles = SC.styles_of(self.seq)
        if isinstance(which, int):
            if not 0 <= which < len(styles):
                self.status.emit(tr("Sekwencja nie ma {n}. stylu napisów scenariusza.").format(n=which + 1))
                return None
            st = styles[which]
        else:
            st = SC.style(self.seq, which)
        t = self._t() if at is None else at
        anims, dur = self.default_anims(), self.script_duration()
        c = self.doc.edit(tr("Napis scenariusza"),
                          lambda: SC.insert_line(self.seq, t, st["id"], duration=dur, anims=anims))
        if c is not None:
            self.timeline.select([c.uid])
            n = next((e.n for e in SC.entries(self.seq) if e.uid == c.uid), 0)
            self.status.emit(tr("Napis scenariusza {n}: {style}").format(n=n, style=st.get("name", "")))
        return c

    def _fill_script_menu(self, m: QMenu, at: int | None = None) -> None:
        m.clear()
        if self.seq is None:
            return
        for i, st in enumerate(SC.styles_of(self.seq)):
            a = m.addAction(style_icon(st), st.get("name", ""), lambda sid=st["id"]: self.add_script_line(sid, at))
            act = self.actions_by_id.get(f"script_line{i + 1}")
            if act is not None:
                a.setShortcut(act.shortcut())
                a.setShortcutVisibleInContextMenu(True)
        m.addSeparator()
        m.addAction(icon("palette"), tr("Style napisów scenariusza…"), self.show_script_styles)

    def _update_script_actions(self) -> None:
        styles = SC.styles_of(self.seq) if self.seq is not None else SC.DEFAULT_STYLES
        for i in (0, 1):
            a = self.actions_by_id.get(f"script_line{i + 1}")
            if a is None:
                continue
            if i < len(styles):
                a.setText(tr("Napis scenariusza: {style}").format(style=styles[i].get("name", "")))
                a.setIcon(style_icon(styles[i]))
            a.setEnabled(self.doc is not None and i < len(styles))

    def show_script(self) -> None:
        """Okno Scenariusza (niemodalne, jedno na workspace)."""
        if self.doc is None:
            return
        from studio_hd.ui.video.script_window import ScriptWindow
        if self.script_window is None:
            self.script_window = ScriptWindow(self)
        self.script_window.set_document(self.doc)
        self.script_window.show()
        self.script_window.raise_()
        self.script_window.activateWindow()

    def show_script_styles(self, run: bool = True):
        """Okno stylów napisów scenariusza; OK = jeden krok cofania. ``run=False`` – okno bez ``exec`` (testy)."""
        if self.doc is None:
            return None
        from studio_hd.ui.video.script_window import ScriptStylesDialog
        parent = self.script_window if self.script_window is not None and self.script_window.isVisible() else self
        dlg = ScriptStylesDialog(self.seq, parent, lib=self.lib)
        if run and dlg.exec() == QDialog.DialogCode.Accepted:
            self.apply_script_styles(dlg.styles())
        return dlg

    def apply_script_styles(self, styles: list[dict]) -> int:
        """Nowe style sekwencji; napisy stylów, które się zmieniły, dostają nowy wygląd (usunięty styl → pierwszy).
        Zwraca liczbę zmienionych napisów."""
        if self.doc is None or not styles:
            return 0
        seq = self.seq
        old = {s["id"]: s for s in SC.styles_of(seq)}

        def fn():
            seq.script_styles = copy.deepcopy(styles)
            new = {s["id"]: s for s in seq.script_styles}
            n = 0
            for _t, c in edit.all_clips(seq):
                if not SC.is_script(c):
                    continue
                sid = SC.style_id(c)
                st = new.get(sid)
                if st is None or st != old.get(sid):
                    SC.restyle(seq, c, st or seq.script_styles[0])
                    n += 1
            return n
        n = self.doc.edit(tr("Style napisów"), fn) or 0
        self._update_script_actions()
        return n

    def _text_style(self) -> dict:
        """Ostatnio użyty styl napisu z Grafiki, inaczej „YouTube klasyk”."""
        main = self.window()
        style = dict(main.last_text_style) if getattr(main, "last_text_style", None) else None
        if not style:
            from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
            style = BUILTIN_TEXT_STYLES["YouTube klasyk"]
        return style

    def _shape_menu(self) -> QMenu:
        from studio_hd.canvas.items.shape import SHAPE_KINDS
        m = QMenu(tr("Dodaj kształt"), self)
        m.setIcon(icon("shape"))
        for kind, label in SHAPE_KINDS.items():
            m.addAction(tr(label), lambda k=kind: self.insert_shape(k))
        return m

    def insert_shape(self, kind: str, at: int | None = None, track_uid: str | None = None, show: bool = True) -> list:
        from studio_hd.canvas.items.shape import SHAPE_KINDS
        if not self.seq or kind not in SHAPE_KINDS:
            return []
        return self.insert_element(velements.shape_element(kind, min(self.seq.width, self.seq.height) * 0.3),
                                   tr(SHAPE_KINDS[kind]), at, track_uid, show=show)

    def insert_paths(self, paths: list[str], at: int | None = None, track_uid: str | None = None) -> list:
        clips = []
        for p in paths:
            if self.lib is not None:
                res = self.lib.import_file(p)
                if res.aid is None:
                    self.status.emit(res.reason or tr("Nie udało się zaimportować pliku."))
                    continue
                new = self.insert_asset(res.aid, at, track_uid)
            else:
                new = self.insert_ref(self.project.media.add(p), at, track_uid)
            if new:
                clips += new
                at = max(c.end for c in new)
        return clips

    def _should_match(self, ref: MediaRef) -> bool:
        seq = self.seq
        if any(t.clips for t in seq.tracks) or not ref.info.has_video:
            return False
        w, h = ref.info.display_size
        fps = Fraction(ref.info.fps_num, ref.info.fps_den or 1) if ref.info.fps_num else seq.fps
        if (w, h, fps) == (seq.width, seq.height, seq.fps):
            return False
        if seq.uid in self.auto_match:
            return True
        if not self.ask_match:
            return False
        txt = tr("Dopasować sekwencję do klipu ({w}×{h}, {fps} kl/s)?").format(w=w, h=h, fps=fps_label(fps))
        return QMessageBox.question(self, tr("Ustawienia sekwencji"), txt) == QMessageBox.StandardButton.Yes

    def insert_ref(self, ref: MediaRef, at: int | None = None, track_uid: str | None = None,
                   music: bool = False) -> list:
        if self.doc is None:
            return []
        seq = self.seq
        match = self._should_match(ref)
        t = self.player.position if at is None and self.player else (at or 0)
        from studio_hd.ui.video import stt_jobs as STJ
        from studio_hd.video.media import voice_positions
        mics = voice_positions(ref.info.audio) if STJ.stt_opt(self.settings, "stt/auto_voice") else []
        marks = self._recording_markers(ref)
        added = 0

        def fn():
            nonlocal added
            if match:
                edit.match_media(seq, ref)
            before = {x.uid for x in seq.tracks if x.voice}
            clips = seq.insert_media(ref, at=t, voice=bool(mics))    # ścieżka mikrofonu → ścieżka z głosem
            self._prefer_track(clips, track_uid)
            if mics:
                edit.settle_voice(seq, clips, mics, before)
            if music:                                    # kategoria „Muzyka”: ścieżka ściszana pod głosem
                for c in clips:
                    tr_, _c = edit.find_clip(seq, c.uid)
                    if tr_ is not None and tr_.kind == "audio" and not tr_.voice:
                        tr_.music = True
            if marks and clips:                          # znaczniki naciśnięte w OBS – ten sam wpis cofania
                added = edit.add_recording_markers(seq, clips[0], marks, {
                    "marker": tr("Znacznik {n}"), "highlight": tr("Highlight {n}"), "chapter": tr("Rozdział {n}")})
            return clips
        clips = self.doc.edit(tr("Dodaj klip"), fn) or []
        self.auto_match.discard(seq.uid)
        if clips:
            self.proxies.evaluate([ref])                 # ciężkie nagranie (4K, HEVC 10-bit…) – proxy w tle
        if clips:
            self.timeline.select([c.uid for c in clips])
            text = tr("Dodano: {name} ({dur})").format(
                name=ref.display_name, dur=format_duration(ticks_to_s(clips[0].duration)))
            if added:
                text += " · " + tr("znaczniki z OBS: {n}").format(n=added)
            self.status.emit(text)
            if match:
                self.preview.set_aspect(seq.width, seq.height)
                self._fill_tabs()
        return clips

    def _recording_markers(self, ref: MediaRef) -> list:
        """Znaczniki, które użytkownik nacisnął w OBS w trakcie tego nagrania (Ustawienia → OBS)."""
        from studio_hd.core import obs_bridge as OB
        if not ref.info.has_video or not OB.load_settings(self.settings).markers:
            return []
        return OB.read_markers(ref.path)

    def _prefer_track(self, clips, track_uid: str | None) -> None:
        """Upuszczony na konkretną ścieżkę: przenosi tam klip, jeżeli jest miejsce. ``NEW_VISUAL`` / ``NEW_AUDIO``
        (pas nad / pod ścieżkami, etap 14) – na pustą najwyższą / najniższą ścieżkę albo nową."""
        if not track_uid or not clips:
            return
        new = {NEW_VISUAL: "visual", NEW_AUDIO: "audio"}.get(track_uid)
        want = None if new else next((t for t in self.seq.tracks if t.uid == track_uid), None)
        if want is None and new is None:
            return
        for c in clips:
            tr_, _c = edit.find_clip(self.seq, c.uid)
            if tr_ is None or tr_ is want:
                continue
            if new is not None:
                if (tr_.kind == "audio") != (new == "audio"):
                    continue
                want = edit.ensure_free_track(self.seq, new, {c.uid})
                if want is not tr_ and not edit.move_to(self.seq, [c.uid], 0, want.uid, linked=False, anchor=c.uid) \
                        and not want.clips:
                    edit.remove_track(self.seq, want.uid)
                break
            if not edit.same_group(tr_.kind, want.kind):
                continue
            edit.move_to(self.seq, [c.uid], 0, want.uid, linked=False, anchor=c.uid)
            break

    def _on_drop(self, payload, t, track_uid) -> None:
        kind, items = payload
        if kind == "assets":
            for aid in items:
                new = self.insert_asset(aid, t, track_uid, show=False)
                if new:
                    t = max(c.end for c in new)
        elif kind == "items":                        # kafelki panelu biblioteki (etap 15)
            for key in items:
                new = self.insert_item(key, t, track_uid)
                if new:
                    t = max(c.end for c in new)
        else:
            self.insert_paths(items, t, track_uid)

    def insert_item(self, key: str, at: int | None = None, track_uid: str | None = None) -> list:
        """Kafelek spoza bazy assetów: „asset:<id>”, „seq:<uid>”, „ref:<uid>”, „shape:<rodzaj>”, „title:<preset>”."""
        kind, _s, val = key.partition(":")
        if kind == "asset" and val.isdigit():
            return self.insert_asset(int(val), at, track_uid, show=False)
        if kind == "seq":
            return self.insert_sequence(val, at)
        if kind == "ref" and self.project is not None:
            ref = self.project.media.get(val)
            return self.insert_ref(ref, at, track_uid) if ref is not None and not ref.missing else []
        if kind == "shape":
            return self.insert_shape(val, at, track_uid, show=False)
        if kind == "title":
            return self.add_animated_text(val, at, track_uid) or []
        if kind == "cta":
            tid, _s, plat = val.partition(":")
            return self.add_cta(tid, plat or None, at, track_uid)
        return []

    # ================================================================ media projektu (panel biblioteki, etap 15)
    def used_signatures(self) -> set[str]:
        """Sygnatury plików użytych na osi którejkolwiek sekwencji projektu (✓ na kafelkach)."""
        if not self.project:
            return set()
        pool = self.project.media
        out = set()
        for s in self.project.sequences:
            for uid in s.media_uids():
                r = pool.get(uid)
                if r is not None:
                    out.add(r.signature)
        return out

    def add_to_project(self, aid: int):
        """Wideo / audio z biblioteki do mediów projektu (bez wstawiania na oś) – kategoria „Projekt”."""
        a = self.lib.get(aid) if self.lib is not None else None
        if a is None or not a.is_media or a.missing or not self.project:
            return None
        if self.project.media.by_signature(a.signature) is not None:
            return self.project.media.by_signature(a.signature)
        try:
            ref = self.project.media.add(a.path, a.media_info, a.signature or None)
        except (MediaError, OSError):
            return None
        if a.name and not ref.name:
            ref.name = a.name
        self.project.mark_structure_dirty()
        self.dirty_changed.emit()
        return ref

    def remove_from_project(self, ref_uid: str) -> bool:
        """„Usuń z projektu” – tylko medium nieużyte na osi (zostaje w bibliotece)."""
        if not self.project:
            return False
        ref = self.project.media.get(ref_uid)
        if ref is None or ref.signature in self.used_signatures():
            return False
        self.project.media.remove(ref_uid)
        self.project.mark_structure_dirty()
        self.dirty_changed.emit()
        self.library.refresh_project()
        return True

    def make_proxy_for_asset(self, aid: int) -> None:
        ref = self.add_to_project(aid)
        if ref is not None:
            self.make_proxy(ref)

    # ================================================================ transport
    def seek(self, t: int) -> None:
        if self.player:
            self.player.seek(t)

    def go_end(self) -> None:
        """Ostatnia klatka projektu (nie za koniec – etap 18)."""
        if self.player and self.seq:
            self.player.pause()
            self.player.seek(self.player.last_frame())

    def set_play_rate(self, rate: float) -> None:
        """Prędkość podglądu (Spacja / Odtwórz, etap 18) – przycisk „1×”, skróty, Ustawienia; pamiętana."""
        from studio_hd.video.playback import nearest_rate, rate_label
        from studio_hd.i18n import language
        rate = nearest_rate(rate)
        changed = rate != self.transport.rate
        self.transport.set_rate(rate)
        if self.player is not None:
            self.player.set_rate(rate)
        if play_rate(self.settings) != rate:
            self.settings.setValue(PLAY_RATE_KEY, rate)
        if changed:
            self.status.emit(tr("Prędkość odtwarzania: {rate}").format(rate=rate_label(rate, language() == "pl")))

    def _on_position(self, t: int) -> None:
        self.timeline.set_playhead(t)
        self.preview.update()
        if self.seq is not None:
            self.transport.set_time(t, self.seq.duration, self.seq.fps)
        if self.player is not None and self.player.playing:
            self.timeline.ensure_visible(t)
        else:
            self.inspector.refresh_time()

    def _on_frame(self, img) -> None:
        self.preview.set_image(img)
        if self._fullscreen is not None:
            self._fullscreen.set_image(img)

    def _on_scrub(self, active: bool) -> None:
        if active and self.player and self.player.playing:
            self._resume_after_scrub = True
            self.player.pause()
        elif not active and self._resume_after_scrub:
            self._resume_after_scrub = False
            self.player.play()

    def _on_doc_changed(self) -> None:
        if self.player is not None and self.doc is not None and self.sender() is self.doc:
            self.player.refresh()
            self.transport.set_time(self.player.position, self.seq.duration, self.seq.fps)
            self.preview.set_aspect(self.seq.width, self.seq.height)
            self.inspector.refresh()
            if self.properties_open:
                self._props_title()
            self.preview.update()
        self._update_actions()
        self.seq_tabs.refresh_labels()               # nazwa po zmianie / cofnięciu, „•”
        self.library.schedule_refresh()              # ✓ „użyte”, liczniki (z opóźnieniem)

    def _anchor_audio(self):
        """Kliknięty klip dźwięku (zaznaczenie z linkowaniem obejmuje też jego obraz) albo None."""
        uid = self.timeline.anchor
        if self.doc is None or uid is None or uid not in self.timeline.selection:
            return None
        _t, c = edit.find_clip(self.seq, uid)
        return c if c is not None and c.audio_track is not None else None

    def selected_visual_clip(self):
        """Jedyny zaznaczony klip obrazu (wideo albo element) – dla panelu Właściwości i uchwytów podglądu.
        Gdy kliknięto klip dźwięku z grupy obraz + dźwięk – None (panel pokazuje sam dźwięk)."""
        if self.doc is None or self._anchor_audio() is not None:
            return None
        sel = self.timeline.selection
        vis = [c for t, c in edit.all_clips(self.seq) if c.uid in sel and is_visual(c, t)]
        return vis[0] if len(vis) == 1 else None

    def selected_audio_clips(self) -> list:
        """Klipy dźwięku dla panelu Właściwości: zaznaczone klipy audio albo dźwięk jedynego zaznaczonego klipu
        wideo (połączony)."""
        if self.doc is None:
            return []
        sel = self.timeline.selection
        clips = [(t, c) for t, c in edit.all_clips(self.seq) if c.uid in sel]
        vis = [c for t, c in clips if is_visual(c, t)]
        aud = [c for _t, c in clips if c.audio_track is not None]
        anchor = self._anchor_audio()
        if anchor is not None:                       # kliknięty dźwięk: bez jego „rodzeństwa” z tego samego nagrania
            return [anchor] + [c for c in aud if c is not anchor and (not c.link or c.link != anchor.link)]
        if len(vis) > 1:
            return []
        if len(vis) == 1:
            v = vis[0]
            linked = [c for _t, c in edit.all_clips(self.seq) if v.link and c.link == v.link and c.audio_track is not None]
            return linked + [c for c in aud if c not in linked]
        return aud

    def _edit_text(self, uid: str) -> None:
        c = edit.find_clip(self.seq, uid)[1] if self.doc is not None and uid else None
        if c is not None and isinstance(c.props.get("cta"), dict):     # animacja social media – jej zakładka
            self.show_properties("cta")
            return
        self.show_properties("text")
        self.inspector.focus_text()

    def toggle_fullscreen(self) -> None:
        if self._fullscreen is not None:
            self._fullscreen.close()
            return
        fs = FullscreenPreview()
        fs.set_aspect(self.seq.width if self.seq else 16, self.seq.height if self.seq else 9)
        fs.set_image(self.preview.image)
        fs.key_pressed.connect(self._fullscreen_key)
        fs.closed.connect(self._fullscreen_closed)
        scr = self.window().screen() if self.window() else None
        if scr is not None:
            fs.setGeometry(scr.geometry())
        self._fullscreen = fs
        fs.showFullScreen()
        if self.player:
            self.player.set_scale(1.0)

    def _fullscreen_closed(self) -> None:
        self._fullscreen = None
        if self.player:
            self.player.set_scale(self.transport.quality.currentData())

    def _fullscreen_key(self, e) -> None:
        seq = QKeySequence(e.keyCombination())
        for a in self.actions_by_id.values():
            if any(s.matches(seq) == QKeySequence.SequenceMatch.ExactMatch for s in a.shortcuts()) and a.isEnabled():
                a.trigger()
                return

    # ================================================================ edycja
    def _sel(self) -> list[str]:
        return sorted(self.timeline.selection)

    def _t(self) -> int:
        return self.player.position if self.player else 0

    def split_clips(self) -> None:
        if not self.doc:
            return
        sel = self._sel() or None
        new = self.doc.edit(tr("Podziel klip"), lambda: edit.split(self.seq, self._t(), sel))
        if not new:
            self.status.emit(tr("Pod głowicą nie ma klipu do podzielenia."))

    def delete_clips(self, ripple: bool) -> None:
        if not self.doc:
            return
        if self.timeline.trans_sel is not None:         # zaznaczone przejście (blok na cięciu)
            self.remove_transition(self.timeline.trans_sel)
            return
        if self.timeline.kf_sel is not None:            # zaznaczona klatka kluczowa (romb na klipie)
            self.timeline.delete_selected_kf()
            return
        sel = self._sel()
        if not sel:
            return
        label = tr("Usuń i zamknij lukę") if ripple else tr("Usuń klip")
        self.doc.edit(label, lambda: edit.delete(self.seq, sel, ripple, self.timeline.linked))
        self.timeline.clear_selection()

    def trim_to_playhead(self, edge: str) -> None:
        if not self.doc:
            return
        n = self.doc.edit(tr("Przytnij do głowicy"),
                          lambda: edit.trim_to_playhead(self.seq, self._sel(), self._t(), edge, self.doc.pool))
        if not n:
            self.status.emit(tr("Pod głowicą nie ma klipu do przycięcia."))

    def unlink_clips(self) -> None:
        sel = self._sel()
        if not self.doc or not sel:
            return
        if not self.doc.edit(tr("Odłącz dźwięk od obrazu"), lambda: edit.unlink(self.seq, sel)):
            self.status.emit(tr("Zaznaczony klip nie jest połączony z dźwiękiem."))
        self.timeline.selection = set(sel)
        self.timeline.update()
        self.inspector.refresh()

    def link_clips(self) -> None:
        sel = self._sel()
        if not self.doc or len(sel) < 2:
            self.status.emit(tr("Zaznacz klip wideo i klip dźwięku (Ctrl+klik), aby je połączyć."))
            return
        self.doc.edit(tr("Połącz obraz i dźwięk"), lambda: edit.link(self.seq, sel))
        self.inspector.refresh()

    def toggle_clip_mute(self) -> None:
        uids = self._targets()
        if not self.doc or not uids:
            return
        clips = edit.audio_clips(self.seq, uids)
        if clips:
            self.set_clip_muted(not all(c.props.get("muted") for c in clips))

    def ensure_denoise(self, seq: Sequence | None = None) -> None:
        """Odszumione pliki dla klipów z „Odszumianiem” – w tle; do czasu gotowości słychać oryginał."""
        seq = seq or self.seq
        if seq is None or self.project is None:
            return
        for ref, track in AFX.denoise_jobs(seq, self.project.media):
            self.denoise.add(ref, track)

    def _denoise_done(self, _key: str, ok: bool) -> None:
        if not ok:
            if not self.denoise.cancel.is_set():
                self.status.emit(tr("Nie udało się odszumić dźwięku – klip gra bez odszumiania."))
            return
        self.status.emit(tr("Odszumianie gotowe."))
        if self.player is not None:
            self.player.refresh()

    def normalize_clips(self, uids: list[str] | None = None) -> bool:
        """„Normalizuj klip”: pomiar LUFS fragmentu pliku i stała korekta do −14 LUFS (``gain_norm``)."""
        if not self.doc:
            return False
        self._pause()
        clips = [c for c in (self.selected_audio_clips() if uids is None else
                             [edit.find_clip(self.seq, u)[1] for u in uids]) if c is not None]
        if not clips:
            self.status.emit(tr("Zaznacz klip z dźwiękiem, aby go znormalizować."))
            return False
        from studio_hd.ui.video.export_dialog import ExportRunner
        pool = self.project.media
        items = [(c.uid, Clip.from_dict(c.to_dict()), pool.get(c.media)) for c in clips]
        items = [it for it in items if it[2] is not None and not it[2].missing]
        if not items:
            return False
        pd = QProgressDialog(tr("Pomiar głośności…"), tr("Anuluj"), 0, 1000, self)
        pd.setWindowTitle(tr("Normalizuj głośność klipu"))
        pd.setWindowModality(Qt.WindowModality.WindowModal)
        pd.setMinimumDuration(400)
        runner = ExportRunner(self)
        result: dict = {}

        def measure(progress, cancel):
            out = {}
            for i, (uid, c, ref) in enumerate(items):
                def prog(d, n, i=i):
                    progress(int(1000 * (i + d / max(1, n)) / len(items)), 1000, 0.0, 0.0)
                try:
                    out[uid] = AFX.measure_clip(c, ref, progress=prog, cancel=cancel)
                except InterruptedError:
                    raise vexport.ExportCancelled() from None
            return out
        runner.progress.connect(lambda f, n, _e, _s: pd.setValue(int(1000 * f / max(1, n))))
        runner.finished.connect(lambda r: result.update(values=r))
        runner.failed.connect(lambda m: result.update(error=m))
        runner.cancelled.connect(lambda: result.update(cancelled=True))
        pd.canceled.connect(runner.cancel_event.set)
        runner.start(measure)
        while runner.running:
            QApplication.processEvents()
            runner.thread.join(0.02)
        QApplication.processEvents()
        pd.reset()
        pd.deleteLater()
        runner.deleteLater()
        values = result.get("values")
        if not values:
            if "error" in result:
                QMessageBox.warning(self, tr("Normalizuj głośność klipu"), result["error"])
            return False

        def fn():
            for uid, lufs in values.items():
                c = edit.find_clip(self.seq, uid)[1]
                if c is None:
                    continue
                g = AFX.norm_gain_db(lufs)
                if abs(g) < 0.05:
                    c.props.pop("gain_norm", None)
                else:
                    c.props["gain_norm"] = round(g, 2)
        self.doc.edit(tr("Normalizuj głośność klipu"), fn)
        lufs = next(iter(values.values()))
        if lufs == float("-inf"):
            self.status.emit(tr("Klip jest cichy – nie ma czego normalizować."))
        else:
            self.status.emit(tr("Głośność klipu: {a} LUFS → −14 LUFS.").format(
                a=f"{lufs:.1f}".replace(".", ",").replace("-", "−")))
        self.inspector.refresh()
        return True

    def _update_meters(self) -> None:
        """Wskaźniki poziomu na nagłówkach ścieżek (co ok. 30 ms podczas odtwarzania; potem opadają)."""
        lv = self.player.current_levels() if self.player is not None else None
        alive = self.timeline.set_levels(lv)
        if self.properties_open:
            self.inspector.update_meter()                # wskaźnik w zakładce Dźwięk (poziom ścieżki klipu)
        if not alive and (self.player is None or not self.player.playing):
            self.meter_timer.stop()

    def toggle_clips(self) -> None:
        sel = self._sel()
        if not self.doc or not sel:
            return

        def fn():
            clips = [edit.find_clip(self.seq, u)[1] for u in sel]
            on = not all(c.enabled for c in clips if c)
            for c in clips:
                if c:
                    c.enabled = on
        self.doc.edit(tr("Włącz / wyłącz klip"), fn)

    def select_all(self) -> None:
        if self.seq:
            self.timeline.select([c.uid for _t, c in edit.all_clips(self.seq)])

    def select_beside(self, forward: bool) -> None:
        """Ctrl+Alt+Shift+→ / ←: klipy wszystkich ścieżek od głowicy w prawo / w lewo (także ten pod głowicą)."""
        if self.seq:
            self.timeline.select(edit.clips_beside(self.seq, self._t(), forward))

    # ================================================================ schowek klipów (etap 20)
    @staticmethod
    def _text_focus() -> bool:
        """Fokus w polu tekstowym – tam Ctrl+C / V / X to zwykłe kopiowanie tekstu, nie klipów."""
        return isinstance(QApplication.focusWidget(), (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

    def clip_data(self, uids=None) -> dict | None:
        """Dane schowka dla zaznaczenia (albo ``uids``) – bez zapisu do schowka systemowego."""
        sel = list(uids) if uids is not None else self._sel()
        if not self.doc or not sel:
            return None
        return CB.copy_clips(self.seq, sel, self.doc.pool, self.timeline.linked, self.timeline.anchor,
                             source={"project": getattr(self.project, "uid", "")})

    def clipboard_clips(self) -> dict | None:
        """Klipy w schowku systemowym (z tego albo innego okna / projektu); brak – None."""
        data = SCB.read_json(CB.MIME)
        return data if CB.is_clip_data(data) else None

    def has_clipboard(self) -> bool:
        md = QGuiApplication.clipboard().mimeData()
        return md is not None and (md.hasFormat(CB.MIME) or md.hasImage() or md.hasUrls()
                                   or bool(md.hasText() and md.text().strip()))

    def copy_clips(self) -> dict | None:
        """Ctrl+C: zaznaczone klipy (z połączonymi, przejściami, efektami…) do schowka systemowego. None – nic tam
        nie trafiło (brak zaznaczenia albo schowek zajęty), więc „Wytnij” niczego nie usuwa."""
        if self._text_focus():
            return None
        data = self.clip_data()
        if data is None:
            self.status.emit(tr("Zaznacz klipy do skopiowania."))
            return None
        if not SCB.put(CB.MIME, json.dumps(data, ensure_ascii=False).encode("utf-8")):
            self.status.emit(tr("Nie udało się skopiować – schowek jest zajęty przez inny program. "
                                "Spróbuj jeszcze raz."))
            return None
        self.status.emit(tr("Skopiowano klipy: {n}").format(n=len(data["clips"])))
        return data

    def cut_clips(self) -> dict | None:
        """Ctrl+X: kopiuje i usuwa (luka zostaje – jak „Usuń klip”); skopiowane znaczniki idą razem z klipami."""
        if self._text_focus() or not self.doc:
            return None
        sel = self._sel()
        data = self.copy_clips()
        if data is None:
            return None
        marks = CB.copied_marker_uids(data)

        def fn():
            edit.delete(self.seq, sel, False, self.timeline.linked)
            for uid in marks:
                edit.remove_marker(self.seq, uid)
        self.doc.edit(tr("Wytnij"), fn)
        self.timeline.clear_selection()
        return data

    def paste(self, at: int | None = None, track_uid: str | None = None, insert: bool = False) -> list:
        """Ctrl+V: klipy ze schowka w miejscu głowicy; obraz – klip obrazu („Wklejony obraz” w bibliotece);
        obiekty z Grafiki – element; pliki z Eksploratora – jak upuszczone; tekst – napis. ``insert``
        (Ctrl+Shift+V) – klipy z rozsunięciem."""
        if self._text_focus() or not self.doc:
            return []
        t = self._t() if at is None else max(0, int(at))
        target = track_uid or self.timeline.active_track
        data = self.clipboard_clips()
        if data is not None:
            return self.paste_clip_data(data, t, target, insert)
        md = QGuiApplication.clipboard().mimeData()
        new: list = []
        if md is None:
            pass
        elif md.hasFormat(GRAPHICS_MIME):                       # obiekty z Grafiki – jako element
            new = self._paste_graphics_items(SCB.read(GRAPHICS_MIME), t, target)
            if not new and md.hasImage():
                new = self._paste_image(md, t, target)
        elif md.hasImage():
            new = self._paste_image(md, t, target)
        elif md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            new = self.insert_paths(paths, t, target) if paths else []
        elif md.hasText() and md.text().strip():
            text = md.text().strip()[:500]
            new = self.insert_element(velements.text_element(text, self._text_style(), self._text_size()),
                                      tr("Napis"), t, target, show=False, text=True)
        if new:
            self.timeline.select([c.uid for c in new])
            self.seek(max(c.end for c in new))
        elif md is None or not (md.hasImage() or md.hasUrls() or md.hasText()):
            self.status.emit(tr("Schowek jest pusty – skopiuj klipy (Ctrl+C), obraz albo tekst."))
        return new

    def paste_clip_data(self, data: dict, t: int, target: str | None = None, insert: bool = False) -> list:
        """Wkleja dane schowka (jeden krok cofania); zaznacza wklejone, głowica na końcu wklejonego fragmentu."""
        if not self.doc:
            return []
        seq, pool = self.seq, self.doc.pool
        res = self.doc.edit(tr("Wklej z rozsunięciem") if insert else tr("Wklej"),
                            lambda: CB.paste_clips(seq, data, t, pool, target, insert))
        if res.new_media:
            self.proxies.evaluate(res.new_media)
            self.library.schedule_refresh()
        if res.skipped:
            self.status.emit(tr("Pominięto sekwencję zagnieżdżoną (wklejenie utworzyłoby pętlę albo sekwencji "
                                "nie ma w tym projekcie): {names}").format(names=", ".join(res.skipped)))
        elif res.missing:
            self.status.emit(tr("Pominięto klipy bez pliku: {names}").format(names=", ".join(res.missing)))
        if not res.uids:
            return []
        self.timeline.select(res.uids)
        first = edit.find_clip(seq, res.uids[0])[0]
        if first is not None:
            self.timeline.active_track = first.uid           # kolejne Ctrl+V – dalej na tej samej ścieżce
        self.seek(res.end)
        if not res.skipped and not res.missing:
            msg = tr("Wklejono klipy: {n}").format(n=len(res.uids))
            if res.new_tracks:
                msg += " · " + tr("nowe ścieżki: {n}").format(n=res.new_tracks)
            self.status.emit(msg)
        return [edit.find_clip(seq, u)[1] for u in res.uids]

    def _paste_image(self, md, t: int, target: str | None) -> list:
        qimg = QImage(md.imageData())
        if qimg.isNull() or self.lib is None:
            return []
        from studio_hd.core.imaging import qimage_to_pil
        aid = self.lib.add_image(qimage_to_pil(qimg), tr("Wklejony obraz"), kind="image", tags=["schowek"])
        return self.insert_asset(aid, t, target, show=False)

    def _paste_graphics_items(self, raw: bytes, t: int, target: str | None) -> list:
        """Obiekty skopiowane w Grafice (Ctrl+C na płótnie) – jeden element na osi (tekst zostaje edytowalny)."""
        try:
            from studio_hd.canvas.items import item_from_dict
            items = [item_from_dict(d, new_ids=True) for d in json.loads(raw.decode("utf-8"))]
            data = velements.element_from_items(items) if items else None
        except Exception:                                   # uszkodzone dane – spróbujemy obrazu
            return []
        if not data:
            return []
        return self.insert_element(data, "", t, target, show=False)

    def duplicate_clips(self) -> list:
        """Ctrl+D: kopia zaraz za zaznaczeniem na tych samych ścieżkach (zajęte – nowa ścieżka nad / pod)."""
        if self._text_focus() or not self.doc:
            return []
        sel = self._sel()
        if not sel:
            return []
        res = self.doc.edit(tr("Duplikuj"), lambda: CB.duplicate(self.seq, sel, self.doc.pool, self.timeline.linked))
        if res.uids:
            self.timeline.select(res.uids)
        return [edit.find_clip(self.seq, u)[1] for u in res.uids]

    # ================================================================ między sekwencjami (etap 26)
    def _other_sequences(self) -> list[Sequence]:
        """Cele „Kopiuj / Przenieś do sekwencji”: otwarte zakładki (w ich kolejności), potem reszta projektu."""
        if not self.project or self.seq is None:
            return []
        cur = self.seq.uid
        opened = [u for u in self.open_tabs() if u != cur]
        rest = [q.uid for q in self.project.sequences if q.uid != cur and q.uid not in opened]
        return [s for s in (self._find_seq(u) for u in opened + rest) if s is not None]

    def _tab_probe(self, gpos) -> tuple[str, str] | None:
        uid = self.seq_tabs.tab_at_global(gpos)
        seq = self._find_seq(uid) if uid else None
        return (uid, seq.name) if seq is not None else None

    def _drop_on_tab(self, uid: str, payload) -> None:
        """Kafelek biblioteki / plik upuszczony na zakładkę: przejście na nią i wstawienie na końcu."""
        if self._find_seq(uid) is None:
            return
        if self.seq is None or self.seq.uid != uid:
            self._pause()
            self.set_current(uid)
        self._on_drop(payload, self.seq.duration, None)

    def tab_time(self, uid: str) -> int:
        """Zapamiętana głowica zakładki (bieżąca – głowica odtwarzacza)."""
        if self.seq is not None and uid == self.seq.uid:
            return int(self._t())
        seq = self._find_seq(uid)
        return self._view_of(seq)[0] if seq is not None and self.project else 0

    def _set_tab_time(self, uid: str, t: int) -> None:
        v = self.project.seq_views.setdefault(uid, {})
        v["t"] = int(t)

    def transfer_clips(self, uids=None, dst_uid: str = "", where: str = "end", move: bool = False) -> list[str]:
        """„Kopiuj / Przenieś do sekwencji” i upuszczenie klipów na zakładkę: wklejka na końcu (albo w zapamiętanej
        głowicy) sekwencji ``dst_uid``. Dwa kroki cofania – najpierw w celu „Wklej z „X””, potem (przeniesienie, gdy
        coś wklejono) w źródle „Przenieś do „Y””. Zostajemy w bieżącej zakładce. Zwraca uid nowych klipów w celu."""
        if not self.doc or self._text_focus():
            return []
        src = self.seq
        dst = self._find_seq(dst_uid)
        sel = list(uids) if uids is not None else self._sel()
        if dst is None or dst is src or dst.uid not in self.docs:
            return []
        if move:
            sel = CB.movable(src, sel, self.timeline.linked)
        data = CB.copy_clips(src, sel, self.doc.pool, self.timeline.linked,
                             source={"project": getattr(self.project, "uid", "")}) if sel else None
        if data is None:
            self.status.emit(tr("Zaznacz klipy do przeniesienia.") if move else tr("Zaznacz klipy do skopiowania."))
            return []
        return self._transfer_data(data, dst, where, move)

    def _transfer_data(self, data: dict, dst: Sequence, where: str, move: bool) -> list[str]:
        src, pool = self.seq, self.doc.pool
        self._pause()
        at = CB.dest_time(dst, where, self.tab_time(dst.uid))
        base = CB.base_track(dst)
        res = self.docs[dst.uid].edit(tr("Wklej z „{src}”").format(src=src.name),
                                      lambda: CB.paste_clips(dst, data, at, pool, base))
        if res.skipped:
            self.status.emit(tr("Pominięto sekwencję zagnieżdżoną – wklejenie do „{dst}” utworzyłoby pętlę: "
                                "{names}").format(dst=dst.name, names=", ".join(res.skipped)))
        if not res.uids:
            if not res.skipped:
                self.status.emit(tr("Nic nie wklejono do „{dst}”.").format(dst=dst.name))
            return []
        self._set_tab_time(dst.uid, res.end)            # jak Ctrl+V: głowica celu za wklejonym fragmentem
        if move:
            marks = CB.copied_marker_uids(data) if res.markers else set()
            self.doc.edit(tr("Przenieś do „{dst}”").format(dst=dst.name),
                          lambda: CB.remove_copied(src, res.src_uids, marks))
            self.timeline.clear_selection()
        if self.player is not None:                     # cel bywa zagnieżdżony w bieżącej sekwencji
            self.player.refresh()
        n = len(res.uids)
        if res.skipped:
            pass
        elif move:
            text = tr("Przeniesiono klipy ({n}) na koniec „{dst}”") if where == "end" else \
                tr("Przeniesiono klipy ({n}) do „{dst}” w miejscu głowicy")
            self.status.emit(text.format(n=n, dst=dst.name) + " – " +
                             tr("Ctrl+Z cofa osobno w każdej zakładce."))
        else:
            text = tr("Skopiowano klipy ({n}) na koniec „{dst}”.") if where == "end" else \
                tr("Skopiowano klipy ({n}) do „{dst}” w miejscu głowicy.")
            self.status.emit(text.format(n=n, dst=dst.name))
        self._update_actions()
        return list(res.uids)

    def copy_highlight_to(self, marker_uid: str, dst_uid: str, where: str = "end") -> list[str]:
        """Menu highlightu → „Kopiuj highlight do sekwencji ▸”: materiał zakresu (wszystkie ścieżki, przecięty na
        granicach jak przy Shorcie) wklejony do innej sekwencji."""
        mk = self._marker(marker_uid)
        dst = self._find_seq(dst_uid)
        if mk is None or dst is None or dst is self.seq:
            return []
        a, b = edit.short_span(self.seq, mk)
        data = CB.copy_range(self.seq, a, b, self.doc.pool, skip_marker=marker_uid)
        if data is None:
            self.status.emit(tr("W zakresie highlightu nie ma klipów."))
            return []
        return self._transfer_data(data, dst, where, False)

    def fill_transfer_menu(self, m: QMenu, move: bool, uids=None, marker: str | None = None) -> QMenu:
        """Podmenu „Kopiuj / Przenieś do sekwencji ▸”: każda inna sekwencja ▸ „Na końcu” / „W miejscu głowicy (0:42)”.
        ``marker`` – kopiowanie highlightu (bez zaznaczenia klipów)."""
        from studio_hd.ui.video.seq_tabs import KIND_ICON, seq_kind
        from studio_hd.video.media import format_duration
        m.clear()
        has = marker is not None or bool(list(uids) if uids is not None else self._sel())
        others = self._other_sequences()
        if not others:
            m.addAction(tr("Brak innych sekwencji – nową dodasz przyciskiem „+” przy zakładkach")).setEnabled(False)
        nested = self.project.nested_sequence_uids() if self.project else set()
        opened = set(self.open_tabs())
        sep = False
        for s in others:
            if not sep and s.uid not in opened and m.actions():
                m.addSeparator()
                sep = True
            sm = m.addMenu(icon(KIND_ICON[seq_kind(s, nested)]), s.name)
            sm.setEnabled(has)
            t = format_duration(ticks_to_s(self.tab_time(s.uid)))
            for where, label, ic in (("end", tr("Na końcu"), "to_end"),
                                     ("playhead", tr("W miejscu głowicy ({t})").format(t=t), "in_point")):
                if marker is not None:
                    fn = (lambda u=s.uid, w=where: self.copy_highlight_to(marker, u, w))
                else:
                    fn = (lambda u=s.uid, w=where: self.transfer_clips(uids, u, w, move))
                a = sm.addAction(icon(ic), label, fn)
                a.setProperty("seq_uid", s.uid)
                a.setProperty("where", where)
        if marker is None:
            m.addSeparator()
            m.addAction(self.actions_by_id["seq_from_sel"])
        return m

    def _add_transfer_menus(self, m: QMenu, lazy: bool = False) -> list:
        """„Kopiuj do sekwencji ▸” i „Przenieś do sekwencji ▸” (``lazy`` – wypełniane przy otwarciu: menu główne)."""
        out = []
        for move, label, ic in ((False, tr("Kopiuj do sekwencji"), "copy"), (True, tr("Przenieś do sekwencji"), "arrow")):
            sm = m.addMenu(icon(ic), label)
            sm.setProperty("transfer", "move" if move else "copy")
            if lazy:
                sm.aboutToShow.connect(lambda sm=sm, mv=move: self.fill_transfer_menu(sm, mv))
            else:
                self.fill_transfer_menu(sm, move)
            out.append(sm.menuAction())
        return out

    def _new_sequence_with(self, seq: Sequence, select: list[str] | None = None) -> Sequence:
        """Dopisuje gotową sekwencję do projektu, otwiera jej zakładkę i przechodzi na nią (decyzja etapu 26)."""
        self._pause()
        self.project.sequences.append(seq)
        self.project.mark_structure_dirty()
        self._add_doc(seq)
        self.set_current(seq.uid)
        self.timeline.zoom_fit()
        if select:
            self.timeline.select(select)
        self.sequences_changed.emit()
        self.dirty_changed.emit()
        self.status.emit(tr("Nowa sekwencja „{name}” – otwarta w nowej zakładce.").format(name=seq.name))
        return seq

    def new_sequence_from(self, uids=None, span: tuple[int, int] | None = None, name: str | None = None,
                          marker: str | None = None) -> Sequence | None:
        """Nowa sekwencja (rozmiar i fps źródła, zawartość od 0) w nowej zakładce:
        ``span`` – cały materiał zakresu (I/O, highlight; ``marker`` – pomijany znacznik), inaczej tylko zaznaczone
        klipy (z połączonymi) – od pierwszego zaznaczonego."""
        if not self.doc or not self.project:
            return None
        src = self.seq
        base = name or tr("{name} – fragment").format(name=src.name)
        title = self.project.unique_sequence_name(base)
        if span is not None:
            from studio_hd.video.subseq import extract_range
            a, b = sorted(int(x) for x in span)
            if b - a < frame_ticks(src.fps):
                self.status.emit(tr("Zakres jest pusty."))
                return None
            out = extract_range(src, a, b, title, skip_marker=marker)
            return self._new_sequence_with(out)
        sel = list(uids) if uids is not None else self._sel()
        data = CB.copy_clips(src, sel, self.doc.pool, self.timeline.linked) if sel else None
        if data is None:
            self.status.emit(tr("Zaznacz klipy, z których powstanie nowa sekwencja."))
            return None
        out = Sequence.create(title, src.width, src.height, src.fps)
        if src.script_styles is not None:              # style napisów scenariusza jak w źródle
            out.script_styles = copy.deepcopy(src.script_styles)
        res = CB.paste_clips(out, data, 0, self.doc.pool, CB.base_track(out))
        return self._new_sequence_with(out, res.uids)

    def new_sequence_from_io(self) -> Sequence | None:
        s = self.seq
        if s is None or s.in_point is None or s.out_point is None:
            self.status.emit(tr("Ustaw zakres I/O (I i O), z którego powstanie nowa sekwencja."))
            return None
        return self.new_sequence_from(span=(s.in_point, s.out_point))

    def new_sequence_from_highlight(self, uid: str) -> Sequence | None:
        mk = self._marker(uid)
        if mk is None:
            return None
        name = (mk.get("name") or "").strip() or None
        return self.new_sequence_from(span=edit.short_span(self.seq, mk), name=name, marker=uid)

    def add_highlight_menu(self, m: QMenu, uid: str) -> None:
        """Pozycje highlightu (menu linijki i panelu Znaczników): nowa sekwencja / kopia do innej sekwencji."""
        m.addAction(icon("film"), tr("Nowa sekwencja z highlightu"), lambda: self.new_sequence_from_highlight(uid))
        sm = m.addMenu(icon("copy"), tr("Kopiuj highlight do sekwencji"))
        self.fill_transfer_menu(sm, False, marker=uid)
        self.add_short_menu(m, uid)                  # etap 27: Otwórz / Dodaj do / Utwórz ponownie Shorta

    def ruler_menu(self, t: int | None = None) -> QMenu:
        """Prawy przycisk na pustej linijce: zakres I/O i nowa sekwencja z niego (bez ``exec`` – testy)."""
        A = self.actions_by_id
        m = QMenu(self)
        for aid in ("mark_in", "mark_out", "clear_range", None, "seq_from_io", "save_highlight", None, "marker"):
            m.addSeparator() if aid is None else m.addAction(A[aid])
        return m

    def paste_attributes(self, groups=None, run: bool = True):
        """Ctrl+Alt+V: wybrane atrybuty (efekty, kolor, animacje, położenie, prędkość, dźwięk) z klipu w schowku na
        zaznaczone klipy. ``groups`` – bez okna (testy); ``run=False`` – zwraca okno bez ``exec``."""
        if self._text_focus() or not self.doc:
            return None
        sel = self._sel()
        data = self.clipboard_clips()
        if data is None:
            self.status.emit(tr("W schowku nie ma klipu – skopiuj klip (Ctrl+C), z którego chcesz wziąć atrybuty."))
            return None
        if not sel:
            self.status.emit(tr("Zaznacz klipy, na które wkleić atrybuty."))
            return None
        if groups is None:
            dlg = PasteAttributesDialog(CB.available_attrs(data), self)
            if not run:
                return dlg
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            groups = dlg.groups()
        if not groups:
            return 0
        n, ok = self.doc.edit(tr("Wklej atrybuty"),
                              lambda: CB.paste_attributes(self.seq, data, sel, groups, self.doc.pool))
        self.inspector.refresh()
        if not ok:
            self.status.emit(tr("Nie zmieniono prędkości – dłuższy klip nachodziłby na następny."))
        else:
            self.status.emit(tr("Wklejono atrybuty na klipy: {n}").format(n=n))
        return n

    def add_marker(self, t: int | None = None, chapter: bool = False) -> None:
        if not self.doc:
            return
        t = self._t() if t is None else t
        near = next((m for m in self.seq.markers if not edit.is_range(m)
                     and abs(int(m["time"]) - t) < int(frame_ticks(self.seq.fps))), None)
        if near is not None:
            if chapter and not near.get("chapter"):          # Ctrl+M na istniejącym znaczniku: staje się rozdziałem
                uid = near["uid"]
                self.doc.edit(tr("Rozdział YouTube"), lambda: edit.update_marker(self.seq, uid, chapter=True))
                self.status.emit(tr("Znacznik oznaczony jako rozdział."))
            return
        if chapter:
            n = sum(1 for m in self.seq.markers if m.get("chapter")) + 1
            self.doc.edit(tr("Dodaj rozdział"), lambda: edit.add_marker(
                self.seq, t, tr("Rozdział {n}").format(n=n), chapter=True))
            self.status.emit(tr("Rozdział dodany ({n}) – nazwę zmienisz dwuklikiem na znaczniku.").format(n=n))
            return
        n = len(self.seq.markers) + 1
        self.doc.edit(tr("Dodaj znacznik"), lambda: edit.add_marker(self.seq, t, tr("Znacznik {n}").format(n=n)))
        self.status.emit(tr("Znacznik dodany ({n})").format(n=n))

    def rename_marker(self, uid: str) -> None:
        m = next((m for m in self.seq.markers if m["uid"] == uid), None) if self.seq else None
        if m is None:
            return
        name, ok = QInputDialog.getText(self, tr("Znacznik"), tr("Nazwa"), text=m.get("name", ""))
        if ok:
            self.doc.edit(tr("Zmień nazwę znacznika"), lambda: edit.update_marker(self.seq, uid, name=name.strip()))

    def jump_marker(self, direction: int) -> None:
        if not self.seq:
            return
        t = self._t()
        times = sorted(int(m["time"]) for m in self.seq.markers)
        cand = [x for x in times if (x > t if direction > 0 else x < t)]
        if cand:
            self.seek(cand[0] if direction > 0 else cand[-1])

    def jump_edit(self, direction: int) -> None:
        if not self.seq:
            return
        t = self._t()
        pts = edit.edit_points(self.seq)
        cand = [x for x in pts if (x > t if direction > 0 else x < t)]
        if cand:
            if self.player:
                self.player.pause()
            self.seek(cand[0] if direction > 0 else cand[-1])

    def set_range_point(self, which: int) -> None:
        if not self.seq:
            return
        a, b = self.seq.in_point, self.seq.out_point
        t = self._t()
        if which == 0:
            a = t
            if b is not None and b <= a:
                b = None
        else:
            b = t
            if a is not None and a >= b:
                a = None
        self._store_range(a, b)

    def clear_range_point(self, which: int) -> None:
        """Usuwa tylko początek (0) albo tylko koniec (1) zakresu – drugi punkt zostaje."""
        if self.seq:
            a, b = self.seq.in_point, self.seq.out_point
            if which == 0:
                a = None
            else:
                b = None
            self._store_range(a, b)

    def clear_range(self) -> None:
        if self.seq:
            self._store_range(None, None)

    def _store_range(self, a, b) -> None:
        """Zakres I/O jest zapisywany w projekcie, ale nie w historii cofania (jak w Filmorze)."""
        if (a, b) != (self.seq.in_point, self.seq.out_point):
            self.seq.in_point, self.seq.out_point = a, b
            if self.project is not None:
                self.project.mark_structure_dirty()
                self.dirty_changed.emit()
        self.timeline.set_in_out(a, b)

    def _set_snapping(self, on: bool) -> None:
        self.timeline.snapping = on

    def _set_linking(self, on: bool) -> None:
        self.timeline.linked = on

    def _update_actions(self) -> None:
        self._update_script_actions()
        has = bool(self.timeline.selection)
        for aid in ("delete", "ripple_delete", "unlink", "toggle_clip", "mute_clip", "normalize_clip", "copy", "cut",
                    "duplicate", "paste_attrs"):
            self.actions_by_id[aid].setEnabled(has)
        self.actions_by_id["link"].setEnabled(len(self.timeline.selection) >= 2)
        self.actions_by_id["nest"].setEnabled(has)
        self.actions_by_id["seq_from_sel"].setEnabled(has)
        s = self.seq
        self.actions_by_id["seq_from_io"].setEnabled(s is not None and s.in_point is not None
                                                     and s.out_point is not None)
        nested = self._selected_nested() is not None
        self.actions_by_id["unnest"].setEnabled(nested)
        self.actions_by_id["open_nested"].setEnabled(nested)
        self.actions_by_id["parent_seq"].setEnabled(bool(getattr(self, "_trail", [])))
        many = len(self.open_tabs()) > 1
        for aid in ("next_seq", "prev_seq", "close_seq"):
            self.actions_by_id[aid].setEnabled(many)

    # ================================================================ menu kontekstowe
    def _context_menu(self, gpos, clip_uid, track_uid, t) -> None:
        m = self.build_context_menu(clip_uid, track_uid, t)
        if m is not None and not m.isEmpty():
            m.exec(gpos)

    def build_context_menu(self, clip_uid, track_uid, t) -> QMenu | None:
        """Menu prawego przycisku na osi (bez ``exec`` – testy czytają pozycje)."""
        if not self.doc:
            return None
        m = QMenu(self)
        A = self.actions_by_id
        if isinstance(t, tuple) and t[0] == "trans":
            uid = t[1]
            from studio_hd.video import transitions as TR
            km = m.addMenu(icon("magic"), tr("Rodzaj przejścia"))
            _tr, c = edit.find_clip(self.seq, uid)
            cur = (TR.trans_of(c) or {}).get("kind") if c is not None else None
            for k, d in TR.KINDS.items():
                a = km.addAction(tr(d.label), lambda k=k: self.doc.edit(
                    tr("Właściwości przejścia"), lambda: edit.set_transition(self.seq, uid, kind=k)))
                a.setCheckable(True)
                a.setChecked(k == cur)
            a = m.addAction(icon("settings"), tr("Właściwości przejścia"), lambda: self.show_properties())
            f = a.font()
            f.setBold(True)
            a.setFont(f)
            m.addAction(icon("trash"), tr("Usuń przejście"), lambda: self.remove_transition(uid))
        elif isinstance(t, tuple) and t[0] == "ruler":       # pusta linijka – zakres I/O (etap 26)
            m.deleteLater()
            return self.ruler_menu(t[1])
        elif isinstance(t, tuple) and t[0] == "marker":
            uid = t[1]
            mk = edit.find_marker(self.seq, uid)
            sel = self.timeline.selected_markers()
            if uid in sel and len(sel) > 1:              # kilka zaznaczonych na linijce (Ctrl / Shift + klik)
                n = len(sel)
                m.addAction(icon("phone"), tr("Utwórz Shorta z {n} highlightów…").format(n=n),
                            lambda: self.short_from_highlights(sel))
                m.addSeparator()
                m.addAction(icon("trash"), tr("Usuń znaczniki ({n})").format(n=n), lambda: self.doc.edit(
                    tr("Usuń znacznik"), lambda: [edit.remove_marker(self.seq, u) for u in sel]))
                return m
            m.addAction(icon("phone"), tr("Utwórz Shorta…"), lambda: self.short_from_highlights([uid]))
            if mk is not None and edit.is_range(mk):
                m.addAction(icon("export"), tr("Eksportuj zakres…"), lambda: self.export_marker_range(uid))
                m.addAction(icon("in_point"), tr("Ustaw I/O z zakresu"), lambda: self.io_from_marker(uid))
                self.add_highlight_menu(m, uid)
            m.addSeparator()
            m.addAction(tr("Zmień nazwę…"), lambda: self.rename_marker(uid))
            m.addAction(icon("trash"), tr("Usuń znacznik"),
                        lambda: self.doc.edit(tr("Usuń znacznik"), lambda: edit.remove_marker(self.seq, uid)))
        elif clip_uid:
            _tr0, c0 = edit.find_clip(self.seq, clip_uid)
            # addAction(QAction) zwraca None; pogrubienie przez domyślną pozycję menu, nie przez font
            # wspólnej akcji (ta sama akcja jest w menu Klip)
            m.addAction(A["properties"])
            m.setDefaultAction(A["properties"])
            m.addSeparator()
            for aid in ("cut", "copy", "paste", "paste_attrs", "duplicate"):
                m.addAction(A[aid])
            self._add_transfer_menus(m)                       # etap 26: do innej sekwencji projektu
            m.addSeparator()
            if c0 is not None and c0.nested:
                m.addAction(A["open_nested"])
                m.addAction(A["unnest"])
                m.addSeparator()
            for aid in ("split", "delete", "ripple_delete", "trim_start", "trim_end", None, "unlink", "link",
                        "toggle_clip", None, "mute_clip", "normalize_clip"):
                m.addSeparator() if aid is None else m.addAction(A[aid])
            m.addAction(A["nest"])
            _tr, c = edit.find_clip(self.seq, clip_uid)
            if c is not None and c.stream == "element":
                m.addAction(A["stretch_next"])
            if c is not None and c.stream != "element":
                m.addSeparator()
                sm = m.addMenu(icon("speed"), tr("Prędkość"))
                cur = TM.speed(c)
                for sp in TM.SPEED_PRESETS:
                    a = sm.addAction(TM.speed_label(sp), lambda sp=sp: self.set_speed(sp))
                    a.setCheckable(True)
                    a.setChecked(not TM.is_freeze(c) and abs(cur - sp) < 1e-6)
                sm.setEnabled(not TM.is_freeze(c))
                if c.stream == "video":
                    m.addAction(A["freeze"])
                    m.addAction(A["zoom_region"])
                if not c.nested:
                    m.addAction(A["reverse"])
            if c is not None and _tr is not None and _tr.kind != "audio":
                m.addSeparator()
                m.addAction(A["add_transition"])
                fm = m.addMenu(icon("sparkles"), tr("Dodaj efekt"))
                from studio_hd.video import vfx as VFX
                for k in VFX.FX_ORDER:
                    fm.addAction(tr(VFX.FX[k].label), lambda k=k: self.apply_effect(k))
                if c.stream == "video":
                    from studio_hd.video import vfilters as VF
                    cm = m.addMenu(icon("palette"), tr("Preset kolorystyczny"))
                    for n in VF.PRESETS:
                        cm.addAction(tr(n), lambda n=n: self.apply_color(n))
                    cm.addSeparator()
                    cm.addAction(tr("Resetuj kolor"), lambda: self.apply_color(""))
                    m.addAction(A["blur_bg"])
            ref = self.doc.pool.get(c.media) if c else None
            if ref is not None and not ref.missing and c.stream == "video" and ref.info.has_video:
                m.addSeparator()
                if ref.proxy:
                    m.addAction(icon("film"), tr("Plik podglądowy: w użyciu")).setEnabled(False)
                elif self.proxies.status(ref) is not None:
                    m.addAction(icon("film"), tr("Plik podglądowy: tworzenie…")).setEnabled(False)
                else:
                    m.addAction(icon("film"), tr("Utwórz plik podglądowy"), lambda: self.make_proxy(ref))
            if c is not None and _tr is not None and _tr.kind == "audio" and c.audio_track is not None:
                m.addSeparator()                         # etap 28 / 29: Voice to text (Whisper offline)
                self._add_voice_toggle(m, _tr)
                if _tr.voice:
                    a = m.addAction(icon("text"), tr("Generuj napisy z głosu…"), lambda u=c.uid: self.voice_to_text(u))
                    set_tip(a, "Generuj napisy z głosu")
                m.setToolTipsVisible(True)
            if ref is not None and not ref.missing:
                from studio_hd.ui.asset_browser import reveal_in_explorer
                m.addSeparator()
                m.addAction(icon("folder_open"), tr("Pokaż w folderze"), lambda: reveal_in_explorer(ref.path))
        elif track_uid and t is None:
            track = self.doc.track(track_uid)
            m.addAction(tr("Zmień nazwę ścieżki…"), lambda: self._rename_track(track_uid))
            if track is not None and track.kind == "audio":
                self._add_voice_toggle(m, track)
            if track is not None and track.voice and track.clips:       # etap 29: napisy z całej ścieżki głosu
                first = min(track.clips, key=lambda x: x.start)
                a = m.addAction(icon("text"), tr("Generuj napisy z głosu…"),
                                lambda u=first.uid: self.voice_to_text(u, scope="track"))
                set_tip(a, "Generuj napisy z głosu")
            if track is not None and track.kind != "audio" and any(SC.is_script(c) for c in track.clips):
                a = m.addAction(icon("bubble"), tr("Przetłumacz ścieżkę…"),       # etap 30: czat z AI
                                lambda u=track_uid: self.translate_captions(u))
                set_tip(a, "Tłumacz z AI")
                a = m.addAction(icon("save"), tr("Zapisz ścieżkę jako .srt…"),
                                lambda u=track_uid: self.save_track_srt(u))
                set_tip(a, "Zapisz napisy (.srt)")
            m.addSeparator()
            self._add_track_actions(m, track)
            m.addSeparator()
            a = m.addAction(icon("trash"), tr("Usuń ścieżkę"),
                            lambda: self.doc.edit(tr("Usuń ścieżkę"), lambda: edit.remove_track(self.seq, track_uid)))
            a.setEnabled(edit.can_remove_track(self.seq, track))
            m.addAction(icon("trash"), tr("Usuń puste ścieżki"), self.remove_empty_tracks)
        elif not track_uid and not isinstance(t, tuple):     # puste pole poza ścieżkami (etap 14)
            m.addAction(icon("layers"), tr("Dodaj ścieżkę obrazu"), lambda: self.insert_track(None, group="visual"))
            m.addAction(icon("music"), tr("Dodaj ścieżkę dźwięku"), lambda: self.insert_track(None, group="audio"))
            m.addSeparator()
            m.addAction(icon("trash"), tr("Usuń puste ścieżki"), self.remove_empty_tracks)
        elif track_uid:
            a = m.addAction(icon("paste"), tr("Wklej tutaj"), lambda: self.paste(at=t, track_uid=track_uid))
            a.setEnabled(self.has_clipboard())
            if self.actions_by_id["seq_from_io"].isEnabled():
                m.addAction(A["seq_from_io"])
            m.addSeparator()
            m.addAction(tr("Zamknij lukę"),
                        lambda: self.doc.edit(tr("Zamknij lukę"), lambda: edit.close_gap(self.seq, track_uid, t)))
            self._add_track_actions(m, self.doc.track(track_uid))
            m.addAction(icon("flag"), tr("Dodaj znacznik tutaj"), lambda: self.add_marker(t))
            m.addAction(icon("flag"), tr("Dodaj rozdział tutaj"), lambda: self.add_marker(t, chapter=True))
            self._fill_script_menu(m.addMenu(icon("text"), tr("Wstaw napis scenariusza tutaj")), t)
            im = m.addMenu(icon("film"), tr("Wstaw sekwencję"))
            self._fill_insert_menu(im, t)
        return m

    def _add_voice_toggle(self, m: QMenu, track) -> None:
        """„Ścieżka z głosem” (zaznaczana) – ręczne oznaczenie ścieżki mikrofonu (to samo co ikona mikrofonu
        w nagłówku ścieżki): napisy z głosu, ściszanie muzyki, eksport głosu."""
        a = m.addAction(icon("mic"), tr("Ścieżka z głosem"), lambda u=track.uid: self.timeline._toggle_track(u, "voice"))
        a.setCheckable(True)
        a.setChecked(bool(track.voice))
        a.setEnabled(not track.locked)
        set_tip(a, "Ścieżka z głosem")

    def _add_track_actions(self, m: QMenu, track) -> None:
        """„Dodaj ścieżkę obrazu / dźwięku powyżej / poniżej” bieżącej ścieżki (etap 14)."""
        if track is None:
            return
        audio = track.kind == "audio"
        labels = {("above", True): tr("Dodaj ścieżkę dźwięku powyżej"), ("below", True): tr("Dodaj ścieżkę dźwięku poniżej"),
                  ("above", False): tr("Dodaj ścieżkę obrazu powyżej"), ("below", False): tr("Dodaj ścieżkę obrazu poniżej")}
        for where in ("above", "below"):
            m.addAction(icon("music" if audio else "layers"), labels[(where, audio)],
                        lambda w=where, u=track.uid: self.insert_track(u, w))

    # ================================================================ proxy i ocena sprzętu (etap 10)
    def make_proxy(self, ref: MediaRef) -> None:
        """Plik podglądowy na żądanie (menu klipu) – niezależnie od trybu w Ustawieniach."""
        self.proxies.request(ref, force=True)
        self.status.emit(tr("Tworzenie pliku podglądowego: {name}…").format(name=ref.display_name))
        self.timeline.update()

    def _proxies_changed(self) -> None:
        self.timeline.update()
        if self.player is not None:
            self.player.refresh()

    def _proxy_done(self, sig: str, ok: bool, msg: str) -> None:
        ref = next((r for r in self.project.media if r.signature == sig), None) if self.project else None
        name = ref.display_name if ref is not None else ""
        if ok:
            self.status.emit(tr("Plik podglądowy gotowy: {name} – podgląd jest lżejszy, eksport użyje oryginału.")
                             .format(name=name))
        elif msg and msg != "cancelled":
            self.status.emit(tr("Nie udało się utworzyć pliku podglądowego ({name}): {msg}").format(name=name, msg=msg))
        self.timeline.update()

    def apply_video_settings(self) -> None:
        """Po zmianie Ustawień: tryb plików podglądowych (Nigdy odpina, Automatycznie/Zawsze – kolejka), limit cache,
        schemat skrótów i domyślna długość przejścia (etap 17), wygląd fali na osi (etap 19), prędkość podglądu
        (etap 18)."""
        self.timeline.set_wave_style(wave_style(self.settings), wave_scale(self.settings))
        self.set_play_rate(play_rate(self.settings))
        self.apply_scheme(KM.find(self.settings).sid)
        try:
            dur = float(self.settings.value("video/trans_dur", self.trans_dur_s) or self.trans_dur_s)
        except (TypeError, ValueError):
            dur = self.trans_dur_s
        if abs(dur - self.trans_dur_s) > 1e-9:
            self.trans_dur_s = dur
            spin = self.transitions.duration
            spin.blockSignals(True)
            spin.setValue(dur)
            spin.blockSignals(False)
        self.proxies.evaluate()
        proxy.cleanup(proxy.limit_bytes(proxy_limit_gb(self.settings)), self.proxies.in_use())
        self.social.refresh()                    # miniatury animacji z nowym profilem (Ustawienia → Social media)
        from studio_hd.ui.video import stt_jobs as STJ
        STJ.configure(self.settings)             # etap 29: folder modeli, model, urządzenie
        self.voice_panel.load()                  # etap 28: mikrofon i opcje nagrywania

    def clear_proxy_cache(self) -> tuple[int, int]:
        """„Wyczyść cache”: odpina proxy, zamyka czytniki podglądu (Windows blokuje otwarte pliki), usuwa pliki."""
        self.proxies.stop()
        self.proxies.cancel = threading.Event()
        self.proxies.detach_all()
        if self.player is not None:
            self.player.reset_readers()
        res = proxy.clear()
        self.timeline.update()
        return res

    def maybe_hwcheck(self, force: bool = False) -> bool:
        """Ocena sprzętu w tle – raz (wynik w ustawieniach) albo na żądanie („Oceń ponownie”)."""
        if not force and (hw_result(self.settings) is not None or os.environ.get("STUDIOHD_NO_HWCHECK") == "1"):
            return False
        if force:
            vexport.reset_encoder_state()                # np. nowe sterowniki: zawodne kodery próbujemy znowu
        return self.hwjob.start()

    def _apply_hw_defaults(self, res: dict | None) -> None:
        """Domyślna jakość podglądu z oceny sprzętu (słaby komputer – ¼)."""
        if not res:
            return
        i = self.transport.quality.findData(float(res.get("preview_scale", 0.5) or 0.5))
        if i >= 0 and self.transport.quality.currentIndex() != i:
            self.transport.quality.setCurrentIndex(i)

    def _note_diagnostics(self) -> None:
        """Raport błędu (etap 11): wersje PyAV/FFmpeg, karty graficzne, wynik oceny sprzętu, tryb proxy."""
        try:
            import av
            res = hw_result(self.settings) or {}
            diag.note("video", pyav=av.__version__, ffmpeg=av.ffmpeg_version_info, gpus=", ".join(HW.gpu_names()),
                      hwcheck=res.get("rating", "-"), proxy=str(self.settings.value("video/proxy_mode", "auto")),
                      keymap=self.scheme)
        except Exception:  # noqa: BLE001 - diagnostyka nie może psuć programu
            pass

    def _hw_done(self, res) -> None:
        if not res:
            return
        diag.note("video", hwcheck=res.get("rating", "-"))
        self._apply_hw_defaults(res)
        self.proxies.evaluate()                          # słaby komputer: proxy także dla zwykłych nagrań 1080p
        warned = str(self.settings.value("video/hw_warned", "0")) in ("1", "true", "True")
        if HW.is_slow(res) and not warned:
            self.settings.setValue("video/hw_warned", "1")
            box = QMessageBox(QMessageBox.Icon.Information, tr("Ocena sprzętu"),
                              tr("Ten komputer może nie nadążać z podglądem nagrań 1080p60 – włączyłem lżejszy "
                                 "podgląd (¼) i pliki podglądowe. Eksport będzie pełnej jakości.") + "\n\n" +
                              tr("Wynik oceny i ustawienia plików podglądowych są w Ustawieniach."),
                              QMessageBox.StandardButton.Ok, self)
            box.setModal(False)
            box.show()
            self.hw_box = box
        else:
            self.status.emit(tr("Ocena sprzętu: {text}").format(text=HW.summary(res)))

    # ================================================================ szablony pionowe i kamerka
    def _media_frame(self, ref, t_s: float = 0.0, width: int = 960):
        from PySide6.QtGui import QImage
        from studio_hd.video.decoder import VideoReader
        r = VideoReader(ref.path, ref.info)
        try:
            dw, dh = ref.info.display_size
            h = max(2, int(round(width * dh / dw / 2)) * 2)
            arr = r.frame(min(t_s, max(0.0, ref.info.duration - 0.1)), width, h)
            return QImage(arr.data, arr.shape[1], arr.shape[0], arr.strides[0], QImage.Format.Format_ARGB32).copy()
        finally:
            r.close()

    def edit_facecam(self, media_uid: str | None = None) -> bool:
        """Zaznaczenie kamerki w nagraniu (zapamiętane w medium projektu)."""
        if not self.project:
            return False
        ref = self.project.media.get(media_uid) if media_uid else self._main_media()
        if ref is None or ref.missing or not ref.info.has_video:
            self.status.emit(tr("Najpierw dodaj nagranie z kamerką na oś czasu."))
            return False
        from studio_hd.ui.video.layout_dialog import FacecamDialog
        c = next((c for _t, c in edit.all_clips(self.seq) if c.media == ref.uid and c.stream == "video"), None)
        t_s = ticks_to_s(TM.src_time(c, self._t())) if c else 0.0
        dlg = FacecamDialog(self._media_frame(ref, t_s), ref.facecam, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        ref.facecam = dlg.value()
        self.project.mark_structure_dirty()
        self.dirty_changed.emit()
        return True

    def _main_media(self):
        if not self.seq:
            return None
        for t in self.seq.tracks_of("video"):
            for c in t.sorted_clips():
                ref = self.project.media.get(c.media)
                if ref is not None:
                    return ref
        return None

    def make_vertical(self, template: str | None = None) -> None:
        """Nowa sekwencja 9:16 z bieżącej według szablonu (kamerka u góry / napisy); ``template`` – z kafelka
        zakładki Układy (wybrany w oknie)."""
        if not self.doc or not self.project:
            return
        self._pause()
        src = self.seq
        if not any(c for t in src.tracks_of("video") for c in t.clips):
            self.status.emit(tr("Sekwencja nie ma klipów wideo – najpierw dodaj nagranie."))
            return
        if src.height > src.width:
            QMessageBox.information(self, tr("Szablon pionowy (Shorts)"),
                                    tr("Ta sekwencja jest już pionowa. Szablon tworzy wersję 9:16 z sekwencji 16:9."))
            return
        from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
        from studio_hd.ui.video.layout_dialog import VerticalDialog
        from studio_hd.video import shorts_defaults as SDF
        from studio_hd.video.layouts import vertical_sequence
        main = self._main_media()
        dlg = VerticalDialog(src.name, list(BUILTIN_TEXT_STYLES), self, bool(main and main.facecam),
                             defaults=SDF.load(self.settings), project=self.project.name)
        dlg.settings_requested.connect(lambda: self._shorts_settings(dlg))
        if template:
            dlg.template.setCurrentIndex(max(0, dlg.template.findData(template)))
        dlg.facecam_requested.connect(lambda: dlg.set_facecam_state(self.edit_facecam() or bool(
            main and main.facecam)))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        from studio_hd.video.subseq import vertical_origin
        kw = dict(facecam_share=dlg.share.value() / 100, bottom_text=dlg.bottom.text().strip(),
                  blur_bg=dlg.blur_bg.isChecked())
        seq = vertical_sequence(src, self.project.media, dlg.template.currentData(), dlg.name.text().strip(),
                                top_text=dlg.top.text().strip(),
                                title_style=BUILTIN_TEXT_STYLES.get(dlg.style.currentText()), **kw)
        seq.origin = vertical_origin(src, dlg.template.currentData(), dlg.top.text().strip(),
                                     title_style=dlg.style.currentText(), **kw)   # etap 27: przepis Shorta
        self.project.sequences.append(seq)
        self.project.mark_structure_dirty()
        self._add_doc(seq)
        self.set_current(seq.uid)
        self.sequences_changed.emit()
        self.status.emit(tr("Utworzono sekwencję pionową: {name}").format(name=seq.name))

    def _shorts_settings(self, dlg) -> None:
        """Odnośnik w oknie „Szablon pionowy”: Ustawienia → Tryb Wideo → Shortsy; zmienione wartości trafiają do okna."""
        from studio_hd.video import shorts_defaults as SDF
        self.open_settings("video", "shorts")
        new = SDF.load(self.settings)
        if new != dlg.defaults:
            dlg.set_defaults(new)

    # ================================================================ highlighty i Shortsy seryjnie (etap 8)
    def _sequence_name(self, uid: str) -> str | None:
        s = next((x for x in self.project.sequences if x.uid == uid), None) if self.project else None
        return s.name if s is not None else None

    def toggle_highlight(self) -> None:
        """H – początek highlightu, drugie H – koniec (w trakcie odtwarzania, bez pauzy)."""
        if not self.doc:
            return
        t = self._t()
        if self._hl_start is None:
            self._hl_start = t
            self.timeline.set_hl_pending(t)
            self.status.emit(tr("Początek highlightu – naciśnij H jeszcze raz na końcu."))
            return
        a, self._hl_start = self._hl_start, None
        self.timeline.set_hl_pending(None)
        self.add_highlight(a, t)

    def add_highlight(self, a: int, b: int, name: str = "") -> dict | None:
        if not self.doc:
            return None
        n = sum(1 for m in self.seq.markers if edit.is_range(m)) + 1
        name = name or tr("Highlight {n}").format(n=n)
        m = self.doc.edit(tr("Dodaj highlight"), lambda: edit.add_range(self.seq, a, b, name))
        if m is None:
            self.status.emit(tr("Highlight musi trwać co najmniej jedną klatkę."))
        else:
            s0, s1 = edit.marker_span(m)
            self.status.emit(tr("Highlight dodany: {name} ({s} s)").format(
                name=m["name"], s=f"{ticks_to_s(s1 - s0):.1f}".replace(".", ",")))
        return m

    def save_io_highlight(self) -> dict | None:
        """Ctrl+H – zakres I/O (precyzyjnie ustawione I i O) jako highlight."""
        if not self.seq:
            return None
        if self.seq.in_point is None and self.seq.out_point is None:
            self.status.emit(tr("Najpierw ustaw zakres klawiszami I i O."))
            return None
        a = self.seq.in_point or 0
        b = self.seq.out_point if self.seq.out_point is not None else self.seq.duration
        return self.add_highlight(a, b)

    def _marker(self, uid: str) -> dict | None:
        return edit.find_marker(self.seq, uid) if self.seq else None

    def activate_marker(self, uid: str) -> None:
        """Dwuklik na liście: skok głowicy na początek, zakres highlightu jako I/O."""
        m = self._marker(uid)
        if m is None:
            return
        if edit.is_range(m):
            self._store_range(*edit.marker_span(m))
        self.seek(int(m["time"]))

    def io_from_marker(self, uid: str) -> None:
        m = self._marker(uid)
        if m is not None and edit.is_range(m):
            self._store_range(*edit.marker_span(m))

    def export_marker_range(self, uid: str) -> None:
        m = self._marker(uid)
        if m is None or not edit.is_range(m):
            return
        self._store_range(*edit.marker_span(m))
        self.export_video()

    def _highlight_targets(self, uids) -> list[str]:
        """Highlighty do Shorta: podane / zaznaczone (lista albo linijka osi), bez zaznaczenia – zakres pod głowicą."""
        if uids is None:
            uids = self.timeline.selected_markers() or self.markers.selected_uids()
        uids = [u for u in uids if self._marker(u)]
        if not uids and self.seq:
            t = self._t()
            uids = [m["uid"] for m in self.seq.markers if edit.is_range(m) and
                    edit.marker_span(m)[0] <= t < edit.marker_span(m)[1]][:1]
        return uids

    def short_from_highlights(self, uids: list[str] | None = None) -> list:
        """„Utwórz Shorta z highlightu”: okno szablonu z zakresem do korekty, jeden albo wszystkie zaznaczone."""
        if not self.doc or not self.project:
            return []
        self._pause()
        src = self.seq
        uids = self._highlight_targets(uids)
        if not uids:
            QMessageBox.information(self, tr("Utwórz Shorta z highlightu"), tr(
                "Zaznacz highlight na liście Znaczniki albo ustaw głowicę w jego zakresie. Highlight zaznaczysz "
                "w trakcie oglądania: H na początku i H na końcu ciekawego momentu."))
            return []
        if src.height > src.width:
            QMessageBox.information(self, tr("Szablon pionowy (Shorts)"),
                                    tr("Ta sekwencja jest już pionowa. Szablon tworzy wersję 9:16 z sekwencji 16:9."))
            return []
        from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
        from studio_hd.ui.video.layout_dialog import VerticalDialog
        from studio_hd.video import shorts_defaults as SDF
        order = [m["uid"] for m in sorted((m for m in src.markers if edit.is_range(m)), key=lambda m: m["time"])]
        ranges = []
        for u in uids:
            m = self._marker(u)
            a, b = edit.short_span(src, m)
            ranges.append({"uid": u, "name": m.get("name") or tr("Short"), "start": ticks_to_s(a),
                           "end": ticks_to_s(b), "nr": order.index(u) + 1 if u in order else 1})
        main = self._main_media()
        dlg = VerticalDialog(src.name, list(BUILTIN_TEXT_STYLES), self, bool(main and main.facecam), ranges=ranges,
                             duration_s=ticks_to_s(src.duration), warn_s=edit.SHORT_WARN_S,
                             defaults=SDF.load(self.settings), project=self.project.name)
        dlg.settings_requested.connect(lambda: self._shorts_settings(dlg))
        dlg.facecam_requested.connect(lambda: dlg.set_facecam_state(self.edit_facecam() or bool(
            main and main.facecam)))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return []
        kw = dict(facecam_share=dlg.share.value() / 100, bottom_text=dlg.bottom.text().strip(),
                  title_style=dlg.style.currentText() if dlg.style.currentText() in BUILTIN_TEXT_STYLES else None,
                  blur_bg=dlg.blur_bg.isChecked(),
                  top_text=None if dlg.top_from_name.isChecked() else dlg.top.text().strip())
        if dlg.joined:
            if kw["top_text"] is None and dlg.name.text().strip() == dlg.default_name() != dlg.highlight_name():
                kw["top_text"] = dlg.highlight_name()        # wzór nazwy nie trafia do napisu u góry
            return self.create_joined_short(uids, dlg.template.currentData(), name=dlg.joined_name(), **kw)
        if dlg.all_selected:
            return self.create_shorts(uids, dlg.template.currentData(), names=[dlg.auto_name(r) for r in ranges], **kw)
        a, b = dlg.span()
        return self.create_shorts([uids[0]], dlg.template.currentData(), spans=[(s_to_ticks(a), s_to_ticks(b))],
                                  names=[dlg.name.text().strip()], **kw)

    def create_shorts(self, uids: list[str], template: str, spans: list | None = None, names: list | None = None,
                      **kw) -> list:
        """Shortsy 9:16 z highlightów bieżącej sekwencji (kopie klipów); highlight zapamiętuje swojego Shorta."""
        from studio_hd.video.subseq import short_from_marker
        src = self.seq
        created = []
        for i, u in enumerate(uids):
            m = self._marker(u)
            if m is None:
                continue
            span = spans[i] if spans else None
            name = names[i] if names else ""
            sh = short_from_marker(src, self.project.media, m, template, span, name=name, **kw)
            if sh.duration <= 0:
                continue
            created.append((u, sh))
        if not created:
            self.status.emit(tr("Zakres highlightu jest pusty – nie ma z czego zrobić Shorta."))
            return []
        for _u, sh in created:
            self.project.sequences.append(sh)
            self._add_doc(sh)
        self.doc.edit(tr("Utwórz Shorta z highlightu"),
                      lambda: [edit.update_marker(src, u, short=sh.uid) for u, sh in created])
        self.project.mark_structure_dirty()
        for _u, sh in created:                       # każdy Short w swojej zakładce, aktywny pierwszy (etap 25)
            self._open_tab(sh.uid)
        self.set_current(created[0][1].uid)
        if len(created) == 1:
            self.status.emit(tr("Utworzono Shorta: {name}").format(name=created[0][1].name))
        else:
            self.status.emit(tr("Utworzono Shortsy: {n}. Wyeksportujesz je naraz: Wideo → Eksportuj sekwencje…").format(
                n=len(created)))
        self.sequences_changed.emit()
        self.dirty_changed.emit()
        return [sh for _u, sh in created]

    def create_joined_short(self, uids: list[str], template: str, name: str = "", **kw) -> list:
        """Jeden Short 9:16 z kilku highlightów sklejonych w kolejności na osi; każdy highlight pamięta tego Shorta."""
        from studio_hd.video.subseq import short_from_markers
        src = self.seq
        marks = [m for m in (self._marker(u) for u in uids) if m is not None]
        if not marks:
            return []
        sh = short_from_markers(src, self.project.media, marks, template, name=name, **kw)
        if sh.duration <= 0:
            self.status.emit(tr("Zakres highlightu jest pusty – nie ma z czego zrobić Shorta."))
            return []
        self.project.sequences.append(sh)
        self._add_doc(sh)
        self.doc.edit(tr("Połącz highlighty w jednego Shorta"),
                      lambda: [edit.update_marker(src, m["uid"], short=sh.uid) for m in marks])
        self.project.mark_structure_dirty()
        self.set_current(sh.uid)
        self.status.emit(tr("Utworzono Shorta z {n} highlightów: {name}").format(n=len(marks), name=sh.name))
        self.sequences_changed.emit()
        self.dirty_changed.emit()
        return [sh]

    # ================================================================ Shortsy w projekcie (etap 27)
    def _short_done(self, uid: str) -> bool | None:
        s = self._find_seq(uid) if self.project else None
        return bool(s.done) if s is not None else None

    def short_source(self, short: Sequence | None) -> Sequence | None:
        """Film, z którego powstał Short (``origin["seq"]``); ``None`` – brak albo usunięty."""
        o = short.origin if short is not None and isinstance(short.origin, dict) else {}
        return self._find_seq(o["seq"]) if isinstance(o.get("seq"), str) else None

    def open_short(self, uid: str) -> bool:
        """Dwuklik w kolumnie „Short” panelu Znaczników / „Otwórz Shorta” – zakładka Shorta."""
        if self._find_seq(uid) is None or uid not in self.docs:
            self.status.emit(tr("Tego Shorta nie ma już w projekcie."))
            return False
        self._pause()
        self.set_current(uid)
        return True

    def show_short_source(self, uid: str | None = None) -> bool:
        """„Pokaż highlight w źródle”: zakładka filmu źródłowego, highlight zaznaczony na liście i linijce, głowica
        na jego początku (Short z całego filmu – sam film)."""
        from studio_hd.video.subseq import origin_markers
        short = self._find_seq(uid) if uid else self.seq
        src = self.short_source(short)
        if src is None:
            self.status.emit(tr("Filmu źródłowego tego Shorta nie ma już w projekcie."))
            return False
        self._pause()
        self.set_current(src.uid)
        mk = next((m for m in (edit.find_marker(src, u) for u in origin_markers(short)) if m is not None), None)
        if mk is not None:
            self.show_library("markers")
            self.markers.select([mk["uid"]])
            self.timeline.set_marker_selection([mk["uid"]])
            self.seek(int(mk["time"]))
        return True

    def short_targets(self, marker_uid: str) -> list[Sequence]:
        """Shortsy bieżącej sekwencji z przepisem, do których można dokleić highlight (jeszcze go nie mają)."""
        from studio_hd.video.subseq import origin_markers, recipe_of
        src = self.seq
        if src is None or not self.project:
            return []
        return [s for s in self.project.sequences if s is not src and recipe_of(s) is not None
                and (s.origin or {}).get("seq") == src.uid and marker_uid not in origin_markers(s)]

    def append_to_short(self, marker_uid: str, short_uid: str) -> int:
        """„Dodaj do Shorta ▸”: highlight bieżącej sekwencji przerobiony szablonem Shorta i doklejony na jego końcu.
        Dwa kroki cofania – w Shorcie i w źródle (powiązanie highlightu); zostajemy w bieżącej zakładce."""
        from studio_hd.video import subseq as SS
        src, mk, short = self.seq, self._marker(marker_uid), self._find_seq(short_uid)
        if src is None or mk is None or short is None or short.uid not in self.docs:
            return 0
        if SS.recipe_of(short) is None:
            self.status.emit(tr("Short „{name}” powstał w starszej wersji programu i nie pamięta szablonu.").format(
                name=short.name))
            return 0
        self._pause()
        n = self.docs[short.uid].edit(tr("Dodaj highlight do Shorta"),
                                      lambda: SS.append_highlight(short, src, self.project.media, mk))
        if not n:
            self.status.emit(tr("Zakres highlightu jest pusty – nie ma czego dokleić."))
            return 0
        self.doc.edit(tr("Dodaj highlight do Shorta"), lambda: edit.update_marker(src, marker_uid, short=short.uid))
        self.player.refresh()
        self.seq_tabs.refresh_labels()
        self.status.emit(tr("Highlight „{hl}” doklejony na końcu Shorta „{name}” ({t}).").format(
            hl=mk.get("name") or "", name=short.name, t=format_duration(ticks_to_s(short.duration))))
        return n

    def rebuild_short(self, uid: str | None = None, ask: bool = True) -> bool:
        """„Utwórz ponownie z highlightów…”: zawartość Shorta od nowa z przepisu i aktualnych zakresów highlightów
        w filmie (ręczne zmiany w Shorcie giną) – jeden krok cofania w Shorcie."""
        from studio_hd.video import subseq as SS
        short = self._find_seq(uid) if uid else self.seq
        if short is None or short.uid not in self.docs:
            return False
        title = tr("Utwórz ponownie z highlightów")
        if SS.recipe_of(short) is None:
            self.status.emit(tr("Short „{name}” powstał w starszej wersji programu i nie pamięta szablonu.").format(
                name=short.name))
            return False
        src = self.short_source(short)
        if src is None:
            self.status.emit(tr("Filmu źródłowego tego Shorta nie ma już w projekcie."))
            return False
        if ask and QMessageBox.warning(
                self, title, tr("Short „{name}” zostanie utworzony od nowa z highlightów filmu „{src}” (ich aktualnych "
                                "zakresów) i tego samego szablonu. Ręczne zmiany w Shorcie – przycięcia, napisy, "
                                "efekty – znikną. Cofniesz to Ctrl+Z w zakładce Shorta.\n\nKontynuować?").format(
                    name=short.name, src=src.name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return False
        self._pause()
        try:
            used, missing = self.docs[short.uid].edit(title, lambda: SS.rebuild_short(short, src, self.project.media))
        except ValueError:
            self.status.emit(tr("Żadnego z highlightów Shorta „{name}” nie ma już w filmie „{src}”.").format(
                name=short.name, src=src.name))
            return False
        if short is self.seq:
            self.player.refresh()
        self.seq_tabs.refresh_labels()
        msg = tr("Short „{name}” utworzony ponownie ({t}).").format(
            name=short.name, t=format_duration(ticks_to_s(short.duration)))
        if missing:
            msg += " " + tr("Pominięte highlighty, których już nie ma: {n}.").format(n=missing)
        self.status.emit(msg)
        return True

    def set_sequence_done(self, uid: str | None = None, on: bool | None = None) -> bool:
        """„Oznacz jako opublikowany” (zakładka): ✓ sekwencji (krok cofania) i „gotowe” jej highlightów w filmie."""
        seq = self._find_seq(uid) if uid else self.seq
        if seq is None or seq.uid not in self.docs:
            return False
        on = (not seq.done) if on is None else bool(on)
        if seq.done != on:
            def fn():
                seq.done = on
            self.docs[seq.uid].edit(tr("Oznacz jako opublikowany") if on else tr("Oznacz jako nieopublikowany"), fn)
        for s in self.project.sequences:
            refs = [m["uid"] for m in s.markers if m.get("short") == seq.uid and bool(m.get("done")) != on]
            if refs and s.uid in self.docs and s is not seq:
                self.docs[s.uid].edit(tr("Gotowe (opublikowane)"),
                                      lambda s=s, refs=refs: [edit.update_marker(s, u, done=on) for u in refs])
        self.seq_tabs.refresh_labels()
        self.markers.refresh()
        return True

    def set_markers_done(self, uids, on: bool) -> None:
        """„Gotowe (opublikowane)” z panelu Znaczników: znaczniki bieżącej sekwencji i ✓ ich Shortsów (spójnie)."""
        if not self.doc:
            return
        src = self.seq
        uids = [u for u in uids if edit.find_marker(src, u) is not None]
        self.doc.edit(tr("Gotowe (opublikowane)"), lambda: [edit.update_marker(src, u, done=on) for u in uids])
        shorts = {edit.find_marker(src, u).get("short") for u in uids} - {None, ""}
        for su in shorts:
            sh = self._find_seq(su)
            if sh is not None and su in self.docs and sh.done != on:
                def fn(sh=sh):
                    sh.done = on
                self.docs[su].edit(tr("Oznacz jako opublikowany") if on else tr("Oznacz jako nieopublikowany"), fn)
        self.seq_tabs.refresh_labels()
        self.markers.refresh()

    def add_short_menu(self, m: QMenu, uid: str) -> None:
        """Pozycje Shorta w menu highlightu: Otwórz Shorta, Dodaj do Shorta ▸, Utwórz ponownie Shorta…"""
        from studio_hd.video.subseq import recipe_of
        mk = self._marker(uid)
        if mk is None:
            return
        sh = self._find_seq(mk["short"]) if mk.get("short") else None
        if sh is not None:
            m.addAction(icon("phone"), tr("Otwórz Shorta „{name}”").format(name=sh.name),
                        lambda: self.open_short(sh.uid))
        sm = m.addMenu(icon("plus"), tr("Dodaj do Shorta"))
        targets = self.short_targets(uid)
        for s in targets:
            a = sm.addAction(icon("phone"), s.name, lambda su=s.uid: self.append_to_short(uid, su))
            a.setProperty("seq_uid", s.uid)
        sm.setEnabled(bool(targets))
        if not targets:
            sm.setToolTip(tr("Brak Shortsów z tego filmu, które pamiętają szablon (albo już mają ten highlight)."))
        if sh is not None:
            a = m.addAction(icon("refresh"), tr("Utwórz ponownie Shorta…"), lambda: self.rebuild_short(sh.uid))
            a.setEnabled(recipe_of(sh) is not None)
        m.setToolTipsVisible(True)

    def _add_short_tab_actions(self, m: QMenu, uid: str) -> None:
        """Menu zakładki: ✓ opublikowany, „Pokaż highlight w źródle”, „Utwórz ponownie z highlightów…”."""
        from studio_hd.video.subseq import recipe_of
        seq = self._find_seq(uid)
        if seq is None:
            return
        m.addSeparator()
        a = m.addAction(icon("check"), tr("Oznacz jako opublikowany"), lambda: self.set_sequence_done(uid))
        a.setCheckable(True)
        a.setChecked(bool(seq.done))
        o = seq.origin if isinstance(seq.origin, dict) else {}
        if not o.get("seq"):
            return
        src = self.short_source(seq)
        whole = bool(o.get("whole"))
        a = m.addAction(icon("flag"), tr("Pokaż film źródłowy") if whole else tr("Pokaż highlight w źródle"),
                        lambda: self.show_short_source(uid))
        a.setEnabled(src is not None)
        a = m.addAction(icon("refresh"), tr("Utwórz ponownie ze źródła…") if whole
                        else tr("Utwórz ponownie z highlightów…"), lambda: self.rebuild_short(uid))
        ok = src is not None and recipe_of(seq) is not None
        a.setEnabled(ok)
        if recipe_of(seq) is None:
            a.setToolTip(tr("Short powstał w starszej wersji programu i nie pamięta szablonu."))
        elif src is None:
            a.setToolTip(tr("Filmu źródłowego tego Shorta nie ma już w projekcie."))
        m.setToolTipsVisible(True)

    # ---- pamięć eksportu
    def _bump_rev(self, uid: str) -> None:
        self._rev[uid] = self._rev.get(uid, 0) + 1

    def changed_since_export(self, seq: Sequence) -> bool:
        """Czy sekwencja zmieniła się od ostatniego eksportu (skrót liczony raz na zmianę w historii cofania)."""
        p = self.project
        e = p.export_info(seq) if p else None
        if e is None:
            return False
        key = tuple(self._rev.get(u, 0) for u in [seq.uid] + sorted(seq.nested_uids()))
        cached = self._sig_cache.get(seq.uid)
        doc = self.docs.get(seq.uid)
        if cached is not None and cached[0] == key:
            sig = cached[1]
        elif doc is not None and doc.dragging and cached is not None:
            sig = cached[1]                          # w trakcie przeciągania – stan sprzed chwytu
        else:
            sig = p.sequence_sig(seq)
            if doc is None or not doc.dragging:
                self._sig_cache[seq.uid] = (key, sig)
        return sig != e.get("sig")

    def export_state(self, seq: Sequence) -> dict | None:
        """Ostatni eksport sekwencji dla zakładek: ``{"path", "time", "sig", "changed"}`` albo ``None``."""
        e = self.project.export_info(seq) if self.project else None
        return {**e, "changed": self.changed_since_export(seq)} if e else None

    def batch_export(self, checked: set[str] | None = None, run: bool = True, scope: str = "all"):
        """„Eksportuj sekwencje…” (etap 27) – wiele sekwencji projektu naraz; ``scope`` – filtr na starcie
        („Eksportuj Shortsy…” = ``"shorts"``). W „Wszystkie” na starcie zaznaczone są Shortsy (gdy są)."""
        if not self.project:
            return None
        self._pause()
        from studio_hd.ui.video.batch_export_dialog import BatchExportDialog, scope_sequences
        nested = self.project.nested_sequence_uids()
        if not scope_sequences(self.project.sequences, scope, self.open_tabs(), nested):
            if scope == "shorts":
                QMessageBox.information(self, tr("Eksportuj Shortsy"), tr(
                    "W projekcie nie ma sekwencji pionowych. Zaznacz highlighty (H … H), a potem użyj „Utwórz "
                    "Shorta z highlightu” albo „Szablon pionowy (Shorts)”."))
            else:
                self.status.emit(tr("Sekwencje projektu są puste – nie ma czego eksportować."))
            return None
        if checked is None and scope == "all":
            checked = {s.uid for s in scope_sequences(self.project.sequences, "shorts", (), nested)} or None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            dlg = BatchExportDialog(self.project, self.settings, self, checked, scope, self.open_tabs(), nested,
                                    changed_of=self.changed_since_export)
        finally:
            QApplication.restoreOverrideCursor()
        dlg.exported.connect(lambda _u: (self.seq_tabs.refresh_labels(), self.dirty_changed.emit()))
        if not run:
            return dlg
        dlg.exec()
        if dlg.result is not None:
            self.status.emit(tr("Wyeksportowano sekwencje: {ok} z {n}.").format(
                ok=len(dlg.result.of("ok")), n=len(dlg.result.items)))
        return dlg

    def export_all_sequences(self, run: bool = True):
        """▾ „Eksportuj wszystkie sekwencje…” – kolejka wszystkich niepustych sekwencji projektu (bez zagnieżdżonych,
        które i tak są w filmie nadrzędnym); w oknie wszystkie zaznaczone, jeden klik „Eksportuj” i lecą po kolei."""
        if not self.project:
            return None
        from studio_hd.ui.video.batch_export_dialog import scope_sequences
        nested = self.project.nested_sequence_uids()
        uids = {s.uid for s in scope_sequences(self.project.sequences, "all", (), nested) if s.uid not in nested}
        if not uids:                                  # same zagnieżdżone – zaznacz wszystko, co jest
            uids = {s.uid for s in scope_sequences(self.project.sequences, "all", (), nested)}
        return self.batch_export(checked=uids, run=run, scope="all")

    def export_picked_sequences(self, run: bool = True):
        """▾ „Eksportuj zaznaczone sekwencje…” – jak eksport w Grafice: lista z polami wyboru (na starcie bieżąca
        sekwencja), zaznaczasz, które mają trafić do kolejki."""
        if not self.project:
            return None
        cur = {self.seq.uid} if self.seq is not None and self.seq.duration > 0 else set()
        return self.batch_export(checked=cur, run=run, scope="all")

    def sync_audio(self) -> None:
        """Zaznaczone dwa nagrania (np. gra i osobna kamerka): drugie przesuwa się tak, by dźwięk się pokrył."""
        if not self.doc:
            return
        from studio_hd.video.sync import SEARCH_S, sync_clips
        sel = [c for _t, c in edit.all_clips(self.seq) if c.uid in self.timeline.selection and c.media]
        by_media: dict[str, object] = {}
        order = {t.uid: i for i, t in enumerate(self.seq.tracks)}
        for t, c in edit.all_clips(self.seq):
            if c in sel and c.media not in by_media:
                by_media[c.media] = (order[t.uid], c)
        if len(by_media) != 2:
            QMessageBox.information(self, tr("Synchronizuj po dźwięku"), tr(
                "Zaznacz klipy z dwóch nagrań (np. gry i osobnej kamerki). Klip na niższej ścieżce zostaje w miejscu, "
                "drugi przesunie się tak, by dźwięk się pokrył."))
            return
        (_o1, ref_clip), (_o2, moving) = sorted(by_media.values(), key=lambda v: v[0])
        if TM.is_retimed(ref_clip) or TM.is_retimed(moving):
            QMessageBox.information(self, tr("Synchronizuj po dźwięku"), tr(
                "Synchronizacja działa tylko dla klipów z normalną prędkością (1×, bez odwrócenia). Przywróć "
                "prędkość 1×, zsynchronizuj, a potem zmień prędkość."))
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = sync_clips(self.seq, self.doc.pool, ref_clip, moving)
        finally:
            QApplication.restoreOverrideCursor()
        if not res.ok:
            QMessageBox.warning(self, tr("Synchronizuj po dźwięku"), tr(
                "Nie udało się pewnie dopasować dźwięku – nagrania nie mają wyraźnego wspólnego fragmentu w zasięgu "
                "{s} s. Ustaw klip ręcznie (Alt+strzałki przesuwają o klatkę) i spróbuj ponownie.").format(
                s=int(SEARCH_S)))
            return
        uid = moving.uid
        ok = self.doc.edit(tr("Synchronizuj po dźwięku"), lambda: edit.move(self.seq, [uid], res.shift))
        if ok:
            self.status.emit(tr("Zsynchronizowano: przesunięcie {s} s (pewność {c:.0f}).").format(
                s=f"{ticks_to_s(res.shift):+.3f}".replace(".", ","), c=res.confidence))
        else:
            self.status.emit(tr("Po synchronizacji klip nachodziłby na inny – przesuń sąsiednie klipy i spróbuj ponownie."))

    def nudge(self, frames: int) -> None:
        sel = self._sel()
        if not self.doc or not sel:
            return
        dt = int(round(frames * frame_ticks(self.seq.fps)))
        if not self.doc.edit_merge(tr("Przesuń o klatkę"), "nudge:" + ",".join(sel),
                                   lambda: edit.move(self.seq, sel, dt, linked=self.timeline.linked)):
            self.status.emit(tr("Nie można przesunąć – klip nachodziłby na inny."))

    def slide_to_neighbour(self, forward: bool) -> None:
        """Ctrl+Shift+←/→: zaznaczenie jedną grupą (napisy zostają na swoich miejscach względem klipu) do sąsiedniego
        klipu na tej samej ścieżce – np. po wycięciu fragmentu, żeby zamknąć powstałą przerwę."""
        sel = self._sel()
        if not self.doc or not sel or self._text_focus():
            return
        linked = self.timeline.linked
        dt = edit.gap_to_neighbour(self.seq, sel, forward, linked)
        if dt is None:
            self.status.emit(tr("Po prawej nie ma klipu, do którego można dosunąć zaznaczenie."))
            return
        if dt == 0:
            self.status.emit(tr("Zaznaczenie już przylega do sąsiedniego klipu."))
            return
        if not self.doc.edit(tr("Dosuń do sąsiedniego klipu"),
                             lambda: edit.move(self.seq, sel, dt, linked=linked, snap=False)):
            self.status.emit(tr("Nie można przesunąć – klip nachodziłby na inny albo ścieżka jest zablokowana."))

    # ================================================================ eksport
    def episode_dir(self, role: str, create: bool = True) -> str | None:
        """Folder roli odcinka (Film, Shorts, Miniatury, Napisy, Głos, Nagrania) albo None – projekt bez szablonu."""
        from studio_hd.core.folder_templates import project_dir
        return project_dir(self.project, role, create)

    def _pause(self) -> None:
        if self.player is not None:
            self.player.pause()

    def export_video(self) -> None:
        if not self.doc or not self.project:
            return
        self._pause()
        if self.seq.duration <= 0:
            self.status.emit(tr("Sekwencja jest pusta – nie ma czego eksportować."))
            return
        from studio_hd.ui.video.export_dialog import VideoExportDialog
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            dlg = VideoExportDialog(self.seq, self.project.media, self.project.name, self.settings, self,
                                    project=self.project)       # pamięć eksportu (etap 27), folder odcinka
        finally:
            QApplication.restoreOverrideCursor()
        dlg.exec()
        if dlg.result_info is not None:
            self.status.emit(tr("Wyeksportowano: {path}").format(path=dlg.result_info.path))
            self.seq_tabs.refresh_labels()
            self.dirty_changed.emit()

    def render_frame(self, t: int | None = None):
        """Klatka sekwencji w pełnej rozdzielczości (QImage) – tak jak w eksporcie."""
        seq = self.seq
        t = max(0, snap_to_frame(self._t() if t is None else t, seq.fps))    # za końcem – czarna klatka
        comp = Compositor(self.project.media, export=True)
        try:
            return comp.render(seq, t, size=(seq.width, seq.height))
        finally:
            comp.close()

    def file_base(self) -> str:
        """Nazwa plików bieżącej sekwencji (bez rozszerzenia) – wzorzec z Ustawień → Wideo → Eksport."""
        from studio_hd.ui.video.export_dialog import file_base, name_pattern
        return file_base(self.seq, self.project.name, name_pattern(self.settings))

    def _frame_name(self) -> str:
        from studio_hd.ui.video.export_dialog import safe_name
        tc = format_duration(ticks_to_s(self._t())).replace(":", ".")
        return safe_name(f"{self.file_base()} - {tc}")

    def _past_end(self, title: str) -> bool:
        """Głowica za końcem projektu (etap 18) – klatka byłaby czarna: komunikat zamiast zapisu."""
        if self.seq is not None and self._t() >= self.seq.duration:
            self.status.emit(tr("{what}: głowica jest za końcem projektu – ustaw ją na klipie.").format(
                what=tr(title)))
            return True
        return False

    def save_frame(self) -> None:
        if not self.doc:
            return
        self._pause()
        if self._past_end("Zapisz klatkę jako PNG"):
            return
        from studio_hd.ui.video.export_dialog import default_dir
        d = self.episode_dir("thumbs") or self.settings.value("video/frame_dir", "") or default_dir(self.settings)
        path, _ = QFileDialog.getSaveFileName(self, tr("Zapisz klatkę jako PNG"),
                                              str(Path(d) / f"{self._frame_name()}.png"), "PNG (*.png)")
        if path:
            self.save_frame_to(path)

    def save_frame_to(self, path: str) -> bool:
        if not path.lower().endswith(".png"):
            path += ".png"
        if self.render_frame().save(path, "PNG"):
            if not self.episode_dir("thumbs", False):
                self.settings.setValue("video/frame_dir", str(Path(path).parent))
            self.status.emit(tr("Zapisano klatkę: {path}").format(path=path))
            return True
        QMessageBox.warning(self, tr("Zapisz klatkę jako PNG"), tr("Nie udało się zapisać pliku."))
        return False

    def frame_to_thumbnail(self) -> None:
        """Bieżąca klatka trafia do biblioteki (jako tło) i do edytora grafiki."""
        if not self.doc or self.lib is None:
            return
        self._pause()
        if self._past_end("Wyślij klatkę do miniatury"):
            return
        fd, tmp = tempfile.mkstemp(suffix=".png", prefix="studiohd_frame_")
        os.close(fd)
        try:
            if not self.render_frame().save(tmp, "PNG"):
                self.status.emit(tr("Nie udało się zapisać pliku."))
                return
            aid = self.lib.add_file(tmp, kind="background", name=self._frame_name(), tags=("klatka",))
        finally:
            Path(tmp).unlink(missing_ok=True)
        if aid is None:
            self.status.emit(tr("Nie udało się dodać klatki do biblioteki."))
            return
        self.frame_to_graphics.emit(aid)

    # ================================================================ nagrywanie głosu (etap 28)
    def toggle_record(self) -> None:
        """● w pasku transportu / Ctrl+Shift+R: start (przy lecącym filmie – od razu), drugi raz – koniec."""
        if self.voice.state == "idle" and self._text_focus():
            return
        self.voice.toggle()

    def insert_take(self, take, mode: str = "new", normalize: bool = True, start: int | None = None,
                    seq: Sequence | None = None) -> list:
        """Nagranie na oś: plik do mediów projektu, klip na ścieżce głosu (``edit.voice_track`` – nowa „Głos N”
        przy dublu albo nadpisanie), opcjonalnie ``gain_norm`` z pomiaru LUFS rejestratora – jeden krok „Nagraj
        głos”. Plik zostaje na dysku także po cofnięciu. Potem kopia do biblioteki (kategoria „Projekt”)."""
        seq = seq or self.seq
        doc = self.docs.get(seq.uid) if seq is not None else None
        if doc is None or self.project is None:
            return []
        try:
            ref = self.project.media.add(take.path)
        except (MediaError, OSError) as e:
            self.status.emit(tr("Nie udało się dodać nagrania:") + f" {e}")
            return []
        if not ref.name:
            ref.name = Path(take.path).stem
        self.project.mark_structure_dirty()
        t0 = take.start if start is None else start
        gain = AFX.norm_gain_db(take.lufs) if normalize else 0.0

        def fn():
            span = edit.take_span(seq, ref, t0)
            if span is None:
                return []
            t = edit.voice_track(seq, span[0], span[1], mode)
            c = edit.place_take(seq, ref, t0, t, ref.name)
            if c is None:
                return []
            if abs(gain) >= 0.05:
                c.props["gain_norm"] = round(gain, 2)
            return [c]
        clips = doc.edit(tr("Nagraj głos"), fn) or []
        if clips and seq is self.seq:
            self.timeline.select([c.uid for c in clips])
        self.dirty_changed.emit()
        QTimer.singleShot(0, lambda p=take.path: self._library_take(p))
        return clips

    def _library_take(self, path: str) -> None:
        if self.lib is None or not Path(path).is_file():
            return
        try:
            self.lib.import_file(path, kind="audio", tags=["nagranie głosu"])
        except Exception:  # noqa: BLE001 – biblioteka to dodatek; klip już jest na osi
            return
        self.library.schedule_refresh()

    # ================================================================ napisy z głosu (etapy 28–29)
    def open_settings(self, page: str | None = None, focus=None) -> None:
        """Okno Ustawień na stronie ``page`` (np. „speech” – modele rozpoznawania mowy); ``focus`` – ustawienie na
        tej stronie (``SettingsPage.focus_on``)."""
        win = self.window()
        if win is not self and hasattr(win, "settings_dialog"):
            win.settings_dialog(page, focus)
            return
        from studio_hd.ui.settings_dialog import SettingsDialog
        dlg = SettingsDialog(self.settings, self)
        if page:
            dlg.show_page(page, focus)
        dlg.exec()
        self.apply_video_settings()

    def _stt_clips(self, clip_uid: str, scope: str, seq: Sequence | None = None) -> tuple[list, tuple | None]:
        """Klipy głosu do napisów: ``clip`` – ten klip, ``track`` – wszystkie klipy jego ścieżki, ``range`` – klipy
        ścieżki w zakresie I/O (zwracany jako ``span`` – zakres osi). Stopklatki i elementy pomijane."""
        seq = seq or self.seq
        t, c = edit.find_clip(seq, clip_uid) if seq is not None else (None, None)
        if c is None or t is None:
            return [], None

        def ok(x) -> bool:
            return x.stream != "element" and x.audio_track is not None and not TM.is_freeze(x)
        if scope == "clip":
            return ([c] if ok(c) else []), None
        clips = sorted((x for x in t.clips if ok(x)), key=lambda x: x.start)
        if scope == "range":
            a, b = seq.in_point, seq.out_point
            if a is None and b is None:
                return [], None
            a = 0 if a is None else a
            b = seq.duration if b is None else b
            return [x for x in clips if x.start < b and a < x.end], (a, b)
        return clips, None

    def stt_scope_counts(self, clip_uid: str) -> dict[str, tuple[int, float]]:
        """Dla okna „Generuj napisy z głosu”: zakres → (liczba klipów, sekundy mowy na osi)."""
        out: dict[str, tuple[int, float]] = {}
        for k in ("clip", "track", "range"):
            clips, span = self._stt_clips(clip_uid, k)
            secs = 0.0
            for x in clips:
                lo, hi = (max(x.start, span[0]), min(x.end, span[1])) if span else (x.start, x.end)
                secs += ticks_to_s(max(0, hi - lo))
            out[k] = (len(clips), secs)
        return out

    def voice_to_text(self, clip_uid: str, scope: str = "clip", ask: bool = True,
                      opts: dict | None = None) -> str | None:
        """„Generuj napisy z głosu” (Voice to text): okno (zakres, model, język) → zadanie w tle (Whisper w procesie
        roboczym) → napisy scenariusza w linii „Napisy – Głos” (jeden krok „Napisy z głosu”). Zwraca klucz zadania
        kolejki ``self.stt`` albo None."""
        from studio_hd.video import stt
        if self.doc is None:
            return None
        eng = stt.engine()
        if not eng.available():
            self.status.emit(tr(eng.reason))
            if ask and eng.reason == stt.NO_MODEL and QMessageBox.question(
                    self, tr("Napisy z głosu"), tr(eng.reason) + ".\n\n" +
                    tr("Otworzyć Ustawienia → Mowa i napisy?")) == QMessageBox.StandardButton.Yes:
                self.open_settings("speech")
            return None
        opts = dict(opts or {})
        if ask:
            from studio_hd.ui.video.stt_dialog import SttDialog
            self._pause()
            dlg = SttDialog(self, clip_uid)
            b = dlg.scope_btn.get(scope)
            if b is not None and b.isEnabled():
                b.setChecked(True)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            opts.update(dlg.options())
        clips, span = self._stt_clips(clip_uid, opts.get("scope", scope))
        return self.generate_captions([c.uid for c in clips], opts, span)

    def generate_captions(self, clip_uids: list[str], opts: dict | None = None, span: tuple | None = None,
                          seq: Sequence | None = None, auto: bool = False) -> str | None:
        """Zadanie rozpoznawania dla klipów głosu (kolejka – po kolei, nie równolegle). ``auto`` – po nagraniu
        komentarza: błędy tylko na pasku stanu."""
        from studio_hd.ui.video import stt_jobs as STJ
        from studio_hd.video import stt
        from studio_hd.video import stt_models as SM
        seq = seq or self.seq
        if seq is None or self.project is None:
            return None
        opts = dict(opts or {})
        items = []
        for u in clip_uids:
            _t, c = edit.find_clip(seq, u)
            ref = self.project.media.get(c.media) if c is not None else None
            if c is None or ref is None or ref.missing:
                continue
            items.append(stt.clip_item(c, ref, span))
        if not items:
            self.status.emit(tr("Brak klipów głosu do rozpoznania."))
            return None
        s = self.settings
        model = opts.get("model") or STJ.stt_opt(s, "stt/model")
        language = opts["language"] if "language" in opts else STJ.stt_opt(s, "stt/language")
        output = opts.get("output") or ("en" if opts.get("task") == "translate" else "orig")
        passes = []                              # etap 30: oryginał / angielski (Whisper translate) / oba
        if output in ("orig", "both"):
            passes.append({"task": "transcribe", "model": model})
        if output in ("en", "both"):
            passes.append({"task": "translate", "model": opts.get("translate_model") or model})
        job = {"root": str(SM.root()), "model": passes[0]["model"], "device": STJ.stt_opt(s, "stt/device"),
               "language": language, "task": passes[0]["task"], "passes": passes,
               "words": STJ.stt_opt(s, "stt/words"),
               "prompt": STJ.glossary_prompt(STJ.stt_opt(s, "stt/glossary")), "items": items}
        key = self.stt.add(job, seq.name)
        self._stt_pending[key] = {"seq": seq.uid, "clips": [it["id"] for it in items], "auto": auto,
                                  "output": output, "language": language}
        self.status.emit(tr("Rozpoznawanie mowy: klipy w kolejce – {n}").format(n=len(items)))
        return key

    def _stt_info(self, _key: str, d: dict) -> None:
        if "warning" in d:
            self.status.emit(str(d["warning"]))
        elif d.get("status") == "loading":
            where = tr("karta NVIDIA") if d.get("device") == "cuda" else tr("procesor")
            self.status.emit(tr("Rozpoznawanie mowy: wczytywanie modelu ({where})…").format(where=where))

    def _stt_done(self, key: str, res: dict) -> None:
        """Wynik zadania → napisy (jeden krok „Napisy z głosu”; poprawione ręcznie zostają)."""
        from studio_hd.ui.video import stt_jobs as STJ
        from studio_hd.video import stt
        p = self._stt_pending.pop(key, None)
        if p is None:
            return
        if res.get("cancelled"):
            self.status.emit(tr("Rozpoznawanie mowy anulowane."))
            return
        if res.get("error"):
            msg = str(res["error"])
            if p["auto"]:
                self.status.emit(tr("Napisy z głosu – błąd:") + " " + msg)
            else:
                QMessageBox.warning(self, tr("Napisy z głosu"), msg)
            return
        STJ.record_bench(self.settings, res.get("done") or {})
        seq = self._find_seq(p["seq"])
        doc = self.docs.get(seq.uid) if seq is not None else None
        if doc is None:
            return
        by_task = res.get("by_task") or {"transcribe": res.get("items") or {}}
        output = p.get("output", "orig")
        lang = str(p.get("language") or "")
        anims = self.default_anims()

        def fn():
            out: list = []
            for task in ("transcribe", "translate"):          # oryginał i tłumaczenie – jeden krok cofania
                items = by_task.get(task) or {}
                for uid in p["clips"]:
                    _t, c = edit.find_clip(seq, uid)
                    segs = items.get(uid)
                    if c is None or segs is None:
                        continue
                    if task == "translate":
                        out += stt.captions_from_segments(seq, c, segs, anims=anims, task="translate", lang="en",
                                                          hidden=output == "both") or []
                    else:
                        out += stt.captions_from_segments(seq, c, segs, anims=anims, lang=lang) or []
            return out
        out = doc.edit(tr("Napisy z głosu"), fn) or []
        self.dirty_changed.emit()
        self.status.emit(tr("Napisy z głosu: {n}").format(n=len(out)))
        self.tasks.finish("stt:" + key, tr("Gotowe – napisy: {n}").format(n=len(out)))

    # ================================================================ tłumaczenie napisów i .srt (etap 30)
    def translate_captions(self, track_uid: str | None = None, run: bool = True):
        """Okno „Tłumacz z AI” (czat z AI przez schowek). ``run=False`` – okno bez ``exec`` (testy)."""
        if self.doc is None:
            return None
        if not SC.script_tracks(self.seq):
            if run:
                QMessageBox.information(self, tr("Tłumacz z AI"), tr(
                    "Sekwencja nie ma napisów scenariusza. Utwórz je (T / G, Scenariusz, „Generuj napisy z głosu”) "
                    "albo zaimportuj plik .srt."))
            return None
        from studio_hd.ui.video.translate_dialog import TranslateDialog
        self._pause()
        parent = self.script_window if self.script_window is not None and self.script_window.isVisible() else self
        dlg = TranslateDialog(self, track_uid, parent)
        if run:
            dlg.exec()
        return dlg

    def create_translation(self, src_uid: str, lang: str, texts: dict[str, str]):
        """Ścieżka tłumaczenia (jeden krok „Tłumaczenie napisów”) → (ścieżka, napisy) albo None."""
        from studio_hd.video import translate as TL
        if self.doc is None:
            return None
        src = self.doc.track(src_uid)
        if src is None:
            return None
        res = self.doc.edit(tr("Tłumaczenie napisów"),
                            lambda: TL.make_translation(self.seq, self.doc.pool, src, lang, texts))
        if res is None:
            return None
        self.dirty_changed.emit()
        self.status.emit(tr("Tłumaczenie napisów: ścieżka „{name}”, napisów: {n}").format(name=res[0].name,
                                                                                           n=len(res[1])))
        return res

    def save_track_srt(self, track_uid: str, path: str | None = None) -> str | None:
        """Jedna ścieżka napisów → .srt (nazwa z kodem języka: „Odcinek 12.en.srt”)."""
        if self.doc is None:
            return None
        t = self.doc.track(track_uid)
        if t is None:
            return None
        if path is None:
            from studio_hd.ui.video.export_dialog import default_dir
            code = SC.track_lang(t)
            base = self.file_base()
            name = f"{base}.{code}.srt" if code else f"{base}.srt"
            d = self.episode_dir("captions") or default_dir(self.settings) or Path.home()
            path, _ = QFileDialog.getSaveFileName(self, tr("Zapisz napisy"), str(Path(d) / name),
                                                  tr("Napisy SubRip (*.srt)"))
            if not path:
                return None
        Path(path).write_text(SC.to_srt(SC.track_entries(self.seq, t)), encoding="utf-8")
        self.status.emit(tr("Zapisano: {path}").format(path=path))
        return path

    def import_srt(self, path: str | None = None, match: str | None = None, ask: bool = True):
        """„Importuj napisy .srt…”: nowa ścieżka napisów scenariusza (styl „Narracja”, czasy od początku sekwencji,
        jeden krok cofania). ``match`` – uid ścieżki źródłowej: tyle samo bloków → czasy, style i animacje źródła
        (tłumaczenie zrobione poza programem z naszego .srt). Zwraca nową ścieżkę albo None."""
        from studio_hd.video import translate as TL
        if self.doc is None:
            return None
        self._pause()
        if path is None:
            from studio_hd.ui.video.export_dialog import default_dir
            path, _ = QFileDialog.getOpenFileName(self, tr("Importuj napisy .srt"),
                                                  str(self.episode_dir("captions") or default_dir(self.settings)
                                                      or Path.home()),
                                                  tr("Napisy SubRip (*.srt);;Wszystkie pliki (*)"))
            if not path:
                return None
        try:
            items = SC.parse_srt(SC.decode_srt(Path(path).read_bytes()))
        except OSError as e:
            if ask:
                QMessageBox.warning(self, tr("Importuj napisy .srt"), str(e))
            return None
        if not items:
            if ask:
                QMessageBox.warning(self, tr("Importuj napisy .srt"), tr("Plik nie zawiera napisów SubRip."))
            return None
        lang = SC.lang_from_filename(Path(path).name)
        seq = self.seq
        if match is None and ask:
            same = [t for t in SC.script_tracks(seq) if len(SC.track_entries(seq, t)) == len(items)]
            if same:
                from PySide6.QtWidgets import QInputDialog
                opts = [tr("Czasy z pliku")] + [tr("Dopasuj do ścieżki „{name}” (czasy i styl źródła)").format(
                    name=t.name) for t in same]
                choice, ok = QInputDialog.getItem(self, tr("Importuj napisy .srt"), tr(
                    "Plik ma tyle samo napisów ({n}) co ścieżka w projekcie. Skąd wziąć czasy?").format(n=len(items)),
                    opts, 1, False)
                if not ok:
                    return None
                if opts.index(choice) > 0:
                    match = same[opts.index(choice) - 1].uid
        src = self.doc.track(match) if match else None
        if src is not None and len(SC.track_entries(seq, src)) == len(items):
            res = self.doc.edit(tr("Importuj napisy .srt"),
                                lambda: TL.match_import(seq, self.doc.pool, src, lang or "und", items))
            track = res[0] if res else None
        else:
            anims = self.default_anims()
            name = f"{SC.TRACK_NAME} ({SC.lang_tag(lang)})" if lang else f"{SC.TRACK_NAME} – import"
            track = self.doc.edit(tr("Importuj napisy .srt"),
                                  lambda: SC.import_srt(seq, items, name, lang, anims=anims))
        if track is None:
            return None
        self.dirty_changed.emit()
        self.status.emit(tr("Zaimportowano napisy: {n} (ścieżka „{name}”)").format(
            n=sum(1 for c in track.clips if SC.is_script(c)), name=track.name))
        return track

    def voice_tracks(self) -> set[str]:
        return {t.uid for t in self.seq.tracks_of("audio") if t.voice} if self.seq else set()

    def export_voice(self) -> None:
        """Ścieżki oznaczone jako głos → WAV albo MP3 (np. do tłumaczenia albo napisów w zewnętrznym programie)."""
        if not self.doc:
            return
        self._pause()
        if not self.voice_tracks():
            QMessageBox.information(self, tr("Eksportuj głos"), tr(
                "Żadna ścieżka nie jest oznaczona jako głos. Kliknij ikonę mikrofonu w nagłówku ścieżki audio "
                "z Twoim głosem i spróbuj ponownie."))
            return
        from studio_hd.ui.video.export_dialog import default_dir, safe_name
        name = safe_name(f"{self.file_base()} - " + tr("głos"))
        fmt = str(self.settings.value("video/voice_format", "wav") or "wav")
        filters = ["WAV (*.wav)", tr("MP3 192 kb/s (*.mp3)")]
        if fmt == "mp3":
            filters.reverse()
        path, chosen = QFileDialog.getSaveFileName(self, tr("Eksportuj głos"),
                                                   str(Path(self.episode_dir("voice") or default_dir(self.settings))
                                                       / f"{name}.{fmt}"),
                                                   ";;".join(filters))
        if path:
            if not path.lower().endswith((".wav", ".mp3")):
                path += ".mp3" if "mp3" in chosen.lower() else ".wav"
            self.settings.setValue("video/voice_format", "mp3" if path.lower().endswith(".mp3") else "wav")
            self.export_voice_to(path)

    def export_voice_to(self, path: str) -> str | None:
        """Eksport głosu z oknem postępu (zakres I/O, gdy jest ustawiony), WAV albo MP3 po rozszerzeniu.
        Zwraca ścieżkę pliku albo None."""
        from studio_hd.ui.video.export_dialog import ExportRunner
        if not path.lower().endswith((".wav", ".mp3")):
            path += ".wav"
        seq = self.seq
        a = seq.in_point or 0
        b = seq.out_point if seq.out_point is not None else seq.duration
        pd = QProgressDialog(tr("Eksport głosu…"), tr("Anuluj"), 0, 1000, self)
        pd.setWindowTitle(tr("Eksportuj głos"))
        pd.setWindowModality(Qt.WindowModality.WindowModal)
        pd.setMinimumDuration(400)
        runner = ExportRunner(self)
        result: dict = {}
        runner.progress.connect(lambda f, n, _e, _s: pd.setValue(int(1000 * f / max(1, n))))
        runner.finished.connect(lambda p: result.update(path=p))
        runner.failed.connect(lambda m: result.update(error=m))
        runner.cancelled.connect(lambda: result.update(cancelled=True))
        pd.canceled.connect(runner.cancel_event.set)
        voice, media = self.voice_tracks(), self.project.media
        runner.stage.connect(lambda _t, f: pd.setValue(int(1000 * f)))

        def job(progress, cancel, stage):
            return vexport.export_audio(seq, media, path, voice, a, b, cancel=cancel, progress=progress, stage=stage)
        runner.start(job)
        while runner.running:
            QApplication.processEvents()
            runner.thread.join(0.02)
        QApplication.processEvents()
        pd.reset()
        pd.deleteLater()
        runner.deleteLater()
        if "path" in result:
            self.status.emit(tr("Zapisano głos: {path}").format(path=result["path"]))
            return result["path"]
        if "error" in result:
            QMessageBox.warning(self, tr("Eksportuj głos"), result["error"])
        return None

    def _rename_track(self, uid: str) -> None:
        track = self.doc.track(uid) if self.doc else None
        if track is None:
            return
        shown = track_label(self.seq, track)
        name, ok = QInputDialog.getText(self, tr("Ścieżka"), tr("Nazwa (puste – numer ścieżki)"), text=shown)
        if ok and name.strip() != shown:             # puste pole = numer jak w Filmorze („Ścieżka 2”)
            self.doc.edit(tr("Zmień nazwę ścieżki"), lambda: setattr(self.doc.track(uid), "name", name.strip()))

    # ================================================================ prędkość, stopklatka, odwrócenie, zoom (etap 5)
    def _targets(self) -> list[str]:
        """Zaznaczone klipy, a bez zaznaczenia – klip obrazu pod głowicą."""
        sel = self._sel()
        if sel or not self.seq:
            return sel
        vis = [c for t, c in edit.clips_at(self.seq, self._t()) if c.stream == "video" and not t.locked]
        return [vis[-1].uid] if vis else []

    def set_speed(self, sp: float) -> bool:
        uids = self._targets()
        if not self.doc or not uids:
            self.status.emit(tr("Zaznacz klip, aby zmienić prędkość."))
            return False
        stretch = self.speed_stretch()
        ok = self.doc.edit_merge(tr("Prędkość klipu"), "speed:" + ",".join(uids),
                                 lambda: edit.set_speed(self.seq, uids, sp, self.doc.pool, stretch))
        if not ok:
            self.status.emit(tr("Nie można zmienić prędkości – wydłużony klip nachodziłby na następny. "
                                "Zrób miejsce za klipem i spróbuj ponownie."))
            self.inspector.refresh()
        else:
            self.status.emit(tr("Prędkość klipu: {s}").format(s=TM.speed_label(sp)))
        return bool(ok)

    def speed_stretch(self) -> bool:
        """„Rozciągnij górne bloczki do następnego” (pole w zakładce Prędkość; etap 35)."""
        v = self.settings.value("video/speed_stretch", False) if hasattr(self, "settings") else False
        return v in (True, "true", "1", 1)

    def set_speed_stretch(self, on: bool) -> None:
        if hasattr(self, "settings"):
            self.settings.setValue("video/speed_stretch", bool(on))

    def stretch_to_next(self) -> None:
        """„Rozciągnij do następnego”: zaznaczone napisy / elementy do początku następnego bloczka na ścieżce."""
        uids = self._sel()
        if not self.doc or not uids:
            self.status.emit(tr("Zaznacz napisy, które mają się rozciągnąć."))
            return
        n = self.doc.edit(tr("Rozciągnij do następnego"), lambda: edit.stretch_to_next(self.seq, uids))
        if n:
            self.status.emit(tr("Rozciągnięto bloczki: {n}").format(n=n))
        else:
            self.status.emit(tr("Nic do rozciągnięcia – zaznaczone napisy już sięgają następnego bloczka "
                                "albo końca klipu pod spodem."))

    def set_reverse(self, on: bool, ask: bool = True) -> None:
        uids = self._targets()
        if not self.doc or not uids:
            return
        if on and ask:
            longest = max((c.duration for _t, c in edit.reversible(self.seq, uids)), default=0)
            if ticks_to_s(longest) > TM.REVERSE_WARN_S and QMessageBox.question(
                    self, tr("Odwróć klip"), tr(
                        "Klip jest dłuższy niż {s} s. Odwrócony obraz jest dekodowany wstecz, więc podgląd i eksport "
                        "tego klipu będą wolniejsze. Odwrócić mimo to?").format(s=int(TM.REVERSE_WARN_S))
            ) != QMessageBox.StandardButton.Yes:
                self.inspector.refresh()
                return
        self.doc.edit(tr("Odwróć klip"), lambda: edit.set_reverse(self.seq, uids, on))

    def toggle_reverse(self) -> None:
        uids = self._targets()
        if not self.seq or not uids:
            return
        clips = [c for _t, c in edit.reversible(self.seq, uids)]
        self.set_reverse(not (clips and all(TM.is_reversed(c) for c in clips)))

    def set_clip_muted(self, on: bool) -> None:
        uids = self._targets()
        if self.doc and uids:
            self.doc.edit(tr("Wycisz dźwięk klipu"), lambda: edit.set_audio_muted(self.seq, uids, on))

    def freeze_frame(self) -> None:
        if not self.doc:
            return
        sel = self._sel() or None
        uid = self.doc.edit(tr("Stopklatka"), lambda: edit.freeze_frame(self.seq, self._t(), sel, self.doc.pool))
        if uid:
            self.timeline.select([uid])
            self.status.emit(tr("Dodano stopklatkę ({s} s).").format(s=f"{TM.FREEZE_S:g}"))
        else:
            self.status.emit(tr("Pod głowicą nie ma klipu wideo do stopklatki."))

    def zoom_region(self) -> None:
        """Zoom na fragment: prostokąt na podglądzie, potem klatki kadru (wjazd – trzymanie – powrót)."""
        if not self.doc:
            return
        self._pause()
        c = self.selected_visual_clip()
        if c is None or c.stream != "video" or not (c.start <= self._t() < c.end):
            vis = [k for t, k in edit.clips_at(self.seq, self._t()) if k.stream == "video" and not t.locked]
            c = vis[-1] if vis else None
        if c is None:
            self.status.emit(tr("Ustaw głowicę na klipie wideo, który chcesz przybliżyć."))
            return
        self.timeline.select([c.uid])
        self.preview_editor.start_zoom(c.uid)
        self.status.emit(tr("Zaznacz na podglądzie fragment do przybliżenia i kliknij „Gotowe”."))

    # ---------------------------------------------------------------- pipeta (etap 21)
    def start_color_pick(self, on_pick, clip_uid: str | None = None, on_end=None) -> bool:
        """Pipeta na podglądzie: ``on_pick(hex)`` dostaje kolor (jeden krok cofania robi wywołujący).
        ``clip_uid`` – kolor klucza: próbka samego klipu bez kluczowania; ``None`` – kolor widocznej klatki."""
        if not self.doc:
            return False
        self._pause()
        self.preview_editor.start_pick(on_pick, clip_uid, on_end)
        if clip_uid is not None:
            self.status.emit(tr("Kliknij w tło na podglądzie, aby wybrać kolor do usunięcia (przeciągnij – "
                                "średnia z obszaru, Esc – anuluj)."))
        else:
            self.status.emit(tr("Kliknij na podglądzie, aby pobrać kolor (przeciągnij – średnia z obszaru, "
                                "Esc – anuluj)."))
        return True

    def cancel_color_pick(self) -> None:
        self.preview_editor.cancel_pick()

    def pick_frame(self, clip_uid: str | None, t: int):
        """Klatka do próbki pipety: sam klip bez kluczowania (``clip_uid``) albo widoczna klatka – jak w eksporcie."""
        from studio_hd.video import sample as SMP
        if self.doc is None:
            return None
        t = max(0, snap_to_frame(t, self.seq.fps))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if clip_uid is not None:
                return SMP.render_clip(self.seq, self.doc.pool, clip_uid, t)
            return self.render_frame(t)
        finally:
            QApplication.restoreOverrideCursor()

    def pick_color_at(self, x: float, y: float, rect=None) -> str | None:
        """Próbka pipety w punkcie kadru (mediana 5×5) albo prostokącie ``(x0, y0, x1, y1)``; udana – kończy tryb
        i przekazuje kolor. Poza klipem / kadrem – komunikat, tryb trwa dalej."""
        from studio_hd.video import sample as SMP
        ed = self.preview_editor
        p = ed.pick
        if p is None or self.doc is None:
            return None
        t = max(0, snap_to_frame(self._t(), self.seq.fps))
        img = ed.pick_image()
        if p["uid"] is not None:
            col = SMP.sample_clip_color(self.seq, self.doc.pool, p["uid"], t, x, y, rect=rect, img=img)
            miss = tr("Kliknij w obraz tego klipu (albo przesuń głowicę na klip).")
        else:
            col = SMP.sample_frame_color(img, x, y, rect=rect) if img is not None else None
            miss = tr("Kliknij w kadr podglądu.")
        if col is None:
            self.status.emit(miss)
            return None
        from studio_hd.ui.widgets import push_recent_color
        push_recent_color(col)
        on_pick = p["on_pick"]
        ed.cancel_pick()
        on_pick(col)
        self.status.emit(tr("Pobrano kolor {c}.").format(c=col.upper()))
        return col

    def apply_zoom(self, uid: str, region: list[float]) -> bool:
        ok = self.doc.edit(tr("Zoom na fragment"), lambda: edit.add_zoom(self.seq, uid, self._t(), region,
                                                                          self.doc.pool))
        if not ok:
            self.status.emit(tr("Za mało miejsca do końca klipu na zoom."))
        return bool(ok)

    def add_animated_text(self, preset: str, at: int | None = None, track_uid: str | None = None) -> list:
        """Zakładka „Tytuły”: napis z wybraną animacją w miejscu głowicy (albo upuszczenia na oś)."""
        from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
        from studio_hd.video import presets as P
        if not self.doc or preset not in P.PRESETS:
            return []
        style = BUILTIN_TEXT_STYLES.get("YouTube klasyk")
        new = self.insert_element(velements.text_element(tr("TWÓJ TEKST"), style, self._text_size()), tr("Napis"),
                                  at, track_uid, show=False)
        if not new:
            return []
        uid = new[0].uid

        def fn():
            c = edit.find_clip(self.seq, uid)[1]
            if "loop" in P.PRESETS[preset].kinds:
                c.props["anim_loop"] = {"preset": preset}
            else:
                c.props["anim_in"] = {"preset": preset, "dur": P.default_dur(preset)}
                c.props["anim_out"] = {"preset": preset, "dur": P.default_dur(preset)}
        self.doc.edit(tr("Animacja napisu"), fn)
        self._edit_text(uid)
        return [edit.find_clip(self.seq, uid)[1]]

    # ================================================================ animacje social media (CTA)
    def social_profile(self, platform: str) -> dict:
        """Profil kanału z Ustawień → Social media (puste pola – z profilu wspólnego)."""
        from studio_hd.video import cta as CTA
        return CTA.profile_from_settings(self.settings, platform)

    def cta_spec(self, template: str, platform: str, lang: str | None = None) -> dict:
        """Nowa animacja z Ustawień tego komputera: język i wersja językowa, profil platformy i zapisane
        „domyślne” tej animacji (Właściwości → Social → Zapisz jako domyślne)."""
        from studio_hd.video import cta as CTA
        return CTA.spec_from_settings(self.settings, template, platform, lang)

    def cta_rect(self, template: str, w: float, h: float) -> list[float]:
        """Miejsce bazowe animacji z Ustawień → Social media (osobno 16:9 i 9:16)."""
        from studio_hd.video import cta as CTA
        return CTA.base_rect(self.settings, template, w, h)

    def social_place_settings(self, template: str | None = None) -> None:
        """Ustawienia → Social media → Miejsce bazowe: płótno bieżącej sekwencji i wskazana animacja."""
        from studio_hd.video import cta as CTA
        canvas = CTA.canvas_of(self.seq.width, self.seq.height) if self.seq else "landscape"
        self.open_settings("social", (canvas, template))

    def add_cta(self, template: str, platform: str | None = None, at: int | None = None,
                track_uid: str | None = None) -> list:
        """Zakładka „Social”: animacja (Subskrybuj, karta kanału, like…) w miejscu głowicy albo upuszczenia.

        Profil z Ustawień jest kopiowany do klipu – projekt wygląda tak samo na innym komputerze."""
        from studio_hd.video import cta as CTA
        if not self.doc or template not in CTA.TEMPLATES:
            return []
        plat = platform if platform in CTA.PLATFORMS else self.social.platform()
        spec = self.cta_spec(template, plat, self.social.lang())
        tpl = CTA.TEMPLATES[template]
        new = self.insert_element(CTA.element_data(template), CTA.label(spec), at, track_uid, seconds=tpl.dur,
                                  show=False, props={"cta": spec, "rect": self.cta_rect(template, self.seq.width,
                                                                                        self.seq.height)})
        if new:
            self.show_properties("cta")
        return new

    def social_schedule_dialog(self) -> None:
        """Okno „Animacje social media co X minut” – wzór z sekwencji, ostatni z tego komputera albo domyślny."""
        from studio_hd.ui.video.cta_schedule_dialog import SocialScheduleDialog, save_pattern, saved_pattern
        from studio_hd.video import cta_schedule as CS
        if not self.doc:
            return
        pat = CS.current_pattern(self.seq) or saved_pattern(self.settings) or \
            {"platform": self.social.platform(), "lang": self.social.lang()}
        dlg = SocialScheduleDialog(pat, ticks_to_s(CS.content_end(self.seq)), len(CS.auto_clips(self.seq)), self)
        dlg.place_requested.connect(lambda: self.social_place_settings(next(iter(dlg.chosen_templates()), None)))
        if not dlg.exec():
            return
        if dlg.result_action == "remove":
            self.remove_social_schedule()
        elif dlg.result_action == "apply":
            save_pattern(self.settings, dlg.pattern())
            self.apply_social_schedule(dlg.pattern())

    def apply_social_schedule(self, pattern: dict) -> list:
        """Rozkłada animacje według wzoru na ścieżce „Social” (jeden krok cofania; poprzednio rozłożone – zastąpione).
        Każda animacja dostaje profil, wersję językową i zapisane domyślne z tego komputera."""
        from studio_hd.video import cta_schedule as CS
        if not self.doc:
            return []
        new = self.doc.edit(tr("Animacje social media co X minut"),
                            lambda: CS.apply(self.seq, pattern, lambda t, p, lang: self.cta_spec(t, p, lang),
                                             self.cta_rect)) or []
        p = CS.norm_pattern(pattern)
        if new:
            self.timeline.select([c.uid for c in new])
            self.status.emit(tr("Wstawiono {n} animacji social media – co {every}, pierwsza w {first}.").format(
                n=len(new), every=CS.format_time(p["every_s"]), first=CS.format_time(p["first_s"])))
        else:
            self.status.emit(tr("Film jest za krótki na ten wzór – nie wstawiono animacji."))
        return new

    def remove_social_schedule(self) -> int:
        from studio_hd.video import cta_schedule as CS
        if not self.doc:
            return 0
        n = self.doc.edit(tr("Usuń animacje social media co X minut"), lambda: CS.remove_auto(self.seq)) or 0
        self.status.emit(tr("Usunięto {n} rozłożonych animacji social media.").format(n=n))
        return n

    # ================================================================ przejścia, efekty, kolor (etap 7)
    def _set_trans_dur(self, v: float) -> None:
        self.trans_dur_s = float(v)
        self.settings.setValue("video/trans_dur", self.trans_dur_s)

    def selected_transition(self) -> str | None:
        """Uid klipu prawego zaznaczonego przejścia (blok na osi) albo None."""
        uid = self.timeline.trans_sel
        if self.doc is None or uid is None or uid not in edit.trans_pairs(self.seq):
            return None
        return uid

    def apply_transition(self, kind: str, direction: str = "", track_uid: str | None = None,
                         cut: int | None = None) -> list[str]:
        """Przejście na wskazanym cięciu albo (bez cięcia) na cięciach zaznaczonych klipów / najbliższym głowicy."""
        if not self.doc:
            return []
        dur = s_to_ticks(self.trans_dur_s)
        seq = self.seq
        if cut is not None and track_uid:
            done = self.doc.edit(tr("Dodaj przejście"), lambda: [u for u in [
                edit.add_transition(seq, track_uid, cut, kind, dur, direction)] if u])
        else:
            sel = [c.uid for c in edit.visual_clips(seq, self.timeline.selection)]

            def fn():
                out = edit.default_transitions(seq, sel, self._t(), s_to_ticks(3), kind, dur)
                for u in out:
                    if direction:
                        edit.set_transition(seq, u, dir=direction)
                return out
            done = self.doc.edit(tr("Dodaj przejście"), fn)
        if not done:
            self.status.emit(tr("Brak cięcia między przylegającymi klipami w pobliżu (przejście kładzie się na "
                                "cięciu dwóch klipów jednej ścieżki)."))
            return []
        self.timeline.select_transition(done[-1])
        return done

    def add_default_transition(self) -> None:
        from studio_hd.video import transitions as TR
        self.apply_transition(TR.DEFAULT_KIND)

    def remove_transition(self, uid: str) -> None:
        if self.doc and self.doc.edit(tr("Usuń przejście"), lambda: edit.remove_transition(self.seq, uid)):
            self.timeline.select_transition(None)

    def _fx_targets(self, uids=None) -> list[str]:
        if self.doc is None:
            return []
        return [c.uid for c in edit.visual_clips(self.seq, uids if uids is not None else self.timeline.selection)]

    def apply_effect(self, kind: str, uids=None) -> int:
        targets = self._fx_targets(uids)
        if not targets:
            self.status.emit(tr("Zaznacz klip obrazu albo przeciągnij efekt na klip na osi czasu."))
            return 0
        n = self.doc.edit(tr("Dodaj efekt"), lambda: edit.add_effect(self.seq, targets, kind))
        if n:
            self.show_properties("fx")
            self.inspector.show_last_fx()
        return n

    def apply_color(self, name: str, uids=None) -> int:
        targets = self._fx_targets(uids)
        if not targets:
            self.status.emit(tr("Zaznacz klip wideo albo przeciągnij preset na klip na osi czasu."))
            return 0
        return self.doc.edit(tr("Preset kolorystyczny"), lambda: edit.apply_color_preset(self.seq, targets, name))

    def add_blur_background(self) -> list[str]:
        targets = [u for u in self._fx_targets() if edit.find_clip(self.seq, u)[1].stream == "video"]
        if not targets:
            self.status.emit(tr("Zaznacz klip wideo, pod którym ma się pojawić rozmyte tło."))
            return []
        return self.doc.edit(tr("Rozmyte tło pod klipem"),
                             lambda: edit.add_blur_background(self.seq, targets, self.doc.pool))

    def _on_fx_drop(self, fx, track_uid, cut, clip_uid) -> None:
        kind = fx[0]
        if kind == "trans" and cut is not None:
            self.apply_transition(fx[1], fx[2] if len(fx) > 2 else "", track_uid, cut)
        elif kind == "fx" and clip_uid:
            self.timeline.select([clip_uid])
            self.apply_effect(fx[1], [clip_uid])
        elif kind == "color" and clip_uid:
            self.timeline.select([clip_uid])
            self.apply_color(fx[1], [clip_uid])
