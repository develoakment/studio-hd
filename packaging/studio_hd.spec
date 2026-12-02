# -*- mode: python ; coding: utf-8 -*-
# Budowanie: python -m PyInstaller packaging/studio_hd.spec --noconfirm
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).parent
PKG = ROOT / "studio_hd"

datas = [
    (str(PKG / "i18n" / "en.json"), "studio_hd/i18n"),
    (str(PKG / "resources"), "studio_hd/resources"),
    # licencje także w paczce (okno „O programie” pokazuje je bez instalatora, np. w wersji przenośnej)
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "THIRD-PARTY-LICENSES.md"), "."),
]

# Moduły Qt, których aplikacja nie używa – mniejszy instalator
EXCLUDES = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DExtras", "PySide6.Qt3DInput", "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation", "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQml", "PySide6.QtQuickWidgets",
    # PySide6.QtMultimedia zostaje – dźwięk w Trybie Wideo (QAudioSink + wtyczki multimedia/)
    "PySide6.QtMultimediaWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtGraphs", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtBluetooth", "PySide6.QtNfc",
    "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
    "PySide6.QtTextToSpeech", "PySide6.QtWebSockets", "PySide6.QtHttpServer", "PySide6.QtSpatialAudio",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtNetworkAuth",
    "tkinter", "pytest", "pytestqt", "PyQt5", "PyQt6", "onnxruntime",
    # huggingface_hub (wymagany przez faster_whisper) importuje hf_xet tylko przy pobieraniu z Hub – modele
    # pobiera stt_models po HTTPS, więc hf_xet (ok. 9 MB z własnym OpenSSL) jest zbędny
    "hf_xet",
]

# PyAV: hook z pyinstaller-hooks-contrib zbiera submoduły Cython i biblioteki FFmpeg (av.libs, ok. 67 MB);
# jawnie dopisujemy to, co ładowane leniwie (import av w funkcjach) – na wypadek starszego hooka.
hiddenimports = ["PySide6.QtSvg", "PySide6.QtMultimedia", "fractions", "dataclasses", "uuid",
                 *collect_submodules("av"), *collect_submodules("studio_hd"),
                 *collect_submodules("ctranslate2"), *collect_submodules("faster_whisper")]

# Rozpoznawanie mowy (etap 29): CTranslate2 ładuje ctranslate2.dll, libiomp5md.dll i cudnn64_9.dll (nakładka)
# z folderu pakietu – trafiają do _internal/ctranslate2. Biblioteki CUDA (cuBLAS, cuDNN, ok. 1,5 GB) nie są
# w instalatorze – to osobny „Pakiet przyspieszenia NVIDIA” pobierany w Ustawieniach.
# faster_whisper/assets (Silero VAD, .onnx) pomijamy: vad_filter=False, własne VAD, onnxruntime wykluczony.
binaries = collect_dynamic_libs("ctranslate2")

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=EXCLUDES,
    noarchive=False,
)

# Pliki z PySide6, których program nie używa (ok. 45 MB):
# - opengl32sw.dll – programowy OpenGL (Mesa); interfejs rysuje bez OpenGL (QtOpenGL wykluczony),
# - backend FFmpeg Qt Multimedia (wtyczka + własne biblioteki FFmpeg Qt) – Qt służy tylko do wyjścia dźwięku
#   (QAudioSink, wtyczka windowsmediaplugin); wideo dekoduje i koduje PyAV z własnym FFmpeg (av.libs),
# - tłumaczenia Qt poza polskim i angielskim.
# ``--selftest`` sprawdza wyjście dźwięku, więc brak potrzebnej wtyczki wyjdzie przy budowaniu.
_DROP = {"pyside6/opengl32sw.dll", "pyside6/plugins/multimedia/ffmpegmediaplugin.dll", "pyside6/avcodec-63.dll",
         "pyside6/avformat-63.dll", "pyside6/avutil-61.dll", "pyside6/swresample-7.dll", "pyside6/swscale-10.dll"}


def _keep(entry) -> bool:
    dest = entry[0].replace("\\", "/").lower()
    if dest in _DROP:
        return False
    if dest.startswith("pyside6/translations/") and dest.endswith(".qm"):
        return dest.endswith(("_pl.qm", "_en.qm"))
    return True


a.binaries = [e for e in a.binaries if _keep(e)]
a.datas = [e for e in a.datas if _keep(e)]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Studio-HD",
    console=False,
    icon=str(ROOT / "packaging" / "studio_hd.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
    upx=False,
)

coll = COLLECT(exe, a.binaries, a.datas, name="Studio-HD", upx=False)
