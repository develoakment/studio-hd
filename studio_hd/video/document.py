"""Edytowana sekwencja z historią cofania (QUndoStack, migawki jak w ArtboardScene)."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from studio_hd.video.timeline import MediaPool, Sequence, Track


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

    def restore(self, state: dict) -> None:
        """Przywraca stan w tym samym obiekcie Sequence (widoki trzymają do niego referencję)."""
        fresh = Sequence.from_dict(state)
        for k in ("name", "width", "height", "fps_num", "fps_den", "sample_rate", "markers", "origin"):
            setattr(self.seq, k, getattr(fresh, k))
        self.seq.tracks[:] = fresh.tracks
        self.changed.emit()

    def edit(self, text: str, fn) -> object:
        """Wykonuje zmianę ``fn()`` i zapisuje ją w historii (gdy coś się zmieniło). Zwraca wynik ``fn``."""
        before = self.seq.to_dict()
        result = fn()
        after = self.seq.to_dict()
        if after != before:
            self.undo_stack.push(_Snapshot(self, before, after, text))
            self.changed.emit()
        return result

    def edit_merge(self, text: str, key: str, fn) -> object:
        """Jak ``edit``, ale kolejne zmiany z tym samym ``key`` (np. strzałki w polu liczby) łączą się w jeden wpis."""
        before = self.seq.to_dict()
        result = fn()
        after = self.seq.to_dict()
        if after != before:
            self.undo_stack.push(_Snapshot(self, before, after, text, key))
            self.changed.emit()
        return result

    # ---- przeciąganie: każdy ruch myszy liczy operację od stanu sprzed chwytu, całość = jeden wpis cofania
    def begin(self) -> None:
        self._pending = self.seq.to_dict()

    @property
    def dragging(self) -> bool:
        return self._pending is not None

    def preview(self, fn) -> object:
        """Cofa do stanu z ``begin()`` i wykonuje ``fn()`` (bez wpisu w historii)."""
        state = self._pending
        fresh = Sequence.from_dict(state)
        self.seq.tracks[:] = fresh.tracks
        self.seq.markers[:] = fresh.markers
        result = fn()
        self.changed.emit()
        return result

    def commit(self, text: str) -> bool:
        before, self._pending = self._pending, None
        if before is None:
            return False
        after = self.seq.to_dict()
        if after == before:
            return False
        self.undo_stack.push(_Snapshot(self, before, after, text))
        self.changed.emit()
        return True

    def cancel(self) -> None:
        if self._pending is not None:
            state, self._pending = self._pending, None
            self.restore(state)

    def track(self, uid: str) -> Track | None:
        return next((t for t in self.seq.tracks if t.uid == uid), None)
