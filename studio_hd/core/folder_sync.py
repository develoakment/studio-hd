"""Foldery synchronizowane w bibliotece (etap 22) – logika bez Qt.

``scan(lib, folder)`` porównuje pliki folderu z assetami, których źródło (``Asset.src``) leży w tym folderze:
nowe pliki importuje, assety plików usuniętych z dysku usuwa, plik zmieniony (inna zawartość) podmienia na nowy
asset z tą samą nazwą, tagami i kolekcją. Plik „zajęty” (np. nagranie OBS w trakcie zapisu) jest pomijany do
następnego przebiegu. Pliki usunięte z biblioteki przez użytkownika są na liście ``excluded`` folderu i nie wracają.

Podfoldery (``recursive`` + ``nested``) są kolekcjami zagnieżdżonymi: plik ``Nagrania/Minecraft/Odc 1/a.mp4`` w folderze
o kolekcji „Nagrania” trafia do „Nagrania/Minecraft/Odc 1”. Skan poprawia kolekcję assetu, gdy ta leży w drzewie
kolekcji folderu, a nie zgadza się z podfolderem (np. folder z wersji bez podkolekcji); kolekcji spoza tego drzewa
(przeniesienie ręczne) nie rusza. Puste podkolekcje (podfolder usunięty z dysku) znikają.
"""
from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from studio_hd.core.assets_db import (COLL_SEP, FONT_EXT, IMAGE_EXT, MEDIA_EXT, AssetLibrary, SyncedFolder,
                                      in_collection, norm_path, stat_key)
from studio_hd.core.fonts import FontFormatError, woff_to_sfnt
from studio_hd.core.imaging import file_sha1
from studio_hd.video.media import file_signature

SUPPORTED_EXT = IMAGE_EXT | FONT_EXT | MEDIA_EXT
BUSY_S = 5.0                 # plik zmieniony przed chwilą jest pomijany (OBS zapisuje nagranie przez cały czas)
MAX_WATCH_DIRS = 2000        # więcej podfolderów – bez QFileSystemWatcher, samo odpytywanie


@dataclass
class SyncState:
    """Stan między przebiegami (w pamięci): ostatnio widziany rozmiar / czas plików i pliki do pominięcia
    (błąd importu, duplikat) – próbowane ponownie dopiero po zmianie pliku."""
    seen: dict[str, str] = field(default_factory=dict)
    ignored: dict[str, str] = field(default_factory=dict)


@dataclass
class SyncReport:
    folder: str
    added: list[int] = field(default_factory=list)
    removed: list[int] = field(default_factory=list)
    changed: list[int] = field(default_factory=list)       # id nowych assetów w miejsce zmienionych plików
    adopted: list[int] = field(default_factory=list)       # assety, które już były w bibliotece (przejęte)
    moved: list[int] = field(default_factory=list)         # assety przeniesione do podkolekcji swojego podfolderu
    skipped_busy: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    dirs: list[str] = field(default_factory=list)          # foldery do pilnowania (watcher)
    error: str = ""                                         # folder niedostępny – nic nie usuwamy
    cancelled: bool = False

    @property
    def busy(self) -> bool:
        return bool(self.skipped_busy)

    @property
    def changes(self) -> int:
        return len(self.added) + len(self.removed) + len(self.changed)


def source_key(path: Path) -> str:
    """Ta sama wartość, którą ``AssetLibrary.import_file`` zapisuje jako ``sha`` (porównanie zawartości)."""
    ext = path.suffix.lower()
    if ext in MEDIA_EXT:
        return file_signature(path)
    if ext == ".woff":
        try:
            payload, _ext = woff_to_sfnt(path.read_bytes())
        except FontFormatError:
            return ""
        return hashlib.sha1(payload).hexdigest()
    return file_sha1(str(path))


def collection_for(folder: SyncedFolder, path) -> str:
    """Kolekcja pliku folderu: kolekcja folderu, a dla pliku z podfolderu (``nested``) – jej podkolekcja."""
    root = folder.collection
    if not root or not (folder.recursive and folder.nested):
        return root
    try:
        rel = os.path.relpath(os.path.dirname(os.path.abspath(str(path))), os.path.abspath(folder.path))
    except ValueError:                               # inny dysk
        return root
    if rel in ("", os.curdir) or rel.startswith(os.pardir):
        return root
    parts = [p.replace(COLL_SEP, "-").strip() for p in Path(rel).parts]
    return COLL_SEP.join([root] + [p for p in parts if p])


def _fix_collection(lib: AssetLibrary, f: SyncedFolder, aid: int, current: str, expected: str,
                    rep: SyncReport) -> None:
    """Asset w drzewie kolekcji folderu, ale w innej podkolekcji niż jego podfolder – przenosimy (tylko z
    podkolekcjami według podfolderów; bez nich podkolekcje utworzone ręcznie zostają)."""
    if f.recursive and f.nested and expected != current and in_collection(current, f.collection):
        lib.update(aid, collection=expected)
        if expected:
            lib.create_collection(expected)
        rep.moved.append(aid)


def list_files(folder: SyncedFolder, skip: set[str] = frozenset(), cancel=None) -> tuple[list[Path], list[str]]:
    """Obsługiwane pliki folderu (posortowane) i lista folderów do pilnowania. ``skip`` – klucze ``norm_path``
    folderów pomijanych w całości (zagnieżdżone foldery synchronizowane, folder samej biblioteki)."""
    files: list[Path] = []
    dirs: list[str] = []
    for root, subdirs, names in os.walk(folder.path):
        if cancel is not None and cancel():
            break
        dirs.append(root)
        subdirs[:] = sorted(d for d in subdirs if not d.startswith(".")
                            and norm_path(os.path.join(root, d)) not in skip) if folder.recursive else []
        for n in names:
            if os.path.splitext(n)[1].lower() in SUPPORTED_EXT and not n.startswith("~$"):
                files.append(Path(root) / n)
    files.sort(key=lambda p: str(p).lower())
    return files, dirs


