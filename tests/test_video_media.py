"""Tryb Wideo, etap 1: analiza mediów, klatki, fale dźwięku, biblioteka, model sekwencji, projekt, pakiet SFX."""
from __future__ import annotations

import shutil
from fractions import Fraction
from pathlib import Path

import pytest

from media_samples import make_video, make_wav


@pytest.fixture
def clip(tmp_path) -> Path:
    return make_video(tmp_path / "nagranie.mp4", seconds=3)


def _dominant(px) -> int:
    return max(range(3), key=lambda i: px[i])


# ---------------------------------------------------------------- media.py

def test_probe_video_with_two_audio_tracks(clip):
    from studio_hd.video.media import media_kind, probe
    info = probe(clip)
    assert info.has_video and (info.width, info.height) == (320, 180)
    assert info.fps_num / info.fps_den == 30
    assert abs(info.duration - 3.0) < 0.15
    assert [t.title for t in info.audio] == ["Gra", "Mikrofon"]
    assert [t.position for t in info.audio] == [0, 1]
    assert not info.vfr
    assert media_kind(info) == "video"
    assert "320×180" in info.summary() and "2 ścieżki audio" in info.summary()


def test_probe_audio_kinds(tmp_path):
    from studio_hd.video.media import media_kind, probe
    short = probe(make_wav(tmp_path / "pop.wav", 0.5))
    long_ = probe(make_wav(tmp_path / "muzyka.wav", 20))
    assert not short.has_video and len(short.audio) == 1
    assert media_kind(short) == "sfx" and media_kind(long_) == "music"


def test_probe_rejects_non_media(tmp_path):
    from studio_hd.video.media import MediaError, probe
    bad = tmp_path / "zepsuty.mp4"
    bad.write_bytes(b"to nie jest wideo" * 100)
    with pytest.raises(MediaError):
        probe(bad)
    with pytest.raises(MediaError):
        probe(tmp_path / "brak.mp4")


def test_frames_at_exact_times(clip):
    from studio_hd.video.media import frames_at
    ims = frames_at(clip, [0.5, 1.5, 2.5], max_w=160, max_h=160)
    assert [_dominant(im.getpixel((10, 10))) for im in ims] == [0, 2, 1]   # czerwony, niebieski, zielony
    assert ims[0].size == (160, 90)


def test_waveform_levels(clip):
    from studio_hd.video.media import WAVE_RATE, waveform
    loud, quiet = waveform(clip, 0), waveform(clip, 1)
    assert abs(len(loud) - 3 * WAVE_RATE) <= 3
    assert loud.mean() > 5 * quiet.mean()
    assert 0.6 < loud.max() <= 1.0


def test_signature_detects_same_file(clip, tmp_path):
    from studio_hd.video.media import file_signature
    copy = tmp_path / "kopia.mp4"
    shutil.copy(clip, copy)
    other = make_video(tmp_path / "inne.mp4", seconds=2)
    assert file_signature(clip) == file_signature(copy) != file_signature(other)


def test_media_cache(clip):
    from studio_hd.video.media import STRIP_FRAMES, MediaCache, file_signature, load_strip
    c = MediaCache(file_signature(clip))
    assert c.info(clip).duration > 2.8
    assert (c.dir / "info.json").exists()
    assert c.poster(clip).exists()
    frames = load_strip(c.strip(clip))
    assert len(frames) == STRIP_FRAMES
    w = c.wave(clip, 1)
    assert (c.dir / "wave_1.npy").exists() and len(c.wave(clip, 1)) == len(w)


# ---------------------------------------------------------------- timeline.py

def test_format_duration():
    from studio_hd.video.media import format_duration
    assert format_duration(0.38) == "0,4 s"
    assert format_duration(83) == "1:23"
    assert format_duration(2826.5) == "47:06"
    assert format_duration(7322) == "2:02:02"


def test_ticks_and_timecode():
    from studio_hd.video.timeline import TICKS_PER_SECOND, s_to_ticks, snap_to_frame, ticks_to_timecode
    for fps in (24, 25, 30, 50, 60, 120):
        assert TICKS_PER_SECOND % fps == 0
    for rate in (8000, 44100, 48000, 96000):
        assert TICKS_PER_SECOND % rate == 0
    assert ticks_to_timecode(s_to_ticks(61.5), Fraction(60)) == "00:01:01:30"
    ntsc = Fraction(60000, 1001)
    snapped = snap_to_frame(s_to_ticks(1.0), ntsc)
    assert abs(snapped / TICKS_PER_SECOND - 60 / float(ntsc)) < 1e-6


