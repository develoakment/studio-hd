"""Nowości, etap 29: Ustawienia → Mowa i napisy, okno „Generuj napisy z głosu”, napisy z całej ścieżki głosu
(atrapa silnika w procesie), ponowne generowanie i cofanie, napisy po nagraniu komentarza."""
from __future__ import annotations

import types

import pytest
from PySide6.QtTest import QTest

from studio_hd.ui.video import stt_jobs as J
from studio_hd.video import script as SC
from studio_hd.video import stt
from studio_hd.video import stt_models as SM
from studio_hd.video import stt_whisper as W
from studio_hd.video.timeline import TICKS_PER_SECOND as S
from tests.test_ui import _all_buttons_without_tip
from tests.test_video_stt_models import fake  # noqa: F401 – fixture: sztuczny manifest + serwer
from tests.test_video_stt_whisper import make_speech
from tests.test_video_voice_ui import _record, _voice_clips, _vw, clip6, mic  # noqa: F401
from tests.test_video_ui import _wait


@pytest.fixture
def engine(monkeypatch):
    """Silnik-atrapa w procesie programu (każdy fragment mowy = „mowa N”)."""
    monkeypatch.setattr(J.SttJobs, "in_process", True)
    stt.set_engine(W.FakeEngine())
    yield
    stt.set_engine(None)


def _settings_page(w):
    from studio_hd.ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(w.settings, w)
    return dlg, dlg.page("speech")


# ---------------------------------------------------------------- Ustawienia → Mowa i napisy

def test_speech_settings_download_remove_move(qapp, tmp_path, clip6, fake, monkeypatch):  # noqa: F811
    monkeypatch.setenv("STUDIOHD_NO_GPU", "1")
    SM.detect_gpu(refresh=True)
    w, ws = _vw(tmp_path, clip6)
    dlg, page = _settings_page(w)
    assert [page.table.topLevelItem(i).text(0) for i in range(page.table.topLevelItemCount())] == \
        ["Whisper small", "Whisper large-v3 turbo"]
    it, b = page.rows["small"]
    assert it.text(5) == "Nie pobrany" and b["get"].isVisibleTo(page) and not b["remove"].isVisibleTo(page)
    assert it.text(4) == "tak" and page.rows["large-v3-turbo"][0].text(4) == "nie"
    assert "Nie wykryto karty NVIDIA" in page.gpu_info.text() and not page.pack_buttons.isEnabled()
    assert _all_buttons_without_tip(dlg) == []
    assert page.download("small")
    assert J.downloads().active("small") and not page.download("small")   # drugi start – już trwa
    assert J.downloads().wait(20)
    qapp.processEvents()
    QTest.qWait(20)
    assert it.text(5) == "Zainstalowany" and b["remove"].isVisibleTo(page) and not b["get"].isVisibleTo(page)
    assert "Zajęte miejsce" in page.usage.text()
    # zmiana folderu – pliki przeniesione, ustawienie zapisane
    new = tmp_path / "D" / "modele"
    assert page.move_dir(str(new))
    assert SM.root() == new and SM.is_installed("small") and w.settings.value("stt/models_dir") == str(new)
    assert page.dir_label.text() == str(new)
    # usunięcie z potwierdzeniem
    page.ask = lambda _t, _x: False
    assert not page.remove("small") and SM.is_installed("small")
    page.ask = lambda _t, _x: True
    assert page.remove("small") and not SM.is_installed("small") and it.text(5) == "Nie pobrany"
    # opcje rozpoznawania: zapis i odczyt
    page.glossary.setText("Elden Ring, Astarion")
    page.language.setCurrentIndex(page.language.findData(""))
    page.words.setChecked(False)
    page.after_rec.setChecked(True)
    dlg.apply()
    s = w.settings
    assert J.stt_opt(s, "stt/glossary") == "Elden Ring, Astarion" and J.stt_opt(s, "stt/language") == ""
    assert J.stt_opt(s, "stt/words") is False and s.value("video/rec_stt") in (True, "true")
    assert J.glossary_prompt("Elden Ring,\nAstarion , ") == "Elden Ring, Astarion"
    dlg.done(0)
    SM.detect_gpu(refresh=True)


def test_estimate_and_bench(qapp, tmp_path, clip6):  # noqa: F811
    w, ws = _vw(tmp_path, clip6)
    s = ws.settings
    t, measured = J.estimate(s, "small", "cpu", 600)
    assert not measured and t == pytest.approx(J.LOAD_S["cpu"] + 0.12 * 600)
    J.record_bench(s, {"model": "small", "device": "cpu", "audio_s": 100, "seconds": 3 + 20})
    t, measured = J.estimate(s, "small", "cpu", 600)
    assert measured and t == pytest.approx(J.LOAD_S["cpu"] + 0.2 * 600)
    assert J.human_time(42) == "42 s" and J.human_time(150) == "2,5 min" and J.human_size(1.6e9) == "1,6 GB"


# ---------------------------------------------------------------- okno i całość

def _voice_track(ws, tmp_path):
    """Dwa klipy głosu (próbka z „mową” 1–2,5 s i 6–7 s) na jednej ścieżce głosu: od 0 s i od 10 s."""
    wav = make_speech(tmp_path / "Głos 001.wav")
    clips = []
    for t0 in (0, 10 * S):
        take = types.SimpleNamespace(path=str(wav), start=t0, samples=9 * 48000, rate=48000, lufs=-20.0)
        clips += ws.insert_take(take, "new", False, start=t0)
    from studio_hd.video import edit
    assert len(clips) == 2 and len({edit.find_clip(ws.seq, c.uid)[0].uid for c in clips}) == 1
    return clips


