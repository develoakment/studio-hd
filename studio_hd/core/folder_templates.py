"""Szablony folderów odcinka: wzór nazwy folderu, podfoldery z rolami (Film, Shorts, Miniatury…).

Logika bez widżetów. Szablon wbudowany („Odcinek YouTube”) jest w kodzie (tylko do odczytu), szablony użytkownika –
pliki JSON w ``<dane>/folder_templates``. Projekt pamięta role w ``Project.folders`` (ścieżki względne do pliku .shd).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from studio_hd.core.export import safe_filename
from studio_hd.i18n import tr
from studio_hd.paths import sub_dir

# role podfolderów (kolejność = kolejność w interfejsie)
ROLES = ("recordings", "film", "shorts", "thumbs", "captions", "voice")
BUILTIN_UID = "youtube_episode"
DEFAULT_FOLDER_PATTERN = "Odcinek {nr} – {tytuł}"
DEFAULT_PROJECT_PATTERN = "{folder}"
IMPORT_MODES = ("ask", "link", "copy", "move")
MEDIA_EXT = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".ts", ".m4v",
             ".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus", ".wma"}

# zmienne we wzorach: polskie i angielskie aliasy
_ALIASES = {"nr": "nr", "number": "nr", "tytuł": "tytuł", "tytul": "tytuł", "title": "tytuł",
            "data": "data", "date": "data", "folder": "folder"}
_VAR = re.compile(r"\{([^{}]*)\}")
_SEPS = " –—-_.,·|"


def role_label(role: str) -> str:
    """Nazwa roli w interfejsie."""
    return {"recordings": tr("Nagrania (OBS)"), "film": tr("Film główny"), "shorts": tr("Shortsy"),
            "thumbs": tr("Miniatury"), "captions": tr("Napisy i opis"), "voice": tr("Głos")}.get(role, role)


@dataclass
class FolderTemplate:
    uid: str
    name: str
    folder_pattern: str = DEFAULT_FOLDER_PATTERN
    nr_digits: int = 3
    project_pattern: str = DEFAULT_PROJECT_PATTERN
    folders: list[dict] = field(default_factory=list)      # [{"path": "Film", "role": "film" | None}]
    builtin: bool = False

    def to_dict(self) -> dict:
        return {"uid": self.uid, "name": self.name, "folder_pattern": self.folder_pattern,
                "nr_digits": int(self.nr_digits), "project_pattern": self.project_pattern,
                "folders": [{"path": f.get("path", ""), "role": f.get("role")} for f in self.folders]}

    @classmethod
    def from_dict(cls, d: dict, builtin: bool = False) -> "FolderTemplate":
        folders = []
        for f in d.get("folders") or []:
            if isinstance(f, dict) and str(f.get("path", "")).strip():
                role = f.get("role")
                folders.append({"path": str(f["path"]).strip(), "role": role if role in ROLES else None})
        return cls(uid=str(d.get("uid") or uuid.uuid4().hex[:10]), name=str(d.get("name") or tr("Szablon")),
                   folder_pattern=str(d.get("folder_pattern") or DEFAULT_FOLDER_PATTERN),
                   nr_digits=max(1, min(6, int(d.get("nr_digits", 3) or 1))),
                   project_pattern=str(d.get("project_pattern") or DEFAULT_PROJECT_PATTERN),
                   folders=folders, builtin=builtin)

    def copy(self, name: str | None = None) -> "FolderTemplate":
        """Kopia do edycji (nowy uid, nie wbudowana)."""
        d = self.to_dict()
        d["uid"] = uuid.uuid4().hex[:10]
        d["name"] = name or self.name
        return FolderTemplate.from_dict(d)

    def uses_number(self) -> bool:
        return any(_ALIASES.get(m.strip().lower()) == "nr" for m in _VAR.findall(self.folder_pattern))

    def roles(self) -> dict[str, str]:
        """{rola: ścieżka względna} – pierwsza ścieżka danej roli."""
        out: dict[str, str] = {}
        for f in self.folders:
            r = f.get("role")
            if r and r not in out:
                out[r] = f["path"]
        return out


def builtin_template() -> FolderTemplate:
    """„Odcinek YouTube” – płaski układ, nazwy podfolderów w języku interfejsu."""
    return FolderTemplate(
        uid=BUILTIN_UID, name=tr("Odcinek YouTube"), folder_pattern=tr("Odcinek") + " {nr} – {tytuł}", nr_digits=3,
        folders=[{"path": tr("Nagrania"), "role": "recordings"}, {"path": tr("Film"), "role": "film"},
                 {"path": tr("Shorts"), "role": "shorts"}, {"path": tr("Miniatury"), "role": "thumbs"},
                 {"path": tr("Napisy"), "role": "captions"}, {"path": tr("Głos"), "role": "voice"}],
        builtin=True)


# ---------------------------------------------------------------- zapis szablonów
def templates_dir() -> Path:
    return sub_dir("folder_templates")


def user_templates() -> list[FolderTemplate]:
    out = []
    for f in sorted(templates_dir().glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            t = FolderTemplate.from_dict(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            continue
        if t.uid != BUILTIN_UID:
            out.append(t)
    return out


def all_templates() -> list[FolderTemplate]:
    return [builtin_template()] + user_templates()


def get(uid: str | None) -> FolderTemplate | None:
    return next((t for t in all_templates() if t.uid == uid), None) if uid else None


def _template_file(uid: str) -> Path:
    return templates_dir() / f"{re.sub(r'[^A-Za-z0-9_-]+', '_', uid)}.json"


def save_template(t: FolderTemplate) -> None:
    if t.builtin or t.uid == BUILTIN_UID:
        raise ValueError("Szablonu wbudowanego nie można zmienić")
    f = _template_file(t.uid)
    if f.exists():                       # zachowaj kolejność listy (czas utworzenia pliku)
        mtime = f.stat().st_mtime
        f.write_text(json.dumps(t.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        os.utime(f, (mtime, mtime))
    else:
        f.write_text(json.dumps(t.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")


def delete_template(uid: str) -> None:
    if uid == BUILTIN_UID:
        raise ValueError("Szablonu wbudowanego nie można usunąć")
    _template_file(uid).unlink(missing_ok=True)


# ---------------------------------------------------------------- wzory
def render(pattern: str, values: dict, aliases: dict | None = None, safe: bool = True) -> str:
    """Wzór → nazwa pliku/folderu. Nieznana zmienna zostaje jak jest; pusta wartość znika razem z separatorem przed
    nią (na początku – za nią): „Odcinek 013 – {tytuł}” bez tytułu → „Odcinek 013”. ``aliases`` – własne zmienne
    (np. nazwy plików eksportu wideo) zamiast zmiennych szablonu folderów. ``safe=False`` – nazwa, która nie jest
    plikiem (Short w projekcie): znaki typu „?” zostają."""
    aliases = _ALIASES if aliases is None else aliases

    def sub(m):
        key = aliases.get(m.group(1).strip().lower())
        if key is None:
            return m.group(0)
        v = str(values.get(key, "") or "")
        return v if v else "\uE000"

    out = _VAR.sub(sub, pattern)
    seps = re.escape(_SEPS)
    while "\uE000" in out:
        i = out.index("\uE000")
        if out[:i].strip(_SEPS):
            out = re.sub(f"[{seps}]*\uE000", "", out, count=1)
        else:
            out = re.sub(f"^[{seps}]*\uE000[{seps}]*", "", out, count=1)
    out = out.strip()
    if not out:
        return ""
    return safe_filename(out) if safe else out


def format_number(n: int, digits: int) -> str:
    return str(max(0, int(n))).zfill(max(1, int(digits)))


def _number_regex(pattern: str) -> re.Pattern | None:
    """Wzór folderu → regex „tekst przed {nr}” + (cyfry); None – wzór bez {nr}."""
    pos, parts = 0, []
    for m in _VAR.finditer(pattern):
        parts.append(re.escape(pattern[pos:m.start()]))
        key = _ALIASES.get(m.group(1).strip().lower())
        if key == "nr":
            return re.compile(r"^\s*" + "".join(parts) + r"(\d+)", re.IGNORECASE)
        parts.append(r".*?" if key else re.escape(m.group(0)))
        pos = m.end()
    return None


def next_number(base: str | Path, tpl: FolderTemplate) -> int:
    """Następny wolny numer odcinka w folderze bazowym (największy istniejący + 1; pusty – 1)."""
    rx = _number_regex(tpl.folder_pattern)
    b = Path(base) if base else None
    if rx is None or b is None or not b.is_dir():
        return 1
    best = 0
    try:
        for p in b.iterdir():
            if p.is_dir():
                m = rx.match(p.name)
                if m:
                    best = max(best, int(m.group(1)))
    except OSError:
        return 1
    return best + 1


@dataclass
class EpisodePlan:
    root: Path
    project: Path                       # plik .shd
    folders: list[Path]                 # wszystkie podfoldery (bezwzględne)
    roles: dict[str, str]               # {rola: ścieżka względna do folderu projektu}

    @property
    def exists(self) -> bool:
        return self.root.exists()

    def tree_lines(self) -> list[str]:
        lines = [self.root.name + "/", "  " + self.project.name]
        seen: set[tuple] = set()
        for f in self.folders:
            parts = f.relative_to(self.root).parts
            for d in range(1, len(parts) + 1):          # foldery pośrednie („Gotowe/” dla „Gotowe/Film”)
                if parts[:d] not in seen:
                    seen.add(parts[:d])
                    lines.append("  " * d + parts[d - 1] + "/")
        return lines


def values_for(nr: int | None, title: str, tpl: FolderTemplate, when: float | None = None) -> dict:
    return {"nr": format_number(nr, tpl.nr_digits) if nr is not None else "", "tytuł": title.strip(),
            "data": time.strftime("%Y-%m-%d", time.localtime(when))}


def plan(tpl: FolderTemplate, base: str | Path, values: dict) -> EpisodePlan:
    """Ścieżki odcinka bez tworzenia czegokolwiek na dysku."""
    from studio_hd.core.project import EXT
    folder = render(tpl.folder_pattern, values) or tr("Odcinek")
    root = Path(base) / folder
    vals = dict(values, folder=folder)
    proj = render(tpl.project_pattern, vals) or folder
    folders, seen = [], set()
    for f in tpl.folders:
        rel = _clean_rel(f["path"])
        if rel and rel.lower() not in seen:
            seen.add(rel.lower())
            folders.append(root / rel)
    roles = {r: _clean_rel(p) for r, p in tpl.roles().items() if _clean_rel(p)}
    return EpisodePlan(root, root / f"{proj}{EXT}", folders, roles)


def _clean_rel(path: str) -> str:
    """Ścieżka względna podfolderu: bez „..”, dysków i znaków zabronionych w każdej części."""
    parts = [safe_filename(p) for p in re.split(r"[\\/]+", str(path)) if p.strip() and p.strip() not in (".", "..")]
    return "/".join(p for p in parts if p)


def create(p: EpisodePlan) -> EpisodePlan:
    """Tworzy folder odcinka i podfoldery (istniejące zostają)."""
    p.root.mkdir(parents=True, exist_ok=True)
    for f in p.folders:
        f.mkdir(parents=True, exist_ok=True)
    return p


# ---------------------------------------------------------------- foldery projektu
def project_dir(project, role: str, create_missing: bool = True) -> str | None:
    """Folder roli w projekcie odcinka (bezwzględny) albo None (projekt bez szablonu / niezapisany)."""
    if project is None:
        return None
    folder = getattr(project, "folder", None)
    p = folder(role, create_missing) if callable(folder) else None
    return str(p) if p is not None else None


def sequence_role(seq) -> str:
    """Rola folderu eksportu sekwencji: pionowa – Shortsy, pozostałe – film główny."""
    return "shorts" if getattr(seq, "height", 0) > getattr(seq, "width", 0) else "film"


def sequence_dir(project, seq) -> str | None:
    """Folder eksportu sekwencji w odcinku (Shorts / Film; brak roli Shorts – Film)."""
    role = sequence_role(seq)
    return project_dir(project, role) or (project_dir(project, "film") if role == "shorts" else None)


def is_inside(path: str | Path, folder: str | Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(folder).resolve())
        return True
    except (ValueError, OSError):
        return False


def unique_file(path: Path, taken: set[str] | None = None) -> Path:
    taken = {t.lower() for t in (taken or ())}
    cand, n = path, 1
    while cand.exists() or str(cand).lower() in taken:
        n += 1
        cand = path.with_name(f"{path.stem} ({n}){path.suffix}")
    return cand


class Cancelled(Exception):
    pass


CHUNK = 8 * 1024 * 1024


def relocate(paths: list[str], dest: str | Path, mode: str, progress=None) -> list[str]:
    """Kopiuje / przenosi pliki do ``dest`` (``link`` – bez zmian). Zwraca nowe ścieżki w tej samej kolejności.

    ``progress(done_bytes, total_bytes, name) -> bool`` – False przerywa (``Cancelled``; niedokończony plik ``.part``
    jest usuwany, pliki już skopiowane / przeniesione zostają). Przeniesienie na tym samym dysku – ``os.replace``.
    """
    if mode not in ("copy", "move"):
        return list(paths)
    d = Path(dest)
    d.mkdir(parents=True, exist_ok=True)
    srcs = [Path(p) for p in paths]
    total = sum(s.stat().st_size for s in srcs if s.exists()) or 1
    done, out, taken = 0, [], set()
    for s in srcs:
        if not s.exists() or is_inside(s, d):
            out.append(str(s))
            continue
        target = unique_file(d / s.name, taken)
        taken.add(str(target))
        size = s.stat().st_size
        if mode == "move" and _same_drive(s, d):
            os.replace(s, target)
            done += size
            if progress is not None and progress(done, total, s.name) is False:
                out.append(str(target))
                raise Cancelled(out)
            out.append(str(target))
            continue
        part = target.with_name(target.name + ".part")
        try:
            with open(s, "rb") as fi, open(part, "wb") as fo:
                while True:
                    buf = fi.read(CHUNK)
                    if not buf:
                        break
                    fo.write(buf)
                    done += len(buf)
                    if progress is not None and progress(done, total, s.name) is False:
                        raise Cancelled(out)
            shutil.copystat(s, part)
            os.replace(part, target)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        if mode == "move":
            try:
                s.unlink()
            except OSError:
                pass                       # plik zajęty – zostaje kopia w odcinku i oryginał
        out.append(str(target))
    return out


def _same_drive(a: Path, b: Path) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False
