"""Pomoc (F1): skróty trybu Grafika, skróty Trybu Wideo (wszystkie schematy), „Pierwsze kroki w Trybie Wideo”;
okno „O programie” z licencją, linkiem do kodu źródłowego i listą bibliotek (etap 11)."""
from __future__ import annotations

import html
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QTabWidget, QTextBrowser, QVBoxLayout)

from studio_hd import APP_NAME, SOURCE_URL, __version__
from studio_hd.i18n import tr
from studio_hd.ui.tips import set_tip
from studio_hd.ui.video.keymap import KEYS, Scheme, builtin_schemes, display

# Pierwsze kroki: (tytuł, treść) – treść może zawierać {skrót:id} zamieniane na klawisz bieżącego schematu
FIRST_STEPS = [
    ("Tryb Wideo", "Po uruchomieniu wybierz „Wideo” w oknie powitalnym, a potem format sekwencji (najprościej "
                   "„Dopasuj do nagrania”). W trakcie pracy tryb przełączysz przyciskiem „Tryb Wideo” na pasku "
                   "u góry. Projekt .shd jest wspólny: miniatury i filmy zapisują się w jednym pliku, a nagrania "
                   "są tylko linkowane (nie kopiowane)."),
    ("Układ okna", "Jak w Filmorze: w lewym górnym rogu biblioteka z zakładkami (Media, Audio, Tytuły, Przejścia, "
                   "Efekty, Elementy, Układy, Znaczniki) – kategorie po lewej, kafelki po prawej. Obok podgląd, a na "
                   "dole oś czasu na całą szerokość okna. Dwuklik na klipie otwiera jego Właściwości w miejscu "
                   "biblioteki ({properties}); „OK” albo Esc wraca do biblioteki."),
    ("Nagranie na osi czasu", "W zakładce „Media” kliknij „Importuj” (albo kafelek „Importuj media”) i przeciągnij "
                              "nagranie z OBS na oś czasu. Pierwsze nagranie ustawia rozmiar i liczbę klatek "
                              "sekwencji. Każda ścieżka dźwięku z OBS (gra, mikrofon, Discord) trafia na osobną "
                              "ścieżkę audio. Znaczek ✓ na kafelku – plik jest już na osi."),
    ("Folder nagrań OBS", "„Importuj” → „Importuj cały folder…” z polem „Synchronizuj ten folder” – nowe nagrania "
                          "trafiają wtedy do biblioteki same (gdy OBS skończy zapis), a pliki usunięte z dysku znikają "
                          "z biblioteki. Listę folderów zmienisz w Ustawieniach → Biblioteka."),
    ("Znaczniki i odcinki z OBS", "Ustawienia → OBS → „Zapisz skrypt”, potem w OBS: Narzędzia → Skrypty → „+” i wklej "
                                  "ścieżkę. Klawisze ustawisz w skrótach klawiszowych OBS. Znaczniki naciśnięte w "
                                  "trakcie nagrywania pojawią się na osi razem z nagraniem, a OBS założy folder "
                                  "odcinka z następnym numerem. „Nagraj w wybranym projekcie…” (klawisz albo przycisk "
                                  "w oknie skryptu) pokazuje listę projektów i nagrywa do wybranego; nowe nagranie "
                                  "wstawisz potem przyciskiem na pasku stanu. Projekt z nowego odcinka utworzysz w "
                                  "oknie startowym albo przez Plik → „Odcinki z OBS…”."),
    ("Odtwarzanie", "{play} – odtwórz / pauza, {shuttle_back} / {shuttle_stop} / {shuttle_fwd} – do tyłu / stop / do "
                    "przodu (kolejne {shuttle_fwd} przyspiesza), "
                    "{prev_frame} / {next_frame} – klatka. Kliknij linijkę nad osią, aby przenieść głowicę (także "
                    "za koniec projektu). Prędkość podglądu 0,25×–10× – przycisk „1×” pod podglądem albo "
                    "{play_faster} / {play_slower}."),
    ("Cięcie", "{split} dzieli klip w miejscu głowicy, {delete} usuwa klip, {ripple_delete} usuwa i zamyka lukę. "
               "Krawędzie klipu przeciągnij myszą, aby go przyciąć; {snapping} włącza przyciąganie."),
    ("Kopiuj i wklej", "{copy} / {cut} kopiuje / wycina zaznaczone klipy, {paste} wkleja je w miejscu głowicy (zajęte "
                       "miejsce – nowa ścieżka), {paste_insert} wkleja z rozsunięciem, {duplicate} duplikuje, "
                       "{paste_attrs} przenosi efekty, kolor czy animacje na inne klipy. Wklejać można też między "
                       "projektami, a obraz ze schowka (zrzut ekranu) trafia na oś jako klip."),
    ("Scenariusz", "Na osi czasu {script_line1} wstawia w miejscu głowicy napis narracji (biały), {script_line2} – "
                   "napis o grze (żółty); działa też w trakcie odtwarzania, poprzedni napis kończy się w tej "
                   "chwili. {script} otwiera Scenariusz: wszystkie napisy jako jeden tekst z blokami „## numer”. "
                   "Popraw go, skopiuj albo przetłumacz i wklej z powrotem – „Zastosuj” (Ctrl+Enter) wpisze teksty "
                   "do tych samych napisów. Wygląd zmienisz w „Style napisów”, napisy zapiszesz też do .srt."),
    ("Napisy, przejścia, efekty", "Zakładka „Tytuły” – napis z animacją jednym kliknięciem. Zakładki „Przejścia” i "
                                  "„Efekty” – przeciągnij kafelek na cięcie albo na klip. Ustawienia klipu otworzysz "
                                  "dwuklikiem na nim (panel „Właściwości”)."),
    ("Właściwości klipu", "Dwuklik na klipie otwiera Właściwości z zakładkami jak w Filmorze: Tekst (napisy), Wideo "
                          "(skala, położenie, kadr, wygląd), Efekty (też kluczowanie koloru – green screen; kolor tła "
                          "pobierzesz pipetą z podglądu), Dźwięk, "
                          "Kolor, Animacja i Prędkość. Dwuklik na dźwięku otwiera od razu zakładkę Dźwięk. Zmiany "
                          "widać na żywo; „Resetuj” przywraca domyślne wartości bieżącej zakładki, „OK” wraca do "
                          "biblioteki."),
    ("Dźwięk", "W nagłówku ścieżki (albo w zakładce Dźwięk) oznacz ścieżkę jako głos albo muzykę – muzyka ścisza się "
               "pod głosem. Panorama (pokrętło), głośność, wejście / wyjście, odszumianie i normalizacja są w "
               "zakładce „Dźwięk” Właściwości."),
    ("Highlighty i Shortsy", "{highlight} zaznacza początek i koniec highlightu. W panelu „Znaczniki” utworzysz z "
                             "highlightów Shortsy 9:16 i wyeksportujesz je wszystkie naraz („Eksportuj sekwencje…”). "
                             "Kilka highlightów zaznaczysz Ctrl+klik (Shift+klik – zakres) na liście albo na pasku "
                             "nad osią – „Utwórz Shorta” sklei je w jeden film."),
    ("Kilka filmów w projekcie", "Pod osią czasu są zakładki sekwencji – film i jego Shortsy w jednym pliku "
                                 "projektu. „+” dodaje nową sekwencję albo kopię bieżącej, „▾” pokazuje wszystkie "
                                 "(też zamknięte i zagnieżdżone). {next_seq} / {prev_seq} przełącza zakładki, "
                                 "{close_seq} zamyka zakładkę (sekwencja zostaje w projekcie), dwuklik zmienia nazwę. "
                                 "Każda zakładka pamięta głowicę, powiększenie i zaznaczenie."),
    ("Wycinki między filmami", "Prawy przycisk na klipie → „Kopiuj do sekwencji” / „Przenieś do sekwencji”: wycinek "
                               "trafia na koniec wybranej sekwencji albo w miejsce jej głowicy. Klip przeciągnięty na "
                               "zakładkę innej sekwencji przenosi się na jej koniec (z Ctrl – kopiuje); w źródle "
                               "zostaje luka, a Ctrl+Z cofa osobno w każdej zakładce. Nową sekwencję zrobisz też z "
                               "zaznaczenia, zakresu I/O albo highlightu (menu Wideo → Sekwencje, menu znacznika)."),
    ("Shortsy w projekcie filmu", "Dwuklik w kolumnie „Short” panelu Znaczników otwiera zakładkę Shorta, a menu "
                                  "zakładki Shorta → „Pokaż highlight w źródle” wraca do filmu. Short pamięta szablon: "
                                  "prawy przycisk na highlighcie → „Dodaj do Shorta” dokleja go na końcu, a po "
                                  "poprawce zakresu w filmie „Utwórz ponownie z highlightów…” składa Shorta od nowa "
                                  "(Ctrl+Z cofa). „Oznacz jako opublikowany” dodaje ✓ na zakładce, a „Eksportuj "
                                  "sekwencje…” eksportuje Shortsy i filmy naraz – ↻ przy nazwie oznacza zmiany od "
                                  "ostatniego eksportu."),
    ("Folder odcinka", "W oknie nowego projektu, pod formatem, wybierz szablon „Folder odcinka” (np. „Odcinek YouTube”), "
                       "folder bazowy i tytuł – numer podpowiada się sam. Studio-HD tworzy folder „Odcinek 013 – "
                       "tytuł” z podfolderami Nagrania, Film, Shorts, Miniatury, Napisy i Głos i od razu zapisuje w "
                       "nim projekt. Eksport filmu trafia do Film, Shortsy do Shorts, miniatury do Miniatury; import "
                       "nagrania spoza odcinka pyta, czy je skopiować albo przenieść. Własne szablony: Ustawienia → "
                       "Szablony folderów."),
    ("Nagrywanie komentarza", "{record_voice} albo ● pod podglądem nagrywa głos z mikrofonu. Przy lecącym filmie "
                             "komentarz startuje od razu i trafia na oś dokładnie tam, gdzie mówiłeś; drugie ● "
                             "kończy go, a film gra dalej (Spacja kończy i zatrzymuje, Esc odrzuca). Przy "
                             "zatrzymanym filmie jest odliczanie 3-2-1. Zakładka „Głos” w bibliotece: wybór "
                             "mikrofonu, wskaźnik poziomu, czułość, nagrywanie w zakresie I/O i duble – nowa ścieżka "
                             "„Głos 2” albo nadpisanie. Nagrywaj w słuchawkach albo zaznacz „Wycisz cały dźwięk”. "
                             "Pliki WAV leżą obok projektu, w folderze „Nazwa projektu – nagrania”."),
    ("Napisy z głosu", "Prawy klik na klipie głosu → „Generuj napisy z głosu…” albo przycisk w zakładce „Głos”: "
                       "program rozpozna mowę (Whisper, na tym komputerze, bez internetu) i ułoży napisy na ścieżce "
                       "„Napisy – Głos”. Najpierw pobierz model w Ustawieniach → „Mowa i napisy” – z kartą NVIDIA "
                       "także Pakiet przyspieszenia. Nazwy gier i postaci wpisz do słownika. Ponowne generowanie nie "
                       "rusza napisów poprawionych ręcznie, a całość cofniesz jednym Ctrl+Z."),
    ("Mikrofon z nagrania OBS", "Nagranie z osobnymi ścieżkami dźwięku (np. „Mikro” i „Gra”) daje na osi osobny klip "
                                "dla każdej ścieżki, przypięty do obrazu. Ścieżka nazwana jak mikrofon („Mikrofon”, "
                                "„Mikro”, „Mic”, „Głos”) od razu trafia na ścieżkę z głosem – napisy z głosu biorą "
                                "tylko ją, bez dźwięku gry. Inna nazwa: kliknij ikonę mikrofonu w nagłówku ścieżki albo "
                                "prawy klik → „Ścieżka z głosem”. Wyłączysz to w Ustawieniach → „Mowa i napisy”."),
    ("Napisy w innym języku", "Dwa sposoby, oba bez klucza API. (1) Angielski od Whispera: w oknie „Generuj napisy z "
                              "głosu” wybierz „Język napisów: Angielski” albo „Oba” – powstanie ścieżka „Napisy – "
                              "Głos (EN)” z własnymi czasami (do tłumaczenia potrzebny model medium albo large-v3; "
                              "turbo nie tłumaczy). (2) Dowolny język przez czat z AI: Scenariusz → „Tłumacz z AI…” "
                              "(albo prawy klik na nagłówku ścieżki napisów → „Przetłumacz ścieżkę…”), wybierz "
                              "język, „Kopiuj do schowka”, wklej do Claude.ai / ChatGPT / DeepL, a odpowiedź wklej "
                              "z powrotem – „Utwórz napisy” robi ścieżkę z tymi samymi czasami i stylem (ukrytą – "
                              "włącz ją okiem). Na YouTube: Scenariusz → „Zapisz .srt…” zapisze każdy język osobno "
                              "(„Odcinek.pl.srt”, „Odcinek.en.srt”); „Importuj .srt…” wczyta gotowe napisy."),
    ("Eksport", "{export} – eksport MP4 (H.264 + AAC). Program sam wybiera koder karty graficznej (NVENC, AMF, "
                "Quick Sync), a gdy ten zawiedzie – następny z listy. Rozdziały YouTube zapiszesz razem z filmem."),
    ("Słabszy komputer", "Gdy podgląd się zacina, zmniejsz jakość podglądu albo włącz pliki podglądowe (proxy) w "
                         "Ustawieniach → „Podgląd i sprzęt”. Eksport zawsze używa oryginałów."),
    ("Schemat skrótów", "Do wyboru są Base 1 i Base 2: menu Wideo → „Schemat skrótów” albo Ustawienia → „Tryb Wideo”. "
                        "„Edytuj skróty…” zmienia klawisze i zapisuje je jako własny schemat – program pokaże, gdy "
                        "skrót jest już zajęty. Pełna lista jest w zakładce obok."),
    ("Wygląd", "Ustawienia → „Wygląd”: motyw (Ciemny, Grafitowy, Jasny, Wysoki kontrast), kolor akcentu i wielkość "
               "czcionki – zmiana od razu, bez ponownego uruchamiania."),
]