def _captions(ws):
    return sorted((c for t in ws.seq.visual_stack() for c in t.clips
                   if isinstance(c.props.get("script"), dict) and c.props["script"].get("from")),
                  key=lambda c: c.start)


def test_dialog_without_model_offers_download(qapp, tmp_path, clip6, monkeypatch):  # noqa: F811
    from studio_hd.ui.video.stt_dialog import SttDialog
    w, ws = _vw(tmp_path, clip6)
    c1, _c2 = _voice_track(ws, tmp_path)
    assert ws.voice_to_text(c1.uid, ask=False) is None              # brak modelu – komunikat, bez zadania
    dlg = SttDialog(ws, c1.uid)
    assert dlg.model.count() == 0 and not dlg.b_ok.isEnabled() and dlg.b_get.isVisibleTo(dlg)
    assert stt.NO_MODEL in dlg.info.text()
    assert dlg.output.isVisibleTo(dlg) and dlg.output_key() == "orig"   # język napisów – etap 30
    assert not dlg.scope_btn["range"].isEnabled()                   # brak zakresu I/O
    assert dlg.counts["track"][0] == 2 and dlg.counts["clip"][0] == 1
    assert _all_buttons_without_tip(dlg) == []
    called = []
    monkeypatch.setattr(ws, "open_settings", lambda page=None: called.append(page))
    dlg.b_get.click()
    assert called == ["speech"]
    dlg.deleteLater()


def test_dialog_with_model(qapp, tmp_path, clip6, fake, engine):  # noqa: F811
    from studio_hd.ui.video.stt_dialog import SttDialog
    SM.download("small")
    w, ws = _vw(tmp_path, clip6)
    ws.settings.setValue("stt/models_dir", str(tmp_path / "models"))     # folder sztucznego manifestu
    J.configure(ws.settings)
    c1, _c2 = _voice_track(ws, tmp_path)
    ws.seq.in_point, ws.seq.out_point = 9 * S, 13 * S
    dlg = SttDialog(ws, c1.uid)
    assert [dlg.model.itemData(i) for i in range(dlg.model.count())] == ["small"]
    assert dlg.b_ok.isEnabled() and "Szacowany czas" in dlg.info.text()
    assert dlg.scope_btn["range"].isEnabled() and dlg.counts["range"][0] == 1
    dlg.scope_btn["track"].setChecked(True)
    assert dlg.options() == {"scope": "track", "model": "small", "language": "pl", "output": "orig",
                             "translate_model": ""}
    dlg.deleteLater()


def test_track_captions_one_undo_step_and_regenerate(qapp, tmp_path, clip6, engine):  # noqa: F811
    w, ws = _vw(tmp_path, clip6)
    c1, c2 = _voice_track(ws, tmp_path)
    n0 = ws.doc.undo_stack.count()
    key = ws.voice_to_text(c1.uid, scope="track", ask=False)
    assert key and ws.stt.wait(30)
    caps = _captions(ws)
    assert [SC.text_of(c) for c in caps] == ["mowa 1", "mowa 2", "mowa 1", "mowa 2"]
    assert caps[0].start == pytest.approx(0.6 * S, abs=0.08 * S)            # czas osi = czas mowy w klipie
    assert caps[2].start == pytest.approx(10.6 * S, abs=0.08 * S)           # drugi klip – przesunięty o 10 s
    assert {c.props["script"]["from"] for c in caps} == {c1.uid, c2.uid}
    from studio_hd.video import edit
    assert edit.find_clip(ws.seq, caps[0].uid)[0].name == "Napisy – Głos"
    assert ws.doc.undo_stack.count() == n0 + 1                              # jeden krok „Napisy z głosu”
    # ręcznie poprawiony napis zostaje przy ponownym generowaniu
    ws.doc.edit("Popraw", lambda: SC.set_text(ws.seq, ws.project.media, caps[1], "Uwaga, pułapka!"))
    assert caps[1].props["script"].get("edited")
    ws.voice_to_text(c1.uid, scope="track", ask=False)
    assert ws.stt.wait(30)
    texts = [SC.text_of(c) for c in _captions(ws)]
    assert texts == ["mowa 1", "Uwaga, pułapka!", "mowa 1", "mowa 2"]
    ws.doc.undo_stack.undo()                                                # cofa całe ponowne generowanie
    assert [SC.text_of(c) for c in _captions(ws)] == texts


def test_panel_button_and_auto_after_recording(qapp, tmp_path, clip6, mic, engine):  # noqa: F811
    w, ws = _vw(tmp_path, clip6)
    ws.show_library("voice")
    p = ws.voice_panel
    assert p.stt_box.isEnabled() and p.stt_btn.isEnabled() and not p.stt_row.isVisibleTo(p)
    ws.settings.setValue("video/rec_stt", True)
    ws.player.seek(S)
    _record(ws, qapp, 0.8)
    ws.voice.finish()
    ws.player.pause()
    assert _wait(lambda: ws.stt.busy or _captions(ws), 3000)
    assert ws.stt.wait(30)
    (_t, c), = _voice_clips(ws)
    caps = _captions(ws)
    assert caps and caps[0].props["script"]["from"] == c.uid and SC.text_of(caps[0]) == "mowa 1"
    assert not p.stt_row.isVisibleTo(p)
    # przycisk panelu bez zaznaczenia – cała ścieżka głosu (okno; tu bez okna – ask=False przez podmianę)
    seen = []
    ws.voice_to_text = lambda uid, scope="clip", **_k: seen.append((uid, scope))
    ws.timeline.select([])
    p.stt_btn.click()
    assert seen == [(c.uid, "track")]
