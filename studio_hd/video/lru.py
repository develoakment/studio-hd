"""Pamięć podręczna LRU z limitem liczby pozycji i bajtów (klatki, obrazy elementów) – długie filmy (etap 9)."""
from __future__ import annotations

from collections import OrderedDict

MB = 1024 * 1024


def nbytes(v) -> int:
    """Rozmiar wartości: tablica numpy, QImage albo krotka (obraz, …)."""
    if isinstance(v, tuple) and v:
        v = v[0]
    n = getattr(v, "nbytes", None)
    if n is not None:
        return int(n)
    size = getattr(v, "sizeInBytes", None)
    return int(size()) if size is not None else 0


class LRU:
    """Najdawniej użyte pozycje wypadają po przekroczeniu ``items`` albo ``mb`` (zawsze zostaje co najmniej jedna)."""

    def __init__(self, items: int, mb: float):
        self.items = items
        self.limit = int(mb * MB)
        self.bytes = 0
        self._d: OrderedDict = OrderedDict()

    def get(self, key):
        hit = self._d.get(key)
        if hit is None:
            return None
        self._d.move_to_end(key)
        return hit[0]

    def put(self, key, value) -> None:
        old = self._d.pop(key, None)
        if old is not None:
            self.bytes -= old[1]
        size = nbytes(value)
        self._d[key] = (value, size)
        self.bytes += size
        while len(self._d) > 1 and (len(self._d) > self.items or self.bytes > self.limit):
            _k, (_v, s) = self._d.popitem(last=False)
            self.bytes -= s

    def clear(self) -> None:
        self._d.clear()
        self.bytes = 0

    def __contains__(self, key) -> bool:
        return key in self._d

    def __len__(self) -> int:
        return len(self._d)
