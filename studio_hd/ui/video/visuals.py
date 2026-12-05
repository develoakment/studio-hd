"""Miniatury i fale dźwięku klipów na osi czasu – liczone w tle i trzymane w pamięci."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QImage

from studio_hd.video.media import MediaCache, MediaError
from studio_hd.video.timeline import MediaRef

# etap 19: wygląd fali na osi (Ustawienia → Tryb Wideo → Oś czasu)
WAVE_STYLES = {"bottom": "Od dołu", "center": "Od środka (symetryczna)"}
WAVE_SCALES = {"linear": "Liniowa", "db": "Decybele"}
DEFAULT_WAVE_STYLE, DEFAULT_WAVE_SCALE = "bottom", "linear"
WAVE_DB_RANGE = 48.0            # skala „Decybele”: od −48 dB (dół) do 0 dB (pełna wysokość)


def wave_style(settings) -> str:
    """``video/wave_style``: "bottom" (fala rośnie od dolnej krawędzi klipu) albo "center" (symetryczna)."""
    v = str(settings.value("video/wave_style", DEFAULT_WAVE_STYLE) or DEFAULT_WAVE_STYLE)
    return v if v in WAVE_STYLES else DEFAULT_WAVE_STYLE


def wave_scale(settings) -> str:
    """``video/wave_scale``: "linear" albo "db"."""
    v = str(settings.value("video/wave_scale", DEFAULT_WAVE_SCALE) or DEFAULT_WAVE_SCALE)
    return v if v in WAVE_SCALES else DEFAULT_WAVE_SCALE


# domyślne animacje nowych napisów: ``video/anim_in`` / ``video/anim_out`` (id presetu, "" = brak) i
# ``video/anim_in_dur`` / ``video/anim_out_dur`` (sekundy, 0 = długość presetu)
ANIM_KINDS = ("in", "out")


def default_anim(settings, kind: str) -> tuple[str, float] | None:
    """(preset, sekundy) domyślnej animacji wejścia / wyjścia nowych napisów albo None."""
    from studio_hd.video.presets import PRESETS
    pid = str(settings.value(f"video/anim_{kind}", "") or "")
    if pid not in PRESETS or kind not in PRESETS[pid].kinds:
        return None
    try:
        dur = float(settings.value(f"video/anim_{kind}_dur", 0) or 0)
    except (TypeError, ValueError):
        dur = 0.0
    return pid, (dur if dur > 0 else PRESETS[pid].dur_s)


def set_default_anim(settings, kind: str, pid: str | None, seconds: float = 0.0) -> None:
    """Zapisuje domyślną animację (``pid`` pusty / None – brak)."""
    settings.setValue(f"video/anim_{kind}", pid or "")
    settings.setValue(f"video/anim_{kind}_dur", round(float(seconds), 3) if pid else 0)


def default_anims(settings, fps) -> dict:
    """Domyślne animacje w formacie ``presets.apply_anims`` (ticki wyrównane do klatki ``fps``)."""
    from studio_hd.video.timeline import s_to_ticks, snap_to_frame
    out = {}
    for kind in ANIM_KINDS:
        d = default_anim(settings, kind)
        if d is not None:
            out[kind] = (d[0], max(1, snap_to_frame(s_to_ticks(d[1]), fps)))
    return out


SCRIPT_DUR_RANGE = (0.5, 60.0)     # Ustawienia → Tryb Wideo: długość nowego napisu scenariusza (s)


def script_duration(settings) -> float:
    """Długość nowego napisu scenariusza w sekundach (domyślnie ``script.SCRIPT_DURATION_S``)."""
    from studio_hd.video.script import SCRIPT_DURATION_S
    try:
        sec = float(settings.value("video/script_dur", SCRIPT_DURATION_S) or SCRIPT_DURATION_S)
    except (TypeError, ValueError):
        sec = SCRIPT_DURATION_S
    return min(max(sec, SCRIPT_DUR_RANGE[0]), SCRIPT_DUR_RANGE[1])


def wave_heights(vals: np.ndarray, scale: str) -> np.ndarray:
    """Szczyty (0–1, już pomnożone przez głośność) → ułamek wysokości fali (0–1) w danej skali."""
    v = np.clip(np.asarray(vals, dtype=np.float64), 0.0, 1.0)
    if scale != "db":
        return v
    with np.errstate(divide="ignore"):
        db = 20.0 * np.log10(np.maximum(v, 1e-9))
    return np.clip((db + WAVE_DB_RANGE) / WAVE_DB_RANGE, 0.0, 1.0)


class _Signals(QObject):
    done = Signal(str, object)
    progress = Signal(str, float)


class _Job(QRunnable):
    """``fn(progress)`` w puli wątków; ``progress(ułamek)`` → sygnał (etap 33: bloczek „Zadania w tle”)."""

    def __init__(self, key: str, fn, signals: _Signals):
        super().__init__()
        self.key, self.fn, self.signals = key, fn, signals

    def run(self) -> None:
        try:
            result = self.fn(lambda f: self.signals.progress.emit(self.key, float(f)))
        except (MediaError, OSError, ValueError, StopIteration):
            result = None
        self.signals.done.emit(self.key, result)


def _label(kind: str, ref: MediaRef, track: int = 0) -> str:
    from studio_hd.ui.video.task_tray import media_label
    return media_label(kind, ref.display_name, track)


class Thumbs:
    """Atlas miniatur (klatki kluczowe) jednego pliku."""

    def __init__(self, times: np.ndarray, atlas: QImage, tw: int, th: int, cols: int):
        self.times, self.atlas, self.tw, self.th, self.cols = times, atlas, tw, th, cols

    def index_at(self, t: float) -> int:
        """Najbliższa wcześniejsza klatka kluczowa (miniatura „z tego momentu”)."""
        i = int(np.searchsorted(self.times, t, side="right")) - 1
        return max(0, min(i, len(self.times) - 1))

    def source_rect(self, i: int) -> tuple[int, int, int, int]:
        return (i % self.cols) * self.tw, (i // self.cols) * self.th, self.tw, self.th


class MediaVisuals(QObject):
    """Wspólny magazyn wizualizacji dla wszystkich widoków osi czasu."""

    updated = Signal()
    # etap 33: zadania wczytywania dla bloczka „Zadania w tle” – klucz, opis („Miniatury – plik.mp4”) / ułamek
    job_added = Signal(str, str)
    job_progress = Signal(str, float)
    job_done = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._signals = _Signals()
        self._signals.done.connect(self._done)
        self._signals.progress.connect(self.job_progress)
        self._data: dict[str, object] = {}
        self._pending: set[str] = set()

    def _get(self, key: str, fn, label: str = ""):
        if key in self._data:
            return self._data[key]
        if key not in self._pending:
            self._pending.add(key)
            self.job_added.emit(key, label)
            self._pool.start(_Job(key, fn, self._signals))
        return None

    def thumbs(self, ref: MediaRef) -> Thumbs | None:
        if ref.missing or not ref.info.has_video:
            return None
        from studio_hd.video.media import THUMB_COLS

        def job(progress):
            times, path, tw, th = MediaCache(ref.signature).thumbs(ref.path, ref.info, progress=progress)
            img = QImage(str(path))
            return Thumbs(np.asarray(times), img, tw, th, THUMB_COLS) if not img.isNull() else None
        return self._get("t:" + ref.signature, job, _label("thumbs", ref))

    def wave(self, ref: MediaRef, track: int) -> np.ndarray | None:
        if ref.missing or not ref.info.has_audio:
            return None

        def job(progress):
            peaks = np.asarray(MediaCache(ref.signature).wave(ref.path, track, progress=progress), dtype=np.float32)
            top = float(np.percentile(peaks, 99.5)) if len(peaks) else 0.0
            return np.clip(peaks / max(top, 1e-3), 0.0, 1.0)
        return self._get(f"w:{ref.signature}:{track}", job, _label("wave", ref, track))

    def _done(self, key: str, result) -> None:
        self._pending.discard(key)
        self._data[key] = result
        self.job_done.emit(key)
        self.updated.emit()

    def wait(self, ms: int = 30000) -> bool:
        """Do testów: czeka na zakończenie zadań w tle."""
        return self._pool.waitForDone(ms)
