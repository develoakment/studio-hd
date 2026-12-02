"""Okno „Tłumacz z AI” (etap 30): napisy ścieżki → czat z AI (schowek) → odpowiedź → nowa ścieżka w innym języku.

Krok 1 – „Kopiuj do schowka”: polecenie + bloki ``## 1``… (``video/translate.py``) i „Otwórz Claude.ai” (czat z
Ustawień → Mowa i napisy). Krok 2 – pole „Wklej tutaj odpowiedź”: podgląd par oryginał → tłumaczenie z
ostrzeżeniami (brakujące numery zostaną w oryginale, za długie – więcej niż 2 linie). „Utwórz napisy <język>” – jeden
krok cofania „Tłumaczenie napisów” (``Workspace.create_translation``).

Numery bloków wiąże **lista napisów z chwili kopiowania** (jak mapa numer → uid w Scenariuszu) – zmiana osi w
trakcie rozmowy z czatem nie przestawia tłumaczeń.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from studio_hd.i18n import tr
from studio_hd.ui import theme
from studio_hd.ui.icons import icon
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video import stt_jobs as J
from studio_hd.video import edit
from studio_hd.video import script as SC
from studio_hd.video import translate as TL

OTHER = "__other__"


def error_text(e: TL.ReplyError) -> str:
    if e.kind == "none":
        return tr("Nie widzę bloków „## numer” – wklej całą odpowiedź czatu.")
    if e.kind == "range":
        return tr("Linia {line}: numer {n} spoza zakresu – pominięty.").format(line=e.line, n=e.n)
    if e.kind == "dup":
        return tr("Linia {line}: numer {n} się powtarza – liczy się pierwszy.").format(line=e.line, n=e.n)
    if e.kind == "empty":
        return tr("Blok {n} jest pusty – zostanie oryginał.").format(n=e.n)
    return ""


class TranslateDialog(QDialog):
    def __init__(self, ws, track_uid: str | None = None, parent=None):
        super().__init__(parent or ws)
        self.ws = ws
        self.settings = ws.settings
        self.exported: list[str] = []          # uid-y napisów z chwili kopiowania (numer → uid)
        self.texts: dict[int, str] = {}
        self.errors: list[TL.ReplyError] = []
        self.created = None
        self.setWindowTitle(tr("Tłumacz z AI"))
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.resize(760, 720)
        lay = QVBoxLayout(self)
        intro = QLabel(tr("Napisy w innym języku przez czat z AI (Claude, ChatGPT, DeepL) – bez klucza API. "
                          "Tłumaczenie trafi na nową ścieżkę z tymi samymi czasami i stylem."))
        intro.setWordWrap(True)
        theme.set_role(intro, "Hint")
        lay.addWidget(intro)
        form = QFormLayout()
        lay.addLayout(form)
        self.source = QComboBox()
        set_tip(self.source, "Ścieżka źródłowa")
        form.addRow(tr("Ścieżka źródłowa"), self.source)
        lrow = QHBoxLayout()
        self.lang = QComboBox()
        for code, name in TL.LANGS:
            self.lang.addItem(f"{tr(name).capitalize()} ({code})", code)
        self.lang.addItem(tr("Inny…"), OTHER)
        set_tip(self.lang, "Język docelowy")
        lrow.addWidget(self.lang, 1)
        self.other_name = QLineEdit()
        self.other_name.setPlaceholderText(tr("Język, np. węgierski"))
        set_tip(self.other_name, "Język docelowy")
        self.other_code = QLineEdit()
        self.other_code.setPlaceholderText(tr("Kod, np. hu"))
        self.other_code.setMaximumWidth(90)
        set_tip(self.other_code, "Kod języka")
        lrow.addWidget(self.other_name, 1)
        lrow.addWidget(self.other_code)
        form.addRow(tr("Język docelowy"), lrow)
        # krok 1
        g1 = QGroupBox(tr("1. Skopiuj napisy do czatu"))
        r1 = QHBoxLayout(g1)
        self.copy_btn = QPushButton(icon("copy"), tr("Kopiuj do schowka"))
        set_tip(self.copy_btn, "Kopiuj napisy do tłumaczenia")
        self.copy_btn.clicked.connect(self.copy)
        self.chat_btn = QPushButton(icon("link"), "")
        set_tip(self.chat_btn, "Otwórz czat w przeglądarce")
        self.chat_btn.clicked.connect(self.open_chat)
        self.copy_info = QLabel()
        theme.set_role(self.copy_info, "Hint")
        self.copy_info.setWordWrap(True)
        r1.addWidget(self.copy_btn)
        r1.addWidget(self.chat_btn)
        r1.addWidget(self.copy_info, 1)
        lay.addWidget(g1)
        # krok 2
        g2 = QGroupBox(tr("2. Wklej odpowiedź czatu"))
        v2 = QVBoxLayout(g2)
        self.reply = QPlainTextEdit()
        self.reply.setPlaceholderText(tr("Wklej tutaj odpowiedź"))
        set_tip(self.reply, "Odpowiedź czatu")
        self.reply.setMaximumHeight(150)
        v2.addWidget(self.reply)
        prow = QHBoxLayout()
        self.paste_btn = QPushButton(icon("paste"), tr("Wklej ze schowka"))
        set_tip(self.paste_btn, "Wklej odpowiedź ze schowka")
        self.paste_btn.clicked.connect(self.paste)
        prow.addWidget(self.paste_btn)
        prow.addStretch(1)
        v2.addLayout(prow)
        lay.addWidget(g2)
        # podgląd
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["#", tr("Oryginał"), tr("Tłumaczenie")])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        set_tip(self.table, "Podgląd tłumaczenia")
        lay.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        theme.set_role(self.status, "Hint")
        lay.addWidget(self.status)
        brow = QHBoxLayout()
        brow.addStretch(1)
        self.create_btn = QPushButton(icon("check"), "")
        set_tip(self.create_btn, "Utwórz napisy w nowym języku")
        self.create_btn.clicked.connect(self.create)
        close = QPushButton(tr("Zamknij"))
        set_tip(close, "Zamknij okno")
        close.clicked.connect(self.reject)
        brow.addWidget(self.create_btn)
        brow.addWidget(close)
        lay.addLayout(brow)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.update_preview)
        self.reply.textChanged.connect(self._timer.start)
        self._fill_sources(track_uid)
        last = J.stt_opt(self.settings, "translate/lang")
        i = self.lang.findData(last)
        if i < 0 and last:
            self.lang.setCurrentIndex(self.lang.findData(OTHER))
            self.other_code.setText(last)
        else:
            self.lang.setCurrentIndex(max(0, i))
        self.source.currentIndexChanged.connect(lambda _i: self._source_changed())
        self.lang.currentIndexChanged.connect(lambda _i: self._lang_changed())
        self.other_name.textChanged.connect(lambda _t: self._lang_changed())
        self.other_code.textChanged.connect(lambda _t: self._lang_changed())
        self._lang_changed()
        self._update_chat()

    # ---------------------------------------------------------------- dane
    @property
    def seq(self):
        return self.ws.seq

    def _fill_sources(self, track_uid: str | None) -> None:
        self.source.clear()
        if self.seq is None:
            return
        for t in SC.script_tracks(self.seq):
            n = sum(1 for c in t.clips if SC.is_script(c))
            code = SC.track_lang(t)
            label = f"{t.name}  ({n})" + (f" · {code}" if code else "")
            self.source.addItem(label, t.uid)
        if track_uid:
            self.source.setCurrentIndex(max(0, self.source.findData(track_uid)))

    def source_track(self):
        uid = self.source.currentData()
        return next((t for t in self.seq.tracks if t.uid == uid), None) if uid and self.seq is not None else None

    def lang_code(self) -> str:
        code = self.lang.currentData()
        if code == OTHER:
            return self.other_code.text().strip().lower()
        return str(code or "")

    def lang_label(self) -> str:
        """Nazwa języka do polecenia („angielski” / „English”)."""
        code = self.lang.currentData()
        if code == OTHER:
            return self.other_name.text().strip() or self.other_code.text().strip()
        return tr(TL.lang_name(code))

    def entries(self) -> list[SC.Entry]:
        t = self.source_track()
        return SC.track_entries(self.seq, t) if t is not None else []

    def mapping(self) -> list[str]:
        return self.exported or [e.uid for e in self.entries()]

    def _source_changed(self) -> None:
        self.exported = []
        self.update_preview()

    def _lang_changed(self) -> None:
        other = self.lang.currentData() == OTHER
        self.other_name.setVisible(other)
        self.other_code.setVisible(other)
        code = self.lang_code()
        self.create_btn.setText(tr("Utwórz napisy {lang}").format(lang=f"({SC.lang_tag(code)})" if code else ""))
        self.update_preview()

    def _update_chat(self) -> None:
        k = J.stt_opt(self.settings, "translate/chat")
        name, _url = TL.CHATS.get(k, TL.CHATS[TL.DEFAULT_CHAT])
        self.chat_btn.setText(tr("Otwórz {name}").format(name=name))

    # ---------------------------------------------------------------- krok 1
    def export_text(self) -> str:
        tpl = J.stt_opt(self.settings, "translate/prompt") or tr(TL.PROMPT)
        return TL.export_text(self.entries(), self.lang_label(), tpl, J.stt_opt(self.settings, "stt/glossary"))

    def copy(self) -> str:
        es = self.entries()
        if not es:
            self.copy_info.setText(tr("Wybrana ścieżka nie ma napisów."))
            return ""
        text = self.export_text()
        QGuiApplication.clipboard().setText(text)
        self.exported = [e.uid for e in es]
        self.copy_info.setText(tr("Skopiowano napisy: {n}. Wklej je do czatu (Ctrl+V), a odpowiedź – niżej.").format(
            n=len(es)))
        self.update_preview()
        return text

    def open_url(self, url: str) -> None:
        """Otwiera adres w przeglądarce (testy podmieniają)."""
        QDesktopServices.openUrl(QUrl(url))

    def open_chat(self) -> None:
        if not self.exported:
            self.copy()
        k = J.stt_opt(self.settings, "translate/chat")
        self.open_url(TL.CHATS.get(k, TL.CHATS[TL.DEFAULT_CHAT])[1])

    # ---------------------------------------------------------------- krok 2
    def paste(self) -> None:
        self.reply.setPlainText(QGuiApplication.clipboard().text())
        self.update_preview()

    def update_preview(self) -> None:
        self._timer.stop()
        seq = self.seq
        mp = self.mapping()
        originals = []
        clips = []
        for u in mp:
            _t, c = edit.find_clip(seq, u) if seq is not None else (None, None)
            clips.append(c)
            originals.append(SC.text_of(c) if c is not None else "")
        reply = self.reply.toPlainText()
        if reply.strip():
            self.texts, self.errors = TL.parse_reply(reply, len(mp), originals)
        else:
            self.texts, self.errors = {}, []
        warn = QColor(theme.current().warning) if hasattr(theme.current(), "warning") else QColor("#e0a030")
        dim = QColor(theme.current().text_dim)
        self.table.setRowCount(len(mp))
        long_n = 0
        for i, (c, orig) in enumerate(zip(clips, originals)):
            n = i + 1
            self.table.setItem(i, 0, QTableWidgetItem(str(n)))
            self.table.setItem(i, 1, QTableWidgetItem(orig))
            txt = self.texts.get(n)
            if txt is None:
                it = QTableWidgetItem(tr("(zostanie oryginał)") if reply.strip() else "")
                it.setForeground(dim)
            else:
                it = QTableWidgetItem(txt)
                if c is not None and seq is not None and TL.too_long(seq, c, txt):
                    long_n += 1
                    it.setForeground(warn)
                    it.setToolTip(tr("Dłuższe niż 2 linie przy szerokości stylu – skróć albo zostaw."))
            self.table.setItem(i, 2, it)
        self.table.resizeRowsToContents()
        self.long = long_n
        self._update_status()

    def missing(self) -> list[int]:
        return [n for n in range(1, len(self.mapping()) + 1) if n not in self.texts]

    def _update_status(self) -> None:
        n = len(self.mapping())
        code = self.lang_code()
        if not n:
            self.status.setText(tr("Wybierz ścieżkę z napisami scenariusza."))
            self.create_btn.setEnabled(False)
            return
        if not self.reply.toPlainText().strip():
            theme.set_role(self.status, "Hint")
            self.status.setText(tr("Napisów: {n}. Skopiuj je, wklej do czatu, a odpowiedź wklej wyżej.").format(n=n))
            self.create_btn.setEnabled(False)
            return
        parts = [tr("Przetłumaczone: {k} z {n}").format(k=len(self.texts), n=n)]
        miss = self.missing()
        if miss:
            parts.append(tr("bez tłumaczenia (zostanie oryginał): {nums}").format(nums=_nums(miss)))
        if self.long:
            parts.append(tr("za długie: {n}").format(n=self.long))
        msgs = [error_text(e) for e in self.errors if e.kind not in ("missing",)]
        text = " · ".join(parts)
        if msgs:
            text += "\n" + "\n".join(m for m in msgs[:4] if m)
        theme.set_role(self.status, "Warn" if miss or msgs or self.long else "Hint")
        self.status.setText(text)
        self.create_btn.setEnabled(bool(self.texts) and bool(code))

    # ---------------------------------------------------------------- utworzenie
    def ask(self, title: str, text: str) -> bool:
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def create(self):
        """Nowa ścieżka tłumaczenia (jeden krok cofania). Zwraca (ścieżka, napisy) albo None."""
        src = self.source_track()
        code = self.lang_code()
        if src is None or not code or not self.texts:
            return None
        mp = self.mapping()
        texts = {mp[n - 1]: t for n, t in self.texts.items() if 1 <= n <= len(mp)}
        miss = self.missing()
        if miss and not self.ask(tr("Tłumacz z AI"), tr(
                "Bez tłumaczenia: {nums}. Te napisy zostaną w oryginale – możesz je potem poprawić w Scenariuszu. "
                "Utworzyć napisy?").format(nums=_nums(miss))):
            return None
        if TL.find_translation(self.seq, src, code) is not None and not self.ask(tr("Tłumacz z AI"), tr(
                "Ścieżka „{name}” już istnieje. Zastąpić tłumaczenie? Napisy poprawione ręcznie zostaną.").format(
                name=TL.track_name(src, code))):
            return None
        res = self.ws.create_translation(src.uid, code, texts)
        if res is None:
            return None
        self.settings.setValue("translate/lang", code)
        self.created = res
        track, clips = res
        self.status.setText(tr("Utworzono ścieżkę „{name}”: {n} napisów (ukryta – włącz oko w nagłówku "
                               "ścieżki).").format(name=track.name, n=len(clips)) if track.hidden else
                            tr("Utworzono ścieżkę „{name}”: {n} napisów.").format(name=track.name, n=len(clips)))
        return res


def _nums(ns: list[int]) -> str:
    s = ", ".join(str(n) for n in ns[:10])
    return s + ("…" if len(ns) > 10 else "")
