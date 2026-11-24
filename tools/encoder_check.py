"""Test koderów H.264 na tym komputerze (etap 10) – do uruchomienia ręcznie, np. u znajomego z kartą AMD / Intel.

Dla każdego kodera z listy Studio-HD (NVIDIA NVENC, AMD AMF, Intel Quick Sync, x264, Windows Media Foundation):
krótka próba (czy w ogóle działa), potem eksport 5 s materiału przez prawdziwy eksport programu (kompozytor,
potok, ustawienia jakości „Wysoka”), pomiar klatek na sekundę i PSNR (Y) do źródła – jak w etapie 3. Raport w
pliku tekstowym (i JSON) do odesłania.

Użycie (dane programu w katalogu tymczasowym – prawdziwa biblioteka nie jest ruszana):

    python -u tools/encoder_check.py                               # próbka 1080p60 generowana (ruch + szczegóły)
    python -u tools/encoder_check.py --media nagranie.mp4 --seconds 5 --report raport.txt
    python -u tools/encoder_check.py --only h264_amf,h264_qsv

Media Foundation działa tylko poza głównym wątkiem (COM MTA) – każdy eksport idzie w osobnym wątku.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
import threading
import time
import traceback
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"))
os.environ["STUDIOHD_NO_AUDIO"] = "1"
if "STUDIOHD_DATA" not in os.environ:          # nigdy prawdziwa biblioteka użytkownika
    os.environ["STUDIOHD_DATA"] = tempfile.mkdtemp(prefix="studiohd_enc_")

import numpy as np  # noqa: E402


def psnr_y(src: str, out: str, times: list[float], start: float = 0.0) -> float:
    """PSNR jasności (Y, BT.709) w chwilach ``times`` wyjścia (źródło: ``start + t``); klatki obu plików
    przeskalowane do rozmiaru wyjścia."""
    from studio_hd.video.decoder import VideoReader
    from studio_hd.video.media import probe
    i_src, i_out = probe(src), probe(out)
    rs, ro = VideoReader(src, i_src), VideoReader(out, i_out)
    try:
        w, h = i_out.width, i_out.height
        mse = []
        for t in times:
            a = rs.frame(start + t, w, h)[..., :3].astype(np.float64)
            b = ro.frame(t, w, h)[..., :3].astype(np.float64)
            ya = 0.0722 * a[..., 0] + 0.7152 * a[..., 1] + 0.2126 * a[..., 2]   # BGRA → Y
            yb = 0.0722 * b[..., 0] + 0.7152 * b[..., 1] + 0.2126 * b[..., 2]
            mse.append(float(np.mean((ya - yb) ** 2)))
        m = float(np.mean(mse))
        return 99.0 if m <= 1e-9 else 10 * math.log10(255 ** 2 / m)
    finally:
        rs.close()
        ro.close()


def run_in_thread(fn, *a, **kw):
    """Wynik ``fn`` wywołanej w zwykłym wątku (Media Foundation: COM MTA, nie wątek GUI)."""
    box: dict = {}

    def run():
        try:
            box["res"] = fn(*a, **kw)
        except BaseException as e:  # noqa: BLE001
            box["err"] = e
            box["tb"] = traceback.format_exc()
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join()
    if "err" in box:
        raise box["err"]
    return box["res"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--media", help="plik wideo (domyślnie generowana próbka 1080p60)")
    ap.add_argument("--seconds", type=float, default=5.0, help="długość eksportu (s)")
    ap.add_argument("--start", type=float, default=0.0, help="początek fragmentu w pliku (s)")
    ap.add_argument("--only", default="", help="kodery po przecinku, np. h264_amf,h264_qsv")
    ap.add_argument("--report", default="", help="plik raportu .txt (domyślnie encoder_check_<data>.txt)")
    ap.add_argument("--keep", action="store_true", help="zostaw wyeksportowane pliki")
    args = ap.parse_args()
    try:                                       # konsola Windows (cp1250) nie zna części znaków – raport jest w UTF-8
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication([])  # noqa: F841 – kompozytor rysuje napisy i obrazy (QPainter)
    import av
    from studio_hd.video import export as E
    from studio_hd.video import hwcheck as HW
    from studio_hd.video.timeline import MediaPool, Sequence, s_to_ticks

    work = Path(tempfile.mkdtemp(prefix="studiohd_encchk_"))
    stamp = time.strftime("%Y-%m-%d_%H-%M")
    report_path = Path(args.report or f"encoder_check_{stamp}.txt").resolve()
    lines: list[str] = []

    def say(text: str = "") -> None:
        print(text, flush=True)
        lines.append(text)

    info = HW.system_info()
    say(f"Studio-HD – test koderów H.264  ({time.strftime('%Y-%m-%d %H:%M')})")
    say(f"System: {info['os']}")
    say(f"Procesor: {info['cpu']}  ·  rdzenie: {info['cores']}  ·  RAM: {info['ram_gb']} GB")
    say(f"Karty graficzne: {', '.join(info['gpus']) or '?'}")
    say(f"PyAV {av.__version__}, libavcodec {'.'.join(map(str, av.library_versions['libavcodec']))}")

    src = args.media
    if not src:
        src = str(work / "probka_1080p60.mp4")
        say(f"Źródło: generowana próbka 1920×1080 60 kl/s, {args.seconds:g} s (ruch + szum + szachownica)")
        HW.make_sample(src, max(args.seconds, 1.0), 60, (1920, 1080))
    else:
        say(f"Źródło: {src}")
    pool = MediaPool()
    ref = pool.add(src)
    say(f"  {ref.info.summary()}")
    fps = ref.info.fps or 30
    rate = Fraction(ref.info.fps_num, ref.info.fps_den) if ref.info.fps_num else Fraction(30)
    seq = Sequence.create("encoder_check", ref.info.display_size[0], ref.info.display_size[1], rate)
    a = s_to_ticks(args.start)
    b = s_to_ticks(min(ref.info.duration, args.start + args.seconds))
    seq.insert_media(ref, 0, a, b)
    say()

    names = [n for n in args.only.split(",") if n] or [e.name for e in E.ENCODERS]
    results = []
    for name in names:
        enc = E.ENCODER_BY_NAME.get(name)
        if enc is None:
            say(f"[?] {name}: nieznany koder")
            continue
        row = {"encoder": name, "label": enc.label}
        t0 = time.perf_counter()
        ok = run_in_thread(E._try_encoder, name)
        row["probe_ok"], row["probe_s"] = ok, round(time.perf_counter() - t0, 2)
        if not ok:
            say(f"[–] {enc.label} ({name}): niedostępny na tym komputerze (próba 640×360 nie przeszła)")
            results.append(row)
            continue
        out = work / f"{name}.mp4"
        job = E.ExportJob(seq, pool, str(out), quality="high", encoder=name, direct=True)
        try:
            res = run_in_thread(E.export_sequence, job)
        except Exception as e:  # noqa: BLE001
            row["error"] = f"{type(e).__name__}: {e}"
            say(f"[✗] {enc.label} ({name}): próba przeszła, ale eksport się nie udał – {row['error']}")
            results.append(row)
            continue
        dur = res.duration
        n = max(3, min(12, int(dur * 2)))
        times = [min(dur - 1 / fps, (k + 0.5) * dur / n) for k in range(n)]
        try:
            p = psnr_y(src, res.path, times, args.start)
        except Exception as e:  # noqa: BLE001
            p = float("nan")
            row["psnr_error"] = str(e)
        row.update({"fps": round(res.frames / res.seconds, 1), "speed_x": round(dur / res.seconds, 2),
                    "frames": res.frames, "size_mb": round(res.size / 1e6, 2),
                    "mbps": round(res.size * 8 / dur / 1e6, 2), "psnr_y": round(p, 2), "stats_ms": res.stats})
        say(f"[✓] {enc.label} ({name}): {row['fps']} kl/s ({row['speed_x']}× czasu filmu), "
            f"{row['size_mb']} MB ({row['mbps']} Mb/s), PSNR Y {row['psnr_y']} dB")
        if not args.keep:
            Path(res.path).unlink(missing_ok=True)
        results.append(row)

    say()
    good = [r for r in results if r.get("fps")]
    say("Podsumowanie: " + (", ".join(f"{r['label']} {r['fps']} kl/s / {r['psnr_y']} dB" for r in good)
                            if good else "żaden koder nie zadziałał"))
    say("PSNR Y ≥ 40 dB – obraz praktycznie jak źródło; 35–40 dB – dobry; < 33 dB – widoczne straty.")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report_path.with_suffix(".json").write_text(json.dumps({"system": info, "source": ref.info.summary(),
                                                            "results": results}, ensure_ascii=False, indent=2),
                                                encoding="utf-8")
    print(f"\nRaport: {report_path}", flush=True)
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
