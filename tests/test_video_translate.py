"""Nowości, etap 30: tłumaczenie napisów – polecenie i parser odpowiedzi czatu, ścieżka tłumaczenia, Whisper →
angielski (atrapa silnika), filtr ścieżki w Scenariuszu, pliki .srt (zapis per język, import, dopasowanie)."""
from __future__ import annotations

import pytest

from studio_hd.video import edit
from studio_hd.video import script as SC
from studio_hd.video import stt
from studio_hd.video import translate as TL
from studio_hd.video.document import SequenceDocument
from studio_hd.video.timeline import s_to_ticks
from tests.test_video_script import _seq
from tests.test_video_stt_models import fake  # noqa: F401 – fixture: sztuczny manifest + serwer

S = s_to_ticks(1)


def _three(seq):
    a = SC.insert_line(seq, 1 * S, "story", text="Cześć wszystkim")
    b = SC.insert_line(seq, 4 * S, "game", text="Boss ma\ntrzy fazy")
    c = SC.insert_line(seq, 8 * S, "story", text="# to nie nagłówek")
    return a, b, c


# ---------------------------------------------------------------- polecenie

def test_export_text_numbers_newlines_escape_prompt(qapp):
    seq, _pool = _seq()
    _three(seq)
    es = SC.entries(seq)
    out = TL.export_text(es, "angielski", glossary="Shadowheart, Astarion\nElden Ring")
    head, _sep, body = out.partition("\n\n## 1\n")
    assert "na język: angielski" in head and "## numer" in head
    assert "Tych nazw nie tłumacz: Shadowheart, Astarion, Elden Ring." in head
    assert body.startswith("Cześć wszystkim\n\n## 2\nBoss ma\ntrzy fazy\n\n## 3\n\\# to nie nagłówek")
    assert "0:00" not in body and "Narracja" not in body                # bez czasu i nazwy stylu
    # własne polecenie z Ustawień: {lang}, bez {glossary} – słownik doklejony na końcu
    p = TL.prompt_text("German", "Translate to {lang}.", "Baldur")
    assert p == "Translate to German.\n- Tych nazw nie tłumacz: Baldur."
    assert "{glossary}" not in TL.prompt_text("angielski") and "Tych nazw" not in TL.prompt_text("angielski")


# ---------------------------------------------------------------- odpowiedź

def test_parse_reply_clean_and_chatter():
    texts, errors = TL.parse_reply("## 1\nHi all\n\n## 2\nThe boss has\nthree phases\n\n## 3\n\\# not a header\n", 3)
    assert errors == [] and texts == {1: "Hi all", 2: "The boss has\nthree phases", 3: "# not a header"}
    reply = ("Oto tłumaczenie na angielski:\n\n## 1\nHi all\n\n## 2\nBoss\n\n"
             "Daj znać, jeśli chcesz coś zmienić!")
    texts, errors = TL.parse_reply(reply, 2)
    assert errors == [] and texts == {1: "Hi all", 2: "Boss"}


def test_parse_reply_code_block_and_header_variants():
    reply = ("Sure! Here you go:\n```markdown\n**## 1**\nHi\n##2\nTwo\nlines\n## 3.\nThree\n### 4\nFour\n"
             "## 5 · 0:00:04.20 · Narracja\nFive\n```\nLet me know if you need anything else.")
    texts, errors = TL.parse_reply(reply, 5)
    assert errors == []
    assert texts == {1: "Hi", 2: "Two\nlines", 3: "Three", 4: "Four", 5: "Five"}


def test_parse_reply_errors():
    texts, errors = TL.parse_reply("## 1\nA\n## 1\nB\n## 7\nC\n## 3\n\n## 4\nD", 4)
    assert texts == {1: "A", 4: "D"}
    kinds = [(e.kind, e.n) for e in errors]
    assert ("dup", 1) in kinds and ("range", 7) in kinds and ("empty", 3) in kinds and ("missing", 2) in kinds
    assert TL.parse_reply("Nie mogę tego przetłumaczyć.", 3) == ({}, [TL.ReplyError("none")])
    # ostatni blok z pustą linią w oryginale – nie jest ucinany
    texts, _e = TL.parse_reply("## 1\nA\n\nB", 1, ["a\n\nb"])
    assert texts == {1: "A\n\nB"}


# ---------------------------------------------------------------- ścieżka tłumaczenia

