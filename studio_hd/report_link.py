"""Link „Zgłoś problem”: raport błędu w adresie formularza na stronie Studio-HD.

Przycisk w oknie błędu (i Pomoc → „Zgłoś problem…”) otwiera ``studio-hd.hdabek.com`` z raportem we **fragmencie**
adresu – fragment nie opuszcza przeglądarki (nie trafia do logów serwera ani do nagłówka ``Referer``). Strona
wypełnia nim formularz; użytkownik widzi całą treść, może ją poprawić albo usunąć i sam klika „Wyślij”.

Format ``v1`` (kontrakt ze stroną – zmiana wymaga nowej wersji formatu)::

    https://studio-hd.hdabek.com/[en]#zgloszenie=v1.<base64url bez "=" z deflate-raw z JSON-a w UTF-8>

JSON: ``v`` (1), ``app``, ``version``, opcjonalnie ``code``, ``message``, ``os``, ``when`` (ISO 8601 ze strefą),
``details`` (traceback), ``log`` (końcówka ``app.log``). Przed kodowaniem tekst jest anonimizowany (katalog domowy
→ ``~``, użytkownik Windows → ``<user>``, komputer → ``<pc>``, e-maile → ``<email>``). Gdy link przekroczyłby
``REPORT_URL_BUDGET``, przycinany jest najpierw ``log`` (zostają najnowsze wiersze), potem ``details`` (od góry –
koniec stosu jest ważniejszy), na końcu ``message``; pełny raport idzie wtedy do schowka.

Moduł nie importuje Qt na poziomie modułu (Qt tylko w ``open_report``).
"""
from __future__ import annotations

import base64
import datetime as _dt
import json
import logging
import os
import platform
import re
import zlib
from collections.abc import Callable
from pathlib import Path

from studio_hd import APP_NAME, REPORT_BASE_URL, __version__
from studio_hd import diagnostics as diag

log = logging.getLogger("studio_hd.report")

# Najdłuższy link otwierany przez ``QDesktopServices.openUrl``. Pomiar ``tools/report_url_limit.py``:
# Chrome przyjmuje ~32 600 znaków (limit wiersza poleceń procesu); Edge i Firefox – do zmierzenia, więc na razie 2000.
REPORT_URL_BUDGET = 2000
FRAGMENT_KEY = "zgloszenie"
FORMAT_VERSION = 1
HELP_LOG_LINES = 50          # Pomoc → „Zgłoś problem…”: ostatnie wiersze logu bieżącego uruchomienia

# limity pól po stronie strony – większych wartości nie ma sensu wysyłać
LIMITS = {"app": 40, "version": 40, "code": 40, "message": 300, "os": 120, "when": 40,
          "details": 8000, "log": 16000}
FIELDS = ("v", "app", "version", "code", "message", "os", "when", "details", "log")
TAIL_FIELDS = ("details", "log")        # przycinane od początku (zostaje koniec)
_ANONYMIZED = ("message", "details", "log")


# ---------------------------------------------------------------- anonimizacja
_EMAIL = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
# profil użytkownika Windows: C:\Users\<nazwa> – także z ukośnikami, z podwójnym „\\” (repr ścieżki w tracebacku)
# i z krótką nazwą 8.3 (np. JANKOW~1); nazwa ciągnie się do najbliższego znaku spoza nazw plików
_PROFILE = re.compile(r"\b[A-Za-z]:[\\/]+(?:Users|Documents and Settings)[\\/]+([^\\/\r\n\t\"'<>|:*?]+)",
                      re.IGNORECASE)
_SHARED_PROFILES = {"public", "default", "default user", "all users"}


def _environment() -> tuple[str, str, str]:
    home = os.environ.get("USERPROFILE") or str(Path.home())
    user = os.environ.get("USERNAME") or os.environ.get("USER") or Path(home).name
    computer = os.environ.get("COMPUTERNAME") or platform.node()
    return home, user, computer


def _whole_word(name: str) -> re.Pattern:
    return re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)


