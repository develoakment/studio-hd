"""Tryb Wideo, etap 8: highlighty (zakresy znaczników), wycinanie fragmentu, Shortsy z zakresów, eksport seryjny."""
from __future__ import annotations

import threading

import av
import pytest

from studio_hd.video import edit
from studio_hd.video import export as E
from studio_hd.video import keyframes as KF
from studio_hd.video import timemap as TM
from studio_hd.video.elements import single_text
from studio_hd.video.media import probe
from studio_hd.video.subseq import concat_ranges, extract_range, merge_spans, short_from_marker, short_from_markers
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks
from tests.media_samples import make_video

S = s_to_ticks(1)


@pytest.fixture(scope="module")
def clip6(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("hl") / "gra.mp4", seconds=6, fps=30, size=(320, 180))


@pytest.fixture(autouse=True)
def _x264_only(monkeypatch):
    monkeypatch.setattr(E, "_available", ["libx264"])


def _seq(clip, w=320, h=180):
    ref = MediaRef("m1", str(clip), "s", probe(clip))
    seq = Sequence.create("Odcinek", fps=30, width=w, height=h)
    seq.insert_media(ref)
    return seq, MediaPool([ref])


# ---------------------------------------------------------------- model zakresów

def test_range_markers_model():
    seq = Sequence.create(fps=30)
    p = edit.add_marker(seq, 2 * S, "Punkt")
    r = edit.add_range(seq, 9 * S, 5 * S, "Boss")              # kolejność dowolna
    assert not edit.is_range(p) and edit.is_range(r) and edit.marker_span(r) == (5 * S, 9 * S)
    assert r["name"] == "Boss" and edit.add_range(seq, S, S) is None    # pusty zakres – nic
    edit.update_marker(seq, r["uid"], end=7 * S, short="abc", done=True, note="ładny")
    assert r["end"] == 7 * S and r["short"] == "abc" and r["done"] and r["note"] == "ładny"
    edit.update_marker(seq, r["uid"], short=None, done=False)
    assert "short" not in r and "done" not in r
    edit.set_marker_edge(seq, r["uid"], "start", 8 * S)          # początek nie przejdzie za koniec
    assert r["time"] < r["end"] == 7 * S
    edit.set_marker_edge(seq, r["uid"], "start", 4 * S)
    edit.move_marker(seq, r["uid"], 10 * S)
    assert edit.marker_span(r) == (10 * S, 13 * S)
    edit.update_marker(seq, r["uid"], end=None)                  # zakres → punkt
    assert not edit.is_range(r)
    assert 13 * S not in edit.snap_targets(seq)


def test_short_span_for_point_marker(clip6):
    seq, _pool = _seq(clip6)                                     # 6 s
    m = edit.add_marker(seq, 4 * S)
    assert edit.short_span(seq, m) == (0, 6 * S)                 # 20 s przed / 10 s po – w granicach filmu
    m2 = edit.add_marker(seq, 3 * S)
    assert edit.short_span(seq, m2, before=1, after=2) == (2 * S, 5 * S)
    r = edit.add_range(seq, S, 2 * S)
    assert edit.short_span(seq, r) == (S, 2 * S)


