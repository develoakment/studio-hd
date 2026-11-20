"""Etap 0: 10-sekundowy eksport próbny Shorta 1080×1920 60 fps z nagrania OBS.

Cały tor w Pythonie (PyAV): dekodowanie → złożenie w Qt (kamerka u góry / gra na dole + animowane
nakładki Studio-HD z cache per element) → kodowanie H.264 + AAC.

Użycie: python spikes/stage0/export_sample.py <plik.mp4> <folder_wyjściowy> [start_s] [kodery...]
Kodery domyślnie: h264_nvenc h264_mf libx264 (libx264 tylko jako punkt odniesienia – GPL).
"""
from __future__ import annotations

import json
import os
import sys
import time
from fractions import Fraction
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import av  # noqa: E402
from av.video.reformatter import Colorspace  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyleOptionGraphicsItem  # noqa: E402

from bench_composite import FACECAM_DST, FACECAM_SRC, GAME_DST, GAME_SRC, OUT_H, OUT_W  # noqa: E402

DURATION = 10.0
INPUT_PIX = {"h264_nvenc": "bgra", "h264_amf": "bgra", "libx264": "yuv420p"}
FPS = 60

ENCODER_OPTS = {
    "h264_nvenc": {"preset": "p5", "rc": "vbr", "cq": "21", "b:v": "0", "profile": "high"},
    "h264_mf": {"rate_control": "quality", "quality": "70", "hw_encoding": "1"},
    "libx264": {"preset": "veryfast", "crf": "20"},
}


