"""Pliki podglądowe (proxy) – lżejsze kopie nagrań używane tylko w podglądzie (etap 10).

Proxy to H.264 960×540 (koder sprzętowy, gdy jest; inaczej x264 „ultrafast”), klatka kluczowa co 1 s (szybkie
przewijanie), bez B-klatek i **bez dźwięku** (mikser zawsze czyta oryginał). Czasy klatek są przepisane z
oryginału (także VFR), proporcje zachowane – kadry ``crop``/``rect`` (ułamki źródła) działają bez zmian, a
czytnik proxy dostaje ``MediaInfo`` oryginału z podmienionym rozmiarem (obrót, fps, długość – jak w oryginale).

Plik w ``cache/proxy`` – nazwa = sygnatura oryginału + ustawienia, więc proxy nie trafia do projektu: po otwarciu
projektu wystarczy go odszukać (``attach_existing``). Eksport zawsze używa oryginału. Cache ma limit (domyślnie
20 GB); sprzątanie usuwa najdawniej używane pliki (czas modyfikacji = ostatnie użycie, ``touch``).
"""
from __future__ import annotations

import dataclasses
import json
import os
import threading
import time
from fractions import Fraction
from pathlib import Path

from studio_hd.paths import sub_dir

PROXY_W, PROXY_H = 960, 540
GOP_S = 1.0
VERSION = 1
DEFAULT_LIMIT_GB = 20
MODES = ("auto", "always", "never")
MODE_LABELS = {"auto": "Automatycznie", "always": "Zawsze", "never": "Nigdy"}
HEAVY_GOP_S = 5.0               # klatki kluczowe rzadziej niż co tyle sekund → wolny skok w podglądzie
GOP_SCAN_S = 20.0               # ile sekund pliku przeglądamy (same pakiety, bez dekodowania)

_lock = threading.Lock()


def proxy_dir() -> Path:
    return sub_dir("cache/proxy")


# ---------------------------------------------------------------- rozmiar, ścieżka, informacje
def proxy_size(info) -> tuple[int, int]:
    """Rozmiar proxy (jak zapisany obraz, przed obrotem): mieści się w 960×540 (pion: 540×960), parzysty."""
    w, h = int(info.width or 0), int(info.height or 0)
    if w <= 0 or h <= 0:
        return 0, 0
    s = min(1.0, PROXY_W / max(w, h), PROXY_H / min(w, h))
    return max(2, int(round(w * s / 2)) * 2), max(2, int(round(h * s / 2)) * 2)


def proxy_path(ref) -> Path:
    pw, ph = proxy_size(ref.info)
    return proxy_dir() / f"{ref.signature}_{pw}x{ph}_g{GOP_S:g}_v{VERSION}.mp4"


def find(ref) -> Path | None:
    p = proxy_path(ref)
    return p if p.is_file() else None


def proxy_info(ref, path: str | Path):
    """``MediaInfo`` czytnika proxy: oryginał (fps, długość, obrót, VFR) z rozmiarem i kodekiem proxy."""
    pw, ph = proxy_size(ref.info)
    return dataclasses.replace(ref.info, path=str(path), width=pw, height=ph, video_codec="h264",
                               pix_fmt="yuv420p", color_space="bt709", audio=[])


def attach(ref, path: str | Path | None) -> None:
    """Przypina proxy do medium (``None`` – odpina). Użycie odświeża czas pliku (sprzątanie LRU)."""
    if path is None:
        ref.proxy, ref.proxy_info = "", None
        return
    ref.proxy, ref.proxy_info = str(path), proxy_info(ref, path)
    touch(path)


def attach_existing(pool) -> list:
    """Media projektu, dla których proxy jest już w cache – przypięte. Zwraca te media."""
    out = []
    for ref in pool:
        if not ref.info.has_video or ref.missing:
            continue
        p = find(ref)
        if p is not None:
            attach(ref, p)
            out.append(ref)
    return out


def touch(path: str | Path) -> None:
    try:
        os.utime(path, None)
    except OSError:
        pass