def test_insert_media_links_video_and_each_audio_track(clip):
    from studio_hd.video.timeline import MediaPool, Sequence, s_to_ticks
    pool = MediaPool()
    ref = pool.add(clip)
    assert pool.add(clip) is ref                          # ten sam plik = jedno medium
    seq = Sequence.create("Odcinek", fps=60)
    clips = seq.insert_media(ref)
    assert [c.stream for c in clips] == ["video", "audio:0", "audio:1"]
    assert len({c.link for c in clips}) == 1
    assert len(seq.tracks_of("audio")) == 2 and len(seq.tracks_of("video")) == 1
    second = seq.insert_media(ref, src_in=s_to_ticks(1), src_out=s_to_ticks(2))
    assert second[0].start == clips[0].end                # dokładanie na koniec
    assert len(seq.tracks_of("audio")) == 2               # ta sama para ścieżek audio
    overlap = seq.insert_media(ref, at=0)
    assert len(seq.tracks_of("video")) == 2               # kolizja → nowa ścieżka wideo
    assert overlap[0].start == 0


def test_sequence_roundtrip(clip):
    from studio_hd.video.timeline import MediaPool, Sequence
    pool = MediaPool()
    seq = Sequence.create("Short", 1080, 1920, fps=60)
    seq.insert_media(pool.add(clip))
    seq.tracks[1].voice = True
    seq.markers.append({"uid": "m1", "time": 123, "name": "Boss", "color": "#ff0", "note": ""})
    back = Sequence.from_dict(seq.to_dict())
    assert back.to_dict() == seq.to_dict()
    pool2 = MediaPool.from_list(pool.to_list())
    assert [r.info.to_dict() for r in pool2] == [r.info.to_dict() for r in pool]


def test_media_pool_relink_and_search(clip, tmp_path):
    from studio_hd.video.timeline import MediaPool
    pool = MediaPool()
    ref = pool.add(clip)
    moved = tmp_path / "nowy_dysk" / "nagrania"
    moved.mkdir(parents=True)
    shutil.move(str(clip), moved / clip.name)
    assert pool.missing() == [ref]
    other = make_video(tmp_path / "inne.mp4", seconds=2)
    assert pool.relink(ref.uid, other) is False           # inna zawartość – odrzucone
    assert pool.search_folder(tmp_path / "nowy_dysk") == [ref]
    assert not pool.missing() and Path(ref.path) == (moved / clip.name).resolve()


# ---------------------------------------------------------------- projekt .shd

def test_project_keeps_media_and_finds_moved_folder(qapp, clip, tmp_path):
    from studio_hd.core.project import Project
    from studio_hd.video.timeline import Sequence
    folder = tmp_path / "Odcinek 12"
    folder.mkdir()
    rec = folder / "nagranie.mp4"
    shutil.move(str(clip), rec)
    p = Project("Odcinek 12")
    seq = Sequence.create("Odcinek 12", fps=60)
    seq.insert_media(p.media.add(rec))
    p.sequences.append(seq)
    path = p.save(str(folder / "odcinek.shd"))
    # cały folder przeniesiony (np. na inny dysk) – nagranie odnajduje się względem projektu
    moved = tmp_path / "Archiwum" / "Odcinek 12"
    moved.parent.mkdir()
    shutil.move(str(folder), moved)
    q = Project.load(str(moved / Path(path).name))
    assert len(q.sequences) == 1 and q.sequences[0].to_dict() == seq.to_dict()
    ref = next(iter(q.media))
    assert not ref.missing and Path(ref.path) == (moved / "nagranie.mp4").resolve()
    # plik usunięty → brakujący, projekt nadal się otwiera
    (moved / "nagranie.mp4").unlink()
    q2 = Project.load(str(moved / Path(path).name))
    assert [r.uid for r in q2.media.missing()] == [ref.uid]


def test_old_projects_without_video_still_load(qapp, tmp_path):
    import json
    import zipfile
    from studio_hd.core.project import Project
    p = Project("Stary")
    path = p.save(str(tmp_path / "stary.shd"))
    with zipfile.ZipFile(path) as z:
        data = json.loads(z.read("project.json"))
    data.pop("media")
    data.pop("sequences")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps(data))
    q = Project.load(path)
    assert q.sequences == [] and len(q.media) == 0


# ---------------------------------------------------------------- biblioteka

def test_library_links_video_and_copies_audio(clip, tmp_path):
    from studio_hd.core.assets_db import AssetLibrary
    lib = AssetLibrary(tmp_path / "lib")
    r = lib.import_file(str(clip), tags=["gameplay"])
    assert r.status == "added"
    a = lib.get(r.aid)
    assert a.kind == "video" and a.linked and Path(a.path) == clip.resolve()
    assert (a.w, a.h) == (320, 180) and a.media_info.duration > 2.8
    assert lib.thumb_path(a.id)
    assert lib.import_file(str(clip)).status == "exists"
    music = lib.get(lib.import_file(str(make_wav(tmp_path / "podklad.wav", 20))).aid)
    assert music.kind == "music" and not music.linked
    assert Path(music.path).parent == lib.files
    lib.cleanup_orphans()
    assert Path(music.path).exists() and clip.exists()    # sprzątanie nie rusza nagrań ani używanego audio
    lib.delete(a.id)
    lib.cleanup_orphans()
    assert clip.exists()                                  # usunięcie z biblioteki nie kasuje nagrania
    lib.close()


