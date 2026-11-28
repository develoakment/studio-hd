"""Logi, kody błędów i zgłaszanie awarii."""
import sys
import threading

import pytest

from studio_hd import diagnostics as diag


def _exc_info(fn):
    try:
        fn()
    except Exception:
        return sys.exc_info()


def test_exception_code_is_stable():
    a = _exc_info(lambda: 1 / 0)
    b = _exc_info(lambda: 1 / 0)
    assert diag.exception_code(*a, "E") == diag.exception_code(*b, "E")
    assert diag.exception_code(*a, "E").startswith("SHD-E-")
    assert diag.exception_code(*_exc_info(lambda: {}["x"]), "E") != diag.exception_code(*a, "E")


def test_native_codes_and_exit_classification():
    code, desc = diag.native_code(0xC0000005)
    assert code == "SHD-N-C0000005" and "0xC0000005" in desc
    assert diag.native_code(-0x3FFFFFFB)[0] == "SHD-N-C0000005"  # ten sam kod jako liczba ze znakiem
    assert not diag.is_crash_exit(0, False, False)
    assert diag.is_crash_exit(0xC0000005, False, False, "running")
    assert not diag.is_crash_exit(1, False, False, "running")  # zamknięty z menedżera zadań
    assert diag.is_crash_exit(1, False, False, "startup")      # padł przy uruchamianiu
    assert not diag.is_crash_exit(0xC000013A, False, False, "running")
    assert diag.is_crash_exit(diag.EXIT_STARTUP_FAILED, True, False, "failed")
    # 2.2.1: naruszenie pamięci dopiero przy zwalnianiu bibliotek po poprawnym zamknięciu – bez okna awarii
    assert not diag.is_crash_exit(0xC0000005, False, False, "clean")
    assert diag.is_crash_exit(0xC0000005, True, False, "clean")


def test_run_context_clean_and_crashed():
    ctx = diag.RunContext("clean_run")
    diag.log.info("hello log")
    ctx.set_phase("running")
    ctx.finish(0)
    assert "hello log" in (ctx.dir / "app.log").read_text(encoding="utf-8")
    assert not (ctx.dir / "fault.txt").exists()
    assert diag.analyze_run("clean_run", 0) is None
    assert diag.analyze_run(ctx.dir) is None

    ctx = diag.RunContext("bad_run")
    ctx.write_crash("startup", "SHD-S-ABCDEF", "RuntimeError: boom", "Traceback…")
    ctx.finish(diag.EXIT_STARTUP_FAILED)
    crash = diag.analyze_run("bad_run", diag.EXIT_STARTUP_FAILED)
    assert crash["code"] == "SHD-S-ABCDEF" and crash["kind"] == "startup"
    report = diag.build_report(crash)
    assert "SHD-S-ABCDEF" in report and "RuntimeError: boom" in report
    assert (ctx.dir / "report.txt").exists()
    # niezgłoszona awaria zostaje wykryta przy kolejnym starcie, a po zgłoszeniu – już nie
    assert diag.unhandled_previous_crash("other")["code"] == "SHD-S-ABCDEF"
    diag.mark_handled(crash["dir"])
    assert diag.unhandled_previous_crash("other") is None


def test_report_has_video_section(tmp_path):
    """Etap 11: Tryb Wideo dopisuje do stanu uruchomienia wersje PyAV/FFmpeg, koder i ostatnią akcję; raport
    nadzorcy pokazuje je razem ze stanem koderów z ``encoders.json``."""
    import json
    diag.note("video", last_action="poza uruchomieniem")       # bez RunContext – nic się nie dzieje
    ctx = diag.RunContext("video_run")
    diag.note("video", pyav="19.0.2", ffmpeg="9.0.2", last_action="Podziel klip")
    diag.note("video", export_result="OK h264_nvenc")
    (diag.data_root() / "encoders.json").write_text(json.dumps(
        {"h264_nvenc": {"ok": True}, "h264_amf": {"ok": False, "error": "brak karty"}}), encoding="utf-8")
    ctx.write_crash("runtime", "SHD-E-123456", "ValueError: x", "Traceback…")
    ctx.finish(diag.EXIT_FATAL_ERROR)
    assert diag._current is None
    report = diag.build_report(diag.analyze_run("video_run", diag.EXIT_FATAL_ERROR))
    section = report.split("--- Tryb Wideo ---")[1]
    assert "Podziel klip" in section and "19.0.2" in section and "OK h264_nvenc" in section
    assert "h264_nvenc: OK" in section and "h264_amf: błąd (brak karty)" in section


def _supervise(monkeypatch, crash_test: str) -> tuple[int, list]:
    from studio_hd import supervisor
    shown = []
    monkeypatch.setenv("STUDIOHD_CRASH_TEST", crash_test)
    monkeypatch.setattr(supervisor, "_show", lambda crash: shown.append(crash) or "close")
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("rc", supervisor.run([])), daemon=True)
    t.start()
    t.join(180)
    assert not t.is_alive(), "proces potomny nie zakończył się"
    return out["rc"], shown


@pytest.mark.skipif(sys.platform != "win32", reason="kody NTSTATUS są specyficzne dla Windows")
def test_supervisor_reports_native_crash(monkeypatch):
    rc, shown = _supervise(monkeypatch, "native")
    assert rc & 0xFFFFFFFF == 0xC0000005
    assert len(shown) == 1
    crash = shown[0]
    assert crash["code"] == "SHD-N-C0000005" and crash["kind"] == "runtime"
    assert "access violation" in crash["details"] and "main_window.py" in crash["details"]  # stos Pythona z faulthandler
    assert diag.unhandled_previous_crash("x") is None  # nadzorca oznaczył awarię jako zgłoszoną


def test_supervisor_reports_startup_failure(monkeypatch):
    rc, shown = _supervise(monkeypatch, "startup")
    assert rc == diag.EXIT_STARTUP_FAILED
    assert shown and shown[0]["kind"] == "startup" and shown[0]["code"].startswith("SHD-S-")
    assert "Testowy błąd uruchamiania" in shown[0]["message"]


def test_unhandled_exception_shows_error_dialog(qapp, monkeypatch):
    from studio_hd import crash_handler
    from studio_hd.ui import crash_dialog
    seen = []
    monkeypatch.setattr(crash_dialog, "show_crash_dialog", lambda mode, crash, report, parent=None: seen.append(
        (mode, crash["code"], report)) or "close")
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # przywrócenie po teście
    ctx = diag.RunContext("hook_run")
    crash_handler.install(ctx)
    crash_handler.attach_to_app(qapp)
    info = _exc_info(lambda: 1 / 0)
    crash_handler._excepthook(*info)
    crash_handler._excepthook(*info)  # ten sam błąd drugi raz – bez kolejnego okna
    qapp.processEvents()
    assert len(seen) == 1 and seen[0][0] == crash_dialog.ERROR and seen[0][1].startswith("SHD-E-")
    assert "ZeroDivisionError" in seen[0][2]
    assert "ZeroDivisionError" in (ctx.dir / "app.log").read_text(encoding="utf-8")
    ctx.finish(0)


def test_crash_dialog_builds(qapp):
    from studio_hd.ui.crash_dialog import CRASH, CrashDialog
    dlg = CrashDialog(CRASH, "SHD-N-C0000005", "Access violation", "report text", "C:/logs")
    dlg._toggle_details()
    assert dlg.details.isVisible() is False or dlg.details.toPlainText() == "report text"
    dlg._done("restart")
    assert dlg.choice == "restart"
