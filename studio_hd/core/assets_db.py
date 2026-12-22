"""Biblioteka assetów: indeks SQLite, kopie plików, miniatury, tagi, wyszukiwanie."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

from studio_hd.core.filters import dominant_color, hex_distance
from studio_hd.core.fonts import FONT_EXT, UNSUPPORTED_FONTS, FontFormatError, check_font_path, woff_to_sfnt
from studio_hd.core.imaging import file_sha1
from studio_hd.paths import library_dir, thumbs_dir
from studio_hd.video.media import AUDIO_EXT, MEDIA_EXT, MediaCache, MediaError, file_signature, media_kind

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}

KINDS = {
    "image": "Zdjęcia",
    "cutout": "Wycięte (PNG)",
    "background": "Tła",
    "icon": "Ikony / naklejki",
    "font": "Czcionki",
    "palette": "Palety kolorów",
    "textstyle": "Style tekstu",
    "element": "Elementy / grupy",
    "video": "Wideo",
    "audio": "Audio",
    "music": "Muzyka",
    "sfx": "Efekty dźwiękowe",
}
# typy, które nie są pojedynczym plikiem obrazu (nie można ich zmienić na „zdjęcie” itp.)
DATA_KINDS = ("palette", "textstyle", "font", "element")
MEDIA_KINDS = ("video", "audio", "music", "sfx")
AUDIO_KINDS = ("audio", "music", "sfx")
IMAGE_KINDS = ("image", "cutout", "background", "icon")
# Audio do tej wielkości kopiujemy do biblioteki (jak obrazy); wideo i większe pliki są linkowane w miejscu.
AUDIO_COPY_MAX = 200 * 1024 * 1024
SFX_PACK_VERSION = "1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    path TEXT,
    kind TEXT NOT NULL,
    w INTEGER DEFAULT 0,
    h INTEGER DEFAULT 0,
    tags TEXT DEFAULT ',',
    favorite INTEGER DEFAULT 0,
    color TEXT DEFAULT '',
    collection TEXT DEFAULT '',
    sha TEXT DEFAULT '',
    data TEXT DEFAULT '',
    added REAL
);
CREATE INDEX IF NOT EXISTS idx_assets_kind ON assets(kind);
CREATE INDEX IF NOT EXISTS idx_assets_sha ON assets(sha);
CREATE TABLE IF NOT EXISTS collections (
    name TEXT PRIMARY KEY,
    created REAL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS synced_folders (
    path TEXT PRIMARY KEY,
    collection TEXT DEFAULT '',
    recursive INTEGER DEFAULT 1,
    nested INTEGER DEFAULT 1,
    added REAL,
    last_scan REAL DEFAULT 0,
    excluded TEXT DEFAULT '[]'
);
"""
# etap 22: źródło assetu na dysku (także dla kopiowanych obrazów / audio) i „rozmiar:mtime_ns” w chwili importu
SCHEMA_VERSION = "2"
_NEW_COLUMNS = (("src", "TEXT DEFAULT ''"), ("src_stat", "TEXT DEFAULT ''"))
# podfoldery folderu synchronizowanego jako kolekcje zagnieżdżone („Kolekcja/Podfolder/…”)
_NEW_FOLDER_COLUMNS = (("nested", "INTEGER DEFAULT 1"),)

# Kolekcje zagnieżdżone: nazwa z ukośnikami – „Gry/Minecraft/Odcinek 1”. Kolekcja nadrzędna pokazuje też assety
# podkolekcji; kolekcje pośrednie („Gry”) istnieją, nawet gdy nie mają własnych assetów.
COLL_SEP = "/"


def norm_collection(name: str) -> str:
    """„ Gry / Minecraft/ ” → „Gry/Minecraft” (bez pustych członów i spacji wokół ukośników)."""
    return COLL_SEP.join(p.strip() for p in (name or "").split(COLL_SEP) if p.strip())


def coll_parent(name: str) -> str:
    return name.rpartition(COLL_SEP)[0]


def coll_leaf(name: str) -> str:
    return name.rpartition(COLL_SEP)[2]


def coll_depth(name: str) -> int:
    return name.count(COLL_SEP)


def coll_ancestors(name: str) -> list[str]:
    """„A/B/C” → [„A”, „A/B”]."""
    parts = name.split(COLL_SEP)
    return [COLL_SEP.join(parts[:i]) for i in range(1, len(parts))]


def in_collection(name: str, root: str) -> bool:
    """Czy kolekcja ``name`` to ``root`` albo jej podkolekcja (dowolnie głęboko)."""
    return bool(root) and (name == root or name.startswith(root + COLL_SEP))


def coll_sort_key(name: str) -> tuple:
    """Podkolekcje zaraz pod kolekcją nadrzędną, alfabetycznie na każdym poziomie."""
    return tuple(p.lower() for p in name.split(COLL_SEP))


def collection_folder(synced: dict[str, str], name: str) -> str | None:
    """Folder synchronizowany kolekcji ``name`` (także podkolekcji – podfolderu) według ``synced_collections()``."""
    for c in [name] + coll_ancestors(name)[::-1]:
        if c in synced:
            return synced[c]
    return None


