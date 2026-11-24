"""Tryb Wideo, etap 2: czytniki obrazu/dźwięku, kompozytor i miks."""
from __future__ import annotations

import numpy as np
import pytest

from studio_hd.video.compositor import AudioMixer, Compositor, fit_rect
from studio_hd.video.decoder import AudioReader, VideoReader
from studio_hd.video.media import probe
from studio_hd.video.timeline import MediaPool, MediaRef, Sequence, s_to_ticks
from tests.media_samples import make_video

S = s_to_ticks(1)


@pytest.fixture(scope="module")
def clip3(tmp_path_factory):
    p = make_video(tmp_path_factory.mktemp("dec") / "c.mp4", seconds=3, fps=30)
    return p, probe(p)


def _bgr(arr):
    b, g, r = (int(x) for x in arr[arr.shape[0] // 2, arr.shape[1] // 2, :3])
    return r, g, b


def _dominant(rgb) -> str:
    return "rgb"[int(np.argmax(rgb))]


def test_video_reader_exact_and_sequential(clip3):
    p, info = clip3
    r = VideoReader(p, info)
    assert _dominant(_bgr(r.frame(0.5, 160, 90))) == "r"
    assert r.frame(0.5, 160, 90).shape == (90, 160, 4)
    assert _dominant(_bgr(r.frame(29 / 30, 160, 90))) == "r"           # ostatnia klatka 1. sekundy
    assert _dominant(_bgr(r.frame(1.0, 160, 90))) == "b"               # pierwsza klatka 2. sekundy
    seeks = r.seeks
    for i in range(30, 75):                                            # odtwarzanie: klatka po klatce
        r.frame(i / 30, 160, 90)
    assert r.seeks == seeks                                            # bez seek
    assert _dominant(_bgr(r.frame(2.2, 160, 90))) == "g"
    r.frame(0.2, 160, 90)                                              # cofnięcie → seek
    assert r.seeks == seeks + 1
    assert _dominant(_bgr(r.frame(99, 160, 90))) == "g"                # poza końcem: ostatnia klatka
    r.close()


def test_audio_reader_continuous_and_seek(clip3):
    p, _info = clip3
    a = AudioReader(p, 0, 48000)
    first = a.read(0, 4800)
    nxt = a.read(4800, 4800)
    whole = np.concatenate([first, nxt])
    t = np.arange(9600) / 48000
    ref = 0.5 * np.sin(2 * np.pi * 440 * t)
    corr = np.corrcoef(whole[2000:, 0], ref[2000:])[0, 1]
    assert corr > 0.98 and a.seeks == 1                                # ciągle, sinus 440 Hz w fazie
    mid = a.read(48000 * 2, 480)
    assert np.abs(mid).max() > 0.3
    assert np.abs(a.read(48000 * 10, 480)).max() == 0                  # za końcem: cisza
    assert AudioReader(p, 1, 48000).read(48000, 4800)[:, 0].std() < 0.06   # mikrofon (cichy 880 Hz)


def _seq_with(p, info, **kw):
    ref = MediaRef("m1", str(p), "sig", info)
    pool = MediaPool([ref])
    seq = Sequence.create(**kw)
    seq.insert_media(ref)
    return seq, pool, ref


def test_compositor_letterbox_and_tracks(clip3, qapp):
    p, info = clip3
    seq, pool, ref = _seq_with(p, info, width=1080, height=1920, fps=30)   # pion: pasy góra/dół
    comp = Compositor(pool)
    img = comp.render(seq, s_to_ticks(0.5), 0.25)
    assert (img.width(), img.height()) == (270, 480)
    assert img.pixelColor(135, 10).black() > 240 or img.pixelColor(135, 10).value() < 10   # pas
    c = img.pixelColor(135, 240)
    assert c.red() > 150 and c.blue() < 90
    assert comp.render(seq, s_to_ticks(1.5), 0.25).pixelColor(135, 240).blue() > 150
    seq.tracks[0].hidden = True
    assert comp.render(seq, s_to_ticks(0.5), 0.25).pixelColor(135, 240).value() < 10
    seq.tracks[0].hidden = False
    assert comp.render(seq, 10 * S, 0.25).pixelColor(135, 240).value() < 10              # za klipami: czerń
    ref.path = str(p) + ".brak"                                                         # brak pliku
    comp2 = Compositor(pool)
    assert comp2.render(seq, s_to_ticks(0.5), 0.25).pixelColor(135, 240).red() >= 30
    comp.close()


def test_mixer_mute_and_fades(clip3):
    p, info = clip3
    seq, pool, _ref = _seq_with(p, info, fps=30)
    mix = AudioMixer(pool, 48000)
    a = mix.mix(seq, 48000, 4800)
    assert 0.4 < np.abs(a).max() <= 0.56                               # gra 0,5 + mikrofon 0,05
    assert np.abs(mix.mix(seq, 0, 96)[:8]).max() < 0.05                # wejście bez trzasku
    for t in seq.tracks_of("audio"):
        t.muted = True
    assert np.abs(mix.mix(seq, 48000, 4800)).max() == 0
    seq.tracks_of("audio")[1].muted = False
    assert np.abs(mix.mix(seq, 48000, 4800)).max() < 0.06              # tylko mikrofon
    assert np.abs(mix.mix(seq, 48000 * 4, 480)).max() == 0             # za końcem
    mix.close()


def test_fit_rect():
    assert fit_rect(1920, 1080, 1920, 1080) == (0, 0, 1920, 1080)
    assert fit_rect(1920, 1080, 1080, 1920) == (0, 656, 1080, 608)
    assert fit_rect(1080, 1920, 1920, 1080)[2:] == (608, 1080)


def test_thumbs_atlas_and_visuals(clip3, qapp, tmp_path):
    from studio_hd.ui.video.visuals import MediaVisuals
    from studio_hd.video.media import MediaCache
    p, info = clip3
    times, atlas, tw, th = MediaCache("sigthumbs", tmp_path / "c").thumbs(p, info)
    assert len(times) == 3 and list(times) == sorted(times) and (tw, th) == (96, 54)   # klatka kluczowa co 1 s
    assert MediaCache("sigthumbs", tmp_path / "c").thumbs(p, info)[1] == atlas          # z pamięci podręcznej
    v = MediaVisuals()
    ref = MediaRef("m1", str(p), "sigvis", info)
    assert v.thumbs(ref) is None                                                       # liczone w tle
    v.wait()
    qapp.processEvents()
    th_ = v.thumbs(ref)
    assert th_ is not None and th_.index_at(1.5) == 1 and th_.index_at(99) == 2
    assert th_.atlas.pixelColor(th_.tw + 40, 20).blue() > 150                          # 2. miniatura niebieska
    assert v.wave(ref, 0) is None
    v.wait()
    qapp.processEvents()
    assert v.wave(ref, 0).max() == 1.0