def _step_text(text: str, scheme: Scheme) -> str:
    keys = {aid: display(k) or "—" for aid, k in scheme.resolved().items()}
    return tr(text).format(**{k: f"<b>{html.escape(v)}</b>" for k, v in keys.items()})


def first_steps_html(scheme: Scheme) -> str:
    items = "".join(f"<li><b>{html.escape(tr(t))}</b><br>{_step_text(body, scheme)}</li>" for t, body in FIRST_STEPS)
    return f"<h3>{tr('Pierwsze kroki w Trybie Wideo')}</h3><ol style='margin-left:-20px'>{items}</ol>"


def video_keys_html(scheme: Scheme) -> str:
    """Tabela akcji Trybu Wideo ze skrótami schematów wbudowanych i bieżącego (wyróżniony)."""
    schemes = builtin_schemes() + ([] if scheme.builtin else [scheme])
    resolved = {s.sid: s.resolved() for s in schemes}
    head = "".join(f"<th align='left' style='padding:3px 14px 3px 0'>{'▶ ' if s.sid == scheme.sid else ''}{html.escape(s.name)}</th>"
                   for s in schemes)
    rows = []
    for aid, (label, *_rest) in KEYS.items():
        cells = []
        for k in resolved:
            keys = display(resolved[k][aid])
            txt = html.escape(keys) if keys else "<span style='color:#888'>—</span>"
            cells.append(f"<td style='padding:3px 14px 3px 0'>{'<b>' + txt + '</b>' if k == scheme.sid else txt}</td>")
        rows.append(f"<tr><td style='padding:3px 14px 3px 0'>{html.escape(tr(label))}</td>{''.join(cells)}</tr>")
    return (f"<p>{tr('Schemat skrótów zmienisz w menu Wideo → „Schemat skrótów”.')}</p>"
            f"<table><tr><th align='left' style='padding:3px 14px 3px 0'>{tr('Akcja')}</th>{head}</tr>"
            f"{''.join(rows)}</table>")


