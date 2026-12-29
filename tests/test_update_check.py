"""Sprawdzanie aktualizacji (GitHub Releases): numery wersji, odpowiedź API, harmonogram, okno i menu Pomoc.
Żaden test nie łączy się z siecią – zapytanie jest podstawione."""
from __future__ import annotations

import datetime as dt
import io
import json
import time
import urllib.error

import pytest
from PySide6.QtCore import QSettings

from studio_hd import __version__
from studio_hd import update_check as U

UTC = dt.timezone.utc


def _api(tag="v9.0.1", **kw) -> dict:
    d = {"tag_name": tag, "html_url": "https://github.com/develoakment/studio-hd/releases/tag/" + tag,
         "draft": False, "prerelease": False, "published_at": "2026-12-12T10:00:00Z",
         "body": "- **Nowość**: coś\r\n- poprawka",
         "assets": [{"name": "SHA256SUMS.txt", "size": 200,
                     "browser_download_url": "https://github.com/x/SHA256SUMS.txt"},
                    {"name": f"Studio-HD-Setup-{tag[1:]}.exe", "size": 82_600_000,
                     "browser_download_url": f"https://github.com/x/Studio-HD-Setup-{tag[1:]}.exe"}]}
    d.update(kw)
    return d


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _opener(payload: bytes | Exception, seen: list | None = None):
    def opener(req, timeout=None):
        if seen is not None:
            seen.append((req, timeout))
        if isinstance(payload, Exception):
            raise payload
        return _Resp(payload)
    return opener


class _Settings(dict):
    def value(self, key, default=None, type=None):  # noqa: A002 - jak QSettings.value
        return self.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - jak QSettings.setValue
        self[key] = value


# ---------------------------------------------------------------- numery wersji
@pytest.mark.parametrize("text, expected", [("v2.3.8", (2, 3, 8)), ("2.3.8", (2, 3, 8)), (" V2.4 ", (2, 4, 0)),
                                            ("2.10.0", (2, 10, 0)), ("", None), (None, None), ("v2.3.8-beta", None),
                                            ("latest", None)])
def test_parse_version(text, expected):
    assert U.parse_version(text) == expected


def test_is_newer_compares_numerically():
    assert U.is_newer("v2.10.0", "2.9.9")
    assert U.is_newer("2.3.8", "2.3.7")
    assert U.is_newer("v2.3.10", "2.3.9")                    # 10 > 9, nie jak tekst
    assert not U.is_newer("v2.3.7", "2.3.7")
    assert not U.is_newer("2.3.6", "2.3.7")
    assert not U.is_newer("nonsense", "2.3.7")
    assert U.is_newer("v99.0.0")                       # domyślnie względem bieżącej wersji programu
    assert not U.is_newer(__version__)


# ---------------------------------------------------------------- odpowiedź API
def test_parse_release_picks_installer_and_notes():
    r = U.parse_release(_api("v2.3.8"))
    assert r.version == "2.3.8" and r.tag == "v2.3.8" and r.published == "2026-12-12"
    assert r.installer_url.endswith("Studio-HD-Setup-2.3.8.exe") and r.installer_size == 82_600_000
    assert r.download_url == r.installer_url
    assert r.notes == "- **Nowość**: coś\n- poprawka"


def test_parse_release_rejects_drafts_prereleases_and_bad_tags():
    assert U.parse_release(_api(draft=True)) is None
    assert U.parse_release(_api(prerelease=True)) is None
    assert U.parse_release(_api(tag_name="nightly")) is None
    assert U.parse_release([]) is None


def test_parse_release_without_installer_or_with_unsafe_links_uses_page():
    r = U.parse_release(_api(assets=[]))
    assert r.installer_url == "" and r.download_url == r.page_url
    r = U.parse_release(_api(html_url="javascript:alert(1)",
                             assets=[{"name": "Studio-HD-Setup.exe", "browser_download_url": "http://x/a.exe"}]))
    assert r.page_url == U.RELEASES_URL and r.installer_url == "" and r.download_url == U.RELEASES_URL


def test_parse_release_trims_long_notes():
    r = U.parse_release(_api(body="\n".join(f"- wiersz {i}" for i in range(2000))))
    assert len(r.notes) <= U.NOTES_LIMIT + 5 and r.notes.endswith("…")


