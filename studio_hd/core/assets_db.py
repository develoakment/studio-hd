"""Biblioteka assetów: indeks SQLite, kopie plików, miniatury, tagi, wyszukiwanie."""
from __future__ import annotations

import hashlib
import json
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
"""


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
    return Asset(r["id"], r["name"], r["path"] or "", r["kind"], r["w"] or 0, r["h"] or 0,
                 [t for t in (r["tags"] or "").split(",") if t], bool(r["favorite"]), r["color"] or "",
                 r["collection"] or "", r["data"] or "", r["added"] or 0)


def _norm_tags(tags) -> str:
    clean = sorted({t.strip().lower() for t in tags if t and t.strip()})
    return "," + ",".join(clean) + ("," if clean else "")


class AssetLibrary:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else library_dir()
        self.files = self.root / "files"
        self.thumbs = self.root / "thumbs" if root else thumbs_dir()
        self.files.mkdir(parents=True, exist_ok=True)
        self.thumbs.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.root / "library.db"))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()
        self._listeners: list = []

    def close(self):
        self.db.close()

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
                 collection: str = "") -> int | None:
        return self.import_file(path, kind, tags, name, collection).aid

    def import_file(self, path: str, kind: str | None = None, tags=(), name: str | None = None,
                    collection: str = "") -> ImportResult:
        """Kopiuje plik do biblioteki. Zwraca wynik z powodem ewentualnego odrzucenia."""
        src = Path(path)
        ext = src.suffix.lower()
        if not src.is_file():
            return ImportResult(str(src), "failed", reason="Plik nie istnieje")
        if ext in UNSUPPORTED_FONTS:
            return ImportResult(str(src), "failed", reason=UNSUPPORTED_FONTS[ext])
        if ext in MEDIA_EXT:
            return self._import_media(src, kind, tags, name, collection)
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
            "INSERT INTO assets(name, path, kind, w, h, tags, color, collection, sha, added) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (name or src.stem, str(dest), kind, w, h, _norm_tags(tags), color, collection, sha, time.time()))
        self._commit()
        aid = cur.lastrowid
        if img is not None:
            self._make_thumb(aid, img)
        if collection:
            self.create_collection(collection)
        return ImportResult(str(src), "added", aid)

    def _import_media(self, src: Path, kind: str | None, tags, name: str | None, collection: str) -> ImportResult:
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
            "INSERT INTO assets(name, path, kind, w, h, tags, collection, sha, data, added) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (name or src.stem, str(dest), kind, w, h, _norm_tags(tags), collection, sig,
             json.dumps(data, ensure_ascii=False), time.time()))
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
        aid = self.add_file(str(tmp), kind=kind, tags=tags, name=name, collection=collection)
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
        t.save(self.thumbs / f"{aid}.png", "PNG")

    def thumb_path(self, aid: int) -> str | None:
        p = self.thumbs / f"{aid}.png"
        if p.exists():
            return str(p)
        a = self.get(aid)
        if a and a.path and Path(a.path).suffix.lower() in IMAGE_EXT and Path(a.path).exists():
            try:
                self._make_thumb(aid, Image.open(a.path))
                return str(p)
            except Exception:
                return None
        if a and a.is_media and a.signature and not a.missing:
            try:
                self._make_thumb(aid, Image.open(MediaCache(a.signature).poster(a.path)))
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
        if collection:
            sql += " AND collection=?"
            args.append(collection)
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
        names = {r[0] for r in self.db.execute("SELECT DISTINCT collection FROM assets WHERE collection != ''")}
        names |= {r[0] for r in self.db.execute("SELECT name FROM collections")}
        return sorted(names, key=str.lower)

    def collection_counts(self, kinds: tuple[str, ...] | None = None) -> dict[str, int]:
        """Kolekcje z liczbą assetów; z ``kinds`` – tylko kolekcje z assetami tych rodzajów (liczone tylko one)."""
        sql, args = "SELECT collection, COUNT(*) FROM assets WHERE collection != ''", []
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args = list(kinds)
        counts = {} if kinds else {c: 0 for c in self.collections()}
        for r in self.db.execute(sql + " GROUP BY collection", args):
            counts[r[0]] = r[1]
        return dict(sorted(counts.items(), key=lambda kv: kv[0].lower())) if kinds else counts

    def kind_counts(self) -> dict[str, int]:
        return {r[0]: r[1] for r in self.db.execute("SELECT kind, COUNT(*) FROM assets GROUP BY kind")}

    def collection_ids(self, name: str) -> list[int]:
        return [r[0] for r in self.db.execute("SELECT id FROM assets WHERE collection=?", (name,))]

    def create_collection(self, name: str) -> None:
        name = name.strip()
        if name:
            self.db.execute("INSERT OR IGNORE INTO collections(name, created) VALUES (?, ?)", (name, time.time()))
            self._commit()

    def rename_collection(self, old: str, new: str) -> None:
        """Zmienia nazwę kolekcji; gdy kolekcja ``new`` istnieje, obie zostają połączone."""
        new = new.strip()
        if not new or new == old:
            return
        self.db.execute("UPDATE assets SET collection=? WHERE collection=?", (new, old))
        self.db.execute("DELETE FROM collections WHERE name=?", (old,))
        self.db.execute("INSERT OR IGNORE INTO collections(name, created) VALUES (?, ?)", (new, time.time()))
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
        self.db.execute("UPDATE assets SET collection='' WHERE collection=?", (name,))
        self.db.execute("DELETE FROM collections WHERE name=?", (name,))
        self._commit()
        return removed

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

    def delete(self, aid: int) -> None:
        a = self.get(aid)
        if not a:
            return
        self.db.execute("DELETE FROM assets WHERE id=?", (aid,))
        self._commit()
        (self.thumbs / f"{aid}.png").unlink(missing_ok=True)
        # Plik zostaje na dysku: może być wciąż używany w otwartym projekcie (także w historii cofania).
        # Osierocone pliki usuwa cleanup_orphans() przy następnym starcie programu
        # (zapisane projekty .shd przechowują własne kopie obrazów).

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
