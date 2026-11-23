"""Zakładka „Tytuły” (jak w Filmorze): gotowe napisy z animacją – klik wstawia napis w miejscu głowicy."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip
from studio_hd.video.presets import PRESETS


class TitlesPanel(QWidget):
    preset_chosen = Signal(str)          # id presetu

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 8, 8, 8)
        info = QLabel(tr("Kliknij animację, aby wstawić napis w miejscu głowicy. Animację każdego klipu zmienisz "
                         "w panelu Właściwości (grupa „Animacja”)."))
        info.setWordWrap(True)
        info.setStyleSheet("color:#9a9aab;")
        lay.addWidget(info)
        grid = QGridLayout()
        self.buttons: dict[str, QPushButton] = {}
        for i, (pid, p) in enumerate(PRESETS.items()):
            b = QPushButton(tr(p.label))
            b.setMinimumHeight(40)
            set_tip(b, p.label)
            b.clicked.connect(lambda _c=False, pid=pid: self.preset_chosen.emit(pid))
            grid.addWidget(b, i // 2, i % 2)
            self.buttons[pid] = b
        lay.addLayout(grid)
        lay.addStretch(1)
