"""Animacje social media (CTA): Subskrybuj / Obserwuj, karta kanału z awatarem, reakcje i pasek – renderowanie
klatka po klatce, profil z Ustawień, kompozytor i eksport, zapis projektu z awatarem, zakładka Social."""
from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QImage

from studio_hd.video import cta as C
from studio_hd.video import transform as T
from studio_hd.video.compositor import Compositor
from studio_hd.video.media import probe
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks
from tests.media_samples import make_video

S = s_to_ticks(1)
PROFILE = {"name": "Studio HD Gaming", "handle": "studiohd", "count": "12,3 tys.", "avatar": ""}


@pytest.fixture(scope="module")
def clip2(tmp_path_factory):
    return make_video(tmp_path_factory.mktemp("cta") / "gra.mp4", seconds=2, fps=30, size=(320, 180))


@pytest.fixture
def avatar(tmp_path):
    img = QImage(200, 200, QImage.Format.Format_RGB32)
    img.fill(QColor(20, 200, 40))
    path = tmp_path / "av.png"
    img.save(str(path))
    return str(path)


def _opaque(img: QImage) -> int:
    """Liczba nieprzezroczystych pikseli (co czwarty w obu osiach – szybko)."""
    return sum(1 for y in range(0, img.height(), 4) for x in range(0, img.width(), 4) if img.pixelColor(x, y).alpha())


def _frame(spec: dict, t: float, w: int = 380, h: int | None = None):
    tw, th = C.TEMPLATES[spec["template"]].size
    h = h or int(round(w * th / tw))
    return C.render_frame(spec, t, C.TEMPLATES[spec["template"]].dur, w, h, C.AvatarCache())


# ---------------------------------------------------------------- model i renderowanie
@pytest.mark.parametrize("tid", list(C.TEMPLATES))
def test_every_template_and_platform_renders_and_changes_on_click(qapp, tid):
    T_ = C.TEMPLATES[tid]
    for plat in C.PLATFORMS:
        spec = C.make_spec(tid, plat, PROFILE)
        tc = C.click_time(spec, T_.dur)
        before, mx, my = _frame(spec, tc - 0.1)
        after, _mx, _my = _frame(spec, tc + 1.0 + (1.7 if tid == "combo" else 0.0))
        assert mx > 0 and my > 0
        assert _opaque(before) > 50 and _opaque(after) > 50, (tid, plat)
        assert before != after, (tid, plat)                      # kliknięcie zmienia obraz (stan, kolor, licznik)
    spec = C.make_spec(tid, "youtube", PROFILE)
    assert _opaque(_frame(spec, 0.0)[0]) < _opaque(_frame(spec, 0.8)[0])     # wejście z niczego
    assert _opaque(_frame(spec, T_.dur)[0]) == 0                             # wyjście do zera


def test_render_is_deterministic_and_cached(qapp):
    spec = C.make_spec("button", "youtube", PROFILE)
    a = _frame(spec, 1.4)[0]
    b = _frame(spec, 1.4)[0]
    assert a == b
    r = C.CtaRenderer()
    r.render(spec, 1.400, 4.5, 300, 87)
    r.render(spec, 1.401, 4.5, 300, 87)                          # ta sama klatka @60 – z bufora
    assert r.renders == 1
    r.render(spec, 1.5, 4.5, 300, 87)
    assert r.renders == 2


