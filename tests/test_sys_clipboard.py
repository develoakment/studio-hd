"""Kopiowanie i wklejanie, gdy schowek jest zajęty albo ma tylko zapowiedź danych (SHD-E-95DEF8)."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication

from studio_hd.ui import sys_clipboard as SCB
from studio_hd.ui.main_window import ITEMS_MIME
from studio_hd.video import clipboard as CB


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(SCB, "READ_WAIT_S", 0.0)


def _fill(mime: str, raw: bytes) -> None:
    md = QMimeData()
    md.setData(mime, raw)
    QGuiApplication.clipboard().setMimeData(md)


@pytest.fixture
def busy(monkeypatch):
    """Zajęty schowek: zapis nic nie zmienia (Qt nie zgłasza błędu). Zwraca listę prób."""
    tries = []

    class Busy:
        def __init__(self, cb):
            self.cb = cb

        def setMimeData(self, md):
            tries.append(md)

        def __getattr__(self, name):
            return getattr(self.cb, name)

    class App:
        @staticmethod
        def clipboard():
            return Busy(QGuiApplication.clipboard())
    monkeypatch.setattr(SCB, "QGuiApplication", App)
    return tries


def test_put_and_read(qapp):
    QGuiApplication.clipboard().clear()
    assert not SCB.has("x/a") and SCB.read("x/a") == b"" and SCB.read_json("x/a") is None
    assert SCB.put("x/a", b'{"a": 1}') and SCB.has("x/a") and SCB.read_json("x/a") == {"a": 1}
    for broken in (b"", b"{", b"\xff\xfe"):
        _fill("x/a", broken)
        assert SCB.read_json("x/a") is None


def test_graphics_paste_of_empty_promise(qapp, tmp_path):
    from tests.test_ui import _window
    w = _window(tmp_path)
    for broken in (b"", b"[", b"{}", b"[]"):
        _fill(ITEMS_MIME, broken)
        w.statusBar().clearMessage()
        w.a_paste.trigger()                                       # wcześniej: JSONDecodeError
        assert not w.scene.design_items() and "skopiuj jeszcze raz" in w.statusBar().currentMessage()
    w.insert_shape("star")
    w.select_all()
    assert w.copy()
    w.paste()
    assert len(w.scene.design_items()) == 2
    w.project.mark_saved()
    w.close()


def test_graphics_cut_keeps_items_when_copy_fails(qapp, tmp_path, busy):
    from tests.test_ui import _window
    w = _window(tmp_path)
    QGuiApplication.clipboard().clear()
    w.insert_shape("star")
    w.select_all()
    w.cut()
    assert len(busy) == SCB.PUT_TRIES and len(w.scene.design_items()) == 1
    assert "zajęty" in w.statusBar().currentMessage()
    w.project.mark_saved()
    w.close()


def test_video_cut_keeps_clips_when_copy_fails(qapp, tmp_path, busy):
    from tests.media_samples import make_video
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, make_video(tmp_path / "gra.mp4", seconds=2, fps=30))
    ws.insert_asset(aid, at=0)
    QGuiApplication.clipboard().clear()
    n = sum(len(t.clips) for t in ws.seq.tracks)
    ws.timeline.select([ws.seq.tracks[0].clips[0].uid])
    ws.timeline.setFocus()
    said = []
    ws.status.connect(said.append)
    assert ws.cut_clips() is None and sum(len(t.clips) for t in ws.seq.tracks) == n
    assert len(busy) == SCB.PUT_TRIES and "zajęty" in said[-1]
    w.project.mark_saved()
    ws.close()
