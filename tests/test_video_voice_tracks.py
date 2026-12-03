"""Ścieżka mikrofonu z nagrania OBS (kilka ścieżek dźwięku): rozpoznawanie po nazwie, wstawianie na ścieżkę
z głosem (napisy z głosu, ściszanie muzyki), przełącznik w Ustawieniach i ręczne „Ścieżka z głosem” w menu."""
from __future__ import annotations

import pytest

from studio_hd.video import edit
from studio_hd.video.media import AudioTrack, MediaInfo, is_voice_title, voice_positions
from studio_hd.video.timeline import MediaRef, Sequence, s_to_ticks

S = s_to_ticks(1)


def _ref(*titles: str, uid: str = "m1") -> MediaRef:
    info = MediaInfo("x.mkv", 1, 10.0, has_video=True, width=1920, height=1080, fps_num=30, fps_den=1,
                     audio=[AudioTrack(i, n, "aac", 2, 48000, title=t) for n, (i, t) in enumerate(enumerate(titles, 1))])
    return MediaRef(uid, "x.mkv", "sig-" + uid, info)


@pytest.mark.parametrize("title", ["Mikrofon", "Mikro", "Mic/Aux", "Mic1", "mic", "Microphone", "Głos",
                                   "glos", "Komentarz", "Voice", "Lektor"])
def test_voice_titles(title):
    assert is_voice_title(title)


@pytest.mark.parametrize("title", ["", "Gra", "Track2", "Desktop Audio", "Discord", "Discord voice", "Muzyka",
                                   "Głośność", "Microsoft Teams", "Mikrofon + gra (mix)"])
def test_not_voice_titles(title):
    assert not is_voice_title(title)


def test_voice_positions_need_two_tracks():
    assert voice_positions(_ref("Mikro", "Track2", "Gra").info.audio) == [0]
    assert voice_positions(_ref("Gra", "Mikrofon", "Discord").info.audio) == [1]
    assert voice_positions(_ref("Mikrofon").info.audio) == []          # jedna ścieżka – nie wiadomo, co w niej
    assert voice_positions(_ref("Gra", "Track2").info.audio) == []


def test_insert_marks_mic_track_as_voice():
    seq = Sequence.create(audio_tracks=1)
    clips = seq.insert_media(_ref("Mikro", "Track2", "Gra"), at=0, voice=True)
    audio = seq.tracks_of("audio")
    assert [t.voice for t in audio] == [True, False, False]
    by_track = {edit.find_clip(seq, c.uid)[0].uid: c for c in clips if c.audio_track is not None}
    assert by_track[audio[0].uid].audio_track == 0 and by_track[audio[2].uid].audio_track == 2
    assert len({c.link for c in clips}) == 1                         # nadal przypięte do obrazu


def test_insert_without_voice_option_keeps_old_behaviour():
    seq = Sequence.create(audio_tracks=1)
    seq.insert_media(_ref("Mikro", "Gra"), at=0)
    assert not any(t.voice for t in seq.tracks_of("audio"))


def test_game_audio_skips_voice_track_and_mic_skips_game_track():
    seq = Sequence.create(audio_tracks=1)
    seq.insert_media(_ref("Gra", "Mikrofon"), at=0, voice=True)
    a1, a2 = seq.tracks_of("audio")
    assert (a1.voice, a2.voice) == (False, True)
    # drugie nagranie dalej na osi: mikrofon na tę samą ścieżkę głosu, gra na ścieżkę gry
    clips = seq.insert_media(_ref("Mikrofon", "Gra", uid="m2"), at=20 * S, voice=True)
    assert len(seq.tracks_of("audio")) == 2
    for c in clips:
        if c.audio_track is not None:
            t, _c = edit.find_clip(seq, c.uid)
            assert t.voice == (c.audio_track == 0)


def test_mic_never_lands_on_music_or_busy_track():
    seq = Sequence.create(audio_tracks=1)
    music = seq.tracks_of("audio")[0]
    music.music = True
    seq.insert_media(_ref("Mikro", "Gra"), at=0, voice=True)
    assert not music.voice
    voice = [t for t in seq.tracks_of("audio") if t.voice]
    assert len(voice) == 1 and voice[0].clips[0].audio_track == 0


def test_settle_voice_after_drop_on_other_track():
    """Upuszczenie na konkretną ścieżkę przenosi klip mikrofonu – ścieżka z głosem idzie za nim."""
    seq = Sequence.create(audio_tracks=1)
    before = {t.uid for t in seq.tracks if t.voice}
    clips = seq.insert_media(_ref("Mikro", "Gra"), at=0, voice=True)
    target = seq.add_track("audio")
    mic = next(c for c in clips if c.audio_track == 0)
    old, _c = edit.find_clip(seq, mic.uid)
    assert old.voice
    edit.move_to(seq, [mic.uid], 0, target.uid, linked=False, anchor=mic.uid)
    edit.settle_voice(seq, clips, [0], before)
    assert target.voice and not old.voice


# ---------------------------------------------------------------- interfejs

@pytest.fixture
def obs_clip(tmp_path):
    from tests.media_samples import make_video
    return make_video(tmp_path / "obs.mp4", seconds=2, fps=30,
                      audio=[("Mikro", 300.0, 0.3), ("Track2", 500.0, 0.0), ("Gra", 440.0, 0.5)])


def test_workspace_insert_marks_voice_and_manual_toggle(qapp, tmp_path, obs_clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, obs_clip)
    ws.insert_asset(aid, at=0)
    seq = ws.seq
    voice = [t for t in seq.tracks_of("audio") if t.voice]
    assert len(voice) == 1 and voice[0].clips[0].audio_track == 0
    mic = voice[0].clips[0]

    def texts(m):
        return [a.text() for a in m.actions() if a.text()]
    menu = ws.build_context_menu(mic.uid, voice[0].uid, None)
    assert "Generuj napisy z głosu…" in texts(menu)
    toggle = next(a for a in menu.actions() if a.text() == "Ścieżka z głosem")
    assert toggle.isCheckable() and toggle.isChecked()
    # ręcznie: odznaczenie (jeden krok cofania) – znika „Generuj napisy z głosu…”
    n = ws.doc.undo_stack.count()
    toggle.trigger()
    assert not voice[0].voice and ws.doc.undo_stack.count() == n + 1
    assert "Generuj napisy z głosu…" not in texts(ws.build_context_menu(mic.uid, voice[0].uid, None))
    # ręcznie z menu nagłówka ścieżki gry
    game = next(t for t in seq.tracks_of("audio") if t.clips and t.clips[0].audio_track == 2)
    head = ws.build_context_menu(None, game.uid, None)
    next(a for a in head.actions() if a.text() == "Ścieżka z głosem").trigger()
    assert game.voice
    ws.doc.undo_stack.undo()
    assert not ws.doc.track(game.uid).voice


def test_setting_off_leaves_tracks_unmarked(qapp, tmp_path, obs_clip):
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, obs_clip)
    ws.settings.setValue("stt/auto_voice", False)
    ws.insert_asset(aid, at=0)
    assert not any(t.voice for t in ws.seq.tracks_of("audio"))
    from studio_hd.ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(ws.settings, w)
    dlg.show_page("speech")
    page = dlg.page("speech")
    assert not page.auto_voice.isChecked()
    page.auto_voice.setChecked(True)
    page.save(ws.settings)
    from studio_hd.ui.video import stt_jobs as STJ
    assert STJ.stt_opt(ws.settings, "stt/auto_voice") is True
    dlg.deleteLater()
