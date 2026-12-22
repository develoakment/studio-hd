"""Etap 11: tłumaczenia PL → EN. Każdy tekst interfejsu (``tr("…")``, tabele podpowiedzi, skrótów, efektów…) musi
mieć wpis w ``studio_hd/i18n/en.json`` – żeby kolejne zmiany nie gubiły tłumaczeń (etapy 3–4 robiły to skryptem)."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "studio_hd"
EN = json.loads((PKG / "i18n" / "en.json").read_text(encoding="utf-8"))
PLACEHOLDER = re.compile(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}")


def _missing(texts) -> list[str]:
    return sorted({t for t in texts if isinstance(t, str) and t.strip() and t not in EN})


def tr_literals() -> dict[str, str]:
    """Wszystkie stałe teksty przekazane do ``tr(...)`` w kodzie programu → miejsce pierwszego użycia."""
    found: dict[str, str] = {}
    for f in sorted(PKG.rglob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"), str(f))
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and n.args):
                continue
            name = n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", None)
            a = n.args[0]
            if name == "tr" and isinstance(a, ast.Constant) and isinstance(a.value, str):
                found.setdefault(a.value, f"{f.relative_to(ROOT)}:{n.lineno}")
    return found


def test_all_tr_literals_have_english():
    found = tr_literals()
    assert len(found) > 700                                   # skaner działa (sanity check)
    missing = {t: found[t] for t in _missing(found)}
    assert not missing, "Brak tłumaczenia EN:\n" + "\n".join(f"{v}  {k!r}" for k, v in missing.items())


def ui_tables() -> dict[str, list[str]]:
    """Teksty z tabel tłumaczonych w locie (``tr(zmienna)``): podpowiedzi, skróty, efekty, przejścia, formaty…"""
    from studio_hd.canvas.items import base as B, shape as SH
    from studio_hd.core import assets_db as A, filters as F, formats as FM
    from studio_hd.ui import help_dialog as H, main_window as MW, settings_dialog as SD, theme as TH, tips as T
    from studio_hd.ui.video import fx_browser as FB, keymap as K, library_panel as LP, timeline_view as TV
    from studio_hd.ui.video import inspector as INS, titles_panel as TP
    from studio_hd.video import export as E, hwcheck as HW, keyframes as KF, layouts as L, presets as P
    from studio_hd.video import clipboard as CB, script as SC, transitions as TR, vfx as VFX
    from studio_hd.video import cta as CTA
    from studio_hd.ui.video import cta_inspector as CI
    from studio_hd.ui.video import batch_export_dialog as BED
    from studio_hd.ui.video import stt_dialog as STD, stt_jobs as STJ
    from studio_hd.video import stt as STT
    from studio_hd.video import translate as TL
    return {
        "TIPS (klucze)": list(T.TIPS),
        "TIPS (opisy)": list(T.TIPS.values()),
        "GENERIC": list(T.GENERIC.values()),
        "KEYS": [v[0] for v in K.KEYS.values()],
        "SCHEMES": [],                                       # nazwy własne (Base 1, Base 2) – bez tłumaczenia
        "SHORTCUTS_HELP": [v for _k, v in MW.SHORTCUTS_HELP],
        "FIRST_STEPS": [s for pair in H.FIRST_STEPS for s in pair],
        "vfx": [d.label for d in VFX.FX.values()] + [p.label for d in VFX.FX.values() for p in d.params],
        "transitions": [d.label for d in TR.KINDS.values()],
        "presets": [d.label for d in P.PRESETS.values()],
        "quality": list(E.QUALITY_LABELS.values()),
        "encoders": [e.label for e in E.ENCODERS],
        "hwcheck": list(HW.RATING_LABELS.values()),
        "formats": [f.name for f in FM.FORMATS.values()],
        "filters": [d.label for d in F.FILTERS.values()] + [p.label for d in F.FILTERS.values() for p in d.params],
        "roles": [v[0] for v in B.ROLES.values()],
        "shapes": list(SH.SHAPE_KINDS.values()),
        "asset kinds": list(A.KINDS.values()),
        "eases": list(KF.EASES.values()),
        "vertical templates": list(L.TEMPLATES.values()),
        "track buttons": [b[3] for bs in TV.HEADER_BUTTONS.values() for b in bs],
        "library tabs": [t[1] for t in LP.TABS],                       # etap 15: panel biblioteki Wideo
        "library categories": [c[1] for cls in (FB.EffectsPanel, TP.TitlesPanel, LP.LayoutsPanel)
                               for c in cls.CATEGORIES],
        "property tabs": list(INS.TAB_LABELS.values()) + list(INS.KF_LABELS.values()),   # etap 16
        "themes": [t.name for t in TH.THEMES.values()] + list(TH.ACCENTS),               # etap 17
        "settings pages": [p[1] for p in SD.PAGES],
        "paste attributes": [g[0] for g in CB.ATTR_GROUPS.values()],                   # etap 20
        "script": list(SC.POSITIONS.values()) + [SC.PLAIN],                           # etap 24
        "batch export scopes": list(BED.SCOPES.values()),                            # etap 27
        "cta": [t.label for t in CTA.TEMPLATES.values()] + [c[1] for c in CTA.CATEGORIES]
               + list(CTA.TEXT_KEYS.values()) + [label for label, _size in CTA.CANVASES.values()]
               + [v for _k, v in CI.TOGGLES] + list(CI.LIKE_ICONS.values()),
        "speech": [lab for _c, lab in STT.LANGUAGES] + list(STD.SCOPES.values()) + list(STD.OUTPUTS.values())
                  + list(STJ.DEVICES.values()) + [c for c in SD.SpeechPage.COLS if c]
                  + [STT.NO_MODEL, STT.NO_LIBRARY],                                   # etap 29
        "translate": [n for _c, n in TL.LANGS] + [TL.PROMPT],                           # etap 30
    }


def test_ui_tables_have_english():
    bad = {name: m for name, texts in ui_tables().items() if (m := _missing(texts))}
    assert not bad, bad


def test_english_keeps_placeholders():
    """``{n}``, ``{t}``… w tekście polskim i angielskim muszą się zgadzać (inaczej ``format`` rzuci KeyError)."""
    bad = [(k, v) for k, v in EN.items() if sorted(PLACEHOLDER.findall(k)) != sorted(PLACEHOLDER.findall(v))]
    assert not bad, bad[:20]


def test_english_json_is_clean():
    assert all(isinstance(v, str) and v.strip() for v in EN.values())
    raw = (PKG / "i18n" / "en.json").read_text(encoding="utf-8")
    assert raw == json.dumps(EN, ensure_ascii=False, indent=2) + ("\n" if raw.endswith("\n") else "")


class _Recorder(dict):
    """Tabela tłumaczeń, która zapamiętuje teksty bez wpisu (``tr`` woła ``_TABLE.get``)."""

    def __init__(self, data):
        super().__init__(data)
        self.misses: set[str] = set()
        self.calls = 0

    def get(self, key, default=None):
        self.calls += 1
        if key not in self:
            self.misses.add(key)
        return super().get(key, default)


@pytest.fixture
def english(monkeypatch):
    import studio_hd.app as APP
    import studio_hd.i18n as I
    I.set_language("en")
    rec = _Recorder(I._TABLE)
    monkeypatch.setattr(I, "_TABLE", rec)
    monkeypatch.setattr(APP, "set_language", lambda _lang: None)   # create_app nie wraca do polskiego
    yield rec
    I.set_language("pl")


def test_runtime_texts_have_english(qapp, tmp_path, english):
    """Teksty składane w locie (nazwy, etykiety z tabel) w działającym oknie: Grafika, Tryb Wideo z klipem,
    okna eksportu, rozdziałów, ustawień, pomocy i „O programie”."""
    from studio_hd.ui.dialogs import StartDialog
    from studio_hd.ui.settings_dialog import PAGES, SettingsDialog
    from studio_hd.ui.help_dialog import AboutDialog, HelpDialog
    from studio_hd.ui.main_window import SHORTCUTS_HELP
    from studio_hd.ui.obs_episodes import ObsEpisodesDialog
    from studio_hd.ui.video import keymap as KM
    from studio_hd.ui.video.chapters_dialog import ChaptersDialog
    from studio_hd.ui.video.export_dialog import VideoExportDialog
    from tests.media_samples import make_video
    from tests.test_ui import _window
    clip = make_video(tmp_path / "gra.mp4", seconds=2, fps=30)
    w = _window(tmp_path)
    w.show()
    w.set_mode("video")
    ws = w.video
    ws.ask_match = False
    ws.insert_asset(w.lib.import_file(str(clip)).aid, at=0)
    ws.select_all()
    qapp.processEvents()
    for key in ws.library.pages:                         # etap 15: zakładki panelu biblioteki + Właściwości
        ws.show_library(key)
        qapp.processEvents()
    ws.show_properties()
    qapp.processEvents()
    for key in ws.inspector.tab_keys():                  # etap 16: każda zakładka Właściwości
        ws.inspector.set_tab(key)
        ws.props_page.grab()
    ws.apply_effect("chroma")                            # parametry kluczowania koloru
    ws.props_page.grab()
    ws.show_library()
    ws.timeline.grab()
    ws.tab_menu(ws.seq.uid)                              # etap 25: menu zakładki i lista ▾ sekwencji
    ws.seq_tabs.fill_list_menu(ws.seq_tabs.list_menu)
    from studio_hd.video.timeline import TICKS_PER_SECOND
    ws.create_shorts([ws.add_highlight(0, TICKS_PER_SECOND, "H")["uid"]], "titles")   # etap 27: Short i jego menu
    ws.tab_menu(ws.seq.uid)
    ws.set_current(0)
    ws.markers.build_menu(ws.seq.markers[0]["uid"])
    batch = ws.batch_export(run=False)                   # etap 27: „Eksportuj sekwencje…” – grupy i filtry
    for i in range(batch.scope.count()):
        batch.scope.setCurrentIndex(i)
    dialogs = [VideoExportDialog(ws.seq, w.project.media, w.project.name, w.settings, ws), ChaptersDialog(ws.seq, ws),
               SettingsDialog(w.settings, w), HelpDialog(SHORTCUTS_HELP, KM.find(w.settings, "base2"), "video", w), AboutDialog("x", "y", w),
               batch, ws.edit_shortcuts(run=False), ObsEpisodesDialog(w.settings, w)]
    settings_dlg = dialogs[2]                            # etap 17: każda strona okna Ustawień
    for key, *_r in PAGES:
        settings_dlg.show_page(key)
        settings_dlg.grab()
    settings_dlg.page("advanced").info_text()
    start = StartDialog([], [{"name": "x"}], w, settings=w.settings)   # okno startowe – oba kroki (etap 13)
    for step in ("mode", "graphics", "video"):
        start._go(step)
        start.grab()
    start.episode.template.setCurrentIndex(1)                   # folder odcinka – szablon wbudowany, podgląd
    start.episode.base.setText(str(tmp_path))
    start.grab()
    dialogs.append(start)
    from studio_hd.ui.episode_box import ImportToEpisodeDialog
    rec = tmp_path / "nagranie.mp4"
    rec.write_bytes(b"x")
    dialogs.append(ImportToEpisodeDialog([str(rec)], str(tmp_path / "Nagrania"), w))   # nagrania spoza odcinka
    fp = settings_dlg.page("folders")                                                 # edytor szablonów folderów
    fp.duplicate_template()
    fp.add_subfolder("Gotowe/Film", "film")
    settings_dlg.grab()
    from studio_hd.ui.video.workspace import PasteAttributesDialog
    from studio_hd.video import clipboard as CB
    dialogs.append(PasteAttributesDialog({k: True for k in CB.ATTR_GROUPS}, ws))   # etap 20
    from studio_hd.ui.folder_watch import SyncFolderDialog, report_text
    from studio_hd.core.folder_sync import SyncReport
    dialogs.append(SyncFolderDialog(str(tmp_path), ["Nagrania"], w))                        # etap 22
    dialogs.append(SyncFolderDialog(str(tmp_path), [], w, edit=True))
    w.set_mode("graphics")                                                                  # etap 23
    nd = w.new_artboard(run=False)
    for key in ("blank", "variants", "duplicate", "layout"):
        nd.set_mode(key)
        nd.grab()
    nd.formats.cw.setValue(777)
    dialogs.append(nd)
    w.set_mode("video")                                                                     # etap 24
    from PySide6.QtWidgets import QMenu
    from studio_hd.video.timeline import s_to_ticks
    sc = ws.add_script_line(0, at=0)
    ws.add_script_line(1, at=s_to_ticks(1))
    ws.timeline.select([sc.uid])
    ws.show_properties("text")
    ws.props_page.grab()
    ws.show_library()
    ws.show_script()
    sw = ws.script_window
    sw.text.setPlainText(sw.text.toPlainText() + "\n## 9\nx\n## 1\ny\n## bez\n")
    sw.update_status()
    sw.grab()
    sw.text.setPlainText(sw.loaded.replace("…", "z", 1) + "\n## 9 · Coś\nx\n")
    sw.update_status()
    sw.banner.setVisible(True)
    sw.copy()
    dialogs.append(sw)
    dialogs.append(ws.show_script_styles(run=False))
    ws.build_context_menu(None, ws.seq.tracks[0].uid, 0)
    m = QMenu()
    ws.fill_menu(m)
    ws._fill_script_menu(QMenu())
    w.set_mode("graphics")
    report_text(SyncReport("x", added=[1], changed=[2], removed=[3], failed=[("a", "b")]), "x")
    from studio_hd.report_link import help_report_text
    from studio_hd.ui.crash_dialog import CRASH, ERROR, PREVIOUS, STARTUP, CrashDialog
    for mode in (CRASH, ERROR, PREVIOUS, STARTUP):                                          # okno błędu
        cd = CrashDialog(mode, "SHD-E-1A2B3C", "x", "raport", str(tmp_path))
        cd._toggle_details()
        dialogs.append(cd)
    help_report_text()
    for d in dialogs:
        if d is not None:
            d.grab()
            d.deleteLater()
    w.project.mark_saved()
    ignore = {"Sekwencja 1", "gra.mp4", "gra", "Gra", "Mikrofon"}
    missing = sorted(m for m in english.misses if m not in ignore and not _user_text(m))
    assert english.calls > 500                               # rejestrator widzi wywołania tr (sanity check)
    assert not missing, "\n".join(map(repr, missing))


def _user_text(s: str) -> bool:
    """Teksty bez liter albo ścieżki plików – nie do tłumaczenia."""
    return not re.search(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]", s) or "/" in s or "\\" in s


def test_new_dialogs_have_tips(qapp, tmp_path):
    from studio_hd.ui.help_dialog import AboutDialog, HelpDialog, license_path
    from studio_hd.ui.main_window import SHORTCUTS_HELP
    from studio_hd.ui.video import keymap as KM
    from tests.test_ui import _all_buttons_without_tip
    about = AboutDialog("x", "y")
    help_ = HelpDialog(SHORTCUTS_HELP, KM.builtin_schemes()[0], "start")
    assert _all_buttons_without_tip(about) == [] and _all_buttons_without_tip(help_) == []
    assert license_path("LICENSE") is not None and license_path("THIRD-PARTY-LICENSES.md") is not None
    assert "github.com/develoakment/studio-hd" in about.label.text()
    assert help_.tabs.count() == 3 and help_.tabs.currentIndex() == 2