def graphics_keys_html(rows: list[tuple[str, str]]) -> str:
    body = "".join(f"<tr><td style='padding:3px 14px 3px 0'><b>{html.escape(k)}</b></td><td>{html.escape(tr(v))}</td>"
                   f"</tr>" for k, v in rows)
    return f"<table>{body}</table>"


class HelpDialog(QDialog):
    """F1: zakładki Grafika / Tryb Wideo – skróty / Pierwsze kroki. ``page`` – zakładka startowa."""

    PAGES = ("graphics", "video", "start")

    def __init__(self, graphics_rows: list[tuple[str, str]], scheme: Scheme, page: str = "graphics", parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Pomoc"))
        self.resize(640, 620)
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        for title, body in ((tr("Skróty – Grafika"), graphics_keys_html(graphics_rows)),
                            (tr("Skróty – Tryb Wideo"), video_keys_html(scheme)),
                            (tr("Pierwsze kroki w Trybie Wideo"), first_steps_html(scheme))):
            view = QTextBrowser()
            view.setOpenExternalLinks(True)
            view.setHtml(body)
            self.tabs.addTab(view, title)
        self.tabs.setCurrentIndex(self.PAGES.index(page) if page in self.PAGES else 0)
        lay.addWidget(self.tabs, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


# ---------------------------------------------------------------- O programie
def license_path(name: str) -> Path | None:
    """``LICENSE`` / ``THIRD-PARTY-LICENSES.md``: folder instalacji, paczka PyInstallera albo katalog źródeł."""
    dirs = []
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent)
        if hasattr(sys, "_MEIPASS"):
            dirs.append(Path(sys._MEIPASS))
    dirs.append(Path(__file__).resolve().parents[2])
    for d in dirs:
        for n in (name, name + ".txt"):
            if (d / n).is_file():
                return d / n
    return None


def library_versions() -> list[tuple[str, str]]:
    """(biblioteka, wersja) – do okna „O programie”."""
    out = [("Python", sys.version.split()[0])]
    try:
        import PySide6
        from PySide6 import QtCore
        out.append(("Qt / PySide6", f"{QtCore.qVersion()} / {PySide6.__version__}"))
    except Exception:  # noqa: BLE001
        pass
    for mod, label in (("av", "PyAV"), ("numpy", "NumPy"), ("PIL", "Pillow")):
        try:
            m = __import__(mod)
            out.append((label, getattr(m, "__version__", "?")))
            if mod == "av":
                out.append(("FFmpeg", str(getattr(m, "ffmpeg_version_info", "?"))))
        except Exception:  # noqa: BLE001
            pass
    return out


class TextFileDialog(QDialog):
    def __init__(self, title: str, path: Path | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 640)
        lay = QVBoxLayout(self)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(path.read_text(encoding="utf-8", errors="replace") if path else
                          tr("Nie znaleziono pliku licencji.") + f"\n{SOURCE_URL}")
        lay.addWidget(view, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class AboutDialog(QDialog):
    def __init__(self, data_dir: str, logs_dir: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("O programie"))
        self.resize(560, 520)
        lay = QVBoxLayout(self)
        libs = "".join(f"<tr><td style='padding:1px 14px 1px 0'>{html.escape(n)}</td><td>{html.escape(v)}</td></tr>"
                       for n, v in library_versions())
        third = tr("Licencje bibliotek (m.in. Qt – LGPL, FFmpeg z x264/x265 – GPL) są w pliku THIRD-PARTY-LICENSES.md.")
        text = (f"<h2>{APP_NAME} {__version__}</h2>"
                f"<p>{tr('Desktopowe studio miniatur, grafik social media i montażu nagrań z gier.')}</p>"
                f"<p>{tr('Licencja: GNU GPL v3 lub nowsza. Program jest dostarczany bez żadnej gwarancji.')}<br>"
                f"{tr('Kod źródłowy')}: <a href='{SOURCE_URL}' style='color:#a48cff'>{SOURCE_URL}</a></p>"
                f"<p><b>{tr('Biblioteki')}</b></p><table>{libs}</table>"
                f"<p>{third}</p>"
                f"<p>{tr('Dane biblioteki')}: {html.escape(data_dir)}<br>{tr('Logi')}: {html.escape(logs_dir)}</p>")
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setOpenExternalLinks(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.label, 1)
        row = QHBoxLayout()
        self.license_btn = QPushButton(tr("Licencja GPL…"))
        set_tip(self.license_btn, "Licencja GPL…")
        self.license_btn.clicked.connect(lambda: TextFileDialog(tr("Licencja GPL"), license_path("LICENSE"),
                                                                self).exec())
        self.third_btn = QPushButton(tr("Licencje bibliotek…"))
        set_tip(self.third_btn, "Licencje bibliotek…")
        self.third_btn.clicked.connect(lambda: TextFileDialog(tr("Licencje bibliotek"),
                                                              license_path("THIRD-PARTY-LICENSES.md"), self).exec())
        row.addWidget(self.license_btn)
        row.addWidget(self.third_btn)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)
