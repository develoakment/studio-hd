"""Nowości, etap 28: Voice to text – przygotowanie (bez silnika): segmenty → napisy scenariusza w nowej linii."""
from __future__ import annotations

import pytest

from studio_hd.video import edit
from studio_hd.video import script as SC
from studio_hd.video import stt
from studio_hd.video.document import SequenceDocument
from studio_hd.video.media import AudioTrack, MediaInfo
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks, snap_to_frame

S = s_to_ticks(1)


def _voice(seconds=60.0, start=10 * S, src_in=5 * S, length=20 * S):
    """Sekwencja z klipem głosu: plik od 5 s (przycięty początek), na osi od 10 s, 20 s długości."""
    info = MediaInfo(path="g.wav", size=1, duration=seconds, has_video=False,
                     audio=[AudioTrack(0, 0, "pcm_s16le", 1, 48000)])
    ref = MediaRef("g", "C:/nie-ma/g.wav", "sig", info)
    seq = Sequence.create(fps=60)
    t = edit.voice_track(seq, start, start + length)
    c = edit.Clip("v1", "g", start, src_in, src_in + length, "audio:0", "", "Głos 001")
    t.clips.append(c)
    return seq, MediaPool([ref]), c


def test_no_engine():
    e = stt.engine()
    assert isinstance(e, stt.NoEngine) and not e.available()
    assert e.reason == stt.NO_MODEL                                # etap 29: brak modelu w folderze testu
    with pytest.raises(RuntimeError):
        e.transcribe("x.wav", task="translate")


def test_captions_time_mapping_trim_and_track(qapp):
    seq, _pool, c = _voice()
    segs = [stt.Segment(1.0, 4.0, "przed klipem"),                 # w pliku przed src_in (5 s) – pominięty
            stt.Segment(4.0, 7.0, "na początku"),                  # przycięty do początku klipu
            stt.Segment(10.0, 12.5, "w środku"),
            stt.Segment(24.0, 27.0, "na końcu"),                   # przycięty do końca (plik 25 s)
            stt.Segment(40.0, 42.0, "za klipem")]
    out = stt.captions_from_segments(seq, c, segs)
    assert [SC.text_of(x) for x in out] == ["na początku", "w środku", "na końcu"]
    a, b, d = out
    assert (a.start, a.end) == (10 * S, 12 * S)                  # plik 5–7 s → oś 10–12 s
    assert (b.start, b.end) == (15 * S, snap_to_frame(int(17.5 * S), seq.fps))
    assert (d.start, d.end) == (29 * S, 30 * S)
    tr = edit.find_clip(seq, a.uid)[0]
    assert tr.name == "Napisy – Głos" and tr.kind == "overlay" and seq.visual_stack()[-1] is tr
    assert all(SC.is_script(x) and SC.style_id(x) == "story" and x.props["script"]["from"] == "v1" for x in out)
    ents = SC.entries(seq)
    assert [e.text for e in ents] == ["na początku", "w środku", "na końcu"]
    assert "00:00:15,000 --> 00:00:17,500" in SC.to_srt(ents)


def test_captions_speed_merge_and_split(qapp):
    seq, _pool, c = _voice(start=0, src_in=0, length=20 * S)
    c.props["speed"] = 2.0                                       # klip 2× – 20 s pliku na 10 s osi
    c.props["len"] = 10 * S
    out = stt.captions_from_segments(seq, c, [stt.Segment(2.0, 4.0, "szybko")])
    assert (out[0].start, out[0].end) == (1 * S, 2 * S)
    c.props.pop("speed")
    c.props.pop("len")
    segs = [stt.Segment(1.0, 1.3, "Tak."), stt.Segment(1.4, 3.0, "Idziemy dalej"),
            stt.Segment(5.0, 9.0, " ".join(["słowo"] * 40))]
    out = stt.captions_from_segments(seq, c, segs)                # ponownie: zastępuje poprzednie
    texts = [SC.text_of(x) for x in out]
    assert texts[0] == "Tak. Idziemy dalej" and out[0].start == S and out[0].end == 3 * S
    long = out[1:]
    assert len(long) >= 2 and " ".join(SC.text_of(x) for x in long) == " ".join(["słowo"] * 40)
    assert long[0].start == 5 * S and long[-1].end == 9 * S
    assert all(long[i].end <= long[i + 1].start for i in range(len(long) - 1))
    assert all(stt._lines(seq, SC.style(seq, "story"), SC.text_of(x)) <= stt.MAX_LINES for x in long)
    assert len([x for _t, x in edit.all_clips(seq) if SC.is_script(x)]) == len(out)


def test_regenerate_keeps_edited_and_one_undo_step(qapp):
    seq, pool, c = _voice()
    doc = SequenceDocument(seq, pool)
    segs = [stt.Segment(6.0, 8.0, "pierwszy"), stt.Segment(10.0, 12.0, "drugi")]
    doc.edit("Napisy z głosu", lambda: stt.captions_from_segments(seq, c, segs))
    assert doc.undo_stack.count() == 1
    caps = [x for _t, x in edit.all_clips(seq) if SC.is_script(x)]
    first = min(caps, key=lambda x: x.start)
    SC.set_text(seq, pool, first, "pierwszy – poprawiony")         # ręczna poprawka (okno Scenariusz)
    assert first.props["script"]["edited"] is True
    other = max(caps, key=lambda x: x.start)
    SC.restyle(seq, other, SC.style(seq, "game"))                  # zmiana stylu bez zmiany tekstu
    assert other.props["script"]["from"] == "v1" and "edited" not in other.props["script"]
    segs2 = [stt.Segment(6.0, 8.0, "pierwszy NOWY"), stt.Segment(10.0, 12.0, "drugi NOWY")]
    stt.captions_from_segments(seq, c, segs2)
    texts = sorted(SC.text_of(x) for _t, x in edit.all_clips(seq) if SC.is_script(x))
    assert texts == ["drugi NOWY", "pierwszy – poprawiony"]
    doc.undo_stack.undo()
    assert not any(SC.is_script(x) for _t, x in edit.all_clips(seq))
    assert not any(t.name == "Napisy – Głos" for t in seq.tracks)


def test_second_voice_track_gets_own_line(qapp):
    seq, _pool, c = _voice()
    t2 = edit.voice_track(seq, 10 * S, 20 * S)                     # dubel – „Głos 2”
    c2 = edit.Clip("v2", "g", 10 * S, 0, 5 * S, "audio:0")
    t2.clips.append(c2)
    a = stt.captions_from_segments(seq, c, [stt.Segment(6, 7, "jeden")])[0]
    b = stt.captions_from_segments(seq, c2, [stt.Segment(0, 1, "dwa")])[0]
    assert edit.find_clip(seq, a.uid)[0].name == "Napisy – Głos"
    assert edit.find_clip(seq, b.uid)[0].name == "Napisy – Głos 2"
