"""Sekcja „Folder odcinka” okna startowego: szablon folderów, folder bazowy, numer i tytuł, podgląd drzewa."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QRadioButton, QSpinBox, QToolButton,
                               QVBoxLayout)

from studio_hd.core import folder_templates as F
from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import hint

KEY_TEMPLATE = "start/folder_template"
KEY_BASE = "start/episode_base"


class EpisodeBox(QFrame):
    """Wybór folderu odcinka. ``value()`` → ``{"template", "base", "nr", "title"}`` albo None („Bez folderu”)."""
    changed = Signal()

    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.settings = settings
        self._nr_auto = True                 # numer liczony sam, dopóki użytkownik go nie zmieni
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        g.addWidget(QLabel(tr("Folder odcinka")), 0, 0)
        top = QHBoxLayout()
        self.template = QComboBox()
        set_tip(self.template, "Szablon folderów odcinka")
        self.template.currentIndexChanged.connect(self._template_changed)
        top.addWidget(self.template, 1)
        self.b_edit = QToolButton()
        self.b_edit.setIcon(icon("settings"))
        self.b_edit.setText(tr("Edytuj szablony…"))
        self.b_edit.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        set_tip(self.b_edit, "Edytuj szablony folderów")
        self.b_edit.clicked.connect(self.edit_templates)
        self.b_edit.setEnabled(settings is not None)
        top.addWidget(self.b_edit)
        g.addLayout(top, 0, 1, 1, 3)

        self.lb_base = QLabel(tr("Folder bazowy"))
        g.addWidget(self.lb_base, 1, 0)
        brow = QHBoxLayout()
        self.base = QLineEdit(str(settings.value(KEY_BASE, "") or "") if settings is not None else "")
        self.base.setPlaceholderText(tr("np. D:\\YouTube\\Elden Ring"))
        set_tip(self.base, "Folder bazowy odcinków")
        self.base.textChanged.connect(self._base_changed)
        brow.addWidget(self.base, 1)
        self.b_browse = QToolButton()
        self.b_browse.setIcon(icon("folder_open"))
        set_tip(self.b_browse, "Wybierz folder bazowy")
        self.b_browse.clicked.connect(self._browse)
        brow.addWidget(self.b_browse)
        g.addLayout(brow, 1, 1, 1, 3)

        self.lb_nr = QLabel(tr("Nr"))
        g.addWidget(self.lb_nr, 2, 0)
        self.nr = QSpinBox()
        self.nr.setRange(0, 999999)
        self.nr.setValue(1)
        set_tip(self.nr, "Numer odcinka")
        self.nr.valueChanged.connect(self._nr_changed)
        g.addWidget(self.nr, 2, 1)
        self.lb_title = QLabel(tr("Tytuł"))
        g.addWidget(self.lb_title, 2, 2)
        self.title = QLineEdit()
        self.title.setPlaceholderText(tr("np. Boss fight"))
        set_tip(self.title, "Tytuł odcinka")
        self.title.textChanged.connect(self._refresh)
        g.addWidget(self.title, 2, 3)
        g.setColumnStretch(3, 1)
        lay.addLayout(g)
        self.preview = QLabel()
        self.preview.setObjectName("Hint")
        self.preview.setWordWrap(True)
        lay.addWidget(self.preview)
        self.reload_templates()

    # ------------------------------------------------------------ szablony
    def reload_templates(self, select: str | None = None) -> None:
        """Lista szablonów (po zmianach w Ustawieniach); ``select`` – uid albo zapamiętany wybór."""
        if select is None:
            select = self.template.currentData() if self.template.count() else (
                str(self.settings.value(KEY_TEMPLATE, "") or "") if self.settings is not None else "")
        self._loading = True
        self.template.clear()
        self.template.addItem(tr("Bez folderu (jak dotąd)"), "")
        for t in F.all_templates():
            self.template.addItem(icon("folder_open"), t.name, t.uid)
        i = self.template.findData(select or "")
        self.template.setCurrentIndex(max(0, i))
        self._loading = False
        self._template_changed()

    def current_template(self) -> F.FolderTemplate | None:
        return F.get(self.template.currentData() or None)

    def edit_templates(self) -> None:
        from studio_hd.ui.settings_dialog import SettingsDialog
        if self.settings is None:
            return
        dlg = SettingsDialog(self.settings, self.window())
        dlg.show_page("folders")
        dlg.exec()
        self.reload_templates()

    # ------------------------------------------------------------ pola
    def _template_changed(self, *_a) -> None:
        if self._loading:
            return
        tpl = self.current_template()
        on = tpl is not None
        for w in (self.lb_base, self.base, self.b_browse, self.lb_title, self.title, self.preview):
            w.setVisible(on)
        num = on and tpl.uses_number()
        self.lb_nr.setVisible(num)
        self.nr.setVisible(num)
        self._nr_auto = True
        self._auto_number()
        self._refresh()

    def _base_changed(self, *_a) -> None:
        self._auto_number()
        self._refresh()

    def _nr_changed(self, *_a) -> None:
        if not self._loading:
            self._nr_auto = False
        self._refresh()

    def _auto_number(self) -> None:
        tpl = self.current_template()
        if tpl is None or not self._nr_auto:
            return
        self._loading = True
        self.nr.setValue(F.next_number(self.base.text().strip(), tpl))
        self._loading = False

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Folder bazowy odcinków"), self.base.text())
        if d:
            self.base.setText(str(Path(d)))

    # ------------------------------------------------------------ wynik
    def value(self) -> dict | None:
        tpl = self.current_template()
        if tpl is None:
            return None
        return {"template": tpl.uid, "base": self.base.text().strip(),
                "nr": int(self.nr.value()) if tpl.uses_number() else None, "title": self.title.text().strip()}

    def plan(self) -> F.EpisodePlan | None:
        v = self.value()
        return episode_plan(v) if v else None

    def remember(self) -> None:
        if self.settings is None:
            return
        self.settings.setValue(KEY_TEMPLATE, self.template.currentData() or "")
        if self.base.text().strip():
            self.settings.setValue(KEY_BASE, self.base.text().strip())
        from studio_hd.core import obs_bridge as OB
        OB.refresh(OB.load_settings(self.settings))          # OBS bez własnego folderu nagrywa tam, gdzie ostatnio

    def problem(self) -> str:
        """Pusty tekst = można tworzyć; inaczej powód (folder bazowy nie istnieje…)."""
        v = self.value()
        if v is None:
            return ""
        if not v["base"]:
            return tr("Wybierz folder bazowy odcinków.")
        if not Path(v["base"]).is_dir():
            return tr("Folder bazowy nie istnieje: {path}").format(path=v["base"])
        return ""

    def _refresh(self, *_a) -> None:
        p = self.plan() if self.current_template() is not None else None
        if p is None:
            self.preview.setText("")
        else:
            bad = self.problem()
            lines = p.tree_lines()
            head = bad or (str(p.root) + ("  ·  " + tr("folder już istnieje") if p.exists else ""))
            self.preview.setText(head + "\n" + "   ".join(ln.strip() for ln in lines[1:]))
        self.changed.emit()


def episode_plan(ep: dict) -> F.EpisodePlan | None:
    """``payload["episode"]`` → plan ścieżek (None – brak szablonu)."""
    tpl = F.get(ep.get("template"))
    if tpl is None:
        return None
    return F.plan(tpl, ep.get("base") or "", F.values_for(ep.get("nr"), ep.get("title") or "", tpl))


class ImportToEpisodeDialog(QDialog):
    """„Nagrania spoza odcinka”: zostaw na miejscu / kopiuj / przenieś do folderu Nagrania odcinka."""

    def __init__(self, files: list[str], dest: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Nagrania spoza odcinka"))
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        names = ", ".join(Path(f).name for f in files[:3]) + (f" … (+{len(files) - 3})" if len(files) > 3 else "")
        size = sum(Path(f).stat().st_size for f in files if Path(f).exists()) / 2 ** 30
        head = QLabel(tr("Pliki spoza folderu odcinka ({n}, {size} GB):").format(n=len(files), size=f"{size:.1f}")
                      + "\n" + names)
        head.setWordWrap(True)
        lay.addWidget(head)
        self.group = QButtonGroup(self)
        self.options: dict[str, QRadioButton] = {}
        for mode, text, tip in (("link", tr("Zostaw na miejscu (tylko link)"), "Zostaw nagranie na miejscu"),
                                ("copy", tr("Kopiuj do {folder}").format(folder=Path(dest).name), "Kopiuj nagranie do odcinka"),
                                ("move", tr("Przenieś do {folder}").format(folder=Path(dest).name), "Przenieś nagranie do odcinka")):
            rb = QRadioButton(text)
            set_tip(rb, tip)
            self.group.addButton(rb)
            self.options[mode] = rb
            lay.addWidget(rb)
        self.options["link"].setChecked(True)
        lay.addWidget(hint(tr("Folder: {path}. Przeniesienie na tym samym dysku jest natychmiastowe; między dyskami "
                              "plik jest kopiowany. Inne projekty, które używają tego pliku, trzeba będzie wskazać "
                              "ponownie.").format(path=dest)))
        self.remember = QCheckBox(tr("Zapamiętaj wybór (zmienisz go w Ustawieniach → Szablony folderów)"))
        set_tip(self.remember, "Zapamiętaj wybór importu")
        lay.addWidget(self.remember)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Importuj"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Anuluj"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def mode(self) -> str:
        return next(m for m, rb in self.options.items() if rb.isChecked())
