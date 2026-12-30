"""Punkt wejścia programu – bez importu Qt, żeby nadzorca był lekki i działał nawet przy uszkodzonym PySide6.

Tryby:
  ``Studio-HD.exe [plik.shd]``        – nadzorca uruchamia program jako proces potomny i zgłasza awarie,
  ``Studio-HD.exe --child …``         – właściwy program (uruchamiany przez nadzorcę),
  ``Studio-HD.exe --no-supervisor …`` – program bez nadzorcy (także ``STUDIOHD_NO_SUPERVISOR=1``),
  ``Studio-HD.exe --selftest DIR [koder,…]`` – test wersji spakowanej (grafika + wideo, wynik w DIR),
  ``Studio-HD.exe --stt-worker ZADANIE.json`` – proces roboczy rozpoznawania mowy (etap 29, bez Qt),
  ``Studio-HD.exe --obs-pick``        – okno „Nagraj w projekcie” dla skryptu OBS (wynik w kodzie wyjścia).
"""
from __future__ import annotations

import os
import sys
import traceback


def main() -> None:
    args = sys.argv[1:]
    if len(args) > 1 and args[0] == "--selftest":
        from studio_hd.app import selftest_main
        _exit(selftest_main(args[1], args[2] if len(args) > 2 else ""))
    if len(args) > 1 and args[0] == "--stt-worker":     # etap 29: rozpoznawanie mowy w osobnym procesie
        from studio_hd.video.stt_worker import main as stt_main
        _exit(stt_main(args[1]))
    if args and args[0] == "--obs-pick":
        from studio_hd.ui.obs_picker import main as pick_main
        _exit(pick_main())
    if args and args[0] == "--child":
        sys.argv = [sys.argv[0], *args[1:]]
        _exit(_run(supervised=True))
    if "--no-supervisor" in args or os.environ.get("STUDIOHD_NO_SUPERVISOR"):
        sys.argv = [a for a in sys.argv if a != "--no-supervisor"]
        rc = _run(supervised=False)
        _install_update()
        _exit(rc)
    from studio_hd import supervisor
    rc = supervisor.run(args)
    if rc is None:  # nie udało się uruchomić procesu potomnego – działamy bez nadzorcy
        rc = _run(supervised=False)
    _install_update()
    sys.exit(rc)


def _install_update() -> None:
    """Aktualizacja zlecona w programie („Aktualizuj”) – dopiero teraz, gdy program już nie trzyma swoich plików."""
    from studio_hd import update_check as U
    try:
        U.run_scheduled_install()
    except (U.UpdateError, OSError) as e:
        from studio_hd import diagnostics as diag
        from studio_hd.i18n import tr
        diag.native_message_box("Studio-HD", tr("Nie udało się uruchomić instalatora aktualizacji ({err}). Uruchom "
                                                "program i spróbuj ponownie albo pobierz instalator ze strony "
                                                "wydania.").format(err=e) + "\n\n" + U.RELEASES_URL)


def _exit(rc: int) -> None:
    """Koniec procesu z Qt. W wersji spakowanej bez sprzątania interpretera: po użyciu Media Foundation
    (koder h264_mf) zwalnianie Pythona przez PyInstaller kończyło się naruszeniem pamięci (0xC0000005), a nadzorca
    pokazywał wtedy okno awarii mimo poprawnego zamknięcia. Logi są już zamknięte (``RunContext.finish``).

    Na Windows ``TerminateProcess`` zamiast ``os._exit``: ``os._exit`` woła ``ExitProcess``, które nadal uruchamia
    ``DLL_PROCESS_DETACH`` i statyczne destruktory Qt – tam padało 2.2.1 po samym zamknięciu okna powitalnego
    („QThreadStorage: entry … destroyed before end of thread”, potem 0xC0000005)."""
    if getattr(sys, "frozen", False):
        import logging
        logging.shutdown()
        for f in (sys.stdout, sys.stderr):
            try:
                f.flush()
            except Exception:  # noqa: BLE001 - brak konsoli w programie okienkowym
                pass
        try:
            from studio_hd.diagnostics import flush_clipboard
            flush_clipboard()      # inaczej skopiowane klipy, rozdziały i raporty znikają razem z procesem
        except Exception:  # noqa: BLE001
            pass
        code = rc if isinstance(rc, int) else 1
        if os.name == "nt":
            try:
                import ctypes
                k32 = ctypes.windll.kernel32
                k32.GetCurrentProcess.restype = ctypes.c_void_p
                k32.TerminateProcess.argtypes = (ctypes.c_void_p, ctypes.c_uint)
                k32.TerminateProcess(k32.GetCurrentProcess(), code & 0xFFFFFFFF)
            except Exception:  # noqa: BLE001 - awaryjnie zwykłe os._exit
                pass
        os._exit(code)
    sys.exit(rc)


def _run(supervised: bool) -> int:
    try:
        from studio_hd.app import run_app
        return run_app(supervised)
    except Exception:  # np. nie ładuje się PySide6 albo nie da się utworzyć folderu danych
        return _early_failure(supervised, *sys.exc_info())


def _early_failure(supervised: bool, exc_type, exc, tb) -> int:
    from studio_hd import diagnostics as diag
    code = diag.exception_code(exc_type, exc, tb, "S")
    message = f"{exc_type.__name__}: {exc}"
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    folder = ""
    try:
        d = diag.run_dir(os.environ.get("STUDIOHD_RUN_ID") or diag.new_run_id())
        folder = str(d)
        diag.write_json(d / "crash.json", {"kind": "startup", "code": code, "message": message, "details": text})
        (d / "app.log").open("a", encoding="utf-8").write(text)
    except Exception:
        pass
    if not supervised:
        diag.native_message_box("Studio-HD", f"Nie można uruchomić programu.\n\nKod błędu: {code}\n{message}"
                                             + (f"\n\nLogi: {folder}" if folder else ""))
    return diag.EXIT_STARTUP_FAILED


if __name__ == "__main__":
    main()
