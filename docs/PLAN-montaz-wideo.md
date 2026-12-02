# Studio-HD 2.0 – plan trybu „Wideo” (montaż)

Status: **plan po 2. rundzie pytań** · 2026-11-20 · gałąź `dev`

## 0. Wersje i gałęzie

| Gałąź | Wersja | Co to jest |
|---|---|---|
| `main` (tag `v1.0.0`) | 1.0.x | Obecny edytor grafik. Tylko poprawki błędów → 1.0.1, 1.0.2… |
| `dev` | 2.0.0.dev0 → 2.0.x | Tryb Wideo i dalszy rozwój |

Poprawka zrobiona w 1.0.x trafia też do gałęzi rozwojowej (merge `main` → `dev`).
Przy wydaniu 2.0.0: merge do `main`, tag `v2.0.0`.

## 1. Ustalenia

| Temat | Decyzja |
|---|---|
| Rodzaj filmów | Krótkie pionowe (Shorts/Rolki/TikTok) **i** długie YouTube – najpierw krótkie |
| Integracja | **Tryb Wideo w tej samej aplikacji**, ten sam projekt `.shd`, wspólna biblioteka, czcionki, style, kształty, filtry, formaty |
| Wzorce obsługi | **Camtasia Studio** (ulubiony) i **Wondershare Filmora 11** (obecnie używany) |
| Materiał | Nagrania gry z OBS: **MP4, 1080p, 60 fps**, kodek do wykrycia automatycznie |
| Długość | Surowe nagranie **do 2 h**, gotowy film na YouTube **ok. 20 min** |
| Facecam | Zwykle **w tym samym pliku** co gra (kadrowanie), czasem **osobny plik** (synchronizacja) |
| Audio źródłowe | Teraz 1 ścieżka (gra); później też **mikrofon i kamera** jako osobne ścieżki/pliki |
| Liczba ścieżek | Przy złożonym filmie **10+** ścieżek wideo/nakładek |
| Funkcje v1 | Cięcie + eksport MP4, **animacje elementów**, **audio**, **przejścia i efekty** |
| Szablony pionowe | **Kamerka u góry / gra na dole** oraz **napis u góry + gra na środku + napis na dole** |
| Highlighty | **Znaczniki skrótem klawiszowym w trakcie oglądania** |
| Dźwięki | Program ma **dołączony darmowy pakiet efektów dźwiękowych** (tylko licencja CC0) |
| Animowany tekst | **10 presetów** na start |
| Efekty | **Shake, flash, glitch, rozmycie, slow motion, freeze frame** |
| Napisy automatyczne | **Później** – ale już teraz w modelu: ścieżka oznaczona jako **„głos”** + eksport głosu/tekstu do pliku do tłumaczenia poza programem |
| Eksport | **1080p 60 fps**, H.264. Bez limitu rozmiaru domyślnie; limit w **Ustawieniach** + konwerter |
| Klatka → miniatura | Tak, w etapie 3 |
| Karty AMD/Intel, słabsze PC | Na koniec; architektura od razu na to gotowa (patrz 3.4) |
| FFmpeg | **Dołączony do instalatora** |
| Licencja | **Open source, GPL-3.0-or-later** (decyzja 2026-11-20 po etapie 0) – PyAV z PyPI bez zmian, dźwięki CC0 |
| Termin | Brak |

## 2. Co już mamy i da się wykorzystać

- Płótno `ArtboardScene` z elementami `TextItem`, `ImageItem`, `ShapeItem`, `StrokeItem`, `SectionItem`
  (właściwości w `props`, JSON, cofanie przez snapshoty) → **te same elementy będą nakładkami na wideo**
  i dostaną czas trwania i animację. Edycja nakładek **bezpośrednio na podglądzie** – jak w Camtasii.
- Kadrowanie treści w ramce (`ImageItem`) → kadrowanie facecamu i gry z jednego pliku.
- Sekcje z rolami + `reformat.py` → sekwencja 16:9 → wariant 9:16 według szablonu.
- Filtry nieniszczące (`filters.py`) → korekcja koloru klipów.
- Biblioteka assetów (SQLite) → nowe typy: **Wideo, Audio, Muzyka, Efekty dźwiękowe**.
- Okno postępu, raporty błędów, nadzorca procesu.
- Środowisko: PySide6 6.12, FFmpeg 9.0 (`h264_nvenc`, `h264_mf`), RTX 5060 Ti.
  `QtMultimedia` jest teraz wykluczony w `.spec` – wraca do buildu (odtwarzanie dźwięku).

## 3. Architektura

```
studio_hd/video/
  media.py        – PyAV: kodek, fps (wykrywanie VFR), ścieżki audio, czas trwania
  proxy.py        – lżejsze kopie podglądowe (opcjonalne, patrz 3.2), miniatury klatek, fale dźwięku
  decoder.py      – dekodowanie klatek (PyAV), cache, przewijanie
  timeline.py     – Sekwencja → Ścieżki → Klipy, znaczniki, zakresy, flaga ścieżki „głos”
  keyframes.py    – klatki kluczowe + krzywe, presety animacji
  compositor.py   – złożenie klatki w czasie t (wspólne dla podglądu i eksportu)
  audio.py        – miks, głośność/obwiednie, fade, ściszanie muzyki pod głosem, odtwarzanie
  encoders.py     – lista koderów z kolejnością zapasową (NVENC → AMF → QSV → Media Foundation)
  export.py       – render przez PyAV: dekodowanie → kompozytor Qt → koder (wątki)
  sync.py         – synchronizacja osobnego pliku (facecam/mikrofon) po dźwięku
  layouts.py      – szablony pionowe
ui/video/
  timeline_view.py, player.py, clip_inspector.py, media_bin.py, markers_panel.py, effects_tabs.py
```

### 3.1 Podgląd i eksport (zmienione po etapie 0 – patrz `docs/ETAP0-wyniki.md`)
- *Podgląd*: dekodowanie w wątku, jakość podglądu do wyboru (pełna / ½ / ¼), pomijanie klatek, gdy komputer
  nie nadąża; dźwięk jest „zegarem”, wideo dogania dźwięk.
- *Eksport*: **cały tor w Pythonie przez PyAV** (dekodowanie → złożenie w Qt → NVENC/AMF/QSV/Media Foundation),
  ten sam kompozytor co w podglądzie. NVENC robi 94–100 kl./s przy 1080×1920 60 fps z nakładkami.
  Dekodowanie, złożenie i kodowanie w osobnych wątkach (etap 3).
- *Nakładki*: **cache każdego elementu** – element renderowany raz, animacja to tylko transformacja i krycie.
- Hybryda z FFmpeg `filter_complex` tylko awaryjnie, jeśli etap 9 pokaże za wolny eksport długich filmów.

### 3.2 Pliki podglądowe (proxy) – opcjonalne, automatyczne
Proxy to lżejsza kopia nagrania używana **tylko do podglądu**; eksport zawsze bierze oryginał.
Przy Twoich nagraniach (MP4 1080p60) **nie są potrzebne** – potwierdzone w etapie 0 (dekodowanie 14× szybsze
niż czas rzeczywisty, skok do klatki ~72 ms). Implementacja proxy przesunięta do etapu 10. Program sam zaproponuje proxy tylko
gdy plik jest ciężki do dekodowania (4K, HEVC/AV1 10-bit, rzadkie klatki kluczowe → wolne przewijanie
po 2-godzinnym nagraniu) albo komputer jest słaby. Ustawienia: *Automatycznie / Zawsze / Nigdy*,
limit miejsca w cache (domyślnie 20 GB) i automatyczne sprzątanie najstarszych.

### 3.3 Projekt `.shd`
Obecny zip z obrazami + sekcja `sequences`. Pliki wideo **linkowane** (nie kopiowane – 2 h nagrania to kilka GB),
z oknem „Odszukaj brakujące pliki”; opcjonalnie *Plik → Spakuj projekt z mediami*.

