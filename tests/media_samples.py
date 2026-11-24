"""Generowanie małych plików wideo/audio do testów (PyAV, bez plików w repozytorium)."""
from __future__ import annotations

import wave
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

COLORS = [(220, 30, 30), (30, 60, 220), (30, 200, 60)]   # kolejne sekundy: czerwony, niebieski, zielony


def make_video(path: Path, seconds: float = 2.0, fps: int = 30, size=(320, 180),
               audio: list[tuple[str, float, float]] | None = None) -> Path:
    """MP4 (MPEG-4 Part 2) z kolorowymi sekundami i ścieżkami audio [(tytuł, częstotliwość, głośność), …]."""
    audio = [("Gra", 440.0, 0.5), ("Mikrofon", 880.0, 0.05)] if audio is None else audio
    w, h = size
    with av.open(str(path), "w") as out:
        vs = out.add_stream("mpeg4", rate=fps)
        vs.width, vs.height, vs.pix_fmt = w, h, "yuv420p"
        vs.codec_context.colorspace = 1   # BT.709
        vs.options = {"qscale": "3", "g": str(fps)}
        astreams = []
        for title, _f, _v in audio:
            a = out.add_stream("aac", rate=48000)
            a.layout = "stereo"
            a.metadata["title"] = title
            astreams.append(a)
        n = int(seconds * fps)
        for i in range(n):
            arr = np.zeros((h, w, 3), np.uint8)
            arr[:] = COLORS[int(i / fps) % len(COLORS)]
            fr = av.VideoFrame.from_ndarray(arr, format="rgb24").reformat(format="yuv420p",
                                                                         dst_colorspace="ITU709")
            fr.pts = i
            for pkt in vs.encode(fr):
                out.mux(pkt)
        for pkt in vs.encode(None):
            out.mux(pkt)
        for (title, freq, vol), a in zip(audio, astreams):
            total = int(seconds * 48000)
            pos = 0
            while pos < total:
                k = min(1024, total - pos)
                t = (np.arange(k) + pos) / 48000
                s = (vol * np.sin(2 * np.pi * freq * t)).astype(np.float32)
                af = av.AudioFrame.from_ndarray(np.stack([s, s]), format="fltp", layout="stereo")
                af.sample_rate = 48000
                af.pts = pos
                af.time_base = Fraction(1, 48000)
                pos += k
                for pkt in a.encode(af):
                    out.mux(pkt)
            for pkt in a.encode(None):
                out.mux(pkt)
    return path


def make_wav(path: Path, seconds: float, freq: float = 440.0, vol: float = 0.5) -> Path:
    t = np.arange(int(seconds * 48000)) / 48000
    data = (vol * np.sin(2 * np.pi * freq * t) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wv:
        wv.setnchannels(1)
        wv.setsampwidth(2)
        wv.setframerate(48000)
        wv.writeframes(data.tobytes())
    return path
