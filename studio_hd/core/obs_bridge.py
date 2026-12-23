"""Połączenie z OBS-em: skrypt Lua, znaczniki z nagrania i odcinki założone przez OBS. Bez Qt.

Skrypt (``resources/obs/studio-hd-obs.lua``) i Studio-HD rozmawiają tylko plikami:

* ``<dane>/obs/studio-hd-obs.json`` – ustawienia dla skryptu (pisze Studio-HD): folder bazowy, gotowe wzory nazw,
  podfoldery i role szablonu. Skrypt czyta je przy każdym starcie nagrywania.
* ``<nagranie>.studiohd.json`` obok filmu – znaczniki (pisze skrypt po każdym naciśnięciu klawisza) i ``project``, gdy
  nagranie dołożono do istniejącego projektu (``obs_targets.py``).
* ``studiohd-odcinek.json`` w folderze odcinka – „ten odcinek założył OBS i nie ma jeszcze projektu”. Studio-HD usuwa
  ten plik, gdy utworzy projekt.

Czasy są w sekundach od początku pliku nagrania.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from studio_hd.core import folder_templates as FT
from studio_hd.i18n import language, tr
from studio_hd.paths import RESOURCES_DIR, data_root

log = logging.getLogger(__name__)

SCRIPT_NAME = "studio-hd-obs.lua"
CONFIG_NAME = "studio-hd-obs.json"
MARKERS_SUFFIX = ".studiohd.json"
EPISODE_FILE = "studiohd-odcinek.json"
MARKERS_FORMAT = "studiohd-obs-markers"
EPISODE_FORMAT = "studiohd-obs-episode"
VERSION = 1
KINDS = ("marker", "highlight", "chapter")
BUSY_S = 5.0                # nagranie zmienione przed chwilą – OBS jeszcze pisze
VIDEO_EXT = {".mkv", ".mp4", ".mov", ".flv", ".ts", ".m4v", ".avi", ".webm"}
_REMUXED = (".mp4", ".mov", ".m4v")      # automatyczny remuks OBS: obok .mkv leży .mp4 o tej samej nazwie

KEY_EPISODES = "obs/episodes"
KEY_BASE = "obs/base"
KEY_TEMPLATE = "obs/template"
KEY_MARKERS = "obs/markers"
DEFAULTS = {KEY_EPISODES: True, KEY_BASE: "", KEY_TEMPLATE: "", KEY_MARKERS: True}


def _bool(v) -> bool:
    return v in (True, "true", "True", "1", 1)


# ---------------------------------------------------------------- ustawienia
@dataclass
class ObsSettings:
    episodes: bool = True               # OBS zakłada folder odcinka
    base: str = ""                      # folder bazowy odcinków
    template: str = FT.BUILTIN_UID
    markers: bool = True                # znaczniki z OBS trafiają na oś przy wstawianiu nagrania


def load_settings(s) -> ObsSettings:
    """Ustawienia z QSettings. Pusty folder / szablon = ten, którego używa okno nowego projektu."""
    if s is None:
        return ObsSettings()
    base = str(s.value(KEY_BASE, "") or "") or str(s.value("start/episode_base", "") or "")
    tpl = str(s.value(KEY_TEMPLATE, "") or "") or str(s.value("start/folder_template", "") or "")
    return ObsSettings(_bool(s.value(KEY_EPISODES, True)), base, tpl if FT.get(tpl) else FT.BUILTIN_UID,
                       _bool(s.value(KEY_MARKERS, True)))


# ---------------------------------------------------------------- skrypt i jego ustawienia
def obs_dir() -> Path:
    """Folder skryptu – bez tworzenia (powstaje przy instalacji skryptu)."""
    return data_root() / "obs"


def script_path() -> Path:
    return obs_dir() / SCRIPT_NAME


def bundled_script() -> Path:
    return RESOURCES_DIR / "obs" / SCRIPT_NAME


def installed() -> bool:
    return script_path().is_file()


def _lua_pattern(pattern: str) -> str:
    """Wzór folderu → wzorzec Lua łapiący numer („odcinek (%d+)”); "" – wzór bez ``{nr}``. Skrypt porównuje nazwy po
    zamianie A–Z na małe litery, dlatego wzorzec też ma je małe."""
    pos, parts = 0, []
    for m in FT._VAR.finditer(pattern):
        parts.append(_lua_escape(pattern[pos:m.start()]))
        key = FT._ALIASES.get(m.group(1).strip().lower())
        if key == "nr":
            return "^%s*" + "".join(parts) + "(%d+)"
        parts.append(".-" if key else _lua_escape(m.group(0)))
        pos = m.end()
    return ""


def _lua_escape(text: str) -> str:
    low = "".join(c.lower() if "A" <= c <= "Z" else c for c in text)
    return re.sub(r"([\^$()%.\[\]*+\-?])", r"%\1", low)


def build_config(opts: ObsSettings) -> dict:
    """Ustawienia skryptu. Nazwy folderów są wyliczone tutaj (z tytułem i bez) – skrypt podmienia tylko ``{nr}``,
    ``{date}`` i ``{title}``, więc zasady znikających separatorów są w jednym miejscu."""
    tpl = FT.get(opts.template) or FT.builtin_template()
    marks = {"nr": "\ue001", "data": "\ue002", "tytuł": "\ue003"}

    def name(title: bool) -> str:
        out = FT.render(tpl.folder_pattern, dict(marks, **({} if title else {"tytuł": ""}))) or tr("Odcinek")
        for mark, var in (("\ue001", "{nr}"), ("\ue002", "{date}"), ("\ue003", "{title}")):
            out = out.replace(mark, var)
        return out

    from studio_hd.core.obs_targets import picker_command
    p = FT.plan(tpl, "x", FT.values_for(1, "", tpl))
    folders = [f.relative_to(p.root).as_posix() for f in p.folders]
    return {"format": "studiohd-obs-config", "version": VERSION, "lang": language(),
            "episodes": bool(opts.episodes and opts.base), "base": Path(opts.base).as_posix() if opts.base else "",
            "template": tpl.uid, "name": name(False), "name_title": name(True),
            "number_pattern": _lua_pattern(tpl.folder_pattern), "digits": int(tpl.nr_digits),
            "recordings": p.roles.get("recordings", ""), "folders": [{"path": f} for f in folders],
            "roles": p.roles, "picker": picker_command()}


def write_config(opts: ObsSettings) -> bool:
    """Zapis ustawień skryptu (tylko gdy skrypt jest zainstalowany). True – plik się zmienił."""
    if not installed():
        return False
    text = json.dumps(build_config(opts), ensure_ascii=False, indent=1)
    return _write_if_changed(obs_dir() / CONFIG_NAME, text.encode("utf-8"))


def install_script(opts: ObsSettings) -> Path:
    """Zapisuje skrypt i jego ustawienia w folderze danych. Zwraca ścieżkę do dodania w OBS → Narzędzia → Skrypty."""
    obs_dir().mkdir(parents=True, exist_ok=True)
    shutil.copyfile(bundled_script(), script_path())
    write_config(opts)
    return script_path()


def refresh(opts: ObsSettings) -> None:
    """Start programu i zapis Ustawień: nowsza wersja skryptu i aktualne ustawienia (nic, gdy nie zainstalowany)."""
    if not installed():
        return
    try:
        _write_if_changed(script_path(), bundled_script().read_bytes())
        write_config(opts)
    except OSError:
        log.exception("Nie udało się odświeżyć skryptu OBS")


def _write_if_changed(path: Path, data: bytes) -> bool:
    try:
        if path.read_bytes() == data:
            return False
    except OSError:
        pass
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)                       # skrypt nigdy nie zobaczy połowy pliku
    return True


# ---------------------------------------------------------------- znaczniki
@dataclass
class ObsMarker:
    time: float                         # sekundy od początku pliku
    end: float | None = None            # koniec highlightu
    kind: str = "marker"
    name: str = ""


def markers_file(media: str | Path) -> Path:
    p = Path(media)
    return p.with_name(p.stem + MARKERS_SUFFIX)


def _read_json(path: Path, fmt: str) -> dict | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        log.warning("Nie udało się odczytać %s", path)
        return None
    return d if isinstance(d, dict) and d.get("format") == fmt else None


def _seconds(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < 1e7:      # odrzuca też NaN
        return None
    return float(v)


def read_markers(media: str | Path) -> list[ObsMarker]:
    """Znaczniki nagrania: plik skryptu obok filmu, a bez niego – rozdziały zapisane przez OBS w samym filmie
    (Hybrid MP4 / MOV)."""
    d = _read_json(markers_file(media), MARKERS_FORMAT)
    if d is None or not d.get("markers"):       # sam wpis „do tego projektu” nie zasłania rozdziałów z pliku
        return _file_chapters(media)
    out = []
    for m in d.get("markers") if isinstance(d.get("markers"), list) else []:
        t = _seconds(m.get("time")) if isinstance(m, dict) else None
        if t is None:
            continue
        kind = m.get("kind") if m.get("kind") in KINDS else "marker"
        end = _seconds(m.get("end")) if kind == "highlight" else None
        out.append(ObsMarker(t, end if end is not None and end > t else None, kind, str(m.get("name") or "").strip()))
    return sorted(out, key=lambda m: m.time)


def _file_chapters(media: str | Path) -> list[ObsMarker]:
    """Rozdziały z pliku MP4 / MOV nagranego przez OBS. Inne filmy z rozdziałami są pomijane – to nie znaczniki autora."""
    p = Path(media)
    if p.suffix.lower() not in _REMUXED or not p.is_file():
        return []
    try:
        import av
        with av.open(str(p)) as c:
            tags = " ".join(str(v) for v in c.metadata.values()).lower()
            if "obs" not in re.findall(r"[a-z]+", tags):
                return []
            chapters = c.chapters()
    except Exception:  # noqa: BLE001 - brak rozdziałów nie może zepsuć wstawiania nagrania
        log.warning("Nie udało się odczytać rozdziałów z %s", p.name, exc_info=True)
        return []
    out = []
    for ch in chapters:
        t = float(ch["start"] * ch["time_base"])
        name = str((ch.get("metadata") or {}).get("title") or "").strip()
        out.append(ObsMarker(max(0.0, t), None, "chapter", name))
    # OBS dopisuje własne rozdziały: w 0:00 (nazwa zależy od języka) i „Dummy” na samym końcu
    if out and out[-1].name == "Dummy":
        out.pop()
    return [m for m in out if m.time >= 0.05]


# ---------------------------------------------------------------- odcinki z OBS
@dataclass
class PendingEpisode:
    """Folder odcinka z nagraniem, ale bez projektu .shd."""
    root: Path
    recordings: list[Path]
    template: str = ""
    nr: int | None = None
    title: str = ""
    date: str = ""
    roles: dict[str, str] = field(default_factory=dict)
    busy: bool = False                  # nagranie jeszcze trwa

    @property
    def name(self) -> str:
        return self.root.name


def episode_recordings(folder: Path) -> list[Path]:
    """Nagrania w folderze (najstarsze pierwsze); z pary .mkv + .mp4 po remuksie – tylko .mp4."""
    best: dict[str, Path] = {}
    try:
        files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT]
    except OSError:
        return []
    for p in files:
        k = p.stem.lower()
        if k not in best or p.suffix.lower() in _REMUXED:
            best[k] = p
    return sorted(best.values(), key=_sort_key)


def _sort_key(p: Path) -> list:
    """„Odcinek 044 (2)” przed „Odcinek 044 (10)”, a „Odcinek 044” przed obiema."""
    return [(1, int(x), "") if x.isdigit() else (0, 0, x) for x in re.split(r"(\d+)", p.stem.lower())]


def _is_busy(files: list[Path], now: float) -> bool:
    try:
        return any(now - f.stat().st_mtime < BUSY_S for f in files)
    except OSError:
        return True


def read_episode(root: str | Path, now: float | None = None) -> PendingEpisode | None:
    """Odcinek założony przez OBS, który czeka na projekt; None – projekt już jest albo to nie taki folder."""
    root = Path(root)
    d = _read_json(root / EPISODE_FILE, EPISODE_FORMAT)
    if d is None:
        return None
    from studio_hd.core.project import EXT
    try:
        if any(p.suffix.lower() == EXT for p in root.iterdir()):
            return None
    except OSError:
        return None
    roles = {r: FT._clean_rel(p) for r, p in (d.get("roles") or {}).items()
             if r in FT.ROLES and isinstance(p, str)} if isinstance(d.get("roles"), dict) else {}
    roles = {r: p for r, p in roles.items() if p}
    rec_dir = root / roles["recordings"] if "recordings" in roles else root
    recs = episode_recordings(rec_dir)
    if not recs:
        return None
    nr = d.get("nr")
    return PendingEpisode(root, recs, str(d.get("template") or ""),
                          nr if isinstance(nr, int) and not isinstance(nr, bool) and nr >= 0 else None,
                          str(d.get("title") or "").strip(), str(d.get("date") or ""), roles,
                          _is_busy(recs, time.time() if now is None else now))


def pending_episodes(base: str | Path, now: float | None = None) -> list[PendingEpisode]:
    """Odcinki z OBS w folderze bazowym, najnowsze pierwsze (razem z tym, który się jeszcze nagrywa)."""
    if not base:
        return []
    out = []
    try:
        dirs = [e.path for e in os.scandir(base) if e.is_dir()]
    except OSError:
        return []
    for d in dirs:
        ep = read_episode(d, now) if os.path.isfile(os.path.join(d, EPISODE_FILE)) else None
        if ep is not None:
            out.append(ep)
    return sorted(out, key=lambda e: (e.nr if e.nr is not None else -1, e.date, e.name.lower()), reverse=True)


def episode_name(ep: PendingEpisode, title: str) -> str:
    """Nazwa folderu odcinka z tytułem według szablonu; bez tytułu albo szablonu – obecna."""
    tpl = FT.get(ep.template)
    if tpl is None or not title.strip():
        return ep.name
    vals = {"nr": FT.format_number(ep.nr, tpl.nr_digits) if ep.nr is not None else "", "tytuł": title.strip(),
            "data": ep.date}
    return FT.render(tpl.folder_pattern, vals) or ep.name


def claim(ep: PendingEpisode, title: str = "") -> FT.EpisodePlan:
    """Przejęcie odcinka: tytuł w nazwie folderu (gdy podany) i plan ścieżek projektu. Folder, którego nie da się
    przemianować (zajęty plik, taka nazwa już jest), zostaje pod starą nazwą."""
    root = ep.root
    new = root.with_name(episode_name(ep, title))
    if new != root and not new.exists():
        try:
            os.rename(root, new)
            root = new
        except OSError:
            log.warning("Nie udało się zmienić nazwy folderu odcinka %s", root, exc_info=True)
    tpl = FT.get(ep.template)
    vals = {"nr": FT.format_number(ep.nr, tpl.nr_digits if tpl else 3) if ep.nr is not None else "",
            "tytuł": title.strip(), "data": ep.date, "folder": root.name}
    from studio_hd.core.project import EXT
    proj = (FT.render(tpl.project_pattern, vals) if tpl else "") or root.name
    return FT.EpisodePlan(root, root / f"{proj}{EXT}", [root / p for p in ep.roles.values()], dict(ep.roles))


def recordings_after(ep: PendingEpisode, plan: FT.EpisodePlan) -> list[Path]:
    """Ścieżki nagrań po ewentualnej zmianie nazwy folderu odcinka."""
    return [plan.root / p.relative_to(ep.root) for p in ep.recordings]


def mark_done(root: str | Path) -> None:
    """Projekt odcinka zapisany – folder przestaje czekać."""
    try:
        (Path(root) / EPISODE_FILE).unlink(missing_ok=True)
    except OSError:
        log.warning("Nie udało się usunąć %s", EPISODE_FILE, exc_info=True)
