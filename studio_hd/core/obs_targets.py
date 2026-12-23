"""Projekty, do których OBS może nagrywać, i nagrania dołożone do istniejącego projektu. Bez Qt.

„Nagraj w wybranym projekcie…” w OBS uruchamia ``Studio-HD --obs-pick`` (okno ``ui/obs_picker.py``). Wybór trafia do
``<dane>/obs/studio-hd-wybor.json``, a kod wyjścia mówi skryptowi, co dalej: ``PICK_OK`` – nagrywaj według tego pliku,
``PICK_CANCEL`` – nic nie rób, ``PICK_EMPTY`` – nie ma czego wybierać (nowy odcinek), inny – okno nie zadziałało
(ostatni odcinek, jak bez okna).

Nagranie do projektu, który ma już plik .shd, dostaje w ``<nagranie>.studiohd.json`` pole ``project``. Po nim Studio-HD
poznaje, że to materiał dla otwartego projektu; po wstawieniu na oś pole znika.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from studio_hd.core import folder_templates as FT
from studio_hd.core import obs_bridge as OB
from studio_hd.paths import PACKAGE_DIR

log = logging.getLogger(__name__)

PICK_FLAG = "--obs-pick"
PICK_OK, PICK_CANCEL, PICK_EMPTY = 0, 10, 11
CHOICE_NAME = "studio-hd-wybor.json"
CHOICE_FORMAT = "studiohd-obs-choice"
KEY_LAST = "obs/last_target"


def picker_command() -> dict:
    """Polecenie okna wyboru dla skryptu: program, argumenty i folder roboczy."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        return {"exe": exe.as_posix(), "args": PICK_FLAG, "cwd": exe.parent.as_posix()}
    return {"exe": Path(sys.executable).as_posix(), "args": f"-m studio_hd {PICK_FLAG}",
            "cwd": PACKAGE_DIR.parent.as_posix()}


# ---------------------------------------------------------------- lista projektów
@dataclass
class RecordTarget:
    name: str
    root: Path                          # folder odcinka albo folder z plikiem .shd
    project: Path | None = None         # None – odcinek bez projektu
    nr: int | None = None
    episode: bool = False               # folder odcinka z folderu bazowego: nagrania mają swój podfolder
    stamp: float = 0.0                  # ostatnia zmiana

    @property
    def key(self) -> str:
        return _norm(self.project or self.root)


