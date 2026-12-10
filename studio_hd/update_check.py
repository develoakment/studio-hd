"""Sprawdzanie aktualizacji: najnowsze wydanie Studio-HD na GitHub Releases.

Program pyta ``api.github.com`` o ostatnie wydanie (``releases/latest`` – bez wersji roboczych i testowych)
i porównuje jego numer (tag ``vX.Y.Z``) z ``__version__``. Wysyła tylko zwykłe zapytanie HTTPS z nagłówkiem
``User-Agent: Studio-HD/<wersja>`` – żadnych danych o użytkowniku, komputerze ani projektach.

Automatycznie najwyżej raz na ``AUTO_INTERVAL_H`` godzin, po starcie programu (Ustawienia → Ogólne →
„Sprawdzaj aktualizacje przy starcie”, domyślnie włączone); ręcznie: Pomoc → „Sprawdź aktualizacje…”.
Wersję pominiętą w oknie nowej wersji („Pomiń tę wersję”) pomija tylko sprawdzanie automatyczne.
``STUDIOHD_NO_UPDATE_CHECK=1`` wyłącza sprawdzanie automatyczne (testy, selftest).

Moduł nie importuje Qt (okno i wątek – ``ui/update_dialog.py``).
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from studio_hd import APP_NAME, SOURCE_URL, __version__

_REPO = SOURCE_URL.rstrip("/").removeprefix("https://github.com/")
LATEST_API_URL = f"https://api.github.com/repos/{_REPO}/releases/latest"
RELEASES_URL = f"{SOURCE_URL.rstrip('/')}/releases/latest"       # strona wydania w przeglądarce
TIMEOUT_S = 10
AUTO_INTERVAL_H = 24
MAX_BODY = 512 * 1024                    # odpowiedź API to kilka KB; więcej = coś jest nie tak
NOTES_LIMIT = 6000                       # opis zmian w oknie nowej wersji

# klucze ustawień (QSettings)
KEY_AUTO = "update/auto_check"
KEY_LAST = "update/last_check"           # ISO 8601 z ostatniego udanego sprawdzenia automatycznego
KEY_SKIP = "update/skip_version"
DEFAULTS = {KEY_AUTO: True}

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
    installer, size = "", 0
    for a in data.get("assets") or ():
        name = str(a.get("name") or "")
        if name.lower().endswith(".exe") and "setup" in name.lower():
            installer, size = str(a.get("browser_download_url") or ""), int(a.get("size") or 0)
            break
    page = str(data.get("html_url") or "")
    if not page.startswith("https://"):
        page = RELEASES_URL
    if installer and not installer.startswith("https://"):
        installer, size = "", 0
    notes = str(data.get("body") or "").replace("\r\n", "\n").strip()
    if len(notes) > NOTES_LIMIT:
        notes = notes[:NOTES_LIMIT].rsplit("\n", 1)[0] + "\n\n…"
    return Release(version="{}.{}.{}".format(*v), tag=tag, page_url=page, notes=notes,
                   published=str(data.get("published_at") or "")[:10], installer_url=installer,
                   installer_size=size)


def fetch_latest(opener=urllib.request.urlopen, timeout: float = TIMEOUT_S) -> Release:
    """Najnowsze wydanie z GitHuba. Błąd sieci albo odpowiedzi → ``UpdateError`` z krótkim opisem."""
    req = urllib.request.Request(LATEST_API_URL, headers={
        "User-Agent": f"{APP_NAME}/{__version__}", "Accept": "application/vnd.github+json"})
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
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise UpdateError("invalid response") from e
    rel = parse_release(data)
    if rel is None:
        raise UpdateError("no release")
    return rel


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
