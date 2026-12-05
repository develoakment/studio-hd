"""„Zgłoś problem”: raport w linku do formularza na stronie (format ``v1`` – kontrakt ze stroną studio-hd)."""
from __future__ import annotations

import json
import random
import string

import pytest

from studio_hd import REPORT_BASE_URL, __version__
from studio_hd import diagnostics as diag
from studio_hd import report_link as R

# wektor testowy z planu zgłoszeń (strona dekoduje ten sam) – porównujemy zdekodowany JSON, nie bajty po kompresji
VECTOR_JSON = ('{"v":1,"app":"Studio-HD","version":"2.3.2","code":"SHD-E-1A2B3C","message":"Błąd eksportu sekwencji",'
               '"os":"Windows 11 (10.0.26200)","when":"2026-12-04T18:00:00+01:00","details":"Traceback (most recent '
               'call last):\\n  File \\"export.py\\", line 12, in run\\nRuntimeError: brak kodeka","log":"18:00:01 INFO '
               'Start eksportu\\n18:00:02 ERROR Kodek h264_nvenc niedostępny"}')
VECTOR = ("v1.PU_RagIxEPyVJU9K744kipR7q1WxFCqcQl8OSrxbNL24OZKcVkpfCv2I_o_9r-aKFJZ9mJndmXlnR5aLhKm2ZTlbh67WNl3OWMKO6Ly2"
          "FFGZjTIZkcrW2IuWs3Seijs5Hd1H9IDeq11PTH8-L181YONb60IHHpsTUvWqo8r6KHjWVNuTByFgIHjGMzmRnA8jfdrjnxOXk1TIlI834j"
          "bnPM4NF3FHSY1BadO_2ThV4VZVDQwO1gdwWCEFqJQxYJQPw7wkgIU2CCXDtz5M1p5LloDRhCBkAprAdVRS0VHQB5w7Z10OW6caaGLLRkVDY"
          "3fR7JpDwMPTYgXroFz4b1jSlZUwL4pVAY_9LezlZPxCx1gdSGMdI16-Wzqzj18")


def _crash(tmp_path, log: str = "", **kw) -> dict:
    d = tmp_path / "run"
    d.mkdir(exist_ok=True)
    (d / "app.log").write_text(log, encoding="utf-8", newline="")
    return {"kind": "error", "code": "SHD-E-1A2B3C", "message": "Błąd eksportu sekwencji",
            "details": "Traceback (most recent call last):\n  File \"export.py\", line 12, in run\n"
                       "RuntimeError: brak kodeka", "dir": str(d), **kw}


def _decoded(url: str) -> dict:
    assert "#zgloszenie=" in url
    return R.decode_report(url.split("#zgloszenie=", 1)[1])


def test_vector_decodes_and_roundtrips():
    payload = json.loads(VECTOR_JSON)
    assert R.decode_report(VECTOR) == payload
    assert R.decode_report(R.encode_report(payload)) == payload
    enc = R.encode_report(payload)
    assert enc.startswith("v1.") and "=" not in enc and "+" not in enc and "/" not in enc


def test_decode_rejects_bad_input():
    for bad in ("v2." + VECTOR[3:], "v1.%%%", "v1." + "A" * 40, "zgloszenie"):
        with pytest.raises(ValueError):
            R.decode_report(bad)


def test_url_language_and_fields(tmp_path):
    crash = _crash(tmp_path, "18:00:01 INFO Start eksportu\n18:00:02 ERROR Kodek h264_nvenc niedostępny\n",
                   time="2026-12-04T18:00:00")
    url, cut = R.build_report_url(crash, "pl")
    assert url.startswith(REPORT_BASE_URL + "#zgloszenie=v1.") and not cut
    url_en, _ = R.build_report_url(crash, "en")
    assert url_en.startswith(REPORT_BASE_URL + "en#zgloszenie=v1.")
    data = _decoded(url)
    assert list(data) == ["v", "app", "version", "code", "message", "os", "when", "details", "log"]
    assert data["v"] == 1 and data["app"] == "Studio-HD" and data["version"] == __version__
    assert data["code"] == "SHD-E-1A2B3C" and data["message"] == "Błąd eksportu sekwencji"
    assert data["details"].endswith("RuntimeError: brak kodeka")
    assert data["log"] == "18:00:01 INFO Start eksportu\n18:00:02 ERROR Kodek h264_nvenc niedostępny"
    assert data["os"].startswith(("Windows", "Linux", "Darwin")) and len(data["os"]) <= 120
    assert data["when"].startswith("2026-12-04T18:00:00") and data["when"][19] in "+-Z"   # strefa czasowa


def test_qurl_keeps_link_unchanged(qapp, tmp_path):
    from PySide6.QtCore import QUrl
    url, _ = R.build_report_url(_crash(tmp_path, "x\n"), "en")
    assert QUrl(url).toString(QUrl.ComponentFormattingOption.FullyEncoded) == url


