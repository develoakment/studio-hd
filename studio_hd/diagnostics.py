"""Logi, raporty awarii i kody błędów.

Każde uruchomienie programu dostaje własny folder ``%APPDATA%\\StudioHD\\logs\\<data>_<pid>`` z plikami:

* ``app.log``    – log działania programu (Python + komunikaty Qt),
* ``fault.txt``  – stos wywołań zapisywany przez ``faulthandler`` przy awarii natywnej (np. w Qt),
* ``state.json`` – faza działania (``startup`` → ``running`` → ``clean``),
* ``crash.json`` – opis błędu, który zakończył program (kod, treść, traceback),
* ``report.txt`` – pełny raport pokazywany użytkownikowi.

Moduł nie importuje Qt – korzysta z niego także lekki proces nadzorcy (``supervisor``).
"""
from __future__ import annotations

import datetime as _dt
import faulthandler
import hashlib
import json
import logging
import logging.handlers
import os
import platform
import shutil
import sys
import traceback
from pathlib import Path

from studio_hd import APP_NAME, __version__
from studio_hd.i18n import tr
from studio_hd.paths import data_dir, data_root

log = logging.getLogger("studio_hd")

KEEP_RUNS = 20            # tyle ostatnich folderów uruchomień zostaje na dysku
EXIT_STARTUP_FAILED = 70  # kod wyjścia, gdy program nie mógł się uruchomić
EXIT_FATAL_ERROR = 71     # kod wyjścia po nieobsłużonym błędzie krytycznym

# Kody wyjątków Windows (NTSTATUS), którymi kończy się proces po awarii natywnej
NT_STATUS = {
    0xC0000005: "Naruszenie dostępu do pamięci (access violation)",
    0xC000001D: "Niedozwolona instrukcja procesora",
    0xC0000094: "Dzielenie przez zero",
    0xC00000FD: "Przepełnienie stosu (stack overflow)",
    0xC0000135: "Nie znaleziono wymaganej biblioteki DLL",
    0xC0000139: "Nie znaleziono funkcji w bibliotece DLL",
    0xC0000142: "Nie udało się zainicjalizować biblioteki DLL",
    0xC0000374: "Uszkodzenie sterty pamięci (heap corruption)",
    0xC0000409: "Przepełnienie bufora stosu / natychmiastowe zakończenie (fail-fast)",
    0xC0000417: "Nieprawidłowy parametr w bibliotece uruchomieniowej C",
    0xC0000017: "Brak pamięci",
    0xE06D7363: "Nieobsłużony wyjątek C++",
    0x80000003: "Punkt przerwania (breakpoint)",
}
# Zakończenia, które nie są awarią (wylogowanie, Ctrl+C, zamknięcie przez debugger/menedżer zadań)
NOT_A_CRASH = {0xC000013A, 0x40010004}


# ---------------------------------------------------------------- folders
def logs_dir() -> Path:
    p = data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def new_run_id() -> str:
    return f"{_dt.datetime.now():%Y-%m-%d_%H-%M-%S}_{os.getpid()}"


def run_dir(run_id: str) -> Path:
    p = logs_dir() / run_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def prune_runs(keep: int = KEEP_RUNS, protect: set[str] | None = None) -> None:
    protect = protect or set()
    runs = sorted((d for d in logs_dir().iterdir() if d.is_dir()), key=lambda d: d.name, reverse=True)
    for d in runs[keep:]:
        if d.name not in protect and not _is_active(d):
            shutil.rmtree(d, ignore_errors=True)


def _is_active(d: Path) -> bool:
    st = read_json(d / "state.json")
    return st.get("phase") in ("startup", "running") and pid_alive(int(st.get("pid", 0)))


# ---------------------------------------------------------------- helpers
def read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_json(p: Path, data: dict) -> None:
    try:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:
        pass


def read_text(p: Path, limit: int = 200_000) -> str:
    try:
        data = p.read_bytes()[-limit:]
        return data.decode("utf-8", "replace")
    except Exception:
        return ""


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def system_info() -> dict:
    info = {
        "app": f"{APP_NAME} {__version__}",
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "python": sys.version.split()[0],
        "os": f"{platform.system()} {platform.release()} ({platform.version()}) {platform.machine()}",
    }
    try:
        import PySide6
        from PySide6 import QtCore
        info["pyside6"] = PySide6.__version__
        info["qt"] = QtCore.qVersion()
    except Exception as e:  # PySide może być niedostępny właśnie z powodu błędu
        info["pyside6"] = f"niedostępny: {e}"
    return info


