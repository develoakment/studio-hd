"""Sprawdzanie aktualizacji (GitHub Releases): numery wersji, odpowiedź API, harmonogram, okno i menu Pomoc.
Żaden test nie łączy się z siecią – zapytanie jest podstawione."""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import threading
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


# ---------------------------------------------------------------- zmiany od zainstalowanej wersji
CHANGELOG = """# Zmiany

## 3.2.0 – (w przygotowaniu)

- jeszcze nie wydane

## 3.1.10 – 2027-01-03

- **Trzecia**

## 3.1.9 – 2027-01-02

- Druga

## 3.1.8 – 2027-01-01

- Pierwsza
"""


def test_changes_since_covers_all_newer_versions():
    out = U.changes_since(CHANGELOG.replace("\n", "\r\n"), "3.1.10", current="3.1.8")
    assert out == "## 3.1.10 – 2027-01-03\n\n- **Trzecia**\n\n## 3.1.9 – 2027-01-02\n\n- Druga"
    assert U.changes_since(CHANGELOG, "3.1.10", current="3.1.10") == ""
    assert U.changes_since("bez nagłówków", "3.1.10", current="3.1.8") == ""


def test_real_changelog_is_readable_for_the_window():
    from tests.conftest import ROOT
    out = U.changes_since((ROOT / "CHANGELOG.md").read_text("utf-8"), "2.3.11", current="2.3.9")
    assert out.startswith("## 2.3.11 ") and "## 2.3.10 " in out and "## 2.3.9 " not in out and "## 2.3.12" not in out


def _routes(routes: dict, seen: list | None = None):
    def opener(req, timeout=None):
        if seen is not None:
            seen.append(req.full_url)
        return _opener(routes[req.full_url])(req, timeout)
    return opener


def test_fetch_update_shows_changelog_or_falls_back_to_release_notes():
    log_url = "https://raw.githubusercontent.com/develoakment/studio-hd/v99.0.0/CHANGELOG.md"
    api = json.dumps(_api("v99.0.0")).encode()
    r = U.fetch_update(_routes({U.LATEST_API_URL: api, log_url: CHANGELOG.encode()}))
    assert r.version == "99.0.0" and r.notes.startswith("## 3.2.0") and "Pierwsza" in r.notes
    r = U.fetch_update(_routes({U.LATEST_API_URL: api, log_url: urllib.error.URLError("brak")}))
    assert "Nowość" in r.notes
    seen = []
    U.fetch_update(_routes({U.LATEST_API_URL: json.dumps(_api("v" + __version__)).encode()}, seen))
    assert seen == [U.LATEST_API_URL]                              # najnowsza – bez drugiego zapytania


# ---------------------------------------------------------------- „Aktualizuj”
DATA = b"MZ" + bytes(range(256)) * 9000                            # ~2,3 MB – kilka porcji pobierania


def _installable(data: bytes = DATA, tag: str = "v99.0.0", **asset) -> U.Release:
    a = {"name": f"Studio-HD-Setup-{tag[1:]}.exe", "size": len(data),
         "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
         "browser_download_url": f"{U.DOWNLOADS_URL}{tag}/Studio-HD-Setup-{tag[1:]}.exe", **asset}
    return U.parse_release(_api(tag, assets=[a]))


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """Program „z instalatora”: wersja spakowana z deinstalatorem Inno obok."""
    import sys
    app = tmp_path / "app"
    app.mkdir()
    (app / "unins000.exe").write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(app / "Studio-HD.exe"))
    return app


def test_can_install_only_installed_program_and_verified_file(installed):
    assert U.can_install(_installable())
    assert not U.can_install(_installable(digest=None))            # bez sumy kontrolnej
    assert not U.can_install(_installable(digest="md5:abc"))
    assert not U.can_install(_installable(browser_download_url="https://github.com/inny/repo/releases/download/"
                                                               "v99.0.0/Studio-HD-Setup-99.0.0.exe"))
    (installed / "unins000.exe").unlink()                          # kopia folderu programu
    assert not U.can_install(_installable())


def test_can_install_not_from_source():
    assert not U.can_install(_installable())