def norm_path(p) -> str:
    """Klucz ścieżki do porównań (Windows: bez wielkości liter, ukośniki jednolite)."""
    return os.path.normcase(os.path.normpath(os.path.abspath(str(p))))


def stat_key(st: os.stat_result) -> str:
    return f"{st.st_size}:{st.st_mtime_ns}"


@dataclass
class SyncedFolder:
    """Folder synchronizowany (etap 22): nowe pliki dochodzą do biblioteki same, usunięte z dysku znikają."""
    path: str
    collection: str = ""
    recursive: bool = True
    added: float = 0.0
    last_scan: float = 0.0
    excluded: list[str] = field(default_factory=list)   # klucze ``norm_path`` plików usuniętych przez użytkownika
    nested: bool = True             # podfoldery jako podkolekcje („Kolekcja/Podfolder”); działa z ``recursive``

    @property
    def name(self) -> str:
        return Path(self.path).name or self.path

    def contains(self, path) -> bool:
        """Czy plik należy do zakresu folderu (bez podfolderów – tylko pliki leżące bezpośrednio w nim)."""
        root, key = norm_path(self.path), norm_path(path)
        if not key.startswith(root.rstrip(os.sep) + os.sep):
            return False
        return self.recursive or os.path.dirname(key) == root


@dataclass
class ImportResult:
    path: str
    status: str            # "added" | "exists" | "failed"
    aid: int | None = None
    reason: str = ""


@dataclass
class Asset:
    id: int
    name: str
    path: str
    kind: str
    w: int
    h: int
    tags: list[str] = field(default_factory=list)
    favorite: bool = False
    color: str = ""
    collection: str = ""
    data: str = ""
    added: float = 0.0
    src: str = ""                  # etap 22: plik źródłowy na dysku ('' – nieznany, np. obraz ze schowka)
    src_stat: str = ""

    @property
    def json(self):
        try:
            return json.loads(self.data) if self.data else None
        except ValueError:
            return None

    @property
    def is_media(self) -> bool:
        return self.kind in MEDIA_KINDS

    @property
    def linked(self) -> bool:
        """Plik leży poza biblioteką (np. nagranie z OBS) – biblioteka tylko go wskazuje."""
        return bool((self.json or {}).get("linked"))

    @property
    def missing(self) -> bool:
        return bool(self.path) and not Path(self.path).is_file()

    @property
    def media_info(self):
        from studio_hd.video.media import MediaInfo
        d = (self.json or {}).get("media")
        return MediaInfo.from_dict(d) if d else None

    @property
    def signature(self) -> str:
        return (self.json or {}).get("signature", "")


def _row_to_asset(r: sqlite3.Row) -> Asset:
    keys = r.keys()
    return Asset(r["id"], r["name"], r["path"] or "", r["kind"], r["w"] or 0, r["h"] or 0,
                 [t for t in (r["tags"] or "").split(",") if t], bool(r["favorite"]), r["color"] or "",
                 r["collection"] or "", r["data"] or "", r["added"] or 0,
                 (r["src"] or "") if "src" in keys else "", (r["src_stat"] or "") if "src_stat" in keys else "")


def _row_to_folder(r: sqlite3.Row) -> SyncedFolder:
    try:
        excl = [str(x) for x in json.loads(r["excluded"] or "[]")]
    except ValueError:
        excl = []
    nested = bool(r["nested"]) if "nested" in r.keys() and r["nested"] is not None else True
    return SyncedFolder(r["path"], r["collection"] or "", bool(r["recursive"]), r["added"] or 0.0,
                        r["last_scan"] or 0.0, excl, nested)


def _norm_tags(tags) -> str:
    clean = sorted({t.strip().lower() for t in tags if t and t.strip()})
    return "," + ",".join(clean) + ("," if clean else "")