def anonymize(text: str, *, home: str | None = None, user: str | None = None, computer: str | None = None) -> str:
    """Usuwa z tekstu dane osobowe: katalog domowy → ``~``, nazwa użytkownika → ``<user>``,
    nazwa komputera → ``<pc>``, adresy e-mail → ``<email>``. Domyślne wartości – z bieżącego systemu."""
    if not text:
        return text
    env_home, env_user, env_computer = _environment()
    home = env_home if home is None else home
    user = env_user if user is None else user
    computer = env_computer if computer is None else computer
    text = _EMAIL.sub("<email>", text)                   # przed nazwą użytkownika – e-mail często ją zawiera
    if home and len(home) > 3:
        h = home.rstrip("\\/")
        for variant in {h, h.replace("\\", "/"), h.replace("\\", "\\\\")}:
            text = re.sub(re.escape(variant) + r"(?![\w.-])", "~", text, flags=re.IGNORECASE)
    text = _PROFILE.sub(lambda m: m.group(0) if m.group(1).lower() in _SHARED_PROFILES else "~", text)
    if computer and len(computer) >= 2:                  # przed użytkownikiem: „JAN-PC” to komputer, nie „Jan”
        text = _whole_word(computer).sub("<pc>", text)
    if user and len(user) >= 2:
        text = _whole_word(user).sub("<user>", text)
    return text


# ---------------------------------------------------------------- dane raportu
def os_label() -> str:
    """Np. ``Windows 11 (10.0.26200)``."""
    return f"{platform.system()} {platform.release()} ({platform.version()})".strip()


def _when(crash: dict | None) -> str:
    dt = None
    t = (crash or {}).get("time")
    if t:
        try:
            dt = _dt.datetime.fromisoformat(str(t))
        except ValueError:
            dt = None
    return (dt or _dt.datetime.now()).astimezone().isoformat(timespec="seconds")


def _crash_log(crash: dict) -> str:
    p = crash.get("log") or (Path(crash["dir"]) / "app.log" if crash.get("dir") else None)
    return diag.read_text(Path(p)) if p else ""


def _current_log(lines: int) -> str:
    ctx = diag._current
    if ctx is None:
        return ""
    text = diag.read_text(Path(ctx.log_path))
    keep = text.splitlines(keepends=True)[-lines:]
    return "".join(keep)


def _snap_tail(text: str) -> str:
    """Przycięty od początku tekst zaczyna się od pełnego wiersza (o ile zostaje choć jeden)."""
    i = text.find("\n")
    return text[i + 1:] if 0 <= i < len(text) - 1 else text


def _cap(key: str, value: str) -> tuple[str, bool]:
    limit = LIMITS.get(key)
    if limit is None or len(value) <= limit:
        return value, False
    if key in TAIL_FIELDS:
        return _snap_tail(value[-limit:]), True
    return value[:limit], True


def _payload(crash: dict | None) -> tuple[dict, bool]:
    """Raport (pola w stałej kolejności, bez pustych) i czy coś przycięto do limitów strony."""
    if crash:
        raw = {"code": crash.get("code"), "message": crash.get("message"), "details": crash.get("details"),
               "log": _crash_log(crash)}
    else:
        raw = {"log": _current_log(HELP_LOG_LINES)}
    raw.update(v=FORMAT_VERSION, app=APP_NAME, version=__version__, os=os_label(), when=_when(crash))
    payload, cut = {}, False
    for key in FIELDS:
        value = raw.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, str):
            value = value.strip("\r\n") if key in TAIL_FIELDS else value.strip()
            if key in _ANONYMIZED:
                value = anonymize(value)
            value, c = _cap(key, value)
            cut |= c
            if not value:
                continue
        payload[key] = value
    return payload, cut


def build_report_payload(crash: dict | None) -> dict:
    """Raport do linku: z opisu błędu (``diagnostics.analyze_run`` / okno błędu) albo – dla ``None`` – wersja,
    system i ostatnie wiersze logu bieżącego uruchomienia (Pomoc → „Zgłoś problem…”). Już zanonimizowany."""
    return _payload(crash)[0]


# ---------------------------------------------------------------- kodowanie
def encode_report(payload: dict) -> str:
    """``v1.`` + base64url (bez ``=``) z deflate-raw z JSON-a w UTF-8."""
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    z = zlib.compressobj(9, zlib.DEFLATED, -15)
    packed = z.compress(data) + z.flush()
    return f"v{FORMAT_VERSION}." + base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")


