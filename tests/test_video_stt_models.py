"""Nowości, etap 29: manifest modeli rozpoznawania mowy i menedżer pobierania (lokalny serwer HTTP z ``Range``)."""
from __future__ import annotations

import hashlib
import io
import json
import re
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from studio_hd import paths
from studio_hd.video import stt_models as SM


# ---------------------------------------------------------------- prawdziwy manifest

def test_manifest_is_valid():
    m = json.loads(SM.MANIFEST.read_text(encoding="utf-8"))
    ids = [x["id"] for x in m["models"]]
    assert ids == ["tiny", "base", "small", "medium", "large-v3-turbo", "large-v3"]
    assert m["default"] == {"gpu": "large-v3-turbo", "cpu": "small"}
    assert [x["id"] for x in m["models"] if not x["translate"]] == ["large-v3-turbo"]   # turbo nie tłumaczy
    for x in m["models"]:
        assert x["license"] == "MIT" and re.fullmatch(r"[0-9a-f]{40}", x["revision"])
        assert x["desc"]["pl"] and x["desc"]["en"] and 1 <= x["quality"] <= 5 and 1 <= x["speed"] <= 5
        names = {f["name"] for f in x["files"]}
        assert {"model.bin", "config.json", "tokenizer.json"} <= names
        assert x["size_bytes"] == sum(f["size"] for f in x["files"])
        for f in x["files"]:
            assert re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) and f["size"] > 0
            # adres przypięty do commita, nie do gałęzi main
            assert f["url"] == f"https://huggingface.co/{x['repo']}/resolve/{x['revision']}/{f['name']}"
    pack = m["packs"][0]
    assert pack["id"] == "cuda" and pack["size_bytes"] == sum(f["size"] for f in pack["files"])
    dlls = {e["name"] for f in pack["files"] for e in f["extract"]}
    assert {"cublas64_12.dll", "cublasLt64_12.dll", "cudnn64_9.dll", "cudnn_ops64_9.dll"} <= dlls
    for f in pack["files"]:
        assert f["url"].startswith("https://files.pythonhosted.org/") and re.fullmatch(r"[0-9a-f]{64}", f["sha256"])


