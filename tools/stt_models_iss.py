"""Generuje ``packaging/stt_models.iss`` z manifestu modeli mowy (``studio_hd/resources/stt/models.json``, etap 31).

Użycie: python tools/stt_models_iss.py [--check]

Instalator (Inno Setup) nie czyta JSON-a – dostaje ten sam manifest jako kod Pascala (tablice modeli, plików i
plików do wypakowania z pakietu NVIDIA) i teksty ``[CustomMessages]`` (nazwy, opisy PL / EN). Plik jest
commitowany (instalator da się zbudować bez Pythona); ``tests/test_packaging_stt.py`` pilnuje, że zgadza się z
manifestem, a ``packaging/build.ps1`` generuje go od nowa przed ISCC.

``--check`` – nic nie zapisuje, kod wyjścia 1, gdy plik jest nieaktualny.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "studio_hd" / "resources" / "stt" / "models.json"
OUT = ROOT / "packaging" / "stt_models.iss"
LANGS = (("polish", "pl"), ("english", "en"))


def hardware(speed: int) -> str:
    """Dla jakiego komputera (klucz komunikatu ``SttHw<…>`` w ``installer.iss``) – z szybkości na procesorze."""
    if speed >= 5:
        return "Any"            # każdy komputer, też słaby laptop
    if speed >= 4:
        return "Cpu"            # każdy komputer
    if speed >= 2:
        return "Strong"         # mocny procesor albo karta NVIDIA
    return "Nvidia"             # karta NVIDIA


def _pas(s: str) -> str:
    """Stała napisowa Pascala."""
    return "'" + str(s).replace("'", "''") + "'"


def _msg(s: str) -> str:
    """Wartość ``[CustomMessages]`` – jedna linia, ``%`` to znak formatu Inno."""
    return " ".join(str(s).split()).replace("%", "%%")


def items(manifest: dict) -> list[dict]:
    """Modele od najmniejszego, potem pakiety (NVIDIA)."""
    models = sorted(manifest["models"], key=lambda m: int(m["size_bytes"]))
    return [dict(m, pack=False) for m in models] + [dict(p, pack=True) for p in manifest.get("packs", [])]


def generate(manifest: dict) -> str:
    its = items(manifest)
    files = [(i, f) for i, it in enumerate(its) for f in it["files"]]
    extracts = [(fi, e) for fi, (_, f) in enumerate(files) for e in f.get("extract", [])]
    default = manifest.get("default", {})
    out = [
        "; Wygenerowane przez tools/stt_models_iss.py z studio_hd/resources/stt/models.json – nie edytuj ręcznie.",
        f"; Manifest: wersja {manifest.get('version')}, {manifest.get('generated')}.",
        "",
        "[CustomMessages]",
    ]
    for i, it in enumerate(its):
        for lang, code in LANGS:
            name = it["name"][code] if isinstance(it["name"], dict) else it["name"]
            out.append(f"{lang}.SttName{i}={_msg(name)}")
            out.append(f"{lang}.SttDesc{i}={_msg(it['desc'][code])}")
    out += [
        "",
        "[Code]",
        "const",
        f"  SttItemCount = {len(its)};",
        f"  SttFileCount = {len(files)};",
        f"  SttExtractCount = {max(1, len(extracts))};",
        f"  SttDefaultGpu = {_pas(default.get('gpu', ''))};",
        f"  SttDefaultCpu = {_pas(default.get('cpu', ''))};",
        "",
        "type",
        "  TSttItem = record",
        "    Id, Revision, Hw: String;",
        "    Pack, Translate: Boolean;",
        "    Quality, Speed, FirstFile, FileCount: Integer;",
        "    SizeBytes, InstalledBytes: Int64;",
        "  end;",
        "  TSttFile = record",
        "    Name, Url, Sha256: String;",
        "    Size: Int64;",
        "    FirstExtract, ExtractCount: Integer;",
        "  end;",
        "  TSttExtract = record",
        "    Name, Member: String;",
        "    Size: Int64;",
        "  end;",
        "",
        "var",
        "  SttItems: array of TSttItem;",
        "  SttFiles: array of TSttFile;",
        "  SttExtracts: array of TSttExtract;",
        "",
        "procedure SttLoadManifest;",
        "begin",
        "  SetArrayLength(SttItems, SttItemCount);",
        "  SetArrayLength(SttFiles, SttFileCount);",
        "  SetArrayLength(SttExtracts, SttExtractCount);",
    ]
    fi = 0
    for i, it in enumerate(its):
        n = len(it["files"])
        size = int(it["size_bytes"])
        out += [
            f"  SttItems[{i}].Id := {_pas(it['id'])};",
            f"  SttItems[{i}].Revision := {_pas(it.get('revision', ''))};",
            f"  SttItems[{i}].Hw := {_pas('' if it['pack'] else hardware(int(it.get('speed', 3))))};",
            f"  SttItems[{i}].Pack := {'True' if it['pack'] else 'False'};",
            f"  SttItems[{i}].Translate := {'True' if it.get('translate') else 'False'};",
            f"  SttItems[{i}].Quality := {int(it.get('quality', 0))};",
            f"  SttItems[{i}].Speed := {int(it.get('speed', 0))};",
            f"  SttItems[{i}].FirstFile := {fi};",
            f"  SttItems[{i}].FileCount := {n};",
            f"  SttItems[{i}].SizeBytes := {size};",
            f"  SttItems[{i}].InstalledBytes := {int(it.get('installed_bytes', size))};",
        ]
        fi += n
    ei = 0
    for k, (_, f) in enumerate(files):
        ex = f.get("extract", [])
        out += [
            f"  SttFiles[{k}].Name := {_pas(f['name'])};",
            f"  SttFiles[{k}].Url := {_pas(f['url'])};",
            f"  SttFiles[{k}].Sha256 := {_pas(f['sha256'])};",
            f"  SttFiles[{k}].Size := {int(f['size'])};",
            f"  SttFiles[{k}].FirstExtract := {ei};",
            f"  SttFiles[{k}].ExtractCount := {len(ex)};",
        ]
        ei += len(ex)
    for k, (_, e) in enumerate(extracts):
        out += [
            f"  SttExtracts[{k}].Name := {_pas(e['name'])};",
            f"  SttExtracts[{k}].Member := {_pas(e['member'])};",
            f"  SttExtracts[{k}].Size := {int(e['size'])};",
        ]
    out += ["end;", ""]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    text = generate(manifest)
    data = "\ufeff" + text            # Inno Setup czyta UTF-8 z BOM (polskie znaki w opisach)
    current = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
    current = current.replace("\r\n", "\n")     # CRLF po pobraniu z gita
    if "--check" in argv:
        if current.lstrip(chr(0xFEFF)) != text:
            print(f"{OUT} jest nieaktualny – uruchom: python tools/stt_models_iss.py")
            return 1
        print("stt_models.iss aktualny")
        return 0
    if current != data:
        OUT.write_text(data, encoding="utf-8", newline="\n")
        print(f"Zapisano {OUT}")
    else:
        print("stt_models.iss bez zmian")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