def test_ripple_delete_moves_markers_with_material(clip6):
    seq, pool = _seq(clip6)
    edit.split(seq, 2 * S)
    edit.split(seq, 3 * S)
    a = edit.add_range(seq, 4 * S, 5 * S, "Za cięciem")
    b = edit.add_range(seq, S, int(2.5 * S), "Przez cięcie")
    p = edit.add_marker(seq, int(2.5 * S), "W środku")
    q = edit.add_marker(seq, S // 2, "Przed")
    mid = next(c for c in seq.tracks[0].clips if c.start == 2 * S)
    edit.delete(seq, [mid.uid], ripple=True)                     # usunięta sekunda 2–3
    assert edit.marker_span(a) == (3 * S, 4 * S)
    assert edit.marker_span(b) == (S, 2 * S)                     # koniec w usuniętym – na miejscu cięcia
    assert p["time"] == 2 * S and q["time"] == S // 2
    edit.delete(seq, [seq.tracks[0].clips[0].uid])               # bez ripple – znaczniki zostają
    assert edit.marker_span(a) == (3 * S, 4 * S)


def test_ripple_on_audio_only_does_not_move_markers(clip6):
    seq, _pool = _seq(clip6)
    edit.split(seq, 2 * S)
    m = edit.add_marker(seq, 4 * S)
    aud = next(c for c in seq.tracks_of("audio")[0].clips if c.start == 0)
    edit.delete(seq, [aud.uid], ripple=True, linked=False)       # główna ścieżka obrazu się nie zmieniła
    assert m["time"] == 4 * S


def test_ranges_saved_in_project_and_old_project_loads(qapp, tmp_path, clip6):
    from studio_hd.core.project import Project
    seq, pool = _seq(clip6)
    r = edit.add_range(seq, S, 3 * S, "Boss")
    edit.update_marker(seq, r["uid"], short="s9", done=True)
    d = Sequence.from_dict(seq.to_dict())
    assert d.markers[0]["end"] == 3 * S and d.markers[0]["short"] == "s9" and d.markers[0]["done"]
    old = seq.to_dict()
    old.pop("origin")
    old["markers"] = [{"uid": "m1", "time": 123, "name": "Stary", "color": "#ff0", "note": ""}]
    o = Sequence.from_dict(old)
    assert o.origin is None and not edit.is_range(o.markers[0]) and edit.marker_span(o.markers[0]) == (123, 123)
    pr = Project("hl", media=pool, sequences=[seq])
    path = tmp_path / "hl.shd"
    pr.save(str(path))
    p2 = Project.load(str(path))
    assert edit.marker_span(p2.sequences[0].markers[0]) == (S, 3 * S)


# ---------------------------------------------------------------- wycinanie fragmentu

def test_extract_range_trims_shifts_and_relinks(clip6):
    seq, pool = _seq(clip6)
    v = seq.tracks[0].clips[0]
    edit.split(seq, 4 * S)
    right = next(c for c in seq.tracks[0].clips if c.start == 4 * S)
    KF.set_kf(v, "opacity", 3 * S, 50.0)                         # klatka kluczowa w 3 s
    edit.add_marker(seq, int(3.5 * S), "Wewnątrz")
    edit.add_marker(seq, 5 * S, "Poza")
    edit.add_range(seq, S, 6 * S, "Przecina")
    seq.in_point, seq.out_point = 0, S
    a, b = 2 * S, 5 * S
    part = extract_range(seq, a, b, "Fragment")
    assert part.name == "Fragment" and part.duration == b - a and part.uid != seq.uid
    assert part.in_point is None and part.out_point is None
    vids = sorted(part.tracks[0].clips, key=lambda c: c.start)
    assert [(c.start, c.end) for c in vids] == [(0, 2 * S), (2 * S, 3 * S)]
    assert TM.src_time(vids[0], 0) == TM.src_time(v, a)          # klatka w 0 nowej = klatka w „start” źródła
    assert TM.src_time(vids[1], 2 * S) == TM.src_time(right, 4 * S)
    assert KF.value_at(vids[0], "opacity", S) == pytest.approx(50.0)   # klatka przesunięta razem z obrazem
    old_uids = {c.uid for _t, c in edit.all_clips(seq)}
    old_links = {c.link for _t, c in edit.all_clips(seq)}
    new = [c for _t, c in edit.all_clips(part)]
    assert not old_uids & {c.uid for c in new} and not old_links & {c.link for c in new}
    for c in vids:                                               # obraz i oba dźwięki nadal połączone
        group = edit.with_linked(part, [c.uid])
        assert len(group) == 3
    assert [(m["name"], edit.marker_span(m)) for m in part.markers] == [
        ("Przecina", (0, 3 * S)), ("Wewnątrz", (int(1.5 * S), int(1.5 * S)))]
    assert sum(len(t.clips) for t in seq.tracks) == 6            # źródło bez zmian


def test_extract_range_keeps_transition_inside(clip6):
    seq, pool = _seq(clip6)
    edit.split(seq, 3 * S)
    edit.add_transition(seq, seq.tracks[0].uid, 3 * S, "dissolve", S // 2)
    part = extract_range(seq, S, 5 * S)
    r = next(c for c in part.tracks[0].clips if c.start == 2 * S)
    assert r.props.get("trans_in", {}).get("kind") == "dissolve"
    part2 = extract_range(seq, 3 * S, 5 * S)                     # bez lewego klipu – przejście znika
    assert all("trans_in" not in c.props for c in part2.tracks[0].clips)


# ---------------------------------------------------------------- Short z zakresu

@pytest.mark.parametrize("template", ["titles", "facecam"])
def test_short_from_range(clip6, template):
    seq, pool = _seq(clip6)
    m = edit.add_range(seq, S, int(3.5 * S), "Boss pokonany")
    sh = short_from_marker(seq, pool, m, template, bottom_text="Subskrybuj!", blur_bg=True)
    assert (sh.width, sh.height) == (1080, 1920) and sh.duration == int(2.5 * S)
    assert sh.name == "Boss pokonany"
    assert sh.origin["seq_name"] == "Odcinek" and sh.origin["name"] == "Boss pokonany"
    assert sh.origin["marker"] == m["uid"]
    texts = [single_text(c.props["element"])["props"]["text"] for t in sh.tracks_of("overlay") for c in t.clips
             if c.stream == "element"]
    if template == "titles":
        assert texts == ["Boss pokonany", "Subskrybuj!"]
    assert not any(mm["uid"] == m["uid"] for mm in sh.markers)
    assert Sequence.from_dict(sh.to_dict()).origin == sh.origin


def test_short_from_point_marker_and_render(qapp, clip6):
    from studio_hd.video.compositor import Compositor
    seq, pool = _seq(clip6)
    m = edit.add_marker(seq, 4 * S, "Klip")
    sh = short_from_marker(seq, pool, m, "titles", span=(3 * S, 5 * S))
    assert sh.duration == 2 * S
    comp = Compositor(pool, export=True)
    try:
        img = comp.render(sh, S, size=(270, 480))
    finally:
        comp.close()
    assert img.width() == 270 and img.height() == 480


# ---------------------------------------------------------------- kilka highlightów w jednym Shorcie

def test_merge_spans_orders_and_joins_overlaps():
    assert merge_spans([(5, 7), (1, 2), (6, 9), (2, 3), (4, 4)]) == [(1, 3), (5, 9)]


def test_concat_ranges_glues_fragments(clip6):
    seq, pool = _seq(clip6)
    v = seq.tracks[0].clips[0]
    edit.add_marker(seq, int(4.5 * S), "W drugim")
    edit.add_marker(seq, int(2.5 * S), "Pomiędzy")              # poza fragmentami – nie trafia
    part = concat_ranges(seq, [(4 * S, 5 * S), (S, 2 * S)], "Razem")
    assert part.duration == 2 * S and part.name == "Razem"
    vids = sorted(part.tracks[0].clips, key=lambda c: c.start)
    assert [(c.start, c.end) for c in vids] == [(0, S), (S, 2 * S)]
    assert TM.src_time(vids[0], 0) == TM.src_time(v, S)           # najpierw wcześniejszy na osi
    assert TM.src_time(vids[1], S) == TM.src_time(v, 4 * S)
    for c in vids:                                               # obraz i dźwięk połączone w obrębie fragmentu
        assert len(edit.with_linked(part, [c.uid])) == 3
    assert len({c.link for c in vids}) == 2
    assert [(m["name"], m["time"]) for m in part.markers] == [("W drugim", int(1.5 * S))]
    assert sum(len(t.clips) for t in seq.tracks) == 3            # źródło bez zmian


@pytest.mark.parametrize("template", ["titles", "facecam"])
def test_short_from_many_highlights(clip6, template):
    seq, pool = _seq(clip6)
    a = edit.add_range(seq, 4 * S, 5 * S, "Boss")
    b = edit.add_range(seq, S, int(2.5 * S), "Klucz")
    c = edit.add_range(seq, 2 * S, 3 * S, "Nachodzi")            # nachodzi na „Klucz” – materiał raz
    sh = short_from_markers(seq, pool, [a, b, c], template, bottom_text="Sub!")
    assert (sh.width, sh.height) == (1080, 1920) and sh.duration == 3 * S
    assert sh.name == "Klucz + Nachodzi + Boss"
    assert sh.origin["markers"] == [b["uid"], c["uid"], a["uid"]] and sh.origin["marker"] == b["uid"]
    assert (sh.origin["start"], sh.origin["end"]) == (S, 5 * S)
    assert not sh.markers                                        # użyte highlighty nie są kopiowane
    named = short_from_markers(seq, pool, [a, b], template, name="Najlepsze")
    assert named.name == "Najlepsze" and named.duration == int(2.5 * S)
    if template == "titles":
        texts = [single_text(x.props["element"])["props"]["text"] for t in named.tracks_of("overlay")
                 for x in t.clips if x.stream == "element"]
        assert texts[0] == "Najlepsze"


# ---------------------------------------------------------------- eksport seryjny

def _short_jobs(clip, tmp_path, n=3, secs=1.0):
    seq, pool = _seq(clip)
    jobs = []
    for i in range(n):
        m = edit.add_range(seq, int(i * S), int(i * S + secs * S), f"H{i + 1}")
        sh = short_from_marker(seq, pool, m, "titles", size=(180, 320))
        jobs.append(E.ExportJob(sh, pool, str(tmp_path / f"Odcinek – H{i + 1}.mp4"), quality="small"))
    return jobs


def _dur(path) -> float:
    with av.open(str(path)) as c:
        return sum(1 for _f in c.decode(c.streams.video[0])) / 30


def test_export_many_files_and_lengths(clip6, tmp_path):
    jobs = _short_jobs(clip6, tmp_path)
    seen = []
    res = E.export_many(jobs, progress=lambda i, n, f, tot, eta, fps: seen.append((i, n)),
                        started=lambda i, n, p: seen.append(("start", i)))
    assert [it.status for it in res.items] == ["ok", "ok", "ok"] and not res.cancelled
    for i in range(3):
        p = tmp_path / f"Odcinek – H{i + 1}.mp4"
        assert p.exists() and _dur(p) == pytest.approx(1.0, abs=0.04)
    assert ("start", 2) in seen and (2, 3) in seen
    assert not list(tmp_path.glob("*.part*"))


def test_export_many_cancel_and_skip(clip6, tmp_path):
    jobs = _short_jobs(clip6, tmp_path, secs=2.0)
    cancel = threading.Event()

    def prog(i, n, f, tot, eta, fps):
        if i == 1 and f >= 10:
            cancel.set()
    res = E.export_many(jobs, progress=prog, cancel=cancel)
    assert [it.status for it in res.items] == ["ok", "cancelled", "skipped"] and res.cancelled
    assert (tmp_path / "Odcinek – H1.mp4").exists()
    assert not (tmp_path / "Odcinek – H2.mp4").exists() and not (tmp_path / "Odcinek – H3.mp4").exists()
    assert not list(tmp_path.glob("*.part*"))
    # „Pomiń bieżący” – następne pliki powstają
    d2 = tmp_path / "b"
    jobs = _short_jobs(clip6, d2, secs=2.0)
    skip = threading.Event()
    res = E.export_many(jobs, progress=lambda i, n, f, *a: skip.set() if i == 0 and f >= 10 else None, skip=skip)
    assert [it.status for it in res.items] == ["cancelled", "ok", "ok"] and not res.cancelled
    assert not (d2 / "Odcinek – H1.mp4").exists() and (d2 / "Odcinek – H3.mp4").exists()


def test_export_many_name_collisions_and_failure(clip6, tmp_path):
    jobs = _short_jobs(clip6, tmp_path, n=3, secs=0.5)
    (tmp_path / "Odcinek – H1.mp4").write_bytes(b"stary")
    for j in jobs:
        j.path = str(tmp_path / "Odcinek – H1.mp4")
    jobs[2].seq = Sequence.create("Pusta", 180, 320, 30)        # błąd jednego pliku nie przerywa serii
    res = E.export_many(jobs)
    assert [it.status for it in res.items] == ["ok", "ok", "failed"] and res.items[2].error
    assert (tmp_path / "Odcinek – H1.mp4").read_bytes() == b"stary"     # bez nadpisywania
    assert [it.name for it in res.items[:2]] == ["Odcinek – H1 (2).mp4", "Odcinek – H1 (3).mp4"]
    assert E.unique_path(tmp_path / "x.mp4", {str(tmp_path / "x.mp4")}).endswith("x (2).mp4")


def test_batch_progress_weighs_frames_not_files(clip6, tmp_path):
    film, pool = _seq(clip6)                                      # 6 s = 180 klatek
    short = short_from_marker(film, pool, edit.add_range(film, 0, S, "H"), "titles", size=(180, 320))   # 30 klatek
    jobs = [E.ExportJob(film, pool, str(tmp_path / "f.mp4")), E.ExportJob(short, pool, str(tmp_path / "s.mp4"))]
    assert [E.job_weight(j) / (320 * 180) for j in jobs] == [180, 30]
    p = E.BatchProgress(jobs)
    assert p.fraction(0, 0.5) == pytest.approx(90 / 210)
    assert p.fraction(0, 1.0) == p.fraction(1) == pytest.approx(180 / 210)      # nie 50 %
    assert p.fraction(1, 1.0) == 1.0
    # czas całości: reszta filmu + Short w tempie zmierzonym na filmie (90 kl/s)
    assert p.eta(0, 90, 180, 1.0, 90.0) == pytest.approx(1.0 + 30 / 90)
    assert p.eta(1, 15, 30, 0.5, 30.0) == pytest.approx(0.5)                     # ostatni plik – nic po nim
    assert E.BatchProgress(jobs).eta(0, 1, 180, 0.0, 0.0) == 0.0                 # jeszcze bez pomiaru
    # rozdzielczość pliku i zakres też się liczą; pusta seria nie dzieli przez zero
    half = E.ExportJob(film, pool, "x.mp4", height=90, end=3 * S)
    assert E.job_weight(half) == 90 * 160 * 90
    assert E.BatchProgress([]).fraction(0) == 0.0
    empty = E.ExportJob(Sequence.create("Pusta", 180, 320, 30), pool, "y.mp4")
    assert E.job_weight(empty) == 0 and E.BatchProgress([empty]).fraction(0, 1.0) == 0.0


def test_export_eta_ignores_audio_preparation(clip6, tmp_path, monkeypatch):
    """Pomiar głośności przed obrazem nie zaniża szybkości, więc „zostało ok.” nie startuje od godzin."""
    import time
    seq, pool = _seq(clip6)
    monkeypatch.setattr(E, "measure_mix", lambda *a, **k: time.sleep(2.0) or -20.0)
    calls = []
    E.export_sequence(E.ExportJob(seq, pool, str(tmp_path / "f.mp4"), quality="small", normalize=True),
                      progress=lambda *a: calls.append(a))
    frame, total, eta, fps = calls[0]
    assert total == 180 and fps > 0 and frame / fps < 1.5         # z przygotowaniem byłoby ponad 2 s
    assert eta == pytest.approx((total - frame) / fps)
    assert calls[-1][:3] == (180, 180, 0.0)


# ---------------------------------------------------------------- interfejs

def test_highlight_keys_panel_and_shorts(qapp, tmp_path, clip6):
    import time
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from tests.test_ui import _all_buttons_without_tip
    from tests.test_video_ui import _video_window, _wait
    w, ws, aid = _video_window(tmp_path, clip6)
    ws.insert_asset(aid, at=0)
    # H … H w trakcie odtwarzania – bez pauzy
    ws.seek(S)
    ws.player.play()
    assert _wait(lambda: ws._t() > S + S // 5, 4000)
    ws.actions_by_id["highlight"].trigger()
    assert ws.timeline.hl_pending is not None and ws.player.playing
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 0.5:
        QApplication.processEvents()
        time.sleep(0.01)
    ws.actions_by_id["highlight"].trigger()
    assert ws.player.playing and ws.timeline.hl_pending is None
    ws.player.pause()
    rngs = [m for m in ws.seq.markers if edit.is_range(m)]
    assert len(rngs) == 1 and rngs[0]["end"] - rngs[0]["time"] >= S // 5
    # Ctrl+H: zakres I/O → highlight
    ws.seek(3 * S)
    ws.set_range_point(0)
    ws.seek(5 * S)
    ws.set_range_point(1)
    m2 = ws.save_io_highlight()
    assert edit.marker_span(m2) == (3 * S, 5 * S)
    ws.clear_range_point(1)                                       # Alt+O: tylko koniec
    assert (ws.seq.in_point, ws.seq.out_point) == (3 * S, None)
    ws.set_range_point(1)
    ws.clear_range_point(0)                                       # Alt+I: tylko początek
    assert (ws.seq.in_point, ws.seq.out_point) == (None, 5 * S)
    assert ws.timeline.in_point is None and ws.timeline.out_point == 5 * S
    ws.seek(int(0.5 * S))
    ws.add_marker()
    panel = ws.markers
    assert panel.tree.topLevelItemCount() == 3
    panel.only_ranges.setChecked(True)
    assert panel.tree.topLevelItemCount() == 2
    it = panel.tree.topLevelItem(1)
    assert it.text(1) == m2["name"] and it.text(3) == "2,0 s"
    it.setText(4, "boss")                                         # notatka z listy
    assert m2["note"] == "boss"
    ws.clear_range()
    panel._double(panel.tree.topLevelItem(1))                     # dwuklik: skok + I/O
    assert (ws.seq.in_point, ws.seq.out_point) == (3 * S, 5 * S) and ws._t() == 3 * S
    assert not _all_buttons_without_tip(ws)
    # Shortsy z obu highlightów (bez okna) – highlight pamięta swojego Shorta
    n0 = len(w.project.sequences)
    shorts = ws.create_shorts([m["uid"] for m in ws.seq.markers if edit.is_range(m)], "titles",
                              bottom_text="Sub!", blur_bg=False)
    assert len(shorts) == 2 and len(w.project.sequences) == n0 + 2
    src = w.project.sequences[0]
    assert all(m.get("short") for m in src.markers if edit.is_range(m))
    assert shorts[1].duration == 2 * S and (shorts[1].width, shorts[1].height) == (1080, 1920)
    # etap 25: każdy Short w swojej zakładce, aktywny pierwszy
    assert ws.seq is shorts[0] and ws.open_tabs() == [src.uid] + [q.uid for q in shorts]
    ws.set_current(src.uid)
    assert "✓" not in panel.tree.topLevelItem(1).text(5) and shorts[1].name in panel.tree.topLevelItem(1).text(5)
    ws.doc.undo_stack.undo()                                       # cofnięcie zdejmuje powiązanie
    assert not any(m.get("short") for m in src.markers)
    ws.doc.undo_stack.redo()
    # oba highlighty w jednym Shorcie – kolejność na osi, oba pamiętają nowego Shorta
    n1 = len(w.project.sequences)
    joined = ws.create_joined_short([m["uid"] for m in src.markers if edit.is_range(m)][::-1], "titles",
                                    blur_bg=False)
    assert len(joined) == 1 and len(w.project.sequences) == n1 + 1 and ws.seq is joined[0]
    assert joined[0].duration == sum(edit.marker_span(m)[1] - edit.marker_span(m)[0]
                                     for m in src.markers if edit.is_range(m))
    assert all(m.get("short") == joined[0].uid for m in src.markers if edit.is_range(m))
    stack = ws.docs[src.uid].undo_stack                            # powiązania zapisane w cofaniu źródła
    stack.undo()
    assert all(m.get("short") != joined[0].uid for m in src.markers if edit.is_range(m))
    stack.redo()
    ws.set_current(0)
    # okno eksportu seryjnego: obie sekwencje pionowe, nazwy plików wg wzorca
    from studio_hd.ui.video.batch_export_dialog import C_FILE
    dlg = ws.batch_export(run=False, scope="shorts")              # etap 27: „Eksportuj Shortsy…” = filtr
    items = dlg.items()
    assert len(items) == 3 and not _all_buttons_without_tip(dlg)
    assert items[1].text(C_FILE) == f"{ws.project.name} - {shorts[1].name}.mp4"   # {projekt} - {nazwa}
    dlg.folder.setText(str(tmp_path / "shorts"))
    dlg.opts.res.setCurrentIndex(dlg.opts.res.count() - 1)          # 720 px krótszy bok – szybciej
    items[0].setCheckState(0, Qt.CheckState.Unchecked)
    items[2].setCheckState(0, Qt.CheckState.Unchecked)
    assert len(dlg.jobs()) == 1
    dlg.start()
    assert dlg.wait(120) and dlg.result is not None
    assert [i.status for i in dlg.result.items] == ["ok"] and not dlg.report.isHidden()
    out = tmp_path / "shorts" / f"{ws.project.name} - {shorts[1].name}.mp4"
    assert out.exists() and _dur(out) == pytest.approx(2.0, abs=0.04)
    dlg.deleteLater()
    ws.close()


def test_short_saves_to_same_project(qapp, tmp_path, clip6, monkeypatch):
    """Etap 25: Shortsy zostają w projekcie filmu – Ctrl+S po Shorcie zapisuje ten sam plik, bez okna wyboru."""
    from PySide6.QtWidgets import QFileDialog
    from studio_hd.core.project import Project, pending_autosaves
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip6)
    ws.insert_asset(aid, at=0)
    orig = tmp_path / "odcinek.shd"
    assert w.project.save(str(orig))
    m = ws.add_highlight(S, 3 * S, "Boss")
    asked = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (asked.append(a), ("", ""))[1]))
    shorts = ws.create_shorts([m["uid"]], "titles", blur_bg=False)
    assert len(shorts) == 1 and ws.seq is shorts[0] and shorts[0].uid in ws.open_tabs()
    assert w.save() and not asked and w.project.path == str(orig) and not w.project.is_dirty()
    p = Project.load(str(orig))
    assert [q.uid for q in p.sequences] == [q.uid for q in w.project.sequences]
    assert p.open_sequences == ws.open_tabs() and p.active_sequence == shorts[0].uid
    # stare pole meta autozapisu nie ma znaczenia; nowego nie zapisujemy
    ws.add_highlight(4 * S, 5 * S)
    w.project.autosave()
    meta = next(a for a in pending_autosaves() if a["file"] == str(w.project.autosave_path()))
    assert "save_as_new" not in meta
    w.project.clear_autosave()
    ws.close()


