"""Prawdziwy schowek Windows: skopiowane dane zostają w systemie po zamknięciu programu, a schowek zajęty przez inny
program nie psuje kopiowania i wklejania.

Testy działają na prawdziwym schowku Windows (platforma offscreen ma własny, w pamięci procesu), ale w osobnej
stacji okien – każda ma swój schowek, więc schowek użytkownika zostaje nietknięty. Skrypt odmawia pracy
w ``WinSta0``."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != "nt", reason="schowek OLE – tylko Windows")

SCRIPT = r'''
import ctypes, os, subprocess, sys, time
from ctypes import wintypes as W

u = ctypes.WinDLL("user32", use_last_error=True)
for f, r, a in ((u.CreateWindowStationW, W.HANDLE, (W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID)),
                (u.SetProcessWindowStation, W.BOOL, (W.HANDLE,)), (u.GetProcessWindowStation, W.HANDLE, ()),
                (u.CreateDesktopW, W.HANDLE, (W.LPCWSTR, W.LPCWSTR, W.LPVOID, W.DWORD, W.DWORD, W.LPVOID)),
                (u.SetThreadDesktop, W.BOOL, (W.HANDLE,)),
                (u.GetUserObjectInformationW, W.BOOL, (W.HANDLE, ctypes.c_int, W.LPVOID, W.DWORD, W.LPVOID)),
                (u.GetClipboardData, W.HANDLE, (W.UINT,))):
    f.restype, f.argtypes = r, a

def isolate():
    ws = u.CreateWindowStationW(None, 0, 0x37F | 0xF0000, None)
    ok = ws and u.SetProcessWindowStation(ws)
    dk = ok and u.CreateDesktopW("Default", None, None, 0, 0x1FF | 0xF0000, None)
    ok = dk and u.SetThreadDesktop(dk)
    name = ctypes.create_unicode_buffer(256)
    u.GetUserObjectInformationW(u.GetProcessWindowStation(), 2, name, 512, None)
    if not ok or name.value.lower() in ("", "winsta0"):
        print("SKIP brak osobnej stacji okien"); sys.exit(77)

def formats():
    out, f = [], 0
    assert u.OpenClipboard(None)
    while (f := u.EnumClipboardFormats(f)):
        n = ctypes.create_unicode_buffer(128)
        u.GetClipboardFormatNameW(f, n, 128)
        if u.GetClipboardData(f):
            out.append(n.value or str(f))
    u.CloseClipboard()
    return out

def child(what):
    if what.startswith("hold"):                 # inny program, który trzyma otwarty schowek
        assert u.OpenClipboard(None)
        print("trzyma", flush=True)
        time.sleep(float(what[4:]))
        u.CloseClipboard()
        sys.exit(0)
    from PySide6.QtCore import QMimeData, QTimer
    from PySide6.QtWidgets import QApplication
    from studio_hd import launch, supervisor
    def window():
        app = QApplication(["x"])
        if what in ("text", "restart"):
            app.clipboard().setText("0:00 Start")
        elif what == "clips":
            md = QMimeData()
            md.setData("application/x-studiohd-clips", b"{}")
            app.clipboard().setMimeData(md)
        QTimer.singleShot(50, app.quit)
        app.exec()
        return 0
    if what == "restart":                       # nadzorca: okno awarii → „Uruchom ponownie” → czeka na program
        diag, runs = supervisor.diag, []
        class Proc:
            def wait(self):
                runs.append(1)
                if len(runs) > 1:
                    print("czeka", flush=True)
                    time.sleep(5)
                return 0
        supervisor.subprocess.Popen = lambda *a, **k: Proc()
        crash = {"code": "X", "message": "x", "dir": os.environ["STUDIOHD_DATA"], "kind": "runtime"}
        diag.analyze_run = lambda *_a: crash if len(runs) == 1 else None
        supervisor._show = lambda _c: (window(), "restart")[1]
        sys.exit(supervisor.run([]))
    rc = window()
    sys.frozen = True                           # jak wersja spakowana: TerminateProcess
    launch._exit(rc)

isolate()
if len(sys.argv) > 2:
    child(sys.argv[2])
u.OpenClipboard(None); u.EmptyClipboard(); u.CloseClipboard()
what = sys.argv[1]
cmd = [sys.executable, __file__, "child"]
if what == "restart":
    p = subprocess.Popen(cmd + [what], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "czeka"
    t = time.perf_counter()
    print(formats(), "SZYBKO" if time.perf_counter() - t < 2 else "ZAWIS")
    p.kill()
elif what == "busy":
    from PySide6.QtWidgets import QApplication
    from studio_hd.ui import sys_clipboard as C
    app, M = QApplication(["x"]), "application/x-studiohd-items"
    def hold(s):
        p = subprocess.Popen(cmd + [f"hold{s}"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
        assert p.stdout.readline().strip() == "trzyma"
        return p
    print("wolny", C.put(M, b"[1]"), C.read_json(M))
    p = hold(0.5)
    print("chwilowo", C.put(M, b"[2]"), C.read_json(M))
    p.wait()
    p = hold(30)
    print("stale", C.put(M, b"[3]"))
    p.kill()
    p.wait()
    print("po", C.has(M), C.read_json(M))       # sama zapowiedź poprzedniej kopii – format jest, danych brak
elif what == "foreign":                         # program zamykany, gdy w schowku są dane kogoś innego
    subprocess.run(cmd + ["text"], stdin=subprocess.DEVNULL, check=True)
    subprocess.run(cmd + ["nothing"], stdin=subprocess.DEVNULL, check=True)
    print(formats())
else:
    print("kod", subprocess.run(cmd + [what], stdin=subprocess.DEVNULL).returncode, formats())
'''


def _run(tmp_path, what: str) -> str:
    script = tmp_path / "schowek.py"
    script.write_text(SCRIPT, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}     # prawdziwy schowek Windows
    env.update(PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", STUDIOHD_DATA=str(tmp_path / "data"))
    (tmp_path / "data").mkdir(exist_ok=True)
    p = subprocess.run([sys.executable, str(script), what], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    if p.returncode == 77:
        pytest.skip(p.stdout.strip())
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout


def test_copied_data_survives_exit(tmp_path):
    out = _run(tmp_path, "text")
    assert "kod 0" in out and "'13'" in out                         # CF_UNICODETEXT
    out = _run(tmp_path, "clips")
    assert "kod 0" in out and "application/x-studiohd-clips" in out


def test_exit_leaves_foreign_clipboard(tmp_path):
    assert "'13'" in _run(tmp_path, "foreign")


def test_report_can_be_pasted_after_restart(tmp_path):
    out = _run(tmp_path, "restart")
    assert "SZYBKO" in out and "'13'" in out


def test_busy_clipboard(tmp_path):
    """SHD-E-95DEF8: Qt po ok. 0,3 s rezygnuje z zapisu do zajętego schowka – bez błędu, tylko z wpisem w logu."""
    out = _run(tmp_path, "busy")
    assert "wolny True [1]" in out
    assert "chwilowo True [2]" in out                               # krótka blokada – kolejna próba się udaje
    assert "stale False" in out and "po True None" in out
