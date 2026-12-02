"""Edytowana sekwencja z historią cofania (QUndoStack, migawki jak w ArtboardScene).

Etap 9 – cofanie różnicowe: migawki z ``video/snapshot.StateCache`` współdzielą słowniki niezmienionych klipów
(kolejne wpisy historii nie kopiują całego filmu), a przywracanie odbudowuje tylko klipy, które się różnią.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from studio_hd import diagnostics as diag
from studio_hd.video import edit
from studio_hd.video.snapshot import StateCache
from studio_hd.video.timeline import Clip, MediaPool, Sequence, Track


MERGE_ID = 0x5344          # wspólny id poleceń, które mogą się łączyć (ten sam ``merge_key``)


class _Snapshot(QUndoCommand):
    def __init__(self, doc: "SequenceDocument", before: dict, after: dict, text: str, merge_key: str = ""):
        super().__init__(text)
        self.doc, self.before, self.after = doc, before, after
        self.merge_key = merge_key
        self._first = True

    def id(self) -> int:
        return MERGE_ID if self.merge_key else -1

    def mergeWith(self, other) -> bool:
        if not self.merge_key or getattr(other, "merge_key", "") != self.merge_key:
            return False
        self.after = other.after
        return True

    def redo(self):
        if self._first:          # zmiana już wykonana – tylko zapisujemy w historii
            self._first = False
            return
        self.doc.restore(self.after)

    def undo(self):
        self.doc.restore(self.before)


class SequenceDocument(QObject):
    changed = Signal()

    def __init__(self, seq: Sequence, pool: MediaPool, parent=None):
        super().__init__(parent)
        self.seq = seq
        self.pool = pool
        self.undo_stack = QUndoStack(self)
        self._pending: dict | None = None
        self._cache = StateCache()
        self._edits = 0
        self.auto_prune = True       # puste po zmianie ścieżki znikają same (decyzja użytkownika, etap 14)

    def state(self) -> dict:
        """Migawka bieżącego stanu (format ``Sequence.to_dict``; niezmienione klipy współdzielone)."""
        return self._cache.state(self.seq)

    def _apply(self, state: dict, header: bool = True) -> None:
        """Ustawia stan w tym samym obiekcie Sequence; klipy równe docelowym zostają tymi samymi obiektami."""
        seq = self.seq
        current = {c.uid: c for t in seq.tracks for c in t.clips}
        tracks = []
        for td in state.get("tracks", []):
            t = Track.from_dict(dict(td, clips=[]))
            for cd in td.get("clips", []):
                c = current.get(cd["uid"])
                if c is None or self._cache.clip_dict(seq.uid, c) is not cd:
                    c = Clip.from_dict(cd)
                t.clips.append(c)
            tracks.append(t)
        fresh = Sequence.from_dict(dict(state, tracks=[]))
        keys = ("name", "width", "height", "fps_num", "fps_den", "sample_rate", "markers", "origin",
                "script_styles", "done") if header \
            else ("markers",)
        for k in keys:
            setattr(seq, k, getattr(fresh, k))
        seq.tracks[:] = tracks

    def restore(self, state: dict) -> None:
        """Przywraca stan w tym samym obiekcie Sequence (widoki trzymają do niego referencję)."""
        self._apply(state)
        self.changed.emit()

    def edit(self, text: str, fn) -> object:
        """Wykonuje zmianę ``fn()`` i zapisuje ją w historii (gdy coś się zmieniło). Zwraca wynik ``fn``."""
        return self.edit_merge(text, "", fn)

    def edit_merge(self, text: str, key: str, fn) -> object:
        """Jak ``edit``, ale kolejne zmiany z tym samym ``key`` (np. strzałki w polu liczby) łączą się w jeden wpis."""
        before = self.state()
        result = fn()
        self._prune(before)
        after = self.state()
        if after != before:
            self.undo_stack.push(_Snapshot(self, before, after, text, key))
            diag.note("video", last_action=text)         # raport błędu: ostatnia zmiana na osi (etap 11)
            self._edits += 1
            if self._edits % 200 == 0:               # usunięte klipy nie muszą wisieć w pamięci podręcznej
                self._cache.prune(self.seq)
            self.changed.emit()
        return result

    # ---- przeciąganie: każdy ruch myszy liczy operację od stanu sprzed chwytu, całość = jeden wpis cofania
    def begin(self) -> None:
        self._pending = self.state()

    @property
    def dragging(self) -> bool:
        return self._pending is not None

    def preview(self, fn) -> object:
        """Cofa do stanu z ``begin()`` i wykonuje ``fn()`` (bez wpisu w historii)."""
        self._apply(self._pending, header=False)
        result = fn()
        self.changed.emit()
        return result

    def commit(self, text: str) -> bool:
        before, self._pending = self._pending, None
        if before is None:
            return False
        self._prune(before)
        after = self.state()
        if after == before:
            return False
        self.undo_stack.push(_Snapshot(self, before, after, text))
        diag.note("video", last_action=text)
        self.changed.emit()
        return True

    def _prune(self, before: dict) -> None:
        """Etap 14: ścieżka, która w tej zmianie straciła ostatni klip, znika (``edit.prune_emptied``)."""
        if self.auto_prune:
            had = {td["uid"] for td in before.get("tracks", []) if td.get("clips")}
            edit.prune_emptied(self.seq, had)

    def cancel(self) -> None:
        if self._pending is not None:
            state, self._pending = self._pending, None
            self.restore(state)

    def track(self, uid: str) -> Track | None:
        return next((t for t in self.seq.tracks if t.uid == uid), None)
