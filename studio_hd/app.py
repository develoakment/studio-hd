"""Punkt startowy aplikacji."""
from __future__ import annotations

import logging
import os
import sys

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QFontDatabase, QIcon
from PySide6.QtWidgets import QApplication

from studio_hd import APP_NAME, __version__
from studio_hd.i18n import set_language
from studio_hd.paths import RESOURCES_DIR

log = logging.getLogger(__name__)


def load_bundled_fonts() -> None:
    fonts = RESOURCES_DIR / "fonts"
    if fonts.exists():
        for f in [f for f in fonts.iterdir() if f.suffix.lower() in (".ttf", ".otf", ".ttc", ".otc")]:
            QFontDatabase.addApplicationFont(str(f))


def install_qt_translations(app: QApplication, lang: str) -> None:
    """Tłumaczenia standardowych przycisków Qt (Anuluj, Tak, Nie, okna wyboru plików…)."""
    from PySide6.QtCore import QLibraryInfo, QTranslator
    for old in getattr(app, "_studio_translators", []):
        app.removeTranslator(old)
    app._studio_translators = []
    if lang == "en":
        return
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    for name in ("qtbase", "qt"):
        t = QTranslator(app)
        if t.load(f"{name}_{lang}", path):
            app.installTranslator(t)
            app._studio_translators.append(t)
            break


def create_app(argv=None) -> QApplication:
    app = QApplication.instance() or QApplication(argv or sys.argv)
    from studio_hd.gc_guard import install_gc_guard
    install_gc_guard(app)          # obiekty Qt z cyklami giną tylko w wątku GUI (nie w wątku renderu/eksportu)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("StudioHD")
    settings = QSettings("StudioHD", "StudioHD")
    set_language(str(settings.value("language", "pl")))
    from studio_hd.ui.icons import icon
    from studio_hd.ui.theme import accent_of, apply_from_settings
    apply_from_settings(app, settings)          # motyw, akcent i czcionka z Ustawień → Wygląd (etap 17)
    app.setWindowIcon(icon("sparkles", accent_of(settings)))
    load_bundled_fonts()
    install_qt_translations(app, str(settings.value("language", "pl")))
    from studio_hd.ui.tips import install_tips
    install_tips(app)
    from studio_hd.ui.wheel_guard import install_wheel_guard
    install_wheel_guard(app)
    from studio_hd.ui.typing_guard import install_typing_guard
    install_typing_guard(app)                    # AltGr+L = „ł” w polu tekstowym, nie skrót Ctrl+Alt+L
    from studio_hd.ui.title_bar import install_caption_painter
    install_caption_painter(app)                 # dialogi: systemowy pasek w kolorach motywu (Windows 11)
    return app