### 3.4 Karty graficzne i słabsze komputery
Od pierwszego eksportu (etap 3) koder wybierany jest z listy w `encoders.py`, a podgląd ma ustawienie jakości.
Na początku: **NVENC** (Twoja karta) i **Media Foundation** (działa na każdym Windows, także AMD/Intel, wolniej).
Na końcu dochodzą tylko kolejne wpisy na liście (AMF dla AMD, QSV dla Intel) i testy – bez przebudowy.
Dlatego odłożenie tego na koniec **nie jest problematyczne**.

### 3.5 FFmpeg i licencje
FFmpeg jest **wewnątrz PyAV** (ok. 67 MB bibliotek) – osobny `ffmpeg.exe` niepotrzebny.
**Decyzja:** Studio-HD jest open source na licencji **GPL-3.0-or-later** (`LICENSE`), więc wheel PyAV z PyPI
(z libx264/libx265 na GPL) jest używany bez zmian. Lista licencji zależności: `THIRD-PARTY-LICENSES.md`
(instalowana razem z programem). Przy wydaniu trzeba podać, gdzie jest kod źródłowy (publiczne repozytorium). Pakiet dźwięków tylko CC0 (np. Kenney, Freesound CC0)
z listą źródeł.

### 3.6 Obsługa wzorowana na Camtasii i Filmorze
- Z **Filmory**: zakładki nad biblioteką – *Media, Audio, Tytuły, Przejścia, Efekty, Elementy* – i przeciąganie na oś;
  przejście przeciągane między klipy.
- Z **Camtasii**: edycja nakładek prosto na podglądzie, gotowe *animacje* (odpowiednik „Behaviors”) i *zoom na fragment*
  (odpowiednik „Zoom-n-Pan”) z prostokątem na podglądzie.
- Skróty: zestaw domyślny wzorowany na Filmorze (np. Spacja, Ctrl+B – podziel, I/O, M – znacznik, J/K/L),
  możliwość przełączenia na zestaw w stylu Camtasii. Pełna lista do potwierdzenia przy etapie 2.

## 4. Etapy

> Szczegółowe opisy etapów dla osobnych czatów są tylko lokalnie, poza repozytorium (`docs/etapy/` w `.gitignore`).

### Etap 0 – Test techniczny ✅ zrobiony 2026-11-20 (wyniki: `docs/ETAP0-wyniki.md`)
- PyAV vs. pipe z `ffmpeg.exe`: szybkość dekodowania i przewijania na Twoim 2-godzinnym nagraniu OBS.
- Pomiar złożenia klatki 1080×1920 z 10+ nakładkami w Qt.
- Licencja i rozmiar buildu LGPL + NVENC, test `h264_mf`.
- **Wynik:** decyzja PyAV/CLI, budżet wydajności, 10-sekundowy eksport próbny.
- **Potrzebne od Ciebie:** 1–2 przykładowe nagrania z OBS (mogą być krótkie fragmenty + jedno długie).

### Etap 1 – Media ✅ zrobiony 2026-11-20
- ✅ Import wideo/audio do biblioteki (Wideo, Audio, Muzyka, Efekty dźwiękowe), miniatury z czasem trwania,
  podgląd po najechaniu (pasek 10 klatek liczony w tle), podpowiedź z parametrami i ścieżkami audio.
  Wideo linkowane, audio ≤ 200 MB kopiowane; brakujący plik oznaczony + *Odszukaj plik…*.
- ✅ Analiza PyAV (`studio_hd/video/media.py`): wszystkie ścieżki audio z nazwami (MKV `title`, MP4 `name`),
  wykrywanie VFR (flaga – wyrównanie czasu w dekoderze w etapie 2), obrót z telefonu, BT.709/601.
- ✅ Cache po sygnaturze pliku: info, plakat, pasek klatek, fala dźwięku (`%APPDATA%\StudioHD\cache\media`).
  Fala 24-min. nagrania: 7,5 s pierwszy raz, potem natychmiast.
- ✅ `av` w zależnościach.
- ✅ Model (`studio_hd/video/timeline.py`): czas w tickach (1/705 600 000 s), pula mediów z linkowaniem
  (ścieżka bezwzględna + względna + sygnatura), Sekwencja → Ścieżki (wideo/nakładki/audio, flaga „głos”) → Klipy;
  wstawienie nagrania OBS tworzy klip obrazu + osobny klip dla każdej ścieżki audio ze wspólnym linkiem.
  Zapis w `.shd` (stare projekty bez wideo otwierają się bez zmian).
- ✅ Okno *Odszukaj brakujące pliki* (po otwarciu projektu i w menu Plik), szukanie w folderze po nazwie i zawartości.
- ✅ **Pakiet 14 efektów dźwiękowych CC0** – syntezowane przez `tools/make_sfx.py`, dodawane do biblioteki raz.
- Testy: `tests/test_video_media.py` (21).
- Do sprawdzenia przy pakowaniu (etap 11): PyAV w wersji z instalatora (hook PyInstallera istnieje).

### Etap 2 – Oś czasu i odtwarzacz ✅ zrobiony 2026-11-20
- ✅ Tryb Wideo w tym samym oknie i projekcie: przełącznik *Tryb Grafika / Tryb Wideo* (pasek, menu Widok),
  menu **Wideo**; w trybie Wideo akcje grafiki są ukryte (ich skróty nie kolidują). Dwuklik na wideo w bibliotece
  przełącza tryb i wstawia klip w miejscu głowicy; przeciąganie z biblioteki i z Eksploratora na oś czasu.
- ✅ Sekwencje: kilka w projekcie (np. odcinek 16:9 i Shorts 9:16), presety, ustawienia, automatyczne dopasowanie
  pierwszej sekwencji do pierwszego klipu (dla sekwencji ustawionej ręcznie – pytanie).
- ✅ Edycja (`video/edit.py`, `video/document.py`): podział, usuwanie, ripple delete, przesuwanie (także między
  ścieżkami), przycinanie krawędzi (Shift = ripple) i do głowicy, zamykanie luk, odłączanie dźwięku, wyłączanie klipu,
  przyciąganie (krawędzie, głowica, znaczniki, zakres), łączenie obraz+dźwięk. Cofanie: jedna zmiana = jeden wpis
  (przeciąganie liczy się od stanu sprzed chwytu).
- ✅ Oś czasu (`ui/video/timeline_view.py`): miniatury z klatek kluczowych (atlas w cache, ~7 s na 47 min),
  fale dźwięku, nagłówki (ukryj/wycisz/blokada/głos), linijka z timecode, zakres I/O, zaznaczanie ramką,
  Ctrl+kółko = zoom. 12 ścieżek / 1200 klipów: rysowanie ≤ 9 ms.
- ✅ **Znaczniki skrótem M w trakcie odtwarzania** (bez zatrzymywania), panel znaczników (nazwa, kolor, usuwanie),
  skok do następnego/poprzedniego.
- ✅ Odtwarzanie (`video/decoder.py`, `compositor.py`, `playback.py`): dekodowanie sekwencyjne (seek tylko przy skoku),
  wątek renderujący, dźwięk w osobnym wątku (QAudioSink) jako zegar – synchronizacja A/V; J/K/L, klatka po klatce,
  pełny ekran (Alt+Enter), jakość podglądu Pełna/½/¼. Pomiar na nagraniu OBS 1080p60: render 254 kl/s (pełna)
  / 640 kl/s (½), skok 65 ms, odtwarzanie równe 60 kl/s.
- ✅ Skróty: schemat Filmora (domyślny) i Camtasia (menu Wideo → Schemat skrótów).
- Testy: `test_video_edit.py` (13), `test_video_decoder.py` (6), `test_video_ui.py` (10); cały zestaw 120.
- Przesunięte: zwijanie/wysokość ścieżek i dźwięk przy przewijaniu (scrub audio) → etap 5.

### Etap 3 – Eksport MP4 1080p60 ✅ zrobiony 2026-11-20
- ✅ Eksporter (`video/export.py`): H.264 + AAC 192 kb/s 48 kHz w MP4 (`+faststart`), ten sam kompozytor co podgląd.
  Plik powstaje jako `.part.mp4` i dostaje nazwę dopiero po udanym końcu (anulowanie/błąd – plik znika).
