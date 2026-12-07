"""Okno „Scenariusz” (etap 24): wszystkie napisy sekwencji jako jeden tekst Markdown i okno stylów napisów.

``ScriptWindow`` – niemodalne, jedno na workspace. Tekst bez zmian odświeża się sam po każdej zmianie osi; z
niezapisanymi zmianami pokazuje pasek „Oś czasu się zmieniła”. „Zastosuj” (Ctrl+Enter) wiąże bloki z napisami po
mapie numer → uid z chwili wczytania tekstu (``video/script.py``) – jeden krok cofania.

Etap 30: filtr „Ścieżka napisów” (wszystkie / jedna ścieżka – np. jeden język; zapamiętany per sekwencja w
``project.seq_views[uid]["script_track"]``), „Zapisz .srt…” zapisuje wybraną ścieżkę (przy „wszystkie” i kilku
językach – pytanie o osobne pliki ``<nazwa>.<kod>.srt``), „Importuj .srt…” i „Tłumacz z AI…”.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QKeySequence, QShortcut, QSyntaxHighlighter,
                           QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui import theme
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.widgets import ColorButton, swatch_icon
from studio_hd.video import edit
from studio_hd.video import script as SC

_HEAD = re.compile(r"^##(?!#)\s*\d+")


def style_icon(st: dict):
    """Próbka koloru stylu (menu, akcje T / G, lista stylów)."""
    return swatch_icon(str((st.get("text") or {}).get("color", "#ffffff")))


def plain_label() -> str:
    return tr(SC.PLAIN)


def error_text(e: SC.ParseError) -> str:
    if e.kind == "dup":
        return tr("Linia {line}: numer {n} się powtarza.").format(line=e.line, n=e.n)
    return tr("Linia {line}: nagłówek bez numeru (wzór: „## 3 · Narracja”).").format(line=e.line)


class ScriptHighlighter(QSyntaxHighlighter):
    """Nagłówki bloków w kolorze stylu (zwykły napis – przygaszony), tytuł przygaszony."""

    def __init__(self, document, colors):
        super().__init__(document)
        self.colors = colors            # funkcja: nazwa stylu → kolor (QColor) albo None

    def highlightBlock(self, text: str) -> None:
        if _HEAD.match(text):
            f = QTextCharFormat()
            f.setFontWeight(QFont.Weight.Bold)
            name = re.split(r"[·|]", text)[-1].strip()
            col = self.colors(name)
            f.setForeground(col if col is not None else QColor(theme.current().text_dim))
            self.setFormat(0, len(text), f)
        elif text.startswith("# "):
            f = QTextCharFormat()
            f.setForeground(QColor(theme.current().text_dim))
            f.setFontItalic(True)
            self.setFormat(0, len(text), f)


class ScriptEdit(QPlainTextEdit):
    """Pole scenariusza. ``setPlainText`` / ``clear`` czyszczą historię cofania – okno musi to wiedzieć (mapy);
    sygnał idzie przed wyczyszczeniem, póki da się ustalić mapę bieżącego tekstu."""
    history_reset = Signal()

    def setPlainText(self, text: str) -> None:
        self.history_reset.emit()
        super().setPlainText(text)

    def clear(self) -> None:
        self.history_reset.emit()
        super().clear()


class ScriptWindow(QDialog):
    def __init__(self, ws):
        # Bez rodzica: samodzielne okno z własnym przyciskiem na pasku zadań i miejscem w Alt+Tab (okno z rodzicem
        # Windows traktuje jak „posiadane” – bez Alt+Tab, zawsze nad głównym). Zamyka je ``VideoWorkspace.close``.
        super().__init__(None)
        self.ws = ws
        self.doc = None
        # Historia cofania tekstu przeżywa „Zastosuj” i odświeżenia z osi (każde to zwykły krok cofania).
        # Mapa numer → uid zależy od miejsca w tej historii: (liczba kroków cofania, od której obowiązuje, mapa).
        self._maps: list[tuple[int, list[str]]] = [(0, [])]
        self.loaded = ""
        self._last_seek: int | None = None
        self._applying = False
        self.setWindowTitle(tr("Scenariusz"))
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.setModal(False)
        self.resize(640, 720)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.plain = QCheckBox(tr("Pokaż też zwykłe napisy"))
        set_tip(self.plain, "Pokaż też zwykłe napisy")
        self.plain.toggled.connect(lambda _on: self._replain())
        self.follow = QCheckBox(tr("Śledź głowicę"))
        set_tip(self.follow, "Śledź głowicę")
        self.follow.setChecked(True)
        self.styles_btn = QPushButton(icon("palette"), tr("Style…"))
        set_tip(self.styles_btn, "Style napisów scenariusza…")
        self.styles_btn.clicked.connect(lambda: self.ws.show_script_styles())
        self.track_filter = QComboBox()
        self.track_filter.setMinimumContentsLength(14)
        set_tip(self.track_filter, "Ścieżka napisów")
        self.track_filter.currentIndexChanged.connect(lambda _i: self._filter_changed())
        top.addWidget(QLabel(tr("Ścieżka napisów")))
        top.addWidget(self.track_filter)
        top.addWidget(self.plain)
        top.addWidget(self.follow)
        top.addStretch(1)
        top.addWidget(self.styles_btn)
        lay.addLayout(top)
        self.banner = QWidget()
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(0, 0, 0, 0)
        msg = QLabel(tr("Oś czasu zmieniła się od wczytania tekstu. „Zastosuj” i tak trafi do właściwych napisów; "
                        "„Odśwież” wczyta nowy stan (twoje zmiany przepadną)."))
        msg.setWordWrap(True)
        theme.set_role(msg, "Warn")
        bl.addWidget(msg, 1)
        self.banner_btn = QPushButton(icon("refresh"), tr("Odśwież"))
        set_tip(self.banner_btn, "Odśwież z osi")
        self.banner_btn.clicked.connect(lambda: self.reload(force=True))
        bl.addWidget(self.banner_btn)
        self.banner.setVisible(False)
        lay.addWidget(self.banner)
        self.text = ScriptEdit()
        f = QFont("Consolas")
        f.setStyleHint(QFont.StyleHint.Monospace)
        f.setPointSizeF(max(10.0, f.pointSizeF()))
        self.text.setFont(f)
        self.text.setTabChangesFocus(False)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        set_tip(self.text, "Tekst scenariusza")
        self.highlighter = ScriptHighlighter(self.text.document(), self._color_of)
        self.text.textChanged.connect(self._text_changed)
        self.text.cursorPositionChanged.connect(self._cursor_moved)
        self.text.document().undoCommandAdded.connect(self._undo_added)
        self.text.history_reset.connect(lambda: self._reset_maps(self.mapping))
        lay.addWidget(self.text, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        theme.set_role(self.status, "Hint")
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.reload_btn = QPushButton(icon("refresh"), tr("Odśwież z osi"))
        set_tip(self.reload_btn, "Odśwież z osi")
        self.reload_btn.clicked.connect(lambda: self.reload(force=True, ask=True))
        self.copy_btn = QPushButton(icon("copy"), tr("Kopiuj"))
        set_tip(self.copy_btn, "Kopiuj scenariusz")
        self.copy_btn.clicked.connect(self.copy)
        self.md_btn = QPushButton(icon("save"), tr("Zapisz .md…"))
        set_tip(self.md_btn, "Zapisz scenariusz (.md)")
        self.md_btn.clicked.connect(lambda: self.save("md"))
        self.srt_btn = QPushButton(icon("save"), tr("Zapisz .srt…"))
        set_tip(self.srt_btn, "Zapisz napisy (.srt)")
        self.srt_btn.clicked.connect(lambda: self.save("srt"))
        self.import_btn = QPushButton(icon("open"), tr("Importuj .srt…"))
        set_tip(self.import_btn, "Importuj napisy .srt")
        self.import_btn.clicked.connect(self.import_srt)
        self.tr_btn = QPushButton(icon("bubble"), tr("Tłumacz z AI…"))
        set_tip(self.tr_btn, "Tłumacz z AI")
        self.tr_btn.clicked.connect(lambda: self.ws.translate_captions(self.track_uid() or None))
        self.apply_btn = QPushButton(icon("check"), tr("Zastosuj"))
        set_tip(self.apply_btn, "Zastosuj scenariusz")
        self.apply_btn.clicked.connect(lambda: self.apply())
        close = QPushButton(tr("Zamknij"))
        set_tip(close, "Zamknij okno")
        close.clicked.connect(self.close)
        for b in (self.reload_btn, self.copy_btn, self.md_btn, self.srt_btn, self.import_btn, self.tr_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.apply_btn)
        row.addWidget(close)
        lay.addLayout(row)
        for k in ("Ctrl+Return", "Ctrl+Enter", "Ctrl+S"):            # Ctrl+S w tym oknie = Zastosuj
            sc = QShortcut(QKeySequence(k), self)
            sc.activated.connect(lambda: self.apply())
        # cofanie tekstu także, gdy fokus jest poza polem (np. po kliknięciu „Zastosuj”); w polu działa samo
        for k, slot in (("Ctrl+Z", self.text.undo), ("Ctrl+Y", self.text.redo), ("Ctrl+Shift+Z", self.text.redo)):
            sc = QShortcut(QKeySequence(k), self)
            sc.activated.connect(slot)
        self.text.installEventFilter(self)          # Ctrl+Enter w polu tekstowym (pole zjada skrót okna)
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.setInterval(250)
        self._status_timer.timeout.connect(self.update_status)
        theme.notifier.changed.connect(self.highlighter.rehighlight)

    def eventFilter(self, obj, e) -> bool:
        if obj is self.text and e.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride) and                 e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and                 e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if e.type() == QEvent.Type.KeyPress:
                self.apply()
            e.accept()
            return True
        return super().eventFilter(obj, e)

    # ---------------------------------------------------------------- dokument
    @property
    def seq(self):
        return self.doc.seq if self.doc is not None else None

    def _file_base(self) -> str:
        """Nazwa plików (bez rozszerzenia) sekwencji okna – wzorzec z Ustawień → Wideo → Eksport."""
        from studio_hd.ui.video.export_dialog import file_base, name_pattern
        return file_base(self.seq, self.ws.project.name, name_pattern(self.ws.settings))

    @property
    def dirty(self) -> bool:
        return self.text.toPlainText() != self.loaded

    @property
    def mapping(self) -> list[str]:
        """Mapa numer → uid dla tekstu w polu – także po cofnięciu do stanu sprzed odświeżenia z osi."""
        u = self.text.document().availableUndoSteps()
        for pos, m in reversed(self._maps):
            if pos <= u:
                return m
        return self._maps[0][1]

    def _undo_added(self) -> None:
        """Nowy krok cofania ucina gałąź ponowień – ich mapy przepadają."""
        u = self.text.document().availableUndoSteps()
        self._maps = [x for x in self._maps if x[0] < u] or self._maps[:1]

    def _reset_maps(self, m: list[str]) -> None:
        self._maps = [(0, list(m))]

    def _set_mapping(self, m: list[str]) -> None:
        u = self.text.document().availableUndoSteps()
        self._maps = [x for x in self._maps if x[0] < u] + [(u, list(m))]

    def set_document(self, doc) -> None:
        if doc is self.doc:
            return
        if self.doc is not None:
            try:
                self.doc.changed.disconnect(self._doc_changed)
            except (RuntimeError, TypeError):
                pass
            if self.dirty and self.isVisible() and self.ask(tr("Scenariusz"), tr(
                    "Zastosować zmiany w scenariuszu sekwencji „{name}” przed przełączeniem?").format(
                    name=self.doc.seq.name)):
                self.apply()
        self.doc = doc
        if doc is not None:
            doc.changed.connect(self._doc_changed)
            self.setWindowTitle(tr("Scenariusz – {name}").format(name=doc.seq.name))
        self._fill_filter(from_view=True)
        self.reload(force=True, fresh=True)          # inna sekwencja – historia tekstu od nowa

    def ask(self, title: str, text: str) -> bool:
        """Pytanie tak / nie (testy podmieniają)."""
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    # ---------------------------------------------------------------- filtr ścieżki (etap 30)
    def _view(self) -> dict | None:
        proj = getattr(self.ws, "project", None)
        if proj is None or self.seq is None:
            return None
        return proj.seq_views.setdefault(self.seq.uid, {})

    def _fill_filter(self, from_view: bool = False) -> None:
        """Lista ścieżek z napisami scenariusza; ``from_view`` – wybór zapamiętany dla sekwencji (zniknięta
        ścieżka → wszystkie)."""
        if from_view:
            want = (self._view() or {}).get("script_track", "")
        else:
            want = self.track_filter.currentData() or ""
        self.track_filter.blockSignals(True)
        self.track_filter.clear()
        self.track_filter.addItem(tr("Wszystkie"), "")
        for t in SC.script_tracks(self.seq) if self.seq is not None else []:
            code = SC.track_lang(t)
            self.track_filter.addItem(t.name + (f" · {code}" if code else ""), t.uid)
        self.track_filter.setCurrentIndex(max(0, self.track_filter.findData(want or "")))
        self._filter_uid = self.track_uid()
        self.track_filter.blockSignals(False)

    def track_uid(self) -> str:
        return str(self.track_filter.currentData() or "")

    def set_track_filter(self, uid: str) -> None:
        i = self.track_filter.findData(uid or "")
        if i >= 0:
            self.track_filter.setCurrentIndex(i)

    def _filter_changed(self) -> None:
        if self.dirty and not self.ask(tr("Scenariusz"), tr("Wczytać scenariusz od nowa? Niezapisane zmiany "
                                                            "przepadną.")):
            self.track_filter.blockSignals(True)
            self.track_filter.setCurrentIndex(max(0, self.track_filter.findData(self._filter_uid)))
            self.track_filter.blockSignals(False)
            return
        self._filter_uid = self.track_uid()
        v = self._view()
        if v is not None:
            v["script_track"] = self._filter_uid
        self.reload(force=True)

    def _doc_changed(self) -> None:
        if self._applying:
            return
        self._fill_filter()
        if self.dirty:
            self.banner.setVisible(True)
        else:
            self.reload()
        self.highlighter.rehighlight()

    def _replain(self) -> None:
        if self.dirty and not self.ask(tr("Scenariusz"), tr("Wczytać scenariusz od nowa? Niezapisane zmiany "
                                                            "przepadną.")):
            self.plain.blockSignals(True)
            self.plain.setChecked(not self.plain.isChecked())
            self.plain.blockSignals(False)
            return
        self.reload(force=True)

    def entries(self) -> list[SC.Entry]:
        if self.seq is None:
            return []
        uid = self.track_uid()
        return SC.entries(self.seq, self.plain.isChecked(), tracks={uid} if uid else None)

    def reload(self, force: bool = False, ask: bool = False, fresh: bool = False) -> None:
        """Tekst z osi (mapa numer → uid od nowa). Bez ``force`` – tylko gdy nie ma niezapisanych zmian.
        Podmiana tekstu to krok cofania w polu (Ctrl+Z wraca do tekstu sprzed „Zastosuj” / odświeżenia);
        ``fresh`` – historia od nowa (zmiana sekwencji)."""
        if not force and self.dirty:
            return
        if ask and self.dirty and not self.ask(tr("Scenariusz"), tr("Wczytać scenariusz od nowa? Niezapisane "
                                                                    "zmiany przepadną.")):
            return
        es = self.entries()
        md = SC.to_markdown(self.seq, es, tr("Scenariusz"), plain_label()) if self.seq is not None else ""
        if not es and self.seq is not None:
            md += "\n" + tr("Brak napisów scenariusza. Na osi czasu wciśnij {a} (pierwszy styl) albo {b} (drugi "
                            "styl) – napis wstawi się w miejscu głowicy, także w trakcie odtwarzania.").format(
                a=self._key("script_line1"), b=self._key("script_line2")) + "\n"
        self.loaded = md
        self._set_text(md, undoable=not fresh)
        if fresh:
            self._reset_maps([e.uid for e in es])
        else:
            self._set_mapping([e.uid for e in es])
        self.banner.setVisible(False)
        self.highlighter.rehighlight()
        self.update_status()

    def _set_text(self, md: str, undoable: bool = True) -> None:
        """Podmienia tylko zmieniony fragment tekstu. ``setPlainText`` układa dokument od nowa i przy zawijaniu
        wierszy przesuwa widok – przy długim scenariuszu skakał po każdym odświeżeniu i „Zastosuj”.
        ``undoable`` – jeden krok cofania; inaczej historia pola od nowa (wyłączenie cofania ją czyści)."""
        doc = self.text.document()
        old = self.text.toPlainText()
        if md == old:
            if not undoable:
                doc.setUndoRedoEnabled(False)
                doc.setUndoRedoEnabled(True)
            return
        n = min(len(old), len(md))
        p = 0
        while p < n and old[p] == md[p]:
            p += 1
        s = 0
        while s < n - p and old[-1 - s] == md[-1 - s]:
            s += 1

        def u16(t: str) -> int:                     # pozycje w Qt liczone w jednostkach UTF-16
            return len(t.encode("utf-16-le")) // 2

        cur = QTextCursor(doc)                      # osobny kursor – bez przewijania do miejsca zmiany
        cur.setPosition(u16(old[:p]))
        cur.setPosition(u16(old[:len(old) - s]), QTextCursor.MoveMode.KeepAnchor)
        self.text.blockSignals(True)
        if not undoable:
            doc.setUndoRedoEnabled(False)
        try:
            cur.beginEditBlock()                    # osobny krok – nie skleja się z pisaniem użytkownika
            cur.insertText(md[p:len(md) - s])
            cur.endEditBlock()
        finally:
            doc.setUndoRedoEnabled(True)
            self.text.blockSignals(False)

    def _key(self, aid: str) -> str:
        a = self.ws.actions_by_id.get(aid)
        return a.shortcut().toString(QKeySequence.SequenceFormat.NativeText) if a is not None else ""

    def _color_of(self, name: str):
        if self.seq is None:
            return None
        st = SC.style_by_name(self.seq, name)
        return QColor(str((st.get("text") or {}).get("color", "#ffffff"))) if st else None

    # ---------------------------------------------------------------- stan
    def _text_changed(self) -> None:
        self._status_timer.start()

    def update_status(self) -> None:
        if self.seq is None:
            self.status.setText("")
            return
        blocks, errors = SC.parse(self.text.toPlainText())
        if errors:
            theme.set_role(self.status, "Warn")
            self.status.setText("\n".join(error_text(e) for e in errors[:5]))
            self.apply_btn.setEnabled(False)
            return
        theme.set_role(self.status, "Hint")
        p = SC.plan(self.seq, self.mapping, blocks, plain_label())
        parts = [tr("Bloczków: {n}").format(n=len(self.mapping))]
        changed = len(set(p.texts) | set(p.styles))
        if changed:
            parts.append(tr("zmienione: {n}").format(n=changed))
        if p.new:
            parts.append(tr("nowe: {n}").format(n=len(p.new)))
        if p.missing:
            parts.append(tr("bez bloku w tekście (bez zmian): {nums}").format(nums=_nums(p.missing)))
        if p.gone:
            parts.append(tr("usunięte z osi: {nums}").format(nums=_nums(p.gone)))
        if p.unknown:
            parts.append(tr("nieznany styl: {nums}").format(nums=_nums(p.unknown)))
        self.status.setText(" · ".join(parts))
        self.apply_btn.setEnabled(p.changes > 0)

    def _cursor_moved(self) -> None:
        if not self.follow.isChecked() or self.seq is None:
            return
        b = self.text.textCursor().block()
        while b.isValid() and not _HEAD.match(b.text()):
            b = b.previous()
        if not b.isValid():
            return
        n = int(re.match(r"^##\s*(\d+)", b.text()).group(1))
        if n == self._last_seek or not 1 <= n <= len(self.mapping):
            return
        self._last_seek = n
        _t, c = edit.find_clip(self.seq, self.mapping[n - 1])
        if c is not None:
            self.ws.seek(c.start)

    # ---------------------------------------------------------------- akcje
    def apply(self, add_new: bool | None = None) -> bool:
        """Zapisuje tekst w napisach (jeden krok cofania). ``add_new`` – None: pytanie, gdy są nowe numery."""
        if self.doc is None:
            return False
        blocks, errors = SC.parse(self.text.toPlainText())
        if errors:
            self.update_status()
            return False
        p = SC.plan(self.seq, self.mapping, blocks, plain_label())
        if p.new and add_new is None:
            add_new = self.ask(tr("Scenariusz"), tr("Tekst ma {n} bloków spoza listy napisów. Dodać je jako nowe "
                                                    "napisy za ostatnim?").format(n=len(p.new)))
        if p.changes == 0 or (not add_new and p.changes == len(p.new)):
            return False
        anims = self.ws.default_anims() if add_new and p.new else None
        dur = self.ws.script_duration()
        self._applying = True
        try:
            res = self.doc.edit(tr("Scenariusz"), lambda: SC.apply(self.seq, self.doc.pool, self.mapping, blocks,
                                                                   bool(add_new), plain_label(), anims, dur))
        finally:
            self._applying = False
        self.reload(force=True)
        n = len(set(res.texts) | set(res.styles)) + len(res.new) if res is not None else 0
        self.ws.status.emit(tr("Scenariusz: zmienione napisy – {n}").format(n=n))
        return True

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.status.setText(tr("Skopiowano scenariusz do schowka."))

    def srt_entries(self) -> list[SC.Entry]:
        """Napisy do .srt: czasy z osi, treść z tekstu w oknie (także niezapisana)."""
        blocks, _errors = SC.parse(self.text.toPlainText())
        by_n = {b.n: b.text for b in blocks}
        out = []
        for e in self.entries():
            if e.uid in self.mapping:
                n = self.mapping.index(e.uid) + 1
                e.text = by_n.get(n, e.text)
            out.append(e)
        return out

    def save(self, kind: str, path: str | None = None) -> str | None:
        """„Zapisz .md…” / „Zapisz .srt…”. ``.srt`` – wybrana ścieżka (filtr); przy „Wszystkie” i ścieżkach w kilku
        językach – pytanie, czy zapisać każdy język do osobnego pliku (``save_languages``)."""
        if self.seq is None:
            return None
        if kind == "srt" and not self.track_uid() and path is None and len(self.lang_files()) > 1:
            if self.ask(tr("Zapisz napisy"), tr(
                    "Napisy są na ścieżkach w kilku językach: {langs}. Zapisać każdy język do osobnego pliku "
                    "(np. „{name}.en.srt” – YouTube rozpozna język)? „Nie” – wszystkie napisy w jednym pliku.").format(
                    langs=", ".join(c for c, _t in self.lang_files()), name=self.seq.name)):
                out = self.save_languages()
                return out[0] if out else None
        if path is None:
            from studio_hd.ui.video.export_dialog import default_dir
            d = Path(self.ws.episode_dir("captions") or default_dir(self.ws.settings) or Path.home())
            if kind == "srt":
                t = self.ws.doc.track(self.track_uid()) if self.track_uid() and self.ws.doc is not None else None
                code = SC.track_lang(t) if t is not None else ""
                base = self._file_base()
                name = f"{base}.{code}.srt" if code else f"{base}.srt"
                path, _ = QFileDialog.getSaveFileName(self, tr("Zapisz napisy"), str(d / name),
                                                      tr("Napisy SubRip (*.srt)"))
            else:
                path, _ = QFileDialog.getSaveFileName(self, tr("Zapisz scenariusz"),
                                                      str(d / f"{self._file_base()} – scenariusz.md"),
                                                      tr("Markdown (*.md);;Tekst (*.txt)"))
        if not path:
            return None
        text = SC.to_srt(self.srt_entries()) if kind == "srt" else self.text.toPlainText()
        Path(path).write_text(text, encoding="utf-8")
        self.status.setText(tr("Zapisano: {path}").format(path=path))
        return path

    def lang_files(self) -> list[tuple[str, object]]:
        from studio_hd.ui.video.stt_jobs import stt_opt
        return SC.lang_files(self.seq, stt_opt(self.ws.settings, "stt/language") or "pl") if self.seq else []

    def save_languages(self, base: str | None = None) -> list[str]:
        """Każda ścieżka napisów do osobnego pliku ``<base>.<kod>.srt`` (``base`` – ścieżka bez rozszerzenia;
        None – okno zapisu). Treść – z osi (niezapisane zmiany w oknie tylko dla ścieżek w filtrze)."""
        if self.seq is None:
            return []
        if base is None:
            from studio_hd.ui.video.export_dialog import default_dir
            d = Path(self.ws.episode_dir("captions") or default_dir(self.ws.settings) or Path.home())
            path, _ = QFileDialog.getSaveFileName(self, tr("Zapisz wszystkie języki"),
                                                  str(d / f"{self._file_base()}.srt"),
                                                  tr("Napisy SubRip (*.srt)"))
            if not path:
                return []
            base = re.sub(r"(\.[A-Za-z]{2,3}(-[A-Za-z0-9]+)?)?\.srt$", "", path, flags=re.IGNORECASE)
        edited = {e.uid: e.text for e in self.srt_entries()}
        out = []
        for code, t in self.lang_files():
            es = SC.track_entries(self.seq, t)
            for e in es:
                e.text = edited.get(e.uid, e.text)
            p = f"{base}.{code}.srt"
            Path(p).write_text(SC.to_srt(es), encoding="utf-8")
            out.append(p)
        self.status.setText(tr("Zapisano pliki: {n} ({files})").format(
            n=len(out), files=", ".join(Path(p).name for p in out)))
        return out

    def import_srt(self) -> None:
        t = self.ws.import_srt()
        if t is not None:
            self._fill_filter()


def _nums(ns: list[int]) -> str:
    s = ", ".join(str(n) for n in ns[:8])
    return s + ("…" if len(ns) > 8 else "")


# ================================================================ style

class ScriptStylesDialog(QDialog):
    """Lista stylów napisów scenariusza: nazwa, styl tekstu, kolor, rozmiar, położenie, margines, szerokość.
    Kolejność = skróty (1. styl – T, 2. – G)."""

    def __init__(self, seq, parent=None, lib=None):
        super().__init__(parent)
        self.seq = seq
        self.lib = lib
        self._styles = copy.deepcopy(SC.styles_of(seq))
        self._loading = False
        self.setWindowTitle(tr("Style napisów scenariusza"))
        self.resize(640, 420)
        lay = QVBoxLayout(self)
        body = QHBoxLayout()
        left = QVBoxLayout()
        self.list = QListWidget()
        set_tip(self.list, "Style napisów scenariusza")
        self.list.currentRowChanged.connect(self._load)
        left.addWidget(self.list, 1)
        btns = QHBoxLayout()
        self.add_btn = QPushButton(icon("plus"), "")
        set_tip(self.add_btn, "Dodaj styl napisów")
        self.add_btn.clicked.connect(self.add_style)
        self.del_btn = QPushButton(icon("trash"), "")
        set_tip(self.del_btn, "Usuń styl napisów")
        self.del_btn.clicked.connect(self.remove_style)
        self.up_btn = QPushButton(icon("chevron_up"), "")
        set_tip(self.up_btn, "Styl wyżej")
        self.up_btn.clicked.connect(lambda: self.move_style(-1))
        self.down_btn = QPushButton(icon("chevron_down"), "")
        set_tip(self.down_btn, "Styl niżej")
        self.down_btn.clicked.connect(lambda: self.move_style(1))
        for b in (self.add_btn, self.del_btn, self.up_btn, self.down_btn):
            btns.addWidget(b)
        left.addLayout(btns)
        body.addLayout(left, 2)
        form = QFormLayout()
        self.name = QLineEdit()
        set_tip(self.name, "Nazwa stylu napisów")
        self.name.textEdited.connect(self._changed)
        form.addRow(tr("Nazwa"), self.name)
        self.preset = QComboBox()
        set_tip(self.preset, "Styl napisu")
        self.preset.activated.connect(self._apply_preset)
        form.addRow(tr("Styl tekstu"), self.preset)
        self.color = ColorButton("#ffffff")
        set_tip(self.color, "Kolor napisu")
        self.color.color_changed.connect(lambda _c: self._changed())
        form.addRow(tr("Kolor"), self.color)
        self.outline = ColorButton("#000000")
        set_tip(self.outline, "Kolor obrysu napisu")
        self.outline.color_changed.connect(lambda _c: self._changed())
        form.addRow(tr("Obrys"), self.outline)
        self.fsize = _spin(1.0, 30.0, 0.5, " %")
        set_tip(self.fsize, "Wielkość napisu")
        form.addRow(tr("Wielkość"), self.fsize)
        self.place_box = QComboBox()
        for k, label in SC.POSITIONS.items():
            self.place_box.addItem(tr(label), k)
        set_tip(self.place_box, "Położenie napisu")
        self.place_box.activated.connect(lambda _i: self._changed())
        form.addRow(tr("Położenie"), self.place_box)
        self.margin = _spin(0.0, 45.0, 0.5, " %")
        set_tip(self.margin, "Odstęp napisu od krawędzi")
        form.addRow(tr("Odstęp od krawędzi"), self.margin)
        self.wrap = _spin(20.0, 100.0, 1.0, " %")
        set_tip(self.wrap, "Szerokość napisu")
        form.addRow(tr("Szerokość (zawijanie)"), self.wrap)
        for s in (self.fsize, self.margin, self.wrap):
            s.valueChanged.connect(lambda _v: self._changed())
        hint = QLabel(tr("Na osi czasu T wstawia napis w 1. stylu z listy, G – w 2. Pozostałe style: menu "
                         "Wideo → Scenariusz i menu ścieżki. Zmiana stylu poprawia wszystkie jego napisy."))
        hint.setWordWrap(True)
        theme.set_role(hint, "Hint")
        form.addRow(hint)
        body.addLayout(form, 3)
        lay.addLayout(body, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._fill_presets()
        self._fill_list(0)

    def styles(self) -> list[dict]:
        return copy.deepcopy(self._styles)

    def _fill_presets(self) -> None:
        from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES
        self.preset.clear()
        self.preset.addItem(tr("Zmień styl…"))
        for n in BUILTIN_TEXT_STYLES:
            self.preset.addItem(n, ("builtin", n))
        if self.lib is not None:
            for a in self.lib.search(kind="textstyle"):
                self.preset.addItem(a.name, ("lib", a.id))

    def _fill_list(self, row: int) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for i, st in enumerate(self._styles):
            key = {0: "T", 1: "G"}.get(i)
            label = st.get("name", "") + (f"   ({key})" if key else "")
            self.list.addItem(QListWidgetItem(style_icon(st), label))
        self.list.blockSignals(False)
        self.list.setCurrentRow(max(0, min(row, len(self._styles) - 1)))
        self._load(self.list.currentRow())
        self.del_btn.setEnabled(len(self._styles) > 1)

    def _cur(self) -> dict | None:
        i = self.list.currentRow()
        return self._styles[i] if 0 <= i < len(self._styles) else None

    def _load(self, i: int) -> None:
        st = self._cur()
        if st is None:
            return
        self._loading = True
        try:
            t = st.get("text") or {}
            self.name.setText(st.get("name", ""))
            self.color.set_color(t.get("color", "#ffffff"))
            self.outline.set_color(t.get("outline1_color", "#000000"))
            self.fsize.setValue(float(st.get("size", 5.5)))
            self.place_box.setCurrentIndex(max(0, self.place_box.findData(st.get("pos", "bottom"))))
            self.margin.setValue(float(st.get("margin", 8.0)))
            self.wrap.setValue(float(st.get("width", 80.0)))
            self.preset.setCurrentIndex(0)
        finally:
            self._loading = False
        self.up_btn.setEnabled(i > 0)
        self.down_btn.setEnabled(i < len(self._styles) - 1)

    def _changed(self) -> None:
        st = self._cur()
        if st is None or self._loading:
            return
        st["name"] = self.name.text().strip() or st.get("name", "")
        t = st.setdefault("text", {})
        t["color"] = self.color.color()
        t["color_grad"] = None
        t["fill_type"] = "solid"
        t["outline1_color"] = self.outline.color()
        t["outline1_color_grad"] = None
        st["size"] = self.fsize.value()
        st["pos"] = self.place_box.currentData()
        st["margin"] = self.margin.value()
        st["width"] = self.wrap.value()
        it = self.list.currentItem()
        if it is not None:
            key = {0: "T", 1: "G"}.get(self.list.currentRow())
            it.setText(st["name"] + (f"   ({key})" if key else ""))
            it.setIcon(style_icon(st))

    def _apply_preset(self, i: int) -> None:
        st = self._cur()
        data = self.preset.itemData(i)
        if st is None or i <= 0 or data is None:
            return
        from studio_hd.canvas.items.text import BUILTIN_TEXT_STYLES, STYLE_GRAD_KEYS
        if data[0] == "builtin":
            style = BUILTIN_TEXT_STYLES.get(data[1])
        else:
            a = self.lib.get(data[1]) if self.lib is not None else None
            style = (a.json or {}) if a is not None else None
        if style:
            t = {k: None for k in STYLE_GRAD_KEYS}
            t.update({k: copy.deepcopy(v) for k, v in style.items() if k not in ("text", "font_size", "box_width")})
            st["text"] = t
            self._load(self.list.currentRow())
            self._changed()
        self.preset.setCurrentIndex(0)

    def add_style(self) -> None:
        base = copy.deepcopy(self._cur() or SC.DEFAULT_STYLES[0])
        used = {s["id"] for s in self._styles}
        n = 1
        while f"s{n}" in used:
            n += 1
        base["id"] = f"s{n}"
        base["name"] = tr("Styl {n}").format(n=len(self._styles) + 1)
        self._styles.append(base)
        self._fill_list(len(self._styles) - 1)

    def remove_style(self) -> None:
        i = self.list.currentRow()
        if len(self._styles) > 1 and 0 <= i < len(self._styles):
            del self._styles[i]
            self._fill_list(i)

    def move_style(self, d: int) -> None:
        i = self.list.currentRow()
        j = i + d
        if 0 <= i < len(self._styles) and 0 <= j < len(self._styles):
            self._styles[i], self._styles[j] = self._styles[j], self._styles[i]
            self._fill_list(j)


def _spin(lo: float, hi: float, step: float, suffix: str) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setDecimals(1)
    s.setSuffix(suffix)
    return s
