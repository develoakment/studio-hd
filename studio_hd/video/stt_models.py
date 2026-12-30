"""Modele rozpoznawania mowy (etap 29): manifest, folder, pobieranie, usuwanie, Pakiet przyspieszenia NVIDIA.

Bez Qt – używa go program (Ustawienia → Mowa i napisy, okno „Generuj napisy z głosu”), proces roboczy
(``--stt-worker``) i narzędzia instalatora (etap 31).

- **Manifest** ``resources/stt/models.json`` (``tools/stt_manifest.py``): modele z plikami ``{name, url, sha256,
  size}`` (adresy Hugging Face przypięte do commita), pakiet ``cuda`` – koła NVIDIA z PyPI i lista DLL do wypakowania.
- **Folder**: ``paths.models_dir()`` = ``%LOCALAPPDATA%\\StudioHD\\models`` (ustawienie ``stt/models_dir``
  nadpisuje – ``configure``). Model ``<root>/whisper/<id>/``, pakiet ``<root>/cuda/``.
- **Zainstalowany** = komplet plików o właściwych rozmiarach + znacznik ``.ok`` (JSON z sumami z manifestu).
- **Pobieranie** (``download``): sprawdzenie miejsca na dysku przed startem, ``plik.part`` + wznawianie nagłówkiem
  ``Range``, SHA-256 (zła suma → plik usunięty, błąd), atomowa zmiana nazwy, ``.ok`` na końcu. Anulowanie zostawia
  ``.part`` (następne pobranie wznawia), bez ``.ok``.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Callable

from studio_hd import paths

MANIFEST = paths.RESOURCES_DIR / "stt" / "models.json"
OK = ".ok"
CHUNK = 1 << 20
MARGIN = 64 << 20               # zapas miejsca na dysku ponad rozmiar pobierania
UA = "Studio-HD"
TIMEOUT = 30

_CONFIG = {"root": ""}


class DownloadError(RuntimeError):
    pass


class NoSpaceError(DownloadError):
    pass


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- manifest

@lru_cache(maxsize=4)
def _load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def manifest() -> dict:
    return _load(str(MANIFEST))


def models() -> list[dict]:
    return list(manifest()["models"])


def model(mid: str) -> dict | None:
    return next((m for m in models() if m["id"] == mid), None)


def pack(pid: str = "cuda") -> dict | None:
    return next((p for p in manifest().get("packs", []) if p["id"] == pid), None)


def item(iid: str) -> dict:
    """Model albo pakiet o danym id (pobieranie / usuwanie mają wspólny kod)."""
    it = model(iid) or pack(iid)
    if it is None:
        raise KeyError(iid)
    return it


def text(d: dict | str, lang: str = "pl") -> str:
    if isinstance(d, dict):
        return str(d.get(lang) or d.get("pl") or "")
    return str(d)


def default_model(gpu: bool) -> str:
    d = manifest().get("default", {})
    return d.get("gpu" if gpu else "cpu") or "small"


# ---------------------------------------------------------------- folder

def configure(root: str = "") -> None:
    """Folder modeli z ustawień (``stt/models_dir``; pusty = domyślny)."""
    _CONFIG["root"] = str(root or "")


def root() -> Path:
    return paths.models_dir(_CONFIG["root"])


def item_dir(iid: str, base: Path | None = None) -> Path:
    base = base or root()
    return base / "cuda" if iid == "cuda" else base / "whisper" / iid


def _expected(it: dict) -> list[tuple[str, int]]:
    """(nazwa pliku na dysku, rozmiar) – dla pakietu: wypakowane pliki, dla modelu: pliki modelu."""
    if "extract" in (it.get("files") or [{}])[0]:
        return [(e["name"], int(e["size"])) for f in it["files"] for e in f["extract"]]
    return [(f["name"], int(f["size"])) for f in it["files"]]


def _ok_data(it: dict) -> dict:
    return {"id": it["id"], "revision": it.get("revision", ""), "files": {f["name"]: f["sha256"] for f in it["files"]}}


def is_installed(iid: str, base: Path | None = None) -> bool:
    try:
        it = item(iid)
    except KeyError:
        return False
    d = item_dir(iid, base)
    try:
        ok = json.loads((d / OK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if ok.get("files") != _ok_data(it)["files"]:
        return False                                  # inna wersja modelu niż w manifeście
    for name, size in _expected(it):
        p = d / name
        if not p.is_file() or p.stat().st_size != size:
            return False
    return True


def installed(base: Path | None = None) -> dict[str, Path]:
    """Zainstalowane modele Whisper: id → folder (kolejność jak w manifeście)."""
    return {m["id"]: item_dir(m["id"], base) for m in models() if is_installed(m["id"], base)}


def partial_bytes(iid: str, base: Path | None = None) -> int:
    """Ile już pobrano (gotowe pliki + ``.part``) – postęp przerwanego pobierania."""
    d = item_dir(iid, base)
    if not d.is_dir():
        return 0
    it = item(iid)
    n = 0
    for f in it["files"]:
        p = d / f["name"]
        if p.is_file() and "extract" not in f:
            n += p.stat().st_size
        elif (d / (f["name"] + ".part")).is_file():
            n += (d / (f["name"] + ".part")).stat().st_size
    return n


def dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def usage(base: Path | None = None) -> int:
    base = base or root()
    return dir_size(base / "whisper") + dir_size(base / "cuda")


# ---------------------------------------------------------------- pobieranie

def sha_of(path: Path) -> "hashlib._Hash":
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h


def fetch_file(f: dict, dest: Path, progress: Callable[[int], None], cancel: threading.Event | None,
               opener=urllib.request.urlopen) -> None:
    """Jeden plik → ``dest`` (przez ``dest.part`` z wznawianiem) + sprawdzenie SHA-256."""
    part = dest.with_name(dest.name + ".part")
    size = int(f["size"])
    have = part.stat().st_size if part.is_file() else 0
    if have > size:
        part.unlink()
        have = 0
    h = sha_of(part) if have else hashlib.sha256()
    progress(have)
    if have < size:
        req = urllib.request.Request(f["url"], headers={"User-Agent": UA, **({"Range": f"bytes={have}-"} if have
                                                                               else {})})
        try:
            resp = opener(req, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:              # serwer nie wznawia (plik się zmienił?) – od nowa
                part.unlink(missing_ok=True)
                return fetch_file(f, dest, progress, cancel, opener)
            raise DownloadError(f"HTTP {e.code}: {f['url']}") from None
        except (urllib.error.URLError, OSError) as e:
            raise DownloadError(f"{getattr(e, 'reason', e)}") from None
        with resp:
            status = getattr(resp, "status", 200)
            mode = "ab"
            if have and status != 206:              # brak wznawiania – serwer wysyła całość
                have, h, mode = 0, hashlib.sha256(), "wb"
            with open(part, mode) as out:
                while have < size:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled()
                    try:
                        chunk = resp.read(min(CHUNK, size - have))
                    except OSError as e:
                        raise DownloadError(str(e)) from None
                    if not chunk:
                        break
                    out.write(chunk)
                    h.update(chunk)
                    have += len(chunk)
                    progress(have)
        if have < size:
            raise DownloadError(f"Przerwane pobieranie: {dest.name} ({have} z {size} B)")
    if h.hexdigest() != f["sha256"]:
        part.unlink(missing_ok=True)
        raise DownloadError(f"Zła suma kontrolna pliku {dest.name} – plik usunięty, spróbuj ponownie")
    os.replace(part, dest)


def check_space(iid: str, base: Path | None = None) -> None:
    """Za mało miejsca na dysku → ``NoSpaceError`` (przed startem pobierania)."""
    it = item(iid)
    d = item_dir(iid, base)
    need = int(it["size_bytes"]) + int(it.get("installed_bytes", 0)) - partial_bytes(iid, base)
    probe = d
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free < need + MARGIN:
        raise NoSpaceError(f"Za mało miejsca na dysku: potrzeba {need / 1e9:.1f} GB, wolne {free / 1e9:.1f} GB")


def download(iid: str, progress: Callable[[int, int], None] | None = None, cancel: threading.Event | None = None,
             base: Path | None = None, opener=urllib.request.urlopen) -> Path:
    """Pobiera model (albo pakiet ``cuda``) do folderu modeli. ``progress(pobrane, razem)``. Zwraca folder."""
    it = item(iid)
    d = item_dir(iid, base)
    if is_installed(iid, base):
        return d
    check_space(iid, base)
    d.mkdir(parents=True, exist_ok=True)
    (d / OK).unlink(missing_ok=True)
    total = int(it["size_bytes"])
    done = 0
    for f in it["files"]:
        dest = d / f["name"]
        extract = f.get("extract")
        if not extract and dest.is_file() and dest.stat().st_size == int(f["size"]):
            done += int(f["size"])                  # gotowy plik z przerwanego pobierania (suma sprawdzona wtedy)
            continue
        if extract and all((d / e["name"]).is_file() and (d / e["name"]).stat().st_size == int(e["size"])
                           for e in extract):
            done += int(f["size"])
            continue
        base_done = done
        fetch_file(f, dest, lambda n, b=base_done: progress and progress(b + n, total), cancel, opener)
        if extract:
            _extract(dest, extract, d)
            dest.unlink(missing_ok=True)
        done += int(f["size"])
    (d / OK).write_text(json.dumps(_ok_data(it), indent=1), encoding="utf-8")
    if progress:
        progress(total, total)
    return d


def _extract(wheel: Path, members: list[dict], d: Path) -> None:
    try:
        with zipfile.ZipFile(wheel) as z:
            for e in members:
                tmp = d / (e["name"] + ".part")
                with z.open(e["member"]) as src, open(tmp, "wb") as out:
                    shutil.copyfileobj(src, out, CHUNK)
                os.replace(tmp, d / e["name"])
    except (zipfile.BadZipFile, KeyError) as e:
        wheel.unlink(missing_ok=True)
        raise DownloadError(f"Uszkodzony pakiet {wheel.name}: {e}") from None


def remove(iid: str, base: Path | None = None) -> None:
    d = item_dir(iid, base)
    if d.is_dir():
        shutil.rmtree(d, ignore_errors=True)


def move_root(old: Path, new: Path) -> None:
    """Zmiana folderu modeli z przeniesieniem plików (``whisper/``, ``cuda/``). Cel nie może ich już mieć."""
    old, new = Path(old), Path(new)
    if old.resolve() == new.resolve():
        return
    new.mkdir(parents=True, exist_ok=True)
    for sub in ("whisper", "cuda"):
        src, dst = old / sub, new / sub
        if not src.exists():
            continue
        if dst.exists() and any(dst.iterdir()):
            for child in src.iterdir():           # scalanie po modelach – istniejące w celu zostają
                if not (dst / child.name).exists():
                    shutil.move(str(child), str(dst / child.name))
            shutil.rmtree(src, ignore_errors=True)
        else:
            if dst.exists():
                dst.rmdir()
            shutil.move(str(src), str(dst))


# ---------------------------------------------------------------- karta graficzna

_GPU: dict | None = None


def detect_gpu(refresh: bool = False) -> dict:
    """Karta NVIDIA: ``{"name": str, "count": int, "memory_mb": int}`` (pusta nazwa = brak). Wynik zapamiętany."""
    global _GPU
    if _GPU is not None and not refresh:
        return _GPU
    res = {"name": "", "count": 0, "memory_mb": 0}
    if os.environ.get("STUDIOHD_NO_GPU"):
        _GPU = res
        return res
    exe = shutil.which("nvidia-smi")
    if exe is None and os.name == "nt":
        p = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
        exe = str(p) if p.is_file() else None
    if exe:
        try:
            out = subprocess.run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=8,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            rows = [r.split(",") for r in out.strip().splitlines() if r.strip()]
            if rows:
                res = {"name": rows[0][0].strip(), "count": len(rows),
                       "memory_mb": int(float(rows[0][1])) if len(rows[0]) > 1 else 0}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    _GPU = res
    return res


def cuda_ready(base: Path | None = None) -> bool:
    """Karta NVIDIA + biblioteki CUDA (Pakiet NVIDIA albo cuBLAS / cuDNN zainstalowane w systemie)."""
    if not detect_gpu()["count"]:
        return False
    return is_installed("cuda", base) or system_cuda()


def system_cuda() -> bool:
    """cuBLAS 12 i cuDNN 9 w ``PATH`` (zainstalowane CUDA Toolkit + cuDNN)."""
    import ctypes.util
    return bool(ctypes.util.find_library("cublas64_12") and ctypes.util.find_library("cudnn_ops64_9"))


def prepare_cuda(base: Path | None = None) -> bool:
    """Przed importem ``ctranslate2``: folder Pakietu NVIDIA na ścieżce DLL (``add_dll_directory`` + ``PATH`` –
    cuDNN ładuje swoje podbiblioteki sam). Zwraca True, gdy pakiet jest."""
    d = item_dir("cuda", base)
    if not is_installed("cuda", base):
        return False
    if hasattr(os, "add_dll_directory"):
        try:
            os.add_dll_directory(str(d))
        except OSError:
            pass
    os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
    return True


def engine_importable() -> bool:
    """Silnik w paczce (faster-whisper + CTranslate2) – bez importu (ciężkie DLL), tylko wyszukanie modułów."""
    import importlib.util
    try:
        return all(importlib.util.find_spec(m) is not None for m in ("faster_whisper", "ctranslate2"))
    except (ImportError, ValueError):
        return False


def physical_cores() -> int:
    n = os.cpu_count() or 2
    return max(1, n // 2) if n >= 4 else n


def worker_command() -> list[str]:
    """Polecenie procesu roboczego: ``Studio-HD.exe --stt-worker`` (paczka) albo ``python -m studio_hd …``."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--stt-worker"]
    return [sys.executable, "-m", "studio_hd", "--stt-worker"]