def test_spec_texts_platform_and_template_switch(qapp):
    yt = C.make_spec("button", "youtube", PROFILE)
    assert (yt["text"], yt["done"], yt["accent"], yt["bell"], yt["icon"]) == \
        ("SUBSKRYBUJ", "SUBSKRYBUJESZ", "#e62117", True, "thumb")
    tt = C.with_platform(yt, "tiktok", {"name": "X"})
    assert (tt["text"], tt["done"], tt["icon"], tt["profile"]["name"]) == ("Obserwuj", "Obserwujesz", "heart", "X")
    own = dict(yt, text="DOŁĄCZ", click_at=2.0)
    tt2 = C.with_platform(own, "tiktok")
    assert tt2["text"] == "DOŁĄCZ" and tt2["done"] == "Obserwujesz" and tt2["click_at"] == 2.0
    card = C.with_template(own, "card")
    assert card["template"] == "card" and card["text"] == "DOŁĄCZ" and card["profile"]["name"] == PROFILE["name"]
    like = C.with_template(yt, "like")
    assert like["text"] == "" and like["icon"] == "thumb"
    assert C.make_spec("nope", "nope")["template"] == C.DEFAULT_TEMPLATE
    assert C.click_time({"click_at": 99}, 4.0) == pytest.approx(3.0)        # zawsze przed wyjściem
    assert C.format_count(1234) == "1 234" and C.format_count(12345) == "12,3 tys."
    assert C.format_count(2_500_000) == "2,5 mln"
    assert C.handle_text({"handle": "abc"}) == "@abc" and C.handle_text({"handle": "@abc"}) == "@abc"


def test_initial_rect_landscape_and_vertical():
    x, y, w, h = C.initial_rect("button", 1920, 1080)
    assert w == pytest.approx(1920 * 0.38) and y + h <= 1080 and x == pytest.approx((1920 - w) / 2)
    _x, _y, w2, h2 = C.initial_rect("button", 1080, 1920)
    assert w2 > 1080 * 0.6 and w2 / h2 == pytest.approx(760 / 220)          # pion: większe, proporcje bez zmian
    x3, _y3, _w3, _h3 = C.initial_rect("card", 1920, 1080)
    assert x3 == pytest.approx(1920 * 0.05)                                  # karta – lewy dół


def test_avatar_drawn_in_circle_and_initials_without(qapp, avatar):
    spec = C.make_spec("avatar_follow", "tiktok", dict(PROFILE, avatar=avatar))
    img, mx, my = _frame(spec, 3.0, 360, 440)
    c = img.pixelColor(int(mx + 180), int(my + 160))                       # środek koła awatara
    assert (c.red(), c.green(), c.blue()) == pytest.approx((20, 200, 40), abs=6)
    plain = C.make_spec("avatar_follow", "tiktok", dict(PROFILE, avatar=str(Path(avatar).with_name("brak.png"))))
    img2, mx2, my2 = _frame(plain, 3.0, 360, 440)
    c2 = img2.pixelColor(int(mx2 + 180 - 100), int(my2 + 160))           # obok liter
    assert c2.green() < 150                                                  # koło w kolorze platformy z inicjałami


def test_profile_from_settings_falls_back_to_shared(tmp_path, avatar):
    s = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    s.setValue("social/default/name", "Wspólna")
    s.setValue("social/default/avatar", avatar)
    s.setValue("social/youtube/name", "Kanał YT")
    s.setValue("social/tiktok/avatar", str(tmp_path / "zniknal.png"))    # plik usunięty – wspólny awatar
    yt = C.profile_from_settings(s, "youtube")
    tt = C.profile_from_settings(s, "tiktok")
    assert yt["name"] == "Kanał YT" and yt["avatar"] == avatar
    assert tt["name"] == "Wspólna" and tt["avatar"] == avatar
    assert C.profile_from_settings(None, "youtube") == C.empty_profile()


# ---------------------------------------------------------------- kompozytor, eksport, projekt
def _seq(clip, w=640, h=360):
    ref = MediaRef("m1", str(clip), "s", probe(clip))
    seq = Sequence.create(fps=30, width=w, height=h)
    seq.insert_media(ref)
    return seq, MediaPool([ref])


def _add_cta(seq, tid="button", plat="youtube", profile=None, dur=2.0):
    spec = C.make_spec(tid, plat, profile or PROFILE)
    spec["click_at"] = 0.6
    c = seq.insert_element(C.element_data(tid), 0, int(dur * S), name=C.label(spec))
    c.props["cta"] = spec
    c.props["rect"] = C.initial_rect(tid, seq.width, seq.height)
    return c