- ✅ Koder z listy: NVENC → AMF → Quick Sync → x264 → Media Foundation; sprawdzany w tle po otwarciu projektu.
  Każdy koder dostaje NV12/YUV420 przeliczone macierzą BT.709 (NVENC przy BGRA liczył BT.601 – błąd do 22 poziomów).
  Media Foundation działa tylko poza głównym wątkiem Qt (COM MTA) – eksport zawsze w osobnym wątku.
- ✅ Szybka ścieżka: gdy jeden klip wypełnia kadr 1:1, klatka idzie z dekodera prosto do kodera (bez RGB).
  Prawdziwe nagranie 1080p60: NVENC ~300 kl/s (5× czas rzeczywisty), x264 ~180, Media Foundation ~200;
  ze składaniem ~60 kl/s. Dokładnie tyle klatek co w sekwencji, PSNR do źródła 42–47 dB.
- ✅ Okno eksportu (`ui/video/export_dialog.py`, Ctrl+E, przycisk *Eksportuj wideo* w górnym pasku): plik, zakres
  (cała sekwencja / I–O), rozdzielczość (jak sekwencja lub mniejsza – Shorts 1080×1920 → 720×1280), jakość
  (Wysoka/Standardowa/Mała), koder, limit rozmiaru, szacowany rozmiar; postęp z prędkością i czasem do końca,
  anulowanie, *Pokaż w folderze* / *Odtwórz film*.
- ✅ Zakres I/O zapisywany w projekcie (poza historią cofania, jak w Filmorze).
- ✅ *Zapisz klatkę jako PNG* (Ctrl+Alt+S), **„Wyślij klatkę do miniatury”** (Ctrl+Alt+T): klatka trafia do
  biblioteki jako tło i do artboardu w trybie Grafika.
- ✅ *Eksportuj głos do WAV*: ścieżki oznaczone ikoną mikrofonu → WAV 48 kHz (do tłumaczenia / napisów).
- ✅ *Ustawienia → Eksport wideo – limit rozmiaru* (domyślnie bez limitu); przy limicie koder pracuje
  na przepływności wyliczonej z długości filmu.
- Testy: `test_video_export.py` (10); cały zestaw 130.

> **MVP** po etapach 0–3: wycinasz fragment gry, kładziesz na oś, eksportujesz MP4.

### Etap 4 – Nakładki i układy pionowe ✅ zrobiony 2026-11-20
- ✅ Model klipu (`video/transform.py`): prostokąt w kadrze, obrót, kadr źródła, krycie, maska (prostokąt /
  zaokrąglona / elipsa), obrys, cień. Brak klucza = domyślnie, więc stare projekty się nie zmieniają.
  Klip bez zmian dalej idzie szybką ścieżką eksportu.
- ✅ Kompozytor rysuje w pikselach sekwencji i dekoduje tylko tyle pikseli, ile widać (kamerka z rogu 1080p
  nie potrzebuje pełnej klatki). Maska z wygładzoną krawędzią, cień rozmyty raz i trzymany w buforze.
- ✅ **Elementy Studio-HD jako klipy** (`video/elements.py`): napis (Ctrl+T, styl ostatnio użyty w Grafice),
  kształty z menu, obrazy, naklejki, zapisane elementy i style tekstu z biblioteki. Renderowane przez te same
  klasy co w trybie Grafika, także w wątku podglądu/eksportu. Obrazy elementów pakowane do `.shd`.
- ✅ **Edycja na podglądzie** (`ui/video/preview_edit.py`): klik zaznacza najwyższy klip, przeciąganie
  z przyciąganiem do krawędzi i środka kadru (Ctrl wyłącza), narożniki skalują (Shift – dowolnie), krawędzie
  zmieniają rozmiar, **Alt + uchwyt kadruje**, kółko nad ramką obraca (Shift – co 15°), dwuklik w napis
  przechodzi do edycji tekstu, Esc anuluje. Każde przeciągnięcie to jeden wpis cofania.
- ✅ **Panel Właściwości** (`ui/video/inspector.py`): tekst i styl napisu, kolor, środek X/Y, skala, obrót, krycie,
  *Dopasuj / Wypełnij / Na środek / Resetuj*, kadr w %, maska, obrys, cień. Kolejne zmiany tego samego pola
  łączą się w jeden wpis cofania.
- ✅ **Szablony pionowe** (`video/layouts.py`, menu Wideo → *Szablon pionowy (Shorts)…*): nowa sekwencja
  1080×1920 z bieżącej:
  1. *Kamerka u góry / gra na dole* – ten sam plik dwa razy; prostokąt kamerki zaznaczasz raz na klatce nagrania
     (*Zaznacz kamerkę w nagraniu…*), zapisany w medium. Wysokość kamerki 20–60%.
  2. *Napis u góry / gra na środku / napis na dole* – dwa napisy w wybranym stylu tekstu.
  Nakładki z sekwencji 16:9 przenoszone w miejsce gry; dźwięk, znaczniki i zakres I/O kopiowane.
- ✅ **Synchronizacja po dźwięku** (`video/sync.py`, Wideo → *Synchronizuj po dźwięku*): obwiednia uderzeń
  dźwięku obu nagrań, korelacja znormalizowana w oknie ±90 s, dokładność 1 ms. Wynik przyjmowany tylko przy
  wyraźnym, jednoznacznym szczycie (powtarzające się dźwięki gry nie dają fałszywego dopasowania); działa,
  gdy kamerka ruszyła przed grą lub po niej. Ręczna korekta: Alt+←/→ o klatkę, Alt+Shift+←/→ o 10 klatek.
- Naprawione przy okazji: migawki cofania współdzieliły słownik `props` z klipem (zmiana w miejscu nie trafiała
  do historii).
- Testy: `test_video_overlays.py` (16); cały zestaw 146.

### Etap 5 – Animacje ✅ zrobiony 2026-11-23
Ustalenia z początku etapu: lista 10 presetów zaakceptowana (wejście + wyjście, potrząśnięcie i neon „w trakcie”);
dźwięk przy zmianie prędkości zmienia wysokość jak taśma + opcja „Wycisz dźwięk” (time-stretch na później);
7 krzywych wystarcza; odwrócenie w v1 z ostrzeżeniem przy klipach > 60 s.
- ✅ **Model czasu klipu** (`video/timemap.py` – jedyne miejsce przeliczania czasu osi na czas pliku):
  `speed` 0,25–4×, długość na osi zapisana jawnie (`len`), żeby cięcia zostały na granicy klatek; **stopklatka**
  (`speed=0`, `hold`, źródło = 1 klatka); **odwrócenie** (`reverse`). `Clip.duration` = długość na osi.
  Podział, przycinanie (limit materiału z uwzględnieniem prędkości i odwrócenia), ripple, kompozytor, miks,
  miniatury i fala na osi, kamerka – wszystko przez `timemap`.
- ✅ **Prędkość** (panel Właściwości → *Prędkość*: 0,25× / 0,5× / 1× / 1,5× / 2× / 4× + pole, *Odwróć*,
  *Wycisz dźwięk*; menu kontekstowe klipu → *Prędkość ▸*): klip zachowuje początek, zmienia długość; gdy
  nachodziłby na następny – komunikat bez zmian. Dźwięk przepróbkowany liniowo (przy przyspieszaniu z
  wygładzeniem), ta sama energia. Klipy ze zmienioną prędkością mają na osi etykietę „0,5×” i zakreskowane tło.
- ✅ **Stopklatka** (Alt+F, oba schematy skrótów): dzieli klip w głowicy, wstawia 2 s tej klatki, reszta ścieżki
  i połączonego dźwięku odsuwa się (w stopklatce cisza); stopklatkę można dowolnie wydłużać.
- ✅ **Odwrócenie**: dekodowanie wstecz grupami od klatki kluczowej z osobnym buforem w rozdzielczości
  podglądu/eksportu (≤ 320 MB, ≤ 120 klatek) – bez seek przy każdej klatce. Ostrzeżenie przy klipach > 60 s.
