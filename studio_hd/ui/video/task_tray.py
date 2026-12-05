"""Bloczek „Zadania w tle” (Tryb Wideo, etap 33): co program robi w tle, na jakim etapie i ile jeszcze zostało.

- ``Task`` – jedno zadanie: tytuł, etap („Rozpoznawanie mowy · klip 2 z 5 · fragment 14 z 37”), szczegół (ostatnio
  rozpoznane zdanie, plik, megabajty), postęp (``None`` – nieokreślony), szacowany czas do końca, anulowanie,
- ``TaskCenter`` – rejestr zadań bez widżetów: źródła wołają ``start`` / ``update`` / ``finish``; zadanie krótsze niż
  ``SHOW_DELAY_S`` (np. miniatury z pamięci podręcznej) w ogóle się nie pokazuje, zakończone znika po
  ``KEEP_DONE_S`` (błąd – po ``KEEP_ERROR_S``),
- ``TaskTray`` – karta w prawym dolnym rogu Trybu Wideo, zwijana do jednej linii (``video/tasks_collapsed``),
- ``wire(ws)`` – źródła: napisy z głosu (``SttJobs``), wczytywanie miniatur i fal dźwięku (``MediaVisuals``),
  pliki podglądowe (proxy), odszumianie, pobieranie modeli mowy, ocena sprzętu.

Eksport ma własne okno z postępem – tutaj go nie ma.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QProgressBar, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from studio_hd.i18n import language, tr
from studio_hd.ui.icons import icon
from studio_hd.ui.theme import set_role
from studio_hd.ui.tips import set_tip

SHOW_DELAY_S = 0.8          # krótsze zadania nie migają kartą
KEEP_DONE_S = 3.0           # „Gotowe” zostaje chwilę widoczne
KEEP_ERROR_S = 10.0
TICK_MS = 300               # odświeżanie czasu do końca i znikanie zakończonych
MAX_ROWS = 4
TRAY_W = 380
MARGIN_R, MARGIN_B = 26, 26  # odstęp od prawej i dolnej krawędzi rodzica (bez osi czasu)
ANCHOR_MARGIN = 12           # odstęp od rogu osi czasu


def clock(seconds: float) -> str:
    """Czas do końca: „0:42”, „12:05”, „1:02:30”."""
    s = max(0, int(round(seconds)))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


@dataclass
class Task:
    key: str
    title: str
    kind: str = ""                               # ikona z ``icons.py``
    stage: str = ""
    detail: str = ""
    fraction: float | None = None
    cancel: Callable[[], None] | None = None
    show_now: bool = False                       # zadanie zlecone przez użytkownika – od razu widoczne
    estimate_s: float | None = None              # szacowany czas całości (zanim postęp coś powie)
    t0: float = field(default_factory=time.monotonic)
    done: bool = False
    ok: bool = True
    cancelling: bool = False
    t_done: float = 0.0

    def seen(self, now: float) -> bool:
        return self.done or self.show_now or now - self.t0 >= SHOW_DELAY_S

    def eta(self, now: float | None = None) -> float | None:
        """Sekundy do końca: z postępu (po 2 s i 3 %), wcześniej z ``estimate_s``; None – nie wiadomo."""
        if self.done or self.cancelling:
            return None
        now = time.monotonic() if now is None else now
        el = now - self.t0
        f = self.fraction
        if f is not None and f >= 0.03 and el >= 2.0:
            return max(0.0, el * (1.0 - f) / f)
        if self.estimate_s:
            return max(0.0, self.estimate_s - el)
        return None


class TaskCenter(QObject):
    """Rejestr zadań w tle. ``changed`` – po każdej zmianie i co ``TICK_MS``, dopóki są zadania."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tasks: dict[str, Task] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------ API źródeł
    def start(self, key: str, title: str, kind: str = "", stage: str = "", fraction: float | None = None,
              cancel: Callable[[], None] | None = None, show_now: bool = False,
              estimate_s: float | None = None) -> Task:
        """Nowe zadanie (to samo ``key`` – od nowa)."""
        t = Task(key, title, kind, stage, "", fraction, cancel, show_now, estimate_s)
        self.tasks.pop(key, None)
        self.tasks[key] = t
        self._changed()
        return t

    def update(self, key: str, **kw) -> Task | None:
        """Zmienia pola trwającego zadania (``stage``, ``detail``, ``fraction``, ``title``, ``estimate_s``,
        ``cancel``). Zakończone i nieznane – bez zmian."""
        t = self.tasks.get(key)
        if t is None or t.done:
            return None
        for k, v in kw.items():
            if k == "fraction" and v is not None:
                v = max(0.0, min(1.0, float(v)))
            setattr(t, k, v)
        self._changed()
        return t

    def finish(self, key: str, message: str = "", ok: bool = True, override: bool = True) -> None:
        """Koniec zadania: ``message`` zastępuje etap. Zadanie, które nie zdążyło się pokazać, znika od razu.
        ``override=False`` nie zmienia komunikatu zadania już zakończonego (źródło ogólne po szczegółowym)."""
        t = self.tasks.get(key)
        if t is None:
            return
        now = time.monotonic()
        if t.done and not override:
            return
        if not t.done and not t.seen(now):
            del self.tasks[key]
            self._changed()
            return
        t.done, t.ok, t.t_done = True, ok, now
        t.cancel, t.cancelling = None, False
        t.stage = message or (tr("Gotowe") if ok else tr("Nie udało się"))
        if ok:
            t.fraction, t.detail = 1.0, ""
        self._changed()

    def remove(self, key: str) -> None:
        if self.tasks.pop(key, None) is not None:
            self._changed()

    def cancel(self, key: str) -> None:
        """Przycisk ✕: woła anulowanie źródła (koniec zgłosi samo źródło)."""
        t = self.tasks.get(key)
        if t is None or t.done or t.cancel is None:
            return
        t.cancelling = True
        t.stage = tr("Anulowanie…")
        fn = t.cancel
        self._changed()
        fn()

    def get(self, key: str) -> Task | None:
        return self.tasks.get(key)

    def visible(self, now: float | None = None) -> list[Task]:
        now = time.monotonic() if now is None else now
        return [t for t in self.tasks.values() if t.seen(now)]

    def running(self) -> list[Task]:
        return [t for t in self.tasks.values() if not t.done]

    def prune(self, now: float | None = None) -> bool:
        """Usuwa zakończone zadania po czasie pokazywania. Zwraca True, gdy coś zniknęło."""
        now = time.monotonic() if now is None else now
        old = [k for k, t in self.tasks.items()
               if t.done and now - t.t_done >= (KEEP_DONE_S if t.ok else KEEP_ERROR_S)]
        for k in old:
            del self.tasks[k]
        return bool(old)

    def clear(self) -> None:
        self.tasks.clear()
        self._changed()

    # ------------------------------------------------------------ wewnętrzne
    def _changed(self) -> None:
        if self.tasks and not self._timer.isActive():
            self._timer.start()
        self.changed.emit()

    def _tick(self) -> None:
        self.prune()
        if not self.tasks:
            self._timer.stop()
        self.changed.emit()


