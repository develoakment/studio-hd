"""Ikony animacji CTA (subskrypcja, like, komentarz…) – własne, uproszczone kształty w polu 100×100.

To nie są logotypy platform: glify (play, nuta, aparat, serce) są ogólne, a kolor platformy dodaje szablon.
Ścieżki są budowane raz i kopiowane (QPainterPath jest typem wartościowym – bezpieczne w wątkach).
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath, QPolygonF, QTransform

# ikony rysowane linią (``stroke``), pozostałe – wypełnieniem albo konturem
STROKED = ("check", "plus")


def _poly(*pts) -> QPainterPath:
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    path.closeSubpath()
    return path


def _thumb() -> QPainterPath:
    hand = QPainterPath()
    hand.moveTo(34, 46)
    hand.lineTo(47, 22)
    hand.quadTo(52, 9, 61, 12)
    hand.quadTo(70, 16, 65, 30)
    hand.lineTo(61, 42)
    hand.lineTo(83, 42)
    hand.quadTo(93, 44, 91, 55)
    hand.lineTo(85, 84)
    hand.quadTo(83, 92, 73, 92)
    hand.lineTo(34, 92)
    hand.closeSubpath()
    cuff = QPainterPath()
    cuff.addRoundedRect(QRectF(8, 44, 20, 48), 4, 4)
    return hand.united(cuff)


def _heart() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(50, 88)
    path.cubicTo(10, 62, 4, 38, 18, 22)
    path.cubicTo(30, 10, 46, 14, 50, 28)
    path.cubicTo(54, 14, 70, 10, 82, 22)
    path.cubicTo(96, 38, 90, 62, 50, 88)
    path.closeSubpath()
    return path


def _bubble() -> QPainterPath:
    box = QPainterPath()
    box.addRoundedRect(QRectF(8, 12, 84, 60), 16, 16)
    return box.united(_poly((24, 66), (20, 92), (46, 70)))


def _share() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(56, 14)
    path.lineTo(92, 46)
    path.lineTo(56, 78)
    path.lineTo(56, 59)
    path.cubicTo(34, 58, 18, 66, 8, 86)
    path.cubicTo(10, 58, 26, 36, 56, 33)
    path.closeSubpath()
    return path


def _bookmark() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(26, 8)
    path.lineTo(74, 8)
    path.quadTo(80, 8, 80, 14)
    path.lineTo(80, 92)
    path.lineTo(50, 70)
    path.lineTo(20, 92)
    path.lineTo(20, 14)
    path.quadTo(20, 8, 26, 8)
    path.closeSubpath()
    return path


def _bell() -> QPainterPath:
    dome = QPainterPath()
    dome.moveTo(50, 12)
    dome.cubicTo(30, 12, 23, 28, 23, 46)
    dome.lineTo(23, 63)
    dome.lineTo(12, 76)
    dome.lineTo(88, 76)
    dome.lineTo(77, 63)
    dome.lineTo(77, 46)
    dome.cubicTo(77, 28, 70, 12, 50, 12)
    dome.closeSubpath()
    extra = QPainterPath()
    extra.addEllipse(QRectF(40, 78, 20, 14))
    extra.addEllipse(QRectF(45, 4, 10, 10))
    return dome.united(extra)


def _cursor() -> QPainterPath:
    """Strzałka kursora – czubek w (0, 0)."""
    return _poly((0, 0), (0, 74), (18, 58), (31, 86), (43, 80), (31, 53), (55, 53))


def _check() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(20, 52)
    path.lineTo(41, 72)
    path.lineTo(80, 30)
    return path


def _plus() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(50, 20)
    path.lineTo(50, 80)
    path.moveTo(20, 50)
    path.lineTo(80, 50)
    return path


def _play() -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(QRectF(6, 6, 88, 88))
    inner = _poly((40, 30), (72, 50), (40, 70))
    return path.subtracted(inner)


def _note() -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(QRectF(16, 62, 32, 24))
    stem = QPainterPath()
    stem.addRect(QRectF(40, 12, 9, 64))
    flag = QPainterPath()
    flag.moveTo(49, 12)
    flag.cubicTo(58, 26, 80, 26, 82, 44)
    flag.cubicTo(74, 36, 62, 36, 49, 32)
    flag.closeSubpath()
    return path.united(stem).united(flag)


def _camera() -> QPainterPath:
    body = QPainterPath()
    body.addRoundedRect(QRectF(8, 30, 84, 56), 10, 10)
    top = QPainterPath()
    top.addRoundedRect(QRectF(30, 18, 28, 16), 4, 4)
    lens = QPainterPath()
    lens.addEllipse(QRectF(33, 39, 34, 34))
    dot = QPainterPath()
    dot.addEllipse(QRectF(41, 47, 18, 18))
    return body.united(top).subtracted(lens).united(dot)


_BUILD = {"thumb": _thumb, "heart": _heart, "bubble": _bubble, "share": _share, "bookmark": _bookmark,
          "bell": _bell, "cursor": _cursor, "check": _check, "plus": _plus, "play": _play, "note": _note,
          "camera": _camera}
NAMES = tuple(_BUILD)


@lru_cache(maxsize=None)
def _base(name: str) -> QPainterPath:
    return _BUILD.get(name, _heart)()


def icon_path(name: str, rect: QRectF) -> QPainterPath:
    """Ikona ``name`` wpisana w ``rect`` (pole 100×100 skalowane do prostokąta)."""
    tr = QTransform()
    tr.translate(rect.x(), rect.y())
    tr.scale(rect.width() / 100.0, rect.height() / 100.0)
    return tr.map(QPainterPath(_base(name)))