# ---------------------------------------------------------------- czy potrzebne
def keyframe_interval(path: str | Path, scan_s: float = GOP_SCAN_S) -> float:
    """Najdłuższy odstęp (s) między klatkami kluczowymi w pierwszych ``scan_s`` sekundach (same pakiety).

    Jedna klatka kluczowa w całym oknie = odstęp co najmniej długości okna."""
    from studio_hd.video.media import _open
    keys: list[float] = []
    last = 0.0
    with _open(path) as c:
        vs = next((s for s in c.streams.video if not (s.disposition & 1024)), None)
        if vs is None:
            return 0.0
        tb = vs.time_base or Fraction(1, 1000)
        t0 = float(vs.start_time * tb) if vs.start_time is not None else 0.0
        for pkt in c.demux(vs):
            if pkt.pts is None:
                continue
            t = float(pkt.pts * tb) - t0
            last = max(last, t)
            if pkt.is_keyframe:
                keys.append(t)
            if t > scan_s:
                break
    if not keys:
        return last
    gaps = [b - a for a, b in zip(keys, keys[1:])]
    gaps.append(last - keys[-1])                 # ogon po ostatniej klatce kluczowej (plik krótszy niż okno – też)
    return max(gaps) if gaps else 0.0


def cached_gop(ref) -> float:
    """``keyframe_interval`` z pamięcią w cache mediów (klucz = sygnatura)."""
    from studio_hd.video.media import MediaCache
    f = MediaCache(ref.signature).dir / "gop.json"
    try:
        return float(json.loads(f.read_text(encoding="utf-8"))["gop"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    g = keyframe_interval(ref.path)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"gop": g}), encoding="utf-8")
    except OSError:
        pass
    return g


def heavy_reason(info, gop: float | None = None, slow_pc: bool = False) -> str:
    """Powód, dla którego plik warto oglądać przez proxy (pusty = nie trzeba)."""
    if not info.has_video:
        return ""
    w, h = int(info.width or 0), int(info.height or 0)
    big = max(w, h) > 2560 or min(w, h) > 1440
    if big:
        return "4K"
    codec = (info.video_codec or "").lower()
    pix = (info.pix_fmt or "").lower()
    if codec in ("hevc", "h265", "av1", "vp9") and any(b in pix for b in ("10", "12")):
        return "HEVC/AV1 10-bit"
    if gop is not None and gop > HEAVY_GOP_S:
        return "rzadkie klatki kluczowe"
    if slow_pc and w * h > PROXY_W * PROXY_H:
        return "słaby komputer"
    return ""


def wanted(ref, mode: str, slow_pc: bool = False, gop: float | None = None) -> str:
    """Powód utworzenia proxy w trybie ``mode`` (auto/always/never) albo pusty tekst."""
    info = ref.info
    if mode == "never" or not info.has_video or ref.missing:
        return ""
    pw, ph = proxy_size(info)
    if pw * ph >= int(info.width) * int(info.height):    # plik już nie większy od proxy
        if mode != "always" or gop is None or gop <= 2 * GOP_S:
            return ""
    if mode == "always":
        return "zawsze"
    return heavy_reason(info, gop, slow_pc)


# ---------------------------------------------------------------- tworzenie
def _encoder_order() -> list[str]:
    from studio_hd.video import export as E
    avail = E.available_encoders()
    bad = E.failed_encoders()
    hw = [n for n in ("h264_nvenc", "h264_amf", "h264_qsv") if n in avail and n not in bad]
    return hw + ["libx264"]


def _options(name: str, fps: float) -> dict[str, str]:
    g = str(max(1, int(round(GOP_S * (fps or 30)))))
    return {
        "h264_nvenc": {"preset": "p1", "rc": "constqp", "qp": "28", "bf": "0", "g": g},
        "h264_amf": {"usage": "transcoding", "quality": "speed", "rc": "cqp", "qp_i": "26", "qp_p": "28", "g": g},
        "h264_qsv": {"preset": "veryfast", "global_quality": "28", "look_ahead": "0", "bf": "0", "g": g},
        "libx264": {"preset": "ultrafast", "tune": "fastdecode", "crf": "26", "bf": "0", "g": g},
    }[name]


def build(ref, progress=None, cancel: threading.Event | None = None, encoder: str | None = None) -> Path:
    """Tworzy proxy medium (wołać w wątku tła). ``progress(ułamek)``; anulowanie – ``InterruptedError``.

    Koder sprzętowy, który zawiedzie, jest zamieniany na x264 (plik zaczyna się od nowa)."""
    from studio_hd.video import export as E
    order = [encoder] if encoder else _encoder_order()
    last_err: Exception | None = None
    for name in order:
        try:
            return _build(ref, name, progress, cancel)
        except E.EncoderError as e:
            last_err = e
            continue
    raise E.ExportError(f"Nie udało się utworzyć pliku podglądowego: {last_err}")


