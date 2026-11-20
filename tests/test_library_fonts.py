"""Biblioteka: kolekcje, import z raportem, czcionki (w tym WOFF), sprzątanie plików, postęp."""
import os
import struct
import zlib
from pathlib import Path

import pytest

WIN_FONT = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "impact.ttf"


def _ttf_to_woff(src: bytes) -> bytes:
    flavor, num = struct.unpack(">IH", src[:6])
    tables = [struct.unpack(">4sIII", src[12 + 16 * i: 28 + 16 * i]) for i in range(num)]
    head_len = 44 + 20 * num
    body, dirs, off = b"", b"", head_len
    for tag, cs, t_off, ln in tables:
        raw = src[t_off:t_off + ln]
        comp = zlib.compress(raw)
        comp = comp if len(comp) < len(raw) else raw
        dirs += struct.pack(">4sIIII", tag, off, len(comp), len(raw), cs)
        pad = (4 - len(comp) % 4) % 4
        body += comp + b"\0" * pad
        off += len(comp) + pad
    hdr = struct.pack(">IIIHHIHHIIIII", 0x774F4646, flavor, head_len + len(body), num, 0, len(src), 1, 0, 0, 0, 0, 0, 0)
    return hdr + dirs + body


def _tables(sfnt: bytes) -> dict:
    num = struct.unpack(">H", sfnt[4:6])[0]
    out = {}
    for i in range(num):
        tag, _cs, off, ln = struct.unpack(">4sIII", sfnt[12 + 16 * i: 28 + 16 * i])
        out[tag] = sfnt[off:off + ln]
    return out


@pytest.mark.skipif(not WIN_FONT.exists(), reason="brak czcionki systemowej do testu")
def test_woff_converted_and_loadable(qapp, tmp_path):
    from PySide6.QtGui import QFontDatabase
    from studio_hd.core.assets_db import AssetLibrary
    from studio_hd.core.fonts import woff_to_sfnt
    src = WIN_FONT.read_bytes()
    woff = tmp_path / "Impact Web.woff"
    woff.write_bytes(_ttf_to_woff(src))
    sfnt, ext = woff_to_sfnt(woff.read_bytes())
    assert ext == ".ttf"
    assert _tables(sfnt) == _tables(src)
    lib = AssetLibrary(tmp_path / "lib")
    r = lib.import_file(str(woff))
    assert r.status == "added", r.reason
    a = lib.get(r.aid)
    assert a.kind == "font" and a.path.endswith(".ttf")
    fid = QFontDatabase.addApplicationFont(a.path)
    assert fid >= 0 and "Impact" in QFontDatabase.applicationFontFamilies(fid)
    assert lib.import_file(str(woff)).status == "exists"


def test_unsupported_and_broken_files_report_reason(tmp_path):
    from studio_hd.core.assets_db import AssetLibrary
    lib = AssetLibrary(tmp_path / "lib")
    (tmp_path / "a.woff2").write_bytes(b"wOF2....")
    (tmp_path / "b.woff").write_bytes(b"garbage")
    (tmp_path / "c.png").write_bytes(b"not a png")
    (tmp_path / "d.xyz").write_bytes(b"?")
    results = {Path(p).name: lib.import_file(str(tmp_path / p)) for p in ("a.woff2", "b.woff", "c.png", "d.xyz")}
    assert all(r.status == "failed" and r.reason for r in results.values())
    assert "WOFF2" in results["a.woff2"].reason
    assert lib.count() == 0


def test_collections_crud(tmp_path, sample_images):
    from studio_hd.core.assets_db import AssetLibrary
    photo, cut = sample_images
    lib = AssetLibrary(tmp_path / "lib")
    a = lib.add_file(photo, collection="Wakacje")
    b = lib.add_file(cut, collection="Wakacje")
    lib.create_collection("Pusta")
    assert lib.collection_counts() == {"Pusta": 0, "Wakacje": 2}
    lib.rename_collection("Wakacje", "Lato")
    assert lib.collection_counts() == {"Lato": 2, "Pusta": 0}
    lib.rename_collection("Pusta", "Lato")          # łączenie
    assert lib.collections() == ["Lato"]
    assert lib.delete_collection("Lato") == 0      # same kolekcje – assety zostają
    assert lib.collections() == [] and lib.get(a).collection == "" and lib.count() == 2
    lib.update(a, collection="X")
    lib.update(b, collection="X")
    assert lib.delete_collection("X", delete_assets=True) == 2
    assert lib.count() == 0 and lib.collections() == []


def test_delete_collection_can_be_cancelled(tmp_path, sample_images):
    from studio_hd.core.assets_db import AssetLibrary
    lib = AssetLibrary(tmp_path / "lib")
    for p in sample_images:
        lib.add_file(p, collection="K")
    removed = lib.delete_collection("K", delete_assets=True, progress=lambda i, n: i < 1)
    assert removed == 1
    assert lib.collection_counts() == {"K": 1}


def test_cleanup_orphans(tmp_path, sample_images):
    from studio_hd.core.assets_db import AssetLibrary
    lib = AssetLibrary(tmp_path / "lib")
    a = lib.add_file(sample_images[0])
    keep = lib.add_file(sample_images[1])
    path = Path(lib.get(a).path)
    lib.delete(a)
    assert path.exists()                         # plik zostaje do czasu sprzątania
    count, size = lib.cleanup_orphans()
    assert count == 1 and size > 0 and not path.exists()
    assert Path(lib.get(keep).path).exists()


def test_project_save_load_report_progress(qapp, tmp_path, sample_images):
    from studio_hd.canvas.items import ImageItem
    from studio_hd.core.project import Project, new_artboard_data
    p = Project("P", [new_artboard_data("yt_thumb", master=True)])
    for f in sample_images:
        p.master.add(ImageItem.from_file(f, 400, 400), commit="x")
    calls = []
    path = p.save(str(tmp_path / "p.shd"), progress=lambda i, n, name: calls.append((i, n)))
    assert calls == [(0, 2), (1, 2)]
    calls.clear()
    Project.load(path, progress=lambda i, n, name: calls.append((i, n)))
    assert calls == [(0, 2), (1, 2)]
