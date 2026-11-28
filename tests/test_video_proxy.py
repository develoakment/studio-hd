"""Tryb Wideo, etap 10: pliki podglądowe (proxy), koder zapasowy, ocena sprzętu."""
from __future__ import annotations

import os
import time
from fractions import Fraction

import av
import numpy as np
import pytest
from PySide6.QtCore import QSettings

from studio_hd.video import export as E
from studio_hd.video import hwcheck as HW
from studio_hd.video import proxy as P
from studio_hd.video.media import MediaInfo, probe
from studio_hd.video.timeline import MediaPool, Sequence, s_to_ticks
from tests.media_samples import make_video
from tests.test_ui import _all_buttons_without_tip, _window

S = s_to_ticks(1)


def make_bar_video(path, seconds=2.0, fps=30, size=(1280, 720)):
    """Pionowy biały pasek przesuwany o stałą liczbę pikseli na klatkę – położenie paska = numer klatki."""
    w, h = size
    with av.open(str(path), "w") as out:
        vs = out.add_stream("mpeg4", rate=fps)
        vs.width, vs.height, vs.pix_fmt = w, h, "yuv420p"
        vs.codec_context.colorspace = 1
        vs.options = {"qscale": "2", "g": str(3 * fps)}
        for i in range(int(seconds * fps)):
            arr = np.full((h, w, 3), 40, np.uint8)
            x = 16 + i * 16
            arr[:, x:x + 32] = 235
            fr = av.VideoFrame.from_ndarray(arr, format="rgb24").reformat(format="yuv420p", dst_colorspace="ITU709")
            fr.pts = i
            for pkt in vs.encode(fr):
                out.mux(pkt)
        for pkt in vs.encode(None):
            out.mux(pkt)
    return path