def test_vertical_dialog_range_mode(qapp):
    from PySide6.QtWidgets import QDialogButtonBox
    from studio_hd.ui.video.layout_dialog import VerticalDialog
    from tests.test_ui import _all_buttons_without_tip
    one = [{"uid": "a", "name": "Boss", "start": 10.0, "end": 85.0}]
    dlg = VerticalDialog("Odcinek", ["YouTube klasyk"], ranges=one, duration_s=120)
    assert dlg.template.currentData() == "titles" and dlg.name.text() == "Boss"
    assert not dlg.top_from_name.isChecked() and dlg.top.isEnabled() and dlg.top.text() == "TYTUŁ"
    dlg.top.setText("Mój napis")
    dlg.top_from_name.setChecked(True)
    assert dlg.top.text() == "Boss" and not dlg.top.isEnabled()
    dlg.top_from_name.setChecked(False)
    assert dlg.top.text() == "Mój napis" and dlg.top.isEnabled()
    assert dlg.span() == (10.0, 85.0) and "60" in dlg.range_len.text()          # ostrzeżenie > 60 s
    dlg.range_end.setValue(40)
    assert "60" not in dlg.range_len.text()
    assert dlg.b_all is None and not dlg.joined
    dlg.deleteLater()
    # kilka highlightów: „Utwórz” = jeden sklejony Short (nazwa „H1 + H2” w kolejności na osi, łączna długość)
    rs = one + [{"uid": "b", "name": "Klucz", "start": 1, "end": 2}]
    dlg = VerticalDialog("Odcinek", ["YouTube klasyk"], ranges=rs, duration_s=120)
    assert dlg.joined and dlg.name.text() == "Klucz + Boss" and dlg.top.text() == "TYTUŁ"
    dlg.top_from_name.setChecked(True)
    assert dlg.top.text() == "Klucz + Boss"
    assert "76,0" in dlg.range_len.text() and "60" in dlg.range_len.text()
    assert not _all_buttons_without_tip(dlg)
    dlg.name.setText("Najlepsze")
    assert dlg.joined_name() == "Najlepsze"
    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
    assert dlg.joined and not dlg.all_selected and dlg.result() == dlg.DialogCode.Accepted
    dlg.deleteLater()
    # „Osobny Short z każdego” – po staremu, Short z każdego highlightu
    dlg = VerticalDialog("Odcinek", ["YouTube klasyk"], ranges=rs, duration_s=120)
    dlg.name.setText("")
    assert dlg.joined_name() == "Klucz + Boss"
    dlg.b_all.click()
    assert dlg.all_selected and not dlg.joined and dlg.result() == dlg.DialogCode.Accepted
    dlg.deleteLater()