def test_models_dir_is_local_appdata(monkeypatch, tmp_path):
    monkeypatch.delenv("STUDIOHD_DATA", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert paths.models_dir() == tmp_path / "Local" / "StudioHD" / "models"     # nie Roaming (%APPDATA%)
    assert paths.models_dir("D:/Modele") == Path("D:/Modele")
    SM.configure("")
    assert SM.root() == tmp_path / "Local" / "StudioHD" / "models"
    assert SM.item_dir("small") == SM.root() / "whisper" / "small" and SM.item_dir("cuda") == SM.root() / "cuda"


# ---------------------------------------------------------------- serwer i sztuczny manifest

class _Server:
    """Pliki z pamięci; obsługuje ``Range``; ``cut[name] = n`` – zrywa połączenie po n bajtach (raz)."""

    def __init__(self, files: dict[str, bytes]):
        self.files, self.cut, self.ranges = files, {}, []
        srv = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_GET(self):
                name = self.path.strip("/")
                data = srv.files.get(name)
                if data is None:
                    self.send_error(404)
                    return
                start = 0
                rng = self.headers.get("Range")
                srv.ranges.append((name, rng))
                if rng:
                    start = int(re.match(r"bytes=(\d+)-", rng).group(1))
                    if start >= len(data):
                        self.send_error(416)
                        return
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
                else:
                    self.send_response(200)
                body = data[start:]
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                n = srv.cut.pop(name, None)
                self.wfile.write(body[:n] if n is not None else body)
                if n is not None:
                    self.close_connection = True

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _f(name: str, data: bytes, url: str) -> dict:
    return {"name": name, "url": f"{url}/{name}", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def _wheel(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in members.items():
            z.writestr(k, v)
    return buf.getvalue()


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """Sztuczny manifest (dwa małe modele + pakiet „cuda” z koła ZIP) na lokalnym serwerze; folder modeli w tmp."""
    model_bin = bytes(range(256)) * 400                  # 100 kB
    wheel = _wheel({"nvidia/cublas/bin/cublas64_12.dll": b"A" * 5000, "nvidia/x/LICENSE.txt": b"lic"})
    files = {"model.bin": model_bin, "config.json": b"{}", "tokenizer.json": b'{"t":1}', "vocabulary.txt": b"a\nb",
             "pack.whl": wheel}
    srv = _Server(files)
    u = srv.url
    mf = [_f(n, files[n], u) for n in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")]
    small = {"id": "small", "name": "Whisper small", "repo": "x/small", "revision": "a" * 40, "license": "MIT",
             "translate": True, "quality": 3, "speed": 4, "desc": {"pl": "mały", "en": "small"},
             "size_bytes": sum(f["size"] for f in mf), "files": mf}
    turbo = dict(small, id="large-v3-turbo", name="Whisper large-v3 turbo", translate=False)
    pack = {"id": "cuda", "name": {"pl": "Pakiet", "en": "Pack"}, "desc": {"pl": "", "en": ""}, "license": "NVIDIA",
            "size_bytes": len(wheel), "installed_bytes": 5003,
            "files": [dict(_f("pack.whl", wheel, u), extract=[
                {"name": "cublas64_12.dll", "member": "nvidia/cublas/bin/cublas64_12.dll", "size": 5000},
                {"name": "LICENSE-x.txt", "member": "nvidia/x/LICENSE.txt", "size": 3}])]}
    manifest = {"version": 1, "default": {"gpu": "large-v3-turbo", "cpu": "small"}, "models": [small, turbo],
                "packs": [pack]}
    p = tmp_path / "models.json"
    p.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(SM, "MANIFEST", p)
    SM.configure(str(tmp_path / "models"))
    yield srv
    SM.configure("")
    srv.close()


def test_download_install_remove(fake):
    seen = []
    d = SM.download("small", lambda a, b: seen.append((a, b)))
    assert d == SM.root() / "whisper" / "small" and SM.is_installed("small")
    assert list(SM.installed()) == ["small"]
    assert seen[-1][0] == seen[-1][1] == SM.model("small")["size_bytes"]
    assert not list(d.glob("*.part")) and (d / ".ok").is_file()
    assert SM.usage() == SM.model("small")["size_bytes"] + (d / ".ok").stat().st_size
    (d / "config.json").write_bytes(b"{} ")              # uszkodzony plik – już nie „zainstalowany”
    assert not SM.is_installed("small")
    SM.remove("small")
    assert not d.exists() and SM.installed() == {}


def test_bad_checksum_removes_file(fake):
    fake.files["model.bin"] = b"X" * len(fake.files["model.bin"])      # serwer podaje inny plik
    with pytest.raises(SM.DownloadError, match="suma kontrolna"):
        SM.download("small")
    d = SM.item_dir("small")
    assert not (d / "model.bin").exists() and not (d / "model.bin.part").exists() and not (d / ".ok").exists()


def test_interrupt_and_resume_with_range(fake):
    fake.cut["model.bin"] = 30_000                       # połączenie zerwane po 30 kB
    with pytest.raises(SM.DownloadError):
        SM.download("small")
    part = SM.item_dir("small") / "model.bin.part"
    assert part.stat().st_size == 30_000 and not SM.is_installed("small")
    assert SM.partial_bytes("small") >= 30_000
    SM.download("small")
    assert SM.is_installed("small")
    assert ("model.bin", "bytes=30000-") in fake.ranges                  # wznowione, nie od nowa


def test_cancel_keeps_part_without_ok(fake):
    ev = threading.Event()

    def prog(done, _total):
        if done > 2000:
            ev.set()
    fake.files["model.bin"] = fake.files["model.bin"] * 20             # 2 MB – kilka porcji
    m = json.loads(SM.MANIFEST.read_text(encoding="utf-8"))
    for x in m["models"]:
        for f in x["files"]:
            if f["name"] == "model.bin":
                data = fake.files["model.bin"]
                f.update(sha256=hashlib.sha256(data).hexdigest(), size=len(data))
        x["size_bytes"] = sum(f["size"] for f in x["files"])
    SM.MANIFEST.write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(SM.Cancelled):
        SM.download("small", prog, ev)
    d = SM.item_dir("small")
    assert not (d / ".ok").exists() and (d / "model.bin.part").is_file()
    SM.download("small")
    assert SM.is_installed("small")


def test_no_space_before_start(fake, monkeypatch):
    import shutil
    from collections import namedtuple
    U = namedtuple("U", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: U(10, 10, 1000))
    with pytest.raises(SM.NoSpaceError, match="Za mało miejsca"):
        SM.download("small")
    assert not fake.ranges                                              # nic nie pobierano


def test_cuda_pack_extracts_dlls(fake):
    SM.download("cuda")
    d = SM.item_dir("cuda")
    assert SM.is_installed("cuda") and (d / "cublas64_12.dll").read_bytes() == b"A" * 5000
    assert (d / "LICENSE-x.txt").is_file() and not (d / "pack.whl").exists()       # koło usunięte po wypakowaniu
    assert "cuda" not in SM.installed()                                 # to nie model Whisper


def test_move_root(fake, tmp_path):
    SM.download("small")
    new = tmp_path / "inny dysk" / "modele"
    SM.move_root(SM.root(), new)
    assert SM.is_installed("small", new) and not (tmp_path / "models" / "whisper").exists()
