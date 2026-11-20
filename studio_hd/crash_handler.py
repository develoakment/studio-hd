"""Obsługa błędów w procesie aplikacji.

* Nieobsłużone wyjątki Pythona (w slotach Qt, wątkach) trafiają do logu i do okna z kodem błędu –
  program działa dalej, więc użytkownik może zapisać pracę.
* Błąd przy uruchamianiu jest zapisywany jako ``crash.json``; okno pokazuje nadzorca
  (albo ten proces, gdy działa bez nadzorcy).
* Awarię poprzedniego uruchomienia, której nikt nie zgłosił, pokazujemy przy kolejnym starcie.
"""
from __future__ import annotations

import logging
import sys
import threading
import traceback

from studio_hd import diagnostics as diag

log = logging.getLogger("studio_hd.crash")

MAX_DIALOGS = 5  # potem błędy trafiają już tylko do logu (np. błąd powtarzany przy każdym odświeżeniu)

_ctx: diag.RunContext | None = None
_relay = None
_window = None
_shown: set[str] = set()
_dialog_open = False


def install(ctx: diag.RunContext) -> None:
    global _ctx
    _ctx = ctx
    sys.excepthook = _excepthook
    threading.excepthook = lambda a: _excepthook(a.exc_type, a.exc_value, a.exc_traceback, a.thread)
    sys.unraisablehook = _unraisable


def attach_to_app(app) -> None:
    """Tworzy przekaźnik w wątku GUI – okna błędów można pokazywać tylko z głównego wątku."""
    global _relay
    from PySide6.QtCore import QObject, Qt, Signal

    class _Relay(QObject):
        error = Signal(str, str, str)

    _relay = _Relay(app)
    _relay.error.connect(_show_error, Qt.ConnectionType.QueuedConnection)


def set_main_window(win) -> None:
    global _window
    _window = win


def _excepthook(exc_type, exc, tb, thread=None) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    code = diag.exception_code(exc_type, exc, tb, "E")
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    where = f" (wątek {thread.name})" if thread is not None else ""
    log.error("Nieobsłużony wyjątek %s%s:\n%s", code, where, text)
    if _relay is not None:
        try:
            _relay.error.emit(code, f"{exc_type.__name__}: {exc}", text)
        except Exception:
            pass


def _unraisable(u) -> None:
    try:
        text = "".join(traceback.format_exception(u.exc_type, u.exc_value, u.exc_traceback))
        log.warning("Wyjątek bez obsługi (%s): %s", u.err_msg or "unraisable", text)
    except Exception:
        pass


def _show_error(code: str, message: str, details: str) -> None:
    global _dialog_open
    if _dialog_open or code in _shown or len(_shown) >= MAX_DIALOGS or _ctx is None:
        return
    _shown.add(code)
    _dialog_open = True
    try:
        crash = {"kind": "error", "code": code, "message": message, "details": details,
                 "dir": str(_ctx.dir), "state": {"started": _ctx._state.get("started")}}
        report = diag.build_report(crash)
        from studio_hd.ui.crash_dialog import ERROR, show_crash_dialog
        show_crash_dialog(ERROR, crash, report, _parent())
    except Exception:
        log.exception("Nie udało się pokazać okna błędu")
    finally:
        _dialog_open = False


def _parent():
    try:
        return _window if _window is not None and _window.isVisible() else None
    except RuntimeError:
        return None


def startup_failed(exc_type, exc, tb) -> None:
    code = diag.exception_code(exc_type, exc, tb, "S")
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    log.critical("Nie udało się uruchomić programu (%s):\n%s", code, text)
    crash = _ctx.write_crash("startup", code, f"{exc_type.__name__}: {exc}", text) if _ctx else None
    if _ctx is None or _ctx.supervised:
        return  # okno pokaże nadzorca po zakończeniu tego procesu
    crash.update(dir=str(_ctx.dir), state=dict(_ctx._state), returncode=None)
    report = diag.build_report(crash)
    try:
        from PySide6.QtWidgets import QApplication
        if QApplication.instance() is None:
            QApplication([sys.argv[0]])
        from studio_hd.ui.crash_dialog import STARTUP, show_crash_dialog
        show_crash_dialog(STARTUP, crash, report)
    except Exception:
        diag.native_message_box("Studio-HD", f"Kod błędu: {code}\n{crash['message']}\n\nLogi: {_ctx.dir}")
    _ctx._state["handled"] = True  # zapisze się w ctx.finish()


def report_previous_crash() -> None:
    """Pokazuje awarię poprzedniego uruchomienia, jeśli nie została zgłoszona (program działał bez nadzorcy)."""
    if _ctx is None:
        return
    try:
        crash = diag.unhandled_previous_crash(_ctx.run_id)
        if not crash:
            return
        diag.mark_handled(crash["dir"])
        log.warning("Poprzednie uruchomienie zakończyło się awarią %s: %s", crash["code"], crash["message"])
        report = diag.build_report(crash)
        from studio_hd.ui.crash_dialog import PREVIOUS, show_crash_dialog
        show_crash_dialog(PREVIOUS, crash, report, _parent())
    except Exception:
        log.exception("Sprawdzanie poprzedniej awarii nie powiodło się")
