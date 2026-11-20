"""Sekcje – oznaczone obszary z rolą (dla auto-formatów) oraz placeholdery layoutów."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from studio_hd.canvas.items.base import ROLES, BaseItem
from studio_hd.i18n import tr


class SectionItem(BaseItem):
    TYPE = "section"
    LABEL = "Sekcja"
    DEFAULTS = {"role": "subject", "placeholder": True, "label": "", "content_uid": ""}

    def display_name(self) -> str:
        if self.props.get("name"):
            return self.props["name"]
        return f"{tr('Sekcja')}: {tr(ROLES.get(self.props['role'], ROLES[''])[0])}"

    def role_color(self) -> QColor:
        return QColor(ROLES.get(self.props["role"], ROLES[""])[1])

    def is_empty_placeholder(self) -> bool:
        if not self.props["placeholder"]:
            return False
        sc = self.scene()
        uid = self.props.get("content_uid")
        if not uid or sc is None:
            return True
        return getattr(sc, "item_by_uid", lambda _u: None)(uid) is None

    def paint(self, painter: QPainter, option, widget=None) -> None:
        sc = self.scene()
        if sc is not None and getattr(sc, "exporting", False):
            return
        show = sc is None or getattr(sc, "show_sections", True)
        empty = self.is_empty_placeholder()
        if not show and not empty:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        col = self.role_color()
        r = self.local_rect()
        lod = option.levelOfDetailFromTransform(painter.worldTransform()) if option else 1.0
        lod = max(lod, 0.01)
        if empty:
            fill = QColor(col)
            fill.setAlpha(45)
            painter.fillRect(r, fill)
        pen = QPen(col, 2.0 / lod, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(r)
        # etykieta
        f = QFont("Segoe UI")
        f.setPixelSize(max(1, int(13 / lod)))
        f.setBold(True)
        painter.setFont(f)
        label = self.props.get("label") or tr(ROLES.get(self.props["role"], ROLES[""])[0])
        tag = QRectF(r.x(), r.y(), min(r.width(), (len(label) * 8 + 16) / lod), 20 / lod)
        painter.fillRect(tag, col)
        painter.setPen(QColor("#111111"))
        painter.drawText(tag.adjusted(6 / lod, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
        if empty:
            f2 = QFont("Segoe UI")
            f2.setPixelSize(max(1, int(min(r.width() / 14, r.height() / 8, 13 / lod))))
            painter.setFont(f2)
            c2 = QColor(col).lighter(130)
            painter.setPen(c2)
            text = "＋  " + tr("Przeciągnij tu obraz z biblioteki")
            if self.props["role"] == "background":
                # tło jest pod innymi sekcjami – podpowiedź na dole, żeby nie nachodziła
                box = r.adjusted(10 / lod, 0, -10 / lod, -10 / lod)
                painter.drawText(box, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight, text)
            else:
                painter.drawText(r.adjusted(8 / lod, 24 / lod, -8 / lod, -8 / lod),
                                 Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)
