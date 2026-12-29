"""Most do **Studio-HD Publikatora** – osobnego programu, który wysyła odcinki na YouTube.

Publikator przy każdym uruchomieniu zapisuje w swoim folderze danych ``program.json`` z poleceniem, którym się go
startuje. Studio-HD tylko je czyta i dopisuje ``--episode <folder odcinka>``. Bez tego pliku (Publikatora nie ma na
komputerze) przycisk „Opublikuj…” się nie pokazuje.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

# ustawia je spakowany program (PyInstaller) albo nadzorca; Publikator ma własnego Pythona i własne Qt
_OWN_ENV = ("PYTHONPATH", "PYTHONHOME", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QML2_IMPORT_PATH",
            "QML_IMPORT_PATH", "_MEIPASS2")


def info_file() -> Path:
    override = os.environ.get("PUBLIKATOR_DATA")
    base = Path(override) if override else Path(os.environ.get("APPDATA", Path.home() / ".config")) / "StudioHD-Publikator"
    return base / "program.json"


def command() -> tuple[list[str], str] | None:
    """(polecenie, folder roboczy) Publikatora albo None, gdy go nie ma (także po usunięciu jego folderu)."""
    try:
        d = json.loads(info_file().read_text(encoding="utf-8"))
        cmd, cwd = d["command"], d["cwd"]
        if d["format"] != "studiohd-publikator" or not cmd or not all(isinstance(c, str) for c in cmd):
            return None
        return (cmd, cwd) if Path(cmd[0]).is_file() and Path(cwd).is_dir() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def episode_root(project) -> Path | None:
    """Folder odcinka; None – projekt niezapisany albo bez folderów odcinka."""
    if project is None or not project.path or not project.folders:
        return None
    return Path(project.path).parent


def clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() not in _OWN_ENV and not k.upper().startswith("_PYI")}
    own = getattr(sys, "_MEIPASS", None)
    if own:
        own = os.path.normcase(os.path.abspath(own))
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                      if p and not (os.path.normcase(os.path.abspath(p)) + os.sep).startswith(own + os.sep))
    return env


@contextlib.contextmanager
def _system_dll_search():
    """Program potomny dziedziczy folder bibliotek ustawiony przez PyInstaller – na czas startu go zdejmujemy."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        yield
        return
    import ctypes
    k = ctypes.windll.kernel32
    old = ctypes.create_unicode_buffer(32768)
    k.GetDllDirectoryW(len(old), old)
    k.SetDllDirectoryW(None)
    try:
        yield
    finally:
        k.SetDllDirectoryW(old.value or None)


def open_episode(root: Path) -> None:
    """Uruchamia Publikatora na odcinku (działający pokaże go w swoim oknie). OSError – nie udało się."""
    found = command()
    if found is None:
        raise FileNotFoundError(str(info_file()))
    cmd, cwd = found
    if os.name == "nt":                          # okno Publikatora ma wyjść na wierzch
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    with _system_dll_search():
        subprocess.Popen([*cmd, "--episode", str(root)], cwd=cwd, env=clean_env(), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log.info("Uruchomiono Publikatora dla %s", root)