- ✅ **Klatki kluczowe** (`video/keyframes.py`): `rect`, `rot`, `opacity`, `crop`, `volume` (model; UI głośności
  w etapie 6); czasy względem początku klipu; krzywe liniowa, ease in, ease out, ease in-out, sprężyna, odbicie,
  skok. Podział i przycięcie nie zmieniają obrazu (klatki mogą leżeć poza klipem, zostają tylko potrzebne).
  Panel: ◆ przy X/Y, obrocie, kryciu i kadrze + poprzednia/następna klatka; **auto-klucz** – gdy właściwość ma
  klatki, zmiana w panelu albo na podglądzie zapisuje klatkę w głowicy. Oś czasu: romby na klipie
  (przeciąganie = jeden wpis cofania, Delete usuwa, prawy przycisk → krzywa).
- ✅ **Animacje wejścia/wyjścia i 10 presetów** (`video/presets.py`, liczone proceduralnie przy renderze): pop,
  wjazd z boku, maszyna do pisania, słowo po słowie, podskok, zanikanie z rozmyciem, zoom z obrotem, odbicie
  (wejście i wyjście) oraz potrząśnięcie i neon (w trakcie). Maszyna do pisania / słowo po słowie: pełny napis
  rysowany raz, niewidoczne znaki wycinane (układ nie skacze). Rozmycie z 5 poziomów w buforze, neon z poświatą,
  pseudolos z czasu (podgląd = eksport). Trójkąty wejścia/wyjścia na klipie. Zakładka **Tytuły** – klik wstawia
  napis z animacją.
- ✅ **Zoom na fragment** (Alt+Z, przycisk w grupie Kadrowanie, menu klipu): prostokąt z proporcjami klipu na
  podglądzie, *Gotowe* (Enter) / *Anuluj* (Esc) → klatki kadru 0,5 s wjazd, 2 s trzymanie, 0,5 s powrót
  (ease in-out, skracane do końca klipu). Kadr dekodowany w pełnej potrzebnej rozdzielczości (2× na 1080p ostre).
- ✅ Szybka ścieżka eksportu pomija klipy z prędkością, odwróceniem, stopklatką, klatkami i animacją.
  Synchronizacja po dźwięku odrzuca klipy ze zmienioną prędkością (komunikat).
- Sprawdzone na nagraniu 1080p60 (~24,6 min): zoom 2×, napisy pop i maszyna do pisania, 0,5×, 2×, stopklatka,
  odwrócenie – podgląd ½ 2–9 ms, pełna klatka 3–12 ms; eksport 10 s (NVENC) = 600 klatek, dźwięk 10,005 s.
- Na później: time-stretch dźwięku (zachowanie wysokości), mieszanie klatek przy slow motion, podgląd presetu po
  najechaniu w liście.
- Testy: `test_video_animation.py` (17); cały zestaw 163.

### Etap 6 – Audio ✅ zrobiony 2026-11-23
Ustalenia z początku etapu: ściszanie muzyki przez nową flagę ścieżki „muzyka” + automatycznie dla klipów z
kategorii *Muzyka* (−12 dB, narastanie 0,2 s, powrót 0,6 s); normalizacja −14 LUFS i w eksporcie (domyślnie
włączona, ogranicznik −1 dBTP), i przyciskiem *Normalizuj klip*; odszumianie jednym pokrętłem *Siła* z
automatycznym profilem szumu; eksport głosu także do MP3 192 kb/s.
- ✅ **Miks** (`video/audiofx.py` + `AudioMixer` w `compositor.py`): głośność klipu w dB (−∞…+12), obwiednia
  (klatki `volume`, siatka 5 ms), wejście/wyjście równej mocy, panorama równej mocy, głośność ścieżki,
  mute / **solo** (mute ma pierwszeństwo). Miks liczony na bezwzględnej siatce próbek – podgląd (porcje 960)
  = eksport (porcje 1024), różnica < 1e-6.
- ✅ **Oś czasu**: wyższe ścieżki audio; w nagłówku wycisz / **S** (solo) / głos / **muzyka** (nuta) / blokada,
  suwak głośności ścieżki (Shift – pełne dB, dwuklik – 0 dB) i **wskaźnik poziomu** (szczyt + RMS z miksera,
  33 ms, opadanie). Na klipie: uchwyty wejścia/wyjścia w górnych rogach, linia głośności przeciągana w pionie,
  Ctrl+klik dodaje punkt obwiedni (romby jak w etapie 5, Delete usuwa), dwuklik linii – 0 dB.
- ✅ **Panel Właściwości → Dźwięk**: głośność (◆ klatki), panorama, wejście, wyjście, odszumianie, *Normalizuj
  klip* (stała korekta do −14 LUFS, z możliwością usunięcia), *Wycisz dźwięk*, *Odłącz od obrazu*. Klik na
  klip dźwięku połączonej pary edytuje tylko ten klip (zaznaczenie z „kotwicą”).
- ✅ **Odłączanie i łączenie** obrazu z dźwiękiem (menu Wideo, menu klipu); podział usuwa wyjście z lewej
  części i wejście z prawej.
- ✅ **Ściszanie muzyki pod głosem** (ducking): VAD w oknach 10 ms (RMS > −40 dBFS sumy ścieżek głosu),
  obwiednia z wyprzedzeniem narastania; działa tak samo od dowolnego miejsca (cache na sekwencję).
- ✅ **Normalizacja −14 LUFS** (BS.1770-4: filtr K, bramki −70/−10, zgodność z wartościami referencyjnymi
  ±0,01 LU); w eksporcie dwa przejścia: pomiar miksu, potem korekta + ogranicznik true-peak (×4) −1 dBTP.
  Okno eksportu: pole *Normalizuj głośność (−14 LUFS)* (zapamiętywane), w wyniku korekta.
- ✅ **Odszumianie** (bramkowanie widmowe STFT 1024/256, profil z najcichszych 0,5 s, wygładzanie 3×3, próg
  3 %): pełna siła liczona raz w tle (pasek postępu w panelu) do FLAC w cache mediów, pokrętło *Siła* miesza
  na żywo oryginał z odszumionym. Szum −21 dB, sinus bez zmian (test SNR).
- ✅ **Eksport głosu** do WAV albo **MP3 192 kb/s** (format zapamiętywany).
- Sprawdzone na nagraniu 1080p60 (~24,6 min, 1 ścieżka audio): głośność nagrania −48 LUFS (pomiar całości
  35 s); eksport 30 s 1080p60 z muzyką i normalizacją 7,1 s (NVENC, szybka ścieżka), plik −14,01 LUFS;
  odszumianie całej ścieżki 76 s (FLAC 71 MB); miks 10 ścieżek po 20 ms: bez efektów średnio 1,0 ms, z
  efektami średnio ~2 ms (95 % < 4,5 ms). Ducking na tym nagraniu ścisza muzykę prawie cały czas – to jedna
  ścieżka z dźwiękiem gry, nie osobny mikrofon (najpierw *Normalizuj klip*, bo nagranie jest ciche).
- Na później: odsłuch na żywo w trakcie przeciągania suwaków bez przerw przy > 10 ścieżkach z efektami,
  czułość VAD do ustawienia, kompresor / korektor głosu, odszumianie z ręcznie wskazanym fragmentem szumu.
- Testy: `test_video_audio.py` (21); cały zestaw 184.

### Etap 7 – Przejścia i efekty ✅ zrobiony 2026-11-24
Ustalenia z początku etapu: lista przejść z planu, domyślna długość 0,5 s; gdy za cięciem brakuje materiału –
stopklatka (długość filmu bez zmian); najpierw efekty klipu, warstwa korekcyjna później; filtry: jasność, kontrast,
nasycenie, ekspozycja, temperatura, odcień, cz-b, sepia, winieta, wyostrzenie, rozmycie + 8 presetów.
- ✅ **Przejścia** (`video/transitions.py`): przenikanie, przez czerń, przez biel, przesunięcie (4 kierunki), wipe
  (4 kierunki), zoom, rozmycie, whip (4 kierunki). Zapis `trans_in` na prawym klipie cięcia, okno wyśrodkowane
  na cięciu, długość ≤ krótszy klip. Brak materiału = stopklatka (`src_time(extend=True)`). Dwa odczyty z jednego
  pliku przez naprzemienne sloty czytników; `direct_frame` wyłączony w oknie. Dźwięk: przenikanie równej mocy.
  Operacje edycji (podział, usuwanie, przesuwanie, przycinanie, prędkość, stopklatka) usuwają przejście, gdy
  klipy przestają przylegać (`fix_transitions`, z cofaniem).
