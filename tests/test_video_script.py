"""Nowości 2.3, etap 24: Scenariusz – napisy scenariusza (T / G), style w sekwencji, tekst wszystkich napisów."""
from __future__ import annotations

import pytest

from studio_hd.core.project import Project
from studio_hd.video import clipboard as CB
from studio_hd.video import edit
from studio_hd.video import script as SC
from studio_hd.video.document import SequenceDocument
from studio_hd.video.elements import text_element
from studio_hd.video.media import AudioTrack, MediaInfo
from studio_hd.video.subseq import extract_range
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks
from studio_hd.video.transform import clip_rect

S = s_to_ticks(1)


def _seq(seconds=60.0):
    info = MediaInfo(path="x.mp4", size=1, duration=seconds, has_video=True, width=1920, height=1080,
                     fps_num=60, fps_den=1, audio=[AudioTrack(1, 0, "aac", 2, 48000)])
    ref = MediaRef("m1", "C:/nie-ma/x.mp4", "sig", info)
    seq = Sequence.create(fps=60)
    seq.insert_media(ref)
    return seq, MediaPool([ref])


def _clip(seq, uid):
    return edit.find_clip(seq, uid)[1]


# ---------------------------------------------------------------- wstawianie

def test_insert_line_track_trim_and_next(qapp):
    seq, _pool = _seq()
    a = SC.insert_line(seq, 2 * S, "story")
    tr = edit.find_clip(seq, a.uid)[0]
    assert tr.name == "Napisy" and tr.kind == "overlay" and seq.visual_stack()[-1] is tr
    assert a.start == 2 * S and a.duration == 3 * S and SC.style_id(a) == "story" and SC.text_of(a) == "…"
    r = clip_rect(seq, a, None)
    assert r[1] + r[3] == pytest.approx(1080 - 1080 * 0.08)          # dolna krawędź nad marginesem
    assert abs(r[0] + r[2] / 2 - 960) < 1
    b = SC.insert_line(seq, 3 * S, "game")                             # w trakcie a → a kończy się w 3 s
    assert a.end == 3 * S and edit.find_clip(seq, b.uid)[0] is tr and SC.style_id(b) == "game"
    c = SC.insert_line(seq, int(2.5 * S), "story")                     # między a i b: a skrócony, c do b
    assert a.end == int(2.5 * S) and c.end == 3 * S
    assert len(seq.tracks_of("overlay")) == 1
    d = SC.insert_line(seq, 3 * S, "story")                            # dokładnie na początku b – nowa ścieżka
    assert edit.find_clip(seq, d.uid)[0] is not tr and edit.find_clip(seq, d.uid)[0].name == "Napisy 2"
    e = SC.insert_line(seq, 500 * S)                                   # za końcem osi
    assert e.start == 500 * S and SC.style_id(e) == "story"


def test_insert_line_skips_locked_track(qapp):
    seq, _pool = _seq()
    a = SC.insert_line(seq, 0)
    edit.find_clip(seq, a.uid)[0].locked = True
    b = SC.insert_line(seq, 10 * S)
    assert edit.find_clip(seq, b.uid)[0] is not edit.find_clip(seq, a.uid)[0]


def test_wrap_long_text(qapp):
    seq, _pool = _seq()
    c = SC.insert_line(seq, 0, text="bardzo długi napis " * 12)
    assert c.props["rect"][2] <= 1920 * 0.8 + 1
    assert c.props["rect"][3] > 120                                   # kilka linii


# ---------------------------------------------------------------- lista i tekst

