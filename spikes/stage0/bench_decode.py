"""Etap 0: szybkość dekodowania i przewijania nagrań OBS.

Użycie: python spikes/stage0/bench_decode.py <plik.mp4>
Wypisuje JSON z wynikami (dekodowanie sekwencyjne, przewijanie do dokładnej klatki, pipe z ffmpeg.exe).
"""
from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
import time

import av
import numpy as np

SEQ_FRAMES = 600  # 10 s przy 60 fps


def seq_decode(path: str, fmt: str | None, hwaccel: str | None = None, threads: str = "AUTO") -> dict:
    kw = {}
    if hwaccel:
        from av.codec.hwaccel import HWAccel
        kw["hwaccel"] = HWAccel(device_type=hwaccel, allow_software_fallback=False)
    with av.open(path, **kw) as c:
        s = c.streams.video[0]
        s.thread_type = threads
        c.seek(int(600 / s.time_base), stream=s)  # od 10. minuty
        n = 0
        t0 = time.perf_counter()
        for fr in c.decode(s):
            if fmt:
                fr.to_ndarray(format=fmt)
            n += 1
            if n >= SEQ_FRAMES:
                break
        dt = time.perf_counter() - t0
    return {"frames": n, "fps": round(n / dt, 1)}


def exact_seek(path: str, n: int = 20, seed: int = 1) -> dict:
    """Skok do dokładnej klatki: seek do klatki kluczowej + dekodowanie do celu."""
    rnd = random.Random(seed)
    times = []
    with av.open(path) as c:
        s = c.streams.video[0]
        s.thread_type = "AUTO"
        dur = float(c.duration / av.time_base)
        for _ in range(n):
            target = rnd.uniform(5, dur - 5)
            t0 = time.perf_counter()
            c.seek(int(target / s.time_base), stream=s, backward=True)
            for fr in c.decode(s):
                if fr.time is not None and fr.time >= target - 1 / 120:
                    fr.to_ndarray(format="rgb24")
                    break
            times.append(time.perf_counter() - t0)
    times.sort()
    return {"n": n, "median_ms": round(1000 * times[n // 2]), "p90_ms": round(1000 * times[int(n * 0.9)]),
            "max_ms": round(1000 * times[-1])}


def ffmpeg_pipe(path: str) -> dict | None:
    exe = shutil.which("ffmpeg")
    if not exe:
        return None
    w, h = 1920, 1080
    cmd = [exe, "-v", "error", "-ss", "600", "-i", path, "-frames:v", str(SEQ_FRAMES), "-f", "rawvideo",
           "-pix_fmt", "rgb24", "-"]
    t0 = time.perf_counter()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = 0
    size = w * h * 3
    while True:
        buf = p.stdout.read(size)
        if len(buf) < size:
            break
        np.frombuffer(buf, np.uint8)
        n += 1
    p.wait()
    dt = time.perf_counter() - t0
    return {"frames": n, "fps": round(n / dt, 1)}


def main():
    path = sys.argv[1]
    res = {"file": path}
    res["pyav_sw_decode_only"] = seq_decode(path, None)
    res["pyav_sw_rgb24"] = seq_decode(path, "rgb24")
    res["pyav_sw_rgb24_1thread"] = seq_decode(path, "rgb24", threads="SLICE")
    for hw in ("cuda", "d3d11va"):
        try:
            res[f"pyav_{hw}_rgb24"] = seq_decode(path, "rgb24", hwaccel=hw)
        except Exception as e:  # noqa: BLE001
            res[f"pyav_{hw}_rgb24"] = f"błąd: {e}"
    res["exact_seek"] = exact_seek(path)
    res["ffmpeg_pipe_rgb24"] = ffmpeg_pipe(path)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