- ✅ **Efekty klipu** (`video/vfx.py`): potrząśnięcie, błysk (moment, czas, powtarzanie, kolor), glitch (rozjechane
  kanały + pasy), rozmycie; deterministyczne (ziarno z uid klipu), siła z klatkami kluczowymi (◆), kolejność na
  liście = kolejność działania, wyłączanie pola wyboru.
- ✅ **Kolor** (`video/vfilters.py`): filtry Grafiki na klatkach wideo – kanałowe złożone w jedną tablicę LUT
  Pillow, mieszające w macierz 3×4, winieta jako maska Multiply; zgodne z `core/filters` (średnia różnica
  < 2,5). Presety: Ciepły, Chłodny, Kino, Wyblakły, Żywy, Noc, Retro, Czarno-biały kontrast. Przyciemnienie klipu
  (`dim`).
- ✅ **Rozmyte tło**: szablon pionowy „Napis / gra / napis” ma pole *Rozmyte tło zamiast czarnych pasów*
  (domyślnie włączone; ścieżka „Tło” z powiększoną, rozmytą, przyciemnioną kopią); dla dowolnego klipu –
  *Rozmyte tło pod klipem* (menu Wideo, menu klipu, Właściwości → Wygląd).
- ✅ **Interfejs**: zakładki *Przejścia* (15 kafelków z miniaturą, domyślna długość) i *Efekty* (4 efekty + 8
  presetów koloru) – przeciąganie na cięcie / klip (podświetlenie celu) albo klik na zaznaczonym klipie. Na osi
  blok przejścia na cięciu: zaznaczenie, ciągnięcie krawędzi = długość, Delete usuwa, dwuklik / menu – ustawienia.
  Właściwości: grupy *Przejście*, *Efekty* (lista, parametry), *Kolor* (preset + 12 suwaków). Skrót
  **Ctrl+Shift+T** – domyślne przejście na cięciach zaznaczonego klipu albo najbliższym głowicy. Znaczek „fx” na
  klipie z efektami.
- Sprawdzone na nagraniu 1080p60: przenikanie i whip na dwóch cięciach, shake, flash, glitch, preset Kino na
  wszystkich klipach, Shorts z rozmytym tłem – klatki PNG obejrzane. Czas klatki w podglądzie ½: zwykły klip z Kino
  + shake ~8 ms, w przejściu (2 klipy + Kino) mediana ~15–20 ms (pojedyncze przebiegi do 30–40 ms przy obciążonym
  komputerze), Shorts z rozmytym tłem ~32 ms. Pełna klatka 1080p z Kino 45–50 ms, w przejściu 90–115 ms → eksport
  15 s z kolorem na każdym klipie trwa ~64 s (NVENC; bez koloru działa szybka ścieżka).
- Poprawki przy okazji: skala dekodowania zaokrąglana do 1/16 (animowana skala – shake, zoom – nie przebudowuje
  co klatkę skalera PyAV), szerokość dekodowania wielokrotnością 8 (swscale przy innych szerokościach nie był
  powtarzalny – podgląd ≠ eksport na krawędzi); filtry z macierzą ustawiają kanał alfa (bez tego obraz znikał).
- Na później: **warstwa korekcyjna** (efekt / kolor na całą ścieżkę nad klipami), szybszy kolor w eksporcie 1080p
  (np. macierz na YUV albo w wątkach), szybsze rozmyte tło w podglądzie, podgląd przejścia po najechaniu kafelka.
- Testy: `test_video_fx.py` (28); cały zestaw 212.

### Etap 8 – Highlighty i Shortsy seryjnie ✅ zrobiony 2026-11-24
Ustalenia z początku etapu: **H** = początek highlightu, drugie **H** = koniec (w trakcie odtwarzania, bez pauzy),
**Ctrl+H** = zakres I/O jako highlight, M zostaje znacznikiem punktowym; Short ze znacznika punktowego = 20 s przed
i 10 s po, ostrzeżenie powyżej 60 s (bez blokowania); pliki `<sekwencja> – <highlight>.mp4` we wspólnym folderze,
bez nadpisywania; Short to **kopia** klipów w chwili utworzenia (bez odświeżania po zmianie źródła).
- ✅ **Zakresy znaczników**: `"end"` w znaczniku (brak = punkt, stare projekty bez zmian), `"short"` (uid sekwencji
  z Shorta), `"done"`. `edit.add_range / set_marker_edge / move_marker / short_span / marker_span`. Ripple delete
  i „Zamknij lukę” na głównej ścieżce obrazu przesuwają znaczniki razem z materiałem (w usuniętym fragmencie – na
  miejsce cięcia, zakres się skraca).
- ✅ **Wycinanie** (`video/subseq.py`): `extract_range` – kopia sekwencji cięta w granicach zakresu operacją
  `edit.split` (czas źródła, prędkość, klatki kluczowe, animacje, przejścia w jednym miejscu), nowe uid i klucze
  połączeń, znaczniki z zakresu przesunięte. `short_from_marker` → `vertical_sequence`, nazwa i napis u góry =
  nazwa highlightu, `Sequence.origin` pamięta źródło i highlight.
- ✅ **Panel Znaczniki**: kolumny kolor / nazwa / początek / długość / notatka / Short, filtr „Tylko zakresy”,
  wielokrotne zaznaczenie, menu (Utwórz Shorta, Eksportuj zakres, Ustaw I/O z zakresu, kolor, Gotowe, usuń),
  dwuklik = skok + I/O. Na linijce osi highlight to kolorowy pasek z nazwą; krawędzie przeciągane, środek przesuwa
  cały zakres; po pierwszym H widać rosnący pasek.
- ✅ **Okno szablonu** z polami zakresu (korekta, ostrzeżenie > 60 s), „Napis u góry = nazwa highlightu” i przyciskiem
  „Utwórz dla wszystkich zaznaczonych”. Później: kilka zaznaczonych (lista albo Ctrl/Shift+klik na pasku nad osią)
  → „Utwórz” robi **jednego** Shorta – `subseq.concat_ranges` / `short_from_markers` sklejają je w kolejności na osi
  (nachodzące zakresy raz), nazwa „H1 + H2”, każdy highlight pamięta wspólnego Shorta; osobne Shorty – przycisk
  „Osobny Short z każdego”.
- ✅ **Eksport seryjny**: `export.export_many` (po kolei, „Pomiń bieżący” i „Anuluj wszystko”, raport ok / błąd /
  pominięty, `unique_path` dopisuje „ (2)”), okno `ui/video/batch_export_dialog.py` (lista sekwencji pionowych,
  folder, wzorzec nazwy, wspólny widżet ustawień `ExportSettings` wydzielony z okna eksportu).
- Poprawka przy okazji: `Sequence.to_dict` kopiował znaczniki płytko – zmiana znacznika w miejscu (nazwa, kolor)
  nie trafiała do historii cofania. Teraz głęboka kopia.
- Sprawdzone na nagraniu 1080p60 (24,6 min): 5 highlightów (15–40 s, jeden przez cięcie z przejściem), Shortsy
  z obu szablonów (napisy + rozmyte tło, kamerka), eksport seryjny NVENC z normalizacją – 5 plików 1080×1920,
  6,8–14,3 MB, liczba klatek zgodna co do klatki; pierwsze i ostatnie klatki obejrzane (napis = nazwa highlightu,
  czarna ostatnia klatka „Boss” = ściemnienie w samym nagraniu). Szybkość bez obciążenia: Short z rozmytym tłem
  ~39 kl/s (30 s filmu w 47 s), bez tła / z kamerką ~52–54 kl/s (render 8–16 ms/kl.; reszta to konwersja,
  koder i pomiar głośności).
