"""Ocena sprzętu (etap 10): czy ten komputer nadąży z podglądem nagrań 1080p60.

Krótki pomiar w tle przy pierwszym otwarciu Trybu Wideo: dekodowanie 2 s wygenerowanej próbki 1080p60 H.264
(z konwersją do podglądu ½, jak w odtwarzaczu), złożenie 30 klatek w ½ (obraz + kamerka + napis), liczba rdzeni,
pamięć, karty graficzne i działające kodery. Wynik (słownik JSON) zapisuje interfejs w ustawieniach – na jego
podstawie domyślna jakość podglądu i automatyczne pliki podglądowe (proxy).
"""
from __future__ import annotations

import os
import platform
import tempfile
import threading
import time
from fractions import Fraction
from pathlib import Path

import numpy as np

VERSION = 1                     # zmiana sposobu pomiaru = nowa ocena przy następnym otwarciu
SAMPLE_SIZE = (1920, 1080)
SAMPLE_FPS = 60
SAMPLE_S = 2.0
COMPOSE_FRAMES = 30
RATINGS = ("good", "ok", "slow")
RATING_LABELS = {"good": "Szybki", "ok": "Wystarczający", "slow": "Słaby"}


# ---------------------------------------------------------------- informacje o systemie
def ram_gb() -> float:
    """Pamięć RAM w GB (Windows: GlobalMemoryStatusEx; inne – sysconf)."""
    try:
        if os.name == "nt":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return round(st.ullTotalPhys / 1024 ** 3, 1)
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3, 1)
    except (OSError, ValueError, AttributeError):
        return 0.0


def gpu_names() -> list[str]:
    """Nazwy kart graficznych (Windows: EnumDisplayDevices – bez WMI, natychmiast)."""
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32),
                        ("DeviceString", wintypes.WCHAR * 128), ("StateFlags", wintypes.DWORD),
                        ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]
        names: list[str] = []
        i = 0
        while i < 16:
            dd = DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(dd)
            if not ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
                break
            n = dd.DeviceString.strip()
            if n and n not in names:
                names.append(n)
            i += 1
        return names
    except (OSError, AttributeError):
        return []


def cpu_name() -> str:
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    return platform.processor() or platform.machine()


def system_info() -> dict:
    return {"cpu": cpu_name(), "cores": os.cpu_count() or 1, "ram_gb": ram_gb(), "gpus": gpu_names(),
            "os": platform.platform()}