def test_entries_order_and_renumbering(qapp):
    seq, _pool = _seq()
    a = SC.insert_line(seq, 1 * S, text="pierwszy")
    b = SC.insert_line(seq, 10 * S, text="drugi")
    plain = seq.insert_element(text_element("zwykły", None, 80), 5 * S, 2 * S, name="Napis")
    assert [e.uid for e in SC.entries(seq)] == [a.uid, b.uid]
    assert [e.uid for e in SC.entries(seq, plain=True)] == [a.uid, plain.uid, b.uid]
    mid = SC.insert_line(seq, 6 * S, text="środek")                    # między 1 a 2 → nowy dostaje 2
    es = SC.entries(seq)
    assert [(e.n, e.uid) for e in es] == [(1, a.uid), (2, mid.uid), (3, b.uid)]
    # ten sam początek: wyższa ścieżka pierwsza
    top = SC.insert_line(seq, 10 * S, text="wyżej")
    assert edit.find_clip(seq, top.uid)[0].name == "Napisy 2"
    assert [e.uid for e in SC.entries(seq)][-2:] == [top.uid, b.uid]


def test_markdown_roundtrip_with_newlines_and_escapes(qapp):
    seq, _pool = _seq()
    SC.insert_line(seq, 4 * S + S // 5, "story", text="To był mój pierwszy dzień\nw tej grze.")
    SC.insert_line(seq, 9 * S, "game", text="## 3 to nie nagłówek\n# ani to\n\\# a to z ukośnikiem")
    md = SC.to_markdown(seq, SC.entries(seq))
    assert md.startswith("# Scenariusz – ")
    assert "## 1 · 0:00:04.20 · Narracja\nTo był mój pierwszy dzień\nw tej grze.\n" in md
    assert "## 2 · 0:00:09.00 · Gra\n" in md and "\\## 3 to nie" in md
    blocks, errors = SC.parse(md)
    assert not errors
    assert [(b.n, b.style, b.text) for b in blocks] == [
        (1, "Narracja", "To był mój pierwszy dzień\nw tej grze."),
        (2, "Gra", "## 3 to nie nagłówek\n# ani to\n\\# a to z ukośnikiem")]


def test_parse_errors_and_loose_format():
    blocks, errors = SC.parse("tytuł\n##1\n\n\nA\n\nB\n\n\n## 1 | Gra\nC\n## bez numeru\n### podtytuł\n")
    assert [(e.line, e.kind) for e in errors] == [(10, "dup"), (12, "nonum")]
    assert blocks[0].n == 1 and blocks[0].style is None and blocks[0].text == "A\n\nB"
    assert blocks[1].style == "Gra" and blocks[1].text == "C\n### podtytuł"
    blocks, errors = SC.parse("## 1 · 0:00:01.00\r\nx\r\n")
    assert not errors and blocks[0].text == "x" and blocks[0].style is None


def test_apply_uses_mapping_from_load_time(qapp):
    seq, pool = _seq()
    a = SC.insert_line(seq, 1 * S, text="a")
    b = SC.insert_line(seq, 10 * S, text="b")
    mapping = [e.uid for e in SC.entries(seq)]
    md = SC.to_markdown(seq, SC.entries(seq)).replace("\na\n", "\nA – nowa\ndruga linia\n").replace("\nb\n", "\nB\n")
    SC.insert_line(seq, 5 * S, text="wstawiony w trakcie")             # oś zmieniła się po wczytaniu
    blocks, _e = SC.parse(md)
    p = SC.apply(seq, pool, mapping, blocks)
    assert sorted(p.texts) == [1, 2] and not p.new
    assert SC.text_of(a) == "A – nowa\ndruga linia" and SC.text_of(b) == "B" and a.name == "A – nowa druga linia"
    r = clip_rect(seq, a, pool)
    assert r[1] + r[3] == pytest.approx(1080 * 0.92)                   # dwie linie rosną w górę od dołu
    assert [SC.text_of(_clip(seq, e.uid)) for e in SC.entries(seq)] == ["A – nowa\ndruga linia",
                                                                         "wstawiony w trakcie", "B"]


def test_apply_new_missing_style_and_plain(qapp):
    seq, pool = _seq()
    a = SC.insert_line(seq, 1 * S, text="a")
    plain = seq.insert_element(text_element("zwykły", None, 80), 3 * S, 2 * S, name="Napis")
    b = SC.insert_line(seq, 10 * S, "game", text="b")
    es = SC.entries(seq, plain=True)
    mapping = [e.uid for e in es]
    md = ("## 1 · Gra\na\n\n## 2 · Narracja\nzwykły teraz scenariusza\n\n## 4 · Gra\nnowy 1\n\n"
          "## 5\nnowy 2\n\n## 7 · Coś\nx\n")
    blocks, _e = SC.parse(md)
    p = SC.plan(seq, mapping, blocks)
    assert p.styles == [1, 2] and p.texts == [2] and p.missing == [3] and [x.n for x in p.new] == [4, 5, 7]
    p = SC.apply(seq, pool, mapping, blocks)
    assert SC.style_id(a) == "game" and SC.style_id(plain) == "story" and SC.text_of(b) == "b"
    news = SC.entries(seq)[-3:]
    assert [e.text for e in news] == ["nowy 1", "nowy 2", "x"]
    assert [e.style for e in news] == ["game", "story", "story"]       # brak / nieznana nazwa → pierwszy styl
    assert news[0].start == b.end and news[1].start == news[0].end
    # napis scenariusza → zwykły
    blocks, _e = SC.parse("## 1 · Napis\na\n")
    SC.apply(seq, pool, [a.uid], blocks)
    assert not SC.is_script(a) and SC.text_of(a) == "a"
    # bez dodawania nowych
    n = len(SC.entries(seq, plain=True))
    blocks, _e = SC.parse("## 99\nnie\n")
    p = SC.apply(seq, pool, [a.uid], blocks, add_new=False)
    assert not p.new and len(SC.entries(seq, plain=True)) == n


def test_apply_is_one_undo_step_and_gone_clip(qapp):
    seq, pool = _seq()
    doc = SequenceDocument(seq, pool)
    a = doc.edit("Napis", lambda: SC.insert_line(seq, 1 * S, text="a"))
    b = doc.edit("Napis", lambda: SC.insert_line(seq, 9 * S, text="b"))
    mapping = [a.uid, b.uid]
    doc.edit("Usuń", lambda: edit.delete(seq, [b.uid]))
    blocks, _e = SC.parse("## 1\nA\n## 2\nB\n")
    p = SC.plan(seq, mapping, blocks)
    assert p.gone == [2] and p.texts == [1]
    n = doc.undo_stack.count()
    doc.edit("Scenariusz", lambda: SC.apply(seq, pool, mapping, blocks))
    assert doc.undo_stack.count() == n + 1 and SC.text_of(_clip(seq, a.uid)) == "A"
    doc.undo_stack.undo()
    assert SC.text_of(_clip(seq, a.uid)) == "a"


def test_srt():
    es = [SC.Entry(1, "a", 0, int(1.5 * S), "story", "Ala [ma]\nkota"),
          SC.Entry(2, "b", 3661 * S + S // 4, 3662 * S, None, "")]
    assert SC.to_srt(es) == ("1\n00:00:00,000 --> 00:00:01,500\nAla ma\nkota\n\n"
                             "2\n01:01:01,250 --> 01:01:02,000\n \n")
    assert SC.fmt_time(3661 * S + S // 4) == "1:01:01.25"


# ---------------------------------------------------------------- style

def test_styles_saved_undone_and_restyled(qapp, tmp_path):
    seq, pool = _seq()
    doc = SequenceDocument(seq, pool)
    a = doc.edit("Napis", lambda: SC.insert_line(seq, 1 * S, "game", text="żółty"))
    assert seq.script_styles is None and SC.style(seq, "game")["text"]["color"] == "#ffe600"

    def change():
        ss = SC.default_styles()
        ss[1]["text"]["color"] = "#00ff00"
        ss[1]["pos"] = "top"
        seq.script_styles = ss
        SC.restyle(seq, _clip(seq, a.uid), SC.style(seq, "game"))
    doc.edit("Style napisów", change)
    c = _clip(seq, a.uid)
    assert c.props["element"]["items"][0]["props"]["color"] == "#00ff00"
    assert c.props["rect"][1] == pytest.approx(1080 * 0.08)
    doc.undo_stack.undo()
    assert seq.script_styles is None
    assert _clip(seq, a.uid).props["element"]["items"][0]["props"]["color"] == "#ffe600"
    doc.undo_stack.redo()
    # zapis i odczyt projektu
    pr = Project("P")
    pr.sequences.append(seq)
    path = tmp_path / "p.shd"
    pr.save(str(path))
    back = Project.load(str(path)).sequences[-1]
    assert back.script_styles[1]["text"]["color"] == "#00ff00"
    assert SC.style_id(next(c for t in back.tracks for c in t.clips if c.uid == a.uid)) == "game"
    # nieznany styl → pierwszy; style nie zmieniają się w miejscu w DEFAULT_STYLES
    assert SC.style(seq, "nie-ma")["id"] == "story"
    assert SC.DEFAULT_STYLES[1]["text"]["color"] == "#ffe600"


def test_styles_travel_with_short_clipboard_and_nesting(qapp):
    seq, pool = _seq()
    seq.script_styles = SC.default_styles() + [dict(SC.default_styles()[0], id="s1", name="Lektor")]
    a = SC.insert_line(seq, 1 * S, "s1", text="lektor")
    short = extract_range(seq, 0, 5 * S, "Short")
    assert [s["id"] for s in SC.styles_of(short)] == ["story", "game", "s1"]
    data = CB.copy_clips(seq, [a.uid], pool)
    assert [s["id"] for s in data["script_styles"]] == ["s1"]
    other = Sequence.create(fps=60)
    res = CB.paste_clips(other, data, 0, pool)
    assert res.uids and [s["id"] for s in SC.styles_of(other)] == ["story", "game", "s1"]
    assert SC.style(other, "s1")["name"] == "Lektor"
    assert SC.new_style_id(other) == "s2"


# ---------------------------------------------------------------- interfejs

@pytest.fixture
def clip4(tmp_path):
    from tests.media_samples import make_video
    return make_video(tmp_path / "gra.mp4", seconds=4, fps=30)


def _vw(tmp_path, clip):
    from tests.test_video_clipboard import _vw as vw
    return vw(tmp_path, clip)


def _key(widget, key, mods=None):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    widget.setFocus()
    QGuiApplication.processEvents()
    QTest.keyClick(widget, key, mods if mods is not None else Qt.KeyboardModifier.NoModifier)
    QGuiApplication.processEvents()


def _script_clips(ws):
    return [c for _t, c in edit.all_clips(ws.seq) if SC.is_script(c)]


def test_ui_keys_t_and_g(qapp, tmp_path, clip4):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLineEdit
    w, ws = _vw(tmp_path, clip4)
    tl = ws.timeline
    ws.seek(S)
    _key(tl, Qt.Key.Key_T)
    ws.seek(2 * S)
    _key(tl, Qt.Key.Key_G)
    cs = sorted(_script_clips(ws), key=lambda c: c.start)
    assert [(c.start, SC.style_id(c)) for c in cs] == [(S, "story"), (2 * S, "game")]
    assert cs[0].end == 2 * S                                         # G skrócił napis z T
    assert set(tl.selection) == {cs[1].uid} and not ws.properties_open
    assert ws.doc.undo_stack.undoText() == "Napis scenariusza"
    assert ws.actions_by_id["script_line1"].text() == "Napis scenariusza: Narracja"
    field = next(f for f in ws.library.findChildren(QLineEdit) if f.isVisible())
    _key(field, Qt.Key.Key_T)                                         # w polu tekstowym – zwykła litera
    assert len(_script_clips(ws)) == 2 and field.text().endswith("t")
    # w trakcie odtwarzania – bez pauzy
    ws.actions_by_id["script_line1"].trigger()                       # akcja przy fokusie w polu nic nie robi
    assert len(_script_clips(ws)) == 2
    tl.setFocus()
    ws.seek(0)
    ws.player.play()
    assert ws.add_script_line(0) is not None
    assert ws.player.playing
    ws.player.pause()
    w.undo()
    assert len(_script_clips(ws)) == 2
    ws.close()


def test_ui_script_window_apply_copy_save(qapp, tmp_path, clip4):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    w, ws = _vw(tmp_path, clip4)
    a = ws.add_script_line(0, at=S)
    b = ws.add_script_line(1, at=3 * S)
    ws.show_script()
    win = ws.script_window
    assert win.isVisible() and not win.isModal() and win.mapping == [a.uid, b.uid]
    text = win.text.toPlainText()
    assert "## 1 · 0:00:01.00 · Narracja\n…" in text and "## 2 · 0:00:03.00 · Gra" in text
    assert not win.apply_btn.isEnabled()
    win.text.setPlainText(text.replace("Narracja\n…", "Narracja\nPierwszy dzień\nw grze", 1)
                          .replace("Gra\n…", "Gra\nBoss!", 1))
    win.update_status()
    assert "zmienione: 2" in win.status.text() and win.apply_btn.isEnabled()
    win.text.setFocus()
    QTest.keyClick(win.text, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)     # Ctrl+Enter
    QGuiApplication.processEvents()
    assert SC.text_of(a) == "Pierwszy dzień\nw grze" and SC.text_of(b) == "Boss!"
    assert ws.doc.undo_stack.undoText() == "Scenariusz" and not win.dirty
    # bez zmian w oknie – odświeża się samo po zmianie osi
    c = ws.add_script_line(0, at=2 * S)
    assert win.mapping == [a.uid, c.uid, b.uid] and "## 3 · 0:00:03.00 · Gra\nBoss!" in win.text.toPlainText()
    # ze zmianami – pasek i stara mapa
    win.text.setPlainText(win.text.toPlainText().replace("Boss!", "Boss ma 3 fazy"))
    ws.add_script_line(0, at=0)
    assert win.banner.isVisibleTo(win) and win.mapping == [a.uid, c.uid, b.uid]
    assert win.apply(add_new=False) and SC.text_of(b) == "Boss ma 3 fazy"
    assert len(win.mapping) == 4 and not win.banner.isVisibleTo(win)
    # kopiuj, zapis .md i .srt
    win.copy()
    assert QGuiApplication.clipboard().text() == win.text.toPlainText()
    md = win.save("md", str(tmp_path / "s.md"))
    assert open(md, encoding="utf-8").read() == win.text.toPlainText()
    srt = open(win.save("srt", str(tmp_path / "s.srt")), encoding="utf-8").read()
    assert srt.startswith("1\n00:00:00,000 --> 00:00:01,000\n…\n\n2\n00:00:01,000 --> 00:00:02,000\nPierwszy")
    # błąd w tekście – nic nie zapisane
    win.text.setPlainText("## 1\nx\n## 1\ny\n")
    win.update_status()
    assert "powtarza" in win.status.text() and not win.apply_btn.isEnabled() and not win.apply()
    # zwykłe napisy
    win.text.setPlainText(win.loaded)
    ws.add_text()
    win.plain.setChecked(True)
    assert len(win.mapping) == 5 and "· Napis" in win.text.toPlainText()
    ws.close()


def test_ui_script_window_ctrl_s_and_keeps_scroll(qapp, tmp_path, clip4):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    w, ws = _vw(tmp_path, clip4)
    for i in range(40):
        ws.add_script_line(0, at=i * S // 10)
    ws.show_script()
    win = ws.script_window
    win.follow.setChecked(False)
    win.text.setPlainText(win.text.toPlainText().replace("…", "długi tekst " * 30))
    assert win.apply(add_new=False)
    QGuiApplication.processEvents()
    bar = win.text.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    QGuiApplication.processEvents()
    top = lambda: win.text.cursorForPosition(QPoint(0, 0)).blockNumber()
    cur = win.text.cursorForPosition(QPoint(5, 5))
    win.text.setTextCursor(cur)
    v, t, pos = bar.value(), top(), cur.position()
    win.text.insertPlainText("Ś")
    win.text.setFocus()
    QTest.keyClick(win.text, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)          # Ctrl+S = Zastosuj
    QGuiApplication.processEvents()
    assert ws.doc.undo_stack.undoText() == "Scenariusz" and not win.dirty
    assert "Ś" in "".join(e.text for e in SC.entries(ws.seq))
    assert (bar.value(), top()) == (v, t) and win.text.textCursor().position() == pos + 1
    win.reload(force=True)                                    # odświeżenie bez zmian – widok i kursor na miejscu
    ws.doc.changed.emit()
    QGuiApplication.processEvents()
    assert (bar.value(), top()) == (v, t) and win.text.textCursor().position() == pos + 1
    ws.close()


def test_ui_script_window_undo_survives_apply_and_reload(qapp, tmp_path, clip4):
    """Historia tekstu przeżywa „Zastosuj” i odświeżenie z osi; Ctrl+Shift+Z ponawia, także poza polem;
    cofnięty tekst trafia do napisów po mapie numerów z tamtej chwili."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    C, SH = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    w, ws = _vw(tmp_path, clip4)
    a = ws.add_script_line(0, at=S)
    b = ws.add_script_line(1, at=3 * S)
    ws.show_script()
    win = ws.script_window
    win.follow.setChecked(False)
    win.text.setFocus()
    cur = win.text.textCursor()
    cur.setPosition(win.text.toPlainText().rindex("…"))
    cur.deleteChar()
    win.text.setTextCursor(cur)
    QTest.keyClicks(win.text, "Boss")
    edited = win.text.toPlainText()
    _key(win.text, Qt.Key.Key_S, C)                                   # Zastosuj
    assert SC.text_of(b) == "Boss" and not win.dirty
    _key(win.text, Qt.Key.Key_Z, C)
    assert "Boss" not in win.text.toPlainText()                       # pole cofa mimo „Zastosuj”
    _key(win.text, Qt.Key.Key_Z, C | SH)                              # Ctrl+Shift+Z
    assert win.text.toPlainText() == edited
    win.apply_btn.setFocus()                                          # fokus poza polem
    QTest.keyClick(win, Qt.Key.Key_Z, C)
    QGuiApplication.processEvents()
    assert "Boss" not in win.text.toPlainText()
    QTest.keyClick(win, Qt.Key.Key_Z, C | SH)
    QGuiApplication.processEvents()
    assert win.text.toPlainText() == edited
    # napis wstawiony na osi przesuwa numery; cofnięcie tekstu wraca też do starej mapy
    c = ws.add_script_line(0, at=2 * S)
    assert win.mapping == [a.uid, c.uid, b.uid]
    win.text.undo()
    assert win.text.toPlainText() == edited and win.mapping == [a.uid, b.uid]
    win.text.setPlainText(edited.replace("Boss", "Boss 2"))         # czyści historię – zostaje bieżąca mapa
    assert win.mapping == [a.uid, b.uid]
    assert win.apply(add_new=False) and SC.text_of(b) == "Boss 2" and SC.text_of(c) == "…"
    assert win.mapping == [a.uid, c.uid, b.uid]
    ws.close()


def test_ui_script_window_follow_and_new_blocks(qapp, tmp_path, clip4):
    w, ws = _vw(tmp_path, clip4)
    ws.add_script_line(0, at=S)
    b = ws.add_script_line(0, at=3 * S)
    ws.show_script()
    win = ws.script_window
    doc = win.text.document()
    cur = win.text.textCursor()
    blk = next(doc.findBlockByNumber(i) for i in range(doc.blockCount())
               if doc.findBlockByNumber(i).text().startswith("## 2"))
    cur.setPosition(blk.next().position())
    win.text.setTextCursor(cur)
    assert ws.player.position == b.start                              # Śledź głowicę
    win.text.setPlainText(win.text.toPlainText() + "\n## 3 · Gra\nnowy\nz enterem\n")
    win.ask = lambda *_a: True
    assert win.apply()
    new = SC.entries(ws.seq)[-1]
    assert new.text == "nowy\nz enterem" and new.style == "game" and new.start == b.end
    ws.close()


def test_apply_new_blocks_custom_duration(qapp):
    seq, pool = _seq()
    a = SC.insert_line(seq, 1 * S, text="a", duration=5 * S)
    assert a.start == S and a.end == 6 * S
    blocks, _e = SC.parse("## 1\na\n\n## 2\nnowy 1\n\n## 3\nnowy 2\n")
    SC.apply(seq, pool, [a.uid], blocks, duration=8 * S)
    n1, n2 = SC.entries(seq)[-2:]
    assert (n1.start, n1.end) == (6 * S, 14 * S) and (n2.start, n2.end) == (14 * S, 22 * S)


def test_ui_script_duration_setting(qapp, tmp_path, clip4):
    from studio_hd.ui.settings_dialog import SettingsDialog
    from studio_hd.ui.video.visuals import script_duration
    w, ws = _vw(tmp_path, clip4)
    assert script_duration(ws.settings) == SC.SCRIPT_DURATION_S        # domyślnie 3 s
    dlg = SettingsDialog(w.settings, w)
    vp = dlg.page("video")
    assert vp.script_dur.value() == SC.SCRIPT_DURATION_S
    vp.script_dur.setValue(7.5)
    dlg.apply_now()
    dlg.done(0)
    assert float(ws.settings.value("video/script_dur")) == 7.5
    a = ws.add_script_line(0, at=S)
    assert a.end - a.start == s_to_ticks(7.5)
    ws.show_script()
    win = ws.script_window
    win.text.setPlainText(win.text.toPlainText() + "\n## 2 · Gra\nnowy\n")
    win.ask = lambda *_a: True
    assert win.apply()
    new = SC.entries(ws.seq)[-1]
    assert new.start == a.end and new.end - new.start == s_to_ticks(7.5)
    ws.settings.setValue("video/script_dur", "zepsute")                 # błędna wartość → 3 s
    assert script_duration(ws.settings) == SC.SCRIPT_DURATION_S
    ws.settings.setValue("video/script_dur", 500)                       # poza zakresem → 60 s
    assert script_duration(ws.settings) == 60.0
    ws.close()


def test_ui_styles_dialog_textab_and_menu(qapp, tmp_path, clip4):
    w, ws = _vw(tmp_path, clip4)
    a = ws.add_script_line(1, at=S)
    dlg = ws.show_script_styles(run=False)
    assert dlg.list.count() == 2 and dlg.list.item(1).text().startswith("Gra")
    dlg.list.setCurrentRow(1)
    dlg.color.set_color("#00ff00", emit=True)
    dlg.place_box.setCurrentIndex(dlg.place_box.findData("top"))
    dlg._changed()
    dlg.add_style()
    assert dlg.list.count() == 3 and dlg.styles()[2]["id"] == "s1"
    dlg.move_style(-1)                                                # nowy styl na 2. miejsce → klawisz G
    n = ws.apply_script_styles(dlg.styles())
    assert n == 1 and SC.styles_of(ws.seq)[1]["id"] == "s1"
    assert a.props["element"]["items"][0]["props"]["color"] == "#00ff00"
    assert a.props["rect"][1] == pytest.approx(ws.seq.height * 0.08)
    assert ws.actions_by_id["script_line2"].text().startswith("Napis scenariusza: Styl")
    w.undo()
    assert ws.seq.script_styles is None
    # Właściwości → Tekst: styl scenariusza
    ws.timeline.select([a.uid])
    ws.show_properties("text")
    tab = ws.inspector.pages["text"] if hasattr(ws.inspector, "pages") else None
    if tab is None:
        from studio_hd.ui.video.inspector import TextTab
        tab = next(x for x in ws.inspector.findChildren(TextTab))
    i = tab.script_style.findData("story")
    tab.script_style.setCurrentIndex(i)
    tab._apply_script_style(i)
    assert SC.style_id(edit.find_clip(ws.seq, a.uid)[1]) == "story"
    # menu pustego miejsca ścieżki
    track = ws.seq.tracks[0]
    m = ws.build_context_menu(None, track.uid, 3 * S)
    sub = next(x.menu() for x in m.actions() if x.menu() and x.text() == "Wstaw napis scenariusza tutaj")
    assert [x.text() for x in sub.actions() if x.text()][:2] == ["Narracja", "Gra"]
    sub.actions()[1].trigger()
    assert any(c.start == 3 * S and SC.style_id(c) == "game" for c in _script_clips(ws))
    ws.close()
