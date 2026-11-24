"""Etap 0: koszt złożenia klatki 1080×1920 (szablon „kamerka u góry / gra na dole”) z nakładkami Studio-HD.

Użycie: python spikes/stage0/bench_composite.py <plik.mp4> [liczba_nakładek]
Mierzy kilka wariantów: nakładki statyczne (cache), nakładki animowane (render co klatkę), podgląd w ½.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import av  # noqa: E402
from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

OUT_W, OUT_H = 1080, 1920
FACECAM_SRC = QRectF(0, 0, 640, 360)          # przykładowy kadr kamerki w nagraniu 1920×1080
GAME_SRC = QRectF(420, 0, 1080, 1080 * 1080 / 1260)  # środek gry przycięty do proporcji slotu
FACECAM_DST = QRectF(0, 0, OUT_W, 608)
GAME_DST = QRectF(0, 608, OUT_W, OUT_H - 608)


def overlay_items(n: int) -> list[dict]:
    """Nakładki typowe dla Shortsa: tytuły z obrysem/cieniem/poświatą, kształty, belki."""
    items = []
    for i in range(n):
        kind = i % 3
        y = 80 + (i * 140) % 1700
        if kind == 0:
            items.append({"type": "text", "x": 60, "y": y, "w": 960, "h": 160, "z": i, "props": {
                "text": f"NAJLEPSZY [MOMENT] #{i}", "font_size": 88, "outline1_width": 10.0,
                "outline2_width": 6.0, "shadow": True, "glow": i % 2 == 0, "box_width": 960.0}})
        elif kind == 1:
            items.append({"type": "shape", "x": 40, "y": y, "w": 1000, "h": 120, "z": i, "props": {
                "kind": "rect", "radius": 24, "fill_type": "linear", "stroke_width": 4, "shadow": True,
                "opacity": 85}})
        else:
            items.append({"type": "shape", "x": 800, "y": y, "w": 200, "h": 200, "z": i, "props": {
                "kind": "star", "fill": "#ffd400", "stroke_width": 6, "glow": True}})
    return items


def frame_to_qimage(frame) -> QImage:
    arr = frame.to_ndarray(format="rgb24")
    h, w, _ = arr.shape
    img = QImage(arr.data, w, h, 3 * w, QImage.Format.Format_RGB888)
    img._keep = arr  # bufor musi żyć tak długo jak QImage
    return img


def compose(src: QImage, overlay: QImage | None, scene=None, scale: float = 1.0) -> QImage:
    out = QImage(int(OUT_W * scale), int(OUT_H * scale), QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.scale(scale, scale)
    p.drawImage(FACECAM_DST, src, FACECAM_SRC)
    p.drawImage(GAME_DST, src, GAME_SRC)
    if overlay is not None:
        p.resetTransform()
        p.drawImage(0, 0, overlay)
    elif scene is not None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        scene.render(p, QRectF(0, 0, OUT_W, OUT_H), scene.artboard_rect())
    p.end()
    return out


def decoded_frames(path: str, n: int):
    with av.open(path) as c:
        s = c.streams.video[0]
        s.thread_type = "AUTO"
        c.seek(int(600 / s.time_base), stream=s)
        out = []
        for fr in c.decode(s):
            out.append(frame_to_qimage(fr))
            if len(out) >= n:
                break
    return out


def bench(label, frames, fn) -> dict:
    t0 = time.perf_counter()
    for i, f in enumerate(frames):
        fn(i, f)
    dt = time.perf_counter() - t0
    return {"case": label, "ms_per_frame": round(1000 * dt / len(frames), 2), "fps": round(len(frames) / dt, 1)}


def main():
    path = sys.argv[1]
    n_over = int(sys.argv[2]) if len(sys.argv) > 2 else 12
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from studio_hd.canvas.scene import ArtboardScene

    scene = ArtboardScene({"w": OUT_W, "h": OUT_H, "format": "custom", "bg_transparent": True,
                           "items": overlay_items(n_over)})
    scene.show_sections = False
    scene.exporting = True
    frames = decoded_frames(path, 120)
    res = {"overlays": n_over, "frames": len(frames)}

    cached = scene.render_image(1.0, transparent=True)
    cached_half = scene.render_image(0.5, transparent=True)
    results = [
        bench("tylko wideo (2 kadry)", frames, lambda i, f: compose(f, None)),
        bench("wideo + nakładki statyczne (cache)", frames, lambda i, f: compose(f, cached)),
        bench("wideo + nakładki renderowane co klatkę", frames, lambda i, f: compose(f, None, scene)),
    ]

    items = scene.design_items()

    def animated(i, f):
        for k, it in enumerate(items):
            it.setPos(it.pos().x() + (1 if i % 2 else -1), it.pos().y())
            it.setOpacity(0.5 + 0.5 * ((i + k) % 30) / 30)
        compose(f, None, scene)

    results.append(bench("wideo + nakładki animowane (pozycja/krycie)", frames, animated))

    # Cache per element: każdy element renderowany raz do obrazu (z cieniem/poświatą),
    # animacja pozycji/skali/obrotu/krycia to tylko transformacja przy rysowaniu.
    from PySide6.QtWidgets import QStyleOptionGraphicsItem
    sprites = []
    for it in items:
        br = it.boundingRect()
        img = QImage(int(br.width()) + 2, int(br.height()) + 2, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.translate(-br.topLeft())
        it.paint(p, QStyleOptionGraphicsItem(), None)
        p.end()
        sprites.append((it, br.topLeft(), img))

    def sprite_anim(i, f, scale=1.0):
        out = compose(f, None, scale=scale)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for k, (it, tl, img) in enumerate(sprites):
            t = it.sceneTransform()
            t.translate(((i % 60) - 30) * 0.5, 0)
            t.scale(1 + 0.002 * (i % 30), 1 + 0.002 * (i % 30))
            p.setTransform(t)
            p.scale(scale, scale) if scale != 1.0 else None
            p.setOpacity(it.opacity() * (0.5 + 0.5 * ((i + k) % 30) / 30))
            p.drawImage(tl, img)
        p.end()

    results.append(bench("wideo + nakładki animowane, cache per element", frames, sprite_anim))
    results.append(bench("podgląd ½ + nakładki statyczne", frames, lambda i, f: compose(f, cached_half, scale=0.5)))
    results.append(bench("podgląd ½ + nakładki animowane", frames, lambda i, f: compose(f, None, scene, 0.5)))

    t0 = time.perf_counter()
    for _ in range(10):
        scene.render_image(1.0, transparent=True)
    res["render_nakladek_do_obrazu_ms"] = round(100 * (time.perf_counter() - t0), 2)
    res["wyniki"] = results
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