# ---------------------------------------------------------------- próbka i pomiar
def make_sample(path: str | Path, seconds: float = SAMPLE_S, fps: int = SAMPLE_FPS,
                size: tuple[int, int] = SAMPLE_SIZE) -> Path:
    """Próbka H.264 (x264, jak nagrania z gier: ruch i szczegóły) – gdy x264 nie ma w buildzie, MPEG-4."""
    import av
    w, h = size
    path = Path(path)
    yy, xx = np.mgrid[0:h, 0:w]
    base = np.stack([(xx * 255 // max(1, w - 1)), (yy * 255 // max(1, h - 1)),
                     ((xx // 16 + yy // 16) % 2) * 120 + 60], axis=-1).astype(np.uint8)
    rng = np.random.default_rng(7)
    noise = rng.integers(0, 40, (h, w, 1), dtype=np.uint8)
    try:
        codec, opts = "libx264", {"preset": "veryfast", "crf": "20", "g": str(4 * fps)}
        av.codec.Codec(codec, "w")
    except Exception:  # noqa: BLE001
        codec, opts = "mpeg4", {"qscale": "3", "g": str(4 * fps)}
    with av.open(str(path), "w", format="mp4") as out:
        vs = out.add_stream(codec, rate=fps, options=opts)
        vs.width, vs.height, vs.pix_fmt = w, h, "yuv420p"
        vs.codec_context.colorspace = 1
        n = max(1, int(seconds * fps))
        for i in range(n):
            arr = np.roll(base, i * 12, axis=1) + noise
            bx = int((w - w // 5) * (0.5 + 0.5 * np.sin(i / 9)))
            arr[h // 3:h // 3 + h // 5, bx:bx + w // 5] = (230, 40, 40)
            fr = av.VideoFrame.from_ndarray(arr, format="rgb24").reformat(format="yuv420p", dst_colorspace="ITU709")
            fr.pts = i
            for pkt in vs.encode(fr):
                out.mux(pkt)
        for pkt in vs.encode(None):
            out.mux(pkt)
    return path


def measure_decode(path: str | Path, info=None, scale: float = 0.5) -> float:
    """Klatki na sekundę: dekodowanie po kolei + konwersja do podglądu (BGRA w ``scale``), jak w odtwarzaczu."""
    from studio_hd.video.decoder import VideoReader
    from studio_hd.video.media import probe
    info = info or probe(path)
    r = VideoReader(path, info)
    try:
        w = max(8, int(round(info.width * scale / 8)) * 8)
        h = max(2, int(round(info.height * scale / 2)) * 2)
        n = max(1, int(info.duration * (info.fps or 30)) - 1)
        r.frame(0.0, w, h)                                   # otwarcie dekodera poza pomiarem
        t0 = time.perf_counter()
        for i in range(1, n):
            r.frame(i / (info.fps or 30), w, h)
        el = time.perf_counter() - t0
        return (n - 1) / el if el > 0 else 0.0
    finally:
        r.close()


def measure_compose(path: str | Path, info=None, frames: int = COMPOSE_FRAMES, scale: float = 0.5) -> float:
    """Średni czas (ms) złożenia klatki w ``scale``: nagranie na cały kadr + kamerka w rogu + napis."""
    from studio_hd.video.compositor import Compositor
    from studio_hd.video.elements import text_element
    from studio_hd.video.media import probe
    from studio_hd.video.timeline import MediaPool, Sequence, frame_ticks, s_to_ticks
    info = info or probe(path)
    pool = MediaPool()
    ref = pool.add(path, info)
    seq = Sequence.create("hwcheck", 1920, 1080, Fraction(info.fps_num or 30, info.fps_den or 1))
    seq.insert_media(ref, 0)
    for c in seq.insert_media(ref, 0, audio=False):         # druga ścieżka wideo = kamerka w rogu
        c.props.update({"rect": [1400, 60, 480, 270], "mask": "rounded", "radius": 24})
    seq.insert_element(text_element("Studio-HD"), 0, s_to_ticks(info.duration))
    comp = Compositor(pool)
    try:
        ft = frame_ticks(seq.fps)
        comp.render(seq, 0, scale)
        t0 = time.perf_counter()
        n = max(1, min(frames, int(info.duration * (info.fps or 30)) - 2))
        for i in range(1, n + 1):
            comp.render(seq, i * ft, scale)
        return 1000 * (time.perf_counter() - t0) / n
    finally:
        comp.close()


def rate(decode_fps: float, compose_ms: float, cores: int, ram: float) -> str:
    """Ocena: ile razy szybciej niż potrzeba do płynnego podglądu 60 kl/s (dekodowanie i składanie)."""
    compose_fps = 1000.0 / compose_ms if compose_ms > 0 else 999.0
    factor = min(decode_fps, compose_fps) / 60.0
    # zapas ×1,4 – płynnie także z przejściami; ×0,8 – podgląd ½ z rzadkim pomijaniem klatek
    r = "good" if factor >= 1.4 else "ok" if factor >= 0.8 else "slow"
    if r == "good" and (cores < 4 or (0 < ram < 7.5)):
        r = "ok"
    return r


def assess(decode_fps: float, compose_ms: float, cores: int, ram: float, encoders: list[str]) -> dict:
    r = rate(decode_fps, compose_ms, cores, ram)
    return {"rating": r, "preview_scale": 0.25 if r == "slow" else 0.5, "proxy": r == "slow",
            "hw_encoder": any(e in ("h264_nvenc", "h264_amf", "h264_qsv") for e in encoders)}


def measure(progress=None, cancel: threading.Event | None = None, size: tuple[int, int] = SAMPLE_SIZE,
            seconds: float = SAMPLE_S, fps: int = SAMPLE_FPS, encoders: bool = True) -> dict:
    """Pełna ocena (kilka sekund; wołać w wątku tła). ``progress(tekst, ułamek)``."""
    from studio_hd.video import export as E
    from studio_hd.video.media import probe

    def step(text: str, frac: float) -> None:
        if cancel is not None and cancel.is_set():
            raise InterruptedError()
        if progress is not None:
            progress(text, frac)

    t_begin = time.perf_counter()
    info = system_info()
    step("Przygotowanie próbki…", 0.05)
    fd, tmp = tempfile.mkstemp(suffix=".mp4", prefix="studiohd_hw_")
    os.close(fd)
    try:
        make_sample(tmp, seconds, fps, size)
        sinfo = probe(tmp)
        step("Pomiar dekodowania…", 0.35)
        dec = measure_decode(tmp, sinfo)
        step("Pomiar składania klatek…", 0.65)
        comp_ms = measure_compose(tmp, sinfo)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    step("Kodery…", 0.9)
    encs = E.available_encoders() if encoders else []
    res = {"version": VERSION, "when": time.strftime("%Y-%m-%d %H:%M"), **info,
           "decode_fps": round(dec, 1), "compose_ms": round(comp_ms, 2), "encoders": encs,
           "sample": f"{size[0]}×{size[1]} {fps} kl/s", "seconds": round(time.perf_counter() - t_begin, 2)}
    res.update(assess(dec, comp_ms, int(info["cores"]), float(info["ram_gb"]), encs))
    step("Gotowe", 1.0)
    return res


def summary(res: dict | None) -> str:
    """Opis wyniku dla Ustawień (bez żargonu, liczby w nawiasie)."""
    from studio_hd.i18n import tr
    if not res:
        return tr("Jeszcze nie oceniono – ocena ruszy przy pierwszym otwarciu Trybu Wideo.")
    from studio_hd.video import export as E
    label = tr(RATING_LABELS.get(res.get("rating", ""), "?"))
    encs = ", ".join(tr(E.ENCODER_BY_NAME[n].label) for n in res.get("encoders", []) if n in E.ENCODER_BY_NAME)
    txt = tr("{label} – dekodowanie 1080p60: {dec} kl/s, składanie klatki: {ms} ms; {cores} rdzeni, {ram} GB RAM.").format(
        label=label, dec=f"{res.get('decode_fps', 0):.0f}", ms=f"{res.get('compose_ms', 0):.1f}".replace(".", ","),
        cores=res.get("cores", "?"), ram=f"{res.get('ram_gb', 0):g}".replace(".", ","))
    if encs:
        txt += " " + tr("Kodery: {list}.").format(list=encs)
    if res.get("when"):
        txt += " " + tr("Ocena z {when}.").format(when=res["when"])
    return txt


def is_slow(res: dict | None) -> bool:
    return bool(res) and res.get("rating") == "slow"
