"""Pomiary wydajności Trybu Wideo na długim filmie (etap 9).

Buduje projekt testowy podobny do prawdziwego odcinka: sekwencja ~20 min z ~400 cięciami z materiału ~2 h
(kilka nagrań OBS), 10 ścieżek (gra, kamerka, 5 ścieżek nakładek z animowanymi napisami i kształtami, dźwięk
gry, muzyka ściszana pod głosem, efekty dźwiękowe), przejścia, efekty i kolor. Potem mierzy: cofanie, edycje
z odświeżeniem osi, rysowanie osi, render klatek i odtwarzanie, skoki głowicy, seek w pliku 2 h, miks dźwięku,
zapis/odczyt projektu i (opcjonalnie) eksport całości.

Użycie (dane programu w katalogu tymczasowym – prawdziwa biblioteka nie jest ruszana):

    python -u tools/bench_video.py --media "C:/Users/.../Videos/*.mp4" --long long2h.mp4 --json wynik.json
    python -u tools/bench_video.py ... --export out.mp4          # + eksport całego filmu (NVENC)
    python -u tools/bench_video.py ... --only undo,edits          # wybrane pomiary

Wynik: tabela na ekranie i JSON (do ``docs/ETAP9-pomiary.md``).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import random
import statistics
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"))
os.environ["STUDIOHD_NO_AUDIO"] = "1"
if "STUDIOHD_DATA" not in os.environ:          # nigdy prawdziwa biblioteka użytkownika
    os.environ["STUDIOHD_DATA"] = tempfile.mkdtemp(prefix="studiohd_bench_")

import numpy as np  # noqa: E402

RESULTS: dict = {}


def ms(v: float) -> float:
    return round(v * 1000, 2)


def stats(samples: list[float]) -> dict:
    s = sorted(samples)
    return {"n": len(s), "med_ms": ms(statistics.median(s)), "p90_ms": ms(s[int(0.9 * (len(s) - 1))]),
            "max_ms": ms(s[-1]), "mean_ms": ms(statistics.fmean(s))}


def report(name: str, value) -> None:
    RESULTS[name] = value
    print(f"  {name}: {value}", flush=True)


def pump(app, seconds: float = 0.0, until=None) -> None:
    """Pętla zdarzeń bez długiego qWait (wątek renderujący nie może być głodzony)."""
    end = time.perf_counter() + seconds
    while True:
        app.processEvents()
        if until is not None and until():
            return
        if time.perf_counter() >= end and until is None:
            return
        if until is not None and time.perf_counter() >= end + 60:
            return
        time.sleep(0.003)


# ---------------------------------------------------------------- projekt testowy

def write_wav(path: Path, seconds: float, freq: float, vol: float, noise: float = 0.0) -> Path:
    rate = 48000
    t = np.arange(int(seconds * rate)) / rate
    sig = vol * np.sin(2 * np.pi * freq * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.25 * t))
    if noise:
        sig += noise * np.random.default_rng(1).standard_normal(len(t))
    data = (np.clip(sig, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return path


def build_project(media: list[str], work: Path, cuts: int = 400, minutes: float = 20.0, seed: int = 9):
    from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
    from studio_hd.core.project import Project
    from studio_hd.video import edit
    from studio_hd.video import elements as EL
    from studio_hd.video import vfilters as VF
    from studio_hd.video import vfx as VFX
    from studio_hd.video.timeline import Clip, MediaPool, Sequence, new_uid, s_to_ticks, snap_to_frame

    rnd = random.Random(seed)
    pool = MediaPool()
    refs = [pool.add(p) for p in media]
    src_total = sum(r.info.duration for r in refs)
    seq = Sequence.create("Odcinek testowy", 1920, 1080, 60, 1, 1)
    v1 = seq.tracks_of("video")[0]
    a1 = seq.tracks_of("audio")[0]
    a1.voice = True
    # cięcia: kolejne fragmenty materiału (jak przy montażu nagrania), długości 1,5–4,5 s → razem ~20 min
    lens = [rnd.uniform(1.5, 4.5) for _ in range(cuts)]
    k = minutes * 60 / sum(lens)
    lens = [x * k for x in lens]
    skip = max(0.0, (src_total - minutes * 60) / cuts)       # co ile materiału wycinamy (2 h → 20 min)
    pos, ri = 0.0, 0
    t = 0
    for i, ln in enumerate(lens):
        ref = refs[ri]
        if pos + ln + 1 > ref.info.duration:
            ri = (ri + 1) % len(refs)
            ref, pos = refs[ri], 0.0
        a, b = s_to_ticks(pos), s_to_ticks(pos + ln)
        seq.insert_media(ref, t, a, b)
        t = seq.duration
        pos += ln + skip * rnd.uniform(0.5, 1.5)
    main = sorted(v1.clips, key=lambda c: c.start)
    # przejścia na co 4. cięciu, efekty i kolor
    kinds = ["dissolve", "dip_black", "slide", "wipe", "zoom", "blur", "whip", "dip_white"]
    for i in range(3, len(main), 4):
        edit.add_transition(seq, v1.uid, main[i].start, kinds[(i // 4) % len(kinds)], s_to_ticks(0.5), "left")
    for i, c in enumerate(main):
        if i % 10 == 5:
            c.props["color"] = [dict(f) for f in VF.PRESETS["Kino" if i % 20 == 5 else "Ciepły"]]
        if i % 25 == 7:
            VFX.add_fx(c, "shake")
        if i % 30 == 11:
            edit.add_zoom(seq, c.uid, c.start + c.duration // 4, [0.3, 0.3, 0.4, 0.4], pool)
    # kamerka: obraz w obrazie z tego samego nagrania (kadr, zaokrąglenie, obrys, cień) na co 3. ujęciu
    v2 = seq.add_track("video")
    for i, c in enumerate(main):
        if i % 3:
            continue
        cam = Clip(new_uid(), c.media, c.start, c.src_in, c.src_out, "video", "", "Kamerka",
                   props={"rect": [1440.0, 40.0, 440.0, 248.0], "crop": [0.72, 0.0, 0.0, 0.7], "mask": "rounded",
                          "radius": 24.0, "border_width": 4.0, "shadow": True})
        v2.clips.append(cam)
    # nakładki: 5 ścieżek
    style = BUILTIN_TEXT_STYLES["YouTube klasyk"]
    dur_total = seq.duration
    specs = [("Tytuły", 60, "text", ("pop", "slide", "typewriter", "words", "jump", "zoom_spin"), 3.0),
             ("Strzałki", 40, "arrow", ("bounce", "pop"), 2.0),
             ("Podpisy", 30, "text", ("fade_blur", "slide"), 4.0),
             ("Neon", 20, "text", ("neon",), 5.0),
             ("Subskrybuj", 20, "rect", ("bounce",), 3.0)]
    for name, n, kind, presets, secs in specs:
        tr_ = seq.add_track("overlay", name)
        step = dur_total // n
        for j in range(n):
            at = snap_to_frame(j * step + rnd.randint(0, max(1, step - s_to_ticks(secs) - 1)), seq.fps)
            if kind == "text":
                data = EL.text_element(f"{name.upper()} {j + 1}", style, 96)
            else:
                data = EL.shape_element(kind, 300)
            c = seq.insert_element(data, at, s_to_ticks(secs), tr_, f"{name} {j + 1}")
            pr = presets[j % len(presets)]
            if pr in ("neon",):
                c.props["anim_loop"] = {"preset": pr}
            else:
                c.props["anim_in"] = {"preset": pr, "dur": s_to_ticks(0.6)}
                c.props["anim_out"] = {"preset": pr, "dur": s_to_ticks(0.5)}
            if j % 4 == 0:
                c.props["kf"] = {"opacity": [[0, 100.0, "linear"], [s_to_ticks(secs / 2), 70.0, "linear"]]}
    # muzyka (ściszana pod głosem) i efekty dźwiękowe
    music = write_wav(work / "muzyka.wav", minutes * 60 + 5, 220.0, 0.25)
    sfx = write_wav(work / "sfx.wav", 1.0, 1200.0, 0.4, 0.1)
    mref, sref = pool.add(music), pool.add(sfx)
    seq.tracks[:] = [x for x in seq.tracks]
    a2 = seq.add_track("audio", "Muzyka")
    a2.music = True
    a3 = seq.add_track("audio", "Efekty")
    a2.clips.append(Clip(new_uid(), mref.uid, 0, 0, snap_to_frame(dur_total, seq.fps), "audio:0", "", "Muzyka"))
    for j in range(80):
        at = snap_to_frame(j * (dur_total // 80), seq.fps)
        a3.clips.append(Clip(new_uid(), sref.uid, at, 0, s_to_ticks(1.0), "audio:0", "", f"Efekt {j + 1}",
                             props={"volume": 0.8}))
    # kolejność ścieżek: wideo, nakładki, audio (jak w programie)
    order = {"video": 0, "overlay": 1, "audio": 2}
    seq.tracks.sort(key=lambda x: order[x.kind])
    for j in range(30):
        edit.add_marker(seq, rnd.randint(0, dur_total - 1), f"Znacznik {j + 1}")
    for j in range(10):
        a = rnd.randint(0, dur_total - s_to_ticks(40))
        edit.add_range(seq, a, a + s_to_ticks(rnd.uniform(15, 40)), f"Highlight {j + 1}")
    proj = Project("Bench", media=pool, sequences=[seq])
    return proj, seq


def describe(seq, pool) -> dict:
    from studio_hd.video.timeline import ticks_to_s
    from studio_hd.video import transitions as TR
    return {"duration_min": round(ticks_to_s(seq.duration) / 60, 2), "tracks": len(seq.tracks),
            "clips": sum(len(t.clips) for t in seq.tracks),
            "main_clips": len(seq.tracks_of("video")[0].clips),
            "transitions": sum(len(TR.pairs(t)) for t in seq.tracks if t.kind != "audio"),
            "media": len(pool), "source_min": round(sum(r.info.duration for r in pool if r.info.has_video) / 60, 1),
            "json_kb": round(len(json.dumps(seq.to_dict())) / 1024, 1)}


# ---------------------------------------------------------------- pomiary

def bench_undo(seq, pool) -> None:
    from studio_hd.video.document import SequenceDocument
    from studio_hd.video.timeline import Sequence
    print("[cofanie]", flush=True)
    t = []
    for _ in range(10):
        t0 = time.perf_counter()
        d = seq.to_dict()
        t.append(time.perf_counter() - t0)
    report("to_dict", stats(t))
    t = []
    for _ in range(10):
        t0 = time.perf_counter()
        Sequence.from_dict(d)
        t.append(time.perf_counter() - t0)
    report("from_dict", stats(t))
    t = []
    for _ in range(10):
        t0 = time.perf_counter()
        _ = seq.to_dict() == d
        t.append(time.perf_counter() - t0)
    report("compare", stats(t))
    doc = SequenceDocument(seq, pool)
    m = seq.markers[0]
    t = []
    for i in range(10):
        t0 = time.perf_counter()
        doc.edit("x", lambda i=i: m.__setitem__("note", str(i)))
        t.append(time.perf_counter() - t0)
    report("doc_edit_model_only", stats(t))
    t = []
    for _ in range(10):
        t0 = time.perf_counter()
        doc.undo_stack.undo()
        t.append(time.perf_counter() - t0)
    report("doc_undo_model_only", stats(t))
    doc.undo_stack.clear()


def bench_model(seq, pool) -> None:
    from studio_hd.video import transform as T
    from studio_hd.video.compositor import AudioMixer
    print("[model]", flush=True)
    rnd = random.Random(3)
    ts = [rnd.randint(0, seq.duration - 1) for _ in range(200)]
    t0 = time.perf_counter()
    for t in ts:
        T.layers_at(seq, t)
    report("layers_at_ms", round(1000 * (time.perf_counter() - t0) / len(ts), 3))
    t0 = time.perf_counter()
    for t in ts:
        T.visible_at(seq, t)
    report("visible_at_ms", round(1000 * (time.perf_counter() - t0) / len(ts), 3))
    from studio_hd.video import edit
    t0 = time.perf_counter()
    for t in ts[:50]:
        edit.clips_at(seq, t)
    report("clips_at_ms", round(1000 * (time.perf_counter() - t0) / 50, 3))
    mixer = AudioMixer(pool)
    mixer.mix(seq, 48000 * 60, 960)
    t = []
    for k in range(60):
        s0 = 48000 * 300 + k * 960
        t0 = time.perf_counter()
        mixer.mix(seq, s0, 960)
        t.append(time.perf_counter() - t0)
    mixer.close()
    report("mix_20ms_chunk", stats(t))


def make_workspace(app, proj, work: Path):
    from PySide6.QtCore import QSettings
    from studio_hd.ui.video.workspace import VideoWorkspace
    ws = VideoWorkspace(None, QSettings(str(work / "bench.ini"), QSettings.Format.IniFormat), audio=False)
    ws.resize(1700, 1000)
    ws.show()
    ws.set_project(proj)
    pump(app, 0.3)
    ws.visuals.wait(600_000)                  # miniatury i fale (pierwszy raz liczone dla każdego pliku)
    pump(app, 0.3)
    return ws


def bench_edits(app, ws) -> None:
    from studio_hd.video import edit
    from studio_hd.video.timeline import s_to_ticks
    print("[edycje z odświeżeniem]", flush=True)
    seq = ws.seq
    tl = ws.timeline
    tl.set_pps(40.0)
    rnd = random.Random(5)

    def timed(fn) -> float:
        t0 = time.perf_counter()
        fn()
        app.processEvents()
        tl.repaint()
        return time.perf_counter() - t0

    main = seq.tracks_of("video")[0]
    out = {}
    samples = []
    for _ in range(15):
        c = rnd.choice(main.clips)
        t = c.start + c.duration // 2
        tl.set_scroll_x(tl.t_to_x(t) - 600 + tl.scroll_x)
        samples.append(timed(lambda t=t: ws.doc.edit("split", lambda: edit.split(seq, t))))
    out["split"] = stats(samples)
    samples = []
    for _ in range(15):
        c = rnd.choice(seq.tracks_of("overlay")[0].clips)
        samples.append(timed(lambda c=c: ws.doc.edit("move", lambda: edit.move(seq, [c.uid], s_to_ticks(0.1)))))
    out["move"] = stats(samples)
    samples = []
    for _ in range(15):
        c = rnd.choice(main.clips)
        samples.append(timed(lambda c=c: ws.doc.edit("trim", lambda: edit.trim(seq, c.uid, "end", c.end - s_to_ticks(0.2),
                                                                              ws.project.media))))
    out["trim"] = stats(samples)
    samples = []
    for _ in range(15):
        c = rnd.choice(main.clips)
        samples.append(timed(lambda c=c: ws.doc.edit("ripple", lambda: edit.delete(seq, [c.uid], ripple=True))))
    out["ripple_delete"] = stats(samples)
    samples = []
    for _ in range(15):
        samples.append(timed(lambda: ws.doc.undo_stack.undo()))
    out["undo"] = stats(samples)
    # przeciąganie: begin + wiele preview (każdy ruch myszy)
    c = rnd.choice(seq.tracks_of("overlay")[1].clips)
    ws.doc.begin()
    samples = []
    for k in range(20):
        samples.append(timed(lambda k=k: ws.doc.preview(lambda: edit.move(seq, [c.uid], s_to_ticks(0.05 * k)))))
    ws.doc.commit("drag")
    out["drag_step"] = stats(samples)
    for k, v in out.items():
        report("edit_" + k, v)


def bench_timeline_paint(app, ws) -> None:
    print("[rysowanie osi]", flush=True)
    tl = ws.timeline
    seq = ws.seq
    for label, fn in (("fit", tl.zoom_fit), ("40pps", lambda: tl.set_pps(40.0)), ("200pps", lambda: tl.set_pps(200.0)),
                      ("max", lambda: tl.set_pps(tl.max_pps()))):
        fn()
        tl.set_scroll_x(tl.max_scroll_x() / 2)
        pump(app, 0.05)
        tl.repaint()
        t = []
        for i in range(15):
            tl.set_scroll_x(tl.max_scroll_x() * (0.3 + 0.02 * i))
            t0 = time.perf_counter()
            tl.repaint()
            t.append(time.perf_counter() - t0)
        report("paint_" + label, stats(t))
    tl.zoom_fit()
    _ = seq


def bench_render(seq, pool) -> None:
    from studio_hd.video.compositor import Compositor
    from studio_hd.video import transform as T
    from studio_hd.video import transitions as TR
    from studio_hd.video.timeline import frame_ticks
    print("[render klatek]", flush=True)
    ft = frame_ticks(seq.fps)
    main = seq.tracks_of("video")[0]
    pr = TR.pairs(main)
    trans_t = TR.window(*pr[len(pr) // 2])[0]
    # chwila z kamerką i napisem
    rich = None
    for c in seq.tracks_of("overlay")[0].clips[5:]:
        t = c.start + c.duration // 3
        if len(T.layers_at(seq, t)) >= 3:
            rich = t
            break
    plain = next(c.start + c.duration // 2 for c in sorted(main.clips, key=lambda c: c.start)[40:]
                 if len(T.layers_at(seq, c.start + c.duration // 2)) == 1)
    for scale, label in ((0.5, "half"), (1.0, "full")):
        comp = Compositor(pool)
        for name, t0_ in (("plain", plain), ("overlays", rich), ("transition", trans_t)):
            comp.render(seq, t0_, scale)
            t = []
            for i in range(1, 61):
                a = time.perf_counter()
                comp.render(seq, int(t0_ + i * ft), scale)
                t.append(time.perf_counter() - a)
            report(f"render_{label}_{name}", stats(t))
        rnd = random.Random(11)
        t = []
        for _ in range(25):
            tt = rnd.randint(0, seq.duration - 1)
            a = time.perf_counter()
            comp.render(seq, tt, scale)
            t.append(time.perf_counter() - a)
        report(f"seek_render_{label}", stats(t))
        comp.close()
    RESULTS["render_points_s"] = {"plain": plain / 705_600_000, "overlays": (rich or 0) / 705_600_000,
                                  "transition": trans_t / 705_600_000}


def bench_player(app, ws) -> None:
    print("[odtwarzanie]", flush=True)
    p = ws.player
    t0_ = int(RESULTS.get("render_points_s", {}).get("overlays", 120) * 705_600_000)
    for scale, label in ((0.5, "half"), (1.0, "full")):
        p.set_scale(scale)
        frames = []
        p.frame_ready.connect(lambda _img, frames=frames: frames.append(time.perf_counter()))
        p.seek(t0_)
        pump(app, 0.5)
        frames.clear()
        p.play()
        pump(app, 6.0)
        p.pause()
        pump(app, 0.2)
        try:
            p.frame_ready.disconnect()
        except (RuntimeError, TypeError):
            pass
        p.frame_ready.connect(ws._on_frame)
        span = (frames[-1] - frames[0]) if len(frames) > 1 else 1.0
        gaps = [b - a for a, b in zip(frames, frames[1:])]
        report(f"play_{label}", {"fps": round((len(frames) - 1) / span, 1),
                                 "max_gap_ms": ms(max(gaps)) if gaps else None})
    p.set_scale(0.5)


def bench_seek_long(path: str, short: str | None) -> None:
    from studio_hd.video.decoder import VideoReader
    from studio_hd.video.media import probe
    print("[seek w długim pliku]", flush=True)
    for label, p in (("long", path), ("short", short)):
        if not p:
            continue
        info = probe(p)
        r = VideoReader(p, info)
        rnd = random.Random(2)
        t = []
        for _ in range(30):
            tt = rnd.uniform(0, info.duration - 2)
            a = time.perf_counter()
            r.frame(tt, 960, 540)
            t.append(time.perf_counter() - a)
        r.close()
        report(f"seek_{label}", dict(stats(t), minutes=round(info.duration / 60, 1)))


def bench_project_io(proj, work: Path) -> None:
    from studio_hd.core.project import Project
    print("[zapis / odczyt projektu]", flush=True)
    path = str(work / "bench.shd")
    t = []
    for _ in range(3):
        a = time.perf_counter()
        proj.save(path)
        t.append(time.perf_counter() - a)
    report("project_save", stats(t))
    t = []
    for _ in range(3):
        a = time.perf_counter()
        Project.load(path)
        t.append(time.perf_counter() - a)
    report("project_load", stats(t))
    report("project_size_kb", round(os.path.getsize(path) / 1024, 1))


def bench_export(seq, pool, out: str, seconds: float | None) -> None:
    import psutil
    from studio_hd.video import export as X
    from studio_hd.video.timeline import s_to_ticks
    print("[eksport]", flush=True)
    proc = psutil.Process()
    samples: list[tuple[float, int, float]] = []       # (czas, klatka, RSS MB)
    state = {"frame": 0, "stop": False}

    def sampler():
        while not state["stop"]:
            samples.append((time.perf_counter(), state["frame"], proc.memory_info().rss / 2**20))
            time.sleep(5.0)
    th = threading.Thread(target=sampler, daemon=True)

    def prog(i, n, eta, fps):
        state["frame"] = i
        if i % 3600 < 3:
            print(f"    {i}/{n} kl., {fps:.1f} kl/s, ETA {eta / 60:.1f} min, "
                  f"RSS {proc.memory_info().rss / 2**20:.0f} MB", flush=True)
    job = X.ExportJob(seq, pool, out, end=s_to_ticks(seconds) if seconds else None)
    t0 = time.perf_counter()
    th.start()
    try:
        res = X.export_sequence(job, prog)
    finally:
        state["stop"] = True
    secs = time.perf_counter() - t0
    # kl/s w kolejnych minutach eksportu (czy stałe w czasie)
    per_min = []
    for k in range(1, len(samples)):
        if samples[k][0] - samples[0][0] >= 60 * (len(per_min) + 1):
            j = max(0, k - 12)
            per_min.append(round((samples[k][1] - samples[j][1]) / (samples[k][0] - samples[j][0]), 1))
    report("export", {"encoder": res.encoder, "frames": res.frames, "seconds": round(secs, 1),
                      "fps": round(res.frames / secs, 1), "x_realtime": round(res.duration / secs, 2),
                      "size_mb": round(res.size / 2**20, 1), "stats_ms": res.stats,
                      "rss_mb_max": round(max(s[2] for s in samples), 0) if samples else None,
                      "rss_mb_start": round(samples[0][2], 0) if samples else None,
                      "fps_per_minute": per_min})


# ---------------------------------------------------------------- start

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--media", nargs="+", required=True, help="nagrania (wzorce glob dozwolone)")
    ap.add_argument("--source-min", type=float, default=120.0, help="ile minut materiału użyć (kolejne pliki)")
    ap.add_argument("--cuts", type=int, default=400)
    ap.add_argument("--minutes", type=float, default=20.0)
    ap.add_argument("--long", help="jeden długi plik (~2 h) do pomiaru seek")
    ap.add_argument("--export", help="eksport całego filmu do tego pliku")
    ap.add_argument("--export-seconds", type=float, help="eksport tylko początku filmu (s)")
    ap.add_argument("--only", help="lista pomiarów: undo,model,edits,paint,render,player,seek,io,export")
    ap.add_argument("--json", help="zapis wyników")
    a = ap.parse_args()
    files: list[str] = []
    for m in a.media:
        files += sorted(glob.glob(m)) or [m]
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    from studio_hd.video.media import probe
    chosen, total = [], 0.0
    for f in files:
        info = probe(f)
        if not info.has_video or info.duration < 60:
            continue
        chosen.append(f)
        total += info.duration / 60
        if total >= a.source_min:
            break
    only = set(a.only.split(",")) if a.only else {"undo", "model", "edits", "paint", "render", "player", "seek", "io",
                                                    "export"}
    work = Path(tempfile.mkdtemp(prefix="bench_work_"))
    print(f"Materiał: {len(chosen)} plików, {total:.1f} min; dane: {os.environ['STUDIOHD_DATA']}", flush=True)
    t0 = time.perf_counter()
    proj, seq = build_project(chosen, work, a.cuts, a.minutes)
    report("build_s", round(time.perf_counter() - t0, 2))
    report("project", describe(seq, proj.media))
    if "undo" in only:
        bench_undo(seq, proj.media)
    if "model" in only:
        bench_model(seq, proj.media)
    if "render" in only:
        bench_render(seq, proj.media)
    if "seek" in only and a.long:
        bench_seek_long(a.long, chosen[0])
    if "io" in only:
        bench_project_io(proj, work)
    if only & {"edits", "paint", "player"}:
        t0 = time.perf_counter()
        ws = make_workspace(app, proj, work)
        report("workspace_open_s", round(time.perf_counter() - t0, 1))
        if "paint" in only:
            bench_timeline_paint(app, ws)
        if "edits" in only:
            bench_edits(app, ws)
        if "player" in only:
            bench_player(app, ws)
        ws.player.pause()
    if "export" in only and a.export:
        bench_export(seq, proj.media, a.export, a.export_seconds)
    if a.json:
        Path(a.json).write_text(json.dumps(RESULTS, ensure_ascii=False, indent=1), encoding="utf-8")
        print("zapisano", a.json, flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
