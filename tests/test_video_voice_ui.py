"""Nowości, etap 28: nagrywanie głosu w Trybie Wideo – zakładka „Głos”, ● w pasku transportu, komentarz na żywo,
odliczanie, Esc, skok głowicy, zakres I/O, zapis projektu, Voice to text (sztuczny silnik). Mikrofon – ``FakeSource``."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from studio_hd.video import edit
from studio_hd.video import recorder as R
from studio_hd.video import script as SC
from studio_hd.video import stt
from studio_hd.video.timeline import TICKS_PER_SECOND as S, frame_ticks
from tests.media_samples import make_video
from tests.test_video_ui import _video_window, _wait


@pytest.fixture(scope="module")
def clip6(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("voice") / "gra.mp4", seconds=6, fps=30, size=(320, 180))


@pytest.fixture
def mic(monkeypatch):
    """Sztuczny mikrofon: sinus 440 Hz w czasie rzeczywistym (porcje 10 ms)."""
    monkeypatch.setattr(R.Recorder, "source_factory", lambda _d, _r: R.FakeSource(440.0, sizes=(480,)))
    yield


def _vw(tmp_path, clip, countdown=False):
    w, ws, aid = _video_window(tmp_path, clip)
    # nagranie gry bez oznaczania jego ścieżki „Mikrofon” jako głosu – te testy liczą tylko nagrane komentarze
    # (ścieżka mikrofonu z OBS: test_video_voice_tracks.py)
    ws.settings.setValue("stt/auto_voice", False)
    ws.insert_asset(aid, at=0)
    ws.settings.setValue("video/rec_countdown", countdown)
    ws.settings.setValue("video/rec_tip", False)
    ws.voice_panel.load()
    ws.voice.ask = lambda _t, _x: True
    return w, ws


def _voice_clips(ws):
    return [(t, c) for t in ws.seq.audio_stack() if t.voice for c in t.clips]


def _record(ws, qapp, seconds=0.8):
    ws.toggle_record()
    assert _wait(lambda: ws.voice.state == "recording", 3000)
    QTest.qWait(int(seconds * 1000))
    qapp.processEvents()


# ---------------------------------------------------------------- bez mikrofonu

def test_no_microphone_disables_record(qapp, tmp_path, clip6):
    w, ws = _vw(tmp_path, clip6)
    assert "voice" in ws.library.pages and ws.library.pages["voice"] is ws.voice_panel
    ws.show_library("voice")
    assert not ws.voice.available() and not ws.voice_panel.rec_btn.isEnabled()
    assert ws.voice_panel.rec_btn.property("tip_key") == "Nie znaleziono mikrofonu"
    assert not ws.voice_panel.stt_box.isEnabled()                    # Voice to text – „wkrótce”
    assert ws.voice.start() is False and ws.voice.state == "idle"
    assert ws.actions_by_id["record_voice"].shortcut().toString() == "Ctrl+Shift+R"
    from tests.test_video_ui import _all_buttons_without_tip
    assert not _all_buttons_without_tip(ws)
    ws.close()


# ---------------------------------------------------------------- komentarz na żywo

def test_live_comment_lands_where_spoken_and_playback_continues(qapp, tmp_path, clip6, mic):
    w, ws = _vw(tmp_path, clip6)
    ws.show_library("voice")
    assert ws.voice_panel.rec_btn.isEnabled()
    undo0 = ws.doc.undo_stack.count()
    ws.player.play()
    assert _wait(lambda: ws.player.position > S // 2, 4000)
    head = ws.player.position
    _record(ws, qapp, 0.8)
    assert ws.transport.recording and ws.preview.rec_badge and ws.timeline.rec_pending is not None
    ws.timeline.grab()                                               # rysowanie „● Nagrywanie…”
    ws.toggle_record()                                               # drugi ● – koniec, film gra dalej
    assert ws.voice.state == "idle" and ws.player.playing
    assert ws.timeline.rec_pending is None and not ws.transport.recording
    (t, c), = _voice_clips(ws)
    assert t.name == "Głos" and c.name.startswith("Głos 001")
    assert abs(c.start - head) <= S // 4                             # w miejscu mowy (zegar podglądu)
    assert c.start % frame_ticks(ws.seq.fps) == 0
    assert 0.5 * S < c.end - c.start < 1.6 * S
    assert c.props.get("gain_norm", 0) < 0                           # sinus −6 dBFS → ściszony do −14 LUFS
    assert ws.doc.undo_stack.count() == undo0 + 1
    assert Path(ws.voice.last_take.path).is_file()
    # drugi komentarz – osobny krok, ta sama ścieżka (nie nachodzi)
    QTest.qWait(300)
    _record(ws, qapp, 0.6)
    ws.player.pause()                                                # Spacja / pauza = koniec komentarza
    assert ws.voice.state == "idle"
    clips = _voice_clips(ws)
    assert len(clips) == 2 and {x[0].uid for x in clips} == {t.uid}
    assert ws.doc.undo_stack.count() == undo0 + 2
    ws.doc.undo_stack.undo()
    assert len(_voice_clips(ws)) == 1
    assert Path(ws.voice.last_take.path).is_file()                   # plik zostaje po cofnięciu
    assert _wait(lambda: len(w.lib.search(kinds=("audio",))) == 2, 3000)
    ws.close()


def test_retake_new_track_and_replace(qapp, tmp_path, clip6, mic):
    w, ws = _vw(tmp_path, clip6)
    for _ in range(2):                                               # dwa duble w tym samym miejscu
        ws.player.seek(S)
        _record(ws, qapp, 0.6)
        ws.voice.finish()
        ws.player.pause()
    names = sorted({t.name for t, _c in _voice_clips(ws)})
    assert names == ["Głos", "Głos 2"]
    ws.settings.setValue("video/rec_mode", "replace")
    ws.player.seek(S)
    _record(ws, qapp, 0.6)
    ws.voice.finish()
    ws.player.pause()
    first = [t for t in ws.seq.audio_stack() if t.name == "Głos"][0]
    new = [c for c in first.clips if c.name.startswith("Głos 003")]
    assert len(new) == 1                                             # nadpisany fragment, reszta dubla – poza nim
    assert all(c.end <= new[0].start or c.start >= new[0].end for c in first.clips if c is not new[0])
    assert all(c.src_in > 0 for c in first.clips if c is not new[0])  # stary klip: tylko ogon za nowym
    ws.close()


# ---------------------------------------------------------------- odliczanie, Esc

def test_countdown_and_escape(qapp, tmp_path, clip6, mic):
    w, ws = _vw(tmp_path, clip6, countdown=True)
    ws.player.seek(S)
    ws.toggle_record()
    assert ws.voice.state == "countdown" and ws.preview.countdown == 3 and not ws.player.playing
    QTest.keyClick(ws.timeline, Qt.Key.Key_Escape)                   # Esc – przerwij odliczanie
    assert ws.voice.state == "idle" and ws.preview.countdown is None
    ws.toggle_record()
    assert _wait(lambda: ws.voice.state == "recording", 5000)        # 3-2-1, potem odtwarzanie i nagrywanie
    assert ws.player.playing
    QTest.qWait(400)
    path = ws.voice._path
    QTest.keyClick(ws.timeline, Qt.Key.Key_Escape)                   # Esc – odrzuć komentarz
    assert ws.voice.state == "idle" and not _voice_clips(ws)
    assert not path.exists() and not path.with_suffix(".part.wav").exists()
    assert ws.player.playing                                         # film leci dalej
    ws.player.pause()
    ws.close()


# ---------------------------------------------------------------- skok głowicy, zmiana zakładki

def test_jump_finishes_comment_before_seek(qapp, tmp_path, clip6, mic):
    w, ws = _vw(tmp_path, clip6)
    ws.player.seek(S // 2)
    _record(ws, qapp, 0.7)
    before = ws.player.position
    x = int(ws.timeline.t_to_x(4 * S))
    QTest.mouseClick(ws.timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, 8))
    qapp.processEvents()
    assert ws.voice.state == "idle"
    (_t, c), = _voice_clips(ws)
    assert c.end <= before + S // 3                                  # zakończony przed skokiem
    ws.player.pause()
    # odmowa w pytaniu – klik zignorowany, nagrywanie trwa
    ws.player.seek(5 * S)
    _record(ws, qapp, 0.4)
    ws.voice.ask = lambda _t, _x: False
    QTest.mouseClick(ws.timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, 8))
    assert ws.voice.state == "recording"
    ws.voice.discard()
    ws.player.pause()
    ws.close()


def test_sequence_tab_change_asks(qapp, tmp_path, clip6, mic):
    w, ws = _vw(tmp_path, clip6)
    first = ws.seq.uid
    second = ws.new_sequence(values=("Druga", 1920, 1080, ws.seq.fps))
    assert second is not None and second.uid in ws.project.open_sequences
    ws.set_current(first)
    ws.player.seek(0)
    _record(ws, qapp, 0.5)
    ws.voice.ask = lambda _t, _x: False
    ws._tab_activated(second.uid)
    assert ws.voice.state == "recording" and ws.seq.uid == first
    ws.voice.ask = lambda _t, _x: True
    ws._tab_activated(second.uid)
    assert ws.voice.state == "idle" and ws.seq.uid == second.uid
    seq1 = ws._find_seq(first)
    assert any(t.voice and t.clips for t in seq1.tracks)            # komentarz trafił do pierwszej sekwencji
    ws.close()


# ---------------------------------------------------------------- zakres I/O

def test_io_range_auto_stop(qapp, tmp_path, clip6, mic):
    w, ws = _vw(tmp_path, clip6)
    ws.settings.setValue("video/rec_io", True)
    ws.settings.setValue("video/rec_norm", False)
    ws.seq.in_point, ws.seq.out_point = 2 * S + S // 2, 3 * S + S // 2
    ws.player.seek(5 * S)
    ws.toggle_record()
    assert _wait(lambda: ws.voice.state == "recording", 3000)
    assert ws.player.position < 2 * S + S // 2                       # od In − 2 s
    assert _wait(lambda: ws.voice.state == "idle", 6000)              # stop na Out
    assert not ws.player.playing
    (_t, c), = _voice_clips(ws)
    assert c.start == 2 * S + S // 2 and abs((c.end - c.start) - S) <= frame_ticks(ws.seq.fps)
    assert "gain_norm" not in c.props
    ws.close()


# ---------------------------------------------------------------- zapis projektu

def test_recordings_move_next_to_project_and_reload(qapp, tmp_path, clip6, mic):
    from studio_hd.core.project import Project
    w, ws = _vw(tmp_path, clip6)
    ws.player.seek(S)
    _record(ws, qapp, 0.5)
    ws.voice.finish()
    ws.player.pause()
    (_t, c), = _voice_clips(ws)
    ref = ws.project.media.get(c.media)
    from studio_hd.ui.video.voice_panel import temp_recordings_dir
    assert Path(ref.path).parent.resolve() == temp_recordings_dir().resolve()
    target = tmp_path / "proj" / "Mój film.shd"
    target.parent.mkdir()
    assert ws.voice.move_recordings(str(target), ask=False) == 1
    assert Path(ref.path).parent == target.parent / "Mój film – nagrania" and Path(ref.path).is_file()
    ws.project.save(str(target))
    back = Project.load(str(target))
    r2 = back.media.get(ref.uid)
    assert r2 is not None and not r2.missing and Path(r2.path).name == "Głos 001.wav"
    # kolejne nagranie zapisanego projektu – od razu obok projektu
    ws.player.seek(3 * S)
    _record(ws, qapp, 0.5)
    assert ws.voice._path.parent == target.parent / "Mój film – nagrania"
    ws.voice.finish()
    ws.player.pause()
    ws.close()


# ---------------------------------------------------------------- Voice to text

class _FakeEngine:
    name = "fake"
    reason = ""

    def __init__(self):
        self.calls = []

    def available(self):
        return True

    def transcribe(self, audio, track=0, language=None, task="transcribe", progress=None, cancel=None):
        self.calls.append((audio, track, task))
        if progress:
            progress(1, 1)
        return [stt.Segment(0.0, 0.4, "Cześć!")]


def test_voice_to_text_menu_and_fake_engine(qapp, tmp_path, clip6, mic):
    w, ws = _vw(tmp_path, clip6)
    ws.player.seek(S)
    _record(ws, qapp, 0.6)
    ws.voice.finish()
    ws.player.pause()
    (t, c), = _voice_clips(ws)

    def v2t_action():
        m = ws.build_context_menu(c.uid, t.uid, c.start)
        return next(a for a in m.actions() if a.text() == "Generuj napisy z głosu…")
    assert v2t_action().isEnabled()                                   # etap 29: bez modelu – okno z „Pobierz…”
    assert ws.voice_to_text(c.uid, ask=False) is None                 # brak silnika – tylko komunikat
    eng = _FakeEngine()
    stt.set_engine(eng)
    ws.stt.in_process = True
    try:
        n0 = ws.doc.undo_stack.count()
        assert ws.voice_to_text(c.uid, ask=False)
        assert ws.stt.wait(20)
        out = [x for tt in ws.seq.visual_stack() for x in tt.clips if (x.props.get("script") or {}).get("from")]
        assert len(out) == 1 and SC.text_of(out[0]) == "Cześć!" and out[0].start == c.start
        assert edit.find_clip(ws.seq, out[0].uid)[0].name == "Napisy – Głos"
        assert ws.doc.undo_stack.count() == n0 + 1 and eng.calls[0][2] == "transcribe"
        assert isinstance(eng.calls[0][0], stt.Audio) and eng.calls[0][0].rate == 16000
    finally:
        stt.set_engine(None)
    ws.close()