def test_budget_trims_log_first_and_keeps_newest_lines(tmp_path):
    lines = [f"2026-12-04 18:{i // 60 % 60:02d}:{i % 60:02d}.123 INFO    [MainThread] studio_hd.video: krok {i} "
             f"– podgląd klatki {i * 7919 % 100000} gotowy" for i in range(5000)]
    url, cut = R.build_report_url(_crash(tmp_path, "\n".join(lines) + "\n"), "pl")
    assert cut and len(url) <= R.REPORT_URL_BUDGET
    data = _decoded(url)
    assert data["code"] == "SHD-E-1A2B3C" and data["version"] == __version__ and data["os"]
    assert data["details"].endswith("RuntimeError: brak kodeka")        # stos zostaje, gdy wystarczy przyciąć log
    kept = data["log"].split("\n")
    assert kept[-1] == lines[-1] and len(kept) > 3                      # najnowsze wiersze
    assert kept[0] in lines                                             # zaczyna się od pełnego wiersza
    assert kept == lines[-len(kept):]


def test_budget_trims_details_from_top_then_message(tmp_path):
    frames = "".join(f'  File "C:\\\\app\\\\mod{i}.py", line {i}, in f{i}\n    x = call_{i * 31337 % 9973}()\n'
                     for i in range(400))
    crash = _crash(tmp_path, "", details="Traceback (most recent call last):\n" + frames + "ValueError: zły klip",
                   message="Długi komunikat " + "ąę" * 140)
    url, cut = R.build_report_url(crash, "pl")
    assert cut and len(url) <= R.REPORT_URL_BUDGET
    data = _decoded(url)
    assert "log" not in data
    assert data["details"].endswith("ValueError: zły klip")             # koniec stosu jest ważniejszy
    assert not data["details"].startswith("Traceback")
    assert len(data["message"]) <= 300                                  # limit strony
    # bardzo mały budżet: stos znika cały, potem komunikat jest skracany (z „…”); pola stałe zostają
    rnd = random.Random(5)
    noise = "".join(rnd.choice(string.ascii_letters) for _ in range(300))   # słabo się kompresuje
    crash = _crash(tmp_path, "", message=noise)
    bare, _ = R.build_report_url({**crash, "message": "", "details": ""}, "pl", budget=10 ** 6)
    budget = len(bare) + 80
    url, cut = R.build_report_url(crash, "pl", budget=budget)
    data = _decoded(url)
    assert cut and len(url) <= budget
    assert {"v", "app", "version", "code", "os", "when"} <= set(data) and "details" not in data
    assert data["message"].endswith("…") and noise.startswith(data["message"][:-1])


def test_site_limits_applied(tmp_path):
    crash = _crash(tmp_path, "w" * 30000, details="d" * 9000 + "\nKoniec", message="m" * 500)
    payload = R.build_report_payload(crash)
    assert len(payload["log"]) <= R.LIMITS["log"] and len(payload["details"]) <= R.LIMITS["details"]
    assert payload["details"].endswith("Koniec") and len(payload["message"]) == 300
    _url, cut = R.build_report_url(crash, "pl", budget=10 ** 6)
    assert cut                                                          # przycięte do limitów strony = do schowka


def test_anonymize():
    env = {"home": r"C:\Users\Jan", "user": "Jan", "computer": "DESKTOP-7QK2"}
    assert R.anonymize(r"C:\Users\Jan\Videos\x.mp4", **env) == r"~\Videos\x.mp4"
    assert R.anonymize("open 'C:\\\\Users\\\\Jan\\\\Videos\\\\x.mp4'", **env) == "open '~\\\\Videos\\\\x.mp4'"
    assert R.anonymize("c:/users/jan/Desktop/a.png", **env) == "~/Desktop/a.png"
    assert R.anonymize(r"C:\Users\JANKOW~1\AppData\Local\Temp\t.wav", **env) == r"~\AppData\Local\Temp\t.wav"
    assert R.anonymize(r"C:\Users\Public\Videos\y.mp4", **env) == r"C:\Users\Public\Videos\y.mp4"
    assert R.anonymize("konto jan.kowalski@example.com, kopia: jan@poczta.pl", **env) == "konto <email>, kopia: <email>"
    assert R.anonymize("host DESKTOP-7QK2 user Jan (jan) janek", **env) == "host <pc> user <user> (<user>) janek"
    assert R.anonymize(r"D:\Profile\Jan\x.mp4", home=r"D:\Profile\Jan", user="Jan", computer="PC") == r"~\x.mp4"
    assert R.anonymize("studio_hd.video: ok", home="", user="studio", computer="") == "studio_hd.video: ok"