def test_compositor_draws_cta_frames(clip2, qapp):
    seq, pool = _seq(clip2)
    c = _add_cta(seq)
    assert C.is_cta(c) and not T.is_identity(seq, c, pool)
    comp = Compositor(pool)
    try:
        x, y, w, h = c.props["rect"]
        frames = [comp.render(seq, int(t * S)) for t in (0.3, 0.5, 1.2)]
        cx, cy = int(x + w * 0.3), int(y + h / 2 + h * 0.2)       # przycisk pod tekstem
        reds = [f.pixelColor(cx, cy).red() for f in frames]
        assert reds[1] > 180 and frames[1].pixelColor(cx, cy).green() < 80      # czerwony przycisk przed kliknięciem
        assert frames[2].pixelColor(cx, cy).red() < 120                           # szary po kliknięciu
        assert comp.cta.renders >= 3 and comp.elements.renders == 0
    finally:
        comp.close()


def test_export_with_cta(clip2, tmp_path, qapp):
    from studio_hd.video import export as E
    seq, pool = _seq(clip2, 320, 180)
    _add_cta(seq, "combo", "tiktok", dur=2.0)
    out = tmp_path / "cta.mp4"
    res = E.export_sequence(E.ExportJob(seq, pool, str(out)))
    assert res.frames == 60 and probe(out).duration == pytest.approx(2.0, abs=0.1)


def test_project_roundtrip_packs_avatar(qapp, tmp_path, avatar):
    from studio_hd.core.project import Project, new_artboard_data
    p = Project("P", [new_artboard_data("yt_thumb", master=True)])
    seq = Sequence.create()
    _add_cta(seq, "card", "youtube", dict(PROFILE, avatar=avatar))
    p.sequences.append(seq)
    path = p.save(str(tmp_path / "p.shd"))
    Path(avatar).unlink()                                     # oryginał znika – awatar jedzie w projekcie
    q = Project.load(path)
    spec = q.sequences[0].tracks_of("overlay")[0].clips[0].props["cta"]
    src = spec["profile"]["avatar"]
    assert src != avatar and Path(src).is_file()
    assert spec["profile"]["name"] == PROFILE["name"]


# ---------------------------------------------------------------- interfejs
def test_social_tab_insert_inspector_and_undo(qapp, tmp_path, clip2, avatar):
    from studio_hd.ui.video.cta_panel import CtaPanel
    from tests.test_ui import _all_buttons_without_tip
    from tests.test_video_overlays import _video_window
    w, ws = _video_window(tmp_path, clip2)
    ws.settings.setValue("social/youtube/name", "Mój kanał")
    ws.settings.setValue("social/default/avatar", avatar)
    ws.library.set_tab("social")
    assert isinstance(ws.library.social, CtaPanel) and ws.library.social is ws.social
    assert _all_buttons_without_tip(ws.library) == []
    ws.social.set_platform("youtube")
    assert ws.social.buttons["card"].payload == b"cta:card:youtube"
    n = ws.doc.undo_stack.count()
    new = ws.insert_item("cta:card:youtube", at=0)
    assert len(new) == 1 and ws.doc.undo_stack.count() == n + 1               # jeden krok cofania
    c = ws.selected_visual_clip()
    spec = c.props["cta"]
    assert spec["profile"]["name"] == "Mój kanał" and spec["profile"]["avatar"] == avatar
    assert c.props["rect"] == pytest.approx(C.initial_rect("card", ws.seq.width, ws.seq.height))
    assert c.duration == s_to_ticks(C.TEMPLATES["card"].dur) or abs(c.duration - s_to_ticks(5.0)) < S / 30
    ins = ws.inspector
    assert ins.tab_keys()[0] == "cta" and ins.current_tab() == "cta" and "text" not in ins.tab_keys()
    assert _all_buttons_without_tip(ins) == []
    tab = ins.p_cta
    tab.done.setText("JESTEŚ Z NAMI")
    tab._timers["done"].timeout.emit()
    assert ws.selected_visual_clip().props["cta"]["done"] == "JESTEŚ Z NAMI"
    r0 = T.clip_rect(ws.seq, c, ws.doc.pool)
    tab.template.setCurrentIndex(tab.template.findData("button"))
    tab._apply_template(0)
    c = ws.selected_visual_clip()
    r1 = c.props["rect"]
    assert c.props["cta"]["template"] == "button" and c.props["cta"]["done"] == "JESTEŚ Z NAMI"
    assert r1[0] + r1[2] / 2 == pytest.approx(r0[0] + r0[2] / 2)               # środek zostaje
    assert r1[2] / r1[3] == pytest.approx(760 / 220)
    tab.platform.setCurrentIndex(tab.platform.findData("tiktok"))
    tab._apply_platform(0)
    c = ws.selected_visual_clip()
    assert c.props["cta"]["platform"] == "tiktok" and c.props["cta"]["text"] == "Obserwuj"
    ws.doc.undo_stack.undo()
    assert ws.selected_visual_clip().props["cta"]["platform"] == "youtube"
    ws._edit_text(c.uid)                                       # dwuklik na podglądzie – zakładka Social
    assert ins.current_tab() == "cta"
    w.project.mark_saved()
    w.close()


