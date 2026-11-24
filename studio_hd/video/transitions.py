"""Przejścia między klipami (etap 7): przenikanie, przez czerń / biel, przesunięcie, wipe, zoom, rozmycie, whip.

Zapis w klipie **prawym**: ``props["trans_in"] = {"kind", "dur", "dir"}`` (``dur`` w tickach osi). Przejście
istnieje tylko wtedy, gdy lewy klip na tej samej ścieżce kończy się dokładnie na początku prawego – operacje
w ``video/edit.py`` usuwają przejścia, które przestały mieć sens (``fix_transitions``).

Okno przejścia jest wyśrodkowane na cięciu: ``[cięcie − d/2, cięcie + d/2)``. W oknie lewy klip pokazuje materiał
**za** swoim końcem, a prawy – **przed** początkiem (``timemap.src_time(..., extend=True)``); gdy pliku brakuje,
zostaje skrajna klatka (stopklatka), więc długość filmu się nie zmienia. Dźwięk połączonych klipów przenika się
w tym samym oknie krzywą równej mocy (``AudioMixer``).

Część modelu (bez Qt) używają ``edit.py`` i ``transform.py``; składanie obrazów (``compose``) – kompozytor.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_KIND = "dissolve"
DEFAULT_DUR_S = 0.5
MIN_DUR_FRAMES = 2


@dataclass(frozen=True)
class TransDef:
    label: str
    dirs: bool = False              # ma kierunek (przesunięcie, wipe, whip)


KINDS: dict[str, TransDef] = {
    "dissolve": TransDef("Przenikanie"),
    "dip_black": TransDef("Przez czerń"),
    "dip_white": TransDef("Przez biel"),
    "slide": TransDef("Przesunięcie", True),
    "wipe": TransDef("Wipe", True),
    "zoom": TransDef("Zoom"),
    "blur": TransDef("Rozmycie"),
    "whip": TransDef("Whip", True),
}
DIRS = {"left": "W lewo", "right": "W prawo", "up": "W górę", "down": "W dół"}
DEFAULT_DIR = "left"
# kafelki biblioteki: (rodzaj, kierunek)
TILES: list[tuple[str, str]] = [("dissolve", ""), ("dip_black", ""), ("dip_white", ""),
                                ("slide", "left"), ("slide", "right"), ("slide", "up"), ("slide", "down"),
                                ("wipe", "left"), ("wipe", "right"), ("wipe", "up"), ("wipe", "down"),
                                ("zoom", ""), ("blur", ""), ("whip", "left"), ("whip", "right")]


def tile_label(kind: str, d: str = "") -> str:
    """Polska etykieta kafelka (bez tłumaczenia – wywołujący robi ``tr``)."""
    base = KINDS[kind].label
    arrows = {"left": "←", "right": "→", "up": "↑", "down": "↓"}
    return f"{base} {arrows[d]}" if d and KINDS[kind].dirs else base


# ---------------------------------------------------------------- model (bez Qt)

def trans_of(c) -> dict | None:
    t = c.props.get("trans_in")
    return t if isinstance(t, dict) and t.get("kind") in KINDS and int(t.get("dur") or 0) > 0 else None


def left_of(track, c):
    """Klip kończący się dokładnie na początku ``c`` (sąsiad z lewej) albo None."""
    for o in track.clips:
        if o is not c and o.end == c.start and o.start < c.start:
            return o
    return None


def right_of(track, c):
    for o in track.clips:
        if o is not c and o.start == c.end and o.end > c.end:
            return o
    return None


def max_dur(left, right) -> int:
    """Najdłuższe przejście: okno zajmuje najwyżej połowę krótszego klipu z każdej strony."""
    return max(0, min(left.duration, right.duration))


def eff_dur(left, right, tr: dict) -> int:
    return max(0, min(int(tr.get("dur") or 0), max_dur(left, right)))


def window(left, right, tr: dict) -> tuple[int, int]:
    """Okno przejścia na osi [a, b) wyśrodkowane na cięciu."""
    d = eff_dur(left, right, tr)
    a = right.start - d // 2
    return a, a + d


def pairs(track) -> list[tuple[object, object, dict]]:
    """Ważne przejścia ścieżki: (lewy, prawy, opis)."""
    out = []
    ends = {}
    for c in track.clips:
        ends.setdefault(c.end, c)
    for c in track.clips:
        tr = trans_of(c)
        if tr is None:
            continue
        lft = ends.get(c.start)
        if lft is not None and lft is not c:
            out.append((lft, c, tr))
    return out


def active_at(track, t: int, prs: list | None = None):
    """Aktywne przejście ścieżki w chwili ``t``: (lewy, prawy, opis, postęp 0–1) albo None.

    Tylko klipy włączone; gdy okna dwóch przejść nachodzą (bardzo krótki klip), wygrywa przejście, którego
    cięcie już minęło. ``prs`` – gotowe ``pairs(track)`` (kopia zamrożona liczy je raz)."""
    best = None
    for lft, rgt, tr in (pairs(track) if prs is None else prs):
        if not (lft.enabled and rgt.enabled):
            continue
        a, b = window(lft, rgt, tr)
        if b - a <= 0 or not (a <= t < b):
            continue
        cand = (lft, rgt, tr, (t - a) / (b - a))
        if best is None or (t >= rgt.start and t < best[1].start):
            best = cand
    return best


def slots(track) -> dict[str, int]:
    """Numer czytnika (0/1) dla klipów ścieżki: kolejne klipy łańcucha przejść dostają na przemian 0 i 1.

    Dwa klipy z jednego pliku w oknie przejścia muszą dekodować z dwóch czytników – inaczej czytnik skakałby
    tam i z powrotem przy każdej klatce. Klip po przejściu gra dalej z tego samego czytnika (bez seek)."""
    ends: dict[int, object] = {}
    for c in track.clips:
        ends.setdefault(c.end, c)
    out: dict[str, int] = {}
    for c in sorted(track.clips, key=lambda x: x.start):
        lft = ends.get(c.start) if trans_of(c) is not None else None
        out[c.uid] = (1 - out.get(lft.uid, 0)) if lft is not None and lft is not c else 0
    return out


def xfade_windows(seq) -> dict[str, dict]:
    """Okna przenikania dźwięku według ``link`` klipów obrazu: link → {"head": (a, b), "tail": (a, b), "slot"}.

    ``head`` – klip prawej strony (gra wcześniej, rośnie sin), ``tail`` – lewej (gra dłużej, maleje cos)."""
    out: dict[str, dict] = {}
    for track in seq.tracks_of("video") + seq.tracks_of("overlay"):
        sl = None
        for lft, rgt, tr in pairs(track):
            if not (lft.enabled and rgt.enabled):
                continue
            a, b = window(lft, rgt, tr)
            if b <= a:
                continue
            if sl is None:
                sl = slots(track)
            if rgt.link:
                out.setdefault(rgt.link, {})["head"] = (a, b)
                out[rgt.link]["slot"] = sl.get(rgt.uid, 0)
            if lft.link:
                out.setdefault(lft.link, {})["tail"] = (a, b)
                out[lft.link].setdefault("slot", sl.get(lft.uid, 0))
    return out


def ease(p: float) -> float:
    p = min(1.0, max(0.0, p))
    return 4 * p ** 3 if p < 0.5 else 1 - (-2 * p + 2) ** 3 / 2


# ---------------------------------------------------------------- składanie obrazu (Qt)

def blurred(img, radius: float, axis: str = ""):
    """Szybkie rozmycie: pomniejszenie i powiększenie z wygładzaniem (``axis`` = "x"/"y" – tylko w jednym kierunku)."""
    from PySide6.QtCore import Qt
    if radius < 1.0:
        return img
    w, h = img.width(), img.height()
    k = 1.0 / (1.0 + radius / 2.5)
    sw = max(2, int(w * k)) if axis != "y" else w
    sh = max(2, int(h * k)) if axis != "x" else h
    mode = Qt.TransformationMode.SmoothTransformation
    small = img.scaled(sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio, mode)
    return small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, mode)


def _offset(d: str, w: int, h: int, f: float) -> tuple[float, float]:
    """Przesunięcie o ułamek ``f`` kadru w stronę ``d``."""
    return {"left": (-w * f, 0.0), "right": (w * f, 0.0), "up": (0.0, -h * f), "down": (0.0, h * f)}.get(d, (-w * f, 0.0))


def compose(p, img_a, img_b, prog: float, kind: str, d: str, w: int, h: int) -> None:
    """Rysuje przejście ``img_a`` → ``img_b`` (obrazy ARGB w rozmiarze kadru) w postępie ``prog`` 0–1.

    ``p`` – malarz w pikselach urządzenia (bez skali sekwencji)."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor
    prog = min(1.0, max(0.0, float(prog)))
    d = d or DEFAULT_DIR
    full = QRectF(0, 0, w, h)
    p.save()
    try:
        if kind in ("dip_black", "dip_white"):
            col = QColor(0, 0, 0) if kind == "dip_black" else QColor(255, 255, 255)
            if prog < 0.5:
                p.drawImage(full, img_a)
                col.setAlphaF(min(1.0, prog * 2))
            else:
                p.drawImage(full, img_b)
                col.setAlphaF(min(1.0, (1 - prog) * 2))
            p.fillRect(full, col)
        elif kind == "slide":
            e = ease(prog)
            ax, ay = _offset(d, w, h, e)
            bx, by = _offset(d, w, h, e - 1)
            p.drawImage(full.translated(ax, ay), img_a)
            p.drawImage(full.translated(bx, by), img_b)
        elif kind == "whip":
            e = ease(prog)
            r = math.sin(math.pi * prog) * max(w, h) * 0.06       # rozmycie ruchu największe w połowie
            axis = "x" if d in ("left", "right") else "y"
            ax, ay = _offset(d, w, h, e)
            bx, by = _offset(d, w, h, e - 1)
            p.drawImage(full.translated(ax, ay), blurred(img_a, r, axis))
            p.drawImage(full.translated(bx, by), blurred(img_b, r, axis))
        elif kind == "wipe":
            p.drawImage(full, img_a)
            e = ease(prog)
            if d == "left":                    # krawędź jedzie w lewo: nowy obraz wchodzi z prawej
                clip = QRectF(w * (1 - e), 0, w * e, h)
            elif d == "right":
                clip = QRectF(0, 0, w * e, h)
            elif d == "up":
                clip = QRectF(0, h * (1 - e), w, h * e)
            else:
                clip = QRectF(0, 0, w, h * e)
            if clip.width() > 0 and clip.height() > 0:
                p.drawImage(clip, img_b, clip)
        elif kind == "zoom":
            e = ease(prog)
            sa, sb = 1.0 + 0.6 * e, 1.35 - 0.35 * e
            p.drawImage(_scaled_rect(full, sb), img_b)
            p.setOpacity(1.0 - e)
            p.drawImage(_scaled_rect(full, sa), img_a)
        elif kind == "blur":
            r = math.sin(math.pi * prog) * min(w, h) * 0.05
            p.drawImage(full, blurred(img_a, r))
            p.setOpacity(ease(prog))
            p.drawImage(full, blurred(img_b, r))
        else:                                  # przenikanie
            p.drawImage(full, img_a)
            p.setOpacity(prog)
            p.drawImage(full, img_b)
    finally:
        p.restore()


def _scaled_rect(r, s: float):
    from PySide6.QtCore import QRectF
    w, h = r.width() * s, r.height() * s
    return QRectF(r.center().x() - w / 2, r.center().y() - h / 2, w, h)


def thumbnail(kind: str, d: str = "", w: int = 96, h: int = 54, prog: float = 0.4):
    """Miniatura kafelka: dwa kolorowe „klipy” A → B w połowie przejścia."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter

    def side(c1: str, c2: str, letter: str) -> QImage:
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        q = QPainter(img)
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, QColor(c1))
        g.setColorAt(1, QColor(c2))
        q.fillRect(QRectF(0, 0, w, h), g)
        f = QFont()
        f.setPixelSize(int(h * 0.55))
        f.setBold(True)
        q.setFont(f)
        q.setPen(QColor(255, 255, 255, 220))
        q.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, letter)
        q.end()
        return img
    a, b = side("#3b5bdb", "#1c7ed6", "A"), side("#f76707", "#e8590c", "B")
    out = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(QColor(0, 0, 0))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    compose(p, a, b, prog, kind, d, w, h)
    p.end()
    return out