def test_fetch_latest_sends_only_version_user_agent():
    seen = []
    r = U.fetch_latest(opener=_opener(json.dumps(_api("v3.0.0")).encode(), seen))
    assert r.version == "3.0.0"
    req, timeout = seen[0]
    assert req.full_url == U.LATEST_API_URL == "https://api.github.com/repos/develoakment/studio-hd/releases/latest"
    assert req.get_header("User-agent") == f"Studio-HD/{__version__}"
    assert req.data is None and timeout == U.TIMEOUT_S


@pytest.mark.parametrize("payload, msg", [
    (urllib.error.HTTPError(U.LATEST_API_URL, 404, "Not Found", {}, None), "HTTP 404"),
    (urllib.error.URLError("getaddrinfo failed"), "getaddrinfo failed"),
    (TimeoutError("timed out"), "timed out"),
    (b"<html>nie JSON</html>", "invalid response"),
    (b"\xff\xfe", "invalid response"),
    (json.dumps(_api(draft=True)).encode(), "no release"),
    (b"x" * (U.MAX_BODY + 10), "response too large"),
])
def test_fetch_latest_errors(payload, msg):
    with pytest.raises(U.UpdateError, match=msg):
        U.fetch_latest(opener=_opener(payload))


# ---------------------------------------------------------------- sprawdzanie automatyczne
def test_auto_due_once_a_day(monkeypatch):
    monkeypatch.delenv("STUDIOHD_NO_UPDATE_CHECK", raising=False)
    s = _Settings()
    now = dt.datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    assert U.auto_due(s, now)                                      # nigdy nie sprawdzano
    U.mark_checked(s, now)
    assert s[U.KEY_LAST] == "2026-12-10T12:00:00+00:00"
    assert not U.auto_due(s, now + dt.timedelta(hours=23))
    assert U.auto_due(s, now + dt.timedelta(hours=24))
    assert U.auto_due(s, now - dt.timedelta(hours=1))              # zegar cofnięty
    s[U.KEY_LAST] = "zepsute"
    assert U.auto_due(s, now)
    s[U.KEY_LAST] = "2026-12-10T12:00:00"                          # bez strefy = UTC
    assert not U.auto_due(s, now)
    s[U.KEY_AUTO] = "false"                                        # QSettings z pliku .ini zwraca tekst
    assert not U.auto_due(s, now + dt.timedelta(days=5))


def test_env_disables_auto_check(monkeypatch):
    monkeypatch.setenv("STUDIOHD_NO_UPDATE_CHECK", "1")
    assert not U.auto_enabled(_Settings()) and not U.auto_due(_Settings())


def test_should_notify_respects_skip_only_when_automatic():
    s = _Settings()
    rel = U.parse_release(_api("v99.0.0"))
    assert U.should_notify(rel, s, manual=False)
    U.skip_version(s, "99.0.0")
    assert not U.should_notify(rel, s, manual=False)
    assert U.should_notify(rel, s, manual=True)
    assert U.should_notify(U.parse_release(_api("v99.0.1")), s, manual=False)     # kolejna wersja – znów
    old = U.parse_release(_api("v" + __version__))
    assert not U.should_notify(old, s, manual=True)