- Na później: szybszy eksport rozmytego tła (rozmycie w mniejszej rozdzielczości), odświeżanie Shorta po zmianie
  źródła (sekwencje zagnieżdżone – etap 9), podgląd miniatur highlightów na liście.
- Testy: `test_video_highlights.py` (17); cały zestaw 229.

### Etap 9 – Długie filmy YouTube ✅ zrobiony 2026-11-24
Ustalenia z początku etapu: sekwencje zagnieżdżone **tak**, dwuklik otwiera je do edycji (sekwencje wybiera się
listą na pasku, więc zamiast zakładki jest przycisk „Wróć”); rozdziały ze znaczników z flagą **„rozdział”**, a gdy
żadnego nie ma – ze wszystkich znaczników, wynik w oknie z „Kopiuj” i „Zapisz .txt”; materiał 2 h złożony z Twoich
nagrań (4 pliki, 144 min; do pomiaru skoku 3 pliki złączone w jeden 112,8 min).
- ✅ **Pomiary** (`tools/bench_video.py`, wyniki przed/po w `docs/ETAP9-pomiary.md`): projekt 20 min, 400 cięć,
  10 ścieżek, 100 przejść, nakładki z animacją, 3 ścieżki audio. Wnioski: koszt edycji to pełne migawki, przycięcia
  podglądu to skoki czytnika na cięciach, eksport wolniejszy niż film i rosnąca pamięć; oś czasu i seek w 2-godzinnym
  pliku (72 ms jak w 24-minutowym) – bez zmian.
- ✅ **Cofanie różnicowe** (`video/snapshot.py` `StateCache`): migawki współdzielą słowniki niezmienionych klipów,
  `restore` zostawia niezmienione obiekty, `jcopy` zamiast `deepcopy`. `doc.edit` w modelu 16,9 → 1,1 ms, edycja z
  odświeżeniem 47–53 → 21–30 ms.
- ✅ **Indeks czasu i kopie dla wątków**: `snapshot.Freezer/freeze` – kopia zamrożona (ścieżki `frozen`,
  `TrackIndex`: bisect + maks. końców) dla podglądu, eksportu i miksu; kolejne kopie biorą gotowe obiekty klipów.
- ✅ **Podgląd bez przycięć na cięciach**: `decoder.Prefetcher` – 0,8 s przed cięciem drugi czytnik ustawia się w
  tle na pierwszej klatce nowego ujęcia, kompozytor podmienia go w chwili cięcia (gdy bieżący musiałby skakać albo
  dekodować > 0,3 s). Najdłuższa przerwa przy odtwarzaniu 351 → 46 ms.
- ✅ **Eksport**: potok 3 wątków (składanie → YUV → koder + dźwięk) i te same czytniki z wyprzedzeniem. Eksport 20-minutowego
  projektu 44,8 → 65,3 kl/s (0,75× → 1,09× czasu filmu, 26,8 → 18,4 min).
- ✅ **Pamięć**: `video/lru.py` – limit bajtów buforów (klatki 48 MB na czytnik, eksport 2 klatki, obrazy elementów,
  cienie), zamykanie czytników nieużywanych od 300 klatek, zwalnianie bufora „wstecz”. Pamięć przy eksporcie
  20 min: rosła do 3,6 GB → stała 1,3–1,8 GB (maks. 2,2 GB).
- ✅ **Sekwencje zagnieżdżone** (`video/nesting.py`): klip `stream="sequence"` (obraz) + połączony `"seqaudio"`
  (miks), `media` = uid sekwencji. Kompozytor renderuje ją do przezroczystego bufora (rekurencja, ochrona przed
  cyklem, głębokość ≤ 8), mikser – miksery potomne. „Zagnieźdź zaznaczone” (z połączonymi; obraz i dźwięk bez zmian –
  test), „Rozbij sekwencję” (kopie klipów z użytego fragmentu; ostrzeżenie, gdy klip sekwencji miał własne
  ustawienia), „Wstaw sekwencję” (podmenu, bez cykli), dwuklik / „Otwórz” i „Wróć”. Usunięcie sekwencji użytej
  jako zagnieżdżona – blokada z komunikatem. Na osi: turkusowy klip z nazwą sekwencji.
- ✅ **Rozdziały YouTube** (`video/chapters.py`, okno `ui/video/chapters_dialog.py`): **Ctrl+M** „Dodaj rozdział”
  (niebieska chorągiewka na linijce; na istniejącym znaczniku – oznacza go), przełącznik w menu panelu Znaczniki.
  Lista `M:SS` / `H:MM:SS`, „0:00 Intro” dopisywane, gdy pierwszy rozdział jest później niż w 1. sekundzie;
  ostrzeżenia: pierwszy od 0:00, co najmniej 3, każdy ≥ 10 s. Opcja „Tylko zakres I/O” i pole w oknie eksportu
  „Zapisz rozdziały YouTube (.txt) obok filmu” (czasy względem początku eksportowanego zakresu).
- Poprawka przy okazji: `_qimage_array` zwracał widok bufora QImage, gdy wiersze nie miały wyrównania – po
  zwolnieniu obrazu tablica wskazywała zwolnioną pamięć (błąd widoczny dopiero przy zagnieżdżaniu). Teraz kopia.
- Sprawdzone na prawdziwym nagraniu: nagranie 1080p60 (24,6 min) pocięte na 6 ujęć z przeskokami (do 280 s), napis,
  przejście, 5 rozdziałów. Zagnieżdżenie 3 ujęć z napisem i rozbicie z powrotem – obraz w 7 chwilach (½ i pełna
  rozdzielczość) i dźwięk identyczne co do próbki; rozdziały „0:00 Start … 1:30 Ucieczka” bez ostrzeżeń.
  Odtwarzanie przez cięcie: najdłuższa klatka 52 → 9 ms (cięcie wewnątrz sekwencji zagnieżdżonej) i 79 → 7 ms
  (zwykłe cięcie). Eksport 50 s z sekwencją zagnieżdżoną i przejściem: 3000 klatek, 194 kl/s, klatki obejrzane.
  Zrzuty osi (klip sekwencji, chorągiewki rozdziałów) i okna rozdziałów obejrzane. Pomiary 20-minutowego projektu
  na 4 nagraniach (144 min) – `docs/ETAP9-pomiary.md`. Smoke wykrył dwa błędy, poprawione: sekwencja zagnieżdżona
  w podglądzie ½ była skalowana dwa razy (lekko rozmyta) i czytniki nie były przygotowywane dla cięć wewnątrz
  sekwencji zagnieżdżonej.
- Na później: rozdziały dopisywane do opisu przy publikacji (etap API YouTube – poza planem), miniatury klatek w
  klipie sekwencji na osi, równoległe składanie 2 klatek w eksporcie (dziś render 13 ms ogranicza do ~75 kl/s).
- Testy: `test_video_long.py` (19 + 1 wydajnościowy `slow`); cały zestaw 247.

### Etap 10 – Inne karty graficzne i słabsze PC ✅ zrobiony 2026-11-24
Ustalenia z początku etapu: **brak dostępu** do komputera z AMD/Intel – AMF i QSV są zaimplementowane, ale
niesprawdzone na sprzęcie (napisane w README; do sprawdzenia `tools/encoder_check.py` u znajomego); proxy jak w
planie (*Automatycznie / Zawsze / Nigdy*, cache 20 GB, sprzątanie najstarszych) w **960×540**; ostrzeżenie o słabym
sprzęcie **jednorazowe** przy pierwszym otwarciu Trybu Wideo + wynik oceny w Ustawieniach.
- ✅ **Kodery** (`video/export.py`): opcje AMF/QSV przejrzane z opcjami koderów FFmpeg w PyAV 19 (libavcodec 63):
  AMF `usage=transcoding`, `profile=high`, `quality=quality`, `rc` cqp/vbr_peak (+`bufsize`); QSV `profile=high`,
  `global_quality` (ICQ, `look_ahead=0`) albo VBR; wszystkie kodery – GOP 2 s (`g`). B-klatek AMF nie wymuszamy
  (starsze Radeony nie mają ich w H.264). **Koder zapasowy**: `export_with_fallback` – gdy koder automatyczny albo
  niesprawdzony zawiedzie (`EncoderError` z `add_stream`/kodowania), eksport zaczyna się od nowa na następnym z listy,
  okno eksportu pokazuje komunikat („Koder AMD AMF nie zadziałał… – eksport zaczął się od nowa z koderem x264”).
  Stan koderów w `encoders.json` (dane programu): udany = sprawdzony, zawodny – pomijany w wyborze automatycznym
  (do „Oceń ponownie”). Eksport seryjny też korzysta z zapasowego.