def test_settings_social_page_saves_profile(qapp, tmp_path, avatar):
    from studio_hd.ui.settings_dialog import SettingsDialog, import_avatar
    s = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    dlg = SettingsDialog(s)
    page = dlg.page("social")
    page.rows["youtube"]["name"].setText("  Kanał  ")
    page.rows["default"]["handle"].setText("@ja")
    saved = import_avatar(avatar, "youtube")
    assert saved and Path(saved).is_file() and QImage(saved).width() == 200
    page.rows["youtube"]["avatar"].set_path(saved, True)
    assert dlg.b_apply.isEnabled()
    dlg.apply_now()
    assert s.value("social/youtube/name") == "Kanał" and s.value("social/default/handle") == "@ja"
    assert s.value("social/youtube/avatar") == saved
    prof = C.profile_from_settings(s, "youtube")
    assert prof == {"name": "Kanał", "handle": "@ja", "count": "", "avatar": saved}
    dlg.deleteLater()


# ---------------------------------------------------------------- wersje językowe i zapisane domyślne
def _ini(tmp_path, name="s.ini") -> QSettings:
    return QSettings(str(tmp_path / name), QSettings.Format.IniFormat)


def _ctas(ws) -> list[dict]:
    from studio_hd.video.edit import all_clips
    return [c.props["cta"] for _t, c in all_clips(ws.seq) if C.is_cta(c)]


def test_language_versions_texts_numbers_and_render(qapp):
    assert set(C.STRINGS) == set(C.LANGS) == set(C.NUMBERS)
    assert all(set(v) >= set(C.TEXT_KEYS) | {"channel", "you"} and all(v.values()) for v in C.STRINGS.values())
    en = C.make_spec("button", "youtube", PROFILE, "en")
    assert (en["lang"], en["text"], en["done"]) == ("en", "SUBSCRIBE", "SUBSCRIBED")
    de = C.make_spec("card", "tiktok", PROFILE, "de")
    assert (de["text"], de["done"], de["audience"]) == ("Folgen", "Gefolgt", "Follower")
    assert C.make_spec("comment", "youtube", None, "es")["comment"].startswith("¡")
    assert C.make_spec("share", "youtube", None, "fr")["text"] == "Partager"
    assert C.format_count(12345, "en") == "12.3K" and C.format_count(1234, "de") == "1.234"
    assert C.format_count(2_500_000, "de") == "2,5 Mio."
    old = C.make_spec("button", "youtube")
    del old["lang"]                                            # klip z 2.2.5 – język interfejsu
    assert C.spec_lang(old) == "pl"
    pl = C.make_spec("card", "youtube", PROFILE, "pl")
    assert _frame(pl, 2.0)[0] != _frame(dict(pl, audience="widzów"), 2.0)[0]