def decode_report(value: str) -> dict:
    """Odwrotność ``encode_report`` (testy, diagnostyka). Rzuca ``ValueError`` przy złym formacie."""
    prefix = f"v{FORMAT_VERSION}."
    if not value.startswith(prefix):
        raise ValueError("nieznana wersja formatu raportu")
    body = value[len(prefix):]
    try:
        packed = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        return json.loads(zlib.decompress(packed, -15).decode("utf-8"))
    except (ValueError, zlib.error) as e:
        raise ValueError(f"uszkodzony raport: {e}") from e


def report_base_url(lang: str) -> str:
    return REPORT_BASE_URL + ("en" if lang == "en" else "") + f"#{FRAGMENT_KEY}="


# ---------------------------------------------------------------- dopasowanie do budżetu
def _fit(payload: dict, key: str, fits: Callable[[dict], bool], from_end: bool) -> None:
    """Najdłuższa wartość pola, z którą raport mieści się w budżecie (wyszukiwanie binarne po liczbie znaków).
    ``from_end``: zostaje koniec tekstu (log, stos), inaczej początek (komunikat, z „…”)."""
    text = payload[key]

    def cut(k: int) -> str:
        if k >= len(text):
            return text
        return text[-k:] if from_end else text[:k].rstrip() + "…"

    def trial(k: int) -> dict:
        p = dict(payload)
        if k <= 0:
            p.pop(key)
        else:
            p[key] = cut(k)
        return p

    lo, hi = 0, len(text)
    if not fits(trial(lo)):          # nawet bez tego pola się nie mieści – usuń je i przejdź do następnego
        payload.pop(key)
        return
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if fits(trial(mid)):
            lo = mid
        else:
            hi = mid - 1
    if lo <= 0:
        payload.pop(key)
        return
    value = cut(lo)
    if from_end:
        snapped = _snap_tail(value)
        if snapped != value and fits({**payload, key: snapped}):
            value = snapped
    payload[key] = value


def build_report_url(crash: dict | None, lang: str, budget: int = REPORT_URL_BUDGET) -> tuple[str, bool]:
    """Adres formularza z raportem i informacja, czy raport przycięto (wtedy pełny raport warto dać do schowka).
    ``v``, ``app``, ``version``, ``code``, ``os`` i ``when`` nie są przycinane nigdy."""
    payload, cut = _payload(crash)
    base = report_base_url(lang)

    def fits(p: dict) -> bool:
        return len(base) + len(encode_report(p)) <= budget

    for key, from_end in (("log", True), ("details", True), ("message", False)):
        if fits(payload):
            break
        if key in payload:
            cut = True
            _fit(payload, key, fits, from_end)
    return base + encode_report(payload), cut


# ---------------------------------------------------------------- pełny raport (schowek)
def help_report_text() -> str:
    """Raport bez błędu (Pomoc → „Zgłoś problem…”): wersja, system, końcówka logu bieżącego uruchomienia."""
    from studio_hd.i18n import tr
    parts = [f"{APP_NAME} {__version__} – {tr('Zgłoś problem')}", "", "--- System ---",
             diag.format_info(diag.system_info())]
    tail = _current_log(HELP_LOG_LINES).rstrip("\r\n")
    if tail:
        parts += ["", f"--- {tr('Ostatnie linie logu')} ---", tail]
    return "\n".join(parts) + "\n"


def open_report(crash: dict | None, full_report: str | None = None) -> tuple[bool, bool]:
    """Otwiera formularz zgłoszenia w przeglądarce. Gdy raport nie zmieścił się w linku, pełny (zanonimizowany)
    raport trafia do schowka; gdy przeglądarki nie da się otworzyć – sam link. Zwraca ``(otwarto, przycięto)``."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices, QGuiApplication

    from studio_hd.i18n import language
    url, cut = build_report_url(crash, language())
    clipboard = QGuiApplication.clipboard()
    if cut:
        if full_report is None:
            full_report = help_report_text() if crash is None else diag.build_report(crash)
        clipboard.setText(anonymize(full_report))
    opened = bool(QDesktopServices.openUrl(QUrl(url)))
    if not opened:
        clipboard.setText(url)
    log.info("Zgłoś problem: link %d znaków%s%s", len(url), ", przycięty" if cut else "",
                  "" if opened else ", nie udało się otworzyć przeglądarki")
    return opened, cut