def selftest(out_dir: str, video: bool = True, encoders: list[str] | None = None) -> int:
    """Szybki test wersji spakowanej: grafika (layout → wariant → eksport → zapis projektu) i Tryb Wideo
    (próbka → sekwencja z napisem i przejściem → eksport 2 s → liczba klatek → zapis/odczyt). Wynik w
    ``selftest.txt``; kod 0 = wszystko działa, 1 = błąd (opis w pliku)."""
    import json
    import traceback
    from pathlib import Path
    from studio_hd.core.export import export_scene
    from studio_hd.core.layouts import builtin_layouts, layout_to_artboard
    from studio_hd.core.project import Project
    from studio_hd.core.reformat import reformat_artboard
    from studio_hd.i18n import tr, set_language
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    lines = [f"Studio-HD {__version__}"]
    rc = 0
    try:
        p = Project("selftest", [layout_to_artboard(builtin_layouts()[0])])
        p.add_scene(reformat_artboard(p.master.snapshot(), "ig_reel"))
        sizes = [export_scene(sc, str(out / f"selftest_{i}.png"), "png").size for i, sc in enumerate(p.scenes)]
        p.save(str(out / "selftest.shd"))
        set_language("en")
        lines.append(f"OK grafika {sizes} {tr('Biblioteka')}")
        if video:
            from studio_hd.video import selftest as VS
            rep = VS.run(out / "video", encoders)
            lines.append("OK wideo " + json.dumps(rep, ensure_ascii=False))
    except Exception:  # noqa: BLE001 - raport do pliku, kod wyjścia 1
        rc = 1
        lines.append("BŁĄD\n" + traceback.format_exc())
    (out / "selftest.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rc


def selftest_main(out_dir: str, encoders: str = "") -> int:
    """``--selftest DIR [koder,koder]`` – dane programu (stan koderów itd.) w ``DIR/data``, nie w bibliotece
    użytkownika. ``koder`` = nazwa z ``video.export.ENCODERS`` albo ``auto``."""
    os.environ.setdefault("STUDIOHD_DATA", os.path.join(os.path.abspath(out_dir), "data"))
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    create_app([sys.argv[0]])
    names = [None if n == "auto" else n for n in encoders.split(",") if n] or None
    return selftest(out_dir, encoders=names)


def main() -> None:
    from studio_hd.launch import main as _main
    _main()


def run_app(supervised: bool) -> int:
    """Właściwy program. Zwraca kod wyjścia."""
    from studio_hd import crash_handler
    from studio_hd.diagnostics import EXIT_STARTUP_FAILED, RunContext, install_qt_message_handler
    ctx = RunContext(os.environ.get("STUDIOHD_RUN_ID"), supervised=supervised)
    crash_handler.install(ctx)
    try:
        install_qt_message_handler()
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app = create_app(sys.argv)
        crash_handler.attach_to_app(app)
        from studio_hd.core.project import cleanup_work_dir
        from studio_hd.ui.main_window import MainWindow
        cleanup_work_dir()
        from studio_hd import update_check
        update_check.cleanup_downloads()
        _mark_running()
        try:  # pliki usuniętych assetów (żaden projekt nie jest jeszcze otwarty, więc to bezpieczne)
            from studio_hd.core.assets_db import AssetLibrary
            lib = AssetLibrary()
            lib.cleanup_orphans()
            from studio_hd.paths import RESOURCES_DIR
            lib.seed_sfx_pack(RESOURCES_DIR / "sfx")   # wbudowane efekty dźwiękowe (CC0) – raz na wersję
            lib.close()
        except Exception:
            log.exception("Sprzątanie plików usuniętych assetów nie powiodło się")
        crash_test = os.environ.get("STUDIOHD_CRASH_TEST", "")
        if crash_test == "startup":
            raise RuntimeError("Testowy błąd uruchamiania (STUDIOHD_CRASH_TEST=startup)")
        win = MainWindow()
        crash_handler.set_main_window(win)
        ctx.set_phase("running")
        # raport poprzedniej awarii – przed oknem powitalnym (okno główne jeszcze ukryte → bez rodzica)
        crash_handler.report_previous_crash()
        if crash_test:
            _schedule_crash_test(crash_test)
        win.auto_check_updates()       # w tle; okno nowej wersji pojawi się nad oknem powitalnym albo głównym
        if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".shd"):
            win.show()
            if not win.open_path(sys.argv[1]) and win.project is None and not win.start():
                win.hide()
                ctx.finish(0)
                return 0
        elif not win.start(startup=True):   # okno powitalne zamknięte bez wyboru = wyjście z programu (etap 13)
            log.info("Okno powitalne zamknięte – koniec")
            ctx.finish(0)
            return 0
        else:
            win.show()                 # okno główne dopiero po wyborze trybu i formatu
    except Exception:
        crash_handler.startup_failed(*sys.exc_info())
        ctx.finish(EXIT_STARTUP_FAILED)
        return EXIT_STARTUP_FAILED
    rc = app.exec()
    ctx.finish(rc)
    return rc


def _mark_running() -> None:
    """Muteks istniejący tak długo jak program – aktualizacja uruchomiona z jednego okna czeka, aż zamkniesz
    pozostałe, zamiast zamykać je z niezapisanymi projektami (``InitializeSetup`` w ``packaging/installer.iss``)."""
    if os.name == "nt" and getattr(sys, "frozen", False):
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, "StudioHD-Running")     # uchwyt zwalnia koniec procesu


def _schedule_crash_test(kind: str) -> None:
    """Sprawdzenie obsługi awarii: STUDIOHD_CRASH_TEST=native | error | startup."""
    from PySide6.QtCore import QTimer
    log.warning("Zaplanowano testową awarię: %s", kind)
    if kind == "native":  # prawdziwe naruszenie pamięci (ctypes.string_at(0) zostałby złapany jako OSError)
        import faulthandler
        QTimer.singleShot(1500, faulthandler._read_null)
    elif kind == "error":
        QTimer.singleShot(1500, lambda: 1 / 0)


__all__ = ["main", "create_app", "QIcon"]