def test_with_lang_remembers_own_texts_per_language(qapp):
    pl = C.make_spec("button", "youtube", PROFILE, "pl")
    pl["text"] = "DOŁĄCZ"
    en = C.with_lang(pl, "en")
    assert (en["lang"], en["text"], en["done"]) == ("en", "SUBSCRIBE", "SUBSCRIBED")
    assert en["versions"] == {"pl": {"text": "DOŁĄCZ"}}
    en["done"] = "THANKS!"
    back = C.with_lang(en, "pl")
    assert (back["text"], back["done"]) == ("DOŁĄCZ", "SUBSKRYBUJESZ")
    assert C.with_lang(back, "en")["done"] == "THANKS!"
    assert C.with_lang(pl, "xx") is pl
    tt = C.with_platform(en, "tiktok")                         # platforma zachowuje język
    assert (tt["lang"], tt["text"]) == ("en", "Follow")


def test_lang_pack_presets_and_spec_from_settings(tmp_path):
    s = _ini(tmp_path)
    assert C.current_lang(s) == "pl"
    s.setValue("social/lang", "en")
    s.setValue("social/texts/en/subscribe", "JOIN US")
    s.setValue("social/youtube/name", "Kanał")
    spec = C.spec_from_settings(s, "button", "youtube")
    assert (spec["lang"], spec["text"], spec["done"], spec["profile"]["name"]) == \
        ("en", "JOIN US", "SUBSCRIBED", "Kanał")
    assert C.spec_from_settings(s, "button", "youtube", "pl")["text"] == "SUBSKRYBUJ"
    # „Zapisz jako domyślne” – wygląd bez języka, teksty osobno dla języków
    own = dict(spec, accent="#123456", cursor=False, click_at=2.2, text="HIT IT")
    C.save_preset(s, own)
    pl = dict(C.spec_from_settings(s, "button", "youtube", "pl"), done="JESTEŚ!")
    C.save_preset(s, pl)
    assert C.has_preset(s, "button", "youtube") and not C.has_preset(s, "card", "youtube")
    assert C.preset_count(s) == 1
    s.sync()
    s2 = _ini(tmp_path)                                         # nowe uruchomienie – z dysku
    en2 = C.spec_from_settings(s2, "button", "youtube")
    assert (en2["accent"], en2["cursor"], en2["click_at"], en2["text"]) == ("#123456", False, 2.2, "HIT IT")
    pl2 = C.spec_from_settings(s2, "button", "youtube", "pl")
    assert (pl2["text"], pl2["done"], pl2["accent"]) == ("SUBSKRYBUJ", "JESTEŚ!", "#123456")
    assert C.spec_from_settings(s2, "button", "tiktok")["accent"] == C.PLATFORMS["tiktok"].accent
    # zmiana platformy w klipie bierze domyślne nowej platformy, własne zmiany zostają
    dfl = C.settings_defaults(s2)
    tt = C.with_platform(dict(en2, likes=7), "tiktok", None, dfl)
    assert (tt["accent"], tt["text"], tt["likes"]) == (C.PLATFORMS["tiktok"].accent, "Follow", 7)
    C.clear_preset(s2, "button", "youtube")
    assert C.preset_count(s2) == 0 and C.spec_from_settings(s2, "button", "youtube")["cursor"] is True
    s2.setValue("social/preset/card/youtube", "{zepsute")
    assert C.load_preset(s2, "card", "youtube") == {}
    C.clear_all_presets(s2)
    assert C.preset_count(s2) == 0