def format_info(info: dict) -> str:
    return "\n".join(f"{k:>11}: {v}" for k, v in info.items())


# ---------------------------------------------------------------- error codes
def exception_code(exc_type, exc, tb, prefix: str) -> str:
    """Stabilny kod błędu: ten sam błąd w tym samym miejscu kodu daje ten sam kod (np. ``SHD-E-3F2A91``)."""
    frames = traceback.extract_tb(tb) if tb else []
    ours = [f for f in frames if "studio_hd" in f.filename.replace("\\", "/")] or frames
    where = f"{Path(ours[-1].filename).name}:{ours[-1].name}" if ours else ""
    digest = hashlib.sha1(f"{getattr(exc_type, '__name__', exc_type)}|{where}".encode()).hexdigest()[:6].upper()
    return f"SHD-{prefix}-{digest}"


def native_code(returncode: int) -> tuple[str, str]:
    """Kod i opis dla awarii natywnej na podstawie kodu wyjścia procesu."""
    rc = returncode & 0xFFFFFFFF
    desc = NT_STATUS.get(rc)
    if desc is None:
        if returncode == 3:
            desc = "Przerwanie programu (abort) – zwykle krytyczny błąd Qt"
        elif returncode < 0:
            return f"SHD-N-SIG{-returncode}", tr("Proces zakończony sygnałem") + f" {-returncode}"
        else:
            desc = "Nieoczekiwane zakończenie procesu"
    return f"SHD-N-{rc:08X}", f"{tr(desc)} (0x{rc:08X})"


def is_crash_exit(returncode: int, has_report: bool, has_fault: bool, phase: str | None = None) -> bool:
    if returncode == 0:
        return has_report
    rc = returncode & 0xFFFFFFFF
    if rc in NOT_A_CRASH:
        return False
    if returncode == 1 and not has_report and not has_fault and phase in ("running", "clean"):
        return False  # działający program zamknięty z zewnątrz (menedżer zadań, taskkill)
    if phase == "clean" and not has_report:
        return False  # padł dopiero przy zwalnianiu bibliotek po poprawnym zamknięciu – nic nie przepadło
    return True


# ---------------------------------------------------------------- logging
_qt_handler_installed = False


def setup_logging(run_id: str, level: int = logging.INFO) -> Path:
    path = run_dir(run_id) / "app.log"
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_studio_hd", False):
            root.removeHandler(h)
    h = logging.handlers.RotatingFileHandler(path, maxBytes=5_000_000, backupCount=1, encoding="utf-8")
    h._studio_hd = True
    h.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s [%(threadName)s] %(name)s: %(message)s",
                                     "%Y-%m-%d %H:%M:%S"))
    root.addHandler(h)
    root.setLevel(logging.DEBUG if os.environ.get("STUDIOHD_DEBUG") else level)
    logging.captureWarnings(True)
    return path


def install_qt_message_handler() -> None:
    """Przekierowuje ostrzeżenia Qt (qWarning, qCritical…) do logu – często wskazują przyczynę awarii."""
    global _qt_handler_installed
    if _qt_handler_installed:
        return
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    qlog = logging.getLogger("qt")
    levels = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO,
              QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR,
              QtMsgType.QtFatalMsg: logging.CRITICAL}

    def handler(mode, ctx, msg):
        try:
            where = f" ({ctx.file}:{ctx.line})" if ctx is not None and ctx.file else ""
            qlog.log(levels.get(mode, logging.WARNING), "%s%s", msg, where)
            if mode == QtMsgType.QtFatalMsg:
                for h in logging.getLogger().handlers:
                    h.flush()
        except Exception:
            pass

    qInstallMessageHandler(handler)
    _qt_handler_installed = True