def test_make_translation_copies_times_styles_anims_and_replaces_unedited(qapp):
    seq, pool = _seq()
    a, b, c = _three(seq)
    from studio_hd.video.presets import apply_anims
    apply_anims(b, {"in": ("pop", S // 2)})
    src = edit.find_clip(seq, a.uid)[0]
    doc = SequenceDocument(seq, pool)
    n0 = doc.undo_stack.count()
    track, out = doc.edit("Tłumaczenie napisów", lambda: TL.make_translation(
        seq, pool, src, "en", {a.uid: "Hi everyone", b.uid: "The boss has\nthree phases"}))
    assert doc.undo_stack.count() == n0 + 1
    assert track.name == "Napisy (EN)" and track.hidden and seq.tracks.index(track) == seq.tracks.index(src) + 1
    assert [(x.start, x.end) for x in out] == [(y.start, y.end) for y in (a, b, c)]
    assert [SC.style_id(x) for x in out] == ["story", "game", "story"]
    assert [SC.text_of(x) for x in out] == ["Hi everyone", "The boss has\nthree phases", "# to nie nagłówek"]
    assert out[1].props.get("anim_in") == b.props.get("anim_in") and out[1].props.get("anim_in")
    assert all(x.props["script"]["lang"] == "en" and not x.props["script"].get("edited") for x in out)
    assert [x.props["script"]["tr"] for x in out] == [a.uid, b.uid, c.uid]
    assert SC.text_of(a) == "Cześć wszystkim" and SC.track_lang(track) == "en"
    # ręczna poprawka zostaje, reszta zastąpiona przy ponownym wklejeniu
    SC.set_text(seq, pool, out[0], "Hey folks")
    assert out[0].props["script"]["edited"]
    assert TL.find_translation(seq, src, "en") is track
    track2, out2 = TL.make_translation(seq, pool, src, "en", {a.uid: "X", b.uid: "Boss 2", c.uid: "Not a header"})
    assert track2 is track and len(seq.tracks) == len(set(t.uid for t in seq.tracks))
    assert sorted(SC.text_of(x) for x in track.clips) == ["Boss 2", "Hey folks", "Not a header"]
    assert len(out2) == 2
    # inny język – osobna ścieżka
    de, _o = TL.make_translation(seq, pool, src, "de", {})
    assert de.name == "Napisy (DE)" and de is not track


def test_whisper_translate_track_separate_and_regenerate(qapp):
    seq, _pool = _seq()
    voice = seq.tracks_of("audio")[0]
    voice.voice = True
    clip = voice.clips[0]
    segs = [stt.Segment(1.0, 2.0, "Cześć"), stt.Segment(3.0, 4.0, "Lecimy")]
    orig = stt.captions_from_segments(seq, clip, segs, lang="pl")
    en = stt.captions_from_segments(seq, clip, [stt.Segment(1.1, 3.9, "Hi, let's go")], task="translate",
                                    lang="en", hidden=True)
    t_orig = edit.find_clip(seq, orig[0].uid)[0]
    t_en = edit.find_clip(seq, en[0].uid)[0]
    assert t_orig.name == "Napisy – Głos" and t_en.name == "Napisy – Głos (EN)" and t_en.hidden
    assert seq.tracks.index(t_en) == seq.tracks.index(t_orig) + 1
    assert orig[0].props["script"]["lang"] == "pl" and en[0].props["script"] == {
        "style": "story", "from": clip.uid, "lang": "en", "task": "translate"}
    # ponowny oryginał nie rusza angielskiego (i odwrotnie)
    stt.captions_from_segments(seq, clip, [stt.Segment(1.0, 2.0, "Hej")], lang="pl")
    assert [SC.text_of(c) for c in t_en.clips] == ["Hi, let's go"]
    assert [SC.text_of(c) for c in t_orig.clips] == ["Hej"]
    stt.captions_from_segments(seq, clip, [stt.Segment(1.0, 2.0, "Hello")], task="translate", lang="en")
    assert [SC.text_of(c) for c in t_en.clips] == ["Hello"] and [SC.text_of(c) for c in t_orig.clips] == ["Hej"]
    # samo „angielski” bez oryginału – ścieżka EN na wierzchu
    seq2, _p = _seq()
    seq2.tracks_of("audio")[0].voice = True
    out = stt.captions_from_segments(seq2, seq2.tracks_of("audio")[0].clips[0], segs, task="translate", lang="en")
    assert edit.find_clip(seq2, out[0].uid)[0].name == "Napisy – Głos (EN)"
    assert not any(t.name == "Napisy – Głos" for t in seq2.tracks)


def test_translate_model_choice(qapp, tmp_path, fake):  # noqa: F811
    from studio_hd.video import stt_models as SM
    from studio_hd.video import stt_whisper as W
    assert W.translate_model("large-v3-turbo") == ""                        # nic nie zainstalowane
    SM.download("large-v3-turbo")
    assert W.translate_model("large-v3-turbo") == ""                        # turbo nie tłumaczy
    SM.download("small")
    assert W.translate_model("large-v3-turbo") == "small" and W.translate_model("small") == "small"


# ---------------------------------------------------------------- .srt

def test_parse_srt_encodings_tags_and_import(qapp, tmp_path):
    text = ("1\r\n00:00:01,000 --> 00:00:02,500\r\n<i>Zażółć</i> gęślą\r\n<b>jaźń</b>\r\n\r\n"
            "7\r\n00:00:02.000 --> 00:00:04.000\r\n{\\an8}Druga\r\n\r\n\r\n"
            "3\r\n00:00:05,000 --> 00:00:06,000\r\nTrzecia\r\n")
    items = SC.parse_srt(text)
    assert items == [(1.0, 2.5, "Zażółć gęślą\njaźń"), (2.0, 4.0, "Druga"), (5.0, 6.0, "Trzecia")]
    assert SC.parse_srt(SC.decode_srt(b"\xef\xbb\xbf" + text.encode("utf-8"))) == items
    assert SC.parse_srt(SC.decode_srt(text.encode("cp1250"))) == items
    assert SC.parse_srt(SC.decode_srt(text.encode("utf-16"))) == items
    assert SC.lang_from_filename("Odcinek 12.en.srt") == "en" and SC.lang_from_filename("x.srt") == ""
    assert SC.lang_from_filename("Film.pt-BR.srt") == "pt-br"
    seq, _pool = _seq()
    t = SC.import_srt(seq, items, "Napisy (EN)", "en")
    assert t.name == "Napisy (EN)" and seq.visual_stack()[-1] is t
    starts = [(c.start, c.end) for c in t.clips]
    assert starts[0] == (1 * S, int(2.5 * S)) and starts[1] == (int(2.5 * S), 4 * S)   # nachodzący – przycięty
    assert all(SC.style_id(c) == "story" and SC.lang_of(c) == "en" for c in t.clips)
    assert SC.text_of(t.clips[0]) == "Zażółć gęślą\njaźń"
    assert SC.import_srt(seq, []) is None


def test_lang_files_and_track_filter_entries(qapp):
    seq, pool = _seq()
    a, b, c = _three(seq)
    src = edit.find_clip(seq, a.uid)[0]
    en, _o = TL.make_translation(seq, pool, src, "en", {a.uid: "Hi"})
    assert [(code, t.name) for code, t in SC.lang_files(seq, "pl")] == [("en", "Napisy (EN)"), ("pl", "Napisy")]
    assert [e.uid for e in SC.entries(seq, tracks={src.uid})] == [a.uid, b.uid, c.uid]
    assert len(SC.entries(seq)) == 6


# ---------------------------------------------------------------- interfejs

@pytest.fixture
def clip4(tmp_path):
    from tests.media_samples import make_video
    return make_video(tmp_path / "gra.mp4", seconds=12, fps=30)


def _vw(tmp_path, clip):
    from tests.test_video_clipboard import _vw as vw
    return vw(tmp_path, clip)


def test_ui_translate_dialog_copy_paste_create(qapp, tmp_path, clip4):
    from PySide6.QtGui import QGuiApplication
    from tests.test_ui import _all_buttons_without_tip
    w, ws = _vw(tmp_path, clip4)
    a = ws.add_script_line(0, at=S)
    b = ws.add_script_line(1, at=3 * S)
    ws.doc.edit("t", lambda: (SC.set_text(ws.seq, ws.doc.pool, a, "Cześć"), SC.set_text(ws.seq, ws.doc.pool, b,
                                                                                         "Boss")))
    dlg = ws.translate_captions(run=False)
    assert dlg is not None and _all_buttons_without_tip(dlg) == []
    assert dlg.lang_code() == "en" and "(EN)" in dlg.create_btn.text() and not dlg.create_btn.isEnabled()
    assert "Claude.ai" in dlg.chat_btn.text()
    opened = []
    dlg.open_url = opened.append
    dlg.open_chat()                                          # kopiuje, jeśli jeszcze nie skopiowano
    assert opened == ["https://claude.ai/new"]
    clip_text = QGuiApplication.clipboard().text()
    assert "## 1\nCześć\n\n## 2\nBoss" in clip_text and "angielski" in clip_text
    assert dlg.exported == [a.uid, b.uid]
    # zmiana osi po skopiowaniu – numery nadal wskazują skopiowane napisy
    c = ws.add_script_line(0, at=0)
    QGuiApplication.clipboard().setText("Here you go:\n\n## 1\nHello\n\n## 2\nBoss fight with a very long line that "
                                        "goes on and on and on and on and on and on and on and on and on forever "
                                        "and ever and ever\n")
    dlg.paste()
    assert dlg.texts == {1: "Hello", 2: dlg.texts[2]} and dlg.table.rowCount() == 2
    assert dlg.long == 1 and "za długie: 1" in dlg.status.text() and dlg.create_btn.isEnabled()
    n0 = ws.doc.undo_stack.count()
    track, out = dlg.create()
    assert ws.doc.undo_stack.count() == n0 + 1 and ws.doc.undo_stack.undoText() == "Tłumaczenie napisów"
    # c doszedł po skopiowaniu – kopia w oryginale, 1 → a, 2 → b
    assert track.name == "Napisy (EN)" and [x.props["script"]["tr"] for x in out] == [c.uid, a.uid, b.uid]
    assert [SC.text_of(x) for x in out[:2]] == ["…", "Hello"]
    assert ws.settings.value("translate/lang") == "en"
    # ponowne utworzenie – pytanie „Zastąpić?”
    asked = []
    dlg.ask = lambda t, x: asked.append(x) or False
    assert dlg.create() is None and "już istnieje" in asked[0]
    # braki → pytanie; „Inny…” język
    dlg.lang.setCurrentIndex(dlg.lang.findData("__other__"))
    dlg.other_name.setText("węgierski")
    dlg.other_code.setText("HU")
    assert dlg.lang_code() == "hu" and dlg.lang_label() == "węgierski"
    dlg.reply.setPlainText("## 1\nSzia")
    dlg.update_preview()
    assert dlg.missing() == [2] and "zostanie oryginał" in dlg.status.text()
    dlg.ask = lambda t, x: True
    track_hu, out_hu = dlg.create()
    assert track_hu.name == "Napisy (HU)" and [SC.text_of(x) for x in out_hu] == ["…", "Szia", "Boss"]
    ws.doc.undo_stack.undo()
    assert not any(t.name == "Napisy (HU)" for t in ws.seq.tracks)
    dlg.deleteLater()
    ws.close()


def test_ui_script_window_filter_and_srt_languages(qapp, tmp_path, clip4):
    w, ws = _vw(tmp_path, clip4)
    a = ws.add_script_line(0, at=S)
    b = ws.add_script_line(1, at=3 * S)
    src = edit.find_clip(ws.seq, a.uid)[0]
    ws.create_translation(src.uid, "en", {a.uid: "Hello", b.uid: "Boss"})
    en = next(t for t in ws.seq.tracks if t.name == "Napisy (EN)")
    ws.show_script()
    win = ws.script_window
    assert win.track_filter.count() == 3 and win.track_uid() == ""
    assert len(win.mapping) == 4
    win.set_track_filter(en.uid)
    assert len(win.mapping) == 2 and "Hello" in win.text.toPlainText() and "…" not in win.text.toPlainText()
    assert ws.project.seq_views[ws.seq.uid]["script_track"] == en.uid
    ws.store_view_state()                                       # zapis widoku nie gubi filtra
    assert ws.project.seq_views[ws.seq.uid]["script_track"] == en.uid
    # zmiana w filtrze nie rusza oryginału
    win.text.setPlainText(win.text.toPlainText().replace("Boss", "Big boss"))
    assert win.apply()
    assert SC.text_of(b) == "…" and sorted(SC.text_of(c) for c in en.clips) == ["Big boss", "Hello"]
    # .srt wybranej ścieżki
    srt = open(win.save("srt", str(tmp_path / "en.srt")), encoding="utf-8").read()
    assert "Hello" in srt and "…" not in srt
    # wszystkie języki – osobne pliki
    win.set_track_filter("")
    files = win.save_languages(str(tmp_path / "Odcinek"))
    assert [p.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for p in files] == ["Odcinek.en.srt", "Odcinek.pl.srt"]
    assert "Big boss" in open(files[0], encoding="utf-8").read()
    asked = []
    win.ask = lambda t, x: asked.append(x) or False             # „Nie” – jeden plik ze wszystkim
    one = open(win.save("srt", str(tmp_path / "all.srt")), encoding="utf-8").read()
    assert one.count("-->") == 4
    # filtr zapamiętany per sekwencja
    win.set_track_filter(en.uid)
    win.set_document(None)
    ws.show_script()
    assert win.track_uid() == en.uid
    # import .srt z dopasowaniem do ścieżki
    p = tmp_path / "Odcinek.de.srt"
    p.write_text("1\n00:00:00,000 --> 00:00:01,000\nHallo\n\n2\n00:00:05,000 --> 00:00:06,000\nBoss\n",
                 encoding="utf-8")
    t = ws.import_srt(str(p), match=src.uid, ask=False)
    assert t.name == "Napisy (DE)" and [(c.start, c.end) for c in t.clips] == [(a.start, a.end), (b.start, b.end)]
    t2 = ws.import_srt(str(p), ask=False)                       # czasy z pliku
    assert t2.name.startswith("Napisy (DE)") and t2.clips[0].start == 0 and t2.clips[1].start == 5 * S
    assert ws.doc.undo_stack.undoText() == "Importuj napisy .srt"
    ws.close()


def test_ui_whisper_english_and_both(qapp, tmp_path):
    from tests.test_video_stt_ui import _voice_track
    from tests.test_video_voice_ui import _vw as vvw
    from tests.media_samples import make_video
    from studio_hd.ui.video import stt_jobs as J
    from studio_hd.video import stt_whisper as W
    clip = make_video(tmp_path / "gra.mp4", seconds=6, fps=30)
    J.SttJobs.in_process = True
    eng = W.FakeEngine()
    stt.set_engine(eng)
    try:
        w, ws = vvw(tmp_path, clip)
        c1, c2 = _voice_track(ws, tmp_path)
        n0 = ws.doc.undo_stack.count()
        key = ws.voice_to_text(c1.uid, scope="track", ask=False, opts={"output": "both", "language": "pl"})
        assert key and ws.stt.wait(30)
        assert eng.tasks.count("transcribe") == 2 and eng.tasks.count("translate") == 2
        assert ws.doc.undo_stack.count() == n0 + 1                      # oba przebiegi – jeden krok
        names = {t.name: t for t in ws.seq.tracks}
        orig, en = names["Napisy – Głos"], names["Napisy – Głos (EN)"]
        assert en.hidden and not orig.hidden
        assert [SC.text_of(c) for c in sorted(en.clips, key=lambda c: c.start)] == ["speech 1", "speech 2"] * 2
        assert all(SC.lang_of(c) == "pl" for c in orig.clips)
        # sam angielski – zastępuje nieedytowane EN, oryginał bez zmian
        ws.doc.edit("Popraw", lambda: SC.set_text(ws.seq, ws.doc.pool, en.clips[0], "Fixed"))
        ws.voice_to_text(c1.uid, scope="track", ask=False, opts={"output": "en", "translate_model": "x"})
        assert ws.stt.wait(30)
        assert sorted(SC.text_of(c) for c in en.clips).count("Fixed") == 1 and len(orig.clips) == 4
        ws.close()
    finally:
        stt.set_engine(None)
        J.SttJobs.in_process = False


def test_ui_stt_dialog_english_picks_translating_model(qapp, tmp_path, fake):  # noqa: F811
    from tests.test_video_stt_ui import _voice_track
    from tests.test_video_voice_ui import _vw as vvw
    from tests.media_samples import make_video
    from studio_hd.ui.video import stt_jobs as J
    from studio_hd.ui.video.stt_dialog import SttDialog
    from studio_hd.video import stt_models as SM
    SM.download("large-v3-turbo")
    clip = make_video(tmp_path / "gra.mp4", seconds=6, fps=30)
    w, ws = vvw(tmp_path, clip)
    ws.settings.setValue("stt/models_dir", str(tmp_path / "models"))
    J.configure(ws.settings)
    c1, _c2 = _voice_track(ws, tmp_path)
    dlg = SttDialog(ws, c1.uid)
    dlg.output.setCurrentIndex(dlg.output.findData("en"))
    assert dlg.translate_model() == "" and "medium" in dlg.info.text()
    asked = []
    dlg.ask_download = lambda: asked.append(1) or False
    dlg.accept()                                                   # brak modelu tłumaczącego – pytanie, bez OK
    assert asked == [1] and dlg.result() == 0
    SM.download("small")
    dlg._fill_models()
    dlg.model.setCurrentIndex(dlg.model.findData("large-v3-turbo"))
    assert dlg.translate_model() == "small" and "small" in dlg.info.text().lower()
    o = dlg.options()
    assert o["output"] == "en" and o["model"] == "large-v3-turbo" and o["translate_model"] == "small"
    dlg.output.setCurrentIndex(dlg.output.findData("both"))
    assert "ukryta" in dlg.info.text()
    dlg.deleteLater()
    ws.close()
