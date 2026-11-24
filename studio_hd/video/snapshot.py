"""Tanie migawki sekwencji (etap 9): cofanie różnicowe i kopie dla wątków podglądu / eksportu.

``StateCache.state(seq)`` daje słownik w formacie ``Sequence.to_dict()``, ale słowniki klipów, które się nie
zmieniły od poprzedniej migawki, są **te same obiekty** (porównanie wartości zamiast kopiowania). Dzięki temu:

- migawka 20-minutowego filmu z ~1200 klipami kosztuje ułamek pełnego ``to_dict`` (kopiowane są tylko zmienione
  klipy), a porównanie przed/po jest prawie darmowe (listy porównują najpierw tożsamość elementów);
- historia cofania współdzieli niezmienione klipy – 200 edycji to nie 200 pełnych kopii projektu.

Słowników z migawki nikt nie zmienia (``Clip.from_dict`` kopiuje ``props``), więc współdzielenie jest bezpieczne.

``Freezer.freeze(seq, pool)`` – niezależna kopia sekwencji dla innego wątku („zamrożona”: ``frozen=True``, z
indeksem czasu ścieżek i kopiami sekwencji zagnieżdżonych w ``nested``). Klipy niezmienione od poprzedniego
zamrożenia są tymi samymi obiektami ``Clip`` (wątki ich nie zmieniają).
"""
from __future__ import annotations

from studio_hd.video.timeline import MAX_NEST_DEPTH, Clip, MediaPool, Sequence, Track, jcopy


class StateCache:
    """Migawki stanu z współdzieleniem niezmienionych klipów (klucz: uid sekwencji + uid klipu)."""

    def __init__(self):
        self._clips: dict[tuple[str, str], dict] = {}

    def clip_dict(self, seq_uid: str, c: Clip) -> dict:
        key = (seq_uid, c.uid)
        d = self._clips.get(key)
        # porównanie wartości w C (szybkie); 1 == 1.0 == True – taka różnica typu nie zmienia działania programu
        if d is not None and d["start"] == c.start and d["src_in"] == c.src_in and d["src_out"] == c.src_out \
                and d["media"] == c.media and d["stream"] == c.stream and d["link"] == c.link \
                and d["name"] == c.name and d["enabled"] == c.enabled and d["props"] == c.props:
            return d
        d = c.to_dict()
        self._clips[key] = d
        return d

    def state(self, seq: Sequence) -> dict:
        d = seq.header_dict()
        for t in seq.tracks:
            d["tracks"].append({"uid": t.uid, "kind": t.kind, "name": t.name, "muted": t.muted, "locked": t.locked,
                                "hidden": t.hidden, "voice": t.voice, "music": t.music, "solo": t.solo,
                                "volume": t.volume,
                                "clips": [self.clip_dict(seq.uid, c) for c in sorted(t.clips, key=lambda c: c.start)]})
        return d

    def forget(self, seq_uid: str | None = None) -> None:
        if seq_uid is None:
            self._clips.clear()
        else:
            self._clips = {k: v for k, v in self._clips.items() if k[0] != seq_uid}

    def prune(self, seq: Sequence) -> None:
        """Usuwa z pamięci podręcznej klipy, których już nie ma w sekwencji (po wielu edycjach)."""
        alive = {(seq.uid, c.uid) for t in seq.tracks for c in t.clips}
        self._clips = {k: v for k, v in self._clips.items() if k[0] != seq.uid or k in alive}


class Freezer:
    """Kopie sekwencji dla wątków (podgląd, eksport) – tanie przy kolejnych edycjach."""

    def __init__(self):
        self.cache = StateCache()
        self._objs: dict[int, tuple[dict, Clip]] = {}

    def _clip(self, d: dict, used: dict) -> Clip:
        hit = self._objs.get(id(d))
        c = hit[1] if hit is not None and hit[0] is d else Clip.from_dict(d)
        used[id(d)] = (d, c)
        return c

    def _seq(self, seq: Sequence, used: dict) -> Sequence:
        st = self.cache.state(seq)
        out = Sequence.from_dict(dict(st, tracks=[]))
        for td in st["tracks"]:
            t = Track.from_dict(dict(td, clips=[]))
            t.clips = [self._clip(cd, used) for cd in td["clips"]]
            t.frozen = True
            out.tracks.append(t)
        out.frozen = True
        return out

    def freeze(self, seq: Sequence, pool: MediaPool | None = None) -> Sequence:
        used: dict = {}
        out = self._seq(seq, used)
        nested: dict[str, Sequence] = {}
        todo = [(seq, 0)]
        while todo:                                   # sekwencje zagnieżdżone (domknięcie, bez cykli)
            s, depth = todo.pop()
            if depth >= MAX_NEST_DEPTH:
                continue
            for uid in s.nested_uids():
                if uid in nested or uid == seq.uid or pool is None:
                    continue
                src = pool.find_sequence(uid)
                if src is None:
                    continue
                nested[uid] = self._seq(src, used)
                todo.append((src, depth + 1))
        out.nested = nested
        for s in nested.values():
            s.nested = nested
        self._objs = used
        return out


def freeze(seq: Sequence, pool: MediaPool | None = None) -> Sequence:
    """Jednorazowa kopia zamrożona (eksport)."""
    if seq.frozen:
        return seq
    return Freezer().freeze(seq, pool)


__all__ = ["StateCache", "Freezer", "freeze", "jcopy"]
