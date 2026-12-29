"""„Opublikuj…”: otwiera Publikatora na odcinku bieżącego projektu (menu, górny pasek, okna po eksporcie)."""
from __future__ import annotations

import logging

from PySide6.QtWidgets import QMessageBox, QPushButton, QWidget

from studio_hd.core import folder_templates as FT, publikator as PB
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip

log = logging.getLogger(__name__)


def publish(project, parent: QWidget) -> bool:
    root = PB.episode_root(project)
    if root is None:
        return False
    try:
        PB.open_episode(root)
    except OSError as e:
        log.exception("Nie udało się uruchomić Publikatora")
        QMessageBox.warning(parent, tr("Opublikuj odcinek"), tr("Nie udało się uruchomić Publikatora") + f":\n{e}")
        return False
    return True


def publish_button(project, parent: QWidget) -> QPushButton:
    """Przycisk do okna eksportu – ukryty, dopóki ``sync_button`` go nie pokaże."""
    b = QPushButton(icon("upload"), tr("Opublikuj…"), parent)
    set_tip(b, "Opublikuj…")
    b.clicked.connect(lambda: publish(project, parent))
    b.setVisible(False)
    return b


def sync_button(b: QPushButton, project, paths) -> None:
    """Widoczny, gdy któryś z wyeksportowanych plików leży w folderze odcinka (tylko takie znajdzie Publikator)."""
    root = PB.episode_root(project)
    b.setVisible(root is not None and any(FT.is_inside(p, root) for p in paths) and PB.command() is not None)