def test_download_installer_verifies_and_reuses(tmp_path):
    rel, got, calls = _installable(), [], []

    def opener(req, timeout=None):
        calls.append(req.full_url)
        return _Resp(DATA)
    path = U.download_installer(rel, got.append, opener=opener)
    assert path.read_bytes() == DATA and got[-1] == len(DATA) and len(got) > 2
    assert U.download_installer(rel, opener=opener) == path and len(calls) == 1      # już pobrany
    path.write_bytes(b"podmieniony")
    assert U.download_installer(rel, opener=opener).read_bytes() == DATA and len(calls) == 2


def test_download_installer_rejects_wrong_checksum_and_network_error():
    rel = _installable()
    with pytest.raises(U.UpdateError):
        U.download_installer(rel, opener=lambda req, timeout=None: _Resp(b"x" * len(DATA)))
    assert not list(U._updates_dir().glob("*.exe*"))
    with pytest.raises(U.UpdateError, match="getaddrinfo"):
        U.download_installer(rel, opener=_opener(urllib.error.URLError("getaddrinfo failed")))


def test_scheduled_install_runs_once_and_checks_file():
    rel, runs = _installable(), []
    assert U.run_scheduled_install(popen=lambda *a, **k: runs.append(a)) is False      # nic nie zlecono
    path = U.download_installer(rel, opener=_opener(DATA))
    U.schedule_install(rel, path)
    assert U.run_scheduled_install(popen=lambda args, **k: runs.append((args, k))) is True
    args, kw = runs.pop()
    assert args[:4] == [str(path), "/SILENT", "/NORESTART", "/RELAUNCH=1"]
    assert kw["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert U.run_scheduled_install(popen=lambda *a, **k: runs.append(a)) is False and not runs
    U.schedule_install(rel, path)
    path.write_bytes(b"podmieniony po pobraniu")
    with pytest.raises(U.UpdateError):
        U.run_scheduled_install(popen=lambda *a, **k: runs.append(a))
    assert not runs and U.run_scheduled_install() is False


def test_cleanup_downloads_keeps_only_newer():
    d = U._updates_dir()
    d.mkdir(parents=True)
    for n in ("Studio-HD-Setup-2.3.11.exe", "Studio-HD-Setup-2.3.12.exe.part", "Studio-HD-Setup-2.3.13.exe",
              "install.json", "install.log"):
        (d / n).write_bytes(b"x")
    U.cleanup_downloads(current="2.3.12")
    assert sorted(f.name for f in d.iterdir()) == ["Studio-HD-Setup-2.3.13.exe", "install.log"]


def test_launch_reports_installer_that_does_not_start(monkeypatch):
    from studio_hd import diagnostics, launch
    boxes = []
    monkeypatch.setattr(diagnostics, "native_message_box", lambda title, text: boxes.append(text))
    launch._install_update()
    assert boxes == []                                             # nic nie zlecono – cisza
    rel = _installable()
    path = U.download_installer(rel, opener=_opener(DATA))
    U.schedule_install(rel, path)
    path.unlink()                                                  # np. antywirus
    launch._install_update()
    assert len(boxes) == 1 and U.RELEASES_URL in boxes[0]


def test_dialog_update_downloads_with_progress(qapp, installed, tmp_path):
    from studio_hd.ui.update_dialog import UpdateDialog
    from tests.test_ui import _all_buttons_without_tip
    rel, go = _installable(), threading.Event()

    def download(r, progress, cancel):
        progress(r.installer_size // 2)
        assert go.wait(5)
        return tmp_path / "setup.exe"
    dlg = UpdateDialog(rel, download=download)
    assert dlg.can_install and dlg.b_download.text().startswith("Aktualizuj") and dlg.b_download.isDefault()
    assert _all_buttons_without_tip(dlg) == [] and dlg.bar.isHidden()
    dlg.b_download.click()
    _wait(qapp, lambda: dlg.bar.value() == 500)
    assert not dlg.bar.isHidden() and not dlg.b_download.isEnabled() and not dlg.b_skip.isEnabled()
    assert dlg.b_later.text() == "Anuluj" and _all_buttons_without_tip(dlg) == []
    go.set()
    _wait(qapp, lambda: dlg.choice == "install")
    assert dlg.installer == tmp_path / "setup.exe" and dlg.result() == dlg.DialogCode.Accepted


def test_dialog_cancel_and_failed_download_stay_open(qapp, installed):
    from studio_hd.ui.update_dialog import UpdateDialog

    def slow(r, progress, cancel):
        assert cancel.wait(5)
        raise RuntimeError("przerwane")
    dlg = UpdateDialog(_installable(), download=slow)
    dlg.show()
    dlg.b_download.click()
    dlg.b_later.click()                                            # „Anuluj” – przerywa, okno zostaje
    _wait(qapp, lambda: dlg.b_download.isEnabled())
    assert dlg.isVisible() and dlg.choice == "later" and dlg.b_later.text() == "Później" and dlg.bar.isHidden()
    assert "przerwane" not in dlg.hint.text()

    def broken(r, progress, cancel):
        raise U.UpdateError("HTTP 503")
    dlg._download_fn = broken
    dlg.b_download.click()
    _wait(qapp, lambda: dlg.b_download.isEnabled())
    assert dlg.isVisible() and "HTTP 503" in dlg.hint.text() and dlg.choice == "later"
    dlg.b_later.click()
    assert not dlg.isVisible()


def _exec_install(path):
    def fake(self):
        self.choice, self.installer = "install", path
        return 1
    return fake


def test_update_from_welcome_window_ends_program(qapp, tmp_path, monkeypatch):
    """Okno nowej wersji pokazuje się nad powitalnym; „Aktualizuj” zamyka powitalne, więc program się kończy."""
    from PySide6.QtCore import QTimer
    from studio_hd.ui import main_window as MW
    w, rel, parents = _window(tmp_path), _installable(), []
    path = U.download_installer(rel, opener=_opener(DATA))
    fake = _exec_install(path)
    monkeypatch.setattr(MW.UpdateDialog, "exec", lambda self: parents.append(self.parentWidget()) or fake(self))
    QTimer.singleShot(100, w, lambda: w._update_found(rel, False))
    assert w.start(startup=True) is False                          # run_app kończy wtedy program
    assert len(parents) == 1 and isinstance(parents[0], MW.StartDialog)
    runs = []
    assert U.run_scheduled_install(popen=lambda *a, **k: runs.append(a)) and len(runs) == 1


def test_update_closes_main_window_unless_user_keeps_unsaved_project(qapp, tmp_path, monkeypatch):
    from studio_hd.ui import main_window as MW
    w, rel = _window(tmp_path), _installable()
    path = U.download_installer(rel, opener=_opener(DATA))
    monkeypatch.setattr(MW.UpdateDialog, "exec", _exec_install(path))
    w.show()
    monkeypatch.setattr(w, "_confirm_discard", lambda: False)      # „Anuluj” w pytaniu o zapis
    w._update_found(rel, True)
    assert w.isVisible() and not U._order_file().exists() and "99.0.0" in w.statusBar().currentMessage()
    monkeypatch.setattr(w, "_confirm_discard", lambda: True)
    w._update_found(rel, True)
    assert not w.isVisible() and U._order_file().exists()


def test_automatic_window_waits_for_loading_and_other_dialogs(qapp, tmp_path, monkeypatch):
    from studio_hd.ui import main_window as MW
    w, shown, later = _window(tmp_path), [], []
    monkeypatch.setattr(MW.UpdateDialog, "exec", lambda self: shown.append(1) or 0)
    monkeypatch.setattr(MW.QTimer, "singleShot", lambda ms, ctx, fn: later.append(fn))
    monkeypatch.setattr(MW.L, "current", lambda: object())         # trwa otwieranie projektu
    w._update_found(_installable(), False)
    assert shown == [] and len(later) == 1
    monkeypatch.setattr(MW.L, "current", lambda: None)
    later.pop()()
    assert shown == [1]


def test_auto_check_runs_once_a_day(qapp, tmp_path, monkeypatch):
    monkeypatch.delenv("STUDIOHD_NO_UPDATE_CHECK", raising=False)
    w, calls = _window(tmp_path), []
    monkeypatch.setattr(w.updates, "check", lambda manual: calls.append(manual))
    w.auto_check_updates()
    U.mark_checked(w.settings)
    w.auto_check_updates()
    assert calls == [False]


def test_installer_and_program_agree_on_mutex_and_switches():
    from tests.conftest import ROOT
    iss = (ROOT / "packaging" / "installer.iss").read_text("utf-8-sig")
    app = (ROOT / "studio_hd" / "app.py").read_text("utf-8")
    assert '"StudioHD-Running"' in app and "CheckForMutexes('StudioHD-Running')" in iss
    assert "{param:RELAUNCH|0}" in iss and "Check: UpdateFromApp" in iss
