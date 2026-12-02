"""Buduje manifest modeli rozpoznawania mowy: ``studio_hd/resources/stt/models.json`` (etap 29).

Użycie: python tools/stt_manifest.py [--offline-check]

Jedno źródło prawdy dla programu (Ustawienia → Mowa i napisy) i instalatora (etap 31 generuje z niego ``.iss``).

- modele Whisper (konwersje CTranslate2 z Hugging Face): dla każdego repozytorium bieżący commit (``sha``) →
  drzewo plików na tym commicie; adresy ``https://huggingface.co/<repo>/resolve/<commit>/<plik>`` – przypięte, plik
  nie zmieni się pod spodem. Pliki LFS mają SHA-256 w API (``lfs.oid``); małe pliki (JSON, słownik) narzędzie
  pobiera i liczy sumę samo,
- Pakiet przyspieszenia NVIDIA: oficjalne koła NVIDIA z PyPI (cuBLAS, cuDNN) – adres, SHA-256 i rozmiar z API PyPI;
  rozmiary wypakowanych DLL z katalogu ZIP czytanego zakresami HTTP (bez pobierania 1,2 GB).

Opisy (PL / EN), jakość i szybkość są w tabeli ``MODELS`` poniżej – zmiana opisu = zmiana tutaj i ponowne
uruchomienie.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "studio_hd" / "resources" / "stt" / "models.json"
UA = {"User-Agent": "studio-hd-manifest/1.0"}
SKIP = {".gitattributes", "README.md"}

# id, nazwa, repozytorium HF, tłumaczy na EN, jakość PL (1–5), szybkość CPU (1–5), opis PL, opis EN
MODELS = [
    ("tiny", "Whisper tiny", "Systran/faster-whisper-tiny", True, 1, 5,
     "Najmniejszy i najszybszy. Polski słabo – dużo błędów; do prób i słabych komputerów.",
     "Smallest and fastest. Weak Polish – many mistakes; for testing and slow computers."),
    ("base", "Whisper base", "Systran/faster-whisper-base", True, 2, 5,
     "Mały i szybki. Polski słaby / średni – wyraźna mowa bez muzyki w tle.",
     "Small and fast. Weak / fair Polish – clear speech without background music."),
    ("small", "Whisper small", "Systran/faster-whisper-small", True, 3, 4,
     "Dobry kompromis na procesorze: średnia jakość polskiego, rozsądny czas. Domyślny bez karty NVIDIA.",
     "Good compromise on a CPU: fair Polish quality, reasonable time. Default without an NVIDIA card."),
    ("medium", "Whisper medium", "Systran/faster-whisper-medium", True, 4, 2,
     "Dobra jakość polskiego, wolny na procesorze. Polecany do tłumaczenia na angielski.",
     "Good Polish quality, slow on a CPU. Recommended for translating to English."),
    ("large-v3-turbo", "Whisper large-v3 turbo", "dropbox-dash/faster-whisper-large-v3-turbo", False, 5, 3,
     "Bardzo dobra jakość polskiego przy średniej szybkości. Domyślny z kartą NVIDIA. Nie tłumaczy na angielski.",
     "Very good Polish quality at medium speed. Default with an NVIDIA card. Does not translate to English."),
    ("large-v3", "Whisper large-v3", "Systran/faster-whisper-large-v3", True, 5, 1,
     "Najlepsza jakość i najlepsze tłumaczenie na angielski. Na procesorze bardzo wolny – raczej z kartą NVIDIA.",
     "Best quality and best translation to English. Very slow on a CPU – best with an NVIDIA card."),
]

# Pakiet NVIDIA: koła z PyPI (wersja cuDNN = ta, której podkładkę cudnn64_9.dll ma CTranslate2 4.9)
CUDA_WHEELS = [
    ("nvidia-cublas-cu12", "12.9.2.10", ["cublas64_12.dll", "cublasLt64_12.dll"]),
    ("nvidia-cudnn-cu12", "9.10.2.21", ["cudnn64_9.dll", "cudnn_graph64_9.dll", "cudnn_ops64_9.dll",
                                        "cudnn_cnn64_9.dll", "cudnn_heuristic64_9.dll",
                                        "cudnn_engines_precompiled64_9.dll",
                                        "cudnn_engines_runtime_compiled64_9.dll"]),
]


def _get(url: str, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def _json(url: str):
    return json.loads(_get(url))


def model_entry(mid, name, repo, translate, quality, speed, pl, en) -> dict:
    info = _json(f"https://huggingface.co/api/models/{repo}")
    repo = info.get("id") or repo                      # przekierowania (np. mobiuslabsgmbh → dropbox-dash)
    rev = info["sha"]
    lic = (info.get("cardData") or {}).get("license", "")
    if str(lic).lower() != "mit":
        raise SystemExit(f"{repo}: licencja {lic!r}, oczekiwano MIT")
    files = []
    for f in _json(f"https://huggingface.co/api/models/{repo}/tree/{rev}"):
        if f.get("type") != "file" or f["path"] in SKIP:
            continue
        url = f"https://huggingface.co/{repo}/resolve/{rev}/{f['path']}"
        lfs = f.get("lfs")
        if lfs:
            sha, size = lfs["oid"], int(lfs["size"])
        else:
            data = _get(url)
            sha, size = hashlib.sha256(data).hexdigest(), len(data)
        files.append({"name": f["path"], "url": url, "sha256": sha, "size": size})
    names = {f["name"] for f in files}
    need = {"model.bin", "config.json", "tokenizer.json"}
    if not need <= names or not any(n.startswith("vocabulary") for n in names):
        raise SystemExit(f"{repo}: brak plików modelu ({sorted(names)})")
    files.sort(key=lambda f: f["name"])
    return {"id": mid, "name": name, "repo": repo, "revision": rev, "license": "MIT", "translate": translate,
            "quality": quality, "speed": speed, "desc": {"pl": pl, "en": en},
            "size_bytes": sum(f["size"] for f in files), "files": files}


class _HttpRange(io.RawIOBase):
    """Plik zdalny czytany zakresami HTTP – ``zipfile`` czyta z niego sam katalog archiwum."""

    def __init__(self, url: str, size: int):
        self.url, self.size, self.pos = url, size, 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else (self.pos + off if whence == 1 else self.size + off)
        return self.pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        if n <= 0 or self.pos >= self.size:
            return b""
        end = min(self.size, self.pos + n) - 1
        data = _get(self.url, {"Range": f"bytes={self.pos}-{end}"})
        self.pos += len(data)
        return data

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)


def cuda_pack() -> dict:
    files = []
    for pkg, ver, dlls in CUDA_WHEELS:
        info = _json(f"https://pypi.org/pypi/{pkg}/{ver}/json")
        u = next(u for u in info["urls"] if u["filename"].endswith("win_amd64.whl"))
        z = zipfile.ZipFile(io.BufferedReader(_HttpRange(u["url"], int(u["size"])), 1 << 16))
        members = {Path(i.filename).name: i for i in z.infolist() if i.filename.endswith(".dll")}
        lic = next((i.filename for i in z.infolist() if "licen" in i.filename.lower()), "")
        extract = []
        for d in dlls:
            if d not in members:
                raise SystemExit(f"{pkg} {ver}: brak {d}")
            extract.append({"name": d, "member": members[d].filename, "size": members[d].file_size})
        if lic:
            extract.append({"name": f"LICENSE-{pkg}.txt", "member": lic, "size": z.getinfo(lic).file_size})
        files.append({"name": u["filename"], "url": u["url"], "sha256": u["digests"]["sha256"],
                      "size": int(u["size"]), "package": f"{pkg}=={ver}", "extract": extract})
    return {"id": "cuda", "name": {"pl": "Pakiet przyspieszenia NVIDIA", "en": "NVIDIA acceleration pack"},
            "desc": {"pl": "Biblioteki NVIDIA cuBLAS i cuDNN (CUDA 12) – rozpoznawanie mowy na karcie GeForce / RTX "
                           "kilka–kilkanaście razy szybciej niż na procesorze. Pobierane z oficjalnych pakietów "
                           "NVIDIA (PyPI), licencja NVIDIA.",
                     "en": "NVIDIA cuBLAS and cuDNN libraries (CUDA 12) – speech recognition on a GeForce / RTX card "
                           "several times faster than on a CPU. Downloaded from official NVIDIA packages (PyPI), "
                           "NVIDIA license."},
            "license": "NVIDIA Software License Agreement",
            "size_bytes": sum(f["size"] for f in files),
            "installed_bytes": sum(e["size"] for f in files for e in f["extract"]),
            "files": files}


def main() -> int:
    models = []
    for row in MODELS:
        print("model", row[0], "…", flush=True)
        models.append(model_entry(*row))
    print("pakiet NVIDIA …", flush=True)
    manifest = {"version": 1, "generated": _dt.date.today().isoformat(),
                "default": {"gpu": "large-v3-turbo", "cpu": "small"},
                "models": models, "packs": [cuda_pack()]}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for m in models:
        print(f"  {m['id']:16} {m['size_bytes'] / 1e6:8.1f} MB  {m['repo']}@{m['revision'][:10]}")
    p = manifest["packs"][0]
    print(f"  cuda: pobranie {p['size_bytes'] / 1e6:.1f} MB, na dysku {p['installed_bytes'] / 1e6:.1f} MB")
    print("zapisano", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
