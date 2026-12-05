"""Proces roboczy rozpoznawania mowy (etap 29): ``Studio-HD.exe --stt-worker <zadanie.json>``.

Osobny proces – awaria CTranslate2 albo brak pamięci karty nie wywraca programu ani niezapisanego projektu;
anulowanie = zabicie procesu. Bez Qt.

Zadanie (JSON): ``root`` (folder modeli), ``model``, ``device`` (auto / cpu / cuda), ``language`` ("" = wykryj),
``task`` (transcribe / translate), ``passes`` (etap 30 – kilka przebiegów ``{task, model}``), ``words``, ``prompt`` (słownik), ``items`` – lista ``{id, path, stream, start_s,
end_s}`` (``stt.clip_item``), ``out`` – plik wyników, ``fake`` / ``fake_delay`` (testy).

Wyniki – linie JSON dopisywane do ``out`` (zamknięty program okienkowy nie ma konsoli, więc nie stdout):
``{"status": "loading", "device": "cuda", …}``, ``{"progress": 0.42}``, etap 33: ``{"stage": "audio" | "recognize",
"clip": i, "clips": n, "pass": p, "passes": m, "task": …}`` i ``{"block": k, "blocks": n, "text": …}`` (fragment mowy
k z n, ostatnio rozpoznane zdanie), ``{"item": id, "offset": s, "segments":
[[start, end, tekst, słowa], …]}`` (czasy pliku), ``{"warning": …}``, ``{"done": true, "seconds": t, "device": …}``,
``{"error": …, "kind": …}``. Kod wyjścia: 0 – gotowe, 1 – błąd, 2 – anulowane.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from studio_hd.video import stt
from studio_hd.video import stt_models as SM


def make_engine(job: dict):
    if stt._ENGINE is not None:                         # testy w procesie: podstawiony silnik
        return stt._ENGINE
    from studio_hd.video import stt_whisper as W
    if job.get("fake"):
        return W.FakeEngine(float(job.get("fake_delay", 0.0) or 0.0))
    return W.WhisperEngine(job.get("model", ""), job.get("device", "auto"), Path(job["root"]) if job.get("root")
                           else None)


def _call(eng, audio, job: dict, progress, cancel, on_info):
    import inspect
    kw = dict(language=job.get("language") or None, task=job.get("task", "transcribe"), progress=progress,
              cancel=cancel)
    try:
        params = inspect.signature(eng.transcribe).parameters
    except (TypeError, ValueError):
        params = {}
    extra = {"words": bool(job.get("words", True)), "prompt": job.get("prompt", ""), "on_info": on_info}
    kw.update({k: v for k, v in extra.items() if k in params})   # prosty silnik (etap 28) – bez tych opcji
    return eng.transcribe(audio, 0, **kw)


def passes(job: dict) -> list[dict]:
    """Przebiegi zadania (etap 30): ``job["passes"]`` = ``[{"task", "model"}, …]`` – „oryginał i angielski” to dwa
    przebiegi (tłumaczenie może iść innym modelem, bo turbo nie tłumaczy); bez listy – jeden z ``task`` / ``model``."""
    ps = [p for p in job.get("passes") or [] if isinstance(p, dict)]
    if not ps:
        ps = [{"task": job.get("task", "transcribe"), "model": job.get("model", "")}]
    return [{"task": p.get("task") or "transcribe", "model": p.get("model") or job.get("model", "")} for p in ps]


def run(job: dict, emit: Callable[[dict], None], cancel: threading.Event | None = None) -> int:
    """Wykonuje zadanie, wyniki przez ``emit``. Zwraca kod wyjścia. Kilka przebiegów – wspólny postęp, wyniki
    ``item`` z polem ``task``, ``done`` z listą ``passes`` (pomiar czasu każdego modelu)."""
    t0 = time.perf_counter()
    if job.get("root"):
        SM.configure(job["root"])
    try:
        items = list(job.get("items") or [])
        lens = [max(0.01, float(it["end_s"]) - float(it["start_s"])) for it in items]
        ps = passes(job)
        audio_total = sum(lens) or 1.0
        total = audio_total * len(ps)
        done = 0.0
        emit({"progress": 0.0})
        stats: list[dict] = []
        cache: dict[str, object] = {}
        keep = len(ps) > 1 and audio_total <= 1800      # dwa przebiegi – bez ponownego dekodowania (≤ 115 MB)
        for pi, p in enumerate(ps, 1):
            t1 = time.perf_counter()
            pj = dict(job, task=p["task"], model=p["model"])
            eng = None                                    # poprzedni model zwalnia pamięć przed następnym
            eng = make_engine(pj)
            for ci, (it, ln) in enumerate(zip(items, lens), 1):
                if cancel is not None and cancel.is_set():
                    raise SM.Cancelled()
                # etap 33: bieżący etap dla bloczka „Zadania w tle” (klucze inne niż wyniki: bez "item")
                where = {"clip": ci, "clips": len(items), "pass": pi, "passes": len(ps), "task": p["task"]}
                audio = cache.get(it["id"])
                if audio is None:
                    emit({"stage": "audio", **where})
                    audio = stt.load_audio(it["path"], int(it.get("stream", 0)), float(it["start_s"]),
                                           float(it["end_s"]), cancel)
                    if keep:
                        cache[it["id"]] = audio
                emit({"stage": "recognize", **where})

                def prog(d, n, base=done, ln=ln):
                    frac = (float(d) / float(n)) if n else 1.0
                    emit({"progress": round(min(1.0, (base + ln * min(1.0, frac)) / total), 4)})
                segs = _call(eng, audio, pj, prog, cancel, emit)
                if cancel is not None and cancel.is_set():
                    raise SM.Cancelled()
                emit({"item": it["id"], "task": p["task"], "offset": audio.offset_s,
                      "segments": [s.shifted(audio.offset_s).to_json() for s in segs]})
                done += ln
                emit({"progress": round(min(1.0, done / total), 4)})
            stats.append({"task": p["task"], "seconds": round(time.perf_counter() - t1, 2),
                          "audio_s": round(audio_total, 2), "device": getattr(eng, "used_device", "") or "",
                          "model": getattr(eng, "model_id", lambda: "")()})
        emit({"done": True, "seconds": round(time.perf_counter() - t0, 2), "audio_s": round(audio_total, 2),
              "device": stats[-1]["device"] if stats else "", "model": stats[0]["model"] if stats else "",
              "passes": stats})
        return 0
    except SM.Cancelled:
        emit({"cancelled": True})
        return 2
    except Exception as e:  # noqa: BLE001 – każdy błąd wraca do programu jako komunikat
        kind = type(e).__name__
        emit({"error": str(e) or kind, "kind": kind})
        return 1


def main(job_path: str) -> int:
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    out = Path(job.get("out") or (str(job_path) + ".out"))
    lock = threading.Lock()
    f = open(out, "a", encoding="utf-8")

    def emit(d: dict) -> None:
        with lock:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
            f.flush()
    try:
        return run(job, emit)
    finally:
        f.close()


def read_lines(path: Path, pos: int) -> tuple[list[dict], int]:
    """Nowe pełne linie pliku wyników od bajtu ``pos`` → (zdarzenia, nowa pozycja)."""
    try:
        with open(path, "rb") as f:
            f.seek(pos)
            data = f.read()
    except OSError:
        return [], pos
    end = data.rfind(b"\n")
    if end < 0:
        return [], pos
    out = []
    for line in data[:end].splitlines():
        try:
            out.append(json.loads(line.decode("utf-8")))
        except ValueError:
            continue
    return out, pos + end + 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
