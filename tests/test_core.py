"""Testy logiki: filtry, eksport, biblioteka, projekt, layouty, przekształcanie formatów."""
import pytest
from PIL import Image
from PySide6.QtCore import QRectF

from studio_hd.canvas.items import ImageItem, SectionItem, ShapeItem, TextItem, item_from_dict
from studio_hd.core.filters import FILTERS, PRESETS, apply_filters, default_filter, extract_palette, sticker_outline


# ---------------------------------------------------------------- filters
@pytest.mark.parametrize("key", list(FILTERS))
def test_every_filter_keeps_size_and_alpha(key):
    img = Image.new("RGBA", (64, 48), (200, 50, 50, 255))
    img.putpixel((0, 0), (0, 0, 0, 0))
    out = apply_filters(img, [default_filter(key)])
    assert out.size == img.size
    assert out.mode == "RGBA"
    assert out.getpixel((0, 0))[3] == 0 or key == "blur"


def test_filters_are_deterministic_and_disabled_skipped():
    img = Image.new("RGBA", (32, 32), (120, 130, 140, 255))
    f = [default_filter("noise")]
    assert apply_filters(img, f).tobytes() == apply_filters(img, f).tobytes()
    off = dict(default_filter("invert"), enabled=False)
    assert apply_filters(img, [off]).tobytes() == img.tobytes()


def test_grayscale_and_presets():
    img = Image.new("RGBA", (8, 8), (255, 0, 0, 255))
    r, g, b, _ = apply_filters(img, [default_filter("grayscale")]).getpixel((2, 2))
    assert r == g == b
    for preset in PRESETS.values():
        assert apply_filters(img, preset).size == (8, 8)


def test_sticker_outline_and_palette():
    img = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
    img.paste((255, 0, 0, 255), (10, 10, 40, 40))
    out, pad = sticker_outline(img, 6, "#ffffff")
    assert pad > 0 and out.width == 50 + 2 * pad
    assert len(extract_palette(img.convert("RGB"), 3)) >= 1


# ---------------------------------------------------------------- export
def test_export_respects_size_limit(qapp):
    from studio_hd.core.export import encode_limited
    import numpy as np
    noise = Image.fromarray((np.random.default_rng(0).random((720, 1280, 3)) * 255).astype("uint8")).convert("RGBA")
    data, fmt, q, _note = encode_limited(noise, "png", 92, 300_000)
    assert len(data) <= 300_000
    assert fmt == "jpg"


# ---------------------------------------------------------------- assets
def test_asset_library_import_search_tags(sample_images, tmp_path):
    from studio_hd.core.assets_db import AssetLibrary
    lib = AssetLibrary(tmp_path / "lib")
    a = lib.add_file(sample_images[0], tags=["tło", "niebo"])
    b = lib.add_file(sample_images[1])
    assert lib.add_file(sample_images[0]) == a  # deduplikacja
    assert lib.get(b).kind in ("cutout", "icon")
    assert [x.id for x in lib.search("#niebo")] == [a]
    assert [x.id for x in lib.search("cutout")] == [b]
    lib.update(b, favorite=True)
    assert [x.id for x in lib.search(favorites=True)] == [b]
    assert lib.search(color="#1e50a0")[0].id == a
    assert lib.thumb_path(a)
    lib.delete(a)
    assert lib.get(a) is None
    lib.close()


# ---------------------------------------------------------------- items & project
def test_items_roundtrip(qapp, sample_images):
    items = [ShapeItem({"kind": "star", "fill": "#123456"}, 120, 80),
             TextItem({"text": "Ala [ma] kota", "outline1_width": 4}),
             ImageItem.from_file(sample_images[0], 640, 360),
             SectionItem({"role": "title"}, 300, 100)]
    for it in items:
        it.setPos(10, 20)
        it.setRotation(15)
        d = it.to_dict()
        back = item_from_dict(d)
        assert back.to_dict()["props"] == d["props"]
        assert abs(back.pos().x() - 10) < 1e-6 and abs(back.rotation() - 15) < 1e-6


def test_text_fit_and_wrap(qapp):
    t = TextItem({"text": "BARDZO DŁUGI TYTUŁ MINIATURY NA YOUTUBE", "font_size": 120})
    t.fit_into(500, 400)
    assert t.w <= 501 and t.h <= 401


def test_image_crop_keeps_cover(qapp, sample_images):
    img = ImageItem.from_file(sample_images[0], 800, 450)
    img.on_resize(0.5, 1.0, "r", 0, 0.5)
    c = img.content_rect()
    assert c.contains(QRectF(0, 0, img.w, img.h).adjusted(0.5, 0.5, -0.5, -0.5))
    img.zoom_content(2.0)
    img.pan_content(-5000, -5000)
    c = img.content_rect()
    assert c.right() >= img.w - 0.5 and c.bottom() >= img.h - 0.5