- ✅ **`tools/encoder_check.py`**: system (procesor, rdzenie, RAM, karty z `EnumDisplayDevices`), próba każdego
  kodera, 5 s eksportu (próbka 1080p60 generowana albo `--media`), kl/s, MB/s i PSNR Y do źródła, raport .txt + .json.
  Na tym komputerze: NVENC 264 kl/s / 34,5 dB, x264 175 kl/s / 38,0 dB, Media Foundation 188 kl/s / 39,8 dB (próbka z
  szumem – celowo trudna), AMF/QSV „niedostępny”.
- ✅ **Ocena sprzętu** (`video/hwcheck.py`, `HwCheckJob` w `ui/video/proxy_jobs.py`): w tle ok. 1,5 s po otwarciu
  Trybu Wideo, raz (wynik `video/hwcheck` w ustawieniach): dekodowanie 2 s próbki 1080p60 H.264 z konwersją do
  podglądu ½, złożenie 30 klatek w ½ (nagranie + kamerka z zaokrągleniem + napis), rdzenie, RAM, kodery. Ocena
  Szybki / Wystarczający / Słaby (zapas ×1,4 / ×0,8 nad 60 kl/s; < 4 rdzenie lub < 8 GB RAM obniża „Szybki”). Słaby –
  podgląd ¼, proxy dla zwykłych nagrań 1080p i **jeden** komunikat bez żargonu. Ustawienia: wynik i „Oceń ponownie”.
  Ten komputer: 1022 kl/s dekodowania, 9,2 ms składania → Szybki; pomiar trwa ok. 4,4 s.
- ✅ **Proxy** (`video/proxy.py`, `ProxyJobs` w `ui/video/proxy_jobs.py`): H.264 960×540 (NVENC/AMF/QSV, zapasowo x264
  ultrafast), GOP 1 s, bez B-klatek i bez dźwięku, czasy klatek przepisane z oryginału (VFR też). Plik w
  `cache/proxy/<sygnatura>_960x540_g1_v1.mp4` – **nie** w projekcie; `MediaRef.proxy/proxy_info` tylko w pamięci,
  po otwarciu projektu `attach_existing`. Kompozytor: `use_proxy` (podgląd) – klucz czytnika z tagiem „proxy”,
  dekodowanie najwyżej w rozmiarze proxy; eksport i zapis klatki zawsze oryginał. Automatycznie: 4K, HEVC/AV1
  10-bit, klatki kluczowe rzadziej niż co 5 s (`keyframe_interval` – same pakiety, pierwsze 20 s, cache w
  `gop.json`), słaby komputer. Znaczek na klipie „proxy 45%” / „proxy”, menu klipu „Utwórz plik podglądowy”,
  komunikaty na pasku stanu, anulowanie przy zamknięciu. Ustawienia: tryb, limit (GB), zajęte miejsce, „Wyczyść cache”
  (najpierw zamyka czytniki podglądu – `Player.reset_readers`, Windows nie usuwa otwartych plików). Sprzątanie LRU po
  czasie ostatniego użycia (`touch` przy przypięciu) po każdym nowym proxy i zmianie ustawień.
- Sprawdzone na prawdziwym nagraniu (1080p60, 24,6 min): proxy w **61 s** (24× szybciej niż film, NVENC), **126 MB**;
  te same klatki w tych samych chwilach (średnia różnica 1,9–2,0 poziomu w 5 miejscach, obejrzane). Skok w pliku:
  oryginał 62 ms (maks. 113), proxy 6,5 ms (maks. 9); render podglądu z przewijaniem po 4 ujęciach: ½ – 62 → 8 ms,
  pełna – 59 → 11 ms; odtwarzanie przez cięcie: maks. klatka 12 → 4 ms. **Eksport Media Foundation 30 s**: 1800 klatek,
  205 kl/s, 15 MB, klatki obejrzane. Zrzuty osi (znaczek „proxy”) i Ustawień obejrzane.
- Niesprawdzone: AMF i QSV na prawdziwej karcie AMD/Intel; proxy dla prawdziwych plików 4K/HEVC 10-bit (brak takich
  nagrań – logika decyzji ma testy na `MediaInfo`); ocena na naprawdę słabym komputerze.
- Testy: `test_video_proxy.py` (11); cały zestaw 258.

### Etap 11 – Pakowanie, jakość i wydanie 2.0.0 ✅ zrobiony na `dev` 2026-11-24 (merge do `main`, tag i publikacja – czekają na zgodę)
Ustalenia z początku etapu: repo **publiczne przy wydaniu** (link do źródeł w „O programie” i README), instalator w
**GitHub Releases bez podpisu** (z `SHA256SUMS.txt`), LICENSE na `main` przez merge (tag `v1.0.0` bez zmian), sekcja 5
(napisy, SRT, 4K, GIF) poza 2.0.0, import SRT zostaje w planie „na później”.
- ✅ Build (`packaging/studio_hd.spec`): poprawiony błąd w `EXCLUDES` (komentarz połykał `QtDataVisualization`), PyAV
  (`collect_submodules("av")` + hook z `av.libs`, 65 MB), `QtMultimedia` z wtyczką `windowsmediaplugin`, licencje w paczce.
  Wycięte nieużywane: `opengl32sw.dll` (20 MB), backend FFmpeg Qt Multimedia z własnymi bibliotekami FFmpeg Qt (20 MB),
  tłumaczenia Qt poza PL/EN. Katalog programu 208 MB (1.0: 162 MB, przed odchudzeniem 254 MB), **instalator 60,9 MB**
  (1.0: 47,6 MB).
- ✅ Dwa błędy wersji spakowanej znalezione selftestem: (1) w procesie z `QApplication` sprzętowy MFT NVIDII przez Media
  Foundation odrzuca tryb jakości (EINVAL) – eksport `h264_mf` ponawia się wtedy programowym koderem Microsoftu
  (`ExportJob.hw`, `encoder_options(..., hw)`, `_try_encoder` też próbuje obu); (2) po użyciu Media Foundation
  zamykanie interpretera przez PyInstaller kończyło się 0xC0000005 (nadzorca pokazałby okno awarii przy zwykłym
  zamknięciu) – `launch._exit` w wersji spakowanej kończy proces `os._exit` po zamknięciu logów. Oba odtworzone
  minimalnym exe (bez Qt – OK, z Qt – błąd) i sprawdzone na buildzie.
- ✅ `--selftest DIR [koder,…]` (`video/selftest.py`): grafika jak w 1.0 + próbka MP4 z PyAV → sekwencja 640×360 z dwoma
  ujęciami, przenikaniem i napisem → klatka w połowie przejścia (sprawdzenie koloru) → eksport 2 s każdym wskazanym
  koderem (60 klatek, dźwięk, wybrany koder ≠ zapasowy) → zapis/odczyt `.shd` → wyjście dźwięku `QAudioSink`. Wynik
  `selftest.txt`, kod 0/1, dane programu w `DIR/data`. `build.ps1` uruchamia go na zbudowanym exe, czyści stare
  instalatory i zapisuje `SHA256SUMS.txt`. Na buildzie: NVENC, Media Foundation, x264 – po 60 klatek, dźwięk OK.