def test_batch_file_names(qapp):
    from studio_hd.ui.video.batch_export_dialog import batch_file_name
    s = Sequence.create("Boss", 1080, 1920, 60)
    assert batch_file_name(s) == "Boss.mp4"                                     # bez projektu – nazwa sekwencji
    assert batch_file_name(s, project="Odcinek 12") == "Odcinek 12 - Boss.mp4"  # domyślnie {projekt} - {nazwa}
    s.origin = {"seq_name": "Odcinek 12", "name": "Boss: pokonany?"}
    assert batch_file_name(s, "{sekwencja} – {highlight}") == "Odcinek 12 – Boss_ pokonany_.mp4"   # stara nazwa
    assert batch_file_name(s, "{źródło} – {highlight}") == "Odcinek 12 – Boss_ pokonany_.mp4"
    assert batch_file_name(s, "{highlight}") == "Boss_ pokonany_.mp4"
    assert batch_file_name(s, "{projekt} – {highlight}", "") == "Boss_ pokonany_.mp4"
    assert batch_file_name(s, "{project} - {name}", "Gra") == "Gra - Boss.mp4"   # angielskie nazwy zmiennych
    s.origin = None
    assert batch_file_name(s, "{źródło} – {highlight}") == "Boss.mp4"           # film bez highlightu – jego nazwa


