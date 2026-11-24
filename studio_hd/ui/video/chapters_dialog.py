"""Okno „Rozdziały YouTube”: lista znaczników jako tekst do opisu filmu (0:00 Intro …) i ostrzeżenia."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QVBoxLayout)

from studio_hd.i18n import tr
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.video import chapters as CH
from studio_hd.video.timeline import Sequence, ticks_to_s


def problem_text(p: CH.Problem) -> str:
    return tr(p.text).format(**p.params)


def chapters_for(seq: Sequence, start: int = 0, end: int | None = None) -> list[CH.Chapter]:
    """Rozdziały z przetłumaczonymi nazwami domyślnymi (Intro, Rozdział N)."""
    return CH.build(seq, start, end, intro=tr("Intro"), unnamed=tr("Rozdział {n}"))


class ChaptersDialog(QDialog):
    def __init__(self, seq: Sequence, parent=None, default_dir: str = ""):
        super().__init__(parent)
        self.seq = seq
        self.default_dir = default_dir
        self.setWindowTitle(tr("Rozdziały YouTube"))
        self.resize(520, 480)
        lay = QVBoxLayout(self)
        self.source = QLabel()
        self.source.setWordWrap(True)
        lay.addWidget(self.source)
        self.io = QCheckBox(tr("Tylko zakres I/O (czasy od początku zakresu)"))
        set_tip(self.io, "Rozdziały z zakresu I/O")
        has_io = seq.in_point is not None and seq.out_point is not None and seq.out_point > seq.in_point
        self.io.setVisible(has_io)
        self.io.toggled.connect(self.rebuild)
        lay.addWidget(self.io)
        self.text = QPlainTextEdit()
        f = QFont("Consolas")
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.text.setFont(f)
        lay.addWidget(self.text, 1)
        self.problems = QLabel()
        self.problems.setWordWrap(True)
        self.problems.setStyleSheet("color: #ffb347;")
        lay.addWidget(self.problems)
        row = QHBoxLayout()
        self.copy_btn = QPushButton(icon("duplicate"), tr("Kopiuj"))
        set_tip(self.copy_btn, "Kopiuj rozdziały")
        self.copy_btn.clicked.connect(self.copy)
        self.save_btn = QPushButton(icon("save"), tr("Zapisz .txt…"))
        set_tip(self.save_btn, "Zapisz rozdziały do pliku")
        self.save_btn.clicked.connect(self.save)
        close = QPushButton(tr("Zamknij"))
        set_tip(close, "Zamknij okno")
        close.clicked.connect(self.accept)
        row.addWidget(self.copy_btn)
        row.addWidget(self.save_btn)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.rebuild()

    def span(self) -> tuple[int, int]:
        s = self.seq
        if self.io.isChecked() and s.in_point is not None and s.out_point is not None:
            return int(s.in_point), int(s.out_point)
        return 0, s.duration

    def rebuild(self) -> None:
        start, end = self.span()
        chs = chapters_for(self.seq, start, end)
        _m, marked = CH.source_markers(self.seq)
        if not self.seq.markers:
            src = tr("Brak znaczników – dodaj rozdziały (Ctrl+M) albo znaczniki (M) na osi czasu.")
        elif marked:
            src = tr("Rozdziały z oznaczonych znaczników ({n}).").format(n=sum(1 for m in self.seq.markers
                                                                               if CH.is_chapter(m)))
        else:
            src = tr("Brak oznaczonych rozdziałów – użyto wszystkich znaczników ({n}).").format(n=len(self.seq.markers))
        self.source.setText(src)
        self.text.setPlainText(CH.text(chs))
        probs = CH.validate(chs, ticks_to_s(end - start)) if chs else []
        self.problems.setText("\n".join("⚠ " + problem_text(p) for p in probs))
        self.problems.setVisible(bool(probs))
        self.copy_btn.setEnabled(bool(chs))
        self.save_btn.setEnabled(bool(chs))

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.copy_btn.setText(tr("Skopiowano"))

    def save(self) -> None:
        d = Path(self.default_dir) if self.default_dir else Path.home()
        path, _ = QFileDialog.getSaveFileName(self, tr("Zapisz rozdziały"), str(d / f"{self.seq.name} – rozdziały.txt"),
                                              tr("Tekst (*.txt)"))
        if path:
            Path(path).write_text(self.text.toPlainText(), encoding="utf-8")
