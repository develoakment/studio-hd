"""Sprawdzanie aktualizacji: najnowsze wydanie Studio-HD na GitHub Releases.

Program pyta ``api.github.com`` o ostatnie wydanie (``releases/latest`` – bez wersji roboczych i testowych)
i porównuje jego numer (tag ``vX.Y.Z``) z ``__version__``. Wysyła tylko zwykłe zapytanie HTTPS z nagłówkiem
``User-Agent: Studio-HD/<wersja>`` – żadnych danych o użytkowniku, komputerze ani projektach.

Gdy wydanie jest nowsze, dochodzi drugie zapytanie: ``CHANGELOG.md`` z tagu tego wydania – okno pokazuje zmiany ze
wszystkich wersji nowszych od zainstalowanej, nie tylko z ostatniej (``changes_since``).

Automatycznie najwyżej raz na ``AUTO_INTERVAL_H`` godzin, przy starcie programu (Ustawienia → Ogólne →
„Sprawdzaj aktualizacje przy starcie”, domyślnie włączone); ręcznie: Pomoc → „Sprawdź aktualizacje…”.
Wersję pominiętą w oknie nowej wersji („Pomiń tę wersję”) pomija tylko sprawdzanie automatyczne.
``STUDIOHD_NO_UPDATE_CHECK=1`` wyłącza sprawdzanie automatyczne (testy, selftest).

„Aktualizuj” (tylko program z instalatora – ``can_install``): ``download_installer`` pobiera instalator do
``%LOCALAPPDATA%\\StudioHD\\updates`` i sprawdza SHA-256 podany przez GitHuba, ``schedule_install`` zapisuje zlecenie,
a ``run_scheduled_install`` wykonuje je po zakończeniu procesu programu (``launch.py``) – działający program trzyma
swoje pliki. Instalator działa z ``/SILENT /RELAUNCH=1``: samo okno postępu i ponowne uruchomienie programu.

Moduł nie importuje Qt (okno i wątek – ``ui/update_dialog.py``).
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from studio_hd import APP_NAME, SOURCE_URL, __version__, paths

_REPO = SOURCE_URL.rstrip("/").removeprefix("https://github.com/")
LATEST_API_URL = f"https://api.github.com/repos/{_REPO}/releases/latest"
RELEASES_URL = f"{SOURCE_URL.rstrip('/')}/releases/latest"       # strona wydania w przeglądarce
CHANGELOG_URL = f"https://raw.githubusercontent.com/{_REPO}/{{tag}}/CHANGELOG.md"
DOWNLOADS_URL = f"{SOURCE_URL.rstrip('/')}/releases/download/"   # tylko stąd program sam pobiera instalator
TIMEOUT_S = 10
AUTO_INTERVAL_H = 24
MAX_BODY = 512 * 1024                    # odpowiedź API to kilka KB; więcej = coś jest nie tak
NOTES_LIMIT = 20000                      # opis zmian w oknie nowej wersji

# klucze ustawień (QSettings)
KEY_AUTO = "update/auto_check"
KEY_LAST = "update/last_check"           # ISO 8601 z ostatniego udanego sprawdzenia automatycznego
KEY_SKIP = "update/skip_version"
DEFAULTS = {KEY_AUTO: True}

_HEADING = re.compile(r"^## +(\d+\.\d+(?:\.\d+)?)\b.*$", re.MULTILINE)      # „## 2.3.11 – 2026-12-29”
_SHA256 = re.compile(r"^sha256:([0-9a-f]{64})$", re.IGNORECASE)
_VERSION = re.compile(r"^\s*v?(\d+)\.(\d+)(?:\.(\d+))?\s*$", re.IGNORECASE)


class UpdateError(Exception):
    """Nie udało się sprawdzić aktualizacji (brak sieci, błąd serwera, nieczytelna odpowiedź)."""


@dataclass(frozen=True)
class Release:
    version: str                          # „2.3.8” – bez „v”
    tag: str                              # „v2.3.8”
    page_url: str                         # strona wydania na GitHubie
    notes: str = ""                       # opis zmian (Markdown)
    published: str = ""                   # data publikacji (RRRR-MM-DD)
    installer_url: str = ""               # bezpośredni link do instalatora .exe (pusty = brak w wydaniu)
    installer_size: int = 0
    installer_sha256: str = ""            # suma podana przez GitHuba (pusta = brak – pobieranie tylko w przeglądarce)

    @property
    def download_url(self) -> str:
        return self.installer_url or self.page_url


def parse_version(text: str | None) -> tuple[int, int, int] | None:
    """``"v2.3.8"`` / ``"2.3.8"`` / ``"2.4"`` → ``(2, 3, 8)``; inny tekst → ``None``."""
    m = _VERSION.match(text or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


def is_newer(latest: str, current: str = __version__) -> bool:
    """Czy ``latest`` jest nowsza od ``current``? Nieczytelny numer = nie."""
    a, b = parse_version(latest), parse_version(current)
    return a is not None and b is not None and a > b


def parse_release(data: dict) -> Release | None:
    """Odpowiedź ``releases/latest`` → ``Release``; wersja robocza, testowa albo bez numeru → ``None``."""
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = str(data.get("tag_name") or "")
    v = parse_version(tag)
    if v is None:
        return None
    installer, size, sha = "", 0, ""
    for a in data.get("assets") or ():
        name = str(a.get("name") or "")
        if name.lower().endswith(".exe") and "setup" in name.lower():
            installer, size = str(a.get("browser_download_url") or ""), int(a.get("size") or 0)
            m = _SHA256.match(str(a.get("digest") or ""))
            sha = m.group(1).lower() if m else ""
            break
    page = str(data.get("html_url") or "")
    if not page.startswith("https://"):
        page = RELEASES_URL
    if installer and not installer.startswith("https://"):
        installer, size, sha = "", 0, ""
    notes = _trim(str(data.get("body") or ""))
    return Release(version="{}.{}.{}".format(*v), tag=tag, page_url=page, notes=notes,
                   published=str(data.get("published_at") or "")[:10], installer_url=installer,
                   installer_size=size, installer_sha256=sha)


def _trim(notes: str) -> str:
    notes = notes.replace("\r\n", "\n").strip()
    if len(notes) > NOTES_LIMIT:
        notes = notes[:NOTES_LIMIT].rsplit("\n", 1)[0] + "\n\n…"
    return notes


def changes_since(changelog: str, latest: str, current: str = __version__) -> str:
    """Rozdziały ``CHANGELOG.md`` wersji nowszych od ``current``, do ``latest`` włącznie (od najnowszej)."""
    lo, hi = parse_version(current), parse_version(latest)
    if lo is None or hi is None:
        return ""
    text = changelog.replace("\r\n", "\n")
    heads = list(_HEADING.finditer(text))
    ends = [h.start() for h in heads[1:]] + [len(text)]
    return "\n\n".join(text[h.start():end].strip() for h, end in zip(heads, ends)
                       if lo < parse_version(h.group(1)) <= hi)


def _get(url: str, accept: str, opener, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{__version__}", "Accept": accept})
    try:
        with opener(req, timeout=timeout) as r:
            raw = r.read(MAX_BODY + 1)
    except urllib.error.HTTPError as e:
        raise UpdateError(f"HTTP {e.code}") from e
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", None) or e
        raise UpdateError(str(reason)) from e
    if len(raw) > MAX_BODY:
        raise UpdateError("response too large")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise UpdateError("invalid response") from e


def fetch_latest(opener=urllib.request.urlopen, timeout: float = TIMEOUT_S) -> Release:
    """Najnowsze wydanie z GitHuba. Błąd sieci albo odpowiedzi → ``UpdateError`` z krótkim opisem."""
    try:
        data = json.loads(_get(LATEST_API_URL, "application/vnd.github+json", opener, timeout))
    except ValueError as e:
        raise UpdateError("invalid response") from e
    rel = parse_release(data)
    if rel is None:
        raise UpdateError("no release")
    return rel


def fetch_update(opener=urllib.request.urlopen, timeout: float = TIMEOUT_S) -> Release:
    """``fetch_latest`` + lista zmian od zainstalowanej wersji. Bez ``CHANGELOG.md`` zostaje opis wydania."""
    rel = fetch_latest(opener, timeout)
    if not is_newer(rel.version):
        return rel
    try:
        notes = changes_since(_get(CHANGELOG_URL.format(tag=rel.tag), "text/plain", opener, timeout), rel.version)
    except UpdateError:
        notes = ""
    return replace(rel, notes=_trim(notes)) if notes else rel


# ---------------------------------------------------------------- „Aktualizuj”: pobranie i instalacja
def can_install(rel: Release) -> bool:
    """Czy program może zaktualizować się sam? Tylko wersja z instalatora (obok jest deinstalator Inno), instalator
    z wydań tego repozytorium i ze znaną sumą kontrolną – inaczej zostaje pobranie w przeglądarce."""
    return (os.name == "nt" and bool(getattr(sys, "frozen", False))
            and (Path(sys.executable).parent / "unins000.exe").is_file()
            and rel.installer_url.startswith(DOWNLOADS_URL) and rel.installer_size > 0
            and bool(rel.installer_sha256))


def _updates_dir() -> Path:
    return paths.local_root() / "updates"


def _order_file() -> Path:
    return _updates_dir() / "install.json"


def _installer_name(version: str) -> str:
    return f"Studio-HD-Setup-{version}.exe"


def download_installer(rel: Release, progress: Callable[[int], None] | None = None,
                       cancel: threading.Event | None = None, opener=urllib.request.urlopen) -> Path:
    """Instalator nowej wersji → plik na dysku (wznawianie, SHA-256). Pobrany wcześniej nie pobiera się drugi raz.
    Błąd → ``UpdateError``, przerwanie → ``stt_models.Cancelled``."""
    from studio_hd.video import stt_models as SM            # pobieranie plików wspólne z modelami mowy (bez Qt)
    dest = _updates_dir() / _installer_name(rel.version)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not (dest.is_file() and SM.sha_of(dest).hexdigest() == rel.installer_sha256):
            SM.fetch_file({"url": rel.installer_url, "size": rel.installer_size, "sha256": rel.installer_sha256},
                          dest, progress or (lambda n: None), cancel, opener)
    except (SM.DownloadError, OSError) as e:
        raise UpdateError(str(e)) from e
    return dest


def schedule_install(rel: Release, installer: Path) -> None:
    """Zlecenie dla ``run_scheduled_install``: instalacja po zakończeniu programu."""
    _order_file().write_text(json.dumps({"installer": installer.name, "sha256": rel.installer_sha256}),
                             encoding="utf-8")


def cancel_install() -> None:
    _order_file().unlink(missing_ok=True)


def run_scheduled_install(popen=subprocess.Popen) -> bool:
    """Uruchamia zleconą aktualizację (proces programu już się zakończył). ``False`` = nic nie zlecono,
    ``UpdateError`` = instalatora nie da się uruchomić. Zlecenie znika przed startem – nie powtórzy się samo."""
    try:
        order = json.loads(_order_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    except (OSError, ValueError) as e:
        cancel_install()
        raise UpdateError(str(e)) from e
    cancel_install()
    from studio_hd.video import stt_models as SM
    installer = _updates_dir() / Path(str(order.get("installer") or "")).name
    try:
        if SM.sha_of(installer).hexdigest() != order.get("sha256"):
            raise UpdateError("SHA-256")
        if os.name == "nt":                                 # instalator nie może wczytywać DLL z folderu programu
            import ctypes
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        popen([str(installer), "/SILENT", "/NORESTART", "/RELAUNCH=1", f"/LOG={_updates_dir() / 'install.log'}"],
              cwd=str(_updates_dir()), env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    except OSError as e:
        raise UpdateError(str(e)) from e
    return True


def cleanup_downloads(current: str = __version__) -> None:
    """Start programu: porzucone zlecenie i instalatory wersji już zainstalowanych (także niedokończone)."""
    try:
        cancel_install()
        for f in _updates_dir().glob("Studio-HD-Setup-*.exe*"):
            if not is_newer(f.name.removeprefix("Studio-HD-Setup-").split(".exe")[0], current):
                f.unlink()
    except OSError:                                         # np. instalator jeszcze kończy pracę – następnym razem
        pass


# ---------------------------------------------------------------- sprawdzanie automatyczne
def _bool(v) -> bool:
    return v in (True, "true", "True", "1", 1)


def auto_enabled(settings) -> bool:
    if os.environ.get("STUDIOHD_NO_UPDATE_CHECK") == "1":
        return False
    return _bool(settings.value(KEY_AUTO, DEFAULTS[KEY_AUTO]))


def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def auto_due(settings, now: _dt.datetime | None = None) -> bool:
    """Czy pora na sprawdzenie automatyczne: włączone i od ostatniego minęło ``AUTO_INTERVAL_H`` godzin."""
    if not auto_enabled(settings):
        return False
    now = now or _now()
    try:
        last = _dt.datetime.fromisoformat(str(settings.value(KEY_LAST, "") or ""))
    except ValueError:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=_dt.timezone.utc)
    if last > now:                       # zegar cofnięty – sprawdź od nowa
        return True
    return now - last >= _dt.timedelta(hours=AUTO_INTERVAL_H)


def mark_checked(settings, now: _dt.datetime | None = None) -> None:
    settings.setValue(KEY_LAST, (now or _now()).isoformat(timespec="seconds"))


def should_notify(rel: Release, settings, *, manual: bool, current: str = __version__) -> bool:
    """Pokazać okno nowej wersji? Ręcznie – zawsze, gdy nowsza; automatycznie – chyba że ją pominięto."""
    if not is_newer(rel.version, current):
        return False
    return manual or str(settings.value(KEY_SKIP, "") or "") != rel.version


def skip_version(settings, version: str) -> None:
    settings.setValue(KEY_SKIP, version)
