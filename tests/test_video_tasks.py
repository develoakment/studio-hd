"""Nowości, etap 33: bloczek „Zadania w tle” – rejestr zadań (pokazywanie, koniec, czas do końca, anulowanie),
etapy procesu rozpoznawania mowy (klip / przebieg / fragment), karta w Trybie Wideo przy napisach z głosu i przy
wczytywaniu miniatur i fal dźwięku."""
from __future__ import annotations

import time

import pytest

from studio_hd.ui.video import stt_jobs as J
from studio_hd.ui.video import task_tray as TT
from studio_hd.video import stt
from studio_hd.video import stt_worker as SW
from studio_hd.video import stt_whisper as W
from tests.test_video_stt_ui import _captions, _voice_track
from tests.test_video_stt_whisper import _job, speech  # noqa: F401 – fixture
from tests.test_video_ui import _wait
from tests.test_video_voice_ui import _vw, clip6  # noqa: F401 – fixture


# ---------------------------------------------------------------- rejestr zadań

def test_task_center_show_finish_eta_cancel(qapp):
    c = TT.TaskCenter()
    c.start("quick", "Szybkie")
    c.finish("quick")                                    # z pamięci podręcznej – nie zdążyło się pokazać
    assert c.get("quick") is None and c.visible() == []
    t = c.start("bg", "W tle", fraction=0.0)
    assert c.visible() == []                             # dopiero po SHOW_DELAY_S
    t.t0 -= TT.SHOW_DELAY_S + 0.1
    assert c.visible() == [t]
    c.update("bg", stage="Etap", fraction=1.7, detail="x")
    assert t.stage == "Etap" and t.fraction == 1.0 and t.detail == "x"
    now = time.monotonic()
    t.fraction, t.t0 = 0.25, now - 10                    # 25 % w 10 s → ok. 30 s do końca
    assert t.eta(now) == pytest.approx(30.0)
    t.fraction = 0.01
    assert t.eta(now) is None                            # za wcześnie na szacunek z postępu
    t.estimate_s = 25.0
    assert t.eta(now) == pytest.approx(15.0)             # wtedy szacunek z pomiaru
    c.finish("bg", "Gotowe – 3")
    assert t.done and t.fraction == 1.0 and t.stage == "Gotowe – 3" and t.eta() is None
    c.finish("bg", "ogólne", override=False)             # źródło ogólne po szczegółowym – komunikat zostaje
    assert t.stage == "Gotowe – 3"
    assert c.update("bg", stage="po końcu") is None and t.stage == "Gotowe – 3"
    seen = []
    c.start("user", "Moje", show_now=True, cancel=lambda: seen.append(1))
    assert [x.key for x in c.visible()] == ["bg", "user"]
    c.cancel("user")
    assert seen == [1] and c.get("user").cancelling and c.get("user").stage == "Anulowanie…"
    c.finish("user", "Błąd", ok=False)
    c.prune(time.monotonic() + TT.KEEP_DONE_S + 0.1)     # „Gotowe” znika, błąd zostaje dłużej
    assert c.get("bg") is None and c.get("user") is not None
    c.prune(time.monotonic() + TT.KEEP_ERROR_S + 0.1)
    assert c.tasks == {}
    assert (TT.clock(42), TT.clock(725), TT.clock(3750)) == ("0:42", "12:05", "1:02:30")


# ---------------------------------------------------------------- etapy procesu rozpoznawania

def test_worker_reports_clip_pass_and_segment(speech):  # noqa: F811
    ev = []
    job = _job(speech, speech.parent)
    job["items"].append(dict(job["items"][0], id="k2"))
    job["passes"] = [{"task": "transcribe"}, {"task": "translate"}]
    assert SW.run(job, ev.append) == 0
    assert ev[0] == {"progress": 0.0}                    # protokół bez zmian dla starszego odczytu
    stages = [(e["stage"], e["clip"], e["pass"], e["task"]) for e in ev if "stage" in e]
    assert stages == [("audio", 1, 1, "transcribe"), ("recognize", 1, 1, "transcribe"),
                      ("audio", 2, 1, "transcribe"), ("recognize", 2, 1, "transcribe"),
                      ("recognize", 1, 2, "translate"), ("recognize", 2, 2, "translate")]   # dźwięk raz (pamięć)
    assert all(e["clips"] == 2 and e["passes"] == 2 for e in ev if "stage" in e)
    blocks = [e for e in ev if "blocks" in e]
    assert {"block": 1, "blocks": 1, "text": "mowa 1"} in blocks and {"block": 1, "blocks": 1,
                                                                       "text": "speech 1"} in blocks
    assert not any("item" in e for e in ev if "stage" in e or "blocks" in e)   # nie mylą się z wynikami


# ---------------------------------------------------------------- karta w Trybie Wideo

@pytest.fixture
def slow_engine(monkeypatch):
    """Atrapa w procesie programu: 0,4 s na fragment mowy – widać etapy na karcie."""
    monkeypatch.setattr(J.SttJobs, "in_process", True)
    stt.set_engine(W.FakeEngine(0.4))
    yield
    stt.set_engine(None)


def _tray(ws, qapp):
    qapp.processEvents()
    ws.task_tray.refresh()
    return ws.task_tray


