# -*- mode: python ; coding: utf-8 -*-
# Budowanie: python -m PyInstaller packaging/studio_hd.spec --noconfirm
from pathlib import Path

ROOT = Path(SPECPATH).parent
PKG = ROOT / "studio_hd"

datas = [
    (str(PKG / "i18n" / "en.json"), "studio_hd/i18n"),
    (str(PKG / "resources"), "studio_hd/resources"),
]

# Moduły Qt, których aplikacja nie używa – mniejszy instalator
EXCLUDES = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DExtras", "PySide6.Qt3DInput", "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation", "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQml", "PySide6.QtQuickWidgets",
    "PySide6.QtMultimediaWidgets", "PySide6.QtCharts",  # QtMultimedia potrzebne: dźwięk w trybie Wideo "PySide6.QtDataVisualization",
    "PySide6.QtGraphs", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtBluetooth", "PySide6.QtNfc",
    "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
    "PySide6.QtTextToSpeech", "PySide6.QtWebSockets", "PySide6.QtHttpServer", "PySide6.QtSpatialAudio",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtNetworkAuth",
    "tkinter", "pytest", "pytestqt", "PyQt5", "PyQt6",
]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=["PySide6.QtSvg"],
    excludes=EXCLUDES,
    noarchive=False,
)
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
