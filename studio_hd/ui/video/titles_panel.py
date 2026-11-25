"""Zakładka „Tytuły” (jak w Filmorze): gotowe napisy z animacją – klik wstawia napis w miejscu głowicy,
przeciągnięcie na oś – w miejscu upuszczenia (``ITEM_MIME`` „title:<preset>”)."""
from __future__ import annotations

from PySide6.QtCore import Signal

from studio_hd.canvas.view import ITEM_MIME
from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.fx_browser import Tile, TilePanel, title_thumbnail
from studio_hd.video.presets import PRESETS


class TitlesPanel(TilePanel):
    preset_chosen = Signal(str)          # id presetu

    CATEGORIES = [("inout", "Wejście i wyjście"), ("loop", "W trakcie (pętla)")]

    def __init__(self, parent=None):
        super().__init__(tr("Kliknij animację, aby wstawić napis w miejscu głowicy, albo przeciągnij ją na oś czasu. "
                            "Animację każdego klipu zmienisz w panelu Właściwości (grupa „Animacja”)."), parent)
        self.buttons: dict[str, Tile] = {}
        for pid, p in PRESETS.items():
            b = Tile(title_thumbnail(pid), tr(p.label), f"title:{pid}".encode("utf-8"), mime=ITEM_MIME)
            set_tip(b, p.label)
            b.clicked.connect(lambda _c=False, pid=pid: self.preset_chosen.emit(pid))
            self.buttons[pid] = b
            self.add_tile(b, "loop" if "loop" in p.kinds else "inout", tr(p.label))