def test_name_pattern_setting(qapp, tmp_path):
    from PySide6.QtCore import QSettings
    from studio_hd.ui.video.export_dialog import NAME_KEY, NAME_PATTERN, name_pattern
    st = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    assert name_pattern(st) == NAME_PATTERN == "{projekt} - {nazwa}"
    st.setValue("video/batch_pattern", "{sekwencja} – {highlight}")            # dawna wartość domyślna – pomijana
    assert name_pattern(st) == NAME_PATTERN
    st.setValue("video/batch_pattern", "{highlight}")                          # własny wzorzec – przechodzi
    assert name_pattern(st) == "{highlight}"
    st.setValue(NAME_KEY, "{nazwa}")
    assert name_pattern(st) == "{nazwa}"


def test_ruler_range_edges_drag(qapp, tmp_path, clip6):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from studio_hd.ui.video.timeline_view import RULER_H
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip6)
    ws.insert_asset(aid, at=0)
    m = ws.add_highlight(S, 3 * S)
    tl = ws.timeline
    tl.snapping = False
    tl.zoom_fit()
    tl.grab()                                                     # rysowanie – obszary trafień znaczników
    y = RULER_H - 8
    x1 = int(round(tl.t_to_x(3 * S)))
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x1, y))
    QTest.mouseMove(tl, QPoint(int(round(tl.t_to_x(4 * S))), y))
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(int(round(tl.t_to_x(4 * S))), y))
    a, b = edit.marker_span(edit.find_marker(ws.seq, m["uid"]))
    assert a == S and abs(b - 4 * S) < S // 10
    tl.grab()
    xm = int(round(tl.t_to_x(int(2.5 * S))))                      # środek paska – przesunięcie całego zakresu
    QTest.mousePress(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(xm, y))
    QTest.mouseMove(tl, QPoint(int(round(tl.t_to_x(int(3.5 * S)))), y))
    QTest.mouseRelease(tl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                       QPoint(int(round(tl.t_to_x(int(3.5 * S)))), y))
    a2, b2 = edit.marker_span(edit.find_marker(ws.seq, m["uid"]))
    assert abs(a2 - 2 * S) < S // 10 and b2 - a2 == b - a
    ws.doc.undo_stack.undo()
    assert edit.marker_span(edit.find_marker(ws.seq, m["uid"])) == (a, b)
    ws.close()