class AssetLibrary:
    def __init__(self, root: Path | None = None, thumbs: Path | None = None, timeout: float = 5.0):
        self.root = Path(root) if root else library_dir()
        self.files = self.root / "files"
        self.thumbs = Path(thumbs) if thumbs else self.root / "thumbs" if root else thumbs_dir()
        self.files.mkdir(parents=True, exist_ok=True)
        self.thumbs.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.root / "library.db"), timeout=timeout)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._migrate()
        self.db.commit()
        self._listeners: list = []

    def clone(self, timeout: float = 30.0) -> "AssetLibrary":
        """Drugie połączenie z tą samą biblioteką – dla wątku tła (połączenia SQLite nie przechodzą między wątkami).
        Zmiany z klonu widać w oryginale; widoki odświeża ``notify()`` wołane w wątku GUI."""
        return AssetLibrary(self.root, self.thumbs, timeout=timeout)

    def _migrate(self) -> None:
        """Etap 22: kolumny ``src`` / ``src_stat``; linkowane nagrania dostają ``src = path``."""
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(assets)")}
        for name, decl in _NEW_COLUMNS:
            if name not in cols:
                self.db.execute(f"ALTER TABLE assets ADD COLUMN {name} {decl}")
        fcols = {r[1] for r in self.db.execute("PRAGMA table_info(synced_folders)")}
        for name, decl in _NEW_FOLDER_COLUMNS:
            if name not in fcols:
                self.db.execute(f"ALTER TABLE synced_folders ADD COLUMN {name} {decl}")
        if self.meta("schema") != SCHEMA_VERSION:
            rows = self.db.execute("SELECT id, path, data FROM assets WHERE (src IS NULL OR src = '') "
                                   "AND path != '' AND data LIKE '%linked%'").fetchall()
            for r in rows:
                try:
                    linked = bool(json.loads(r["data"] or "{}").get("linked"))
                except ValueError:
                    linked = False
                if linked:
                    self.db.execute("UPDATE assets SET src=? WHERE id=?", (r["path"], r["id"]))
            self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('schema', ?)", (SCHEMA_VERSION,))

    def close(self):
        self.db.close()

    def notify(self) -> None:
        """Powiadamia widoki o zmianach zrobionych przez inne połączenie (``clone`` w wątku tła)."""
        self._commit()

    # ------------------------------------------------------------ powiadomienia o zmianach
    def subscribe(self, fn) -> None:
        """``fn()`` po każdej zmianie zawartości (import, usunięcie, nazwa, kolekcje…) – widoki biblioteki
        w Grafice i Wideo odświeżają się nawzajem (etap 15)."""
        if fn not in self._listeners:
            self._listeners.append(fn)

    def unsubscribe(self, fn) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    def _commit(self) -> None:
        self.db.commit()
        for fn in list(self._listeners):
            try:
                fn()
            except RuntimeError:            # widżet już usunięty przez Qt
                self.unsubscribe(fn)

    # ------------------------------------------------------------ add
    @staticmethod
    def guess_kind(path: Path, img: Image.Image | None) -> str:
        ext = path.suffix.lower()
        if ext in FONT_EXT:
            return "font"
        if img is not None:
            if img.mode in ("RGBA", "LA", "P"):
                a = img.convert("RGBA").getchannel("A")
                lo, _hi = a.getextrema()
                if lo < 250:
                    small = max(img.size) <= 512
                    return "icon" if small else "cutout"
            if img.width >= 1200 and img.width / max(1, img.height) > 1.3:
                return "background"
        return "image"

    def add_file(self, path: str, kind: str | None = None, tags=(), name: str | None = None,
                 collection: str = "", src: str | None = None) -> int | None:
        return self.import_file(path, kind, tags, name, collection, src=src).aid

    def import_file(self, path: str, kind: str | None = None, tags=(), name: str | None = None,
                    collection: str = "", src: str | None = None) -> ImportResult:
        """Kopiuje plik do biblioteki. Zwraca wynik z powodem ewentualnego odrzucenia.

        ``src`` (etap 22) – plik źródłowy zapisywany przy nowym assecie: ``None`` = sam ``path``, ``""`` = brak
        (plik tymczasowy, np. obraz ze schowka)."""
        file = Path(path)
        if not file.is_file():
            return ImportResult(str(file), "failed", reason="Plik nie istnieje")
        if src is None:
            src = str(file.resolve())
        try:
            sstat = stat_key(file.stat()) if src else ""
        except OSError:
            sstat = ""
        r = self._import(file, kind, tags, name, collection, (src, sstat))
        if r.status == "exists" and r.aid is not None and src:
            a = self.get(r.aid)                      # stare źródło zniknęło (plik przeniesiony) – bierzemy nowe
            if a is not None and a.src and not Path(a.src).exists():
                self.set_source(r.aid, src, sstat)
        return r

    def _import(self, src: Path, kind, tags, name, collection, source=("", "")) -> ImportResult:
        """``source`` = (src, src_stat) zapisywane w tym samym INSERT – drugie połączenie (wątek synchronizacji)
        nigdy nie widzi nowego assetu bez źródła."""
        ext = src.suffix.lower()
        if ext in UNSUPPORTED_FONTS:
            return ImportResult(str(src), "failed", reason=UNSUPPORTED_FONTS[ext])
        if ext in MEDIA_EXT:
            return self._import_media(src, kind, tags, name, collection, source)
        if ext not in IMAGE_EXT | FONT_EXT:
            return ImportResult(str(src), "failed", reason="Nieobsługiwany format pliku")
        payload: bytes | None = None
        if ext == ".woff":
            try:
                payload, ext = woff_to_sfnt(src.read_bytes())
            except (FontFormatError, OSError) as e:
                return ImportResult(str(src), "failed", reason=f"WOFF: {e}")
            sha = hashlib.sha1(payload).hexdigest()
        else:
            sha = file_sha1(str(src))
        existing = self.db.execute("SELECT id FROM assets WHERE sha=?", (sha,)).fetchone()
        if existing:
            a = self.get(existing["id"])
            changes = {}
            if tags:
                changes["tags"] = list(a.tags) + list(tags)
            if collection and not a.collection:
                changes["collection"] = collection
            if changes:
                self.update(existing["id"], **changes)
            return ImportResult(str(src), "exists", existing["id"])
        dest = self.files / f"{sha}{ext}"
        if not dest.exists():
            if payload is not None:
                dest.write_bytes(payload)
            else:
                shutil.copy2(src, dest)
        img = None
        w = h = 0
        color = ""
        if ext in IMAGE_EXT:
            try:
                img = Image.open(dest)
                img = ImageOps.exif_transpose(img)
                w, h = img.size
                color = dominant_color(img)
            except Exception as e:
                return ImportResult(str(src), "failed", reason="Nie można odczytać obrazu")
        elif check_font_path(dest):
            return ImportResult(str(src), "failed", reason=check_font_path(dest))
        kind = kind or self.guess_kind(src, img)
        cur = self.db.execute(
            "INSERT INTO assets(name, path, kind, w, h, tags, color, collection, sha, added, src, src_stat) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (name or src.stem, str(dest), kind, w, h, _norm_tags(tags), color, collection, sha, time.time()) + tuple(source))
        self._commit()
        aid = cur.lastrowid
        if img is not None:
            self._make_thumb(aid, img)
        if collection:
            self.create_collection(collection)
        return ImportResult(str(src), "added", aid)

    def _import_media(self, src: Path, kind: str | None, tags, name: str | None, collection: str,
                      source=("", "")) -> ImportResult:
        """Wideo/audio: analiza PyAV, miniatura z klatki (wideo) lub fali dźwięku (audio).

        Wideo jest linkowane (nagranie 2 h to kilka GB), audio do AUDIO_COPY_MAX kopiowane do biblioteki.
        Duplikaty wykrywa szybka sygnatura (rozmiar + początek i koniec pliku).
        """
        try:
            sig = file_signature(src)
        except OSError as e:
            return ImportResult(str(src), "failed", reason=f"Nie można odczytać pliku ({e.strerror or e})")
        existing = self.db.execute("SELECT id FROM assets WHERE sha=?", (sig,)).fetchone()
        if existing:
            a = self.get(existing["id"])
            if a.missing and a.linked:          # ten sam plik w nowym miejscu – poprawiamy link
                self.db.execute("UPDATE assets SET path=? WHERE id=?", (str(src.resolve()), a.id))
                self._commit()
            changes = {}
            if tags:
                changes["tags"] = list(a.tags) + list(tags)
            if collection and not a.collection:
                changes["collection"] = collection
            if changes:
                self.update(a.id, **changes)
            return ImportResult(str(src), "exists", a.id)
        cache = MediaCache(sig)
        try:
            info = cache.info(src)
        except MediaError as e:
            return ImportResult(str(src), "failed", reason=str(e))
        except Exception:  # noqa: BLE001 – uszkodzony plik może rzucić czymkolwiek z FFmpeg
            return ImportResult(str(src), "failed", reason="Nie można odczytać pliku multimedialnego")
        copy = (not info.has_video and src.suffix.lower() in AUDIO_EXT
                and src.stat().st_size <= AUDIO_COPY_MAX)
        if copy:
            dest = self.files / f"{sig}{src.suffix.lower()}"
            if not dest.exists():
                shutil.copy2(src, dest)
            info.path = str(dest)
        else:
            dest = src.resolve()
        kind = kind if kind in MEDIA_KINDS else media_kind(info)
        w, h = info.display_size
        data = {"media": info.to_dict(), "signature": sig, "linked": not copy}
        cur = self.db.execute(
            "INSERT INTO assets(name, path, kind, w, h, tags, collection, sha, data, added, src, src_stat) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (name or src.stem, str(dest), kind, w, h, _norm_tags(tags), collection, sig,
             json.dumps(data, ensure_ascii=False), time.time()) + tuple(source))
        self._commit()
        aid = cur.lastrowid
        try:
            self._make_thumb(aid, Image.open(cache.poster(dest, info)))
        except Exception:  # noqa: BLE001 – brak miniatury nie blokuje importu
            pass
        if collection:
            self.create_collection(collection)
        return ImportResult(str(src), "added", aid)

    def relink_media(self, aid: int, new_path: str, force: bool = False) -> bool:
        """Nowe położenie linkowanego pliku. False, gdy to inny plik (inna sygnatura), chyba że ``force``."""
        a = self.get(aid)
        if not a or not a.is_media:
            return False
        p = Path(new_path).resolve()
        sig = file_signature(p)
        if sig != a.signature and not force:
            return False
        data = a.json or {}
        if sig != a.signature:
            data.update(media=MediaCache(sig).info(p).to_dict(), signature=sig)
            self.db.execute("UPDATE assets SET sha=? WHERE id=?", (sig, aid))
            (self.thumbs / f"{aid}.png").unlink(missing_ok=True)
        self.db.execute("UPDATE assets SET path=?, data=? WHERE id=?", (str(p), json.dumps(data, ensure_ascii=False), aid))
        self._commit()
        return True

    def meta(self, key: str, default: str = "") -> str:
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else default

    def set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))
        self.db.commit()

    def seed_sfx_pack(self, folder: Path, collection: str = "Studio-HD – efekty dźwiękowe") -> int:
        """Dodaje wbudowany pakiet efektów dźwiękowych – raz na wersję pakietu, więc usunięte nie wracają."""
        if self.meta("sfx_pack") == SFX_PACK_VERSION or not folder.is_dir():
            return 0
        added = 0
        for f in sorted(folder.glob("*.wav")):
            r = self.import_file(str(f), kind="sfx", tags=["sfx", "studio-hd"], name=f.stem.replace("_", " "),
                                 collection=collection)
            added += r.status == "added"
        self.set_meta("sfx_pack", SFX_PACK_VERSION)
        return added

    def add_image(self, img: Image.Image, name: str, kind: str = "cutout", tags=(), collection: str = "") -> int:
        tmp = self.files / f"_tmp_{time.time_ns()}.png"
        img.save(tmp, "PNG")
        aid = self.add_file(str(tmp), kind=kind, tags=tags, name=name, collection=collection, src="")
        tmp.unlink(missing_ok=True)
        return aid

    def store_file(self, path: str) -> str | None:
        """Kopiuje plik do biblioteki (bez tworzenia assetu) i zwraca ścieżkę kopii."""
        src = Path(path)
        if not src.is_file():
            return None
        if src.parent.resolve() == self.files.resolve():
            return str(src)
        dest = self.files / f"{file_sha1(str(src))}{src.suffix.lower()}"
        if not dest.exists():
            shutil.copy2(src, dest)
        return str(dest)

    def add_element(self, name: str, data: dict, thumb: Image.Image | None = None, tags=(),
                    collection: str = "") -> int:
        """Zapisuje zestaw obiektów z płótna (np. grupę) jako asset typu „element”."""
        cur = self.db.execute(
            "INSERT INTO assets(name, path, kind, w, h, tags, collection, data, added) VALUES (?,?,?,?,?,?,?,?,?)",
            (name, "", "element", int(data.get("w", 0)), int(data.get("h", 0)), _norm_tags(tags), collection,
             json.dumps(data, ensure_ascii=False), time.time()))
        self._commit()
        aid = cur.lastrowid
        if thumb is not None:
            self._make_thumb(aid, thumb)
            try:
                self.update(aid, color=dominant_color(thumb.convert("RGB")))
            except Exception:
                pass
        if collection:
            self.create_collection(collection)
        return aid

    def add_data(self, name: str, kind: str, data, tags=()) -> int:
        cur = self.db.execute("INSERT INTO assets(name, path, kind, tags, data, added) VALUES (?,?,?,?,?,?)",
                              (name, "", kind, _norm_tags(tags), json.dumps(data, ensure_ascii=False), time.time()))
        self._commit()
        return cur.lastrowid

    def _make_thumb(self, aid: int, img: Image.Image) -> None:
        t = img.convert("RGBA")
        t.thumbnail((256, 256), Image.Resampling.LANCZOS)
        # przez plik tymczasowy: miniaturę mogą naraz liczyć dwa wątki tła (dwa widoki biblioteki), a trzeci
        # nie może wczytać pliku zapisanego do połowy
        dst = self.thumbs / f"{aid}.png"
        tmp = self.thumbs / f"{aid}.{os.getpid()}.{time.perf_counter_ns()}.tmp"
        try:
            t.save(tmp, "PNG")
            os.replace(tmp, dst)
        finally:
            tmp.unlink(missing_ok=True)

    def thumb_path(self, aid: int) -> str | None:
        p = self.thumbs / f"{aid}.png"
        if p.exists():
            return str(p)
        return self.thumb_file(self.get(aid))

    def thumb_file(self, a: Asset | None) -> str | None:
        """Ścieżka miniatury assetu – brakującą tworzy z pliku (obraz, klatka wideo). Nie używa bazy danych,
        więc można ją wołać w wątku tła (kafelki biblioteki liczą miniatury poza wątkiem GUI)."""
        if a is None:
            return None
        p = self.thumbs / f"{a.id}.png"
        if p.exists():
            return str(p)
        if a.path and Path(a.path).suffix.lower() in IMAGE_EXT and Path(a.path).exists():
            try:
                with Image.open(a.path) as im:
                    self._make_thumb(a.id, im)
                return str(p)
            except Exception:
                return None
        if a.is_media and a.signature and not a.missing:
            try:
                with Image.open(MediaCache(a.signature).poster(a.path)) as im:
                    self._make_thumb(a.id, im)
                return str(p)
            except Exception:  # noqa: BLE001
                return None
        return None

    # ------------------------------------------------------------ query
    def get(self, aid: int) -> Asset | None:
        r = self.db.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()
        return _row_to_asset(r) if r else None

    def search(self, text: str = "", kind: str | None = None, favorites: bool = False, color: str | None = None,
               collection: str | None = None, kinds: tuple[str, ...] | None = None, limit: int = 2000) -> list[Asset]:
        sql = "SELECT * FROM assets WHERE 1=1"
        args: list = []
        for word in text.lower().split():
            if word.startswith("#"):
                sql += " AND tags LIKE ?"
                args.append(f"%,{word[1:]}%")
            else:
                sql += " AND (lower(name) LIKE ? OR tags LIKE ? OR lower(collection) LIKE ?)"
                args += [f"%{word}%", f"%{word}%", f"%{word}%"]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
        if favorites:
            sql += " AND favorite=1"
        if collection:                       # z podkolekcjami
            sql += " AND (collection=? OR substr(collection, 1, ?)=?)"
            args += [collection, len(collection) + 1, collection + COLL_SEP]
        sql += " ORDER BY favorite DESC, added DESC LIMIT ?"
        args.append(limit)
        rows = [_row_to_asset(r) for r in self.db.execute(sql, args).fetchall()]
        if color:
            rows = [a for a in rows if a.color and hex_distance(a.color, color) < 110]
            rows.sort(key=lambda a: hex_distance(a.color, color))
        return rows

    def all_tags(self) -> list[str]:
        tags: set[str] = set()
        for r in self.db.execute("SELECT tags FROM assets").fetchall():
            tags.update(t for t in (r["tags"] or "").split(",") if t)
        return sorted(tags)

    def collections(self) -> list[str]:
        """Wszystkie kolekcje (z pośrednimi kolekcjami zagnieżdżonych), podkolekcje zaraz pod nadrzędną."""
        names = {r[0] for r in self.db.execute("SELECT DISTINCT collection FROM assets WHERE collection != ''")}
        names |= {r[0] for r in self.db.execute("SELECT name FROM collections")}
        for n in list(names):
            names.update(coll_ancestors(n))
        return sorted(names, key=coll_sort_key)

    def collection_counts(self, kinds: tuple[str, ...] | None = None) -> dict[str, int]:
        """Kolekcje z liczbą assetów (razem z podkolekcjami); z ``kinds`` – tylko kolekcje z assetami tych rodzajów
        (liczone tylko one)."""
        sql, args = "SELECT collection, COUNT(*) FROM assets WHERE collection != ''", []
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args = list(kinds)
        counts = {} if kinds else {c: 0 for c in self.collections()}
        for r in self.db.execute(sql + " GROUP BY collection", args):
            for c in coll_ancestors(r[0]) + [r[0]]:
                counts[c] = counts.get(c, 0) + r[1]
        return dict(sorted(counts.items(), key=lambda kv: coll_sort_key(kv[0])))

    def kind_counts(self) -> dict[str, int]:
        return {r[0]: r[1] for r in self.db.execute("SELECT kind, COUNT(*) FROM assets GROUP BY kind")}

    def collection_ids(self, name: str) -> list[int]:
        """Assety kolekcji razem z podkolekcjami."""
        return [r[0] for r in self.db.execute("SELECT id FROM assets WHERE collection=? OR substr(collection, 1, ?)=?",
                                              (name, len(name) + 1, name + COLL_SEP))]

    def create_collection(self, name: str) -> None:
        name = norm_collection(name)
        if name:
            self.db.execute("INSERT OR IGNORE INTO collections(name, created) VALUES (?, ?)", (name, time.time()))
            self._commit()

    def rename_collection(self, old: str, new: str) -> None:
        """Zmienia nazwę kolekcji razem z podkolekcjami („A/x” → „B/x”); gdy kolekcja ``new`` istnieje, obie zostają
        połączone. Ukośnik w nazwie przenosi kolekcję do innej („A” → „Gry/A”). Folder synchronizowany tej kolekcji
        dostaje nową nazwę kolekcji."""
        new = norm_collection(new)
        if not new or new == old:
            return
        n = len(old)
        sub = "collection=? OR substr(collection, 1, ?)=?"
        args = (old, n + 1, old + COLL_SEP)
        self.db.execute(f"UPDATE assets SET collection=? || substr(collection, ?) WHERE {sub}", (new, n + 1) + args)
        self.db.execute(f"UPDATE synced_folders SET collection=? || substr(collection, ?) WHERE {sub}",
                        (new, n + 1) + args)
        rows = [r[0] for r in self.db.execute(
            "SELECT name FROM collections WHERE name=? OR substr(name, 1, ?)=?", args)]
        self.db.execute("DELETE FROM collections WHERE name=? OR substr(name, 1, ?)=?", args)
        for name in rows + [old]:
            self.db.execute("INSERT OR IGNORE INTO collections(name, created) VALUES (?, ?)",
                            (new + name[n:], time.time()))
        self._commit()

    def delete_collection(self, name: str, delete_assets: bool = False, progress=None) -> int:
        """Usuwa kolekcję. Assety zostają w bibliotece (bez kolekcji) albo są usuwane razem z nią.

        ``progress(i, total)`` – opcjonalny callback; zwrócenie False przerywa usuwanie assetów
        (kolekcja zostaje wtedy z resztą assetów). Zwraca liczbę usuniętych assetów.
        """
        removed = 0
        if delete_assets:
            ids = self.collection_ids(name)
            for n, aid in enumerate(ids):
                if progress is not None and progress(n, len(ids)) is False:
                    self._commit()
                    return removed
                self.delete(aid)
                removed += 1
        args = (name, len(name) + 1, name + COLL_SEP)
        self.db.execute("UPDATE assets SET collection='' WHERE collection=? OR substr(collection, 1, ?)=?", args)
        self.db.execute("DELETE FROM collections WHERE name=? OR substr(name, 1, ?)=?", args)
        self._commit()
        return removed

    def prune_collections(self, root: str) -> None:
        """Usuwa puste podkolekcje ``root`` (bez assetów, także w głębszych podkolekcjach) – po synchronizacji
        folderu, którego podfolder zniknął z dysku. Sama kolekcja ``root`` zostaje."""
        if not root:
            return
        pre = root + COLL_SEP
        rows = [r[0] for r in self.db.execute("SELECT name FROM collections WHERE substr(name, 1, ?)=?",
                                              (len(pre), pre))]
        if not rows:
            return
        used = {r[0] for r in self.db.execute("SELECT DISTINCT collection FROM assets WHERE substr(collection, 1, ?)=?",
                                              (len(pre), pre))}
        for c in list(used):
            used.update(coll_ancestors(c))
        drop = [c for c in rows if c not in used]
        for c in drop:
            self.db.execute("DELETE FROM collections WHERE name=?", (c,))
        if drop:
            self.db.commit()

    def fonts(self) -> list[Asset]:
        return self.search(kind="font")

    # ------------------------------------------------------------ modify
    def update(self, aid: int, **fields) -> None:
        if "tags" in fields:
            fields["tags"] = _norm_tags(fields["tags"])
        if "favorite" in fields:
            fields["favorite"] = int(bool(fields["favorite"]))
        if "data" in fields and not isinstance(fields["data"], str):
            fields["data"] = json.dumps(fields["data"], ensure_ascii=False)
        allowed = {"name", "kind", "tags", "favorite", "collection", "data", "color"}
        keys = [k for k in fields if k in allowed]
        if not keys:
            return
        self.db.execute(f"UPDATE assets SET {', '.join(k + '=?' for k in keys)} WHERE id=?",
                        [fields[k] for k in keys] + [aid])
        self._commit()

    def add_tags(self, ids: list[int], tags: list[str]) -> None:
        for aid in ids:
            a = self.get(aid)
            if a:
                self.update(aid, tags=a.tags + tags)

    def set_source(self, aid: int, src: str, src_stat: str = "") -> None:
        """Plik źródłowy assetu (np. folder synchronizowany przejmuje asset, który już był w bibliotece)."""
        self.db.execute("UPDATE assets SET src=?, src_stat=? WHERE id=?", (src, src_stat, aid))
        self.db.commit()

    def assets_with_source(self) -> list[Asset]:
        return [_row_to_asset(r) for r in self.db.execute("SELECT * FROM assets WHERE src IS NOT NULL AND src != ''")]

    def delete(self, aid: int, exclude: bool = True) -> None:
        """Usuwa asset. ``exclude`` – plik z folderu synchronizowanego trafia na listę pominiętych tego folderu, żeby
        synchronizacja go nie przywróciła (usunięcie przez użytkownika; skan woła z ``exclude=False``)."""
        a = self.get(aid)
        if not a:
            return
        if exclude and a.src:
            f = self.folder_of(a.src)
            if f is not None and Path(a.src).exists():
                key = norm_path(a.src)
                if key not in f.excluded:
                    self._set_excluded(f.path, f.excluded + [key])
        self.db.execute("DELETE FROM assets WHERE id=?", (aid,))
        self._commit()
        (self.thumbs / f"{aid}.png").unlink(missing_ok=True)
        # Plik zostaje na dysku: może być wciąż używany w otwartym projekcie (także w historii cofania).
        # Osierocone pliki usuwa cleanup_orphans() przy następnym starcie programu
        # (zapisane projekty .shd przechowują własne kopie obrazów).

    # ------------------------------------------------------------ foldery synchronizowane (etap 22)
    def synced_folders(self) -> list[SyncedFolder]:
        return [_row_to_folder(r) for r in self.db.execute("SELECT * FROM synced_folders ORDER BY added")]

    def synced_folder(self, path) -> SyncedFolder | None:
        key = norm_path(path)
        return next((f for f in self.synced_folders() if norm_path(f.path) == key), None)

    def add_synced_folder(self, path, collection: str = "", recursive: bool = True,
                          nested: bool = True) -> SyncedFolder:
        """Dodaje folder do listy (istniejący – zmienia mu kolekcję i podfoldery). ``nested`` – podfoldery jako
        kolekcje zagnieżdżone."""
        if self.synced_folder(path) is not None:
            self.update_synced_folder(path, collection, recursive, nested)
            return self.synced_folder(path)
        p = str(Path(path).resolve())
        collection = norm_collection(collection)
        self.db.execute("INSERT INTO synced_folders(path, collection, recursive, nested, added, last_scan, excluded) "
                        "VALUES (?,?,?,?,?,0,'[]')",
                        (p, collection, int(bool(recursive)), int(bool(nested)), time.time()))
        if collection:
            self.db.execute("INSERT OR IGNORE INTO collections(name, created) VALUES (?, ?)", (collection, time.time()))
        self._commit()
        return self.synced_folder(p)

    def update_synced_folder(self, path, collection: str | None = None, recursive: bool | None = None,
                             nested: bool | None = None) -> None:
        """Zmiana kolekcji przenosi do nowej te assety folderu, które były w starej (z podkolekcji – do
        odpowiednich podkolekcji nowej). Podkolekcje według podfolderów poprawia następny skan."""
        f = self.synced_folder(path)
        if f is None:
            return
        if collection is not None and norm_collection(collection) != f.collection:
            new = norm_collection(collection)
            for a in self.folder_assets(f):
                if a.collection == f.collection:
                    self.db.execute("UPDATE assets SET collection=? WHERE id=?", (new, a.id))
                elif in_collection(a.collection, f.collection):      # podkolekcja (podfolder)
                    self.db.execute("UPDATE assets SET collection=? WHERE id=?",
                                    (new + a.collection[len(f.collection):] if new else "", a.id))
            self.db.execute("UPDATE synced_folders SET collection=? WHERE path=?", (new, f.path))
            if new:
                self.db.execute("INSERT OR IGNORE INTO collections(name, created) VALUES (?, ?)", (new, time.time()))
        if recursive is not None:
            self.db.execute("UPDATE synced_folders SET recursive=? WHERE path=?", (int(bool(recursive)), f.path))
        if nested is not None:
            self.db.execute("UPDATE synced_folders SET nested=? WHERE path=?", (int(bool(nested)), f.path))
            root = self.synced_folder(f.path).collection
            if f.nested and not nested and root:     # bez podkolekcji – pliki podfolderów wracają do kolekcji folderu
                for a in self.folder_assets(f):
                    if a.collection.startswith(root + COLL_SEP):
                        self.db.execute("UPDATE assets SET collection=? WHERE id=?", (root, a.id))
                self.prune_collections(root)
        self._commit()

    def remove_synced_folder(self, path, delete_assets: bool = False) -> int:
        """Usuwa folder z listy; assety zostają w bibliotece albo (``delete_assets``) są usuwane. Zwraca ich liczbę."""
        f = self.synced_folder(path)
        if f is None:
            return 0
        removed = 0
        if delete_assets:
            for a in self.folder_assets(f):
                self.delete(a.id, exclude=False)
                removed += 1
        self.db.execute("DELETE FROM synced_folders WHERE path=?", (f.path,))
        self._commit()
        return removed

    def clear_excluded(self, path) -> None:
        f = self.synced_folder(path)
        if f is not None:
            self._set_excluded(f.path, [])

    def _set_excluded(self, path: str, keys: list[str]) -> None:
        self.db.execute("UPDATE synced_folders SET excluded=? WHERE path=?", (json.dumps(sorted(set(keys))), path))
        self.db.commit()

    def set_folder_scanned(self, path: str, when: float | None = None, excluded: list[str] | None = None) -> None:
        self.db.execute("UPDATE synced_folders SET last_scan=? WHERE path=?", (when or time.time(), path))
        if excluded is not None:
            self._set_excluded(path, excluded)
        self.db.commit()

    def folder_of(self, path, folders: list[SyncedFolder] | None = None) -> SyncedFolder | None:
        """Najgłębszy folder synchronizowany, do którego należy plik (foldery mogą być zagnieżdżone)."""
        best = None
        for f in folders if folders is not None else self.synced_folders():
            if f.contains(path) and (best is None or len(norm_path(f.path)) > len(norm_path(best.path))):
                best = f
        return best

    def folder_assets(self, folder: SyncedFolder) -> list[Asset]:
        """Assety, których plik źródłowy należy do folderu (a nie do zagnieżdżonego w nim innego folderu)."""
        folders = self.synced_folders()
        key = norm_path(folder.path)
        out = []
        for a in self.assets_with_source():
            owner = self.folder_of(a.src, folders)
            if owner is not None and norm_path(owner.path) == key:
                out.append(a)
        return out

    def synced_collections(self) -> dict[str, str]:
        """Kolekcja → ścieżka folderu synchronizowanego (znaczek przy kolekcji w bibliotece)."""
        return {f.collection: f.path for f in self.synced_folders() if f.collection}

    def cleanup_orphans(self) -> tuple[int, int]:
        """Usuwa z dysku pliki biblioteki, do których nie odwołuje się żaden asset. Zwraca (liczba, bajty)."""
        used = {Path(r[0]).name.lower() for r in self.db.execute("SELECT path FROM assets WHERE path != ''")}
        for r in self.db.execute("SELECT data FROM assets WHERE kind='element'"):
            try:
                used |= {Path(f).name.lower() for f in json.loads(r[0] or "{}").get("files", [])}
            except ValueError:
                pass
        count = size = 0
        for f in self.files.iterdir():
            if f.is_file() and f.name.lower() not in used:
                try:
                    sz = f.stat().st_size
                    f.unlink()
                    count += 1
                    size += sz
                except OSError:
                    pass
        return count, size

    def disk_usage(self) -> int:
        return sum(f.stat().st_size for f in self.files.iterdir() if f.is_file())

    def count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