def test_project_save_load_and_undo(qapp, sample_images, tmp_path):
    from studio_hd.core.project import Project, new_artboard_data
    p = Project("Test", [new_artboard_data("yt_thumb", master=True)])
    sc = p.master
    sc.add(ImageItem.from_file(sample_images[0], 600, 400), commit="img")
    sc.add(TextItem({"text": "Hej"}), commit="txt")
    assert len(sc.design_items()) == 2
    sc.undo_stack.undo()
    assert len(sc.design_items()) == 1
    sc.undo_stack.redo()
    assert len(sc.design_items()) == 2
    f = p.save(str(tmp_path / "x.shd"))
    q = Project.load(f)
    items = q.master.design_items()
    assert len(items) == 2
    img = next(i for i in items if isinstance(i, ImageItem))
    assert Image.open(img.props["src"]).size == (1600, 900)
    assert q.master.render_image().width() == 1280


# ---------------------------------------------------------------- layouts & reformat
def test_builtin_layouts_load(qapp):
    from studio_hd.canvas.scene import ArtboardScene
    from studio_hd.core.layouts import builtin_layouts, layout_to_artboard, save_user_layout, user_layouts
    from studio_hd.core.formats import FORMATS
    ls = builtin_layouts()
    assert len(ls) >= 20
    assert len({lt["name"] for lt in ls}) == len(ls)
    assert {"yt_thumb", "tiktok", "yt_short"} <= {lt["format"] for lt in ls}
    for lt in ls:
        assert lt["format"] in FORMATS
        sc = ArtboardScene(layout_to_artboard(lt))
        assert len(sc.design_items()) == len(lt["items"])
    save_user_layout("Mój", ArtboardScene(layout_to_artboard(ls[0])).snapshot())
    assert user_layouts()[0]["name"] == "Mój"


def test_builtin_layout_texts_are_visible(qapp):
    """Napisy layoutów mieszczą się w kadrze, nie wchodzą pod interfejs platformy (czas trwania na YT, opis
    i przyciski TikToka/Shorts), a w pionie ich środek przetrwa przycięcie siatki profilu do 3:4."""
    from PySide6.QtCore import QRectF
    from studio_hd.core.formats import FORMATS
    from studio_hd.core.layouts import builtin_layouts
    bad = []
    for lt in builtin_layouts():
        f = FORMATS[lt["format"]]
        frame = QRectF(0, 0, f.w, f.h).adjusted(-2, -2, 2, 2)
        grid = QRectF(0, 240, 1080, 1440) if (f.w, f.h) == (1080, 1920) else frame
        for d in lt["items"]:
            if d["type"] != "text":
                continue
            r = QRectF(d["x"], d["y"], d["w"], d["h"])
            where = f"{lt['name']}: {d['props']['text']!r}"
            if not frame.contains(r):
                bad.append(f"{where} poza kadrem")
            if not grid.contains(r.center()):
                bad.append(f"{where} poza siatką 3:4")
            bad += [f"{where} pod „{c[4]}”" for c in f.covered if r.intersects(QRectF(*c[:4]))]
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("target", ["ig_reel", "ig_post", "ig_portrait", "yt_short", "fb_post", "x_post"])
def test_reformat_keeps_blocks_in_safe_zone(qapp, target):
    from studio_hd.canvas.scene import ArtboardScene
    from studio_hd.core.formats import FORMATS
    from studio_hd.core.layouts import builtin_layouts, layout_to_artboard
    from studio_hd.core.reformat import reformat_artboard
    src = ArtboardScene(layout_to_artboard(builtin_layouts()[0])).snapshot()
    out = reformat_artboard(src, target)
    f = FORMATS[target]
    assert (out["w"], out["h"]) == (f.w, f.h)
    sc = ArtboardScene(out)
    safe = QRectF(*f.safe).adjusted(-2, -2, 2, 2)
    canvas = QRectF(0, 0, f.w, f.h).adjusted(-2, -2, 2, 2)
    for it in sc.design_items():
        b = it.scene_bounds()
        role = it.props.get("role")
        if isinstance(it, TextItem):
            assert safe.contains(b), (target, it.display_name(), b)
        elif role == "background" or (isinstance(it, SectionItem) and it.props["role"] == "background"):
            assert abs(b.width() - f.w) < 2 and abs(b.height() - f.h) < 2
        else:
            assert canvas.contains(b), (target, it.display_name(), b)


def test_version_consistent_across_files():
    """Etap 23: wersja w czterech plikach naraz (+ wpis w CHANGELOG.md z datą)."""
    import re
    from pathlib import Path

    import studio_hd
    root = Path(studio_hd.__file__).resolve().parent.parent
    v = studio_hd.__version__
    assert re.fullmatch(r"\d+\.\d+\.\d+", v)
    assert re.search(rf'^version = "{re.escape(v)}"$', (root / "pyproject.toml").read_text("utf-8"), re.M)
    assert f'#define AppVersion "{v}"' in (root / "packaging" / "installer.iss").read_text("utf-8")
    info = (root / "packaging" / "version_info.txt").read_text("utf-8")
    nums = ", ".join(v.split(".")) + ", 0"
    assert f"filevers=({nums})" in info and f"prodvers=({nums})" in info
    assert f"'FileVersion', '{v}'" in info and f"'ProductVersion', '{v}'" in info
    assert re.search(rf"^## {re.escape(v)} – \d{{4}}-\d{{2}}-\d{{2}}$", (root / "CHANGELOG.md").read_text("utf-8"), re.M)