def _bar_x(arr: np.ndarray) -> float:
    """Środek jasnego paska (w ułamku szerokości)."""
    col = arr[arr.shape[0] // 2, :, :3].astype(int).sum(axis=1)
    xs = np.nonzero(col > 3 * 140)[0]
    return float(xs.mean()) / arr.shape[1] if len(xs) else -1.0


def _times(path):
    with av.open(str(path)) as c:
        vs = c.streams.video[0]
        st = float(vs.start_time * vs.time_base) if vs.start_time is not None else 0.0
        return [round(f.time - st, 4) for f in c.decode(vs)], (vs.codec_context.width, vs.codec_context.height)


@pytest.fixture
def bar(tmp_path):
    return make_bar_video(tmp_path / "pasek.mp4")


# ---------------------------------------------------------------- proxy
def test_proxy_frames_times_and_picture_match(bar):
    from studio_hd.video.decoder import VideoReader
    pool = MediaPool()
    ref = pool.add(bar)
    assert P.proxy_size(ref.info) == (960, 540) and P.find(ref) is None
    progress = []
    out = P.build(ref, progress.append)
    assert out.is_file() and out.parent == P.proxy_dir() and progress[-1] == 1.0
    assert not list(P.proxy_dir().glob("*.part*"))
    t_src, _ = _times(bar)
    t_px, size = _times(out)
    assert size == (960, 540) and len(t_px) == len(t_src) == 60 and t_px == t_src
    assert P.keyframe_interval(out) <= 1.05                      # GOP 1 s – szybkie przewijanie
    with av.open(str(out)) as c:
        assert not c.streams.audio                               # proxy bez dźwięku (mikser czyta oryginał)
    P.attach(ref, out)
    assert ref.proxy == str(out) and ref.proxy_info.width == 960 and ref.proxy_info.duration == ref.info.duration
    ro, rp = VideoReader(ref.path, ref.info), VideoReader(ref.proxy, ref.proxy_info)
    try:
        for k in (0, 7, 31, 59):                                 # ta sama klatka w tych samych czasach (po skali)
            t = k / 30
            a, b = ro.frame(t, 480, 270), rp.frame(t, 480, 270)
            assert abs(_bar_x(a) - _bar_x(b)) < 0.01, k
            assert float(np.abs(a[..., :3].astype(int) - b[..., :3].astype(int)).mean()) < 6
    finally:
        ro.close()
        rp.close()
    # proxy nie trafia do projektu, a po ponownym otwarciu jest odszukiwane w cache
    d = ref.to_dict()
    assert "proxy" not in d and "proxy_info" not in d
    pool2 = MediaPool()
    ref2 = pool2.add(bar)
    assert P.attach_existing(pool2) == [ref2] and ref2.proxy == str(out)


def test_preview_reads_proxy_export_reads_original(bar):
    from studio_hd.video.compositor import Compositor
    pool = MediaPool()
    ref = pool.add(bar)
    seq = Sequence.create(fps=30, width=1280, height=720)
    seq.insert_media(ref)
    P.attach(ref, P.build(ref))
    paths = {}
    for name, comp in (("preview", Compositor(pool)), ("export", Compositor(pool, export=True))):
        try:
            img = comp.render(seq, 10 * s_to_ticks(1) // 30, 0.5)
            assert not img.isNull()
            paths[name] = {r.path for r in comp.readers._items.values()}
        finally:
            comp.close()
    assert paths["preview"] == {ref.proxy} and paths["export"] == {ref.path}
    # eksport do pliku: oryginał (szybka ścieżka – klatka prosto z pliku 1280×720)
    res = E.export_sequence(E.ExportJob(seq, pool, str(bar.with_name("out.mp4")), encoder="libx264", audio=False))
    assert res.stats["direct"] == res.frames == 60
    # brak pliku proxy (np. usunięty) – podgląd wraca do oryginału
    ref.proxy = str(bar.with_name("nie_ma.mp4"))
    comp = Compositor(pool)
    try:
        comp.render(seq, 0, 0.5)
        assert {r.path for r in comp.readers._items.values()} == {ref.path}
    finally:
        comp.close()


def test_proxy_decision_rules(bar):
    base = dict(path="x", size=1, duration=60.0, has_video=True, fps_num=60, fps_den=1)
    hd = MediaInfo(width=1920, height=1080, video_codec="h264", pix_fmt="yuv420p", **base)
    uhd = MediaInfo(width=3840, height=2160, video_codec="h264", pix_fmt="yuv420p", **base)
    hevc10 = MediaInfo(width=1920, height=1080, video_codec="hevc", pix_fmt="yuv420p10le", **base)
    small = MediaInfo(width=640, height=360, video_codec="h264", pix_fmt="yuv420p", **base)
    assert P.heavy_reason(hd, gop=4.0) == ""
    assert P.heavy_reason(uhd) == "4K"
    assert P.heavy_reason(hevc10) == "HEVC/AV1 10-bit"
    assert P.heavy_reason(hd, gop=8.0) == "rzadkie klatki kluczowe"
    assert P.heavy_reason(hd, gop=2.0, slow_pc=True) == "słaby komputer"
    assert P.heavy_reason(small, slow_pc=True) == ""
    pool = MediaPool()
    ref = pool.add(bar)
    for info, mode, slow, want in ((uhd, "auto", False, "4K"), (uhd, "never", False, ""), (hd, "auto", False, ""),
                                   (hd, "always", False, "zawsze"), (hd, "auto", True, "słaby komputer"),
                                   (small, "always", False, "")):
        ref.info = info
        assert P.wanted(ref, mode, slow, gop=1.0) == want, (info.width, mode, slow)
    assert P.proxy_size(MediaInfo(width=1080, height=1920, **base)) == (540, 960)      # pion
    assert P.proxy_size(uhd) == (960, 540)


def test_keyframe_interval(tmp_path):
    clip = make_video(tmp_path / "k.mp4", seconds=4, fps=30)          # g = 30 → klatka kluczowa co 1 s
    assert 0.9 <= P.keyframe_interval(clip) <= 1.1
    sparse = make_bar_video(tmp_path / "sparse.mp4", seconds=4)         # g = 90 → co 3 s
    assert 2.9 <= P.keyframe_interval(sparse) <= 3.1


def test_cache_cleanup_lru_and_clear(tmp_path):
    d = P.proxy_dir()
    now = time.time()
    files = []
    for i in range(5):
        f = d / f"m{i}_960x540_g1_v1.mp4"
        f.write_bytes(b"x" * 1000)
        os.utime(f, (now - 1000 + i * 100, now - 1000 + i * 100))   # m0 – najdawniej używany
        files.append(f)
    (d / "m9.part.mp4").write_bytes(b"x" * 5000)                     # w trakcie tworzenia – nie liczy się
    assert P.cache_size() == 5000
    P.touch(files[1])                                                # m1 użyty przed chwilą
    removed = P.cleanup(2500, keep={str(files[0])})                  # m0 w użyciu – zostaje
    assert [p.name for p in removed] == [files[2].name, files[3].name, files[4].name]
    left = sorted(p.name for p in P.cache_files())
    assert files[0].name in left and files[1].name in left and P.cache_size() <= 2500
    assert files[2].name not in left                                 # najstarszy nieużywany usunięty pierwszy
    assert P.cleanup(10_000) == []                                   # w limicie – nic
    done, skipped = P.clear()
    assert done >= 2 and skipped == 0 and P.cache_files() == []
    assert P.limit_bytes(20) == 20 * 1024 ** 3


# ---------------------------------------------------------------- koder zapasowy
@pytest.fixture
def small_seq(tmp_path):
    clip = make_video(tmp_path / "gra.mp4", seconds=1, fps=30)
    pool = MediaPool()
    ref = pool.add(clip)
    seq = Sequence.create(fps=30, width=320, height=180)
    seq.insert_media(ref)
    return seq, pool


def _break(monkeypatch, bad: str, after: int = 5):
    """Koder ``bad`` „psuje się” po ``after`` klatkach (jak sterownik AMF/QSV, który nie daje rady)."""
    real = E._encode
    count = {"n": 0}

    def fake(vs, frame):
        if vs.codec_context.name == bad:
            count["n"] += 1
            if count["n"] > after:
                raise E.EncoderError("symulowany błąd sterownika")
        return real(vs, frame)
    monkeypatch.setattr(E, "_encode", fake)
    return count


def test_fallback_to_next_encoder(small_seq, tmp_path, monkeypatch):
    seq, pool = small_seq
    monkeypatch.setattr(E, "_available", ["libx264", "h264_mf"])
    _break(monkeypatch, "libx264")
    notices = []
    out = tmp_path / "film.mp4"
    res = E.export_with_fallback(E.ExportJob(seq, pool, str(out), audio=False), notice=lambda a, b: notices.append((a, b)))
    assert res.encoder == "h264_mf" and res.frames == 30 and out.is_file()
    assert notices == [("libx264", "h264_mf")] and res.fallback[0][0] == "libx264"
    assert not list(tmp_path.glob("*.part*"))
    st = E.encoder_state()
    assert st["libx264"]["ok"] is False and st["h264_mf"]["ok"] is True
    assert E.best_encoder() == "h264_mf" and E.fallback_order(None) == ["h264_mf", "libx264"]
    # koder wybrany ręcznie i już sprawdzony nie jest zamieniany – błąd idzie do użytkownika
    monkeypatch.setattr(E, "_encode", lambda vs, f: (_ for _ in ()).throw(E.EncoderError("x")))
    with pytest.raises(E.EncoderError):
        E.export_with_fallback(E.ExportJob(seq, pool, str(tmp_path / "b.mp4"), encoder="h264_mf", audio=False))
    E.reset_encoder_state()
    assert E.encoder_state() == {}


def test_export_dialog_reports_fallback(qapp, small_seq, tmp_path, monkeypatch):
    from studio_hd.ui.video.export_dialog import VideoExportDialog
    seq, pool = small_seq
    monkeypatch.setattr(E, "_available", ["h264_amf", "libx264"])
    _break(monkeypatch, "h264_amf", after=0)                        # na tym komputerze AMF i tak nie ruszy
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    dlg = VideoExportDialog(seq, pool, "T", settings)
    assert _all_buttons_without_tip(dlg) == []
    dlg.path.setText(str(tmp_path / "out.mp4"))
    dlg.start()
    assert dlg.wait(120)
    assert dlg.result_info is not None and dlg.result_info.encoder == "libx264"
    txt = dlg.status.text()
    assert "AMD AMF" in txt and "x264" in txt and "Gotowe" in txt
    dlg.close()


def test_encoder_options_amf_qsv():
    amf = E.encoder_options("h264_amf", "high", fps=60)
    assert amf["profile"] == "high" and amf["rc"] == "cqp" and amf["usage"] == "transcoding" and amf["g"] == "120"
    qsv = E.encoder_options("h264_qsv", "standard", 8_000_000, fps=30)
    assert qsv["profile"] == "high" and qsv["b:v"] == "8000000" and qsv["g"] == "60"
    assert "g" not in E.encoder_options("libx264", "high")


# ---------------------------------------------------------------- ocena sprzętu
def test_hwcheck_measure_small_and_rating():
    res = HW.measure(size=(320, 180), seconds=0.5, fps=30, encoders=False)
    assert res["version"] == HW.VERSION and res["rating"] in HW.RATINGS
    assert res["decode_fps"] > 0 and res["compose_ms"] > 0 and res["cores"] >= 1
    assert HW.rate(1000, 5, 16, 32) == "good" and HW.rate(70, 10, 8, 16) == "ok"
    assert HW.rate(30, 10, 8, 16) == "slow" and HW.rate(1000, 5, 2, 32) == "ok"
    assert HW.assess(30, 40, 4, 8, [])["preview_scale"] == 0.25
    assert "kl/s" in HW.summary(res)


def test_hwcheck_runs_in_thread_and_saves(qapp, tmp_path, monkeypatch):
    """Ocena nie blokuje GUI (wątek), wynik trafia do ustawień; słaby komputer → podgląd ¼ i jeden komunikat."""
    from studio_hd.ui.video.proxy_jobs import hw_result
    monkeypatch.delenv("STUDIOHD_NO_HWCHECK", raising=False)

    def slow_measure(progress=None, cancel=None, **kw):
        for i in range(30):
            time.sleep(0.02)
            if progress:
                progress("Pomiar dekodowania…", i / 30)
        return {"version": HW.VERSION, "rating": "slow", "preview_scale": 0.25, "proxy": True, "decode_fps": 40.0,
                "compose_ms": 30.0, "cores": 2, "ram_gb": 4.0, "encoders": ["libx264"], "when": "2026-11-24 12:00"}
    monkeypatch.setattr(HW, "measure", slow_measure)
    w = _window(tmp_path)
    w.set_mode("video")
    ws = w.video
    assert hw_result(w.settings) is None
    t0 = time.perf_counter()
    assert ws.maybe_hwcheck()
    assert time.perf_counter() - t0 < 0.3 and ws.hwjob.running      # od razu wraca – liczy wątek
    assert ws.hwjob.wait(10)
    assert hw_result(w.settings)["rating"] == "slow"
    assert ws.transport.quality.currentData() == 0.25
    assert ws.hw_box is not None and ws.hw_box.isVisible() and "Eksport" in ws.hw_box.text()
    ws.hw_box.close()
    assert not ws.maybe_hwcheck()                                     # drugi raz – wynik już jest
    ws.hw_box = None
    ws._hw_done(hw_result(w.settings))                                # komunikat tylko raz
    assert ws.hw_box is None
    # Ustawienia pokazują wynik i mają podpowiedzi
    from studio_hd.ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(w.settings, w)
    pg = dlg.page("preview")
    assert "Słaby" in pg.hw_label.text() and _all_buttons_without_tip(dlg) == []
    pg.proxy_mode.setCurrentIndex(pg.proxy_mode.findData("never"))
    pg.proxy_limit.setValue(7)
    dlg.apply()
    dlg.done(0)
    assert w.settings.value("video/proxy_mode") == "never" and int(w.settings.value("video/proxy_cache_gb")) == 7
    ws.close()
    w.project.mark_saved()


def test_workspace_proxy_badge_and_clear(qapp, tmp_path, bar):
    w = _window(tmp_path)
    w.show()
    w.set_mode("video")
    ws = w.video
    ws.ask_match = False
    ref = w.project.media.add(bar)
    ws.insert_ref(ref, 0)
    assert not ref.proxy
    ws.make_proxy(ref)
    assert ws.proxies.status(ref) is not None
    assert ws.proxies.wait(60)
    assert ref.proxy and os.path.isfile(ref.proxy)
    assert ws.timeline._proxy_badge(ref) == "proxy"
    ws.player.seek(S)
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 5:
        qapp.processEvents()
        time.sleep(0.01)
        if ws.player.render.rendered >= 2:
            break
    # tryb Nigdy odpina proxy, Automatycznie odszukuje je w cache
    w.settings.setValue("video/proxy_mode", "never")
    ws.apply_video_settings()
    assert not ref.proxy
    w.settings.setValue("video/proxy_mode", "auto")
    ws.apply_video_settings()
    assert ref.proxy
    path = ref.proxy
    done, skipped = ws.clear_proxy_cache()                           # zamyka czytniki podglądu – plik znika
    assert not ref.proxy and not os.path.exists(path) and skipped == 0 and done >= 1
    ws.close()
    w.project.mark_saved()