- ✅ Tłumaczenia jako test (`tests/test_i18n.py`): AST wszystkich `tr("…")`, tabele tłumaczone w locie (TIPS, KEYS,
  efekty, przejścia, presety, formaty, filtry, role, krzywe…), `{…}` zgodne w PL i EN, format `en.json`, oraz
  przechwytywanie `tr` w działającym oknie (Grafika, Tryb Wideo z klipem, okna eksportu, rozdziałów, ustawień, pomocy) –
  znalazł 8 starych braków (np. „Importuj czcionki…”, „Jak w Filmorze”, ukryte akcje z końcową spacją).
- ✅ Pomoc F1 (`ui/help_dialog.py`): zakładki *Skróty – Grafika*, *Skróty – Tryb Wideo* (Filmora i Camtasia obok siebie,
  bieżący wyróżniony), *Pierwsze kroki w Trybie Wideo* (10 kroków ze skrótami bieżącego schematu); w Trybie Wideo F1
  otwiera zakładkę wideo; *Pomoc → Pierwsze kroki w Trybie Wideo*. „O programie”: wersja, GPL, link do źródeł
  (`studio_hd.SOURCE_URL`), wersje Pythona/Qt/PyAV/FFmpeg/NumPy/Pillow, przyciski z pełnym tekstem `LICENSE` i
  `THIRD-PARTY-LICENSES.md` (szukane w folderze instalacji, paczce i źródłach).
- ✅ Raport błędu: `diag.note("video", …)` dopisuje do `state.json` wersje PyAV/FFmpeg, karty, wynik oceny sprzętu, tryb
  proxy, schemat skrótów, ostatni eksport (koder, wynik) i ostatnią zmianę na osi (historia cofania); `build_report` ma
  sekcję *Tryb Wideo* ze stanem koderów z `encoders.json` (bez importu modułów wideo – działa w nadzorcy).
- ✅ `THIRD-PARTY-LICENSES.md` (konfiguracja FFmpeg z wheela, GPL przez x264/x265, Qt Multimedia, OpenSSL, SQLite,
  libffi, runtime MSVC, czcionki, link do źródeł), README (Tryb Wideo, wymagania sprzętowe, selftest, build, licencja),
  `CHANGELOG.md`, wersja **2.0.0** w czterech plikach, adresy repo w `pyproject.toml` i instalatorze.
- ✅ Smoke na prawdziwym nagraniu (1080p60): render ½ 111 ms, eksport 5 s NVENC i Media Foundation – po 300 klatek
  z dźwiękiem, klatka obejrzana.
- Niesprawdzone: instalacja na **czystym Windows** (Windows Sandbox nie jest włączony na tym komputerze – gotowy skrypt
  `packaging/sandbox_test.ps1`: instalacja bez pytań + selftest w Sandboksie; dalej ręcznie: Tryb Wideo, import MP4,
  odtwarzanie z dźwiękiem, eksport, zapis/odczyt projektu), instalacja instalatora na tym komputerze (sprawdzony
  katalog `build/dist`, który instalator kopiuje), AMF/QSV (bez raportu `encoder_check.py` z karty AMD/Intel).
- Testy: `test_i18n.py` (6), `test_selftest.py` (4), `test_diagnostics.py` (+1); cały zestaw 269.
- Do wydania (za zgodą): merge `main` → `dev` (na `main` nic nowego od `v1.0.0`), merge `dev` → `main`, tag `v2.0.0`,
  upublicznienie repo, GitHub Release z `Studio-HD-Setup-2.0.0.exe` i `SHA256SUMS.txt`.

**Szacunek łączny (etapy 0–11): ok. 22–24 tygodnie pracy** jednej osoby – przybliżenie.

## 5. Na później (po 2.0)

- **Automatyczne napisy** (Whisper offline na GPU) – rozpoznawane **tylko z ścieżki oznaczonej jako „głos”**
  (np. dwa nagrania: gra + sam głos). Edycja napisów, style karaoke.
- ~~**Eksport napisów/tekstu do pliku** (SRT / VTT / TXT) do przetłumaczenia poza programem – bez wbudowanego
  tłumacza.~~ **Zmienione decyzją z 2026-12-02** (etapy 29–30): rozpoznawanie mowy lokalnie (Whisper, etap 29),
  tłumaczenie **Whisper → angielski** (offline) i **przez czat z AI** (program kopiuje napisy z poleceniem do
  schowka, użytkownik wkleja odpowiedź z Claude.ai / ChatGPT / DeepL – nowa ścieżka z tymi samymi czasami). Klucz API
  Claude'a w programie – później (polecenie i parser odpowiedzi z `video/translate.py` są do tego gotowe).
  ✅ Etap 30 zrobiony 2026-12-02 (2.3.0 w przygotowaniu): Whisper EN / „oba”, okno „Tłumacz z AI”, filtr ścieżki w
  Scenariuszu, `.srt` per język, import `.srt` (z dopasowaniem do ścieżki); 13 nowych testów
  (`tests/test_video_translate.py`), pełny zestaw 596 (594 + 2 pominięte).
- ~~Import przetłumaczonego SRT z powrotem jako napisy~~ – ✅ etap 30 (Scenariusz → „Importuj .srt…”).
- ✅ **Etap 31 zrobiony 2026-12-02 (modele mowy w instalatorze, wydanie 2.3.0)**: strona „Rozpoznawanie mowy (napisy
  z głosu)” w Inno Setup – 6 modeli + pakiet NVIDIA (tylko przy wykrytej karcie) z opisem, domyślnie turbo z NVIDIA /
  small bez (nic, gdy model już jest), pobieranie z SHA-256 do `%LOCALAPPDATA%\StudioHD\models` z `.ok` w formacie
  programu, błąd sieci nie przerywa instalacji, `/MODELS=` przy cichej instalacji, pytanie przy odinstalowaniu
  (domyślnie Nie). `packaging/stt_models.iss` generowany z manifestu (`tools/stt_models_iss.py`); 6 nowych testów
  (`tests/test_packaging_stt.py`).
- 1440p/4K, GIF/WebM, nagrywanie ekranu w programie – tylko jeśli zechcesz.

## 6. Ryzyka

| Ryzyko | Co z tym robimy |
|---|---|
| Wydajność Pythona przy 60 fps i 10+ ścieżkach | Jakość podglądu, opcjonalne proxy, ciężka praca w FFmpeg; test w etapie 0 |
| Nagrania VFR → rozjazd obrazu i dźwięku | Wykrywanie w ffprobe, stały fps, `aresample` w eksporcie |
| Przewijanie po 2-godzinnym pliku | Pomiar w etapie 0; proxy tylko gdy potrzebne |
| Synchronizacja osobnego facecamu/mikrofonu | Dopasowanie po dźwięku + ręczna korekta |
| Filtry numpy wolne w eksporcie | Odpowiedniki FFmpeg (`eq`, `colorbalance`, `curves`, `vignette`) |
| Licencje (program publiczny) | GPL-3.0-or-later, `THIRD-PARTY-LICENSES.md`, dźwięki tylko CC0, publiczne repozytorium ze źródłami |
| Rozmiar instalatora | Wynik etapu 11: katalog +46 MB (208 vs 162 MB), instalator 60,9 MB (1.0: 47,6 MB) |

## 7. Otwarte pytania

1. ~~Nazwa gałęzi~~ – rozstrzygnięte 2026-11-23: „develoakment” to organizacja na GitHubie; repo `develoakment/studio-hd` (prywatne do wydania 2.0.0, potem publiczne – decyzja 2026-11-24), gałąź rozwojowa `dev`.
2. ~~Import przetłumaczonego SRT~~ – rozstrzygnięte 2026-11-24: zostaje w planie „na później” (poza 2.0.0).
3. Lista 10 presetów tekstu z etapu 5 – coś zmienić?
4. Skróty: domyślnie jak w Filmorze, z przełącznikiem na Camtasię – OK?
5. ~~Licencja~~ – rozstrzygnięte: GPL-3.0-or-later.
6. Nagranie z kamerką (facecam) do testów szablonu pionowego – gdy będzie dostępne.