# ---------------------------------------------------------------- widżet

class _Elided(QLabel):
    """Etykieta w jednej linii – za długi tekst kończy się „…” (pełny w podpowiedzi)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def set_full(self, text: str) -> None:
        if text != self._full:
            self._full = text
            self._elide()

    def full(self) -> str:
        return self._full

    def resizeEvent(self, e) -> None:  # noqa: N802 – Qt
        super().resizeEvent(e)
        self._elide()

    def _elide(self) -> None:
        w = self.width() if self.width() > 20 else TRAY_W - 70
        txt = QFontMetrics(self.font()).elidedText(self._full, Qt.TextElideMode.ElideRight, w)
        self.setText(txt)
        self.setToolTip(self._full if txt != self._full else "")


class TaskRow(QWidget):
    """Jedno zadanie: ikona, tytuł, ✕; etap; szczegół; pasek z procentem i czasem do końca."""

    def __init__(self, center: TaskCenter, key: str, parent=None):
        super().__init__(parent)
        self.center, self.key = center, key
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(2)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        self.ico = QLabel()
        self.ico.setFixedSize(16, 16)
        top.addWidget(self.ico)
        self.title = _Elided()
        self.title.setObjectName("TaskTitle")
        top.addWidget(self.title, 1)
        self.cancel_btn = QToolButton()
        self.cancel_btn.setIcon(icon("close"))
        self.cancel_btn.setAutoRaise(True)
        self.cancel_btn.setFixedSize(20, 20)
        set_tip(self.cancel_btn, "Anuluj zadanie")
        self.cancel_btn.clicked.connect(lambda: self.center.cancel(self.key))
        top.addWidget(self.cancel_btn)
        lay.addLayout(top)
        self.stage = _Elided()
        lay.addWidget(self.stage)
        self.detail = _Elided()
        self.detail.setObjectName("Hint")
        lay.addWidget(self.detail)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 2, 0, 0)
        bottom.setSpacing(8)
        self.bar = QProgressBar()
        self.bar.setObjectName("TaskBar")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        bottom.addWidget(self.bar, 1)
        self.pct = QLabel()
        self.pct.setObjectName("Dim")
        bottom.addWidget(self.pct)
        lay.addLayout(bottom)
        self._kind = None

    def retheme(self) -> None:
        """Ikona z bieżącego motywu (pixmapa nie zmienia koloru sama)."""
        self._kind = None

    def set_task(self, t: Task, now: float) -> None:
        if t.kind != self._kind:
            self._kind = t.kind
            self.ico.setPixmap(icon(t.kind or "refresh").pixmap(16, 16))
        self.title.set_full(t.title)
        self.stage.set_full(t.stage)
        set_role(self.stage, "Warn" if t.done and not t.ok else "")
        self.detail.set_full(t.detail)
        self.detail.setVisible(bool(t.detail))
        if t.done:
            self.bar.setRange(0, 1000)
            self.bar.setValue(1000 if t.ok else int(1000 * (t.fraction or 0)))
        elif t.fraction is None:
            self.bar.setRange(0, 0)                  # nieokreślony – „pływający” pasek
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(1000 * t.fraction))
        parts = []
        if not t.done and t.fraction is not None:
            parts.append(f"{int(100 * t.fraction)} %")
        eta = t.eta(now)
        if eta is not None and (t.fraction is None or t.fraction < 0.995):
            parts.append(tr("zostało ok. {t}").format(t=clock(eta)))
        self.pct.setText("  ·  ".join(parts))
        self.pct.setVisible(bool(parts))
        self.cancel_btn.setVisible(t.cancel is not None and not t.done)
        self.cancel_btn.setEnabled(not t.cancelling)


class TaskTray(QFrame):
    """Karta „Zadania w tle” w prawym dolnym rogu rodzica (nakładka – nie zmienia układu okna)."""

    def __init__(self, center: TaskCenter, parent: QWidget, settings=None, anchor: QWidget | None = None):
        super().__init__(parent)
        self.center = center
        self.settings = settings
        self.anchor_widget = anchor          # róg tego widżetu (oś czasu – nad jej paskiem przewijania)
        self.setObjectName("TaskTray")
        self.setFixedWidth(TRAY_W)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 3)
        shadow.setColor(QColor(0, 0, 0, 110))
        self.setGraphicsEffect(shadow)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 10)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self.head_label = QLabel(tr("Zadania w tle"))
        self.head_label.setObjectName("TaskTrayTitle")
        head.addWidget(self.head_label)
        self.summary = QLabel()
        self.summary.setObjectName("Dim")
        head.addWidget(self.summary, 1)
        self.toggle_btn = QToolButton()
        self.toggle_btn.setAutoRaise(True)
        self.toggle_btn.setFixedSize(22, 22)
        set_tip(self.toggle_btn, "Zwiń / rozwiń zadania w tle")
        self.toggle_btn.clicked.connect(lambda: self.set_collapsed(not self.collapsed))
        head.addWidget(self.toggle_btn)
        lay.addLayout(head)
        self.mini = QProgressBar()                   # zwinięta karta: postęp wszystkich zadań
        self.mini.setObjectName("TaskBar")
        self.mini.setTextVisible(False)
        self.mini.setFixedHeight(4)
        lay.addWidget(self.mini)
        self.body = QWidget()
        self.rows_lay = QVBoxLayout(self.body)
        self.rows_lay.setContentsMargins(0, 2, 0, 0)
        self.rows_lay.setSpacing(4)
        lay.addWidget(self.body)
        self.more = QLabel()
        self.more.setObjectName("Hint")
        self.rows_lay.addWidget(self.more)
        self.rows: dict[str, TaskRow] = {}
        self.collapsed = False
        if settings is not None:
            self.collapsed = settings.value("video/tasks_collapsed", False) in (True, "true", "1", 1)
        self._pending = False
        self.center.changed.connect(self._schedule)
        parent.installEventFilter(self)
        if anchor is not None:
            anchor.installEventFilter(self)
        from studio_hd.ui import theme
        theme.notifier.changed.connect(self._theme_changed)
        self.hide()
        self._apply_collapsed()

    def _theme_changed(self) -> None:
        for row in self.rows.values():
            row.retheme()
        self.refresh()

    # ------------------------------------------------------------ zwijanie
    def set_collapsed(self, on: bool) -> None:
        self.collapsed = bool(on)
        if self.settings is not None:
            self.settings.setValue("video/tasks_collapsed", self.collapsed)
        self._apply_collapsed()
        self.refresh()

    def _apply_collapsed(self) -> None:
        self.toggle_btn.setIcon(icon("chevron_up" if self.collapsed else "chevron_down"))
        self.body.setVisible(not self.collapsed)
        self.mini.setVisible(self.collapsed)

    # ------------------------------------------------------------ odświeżanie
    def _schedule(self) -> None:
        if not self._pending:
            self._pending = True
            QTimer.singleShot(60, self.refresh)

    def refresh(self) -> None:
        self._pending = False
        now = time.monotonic()
        tasks = self.center.visible(now)
        if not tasks:
            if not self.isHidden():
                self.hide()
            return
        shown = tasks[:MAX_ROWS]
        keys = {t.key for t in shown}
        for k in [k for k in self.rows if k not in keys]:
            row = self.rows.pop(k)
            self.rows_lay.removeWidget(row)
            row.deleteLater()
        for i, t in enumerate(shown):
            row = self.rows.get(t.key)
            if row is None:
                row = TaskRow(self.center, t.key, self.body)
                self.rows[t.key] = row
            if self.rows_lay.indexOf(row) != i:
                self.rows_lay.removeWidget(row)
                self.rows_lay.insertWidget(i, row)
            row.set_task(t, now)
        extra = len(tasks) - len(shown)
        self.more.setText(tr("I jeszcze: {n}").format(n=extra) if extra > 0 else "")
        self.more.setVisible(extra > 0)
        running = [t for t in tasks if not t.done]
        fr = [t.fraction for t in running if t.fraction is not None]
        if running:
            text = tr("aktywne: {n}").format(n=len(running))
            if fr:
                text += f"  ·  {int(100 * sum(fr) / len(fr))} %"
        else:
            text = tr("Gotowe")
        self.summary.setText(text)
        if fr or not running:
            self.mini.setRange(0, 1000)
            self.mini.setValue(int(1000 * (sum(fr) / len(fr))) if fr else 1000)
        else:
            self.mini.setRange(0, 0)
        self.anchor()
        if self.isHidden():
            self.show()
        self.raise_()

    def anchor(self) -> None:
        """Prawy dolny róg osi czasu (nad jej paskiem przewijania, obok pionowego), bez osi – róg rodzica."""
        p = self.parentWidget()
        if p is None:
            return
        h = self.sizeHint().height()
        self.resize(TRAY_W, h)
        a = self.anchor_widget
        top = 0
        if a is not None and a.isVisibleTo(p) and a.width() > TRAY_W // 2:
            tl = a.mapTo(p, QPoint(0, 0))
            right, bottom, mr, mb = tl.x() + a.width(), tl.y() + a.height(), ANCHOR_MARGIN, ANCHOR_MARGIN
            top = tl.y()                     # niska oś: karta nie zasłania paska narzędzi nad osią
        else:
            right, bottom, mr, mb = p.width(), p.height(), MARGIN_R, MARGIN_B
        self.move(max(0, right - TRAY_W - mr), max(top, bottom - h - mb))

    def eventFilter(self, obj, e) -> bool:  # noqa: N802 – Qt
        if (obj is self.parentWidget() or obj is self.anchor_widget) and not self.isHidden() and e.type() in (
                QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Move):
            self.anchor()
        return False

    # ------------------------------------------------------------ do testów
    def texts(self) -> list[tuple[str, str, str]]:
        """(tytuł, etap, szczegół) widocznych wierszy – w kolejności."""
        out = []
        for i in range(self.rows_lay.count()):
            w = self.rows_lay.itemAt(i).widget()
            if isinstance(w, TaskRow):
                out.append((w.title.full(), w.stage.full(), w.detail.full()))
        return out


# ---------------------------------------------------------------- źródła zadań

def _media_name(pool, signature: str) -> str:
    for r in pool or []:
        if r.signature == signature:
            return r.display_name
    return ""


class _Sources(QObject):
    """Tłumaczy sygnały zadań w tle Trybu Wideo na wiersze bloczka."""

    def __init__(self, ws):
        super().__init__(ws)
        self.ws = ws
        self.center: TaskCenter = ws.tasks
        self._stt: dict[str, dict] = {}
        self._media: dict[str, float] = {}
        self._media_labels: dict[str, str] = {}
        self._media_done = 0
        self._media_last = ""
        jobs = ws.stt
        jobs.queued.connect(self._stt_queued)
        jobs.started.connect(self._stt_started)
        jobs.progress.connect(self._stt_progress)
        jobs.info.connect(self._stt_info)
        jobs.finished.connect(self._stt_finished)
        v = ws.visuals
        v.job_added.connect(self._media_added)
        v.job_progress.connect(self._media_progress)
        v.job_done.connect(self._media_finished)
        ws.proxies.progress.connect(self._proxy_progress)
        ws.proxies.finished.connect(self._proxy_finished)
        ws.denoise.progress.connect(self._denoise_progress)
        ws.denoise.finished.connect(self._denoise_finished)
        ws.hwjob.stage.connect(self._hw_stage)
        ws.hwjob.finished.connect(self._hw_finished)
        from studio_hd.ui.video.stt_jobs import downloads
        dl = downloads()
        dl.progress.connect(self._dl_progress)
        dl.finished.connect(self._dl_finished)

    # ------------------------------------------------------------ napisy z głosu
    @staticmethod
    def _key(key: str) -> str:
        return "stt:" + key

    def _stt_queued(self, key: str) -> None:
        jobs = self.ws.stt
        job = next((j for k, j in jobs.queue if k == key), None) or {}
        items = job.get("items") or []
        passes = job.get("passes") or [{"task": job.get("task", "transcribe")}]
        audio_s = sum(max(0.0, float(it.get("end_s", 0)) - float(it.get("start_s", 0))) for it in items)
        self._stt[key] = {"clips": len(items), "passes": len(passes), "audio_s": audio_s,
                          "model": job.get("model", ""), "clip": 0, "pass": 1, "task": passes[0].get("task", ""),
                          "block": 0, "blocks": 0, "sentences": 0}
        label = jobs.labels.get(key, "")
        title = tr("Napisy z głosu") + (f" – {label}" if label else "")
        self.center.start(self._key(key), title, "text", tr("W kolejce"), cancel=lambda k=key: jobs.cancel(k),
                          show_now=True)

    def _stt_started(self, key: str) -> None:
        self.center.update(self._key(key), stage=tr("Uruchamianie rozpoznawania…"), fraction=0.0)

    def _stt_progress(self, key: str, frac: float) -> None:
        self.center.update(self._key(key), fraction=frac)

    def _stt_where(self, st: dict) -> str:
        """„klip 2 z 5 · fragment 14 z 37” (bez części, których nie ma)."""
        parts = []
        if st["clips"] > 1 and st["clip"]:
            parts.append(tr("klip {i} z {n}").format(i=st["clip"], n=st["clips"]))
        if st["blocks"] > 1:                         # jeden fragment (mowa bez przerw) – bez „fragment 1 z 1”
            parts.append(tr("fragment {i} z {n}").format(i=max(1, st["block"]), n=st["blocks"]))
        return "  ·  ".join(parts)

    def _stt_verb(self, st: dict) -> str:
        verb = tr("Tłumaczenie na angielski") if st["task"] == "translate" else tr("Rozpoznawanie mowy")
        if st["passes"] > 1:
            verb += f" ({st['pass']}/{st['passes']})"
        return verb

    def _stt_info(self, key: str, d: dict) -> None:
        st = self._stt.get(key)
        tk = self._key(key)
        if st is None:
            return
        if "stage" in d:
            st["clip"] = int(d.get("clip", 0) or 0)
            if int(d.get("pass", 1) or 1) != st["pass"]:
                st["sentences"] = 0                     # tłumaczenie liczy zdania od nowa
            st["pass"] = int(d.get("pass", 1) or 1)
            st["task"] = d.get("task", st["task"])
            st["block"] = st["blocks"] = 0
            if d["stage"] == "audio":
                where = self._stt_where(st)
                self.center.update(tk, stage=tr("Wczytywanie dźwięku") + (f"  ·  {where}" if where else ""))
            else:
                self._stt_show(tk, st)
        elif d.get("status") == "loading":
            where = tr("karta NVIDIA") if d.get("device") == "cuda" else tr("procesor")
            self.center.update(tk, stage=tr("Wczytywanie modelu {model} ({where})…").format(
                model=d.get("model") or st["model"] or "Whisper", where=where))
            if not self.center.get(tk) or self.center.get(tk).estimate_s is None:
                from studio_hd.ui.video import stt_jobs as STJ
                dev = "cuda" if d.get("device") == "cuda" else "cpu"
                secs, _m = STJ.estimate(self.ws.settings, d.get("model") or st["model"], dev,
                                        st["audio_s"] * st["passes"])
                t = self.center.get(tk)
                if t is not None:
                    self.center.update(tk, estimate_s=(time.monotonic() - t.t0) + secs)
        elif d.get("status") == "running":
            self._stt_show(tk, st)
        elif "blocks" in d:
            st["blocks"] = int(d.get("blocks") or 0)
            st["block"] = int(d.get("block") or 0)
            text = str(d.get("text") or "").strip()
            if text:
                st["sentences"] += 1
            self._stt_show(tk, st, tr("Zdanie {n}: „{text}”").format(n=st["sentences"], text=text) if text else None)
        elif "warning" in d:
            self.center.update(tk, detail=str(d["warning"]))

    def _stt_show(self, tk: str, st: dict, detail: str | None = None) -> None:
        where = self._stt_where(st)
        kw = {"stage": self._stt_verb(st) + (f"  ·  {where}" if where else "")}
        if detail is not None:
            kw["detail"] = detail
        self.center.update(tk, **kw)

    def _stt_finished(self, key: str, res: dict) -> None:
        self._stt.pop(key, None)
        tk = self._key(key)
        if res.get("cancelled"):
            self.center.finish(tk, tr("Anulowano"))
        elif res.get("error"):
            self.center.finish(tk, tr("Błąd") + ": " + str(res["error"]), ok=False)
        else:
            self.center.finish(tk, tr("Gotowe"), override=False)    # liczbę napisów podaje ``ws._stt_done``

    # ------------------------------------------------------------ miniatury i fale (wczytywanie mediów)
    def _media_added(self, key: str, label: str) -> None:
        self._media[key] = 0.0
        self._media_labels[key] = label
        if self.center.get("media") is None or self.center.get("media").done:
            self._media_done = 0
            self.center.start("media", tr("Wczytywanie mediów"), "film", label, fraction=0.0)
        self._media_last = key
        self._media_update()

    def _media_progress(self, key: str, frac: float) -> None:
        if key in self._media:
            self._media[key] = float(frac)
            self._media_last = key
            self._media_update()

    def _media_finished(self, key: str) -> None:
        if self._media.pop(key, None) is None:
            return
        self._media_labels.pop(key, None)
        self._media_done += 1
        if not self._media:
            self.center.finish("media", tr("Wczytano"))
            self._media_done = 0
            return
        if self._media_last == key:
            self._media_last = next(iter(self._media))
        self._media_update()

    def _media_update(self) -> None:
        total = self._media_done + len(self._media)
        frac = (self._media_done + sum(self._media.values())) / max(1, total)
        label = self._media_labels.get(self._media_last, "")
        self.center.update("media", stage=label, fraction=frac,
                           detail=tr("Ukończono {i} z {n}").format(i=self._media_done, n=total))

    # ------------------------------------------------------------ pliki podglądowe
    def _proxy_progress(self, sig: str, frac: float) -> None:
        pool = self.ws.project.media if self.ws.project is not None else None
        name = _media_name(pool, sig)
        t = self.center.get("proxy")
        if t is None or t.done:
            self.center.start("proxy", tr("Pliki podglądowe (proxy)"), "monitor", fraction=frac)
        n = len(self.ws.proxies.queue)
        self.center.update("proxy", stage=tr("Tworzenie") + (f": {name}" if name else ""), fraction=frac,
                           detail=tr("W kolejce: {n}").format(n=n) if n else "")

    def _proxy_finished(self, _sig: str, ok: bool, msg: str) -> None:
        t = self.center.get("proxy")
        if t is None or t.done:
            return
        if self.ws.proxies.running is None and not self.ws.proxies.queue:
            if msg == "cancelled":
                self.center.finish("proxy", tr("Anulowano"))
            else:
                self.center.finish("proxy", tr("Gotowe") if ok else tr("Nie udało się"), ok=ok)

    # ------------------------------------------------------------ odszumianie
    def _denoise_progress(self, k: str, frac: float) -> None:
        sig, _s, track = k.rpartition(":")
        pool = self.ws.project.media if self.ws.project is not None else None
        name = _media_name(pool, sig)
        t = self.center.get("denoise")
        if t is None or t.done:
            self.center.start("denoise", tr("Odszumianie dźwięku"), "waves", fraction=frac)
        if track.isdigit() and int(track) > 0:
            name += "  ·  " + tr("ścieżka {n}").format(n=int(track) + 1)
        n = len(self.ws.denoise.queue)
        self.center.update("denoise", stage=name, fraction=frac, detail=tr("W kolejce: {n}").format(n=n) if n else "")

    def _denoise_finished(self, _k: str, ok: bool) -> None:
        t = self.center.get("denoise")
        if t is None or t.done:
            return
        if self.ws.denoise.running is None and not self.ws.denoise.queue:
            self.center.finish("denoise", tr("Gotowe") if ok else tr("Nie udało się"), ok=ok)

    # ------------------------------------------------------------ ocena sprzętu
    def _hw_stage(self, text: str, frac: float) -> None:
        t = self.center.get("hw")
        if t is None or t.done:
            self.center.start("hw", tr("Ocena sprzętu"), "monitor", fraction=frac)
        self.center.update("hw", stage=tr(text), fraction=frac)

    def _hw_finished(self, res) -> None:
        self.center.finish("hw", tr("Gotowe") if res else tr("Nie udało się"), ok=bool(res))

    # ------------------------------------------------------------ pobieranie modeli mowy
    def _dl_progress(self, iid: str, d: int, n: int) -> None:
        key = "dl:" + iid
        t = self.center.get(key)
        if t is None or t.done:
            from studio_hd.ui.video.stt_jobs import downloads
            from studio_hd.video import stt_models as SM
            try:
                name = SM.text(SM.item(iid)["name"], language())
            except (KeyError, TypeError):
                name = iid
            self.center.start(key, tr("Pobieranie: {name}").format(name=name), "export",
                              cancel=lambda i=iid: downloads().cancel(i), show_now=True)
        mb = 2 ** 20
        self.center.update(key, stage=f"{d / mb:,.0f} / {n / mb:,.0f} MB".replace(",", " "),
                           fraction=d / n if n else None)

    def _dl_finished(self, iid: str, err: str) -> None:
        key = "dl:" + iid
        if err == "cancelled":
            self.center.finish(key, tr("Anulowano"))
        elif err:
            self.center.finish(key, tr("Błąd") + ": " + err, ok=False)
        else:
            self.center.finish(key, tr("Pobrano"))


def wire(ws) -> TaskTray:
    """Karta zadań w Trybie Wideo + podłączenie źródeł (``ws.tasks`` musi już istnieć)."""
    tray = TaskTray(ws.tasks, ws, ws.settings, anchor=getattr(ws, "timeline", None))
    ws._task_sources = _Sources(ws)
    return tray


def media_label(kind: str, name: str, track: int = 0) -> str:
    """Opis zadania wczytywania: „Miniatury – nagranie.mp4”, „Fala dźwięku – nagranie.mp4 · ścieżka 2”."""
    head = tr("Miniatury") if kind == "thumbs" else tr("Fala dźwięku")
    out = f"{head} – {Path(name).name if name else ''}".rstrip(" –")
    if kind == "wave" and track > 0:
        out += "  ·  " + tr("ścieżka {n}").format(n=track + 1)
    return out