# ---------------------------------------------------------------- per-run context (proces aplikacji)
class RunContext:
    """Stan bieżącego uruchomienia: log, faulthandler, faza, raport błędu."""

    def __init__(self, run_id: str | None = None, supervised: bool = False):
        self.run_id = run_id or new_run_id()
        self.dir = run_dir(self.run_id)
        self.supervised = supervised
        self.log_path = setup_logging(self.run_id)
        self._fault_file = None
        self._state = {"pid": os.getpid(), "phase": "startup", "supervised": supervised,
                       "started": _dt.datetime.now().isoformat(timespec="seconds"), "argv": sys.argv[1:]}
        write_json(self.dir / "state.json", self._state)
        global _current
        _current = self
        try:
            self._fault_file = open(self.dir / "fault.txt", "w", encoding="utf-8")
            faulthandler.enable(file=self._fault_file, all_threads=True)
        except Exception:
            log.exception("Nie udało się włączyć faulthandler")
        log.info("=== Start %s %s (run %s, nadzorca: %s) ===", APP_NAME, __version__, self.run_id,
                 "tak" if supervised else "nie")
        for line in format_info(system_info()).splitlines():
            log.info(line.strip())
        log.info("argumenty: %s", sys.argv[1:])
        try:
            prune_runs(protect={self.run_id})
        except Exception:
            log.exception("Sprzątanie starych logów nie powiodło się")

    def set_phase(self, phase: str) -> None:
        self._state["phase"] = phase
        write_json(self.dir / "state.json", self._state)
        log.info("faza: %s", phase)

    @property
    def phase(self) -> str:
        return self._state["phase"]

    def note(self, section: str, values: dict) -> None:
        """Dopisuje informacje do ``state.json`` (sekcja w raporcie błędu, np. ``video``)."""
        self._state.setdefault(section, {}).update(values)
        write_json(self.dir / "state.json", self._state)

    def write_crash(self, kind: str, code: str, message: str, details: str) -> dict:
        """``kind``: ``startup`` (nie udało się uruchomić) albo ``runtime`` (błąd w trakcie działania)."""
        data = {"kind": kind, "code": code, "message": message, "details": details,
                "time": _dt.datetime.now().isoformat(timespec="seconds"), "pid": os.getpid()}
        write_json(self.dir / "crash.json", data)
        return data

    def finish(self, exit_code: int = 0) -> None:
        global _current
        log.info("=== Koniec (kod %s) ===", exit_code)
        self.set_phase("clean" if exit_code == 0 else "failed")
        if _current is self:
            _current = None
        try:
            faulthandler.disable()
            if self._fault_file:
                self._fault_file.close()
                if exit_code == 0 and (self.dir / "fault.txt").stat().st_size == 0:
                    (self.dir / "fault.txt").unlink()
        except Exception:
            pass
        logging.shutdown()


_current: RunContext | None = None


def note(section: str, **values) -> None:
    """Informacje do raportu błędu bieżącego uruchomienia (etap 11: Tryb Wideo – wersje PyAV/FFmpeg, koder
    eksportu, ostatnia akcja). Bez ``RunContext`` (testy, skrypty) nic nie robi; nigdy nie rzuca wyjątku."""
    ctx = _current
    if ctx is None:
        return
    try:
        ctx.note(section, {k: str(v)[:300] for k, v in values.items()})
    except Exception:  # noqa: BLE001 - diagnostyka nie może psuć programu
        pass


def encoder_summary() -> str:
    """Stan koderów H.264 z ``encoders.json`` (sprawdzony / zawodny) – bez importu modułów wideo."""
    st = read_json(data_root() / "encoders.json")
    parts = []
    for name, v in st.items():
        if isinstance(v, dict):
            parts.append(f"{name}: " + ("OK" if v.get("ok") else f"{tr('błąd')} ({str(v.get('error', ''))[:160]})"))
    return "; ".join(parts)


# ---------------------------------------------------------------- crash analysis (nadzorca / kolejny start)
def analyze_run(run_id_or_dir, returncode: int | None = None) -> dict | None:
    """Zwraca opis awarii danego uruchomienia albo ``None``, jeśli zakończyło się poprawnie."""
    d = Path(run_id_or_dir) if isinstance(run_id_or_dir, Path) else logs_dir() / run_id_or_dir
    state = read_json(d / "state.json")
    crash = read_json(d / "crash.json")
    fault = read_text(d / "fault.txt").strip()
    if returncode is None:  # analiza po fakcie (proces bez nadzorcy)
        if state.get("phase") in (None, "clean") or state.get("handled"):
            return None
        if state.get("phase") in ("startup", "running") and pid_alive(int(state.get("pid", 0))):
            return None  # ten program wciąż działa (np. drugie okno Studio-HD)
        if not crash and not fault and state.get("phase") != "startup":
            return None
    elif not is_crash_exit(returncode, bool(crash), bool(fault), state.get("phase")):
        return None
    d.mkdir(parents=True, exist_ok=True)
    if crash:
        kind, code, message, details = crash["kind"], crash["code"], crash["message"], crash.get("details", "")
    else:
        kind = "runtime" if state.get("phase") in ("running", "clean") else "startup"
        if returncode is not None:
            code, message = native_code(returncode)
        else:
            code, message = "SHD-N-UNKNOWN", tr("Program zakończył się nieoczekiwanie")
        first = next((ln for ln in fault.splitlines() if ln.startswith("Fatal Python error")), "")
        if first:  # np. „Fatal Python error: Aborted” – kod wyjścia sam tego nie mówi
            message += f" – {first.strip()}"
        details = fault
    return {"kind": kind, "code": code, "message": message, "details": details, "dir": str(d),
            "log": str(d / "app.log"), "state": state, "returncode": returncode}