def test_ruler_marker_selection(qapp, tmp_path, clip6):
    """Klik / Ctrl+klik / Shift+klik na paskach nad osią zaznacza highlighty – wspólnie z listą Znaczniki."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from studio_hd.ui.video.timeline_view import RULER_H
    from tests.test_video_ui import _video_window
    w, ws, aid = _video_window(tmp_path, clip6)
    ws.insert_asset(aid, at=0)
    a = ws.add_highlight(int(0.5 * S), int(1.5 * S), "A")
    b = ws.add_highlight(int(2.5 * S), int(3.5 * S), "B")
    c = ws.add_highlight(int(4.5 * S), int(5.5 * S), "C")
    tl, panel = ws.timeline, ws.markers
    tl.zoom_fit()
    tl.grab()

    def click(m, mods=Qt.KeyboardModifier.NoModifier):
        x = int(round(tl.t_to_x((m["time"] + m["end"]) // 2)))
        QTest.mouseClick(tl, Qt.MouseButton.LeftButton, mods, QPoint(x, RULER_H - 8))
        tl.grab()

    ws.seek(5 * S)
    click(b)                                                      # zwykły klik – tylko on, głowica na początek
    assert tl.selected_markers() == [b["uid"]] and ws._t() == b["time"]
    click(a, Qt.KeyboardModifier.ControlModifier)                 # Ctrl – dodaj, bez skoku głowicy
    assert tl.selected_markers() == [a["uid"], b["uid"]] and ws._t() == b["time"]
    assert sorted(panel.selected_uids()) == sorted([a["uid"], b["uid"]])
    assert ws._highlight_targets(None) == [a["uid"], b["uid"]]
    menu = ws.build_context_menu(None, None, ("marker", a["uid"]))
    assert any("2" in act.text() and "Short" in act.text() for act in menu.actions())
    click(a, Qt.KeyboardModifier.ControlModifier)                 # Ctrl drugi raz – zdejmuje
    assert tl.selected_markers() == [b["uid"]]
    click(a)
    click(c, Qt.KeyboardModifier.ShiftModifier)                   # Shift – zakres od ostatnio klikniętego
    assert tl.selected_markers() == [a["uid"], b["uid"], c["uid"]]
    tl.setFocus()
    QTest.keyClick(tl, Qt.Key.Key_Escape)                         # Esc – czyści
    assert tl.selected_markers() == [] and panel.selected_uids() == []
    panel.select([c["uid"]])                                      # z listy → linijka (sygnał tylko od użytkownika)
    panel.tree.topLevelItem(0).setSelected(True)
    assert set(tl.selected_markers()) == {a["uid"], c["uid"]}
    ws.doc.edit("x", lambda: edit.remove_marker(ws.seq, c["uid"]))   # usunięty znika z zaznaczenia
    assert tl.selected_markers() == [a["uid"]]
    ws.close()