def test_tray_follows_caption_generation(qapp, tmp_path, clip6, slow_engine):  # noqa: F811
    w, ws = _vw(tmp_path, clip6)
    c1, _c2 = _voice_track(ws, tmp_path)
    tray = ws.task_tray
    assert tray.isHidden()
    key = ws.voice_to_text(c1.uid, scope="track", ask=False)
    tray = _tray(ws, qapp)
    assert not tray.isHidden()                           # zlecone przez użytkownika – od razu
    (title, stage, _d), = [x for x in tray.texts() if x[0].startswith("Napisy z głosu")]
    assert title == f"Napisy z głosu – {ws.seq.name}"
    assert _wait(lambda: "fragment" in ws.tasks.get("stt:" + key).stage, 15000)
    t = ws.tasks.get("stt:" + key)
    assert t.stage.startswith("Rozpoznawanie mowy") and "klip 1 z 2" in t.stage and "fragment 1 z 2" in t.stage
    assert _wait(lambda: t.detail.startswith("Zdanie 1: „mowa 1”") or "klip 2 z 2" in t.stage, 15000)
    assert _wait(lambda: "klip 2 z 2" in t.stage, 15000)
    assert _wait(lambda: t.detail == "Zdanie 3: „mowa 1”" or t.done, 15000)   # zdania liczone przez całe zadanie
    row = tray.rows["stt:" + key]
    tray.refresh()
    assert row.cancel_btn.isVisibleTo(row) and row.bar.maximum() == 1000
    assert ws.stt.wait(30)
    tray = _tray(ws, qapp)
    assert t.done and t.ok and t.stage == "Gotowe – napisy: 4" and len(_captions(ws)) == 4
    assert not row.cancel_btn.isVisibleTo(row) and "zostało" not in row.pct.text()
    ws.tasks.prune(time.monotonic() + TT.KEEP_DONE_S + 0.1)
    tray.refresh()
    assert tray.isHidden()
    from tests.test_ui import _all_buttons_without_tip
    assert _all_buttons_without_tip(tray) == []
    tray.set_collapsed(True)
    assert ws.settings.value("video/tasks_collapsed") in (True, "true")
    tray.set_collapsed(False)


def test_tray_cancel_button_stops_recognition(qapp, tmp_path, clip6, slow_engine):  # noqa: F811
    w, ws = _vw(tmp_path, clip6)
    c1, _c2 = _voice_track(ws, tmp_path)
    key = ws.voice_to_text(c1.uid, scope="track", ask=False)
    tray = _tray(ws, qapp)
    assert _wait(lambda: "fragment" in ws.tasks.get("stt:" + key).stage, 15000)
    tray.refresh()
    tray.rows["stt:" + key].cancel_btn.click()
    t = ws.tasks.get("stt:" + key)
    assert t.cancelling and t.stage == "Anulowanie…"
    assert ws.stt.wait(30)
    qapp.processEvents()
    assert t.done and t.stage == "Anulowano" and _captions(ws) == []
    # zmiana projektu: zadanie w toku i to z kolejki kończą się „Anulowano” (nie wiszą „W kolejce”)
    k1 = ws.voice_to_text(c1.uid, scope="track", ask=False)
    k2 = ws.voice_to_text(c1.uid, scope="clip", ask=False)
    assert ws.tasks.get("stt:" + k2).stage == "W kolejce"
    ws.stt.stop()
    assert ws.stt.wait(30)
    qapp.processEvents()
    assert [ws.tasks.get("stt:" + k).stage for k in (k1, k2)] == ["Anulowano", "Anulowano"]


def test_tray_shows_media_loading(qapp, tmp_path, clip6, monkeypatch):  # noqa: F811
    from studio_hd.video.media import probe
    from studio_hd.video.timeline import MediaRef
    from tests.media_samples import make_video
    monkeypatch.setattr(TT, "SHOW_DELAY_S", 0.0)          # krótka próbka – bez czekania na pokazanie
    w, ws = _vw(tmp_path, clip6)
    ws.timeline.grab()                                   # miniatury i fale klipu na osi – zlecone i policzone
    assert _wait(lambda: ws.visuals.wait(50) and not ws.visuals._pending and (
        ws.tasks.get("media") is None or ws.tasks.get("media").done), 10000)
    ws.tasks.clear()
    p = make_video(tmp_path / "nowe nagranie.mp4", seconds=3, fps=30, size=(320, 180))
    ref = MediaRef("nowy", str(p), "sig-tasks", probe(p))
    labels = []
    ws.visuals.job_added.connect(lambda _k, label: labels.append(label))
    assert ws.visuals.thumbs(ref) is None and ws.visuals.wave(ref, 0) is None
    t = ws.tasks.get("media")
    assert t is not None and t.title == "Wczytywanie mediów" and not t.done
    assert labels == ["Miniatury – nowe nagranie.mp4", "Fala dźwięku – nowe nagranie.mp4"]
    assert t.detail == "Ukończono 0 z 2"
    ws.visuals.wait()
    assert _wait(lambda: t.done, 5000)
    assert t.stage == "Wczytano" and t.fraction == 1.0
    tray = _tray(ws, qapp)
    assert ("Wczytywanie mediów", "Wczytano", "") in tray.texts()
    assert TT.media_label("wave", "a.mp4", 1) == "Fala dźwięku – a.mp4  ·  ścieżka 2"
