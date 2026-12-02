"""Etap 31: modele mowy w instalatorze – ``packaging/stt_models.iss`` zgodny z manifestem programu i ``installer.iss``.

Samego instalatora (Inno Setup) testy nie budują – to robi ``packaging/build.ps1``; tu: zgodność danych i tekstów.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ISS = ROOT / "packaging" / "installer.iss"
GEN = ROOT / "packaging" / "stt_models.iss"
MANIFEST = ROOT / "studio_hd" / "resources" / "stt" / "models.json"


def _tool():
    spec = importlib.util.spec_from_file_location("stt_models_iss", ROOT / "tools" / "stt_models_iss.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _gen_text() -> str:
    return GEN.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def _assignments(text: str) -> dict[str, str]:
    """``SttItems[3].Id := 'medium';`` → {"SttItems[3].Id": "medium"} (napisy bez cudzysłowów, liczby jako tekst)."""
    out = {}
    for m in re.finditer(r"^\s+(Stt\w+\[\d+\]\.\w+) := (.+);$", text, re.M):
        v = m.group(2)
        if v.startswith("'"):
            v = v[1:-1].replace("''", "'")
        out[m.group(1)] = v
    return out


def _messages(text: str) -> dict[tuple[str, str], str]:
    return {(m.group(1), m.group(2)): m.group(3)
            for m in re.finditer(r"^(polish|english)\.(\w+)=(.*)$", text, re.M)}


def test_generated_file_is_current():
    """Plik commitowany = wynik generatora (zmiana manifestu bez ``python tools/stt_models_iss.py`` → błąd)."""
    tool = _tool()
    assert _gen_text() == tool.generate(_manifest())
    assert GEN.read_bytes().startswith(b"\xef\xbb\xbf")          # UTF-8 z BOM – polskie znaki w Inno


def test_models_files_and_sums_match_manifest():
    man = _manifest()
    a = _assignments(_gen_text())
    models = sorted(man["models"], key=lambda m: m["size_bytes"])
    items = models + man["packs"]
    count = int(re.search(r"SttItemCount = (\d+);", _gen_text()).group(1))
    assert count == len(items) == 7
    sizes = [m["size_bytes"] for m in models]
    assert sizes == sorted(sizes)                                  # od najmniejszego
    for i, it in enumerate(items):
        assert a[f"SttItems[{i}].Id"] == it["id"]
        assert a[f"SttItems[{i}].Revision"] == it.get("revision", "")
        assert int(a[f"SttItems[{i}].SizeBytes"]) == it["size_bytes"]
        assert a[f"SttItems[{i}].Pack"] == ("True" if it in man["packs"] else "False")
        if it in models:
            assert a[f"SttItems[{i}].Translate"] == ("True" if it["translate"] else "False")
            assert int(a[f"SttItems[{i}].Quality"]) == it["quality"]
        else:
            assert int(a[f"SttItems[{i}].InstalledBytes"]) == it["installed_bytes"]
        first, n = int(a[f"SttItems[{i}].FirstFile"]), int(a[f"SttItems[{i}].FileCount"])
        assert n == len(it["files"])
        for k, f in enumerate(it["files"]):
            j = first + k
            assert a[f"SttFiles[{j}].Name"] == f["name"]
            assert a[f"SttFiles[{j}].Url"] == f["url"]
            assert a[f"SttFiles[{j}].Sha256"] == f["sha256"]
            assert re.fullmatch(r"[0-9a-f]{64}", f["sha256"])
            assert int(a[f"SttFiles[{j}].Size"]) == f["size"]
            ex = f.get("extract", [])
            assert int(a[f"SttFiles[{j}].ExtractCount"]) == len(ex)
            e0 = int(a[f"SttFiles[{j}].FirstExtract"])
            for q, e in enumerate(ex):
                assert a[f"SttExtracts[{e0 + q}].Name"] == e["name"]
                assert a[f"SttExtracts[{e0 + q}].Member"] == e["member"]
                assert int(a[f"SttExtracts[{e0 + q}].Size"]) == e["size"]
    # pliki przypięte do commita (huggingface: resolve/<commit>/) – instalator nie dostanie innej wersji niż program
    for m in models:
        for f in m["files"]:
            assert f"/resolve/{m['revision']}/" in f["url"]


def test_descriptions_pl_en():
    man = _manifest()
    msgs = _messages(_gen_text())
    items = sorted(man["models"], key=lambda m: m["size_bytes"]) + man["packs"]
    for i, it in enumerate(items):
        for lang, code in (("polish", "pl"), ("english", "en")):
            assert msgs[(lang, f"SttDesc{i}")] == " ".join(it["desc"][code].split())
            name = it["name"][code] if isinstance(it["name"], dict) else it["name"]
            assert msgs[(lang, f"SttName{i}")] == name


def test_hardware_labels_cover_all_models():
    tool = _tool()
    msgs = _messages(ISS.read_text(encoding="utf-8-sig"))
    a = _assignments(_gen_text())
    for m in _manifest()["models"]:
        hw = tool.hardware(m["speed"])
        assert ("polish", f"SttHw{hw}") in msgs and ("english", f"SttHw{hw}") in msgs
        for key in (f"SttQuality{m['quality']}", f"SttSpeed{m['speed']}"):
            assert ("polish", key) in msgs and ("english", key) in msgs
    assert tool.hardware(5) == "Any" and tool.hardware(1) == "Nvidia"
    assert {v for k, v in a.items() if k.endswith(".Hw")} <= {"Any", "Cpu", "Strong", "Nvidia", ""}


def test_installer_script():
    text = ISS.read_text(encoding="utf-8-sig")
    assert ISS.read_bytes().startswith(b"\xef\xbb\xbf")
    assert '#include "stt_models.iss"' in text
    assert re.search(r"^ArchiveExtraction=full$", text, re.M)       # koła NVIDIA to ZIP
    # każdy komunikat w obu językach
    msgs = _messages(text)
    keys = {k for _, k in msgs}
    for k in keys:
        assert ("polish", k) in msgs and ("english", k) in msgs, k
    # format .ok programu (stt_models._ok_data) – te same klucze w tej samej kolejności
    assert '\'{"id": "\' + SttItems[I].Id + \'", "revision": "\'' in text
    assert "SttRoot + '\\whisper\\' + SttItems[I].Id" in text
    assert "{localappdata}\\StudioHD\\models" in text
    # w [Code] żadna linia nie może zaczynać się od „[” – Inno bierze ją za nagłówek sekcji
    code = text.split("\n[Code]\n", 1)[1]
    assert not [ln for ln in code.splitlines() if ln.strip().startswith("[")]
    # pytanie przy odinstalowaniu: domyślnie „Nie”
    assert "MB_YESNO or MB_DEFBUTTON2, IDNO" in text


def test_ok_json_matches_program_format(tmp_path):
    """JSON, który składa instalator (SttOkJson), program uznaje za zainstalowany model."""
    from studio_hd.video import stt_models as SM

    m = SM.model("tiny")
    files = ", ".join(f'"{f["name"]}": "{f["sha256"]}"' for f in m["files"])
    ok = '{"id": "' + m["id"] + '", "revision": "' + m["revision"] + '", "files": {' + files + "}}"
    assert json.loads(ok) == SM._ok_data(m)
    d = SM.item_dir("tiny", tmp_path)
    d.mkdir(parents=True)
    for f in m["files"]:
        with open(d / f["name"], "wb") as fh:
            fh.truncate(f["size"])
    (d / ".ok").write_text(ok, encoding="ascii")
    assert SM.is_installed("tiny", tmp_path)