def _norm(path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _entries(folder) -> list[os.DirEntry]:
    try:
        return list(os.scandir(folder)) if folder else []
    except OSError:
        return []


def _projects_in(folder) -> list[Path]:
    from studio_hd.core.project import EXT
    return [Path(e.path) for e in _entries(folder) if e.name.lower().endswith(EXT) and e.is_file()]


def _recordings_sub(opts: OB.ObsSettings) -> str:
    tpl = FT.get(opts.template) or FT.builtin_template()
    return FT._clean_rel(tpl.roles().get("recordings", ""))


def record_targets(opts: OB.ObsSettings, recent=(), last: tuple[str, float] | None = None) -> list[RecordTarget]:
    """Wszystkie projekty, ostatnio używane pierwsze: odcinki z folderu bazowego (także bez projektu), ostatnio
    otwierane pliki .shd i pozostałe .shd z tych samych folderów. ``last`` – (klucz, czas) ostatniego wyboru."""
    tpl = FT.get(opts.template) or FT.builtin_template()
    rx, sub = FT._number_regex(tpl.folder_pattern), _recordings_sub(opts)
    out: dict[str, RecordTarget] = {}

    def add(t: RecordTarget) -> None:
        if t.key not in out:
            if last is not None and last[0] == t.key:
                t.stamp = max(t.stamp, last[1])
            out[t.key] = t

    for e in _entries(opts.base):
        if not e.is_dir():
            continue
        root = Path(e.path)
        m = rx.match(e.name) if rx else None
        waiting = root / OB.EPISODE_FILE
        projects = _projects_in(root)
        episode = m is not None or waiting.is_file()
        if not projects and not episode:                 # zwykły folder obok odcinków
            continue
        folder_time = max(_mtime(waiting), _mtime(root / sub)) if episode else 0.0
        for p in projects or [None]:
            add(RecordTarget(f"{e.name} · {p.stem}" if len(projects) > 1 else e.name, root, p,
                             int(m.group(1)) if m else None, episode, max(folder_time, _mtime(p) if p else 0.0)))
    folders = {_norm(f): f for f in [opts.base, *(os.path.dirname(p) for p in recent)] if f}
    for f in folders.values():
        for p in _projects_in(f):
            add(RecordTarget(p.stem, p.parent, p, stamp=_mtime(p)))
    return sorted(out.values(), key=lambda t: (-t.stamp, t.name.lower()))


# ---------------------------------------------------------------- wybór dla skryptu
def build_choice(t: RecordTarget, opts: OB.ObsSettings) -> dict:
    """Gdzie nagrywać: podfolder nagrań odcinka albo – dla projektu bez podfolderów – obok pliku .shd."""
    if t.project is not None:
        from studio_hd.core.project import read_folders
        described, roles = False, read_folders(str(t.project))
    else:
        d = OB._read_json(t.root / OB.EPISODE_FILE, OB.EPISODE_FORMAT)
        described, roles = d is not None, (d or {}).get("roles")
    sub = FT._clean_rel(roles.get("recordings") or "") if isinstance(roles, dict) else ""
    if not sub and t.episode and not described:
        sub = _recordings_sub(opts)
    own = bool(sub) or t.episode or t.project is None
    return {"format": CHOICE_FORMAT, "version": OB.VERSION, "dir": (t.root / sub).as_posix(),
            "name": t.root.name if own else t.project.stem, "root": t.root.as_posix(),
            "nr": t.nr if t.nr is not None else -1, "project": t.project.as_posix() if t.project else ""}


def write_choice(t: RecordTarget, opts: OB.ObsSettings) -> None:
    OB.obs_dir().mkdir(parents=True, exist_ok=True)
    OB._write_if_changed(OB.obs_dir() / CHOICE_NAME,
                         json.dumps(build_choice(t, opts), ensure_ascii=False, indent=1).encode("utf-8"))


# ---------------------------------------------------------------- nagrania dołożone do projektu
def _stem_key(path) -> str:
    return _norm(os.path.splitext(path)[0])


def new_recordings(project: str | Path, folder: Path | None = None, known=()) -> list[Path]:
    """Skończone nagrania zrobione z OBS do tego projektu, których nie ma jeszcze wśród jego plików (``known``)."""
    project = Path(project)
    have = {_stem_key(p) for p in known}
    out, now = [], time.time()
    for d in {_norm(f): f for f in (project.parent, folder) if f}.values():
        marked = set()
        for e in _entries(d):
            if e.name.endswith(OB.MARKERS_SUFFIX):
                info = OB._read_json(Path(e.path), OB.MARKERS_FORMAT) or {}
                if Path(str(info.get("project") or "")).name.lower() == project.name.lower():
                    marked.add(e.name[:-len(OB.MARKERS_SUFFIX)].lower())
        if marked:
            out += [p for p in OB.episode_recordings(Path(d))
                    if p.stem.lower() in marked and _stem_key(p) not in have and not OB._is_busy([p], now)]
    return out


def mark_added(media: str | Path) -> None:
    """Nagranie jest już w projekcie – przestaje być „nowe”. Znaczniki zostają w pliku."""
    f = OB.markers_file(media)
    d = OB._read_json(f, OB.MARKERS_FORMAT)
    if d is None or "project" not in d:
        return
    d.pop("project")
    try:
        if d.get("markers"):
            OB._write_if_changed(f, json.dumps(d, ensure_ascii=False, indent=1).encode("utf-8"))
        else:
            f.unlink()
    except OSError:
        log.warning("Nie udało się zmienić %s", f, exc_info=True)