def test_payload_is_anonymized(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", r"C:\Users\Jan")
    monkeypatch.setenv("USERNAME", "Jan")
    monkeypatch.setenv("COMPUTERNAME", "DESKTOP-7QK2")
    crash = _crash(tmp_path, "INFO import C:\\Users\\Jan\\Videos\\x.mp4 (jan@example.com)\n",
                   message="Nie można otworzyć C:\\Users\\Jan\\Videos\\x.mp4",
                   details="FileNotFoundError: 'C:\\\\Users\\\\Jan\\\\Videos\\\\x.mp4' na DESKTOP-7QK2")
    data = _decoded(R.build_report_url(crash, "pl")[0])
    assert data["log"] == "INFO import ~\\Videos\\x.mp4 (<email>)"
    assert data["message"] == "Nie można otworzyć ~\\Videos\\x.mp4"
    assert data["details"] == "FileNotFoundError: '~\\\\Videos\\\\x.mp4' na <pc>"
    assert "Jan" not in json.dumps(data, ensure_ascii=False)


def test_polish_letters_and_crlf_survive(tmp_path):
    log = "18:00 INFO Zażółć gęślą jaźń\r\n18:01 ERROR Źle – „cudzysłów” ✓\r\n"
    crash = _crash(tmp_path, log, details="Linia 1\r\nŁódź: błąd\r\nkoniec")
    data = _decoded(R.build_report_url(crash, "pl")[0])
    assert data["log"] == "18:00 INFO Zażółć gęślą jaźń\r\n18:01 ERROR Źle – „cudzysłów” ✓"
    assert data["details"] == "Linia 1\r\nŁódź: błąd\r\nkoniec"


def test_help_menu_report_without_error(tmp_path):
    ctx = diag.RunContext("report_help_run")
    try:
        for i in range(80):
            diag.log.info("linia %d", i)
        url, _cut = R.build_report_url(None, "pl")
        data = _decoded(url)
        assert not {"code", "message", "details"} & set(data)
        assert data["version"] == __version__ and data["os"]
        lines = data["log"].splitlines()
        assert len(lines) <= R.HELP_LOG_LINES and lines[-1].endswith("linia 79")
        assert "linia 20" not in data["log"]                            # tylko ostatnie 50 wierszy
        text = R.help_report_text()
        assert "--- System ---" in text and "linia 79" in text
    finally:
        ctx.finish(0)


def _patch_open(monkeypatch, ok=True):
    from PySide6.QtGui import QDesktopServices
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(lambda u: opened.append(u.toString()) or ok))
    return opened


def test_crash_dialog_report_button(qapp, tmp_path, monkeypatch):
    from PySide6.QtGui import QGuiApplication
    from studio_hd.ui.crash_dialog import ERROR, CrashDialog
    from tests.test_ui import _all_buttons_without_tip
    opened = _patch_open(monkeypatch)
    monkeypatch.setenv("USERPROFILE", r"C:\Users\Jan")
    QGuiApplication.clipboard().setText("")
    small = _crash(tmp_path, "18:00 INFO ok\n")
    dlg = CrashDialog(ERROR, small["code"], small["message"], "pełny raport", small["dir"], crash=small)
    assert _all_buttons_without_tip(dlg) == []
    dlg.report_problem()
    assert len(opened) == 1 and _decoded(opened[0])["code"] == "SHD-E-1A2B3C"
    assert dlg.report_info.isHidden() and QGuiApplication.clipboard().text() == ""
    assert dlg.result() == 0                                            # okno zostaje otwarte
    big = _crash(tmp_path, "".join(f"wiersz {i} {i * 7919 % 10007}\n" for i in range(4000)))
    full = "pełny raport z C:\\Users\\Jan\\Videos\\x.mp4"
    dlg = CrashDialog(ERROR, big["code"], big["message"], full, big["dir"], crash=big)
    dlg.report_problem()
    assert not dlg.report_info.isHidden() and "schowka" in dlg.report_info.text()
    assert QGuiApplication.clipboard().text() == "pełny raport z ~\\Videos\\x.mp4"   # zanonimizowany
    assert len(opened[-1]) <= R.REPORT_URL_BUDGET


def test_browser_failure_copies_link(qapp, tmp_path, monkeypatch):
    from PySide6.QtGui import QGuiApplication
    from studio_hd.ui.crash_dialog import STARTUP, CrashDialog
    _patch_open(monkeypatch, ok=False)
    c = _crash(tmp_path, "x\n")
    dlg = CrashDialog(STARTUP, c["code"], c["message"], "r", c["dir"])  # bez słownika crash (stare wywołanie)
    dlg.report_problem()
    assert QGuiApplication.clipboard().text().startswith(REPORT_BASE_URL)
    assert "przeglądarki" in dlg.report_info.text()


def test_help_menu_action(qapp, tmp_path, monkeypatch):
    from tests.test_ui import _window
    opened = _patch_open(monkeypatch)
    w = _window(tmp_path)
    help_menu = next(a.menu() for a in w.menuBar().actions() if a.text() == "Pomoc")
    act = next(a for a in help_menu.actions() if a.text() == "Zgłoś problem…")
    act.trigger()
    assert len(opened) == 1 and "code" not in _decoded(opened[0])
    w.project.mark_saved()
    w.close()