def build_sprites():
    from studio_hd.canvas.scene import ArtboardScene
    items = [
        {"type": "text", "x": 40, "y": 1500, "w": 1000, "h": 200, "z": 1, "props": {
            "text": "NAJLEPSZY [MOMENT] MECZU", "font_size": 92, "outline1_width": 12.0, "shadow": True,
            "glow": True, "box_width": 1000.0, "align": "center"}},
        {"type": "shape", "x": 0, "y": 596, "w": 1080, "h": 24, "z": 2, "props": {"kind": "rect", "fill": "#ffd400"}},
        {"type": "text", "x": 40, "y": 1760, "w": 1000, "h": 90, "z": 3, "props": {
            "text": "Studio-HD • test etapu 0", "font_size": 44, "outline1_width": 6.0, "align": "center",
            "box_width": 1000.0}},
        {"type": "shape", "x": 900, "y": 640, "w": 140, "h": 140, "z": 4, "props": {
            "kind": "star", "fill": "#ffd400", "stroke_width": 6, "glow": True}},
    ]
    scene = ArtboardScene({"w": OUT_W, "h": OUT_H, "format": "custom", "bg_transparent": True, "items": items})
    scene.exporting = True
    sprites = []
    for it in scene.design_items():
        br = it.boundingRect()
        img = QImage(int(br.width()) + 2, int(br.height()) + 2, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.translate(-br.topLeft())
        it.paint(p, QStyleOptionGraphicsItem(), None)
        p.end()
        sprites.append((it, br, img))
    return scene, sprites


def ease_out_back(x: float) -> float:
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def draw_frame(out: QImage, src: QImage, sprites, t: float):
    out.fill(Qt.GlobalColor.black)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(FACECAM_DST, src, FACECAM_SRC)
    p.drawImage(GAME_DST, src, GAME_SRC)
    for k, (it, br, img) in enumerate(sprites):
        start = 0.3 * k
        x = min(max((t - start) / 0.5, 0.0), 1.0)  # 0,5 s animacji wejścia „pop”
        if x <= 0:
            continue
        s = max(ease_out_back(x), 0.01)
        tr = it.sceneTransform()
        cx, cy = it.w / 2, it.h / 2
        tr.translate(cx, cy)
        tr.scale(s, s)
        tr.translate(-cx, -cy)
        p.setTransform(tr)
        p.setOpacity(min(1.0, x * 2))
        p.drawImage(br.topLeft(), img)
    p.end()


def export(path: str, out_path: Path, start: float, codec: str) -> dict:
    _scene, sprites = build_sprites()
    t_total = time.perf_counter()
    timings = {"decode": 0.0, "compose": 0.0, "convert": 0.0, "encode": 0.0}
    with av.open(path) as inp, av.open(str(out_path), "w") as out:
        vin = inp.streams.video[0]
        vin.thread_type = "AUTO"
        ain = inp.streams.audio[0] if inp.streams.audio else None
        vout = out.add_stream(codec, rate=FPS, options=ENCODER_OPTS.get(codec, {}))
        vout.width, vout.height = OUT_W, OUT_H
        # NVENC/AMF przyjmują BGRA i same konwertują na GPU; reszta dostaje NV12/YUV420 z swscale (BT.709)
        vout.pix_fmt = INPUT_PIX.get(codec, "nv12")
        cc = vout.codec_context
        cc.color_primaries, cc.color_trc, cc.colorspace, cc.color_range = 1, 1, 1, 1  # BT.709, zakres TV
        aout = None
        if ain is not None:
            aout = out.add_stream("aac", rate=48000)
            aout.layout = "stereo"
            aout.bit_rate = 192_000

        # --- wideo
        inp.seek(int(start / vin.time_base), stream=vin, backward=True)
        canvas = QImage(OUT_W, OUT_H, QImage.Format.Format_RGB32)  # bajty BGRA = bez konwersji dla kodera
        n = 0
        t0 = time.perf_counter()
        for fr in inp.decode(vin):
            if fr.time < start - 1 / 120:
                continue
            t = fr.time - start
            if t >= DURATION:
                break
            arr = fr.reformat(format="bgra", src_colorspace=Colorspace.ITU709).to_ndarray()
            src = QImage(arr.data, arr.shape[1], arr.shape[0], arr.shape[1] * 4, QImage.Format.Format_RGB32)
            t1 = time.perf_counter()
            timings["decode"] += t1 - t0
            draw_frame(canvas, src, sprites, t)
            t2 = time.perf_counter()
            timings["compose"] += t2 - t1
            view = np.frombuffer(canvas.constBits(), np.uint8).reshape(OUT_H, canvas.bytesPerLine() // 4, 4)
            vf = av.VideoFrame.from_ndarray(view[:, :OUT_W], format="bgra")
            if vout.pix_fmt != "bgra":
                vf = vf.reformat(format=vout.pix_fmt, dst_colorspace=Colorspace.ITU709)
            vf.pts = n
            t3 = time.perf_counter()
            timings["convert"] += t3 - t2
            for pkt in vout.encode(vf):
                out.mux(pkt)
            t0 = time.perf_counter()
            timings["encode"] += t0 - t3
            n += 1
        for pkt in vout.encode(None):
            out.mux(pkt)

        # --- audio (przycięte do tego samego zakresu)
        if ain is not None:
            inp.seek(int(start / ain.time_base), stream=ain, backward=True)
            res = av.AudioResampler(format="fltp", layout="stereo", rate=48000)
            first = None
            written = 0
            for af in inp.decode(ain):
                if af.time + af.samples / af.sample_rate < start:
                    continue
                if af.time >= start + DURATION:
                    break
                for rf in res.resample(af):
                    if first is None:
                        first = af.time
                    rf.pts = written
                    rf.time_base = Fraction(1, 48000)
                    written += rf.samples
                    for pkt in aout.encode(rf):
                        out.mux(pkt)
            for pkt in aout.encode(None):
                out.mux(pkt)
    total = time.perf_counter() - t_total
    return {"codec": codec, "frames": n, "s": round(total, 2), "fps": round(n / total, 1),
            "MB": round(out_path.stat().st_size / 1e6, 2),
            "ms_per_frame": {k: round(1000 * v / max(n, 1), 2) for k, v in timings.items()}}


def main():
    path, out_dir = sys.argv[1], Path(sys.argv[2])
    start = float(sys.argv[3]) if len(sys.argv) > 3 else 600.0
    codecs = sys.argv[4:] or ["h264_nvenc", "h264_mf", "libx264"]
    out_dir.mkdir(parents=True, exist_ok=True)
    QApplication.instance() or QApplication([])
    results = []
    for c in codecs:
        try:
            results.append(export(path, out_dir / f"short_{c}.mp4", start, c))
        except Exception as e:  # noqa: BLE001
            results.append({"codec": c, "error": repr(e)})
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