def build_report(crash: dict, log_lines: int = 150) -> str:
    d = Path(crash["dir"])
    st = crash.get("state", {})
    kind = {"startup": tr("błąd uruchamiania"), "runtime": tr("awaria w trakcie działania")}.get(
        crash["kind"], tr("błąd w trakcie działania"))
    parts = [
        f"{APP_NAME} {__version__} – {tr('raport błędu')}",
        f"{tr('Kod błędu')}: {crash['code']}",
        f"{tr('Opis')}: {crash['message']}",
        f"{tr('Rodzaj')}: {kind}",
        f"{tr('Start programu')}: {st.get('started', '?')}   {tr('Raport')}: {_dt.datetime.now():%Y-%m-%d %H:%M:%S}",
    ]
    if crash.get("returncode") is not None:
        parts.append(f"{tr('Kod wyjścia procesu')}: {crash['returncode']} (0x{crash['returncode'] & 0xFFFFFFFF:08X})")
    parts += ["", "--- System ---", format_info(system_info())]
    video = dict(st.get("video") or {})
    enc = encoder_summary()
    if enc:
        video["encoders"] = enc
    if video:
        parts += ["", f"--- {tr('Tryb Wideo')} ---", format_info(video)]
    if crash.get("details"):
        parts += ["", f"--- {tr('Szczegóły / stos wywołań')} ---", crash["details"].strip()]
    tail = read_text(d / "app.log").splitlines()[-log_lines:]
    if tail:
        parts += ["", f"--- {tr('Ostatnie linie logu')} ({d / 'app.log'}) ---", *tail]
    text = "\n".join(parts) + "\n"
    try:
        (d / "report.txt").write_text(text, encoding="utf-8")
    except Exception:
        pass
    return text


def mark_handled(run_dir_path) -> None:
    p = Path(run_dir_path) / "state.json"
    st = read_json(p)
    if st:
        st["handled"] = True
        write_json(p, st)


def unhandled_previous_crash(current_run: str) -> dict | None:
    """Awaria poprzedniego uruchomienia, której nikt jeszcze nie zgłosił (np. program działał bez nadzorcy)."""
    try:
        runs = sorted((d for d in logs_dir().iterdir() if d.is_dir() and d.name != current_run),
                      key=lambda d: d.name, reverse=True)
    except Exception:
        return None
    for d in runs[:3]:
        crash = analyze_run(d)
        if crash:
            return crash
    return None


def open_folder(path) -> None:
    p = str(path)
    try:
        if os.name == "nt":
            os.startfile(p)  # noqa: S606
        elif sys.platform == "darwin":
            import subprocess
            subprocess.Popen(["open", p])
        else:
            import subprocess
            subprocess.Popen(["xdg-open", p])
    except Exception:
        log.exception("Nie udało się otworzyć folderu %s", p)


def flush_clipboard() -> None:
    """Oddaje skopiowane dane systemowi. Qt tylko obiecuje je Windows i dostarcza dopiero przy wklejaniu, więc
    znikały razem z procesem kończonym przez ``TerminateProcess``, a gdy proces żył, ale nie obsługiwał komunikatów
    (nadzorca czekający na program), wklejanie w innym programie zawisało. Bez Qt i OLE nic nie robi; schowka
    należącego do innego programu nie rusza."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.WinDLL("ole32").OleFlushClipboard()
        except Exception:  # noqa: BLE001 - schowek nie może przeszkodzić w zamknięciu programu
            pass


def native_message_box(title: str, text: str) -> None:
    """Ostateczność, gdy nie da się pokazać okna Qt (np. uszkodzona instalacja PySide6)."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x10 | 0x40000)  # MB_ICONERROR | MB_TOPMOST
            return
        except Exception:
            pass
    try:
        sys.stderr.write(f"{title}\n{text}\n")
    except Exception:
        pass
