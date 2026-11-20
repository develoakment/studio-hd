"""Punkt wejścia programu – bez importu Qt, żeby nadzorca był lekki i działał nawet przy uszkodzonym PySide6.

Tryby:
  ``Studio-HD.exe [plik.shd]``        – nadzorca uruchamia program jako proces potomny i zgłasza awarie,
  ``Studio-HD.exe --child …``         – właściwy program (uruchamiany przez nadzorcę),
  ``Studio-HD.exe --no-supervisor …`` – program bez nadzorcy (także ``STUDIOHD_NO_SUPERVISOR=1``),
  ``Studio-HD.exe --selftest DIR``    – test wersji spakowanej.
"""
from __future__ import annotations

import os
import sys
import traceback


def main() -> None:
    args = sys.argv[1:]
    if len(args) > 1 and args[0] == "--selftest":
        from studio_hd.app import selftest_main
        sys.exit(selftest_main(args[1]))
    if args and args[0] == "--child":
        sys.argv = [sys.argv[0], *args[1:]]
        sys.exit(_run(supervised=True))
    if "--no-supervisor" in args or os.environ.get("STUDIOHD_NO_SUPERVISOR"):
        sys.argv = [a for a in sys.argv if a != "--no-supervisor"]
        sys.exit(_run(supervised=False))
    from studio_hd import supervisor
    rc = supervisor.run(args)
    if rc is None:  # nie udało się uruchomić procesu potomnego – działamy bez nadzorcy
        rc = _run(supervised=False)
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