def test_library_missing_video_relink(clip, tmp_path):
    from studio_hd.core.assets_db import AssetLibrary
    lib = AssetLibrary(tmp_path / "lib")
    aid = lib.import_file(str(clip)).aid
    new = tmp_path / "przeniesione.mp4"
    shutil.move(str(clip), new)
    assert lib.get(aid).missing
    assert lib.relink_media(aid, str(make_video(tmp_path / "inne.mp4", 2))) is False
    assert lib.relink_media(aid, str(new)) is True
    assert not lib.get(aid).missing
    # ponowny import z nowego miejsca też naprawia link
    shutil.move(str(new), clip)
    assert lib.get(aid).missing
    assert lib.import_file(str(clip)).status == "exists" and not lib.get(aid).missing
    lib.close()


def test_library_rejects_broken_media(tmp_path):
    from studio_hd.core.assets_db import AssetLibrary
    bad = tmp_path / "uszkodzony.mp4"
    bad.write_bytes(b"\0" * 5000)
    lib = AssetLibrary(tmp_path / "lib")
    r = lib.import_file(str(bad))
    assert r.status == "failed" and r.reason
    lib.close()


def test_sfx_pack_seeded_once(tmp_path):
    from studio_hd.core.assets_db import AssetLibrary
    from studio_hd.paths import RESOURCES_DIR
    folder = RESOURCES_DIR / "sfx"
    n_files = len(list(folder.glob("*.wav")))
    assert n_files >= 12
    lib = AssetLibrary(tmp_path / "lib")
    assert lib.seed_sfx_pack(folder) == n_files
    sfx = lib.search(kind="sfx")
    assert len(sfx) == n_files and all(a.collection and "sfx" in a.tags for a in sfx)
    lib.delete(sfx[0].id)
    assert lib.seed_sfx_pack(folder) == 0                 # usunięty efekt nie wraca przy kolejnym starcie
    assert len(lib.search(kind="sfx")) == n_files - 1
    lib.close()


# ---------------------------------------------------------------- UI

def test_browser_shows_media_and_hover_strip(qtbot, clip, tmp_path):
    from studio_hd.core.assets_db import AssetLibrary
    from studio_hd.ui.asset_browser import AssetBrowser
    lib = AssetLibrary(tmp_path / "lib")
    b = AssetBrowser(lib)
    qtbot.addWidget(b)
    ids = b.import_paths([str(clip), str(make_wav(tmp_path / "pop.wav", 0.4))], report=False)
    assert len(ids) == 2
    b.kind.setCurrentIndex(b.kind.findData("video"))
    assert b.list.count() == 1
    li = b.list.item(0)
    assert "320×180" in li.toolTip() and "Mikrofon" in li.toolTip()
    assert b.strip_frames(ids[0]) is None                 # pierwsze wywołanie – liczenie w tle
    qtbot.waitUntil(lambda: b.strip_frames(ids[0]) is not None, timeout=10000)
    assert len(b.strip_frames(ids[0])) == 10
    b.kind.setCurrentIndex(b.kind.findData("sfx"))
    assert b.list.count() == 1
    lib.close()


def test_main_window_media_asset_not_inserted_on_canvas(qtbot, clip, tmp_path):
    from test_ui import _window
    w = _window(tmp_path)
    qtbot.addWidget(w)
    aid = w.lib.import_file(str(clip)).aid
    before = len(w.scene.design_items())
    w._on_assets_dropped([aid], w.scene.artboard_rect().center())   # upuszczenie na płótno: tylko podpowiedź
    assert len(w.scene.design_items()) == before and w.mode == "graphics"
    assert "trybie Wideo" in w.statusBar().currentMessage()
    w.insert_asset(aid)                                              # dwuklik w bibliotece: oś czasu trybu Wideo
    assert len(w.scene.design_items()) == before
    assert w.mode == "video" and w.video.seq.duration > 0
    w.project.mark_saved()
    w.close()


def test_relink_dialog_buttons_and_search(qtbot, clip, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from studio_hd.ui.relink_dialog import RelinkDialog
    from studio_hd.video.timeline import MediaPool
    pool = MediaPool()
    ref = pool.add(clip)
    dest = tmp_path / "gdzies"
    dest.mkdir()
    shutil.move(str(clip), dest / clip.name)
    dlg = RelinkDialog(pool)
    qtbot.addWidget(dlg)
    assert dlg.tree.topLevelItemCount() == 1
    from test_ui import _all_buttons_without_tip
    assert _all_buttons_without_tip(dlg) == []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    dlg._search_folder()
    assert dlg.changed and not ref.missing
    assert dlg.close_btn.text() == "Gotowe"
