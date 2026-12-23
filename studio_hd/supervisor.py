"""Proces nadzorcy.

Awarii natywnej (np. naruszenia pamięci w Qt) nie da się obsłużyć w procesie, który właśnie się wywraca –
system po prostu go zamyka. Dlatego ``Studio-HD.exe`` uruchamia właściwy program jako proces potomny
(``--child``) i czeka na jego zakończenie. Gdy program się wywróci albo nie może wystartować, nadzorca
pokazuje okno z kodem błędu, raportem i ścieżką do logów zamiast cichego zniknięcia okna.

Nadzorca nie importuje Qt, dopóki nie musi pokazać okna – start programu prawie się nie wydłuża.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

from studio_hd import diagnostics as diag

log = logging.getLogger("studio_hd.supervisor")


def child_command(args: list[str]) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--child", *args]
    return [sys.executable, "-m", "studio_hd", "--child", *args]


def _unique_run_id() -> str:
    base = diag.new_run_id()
    rid, n = base, 1
    while (diag.logs_dir() / rid).exists():
        n += 1
        rid = f"{base}-{n}"
    return rid


def run(args: list[str]) -> int | None:
    """Uruchamia program pod nadzorem. ``None`` = nie udało się uruchomić procesu potomnego."""
    run_args = list(args)
    env = os.environ.copy()
    env["STUDIOHD_SUPERVISED"] = "1"
    if not getattr(sys, "frozen", False):
        pkg_parent = str(Path(__file__).resolve().parents[1])
        env["PYTHONPATH"] = os.pathsep.join(p for p in (pkg_parent, env.get("PYTHONPATH", "")) if p)
    if os.name == "nt":
        try:  # okno procesu potomnego może przejąć pierwszy plan
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except Exception:
            pass
    _set_language_early()
    while True:
        run_id = _unique_run_id()
        env["STUDIOHD_RUN_ID"] = run_id
        try:
            proc = subprocess.Popen(child_command(run_args), env=env)
        except OSError:
            return None
        try:
            rc = proc.wait()
        except KeyboardInterrupt:
            proc.terminate()
            return 130
        crash = diag.analyze_run(run_id, rc)
        if crash is None:
            if rc and diag.read_json(diag.run_dir(run_id) / "state.json").get("phase") == "clean":
                diag.setup_logging(run_id)
                log.warning("Nadzorca: błąd %s po poprawnym zamknięciu (przy zwalnianiu bibliotek) – pominięty",
                            diag.native_code(rc)[0])
                logging.shutdown()
                return 0
            return rc
        diag.run_dir(run_id)
        diag.setup_logging(run_id)
        log.critical("Nadzorca: proces zakończył się błędem %s (kod wyjścia %s): %s",
                     crash["code"], rc, crash["message"])
        choice = _show(crash)
        diag.flush_clipboard()     # skopiowany raport ma się wklejać także wtedy, gdy czekamy na program po restarcie
        diag.mark_handled(crash["dir"])
        log.info("Nadzorca: wybór użytkownika: %s", choice)
        logging.shutdown()
        if choice != "restart":
            return rc if rc else diag.EXIT_FATAL_ERROR
        if crash["kind"] != "startup":  # po awarii nie otwieramy ponownie pliku – autozapis jest na ekranie startowym
            run_args = [a for a in args if not a.lower().endswith(".shd")]


def _set_language_early() -> None:
    """Język opisów błędów bez importu Qt (QSettings na Windows to klucz rejestru)."""
    lang = "pl"
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\StudioHD\StudioHD") as k:
                lang = str(winreg.QueryValueEx(k, "language")[0])
        except OSError:
            pass
    from studio_hd.i18n import set_language
    set_language(lang)


def _show(crash: dict) -> str:
    try:
        from studio_hd.i18n import set_language
        from PySide6.QtCore import QSettings, Qt
        from PySide6.QtWidgets import QApplication
        if QApplication.instance() is None:
            QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
            app = QApplication([sys.argv[0]])
            app.setApplicationName("Studio-HD")
            settings = QSettings("StudioHD", "StudioHD")
            set_language(str(settings.value("language", "pl")))
            try:
                from studio_hd.ui.theme import accent_of, apply_from_settings
                apply_from_settings(app, settings)
                from studio_hd.ui.icons import icon
                app.setWindowIcon(icon("sparkles", accent_of(settings)))
            except Exception:
                log.exception("Nie udało się zastosować motywu w oknie błędu")
        report = diag.build_report(crash)
        from studio_hd.ui.crash_dialog import show_crash_dialog
        return show_crash_dialog("startup" if crash["kind"] == "startup" else "runtime", crash, report)
    except Exception:
        log.exception("Nie udało się pokazać okna błędu Qt")
        report_path = Path(crash["dir"]) / "report.txt"
        try:
            diag.build_report(crash)
        except Exception:
            pass
        title = "Studio-HD – " + ("nie można uruchomić programu" if crash["kind"] == "startup" else "awaria programu")
        diag.native_message_box(title, f"Kod błędu: {crash['code']}\n{crash['message']}\n\n"
                                       f"Raport i logi: {report_path.parent}")
        return "close"