# ---------------------------------------------------------------- wątek tła i okno
def _wait(qapp, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while not cond():
        qapp.processEvents()
        assert time.monotonic() < end, "nie doczekano się wyniku"
        time.sleep(0.01)


def test_checker_signals(qapp):
    from studio_hd.ui.update_dialog import UpdateChecker
    got = []

    def run(fetch, manual):
        c = UpdateChecker(fetch=fetch)
        c.found.connect(lambda r, m: got.append(("found", r.version, m)))
        c.up_to_date.connect(lambda r, m: got.append(("none", r.version, m)))
        c.failed.connect(lambda e, m: got.append(("failed", e, m)))
        c.check(manual=manual)
        c.check(manual=False)              # w trakcie – dołącza się, nie zeruje „ręcznie”
        _wait(qapp, lambda: not c.busy)
        return c

    run(lambda: U.parse_release(_api("v99.0.0")), True)
    run(lambda: U.parse_release(_api("v" + __version__)), False)

    def boom():
        raise U.UpdateError("HTTP 404")
    run(boom, True)

    def crash():
        raise ValueError("nieoczekiwany")
    run(crash, False)
    assert got == [("found", "99.0.0", True), ("none", __version__, False), ("failed", "HTTP 404", True),
                   ("failed", "nieoczekiwany", False)]


def test_update_dialog_buttons(qapp, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from studio_hd.ui.update_dialog import UpdateDialog
    from tests.test_ui import _all_buttons_without_tip
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    rel = U.parse_release(_api("v99.0.0"))
    dlg = UpdateDialog(rel)
    assert _all_buttons_without_tip(dlg) == []
    assert "99.0.0" in dlg.title.text() and __version__ in dlg.info.text() and "2026-12-12" in dlg.info.text()
    assert "Nowość" in dlg.notes.toPlainText()
    assert "83 MB" in dlg.b_download.text() and dlg.b_download.isDefault()
    dlg.b_download.click()
    assert dlg.choice == "download" and opened == [rel.installer_url]
    dlg = UpdateDialog(rel)
    dlg.b_page.click()
    assert opened[-1] == rel.page_url and dlg.choice == "later"
    dlg.b_skip.click()
    assert dlg.choice == "skip"


def test_update_dialog_browser_failure_copies_link(qapp, monkeypatch):
    from PySide6.QtGui import QDesktopServices, QGuiApplication
    from studio_hd.ui.update_dialog import UpdateDialog
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: False)
    rel = U.parse_release(_api("v99.0.0", assets=[], body=""))
    dlg = UpdateDialog(rel)
    assert dlg.notes is None
    dlg.b_download.click()
    assert dlg.choice == "later" and QGuiApplication.clipboard().text() == rel.page_url
    assert rel.page_url in dlg.hint.text()


# ---------------------------------------------------------------- okno programu
def _window(tmp_path):
    from studio_hd.app import create_app
    create_app([])
    from studio_hd.core.assets_db import AssetLibrary
    from studio_hd.ui.main_window import MainWindow
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    return MainWindow(settings=settings, library=AssetLibrary(tmp_path / "lib"))


def test_help_menu_and_manual_check(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from studio_hd.ui import main_window as MW
    from studio_hd.ui.tips import describe
    w = _window(tmp_path)
    acts = [a for m in w.menuBar().findChildren(MW.QMenu) for a in m.actions() if a.text() == "Sprawdź aktualizacje…"]
    assert len(acts) == 1 and "GitHub" in (describe(acts[0]) or "")

    shown, infos = [], []
    monkeypatch.setattr(MW.UpdateDialog, "exec", lambda self: shown.append(self.rel.version) or 0)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: infos.append(a[2]))
    U.skip_version(w.settings, "99.0.0")
    w.updates._fetch = lambda: U.parse_release(_api("v99.0.0"))
    acts[0].trigger()
    _wait(qapp, lambda: shown)
    assert shown == ["99.0.0"]                                     # ręcznie – mimo pominięcia
    assert w.settings.value(U.KEY_LAST) is None                    # ręczne nie przesuwa harmonogramu
    w.updates._fetch = lambda: U.parse_release(_api("v" + __version__))
    w.check_updates()
    _wait(qapp, lambda: infos)
    assert __version__ in infos[0]


def test_automatic_check_respects_skip_and_shows_once(qapp, tmp_path, monkeypatch):
    from studio_hd.ui import main_window as MW
    w = _window(tmp_path)
    shown = []
    monkeypatch.setattr(MW.UpdateDialog, "exec", lambda self: shown.append(self.rel.version) or 0)
    rel = U.parse_release(_api("v99.0.0"))
    U.skip_version(w.settings, "99.0.0")
    w._update_found(rel, False)
    assert shown == [] and w.settings.value(U.KEY_LAST)            # pominięta – bez okna, sprawdzenie zapisane
    w.settings.remove(U.KEY_SKIP)
    w._update_found(rel, False)
    w._update_found(rel, False)
    assert shown == ["99.0.0"]                                     # raz na uruchomienie
    w._update_failed("HTTP 404", False)                            # automatycznie – po cichu


def test_skip_choice_is_saved(qapp, tmp_path, monkeypatch):
    from studio_hd.ui import main_window as MW

    def exec_skip(self):
        self.choice = "skip"
        return 0
    w = _window(tmp_path)
    monkeypatch.setattr(MW.UpdateDialog, "exec", exec_skip)
    w._update_found(U.parse_release(_api("v99.0.0")), True)
    assert w.settings.value(U.KEY_SKIP) == "99.0.0"


def test_settings_toggle_roundtrip(qapp, tmp_path):
    from studio_hd.ui.settings_dialog import SettingsDialog, _defaults
    w = _window(tmp_path)
    assert _defaults()[U.KEY_AUTO] is True
    dlg = SettingsDialog(w.settings, w)
    page = dlg.page("general")
    assert page.auto_update.isChecked()
    page.auto_update.setChecked(False)
    page.save(w.settings)
    assert w.settings.value(U.KEY_AUTO) in (False, "false")
    page.load(w.settings)
    assert not page.auto_update.isChecked()