def test_social_language_save_default_and_lang_to_all(qapp, tmp_path, clip2):
    from tests.test_ui import _all_buttons_without_tip
    from tests.test_video_overlays import _video_window
    w, ws = _video_window(tmp_path, clip2)
    ws.library.set_tab("social")
    ws.social.set_platform("youtube")
    ws.social.set_lang("de")
    assert ws.settings.value("social/lang") == "de"
    assert ws.social._specs["button"]["text"] == "ABONNIEREN"
    ws.insert_item("cta:button:youtube", at=0)
    c = ws.selected_visual_clip()
    assert (c.props["cta"]["lang"], c.props["cta"]["text"]) == ("de", "ABONNIEREN")
    tab = ws.inspector.p_cta
    assert _all_buttons_without_tip(ws.inspector) == [] and not tab.b_forget.isEnabled()
    tab.text.setText("JETZT ABONNIEREN")
    tab._timers["text"].timeout.emit()
    tab.toggles["cursor"].setChecked(False)
    tab.save_default()
    assert tab.b_forget.isEnabled() and C.has_preset(ws.settings, "button", "youtube", "de")
    assert ws.social._specs["button"]["text"] == "JETZT ABONNIEREN"           # miniatura z zapisanych
    ws.insert_item("cta:button:youtube", at=S * 5)
    c2 = ws.selected_visual_clip()
    assert (c2.props["cta"]["text"], c2.props["cta"]["cursor"]) == ("JETZT ABONNIEREN", False)
    ws.insert_item("cta:like:youtube", at=S * 10)
    tab.lang.setCurrentIndex(tab.lang.findData("en"))
    tab._apply_lang(0)
    assert ws.selected_visual_clip().props["cta"]["lang"] == "en"
    n = ws.doc.undo_stack.count()
    assert tab.lang_to_all() == 2 and ws.doc.undo_stack.count() == n + 1       # jeden krok cofania
    specs = _ctas(ws)
    assert {s["lang"] for s in specs} == {"en"}
    assert {s["text"] for s in specs if s["template"] == "button"} == {"SUBSCRIBE"}
    ws.doc.undo_stack.undo()
    assert sorted(s["lang"] for s in _ctas(ws)) == ["de", "de", "en"]
    ws.timeline.select({c2.uid})
    assert tab._spec()["template"] == "button"
    tab.forget_default()
    assert not C.has_preset(ws.settings, "button", "youtube") and not tab.b_forget.isEnabled()
    w.project.mark_saved()
    w.close()


def test_settings_social_page_language_texts(qapp, tmp_path):
    from studio_hd.ui.settings_dialog import SettingsDialog
    s = _ini(tmp_path)
    C.save_preset(s, C.make_spec("card", "youtube", None, "pl"))
    dlg = SettingsDialog(s)
    page = dlg.page("social")
    assert page.lang.currentData() == "pl" and page.texts["subscribe"].placeholderText() == "SUBSKRYBUJ"
    assert page.b_presets.isEnabled()
    page.lang.setCurrentIndex(page.lang.findData("en"))
    page.edit_lang.setCurrentIndex(page.edit_lang.findData("en"))
    assert page.texts["subscribe"].placeholderText() == "SUBSCRIBE"
    page.texts["subscribe"].setText("JOIN")
    page.edit_lang.setCurrentIndex(page.edit_lang.findData("pl"))            # przełączenie nie gubi zmian
    page.texts["follow"].setText("Śledź")
    page._clear_presets()
    assert dlg.b_apply.isEnabled()
    dlg.apply_now()
    assert s.value("social/lang") == "en" and s.value("social/texts/en/subscribe") == "JOIN"
    assert s.value("social/texts/pl/follow") == "Śledź" and s.value("social/texts/pl/subscribe") is None
    assert C.preset_count(s) == 0
    assert C.spec_from_settings(s, "button", "youtube")["text"] == "JOIN"
    assert C.spec_from_settings(s, "button", "tiktok", "pl")["text"] == "Śledź"
    page.texts["follow"].setText("")
    dlg.apply_now()
    assert s.value("social/texts/pl/follow") is None
    dlg.deleteLater()
