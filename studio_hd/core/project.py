"""Projekt: zbiór artboardów (Master + warianty formatów) zapisywany jako .shd (zip)."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import time
import uuid
import zipfile
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt

from studio_hd import __version__
from studio_hd.canvas.scene import ArtboardScene
from studio_hd.core.formats import FORMATS, get_format
from studio_hd.core.imaging import file_sha1
from studio_hd.paths import autosave_dir, work_dir
from studio_hd.video.timeline import MediaPool, Sequence

EXT = ".shd"
MODES = ("graphics", "video")


def guess_mode(data: dict) -> str:
    """Tryb z ``project.json``. Stare projekty (bez pola) – Grafika, chyba że mają klipy na osi czasu i jedną
    pustą planszę (projekt robiony w Trybie Wideo)."""
    mode = data.get("mode")
    if mode in MODES:
        return mode
    abs_ = data.get("artboards") or []
    clips = any(t.get("clips") for q in data.get("sequences", []) for t in q.get("tracks", []))
    return "video" if clips and len(abs_) == 1 and not abs_[0].get("items") else "graphics"


def read_mode(path: str) -> str | None:
    """Tryb zapisanego projektu bez wczytywania obrazów (lista ostatnich); None – pliku nie da się odczytać."""
    try:
        with zipfile.ZipFile(path) as z:
            return guess_mode(json.loads(z.read("project.json").decode("utf-8")))
    except Exception:
        return None


def read_folders(path: str) -> dict[str, str]:
    """Role podfolderów odcinka zapisane w projekcie – bez wczytywania całego pliku; {} – brak albo błąd odczytu."""
    try:
        with zipfile.ZipFile(path) as z:
            fo = json.loads(z.read("project.json").decode("utf-8")).get("folders")
    except Exception:  # noqa: BLE001 - uszkodzony plik traktujemy jak projekt bez podfolderów
        return {}
    return {str(k): str(v) for k, v in fo.items() if v} if isinstance(fo, dict) else {}


def new_artboard_data(fmt_key: str, w: int | None = None, h: int | None = None, name: str | None = None,
                      master: bool = False, bg: str = "#ffffff") -> dict:
    f = get_format(fmt_key, w, h)
    return {"uid": uuid.uuid4().hex[:10], "name": name or f.name, "format": f.key, "w": f.w, "h": f.h,
            "bg_color": bg, "bg_transparent": False, "is_master": master, "items": []}


class Project:
    def __init__(self, name: str = "Bez tytułu", artboards: list[dict] | None = None, palette: list[str] | None = None,
                 path: str | None = None, uid: str | None = None, media: MediaPool | None = None,
                 sequences: list[Sequence] | None = None, mode: str = "graphics"):
        self.uid = uid or uuid.uuid4().hex[:12]
        self.name = name
        self.path = path
        self.palette: list[str] = palette or []
        # tryb Wideo: pliki są linkowane (nie trafiają do zipa .shd), sekwencje to filmy projektu
        self.media: MediaPool = media or MediaPool()
        self.sequences: list[Sequence] = sequences or []
        self.mode = mode if mode in MODES else "graphics"   # tryb, w którym projekt się otwiera (etap 13)
        self.media.sequence_source = lambda: self.sequences   # sekwencje zagnieżdżone (etap 9) – po uid
        self.sequence_stacks: list = []     # QUndoStack edytowanych sekwencji (rejestruje tryb Wideo)
        # zakładki sekwencji (etap 25) – stan widoku, poza historią cofania i poza ``Sequence``:
        # otwarte (uid w kolejności zakładek), aktywna, widok każdej {"t", "pps", "sx", "sy", "sel"}
        self.open_sequences: list[str] = []
        self.active_sequence: str | None = None
        self.seq_views: dict[str, dict] = {}
        self.before_save = None             # tryb Wideo dopisuje tu bieżący widok przed zapisem / autozapisem
        # etap 27: ostatni eksport każdej sekwencji {uid: {"path", "time", "sig"}} – poza historią cofania
        self.exports: dict[str, dict] = {}
        # szablon folderów odcinka: {rola: ścieżka względna do folderu pliku .shd} – pusty = projekt bez odcinka
        self.folders: dict[str, str] = {}
        self.scenes: list[ArtboardScene] = []
        for d in artboards or [new_artboard_data("yt_thumb", master=True)]:
            self.scenes.append(ArtboardScene(d))
        if not any(s.is_master for s in self.scenes):
            self.scenes[0].is_master = True
        self._saved_indexes = {s.uid: 0 for s in self.scenes}
        self.mark_saved()

    # ------------------------------------------------------------ state
    @property
    def master(self) -> ArtboardScene:
        return next((s for s in self.scenes if s.is_master), self.scenes[0])

    def unique_scene_name(self, base: str) -> str:
        """Nazwa artboardu bez powtórek: „Miniatura YouTube”, „Miniatura YouTube 2”, „… 3” (etap 23)."""
        base = base.strip() or "Grafika"
        names = {s.name.casefold() for s in self.scenes}
        if base.casefold() not in names:
            return base
        n = 2
        while f"{base} {n}".casefold() in names:
            n += 1
        return f"{base} {n}"

    def add_scene(self, data: dict) -> ArtboardScene:
        sc = ArtboardScene(data)
        self.scenes.append(sc)
        return sc

    def remove_scene(self, sc: ArtboardScene) -> None:
        if sc in self.scenes and len(self.scenes) > 1:
            self.scenes.remove(sc)
            if not any(s.is_master for s in self.scenes):
                self.scenes[0].is_master = True

    def unique_sequence_name(self, base: str) -> str:
        """Nazwa sekwencji bez powtórek: „X”, „X 2”, „X 3”… (etap 25, jak ``unique_scene_name``)."""
        base = base.strip() or "Sekwencja"
        names = {q.name.casefold() for q in self.sequences}
        if base.casefold() not in names:
            return base
        n = 2
        while f"{base} {n}".casefold() in names:
            n += 1
        return f"{base} {n}"

    # ------------------------------------------------------------ zakładki sekwencji (etap 25)
    def nested_sequence_uids(self) -> set[str]:
        """Sekwencje użyte jako klip w innej sekwencji projektu (zagnieżdżone)."""
        out: set[str] = set()
        for q in self.sequences:
            out |= {u for u in q.nested_uids() if u != q.uid}
        return out

    def default_open_sequences(self) -> list[str]:
        """Zakładki starego projektu: wszystkie sekwencje poza zagnieżdżonymi (gdy wszystkie są – pierwsza)."""
        nested = self.nested_sequence_uids()
        out = [q.uid for q in self.sequences if q.uid not in nested]
        return out or [q.uid for q in self.sequences[:1]]

    def clean_tabs(self) -> None:
        """Wycina uid sekwencji, których już nie ma; pusta lista – domyślne zakładki; aktywna musi być otwarta."""
        alive = {q.uid for q in self.sequences}
        seen: set[str] = set()
        self.open_sequences = [u for u in self.open_sequences if u in alive and not (u in seen or seen.add(u))]
        if not self.open_sequences:
            self.open_sequences = self.default_open_sequences()
        if self.active_sequence not in self.open_sequences:
            self.active_sequence = self.open_sequences[0] if self.open_sequences else None
        self.seq_views = {u: v for u, v in self.seq_views.items() if u in alive and isinstance(v, dict)}

    def tabs_dict(self) -> dict:
        return {"open": list(self.open_sequences), "active": self.active_sequence,
                "views": {u: dict(v) for u, v in self.seq_views.items()}}

    def set_tabs_dict(self, d) -> None:
        d = d if isinstance(d, dict) else {}
        self.open_sequences = [str(u) for u in d.get("open") or [] if isinstance(u, str)]
        act = d.get("active")
        self.active_sequence = act if isinstance(act, str) else None
        views = d.get("views")
        self.seq_views = {str(u): dict(v) for u, v in views.items() if isinstance(v, dict)}             if isinstance(views, dict) else {}
        self.clean_tabs()

    # ------------------------------------------------------------ pamięć eksportu (etap 27)
    def sequence_sig(self, seq) -> str:
        """Skrót treści sekwencji (z zagnieżdżonymi) – „zmieniona od eksportu”. Nazwa i status ✓ nie wchodzą."""
        by_uid = {q.uid: q for q in self.sequences}
        parts, todo, seen = [], [seq], set()
        while todo:
            q = todo.pop()
            if q.uid in seen:
                continue
            seen.add(q.uid)
            d = q.to_dict()
            d.pop("name", None)
            d.pop("done", None)
            parts.append(d)
            todo.extend(by_uid[u] for u in sorted(q.nested_uids()) if u in by_uid)
        raw = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def record_export(self, seq, path: str, when: float | None = None) -> dict:
        """Udany eksport całej sekwencji: ścieżka, czas i skrót treści (zapisywane w pliku projektu)."""
        e = {"path": str(path), "time": float(time.time() if when is None else when), "sig": self.sequence_sig(seq)}
        self.exports[seq.uid] = e
        self.mark_structure_dirty()
        return e

    def export_info(self, seq) -> dict | None:
        e = self.exports.get(seq.uid)
        return e if isinstance(e, dict) and e.get("path") else None

    def changed_since_export(self, seq) -> bool:
        e = self.export_info(seq)
        return e is not None and e.get("sig") != self.sequence_sig(seq)

    def folder(self, role: str, create: bool = True) -> Path | None:
        """Folder roli odcinka (Film, Shorts, Miniatury…) – bezwzględny; None bez szablonu albo przed zapisem."""
        rel = self.folders.get(role)
        if not rel or not self.path:
            return None
        p = Path(self.path).parent / rel
        if create:
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError:
                return None
        return p

    def mark_saved(self) -> None:
        for s in self.scenes:
            s.undo_stack.setClean()
        for st in getattr(self, "sequence_stacks", []):
            st.setClean()
        self._structure_dirty = False

    def mark_structure_dirty(self) -> None:
        self._structure_dirty = True

    def is_dirty(self) -> bool:
        return (self._structure_dirty or any(not s.undo_stack.isClean() for s in self.scenes)
                or any(not st.isClean() for st in self.sequence_stacks))

    def to_dict(self) -> dict:
        return {"app": "Studio-HD", "version": __version__, "uid": self.uid, "name": self.name,
                "palette": self.palette, "saved": time.time(), "mode": self.mode,
                "artboards": [s.snapshot() for s in self.scenes],
                "media": self.media.to_list(), "sequences": [q.to_dict() for q in self.sequences],
                "video_tabs": self.tabs_dict(),
                "video_exports": {u: dict(e) for u, e in self.exports.items()
                                  if any(q.uid == u for q in self.sequences)},
                "folders": dict(self.folders)}

    # ------------------------------------------------------------ save / load
    def save(self, path: str | None = None, autosave: bool = False, progress=None) -> str:
        """Zapisuje projekt. ``progress(i, total, name)`` – opcjonalny callback postępu (kopiowanie obrazów)."""
        path = path or self.path
        if not path:
            raise ValueError("Brak ścieżki zapisu")
        if self.before_save is not None:
            self.before_save()
        if not path.lower().endswith(EXT):
            path += EXT
        # ścieżki względne mediów liczymy od właściwego pliku projektu (autozapis leży w innym folderze)
        rel_base = self.path if autosave else path
        if rel_base:
            self.media.make_relative(rel_base)
        data = self.to_dict()
        files: dict[str, str] = {}  # src abs -> arcname

        def remap(src: str) -> str:
            if not src:
                return src
            if src in files:
                return files[src]
            p = Path(src)
            if not p.exists():
                return src
            arc = f"assets/{file_sha1(src)}{p.suffix.lower()}"
            files[src] = arc
            return arc

        for ab in data["artboards"]:
            for it in ab["items"]:
                if it["type"] == "image":
                    it["props"]["src"] = remap(it["props"].get("src", ""))
                    it["props"]["original_src"] = remap(it["props"].get("original_src", ""))
        for el in _sequence_elements(data):           # obrazy w napisach/elementach na osi czasu
            _map_element_images(el, remap)
        for spec in _sequence_ctas(data):             # awatary animacji social media
            _map_cta_avatar(spec, remap)
        tmp = path + ".tmp"
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("project.json", json.dumps(data, ensure_ascii=False, indent=1))
            for n, (src, arc) in enumerate(files.items()):
                if progress is not None:
                    progress(n, len(files), Path(src).name)
                z.write(src, arc, compress_type=zipfile.ZIP_STORED)
            try:
                z.writestr("preview.png", self.preview_png(360))
            except Exception:
                pass
        Path(tmp).replace(path)
        if not autosave:
            self.path = path
            self.mark_saved()
        return path

    def preview_png(self, width: int = 360) -> bytes:
        sc = self.master
        img = sc.render_image(min(1.0, width / max(1, sc.aw)))
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(ba.data())

    @classmethod
    def load(cls, path: str, progress=None) -> "Project":
        """Wczytuje projekt. ``progress(i, total, name)`` – opcjonalny callback postępu (rozpakowanie obrazów)."""
        with zipfile.ZipFile(path) as z:
            data = json.loads(z.read("project.json").decode("utf-8"))
            dest = work_dir() / f"{data.get('uid', 'p')}_{int(time.time())}"
            dest.mkdir(parents=True, exist_ok=True)
            names = [n for n in z.namelist() if n.startswith("assets/") and ".." not in n]
            for i, n in enumerate(names):
                if progress is not None:
                    progress(i, len(names), Path(n).name)
                z.extract(n, dest)
        for ab in data["artboards"]:
            for it in ab["items"]:
                if it["type"] == "image":
                    for k in ("src", "original_src"):
                        v = it["props"].get(k, "")
                        if v.startswith("assets/"):
                            it["props"][k] = str(dest / v)
        for el in _sequence_elements(data):
            _map_element_images(el, lambda v: str(dest / v) if v.startswith("assets/") else v)
        for spec in _sequence_ctas(data):
            _map_cta_avatar(spec, lambda v: str(dest / v) if v.startswith("assets/") else v)
        media = MediaPool.from_list(data.get("media", []))
        media.resolve(path)
        sequences = [Sequence.from_dict(q) for q in data.get("sequences", [])]
        p = cls(data.get("name", Path(path).stem), data["artboards"], data.get("palette", []), path=path,
                uid=data.get("uid"), media=media, sequences=sequences, mode=guess_mode(data))
        p.set_tabs_dict(data.get("video_tabs"))        # brak (stary projekt) – wszystkie niezagnieżdżone
        ex = data.get("video_exports")
        p.exports = {str(u): dict(e) for u, e in ex.items() if isinstance(e, dict)} if isinstance(ex, dict) else {}
        fo = data.get("folders")
        p.folders = {str(k): str(v) for k, v in fo.items() if v} if isinstance(fo, dict) else {}
        return p

    # ------------------------------------------------------------ autosave
    def autosave_path(self) -> Path:
        return autosave_dir() / f"{self.uid}{EXT}"

    def autosave(self) -> None:
        self.save(str(self.autosave_path()), autosave=True)
        meta = {"original": self.path or "", "name": self.name, "time": time.time()}
        (autosave_dir() / f"{self.uid}.json").write_text(json.dumps(meta), encoding="utf-8")

    def clear_autosave(self) -> None:
        for suffix in (EXT, ".json"):
            f = autosave_dir() / f"{self.uid}{suffix}"
            if f.exists():
                f.unlink()


def _sequence_elements(data: dict):
    for q in data.get("sequences", []):
        for t in q.get("tracks", []):
            for c in t.get("clips", []):
                el = (c.get("props") or {}).get("element")
                if isinstance(el, dict):
                    yield el


def _sequence_ctas(data: dict):
    """Specyfikacje animacji social media (``props["cta"]``) klipów wszystkich sekwencji."""
    for q in data.get("sequences", []):
        for t in q.get("tracks", []):
            for c in t.get("clips", []):
                spec = (c.get("props") or {}).get("cta")
                if isinstance(spec, dict):
                    yield spec


def _map_cta_avatar(spec: dict, fn) -> None:
    prof = spec.get("profile")
    if isinstance(prof, dict) and prof.get("avatar"):
        prof["avatar"] = fn(str(prof["avatar"]))


def _map_element_images(el: dict, fn) -> None:
    for it in el.get("items") or []:
        if it.get("type") == "image":
            for k in ("src", "original_src"):
                v = it["props"].get(k)
                if v:
                    it["props"][k] = fn(v)


def pending_autosaves() -> list[dict]:
    out = []
    for meta in autosave_dir().glob("*.json"):
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
        except Exception:
            continue
        f = meta.with_suffix(EXT)
        if f.exists():
            m["file"] = str(f)
            m["meta"] = str(meta)
            out.append(m)
    return sorted(out, key=lambda m: -m.get("time", 0))


def read_preview(path: str) -> bytes | None:
    try:
        with zipfile.ZipFile(path) as z:
            return z.read("preview.png")
    except Exception:
        return None


def cleanup_work_dir(max_age_days: int = 7) -> None:
    now = time.time()
    for d in work_dir().iterdir():
        try:
            if d.is_dir() and now - d.stat().st_mtime > max_age_days * 86400:
                shutil.rmtree(d, ignore_errors=True)
        except Exception:
            pass


__all__ = ["Project", "new_artboard_data", "pending_autosaves", "read_preview", "EXT", "FORMATS", "io", "Qt"]