def _build(ref, enc_name: str, progress, cancel) -> Path:
    import av
    from av.video.reformatter import Colorspace

    from studio_hd.video import export as E
    from studio_hd.video.media import MediaError, _colorspace_enum, _open
    info = ref.info
    pw, ph = proxy_size(info)
    if not pw:
        raise MediaError("Plik nie zawiera obrazu")
    final = proxy_path(ref)
    part = final.with_name(final.stem + ".part.mp4")
    fps = info.fps or 30.0
    pix = "yuv420p" if enc_name == "libx264" else "nv12"
    cs = _colorspace_enum(info.color_space)
    last_report = 0.0
    try:
        with _open(ref.path) as src:
            vs_in = next(s for s in src.streams.video if not (s.disposition & 1024))
            vs_in.thread_type = "AUTO"
            tb_in = vs_in.time_base or Fraction(1, 90000)
            offset = float(vs_in.start_time * tb_in) if vs_in.start_time is not None else 0.0
            tb = tb_in if tb_in.denominator >= 1000 else Fraction(1, 90000)
            half = 0.5 / fps
            with av.open(str(part), "w", format="mp4") as out:
                try:
                    vs = out.add_stream(enc_name, rate=Fraction(info.fps_num or 30, info.fps_den or 1),
                                        options=_options(enc_name, fps))
                    vs.width, vs.height, vs.pix_fmt = pw, ph, pix
                    cc = vs.codec_context
                    cc.color_primaries, cc.color_trc, cc.colorspace, cc.color_range = 1, 1, 1, 1
                    cc.time_base = tb
                    vs.time_base = tb
                except Exception as e:  # noqa: BLE001
                    raise E.EncoderError(str(e)) from e
                prev = -1
                for fr in src.decode(vs_in):
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError()
                    t = (fr.time - offset) if fr.time is not None else (prev + 1) * float(tb)
                    if t < -half:
                        continue
                    pts = max(0, int(round(t / tb)))
                    if pts <= prev:
                        pts = prev + 1
                    prev = pts
                    vf = fr.reformat(width=pw, height=ph, format=pix, src_colorspace=cs,
                                     dst_colorspace=Colorspace.ITU709, interpolation="BILINEAR")
                    vf.pts, vf.time_base, vf.pict_type = pts, tb, 0
                    for pkt in E._encode(vs, vf):
                        out.mux(pkt)
                    now = time.perf_counter()
                    if progress is not None and now - last_report > 0.25:
                        last_report = now
                        progress(min(0.999, max(0.0, t / max(0.001, info.duration))))
                for pkt in E._encode(vs, None):
                    out.mux(pkt)
        with _lock:
            if final.exists():
                final.unlink()
            part.replace(final)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    if progress is not None:
        progress(1.0)
    return final


# ---------------------------------------------------------------- cache
def cache_files() -> list[Path]:
    return [p for p in proxy_dir().glob("*.mp4") if not p.name.endswith(".part.mp4")]


def cache_size() -> int:
    total = 0
    for p in cache_files():
        try:
            total += p.stat().st_size
        except OSError:
            pass
    return total


def cleanup(limit_bytes: int, keep: set | None = None) -> list[Path]:
    """Usuwa najdawniej używane proxy, aż cache zmieści się w limicie. ``keep`` – ścieżki w użyciu (zostają).

    Plik otwarty przez czytnik (Windows nie pozwala usunąć) jest pomijany."""
    keep = {str(Path(k)).lower() for k in (keep or ())}
    files = []
    for p in cache_files():
        try:
            st = p.stat()
        except OSError:
            continue
        files.append((st.st_mtime, st.st_size, p))
    total = sum(s for _m, s, _p in files)
    removed: list[Path] = []
    with _lock:
        for _m, size, p in sorted(files, key=lambda x: x[0]):
            if total <= limit_bytes:
                break
            if str(p).lower() in keep:
                continue
            try:
                p.unlink()
            except OSError:
                continue
            total -= size
            removed.append(p)
    return removed


def clear() -> tuple[int, int]:
    """Usuwa wszystkie proxy. Zwraca (usunięte, pominięte – w użyciu)."""
    done = skipped = 0
    with _lock:
        for p in list(proxy_dir().glob("*.mp4")):
            try:
                p.unlink()
                done += 1
            except OSError:
                skipped += 1
    return done, skipped


def limit_bytes(gb: float) -> int:
    return int(max(0.5, float(gb)) * 1024 ** 3)
