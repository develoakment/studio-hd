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


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIOHD_DATA", str(tmp_path / "data"))
    yield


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
