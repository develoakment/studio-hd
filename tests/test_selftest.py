"""Etap 11: ``--selftest`` z Trybem Wideo (jak w ``build.ps1`` na zbudowanej aplikacji) i koder Media Foundation."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_selftest_cli_graphics_and_video(tmp_path):
    """``python -m studio_hd --selftest DIR libx264`` – osobny proces, wynik w ``selftest.txt``, kod 0."""
    out = tmp_path / "st"
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("STUDIOHD_DATA", None)                     # selftest sam kieruje dane programu do DIR/data
    r = subprocess.run([sys.executable, "-m", "studio_hd", "--selftest", str(out), "libx264"], cwd=ROOT, env=env,
                       capture_output=True, timeout=240)
    text = (out / "selftest.txt").read_text(encoding="utf-8")
    assert r.returncode == 0, text + r.stderr.decode(errors="replace")
    lines = text.splitlines()
    assert lines[1].startswith("OK grafika") and lines[2].startswith("OK wideo ")
    rep = json.loads(lines[2][len("OK wideo "):])
    assert rep["exports"] == [{"encoder": "libx264", "frames": 60, "size": rep["exports"][0]["size"]}]
    assert rep["ffmpeg"].startswith("PyAV ") and rep["audio_out"].startswith("pominięte")
    assert (out / "data" / "encoders.json").is_file()             # stan koderów nie trafił do danych użytkownika
    assert (out / "video" / "selftest_frame.png").is_file() and (out / "video" / "selftest_video.shd").is_file()


def test_selftest_reports_failure(qapp, tmp_path, monkeypatch):
    from studio_hd import app
    from studio_hd.video import selftest as VS
    monkeypatch.setattr(VS, "run", lambda *_a, **_k: (_ for _ in ()).throw(VS.SelftestError("zepsute")))
    assert app.selftest(str(tmp_path)) == 1
    text = (tmp_path / "selftest.txt").read_text(encoding="utf-8")
    assert "OK grafika" in text and "BŁĄD" in text and "zepsute" in text


def test_selftest_rejects_fallback_encoder(qapp, tmp_path, monkeypatch):
    """Wybrany koder, który zawiódł i został zastąpiony zapasowym, to błąd selftestu (inaczej build by go ukrył)."""
    import pytest
    from studio_hd.video import export as E
    from studio_hd.video import selftest as VS
    real = E.export_sequence

    def fake(job, *a, **k):
        if job.encoder == "h264_mf":
            raise E.EncoderError("koder nie ruszył")
        return real(job, *a, **k)
    monkeypatch.setattr(E, "export_sequence", fake)
    monkeypatch.setattr(E, "fallback_order", lambda first: [first, "libx264"])
    with pytest.raises(VS.SelftestError, match="eksport przez libx264"):
        VS.run(tmp_path, ["h264_mf"])


def test_media_foundation_retries_without_hardware(monkeypatch, tmp_path):
    """MFT karty odrzuca ustawienia (EINVAL w procesie z Qt) → ten sam koder programowo, bez zmiany na zapasowy."""
    from studio_hd.video import export as E
    calls = []

    def fake(job, *a, **k):
        calls.append((job.encoder, job.hw))
        if job.hw:
            raise E.EncoderError("avcodec_open2 returned 22")
        return E.ExportResult(job.path, job.encoder, 1, 0.1, 0.1, 10, 64, 36)
    monkeypatch.setattr(E, "export_sequence", fake)
    monkeypatch.setattr(E, "fallback_order", lambda first: [first, "libx264"])
    res = E.export_with_fallback(E.ExportJob(None, None, str(tmp_path / "a.mp4"), encoder="h264_mf"))
    assert calls == [("h264_mf", True), ("h264_mf", False)] and res.encoder == "h264_mf" and res.fallback == []
    assert E.encoder_options("h264_mf", "standard", hw=False)["hw_encoding"] == "0"
    assert E.encoder_options("h264_mf", "standard")["hw_encoding"] == "1"
    # inne kodery nie są ponawiane bez sprzętu
    calls.clear()
    monkeypatch.setattr(E, "fallback_order", lambda first: [first])
    try:
        E.export_with_fallback(E.ExportJob(None, None, str(tmp_path / "b.mp4"), encoder="h264_nvenc"))
    except E.EncoderError:
        pass
    assert calls == [("h264_nvenc", True)]
