import os
import sys
from pathlib import Path

import pytest

# Testy nie mogą otwierać okien na ekranie użytkownika – Qt renderuje wszystko poza ekranem.
# (Żeby podejrzeć okna podczas testów: STUDIOHD_TEST_VISIBLE=1)
if not os.environ.get("STUDIOHD_TEST_VISIBLE"):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    # platforma offscreen nie widzi czcionek systemowych – wskazujemy folder czcionek Windows
    _fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if _fonts.is_dir():
        os.environ.setdefault("QT_QPA_FONTDIR", str(_fonts))

# odtwarzanie w testach bez urządzenia audio (zegar ścienny) – testy nie grają dźwięku
os.environ.setdefault("STUDIOHD_NO_AUDIO", "1")
# ocena sprzętu i automatyczne proxy nie startują same w testach (osobne testy je włączają)
os.environ.setdefault("STUDIOHD_NO_HWCHECK", "1")
os.environ.setdefault("STUDIOHD_NO_PROXY", "1")
# testy nie pytają GitHuba o nową wersję (sprawdzanie aktualizacji ma własne testy z podstawionym zapytaniem)
os.environ.setdefault("STUDIOHD_NO_UPDATE_CHECK", "1")
# przycisk „Opublikuj…” nie zależy od tego, czy na tym komputerze jest Publikator (ma własne testy)
os.environ["PUBLIKATOR_DATA"] = str(Path(__file__).parent / "brak-publikatora")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def pytest_collection_modifyitems(config, items):
    """Testy ``@pytest.mark.slow`` (wydajność) tylko z ``STUDIOHD_SLOW=1``."""
    if os.environ.get("STUDIOHD_SLOW") == "1":
        return
    skip = pytest.mark.skip(reason="test wydajności – uruchom z STUDIOHD_SLOW=1")
    for it in items:
        if "slow" in it.keywords:
            it.add_marker(skip)


def pytest_configure(config):
    # jak w programie (studio_hd.gc_guard): automatyczny gc mógłby zwolnić obiekt Qt z poprzedniego testu
    # w wątku renderu albo eksportu – destruktor Qt w obcym wątku kończył się „access violation”
    import gc
    gc.disable()


def pytest_unconfigure(config):
    """Sprzątanie Qt, póki działa Python. Zostawione na wyjście z interpretera wywracało proces mimo „passed”:

    * ``QMimeData`` utworzone w Pythonie (skopiowane klipy, obiekty z Grafiki) platforma offscreen trzyma w obiekcie
      statycznym Qt i niszczy przy wyładowywaniu bibliotek, już po interpreterze – 0xC0000005. Prawdziwy Windows
      tego nie wymaga (dane przejmuje OLE), a ``clear()`` skasowałoby tam schowek użytkownika.
    * Resztki po testach (sceny, dokumenty, pojedyncze widżety) PySide niszczy w ``destroyQCoreApplication``
      w przypadkowej kolejności – czasem „pure virtual call”, 0xC0000409."""
    widgets = sys.modules.get("PySide6.QtWidgets")
    app = widgets.QApplication.instance() if widgets is not None else None
    if app is None:
        return
    if app.platformName() == "offscreen":
        app.clipboard().clear()
    import shiboken6
    from PySide6.QtCore import QObject
    for o in shiboken6.getAllValidWrappers():
        if o is not app and shiboken6.isValid(o) and isinstance(o, QObject) and shiboken6.ownedByPython(o):
            shiboken6.delete(o)


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIOHD_DATA", str(tmp_path / "data"))
    before = _top_windows()
    yield
    import gc
    _close_leftover_players(gc)
    _delete_new_windows(before)
    gc.collect()                   # śmieci testu giną tu, w wątku głównym, a nie w trakcie następnego


def _top_windows() -> set:
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    return set(app.topLevelWidgets()) if app is not None else set()


def _delete_new_windows(before: set) -> None:
    """Okna i dialogi z testu są usuwane po nim. Bez tego zostawały do końca sesji (~2000 okien najwyższego
    poziomu pod koniec pełnego pytest): każde `create_app` → `setStyle` polerowało wszystkie (~1 min na okno),
    a pętla zdarzeń stawała na kilka sekund w trakcie odtwarzania – testy z zegarem ściennym padały.
    Bez `close()`: `MainWindow.closeEvent` przy niezapisanych zmianach pytałby w oknie modalnym."""
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QDialog, QMainWindow
    app = QApplication.instance()
    if app is None:
        return
    for w in app.topLevelWidgets():
        if w in before or w.parentWidget() is not None or not isinstance(w, (QMainWindow, QDialog)):
            continue
        try:
            video = getattr(w, "video", None)
            if video is not None and getattr(video, "player", None) is not None:
                video.close()                  # wątki odtwarzacza, odszumiania i proxy
            w.hide()
            w.deleteLater()
        except RuntimeError:                   # obiekt C++ już usunięty
            pass
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def _close_leftover_players(gc) -> None:
    """Testy nie zamykają okien Trybu Wideo – ich odtwarzacze z działającym wątkiem renderu zostają do końca.
    Qt przy wyjściu z interpretera niszczył taki QThread („Destroyed while thread is still running”) i proces
    kończył się kodem 0xC0000409 mimo „passed”."""
    import sys
    playback = sys.modules.get("studio_hd.video.playback")
    if playback is None:
        return
    for o in gc.get_objects():
        if isinstance(o, playback.Player):
            try:
                if o.render.isRunning():
                    o.close()
            except RuntimeError:           # obiekt C++ już usunięty
                pass


@pytest.fixture
def sample_images(tmp_path):
    from PIL import Image, ImageDraw
    photo = Image.new("RGB", (1600, 900), (30, 80, 160))
    ImageDraw.Draw(photo).rectangle((300, 200, 900, 700), fill=(220, 40, 40))
    p1 = tmp_path / "photo.jpg"
    photo.save(p1)
    cut = Image.new("RGBA", (400, 600), (0, 0, 0, 0))
    ImageDraw.Draw(cut).ellipse((40, 40, 360, 560), fill=(240, 190, 150, 255))
    p2 = tmp_path / "cutout.png"
    cut.save(p2)
    return str(p1), str(p2)