def _busy(p: Path, key: str, st: os.stat_result, state: SyncState, now: float, busy_s: float) -> bool:
    """Zajęty: zmieniony < ``busy_s`` temu albo inny rozmiar / czas niż przy poprzednim podejściu (plik rośnie –
    czas zapisu nie zawsze nadąża), albo nie da się go otworzyć."""
    sk = stat_key(st)
    prev = state.seen.get(key)
    state.seen[key] = sk
    if now - st.st_mtime < busy_s:
        return True
    if prev is not None and prev != sk:
        return True
    try:
        with open(p, "rb") as f:             # nagranie otwarte na wyłączność – jeszcze się zapisuje
            f.read(1)
    except OSError:
        return True
    return False


def scan(lib: AssetLibrary, folder: SyncedFolder | str, state: SyncState | None = None, now: float | None = None,
         busy_s: float = BUSY_S, cancel=None) -> SyncReport:
    """Jeden przebieg synchronizacji folderu (wątek tła: ``lib`` = ``AssetLibrary.clone()``)."""
    f = folder if isinstance(folder, SyncedFolder) else lib.synced_folder(folder)
    rep = SyncReport(str(getattr(f, "path", folder)))
    if f is None:
        rep.error = "Folder nie jest synchronizowany"
        return rep
    state = state if state is not None else SyncState()
    if not os.path.isdir(f.path):
        rep.error = "Folder jest niedostępny"         # odłączony dysk – assety zostają
        return rep
    now = time.time() if now is None else now
    folders = lib.synced_folders()
    me = norm_path(f.path)
    inner = me.rstrip(os.sep) + os.sep
    skip = {norm_path(o.path) for o in folders if norm_path(o.path).startswith(inner)}   # zagnieżdżone – osobno
    skip.add(norm_path(lib.root))
    files, rep.dirs = list_files(f, skip, cancel)
    tracked = {norm_path(a.src): a for a in lib.folder_assets(f)}
    excluded = set(f.excluded)
    present: set[str] = set()
    claimed: set[int] = set()                        # assety, które w tym przebiegu dostały plik
    for p in files:
        if cancel is not None and cancel():
            rep.cancelled = True
            break
        key = norm_path(p)
        present.add(key)
        if key in excluded:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        sk = stat_key(st)
        a = tracked.get(key)
        coll = collection_for(f, p)
        if a is not None and a.src_stat == sk:
            claimed.add(a.id)
            _fix_collection(lib, f, a.id, a.collection, coll, rep)
            continue
        if state.ignored.get(key) == sk:
            continue
        if _busy(p, key, st, state, now, busy_s):
            rep.skipped_busy.append(str(p))
            continue
        if a is not None:
            claimed.add(a.id)
            try:
                same = source_key(p) == lib.db.execute("SELECT sha FROM assets WHERE id=?", (a.id,)).fetchone()[0]
            except OSError:
                rep.skipped_busy.append(str(p))
                continue
            if same:                                 # tylko dotknięty (np. skopiowany na nowo) – ta sama zawartość
                lib.set_source(a.id, str(p), sk)
                _fix_collection(lib, f, a.id, a.collection, coll, rep)
                continue
            lib.delete(a.id, exclude=False)          # zmieniona zawartość – nowy asset z tymi samymi danymi
        r = lib.import_file(str(p), collection=coll, src=str(p))
        if r.status == "added" and a is not None:
            keep = coll if f.recursive and f.nested and in_collection(a.collection, f.collection) else a.collection
            lib.update(r.aid, name=a.name, tags=a.tags, favorite=a.favorite, collection=keep)
            rep.changed.append(r.aid)
            claimed.add(r.aid)
        elif r.status == "added":
            rep.added.append(r.aid)
            claimed.add(r.aid)
        elif r.status == "exists":
            old = lib.get(r.aid)
            if old is not None and (not old.src or norm_path(old.src) == key or not os.path.exists(old.src)):
                lib.set_source(old.id, str(p), sk)   # był już w bibliotece (import ręczny, przeniesiony plik)
                if coll and not old.collection:
                    lib.update(old.id, collection=coll)
                    lib.create_collection(coll)
                else:
                    _fix_collection(lib, f, old.id, old.collection, coll, rep)
                rep.adopted.append(old.id)
                claimed.add(old.id)
            else:
                state.ignored[key] = sk              # ten sam plik drugi raz w folderze – jeden asset wystarczy
        else:
            state.ignored[key] = sk
            rep.failed.append((str(p), r.reason))
    if not rep.cancelled:
        for key, a in tracked.items():
            if key in present or a.id in claimed or os.path.exists(a.src):
                continue
            lib.delete(a.id, exclude=False)
            rep.removed.append(a.id)
            state.seen.pop(key, None)
        if f.collection and f.recursive and f.nested:
            lib.prune_collections(f.collection)      # podfolder usunięty z dysku – jego podkolekcja też
        # wykluczenia plików, których już nie ma, są niepotrzebne
        lib.set_folder_scanned(f.path, time.time(), [k for k in f.excluded if k in present])
    return rep
