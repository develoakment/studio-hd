# Etap 9 – Długie filmy YouTube

Najpierw przeczytaj `docs/etapy/00-KONTEKST.md`. Szacunek: ok. 2 tygodnie.
Wymaga: etapy 5–8 (pomiary mają sens dopiero z animacjami, przejściami i efektami w modelu).

## Cel

Program ma działać płynnie przy prawdziwym odcinku: surowe nagrania do 2 h, gotowy film ~20 min z setkami
cięć, 10+ ścieżek. Do tego sekwencje zagnieżdżone i rozdziały YouTube ze znaczników.

## Do potwierdzenia z użytkownikiem na początku

1. Sekwencje zagnieżdżone: czy potrzebne w v1? Typowe użycie: intro/outro jako osobna sekwencja wstawiana
   do każdego odcinka, albo zgrupowanie fragmentu z wieloma nakładkami. Propozycja: tak, z edycją przez
   dwuklik (otwiera zagnieżdżoną sekwencję w zakładce).
2. Rozdziały YouTube: z których znaczników? Propozycja: znaczniki z kolorem „rozdział” (nowy kolor/flaga) albo
   wszystkie, jeśli brak oznaczonych; wynik w oknie do skopiowania + zapis `.txt`.
3. Dostępne nagranie 2 h do testów? (obecne ma ~24,6 min – można sztucznie złożyć 5× w sekwencji).

## Stan wyjściowy

- Cofanie przez pełne migawki `seq.to_dict()` (deepcopy props) przy **każdej** edycji (`video/document.py`).
- Oś czasu rysowana ręcznie (`ui/video/timeline_view.py`, ~950 linii), miniatury z atlasu klatek kluczowych,
  fale z cache.
- `visible_at` przechodzi po wszystkich klipach wszystkich ścieżek co klatkę (`transform.py`).
- `RenderWorker`: „wygrywa najnowsze żądanie”; eksport w wątkach; `ReaderPool` max 16 otwartych plików.
- Znane pomiary (etap 0/3/4): dekodowanie 1080p60 ~14× czas rzeczywisty, skok ~72 ms, eksport NVENC
  szybką ścieżką ~300 kl/s, ze składaniem ~60 kl/s; klatka z maską i cieniem w ½ ~4–6 ms.

## Zakres

### A. Pomiary najpierw (`tools/bench_video.py`)
- Generator projektu testowego: sekwencja 20 min z 400 cięciami z 2-godzinnego źródła (lub 5× nagrania
  24 min), 10 ścieżek (nakładki, napisy z animacją, 3 audio), przejścia i efekty.
- Mierz: czas `to_dict` + `from_dict` (cofanie), czas edycji (split/move/trim) end-to-end z odświeżeniem osi,
  czas rysowania osi przy różnych powiększeniach, FPS podglądu przy odtwarzaniu w ½ i pełnej, czas skoku
  głowicy w losowe miejsca, czas otwarcia/zapisu projektu, eksport 20 min (kl/s, czy stały w czasie, pamięć).
- Wyniki zapisz w `docs/ETAP9-pomiary.md` (jak `ETAP0-wyniki.md`) i ustal cele z użytkownikiem.

### B. Prawdopodobne poprawki (zależnie od pomiarów)
- **Indeks czasu**: posortowane klipy na ścieżce + wyszukiwanie binarne w `visible_at`/`clips_at`/miksie
  (unieważniany przy zmianie dokumentu).
- **Cofanie różnicowe**: zamiast pełnych migawek – migawki tylko zmienionych ścieżek (porównanie per
  ścieżka przed/po; ścieżki niezmienione współdzielą słownik). Zachowaj API `edit/edit_merge/begin/commit`.
- **Oś czasu**: rysowanie tylko widocznych klipów, cache tła ścieżek w QPixmap per powiększenie, rzadziej
  odświeżane miniatury przy przewijaniu.
- **Eksport**: potok w 3 wątkach (dekodowanie → kompozycja → kodowanie) z kolejkami ograniczonymi; kompozycja
  równolegle dla 2 klatek, jeśli Qt pozwala (osobne QPainter/QImage na wątek – sprawdź bezpieczeństwo
  `ElementRenderer` i buforów). Odczyt z wyprzedzeniem dla kolejnych klipów (otwarcie pliku i seek przed
  cięciem).
- **Długie pliki**: `VideoReader` – seek po 2-godzinnym pliku; jeśli wolny, indeks klatek kluczowych w cache.
- Pamięć: limit buforów klatek przy 10 ścieżkach (dziś 12 klatek na czytnik × 16 czytników).
- Fallback z planu (FFmpeg `filter_complex`) **tylko** jeśli eksport 20 min trwa > 2× czasu filmu – raczej
  niepotrzebny.

### C. Sekwencje zagnieżdżone
- Klip ze `stream="sequence"`, `media=<uid sekwencji>`; `src_in/src_out` w czasie tej sekwencji.
- Kompozytor: render zagnieżdżonej sekwencji do bufora w rozmiarze klipu (rekurencja z limitem głębokości
  i wykrywaniem cykli przy wstawianiu); mikser: rekurencyjny miks.
- Akcje: „Zagnieźdź zaznaczone” (zamienia klipy na jeden klip sekwencji – jak „Group” w Camtasii),
  „Rozbij” (odwrotnie), wstawienie sekwencji z listy sekwencji na oś. Dwuklik → otwiera do edycji.
- Projekt: sekwencje już są listą w projekcie – odwołanie po uid; usuwanie sekwencji używanej – blokada z
  komunikatem.

### D. Rozdziały YouTube
- `video/chapters.py`: ze znaczników → lista „0:00 Intro / 3:12 Boss…”. Zasady YouTube: pierwszy rozdział
  0:00, min. 3 rozdziały, każdy ≥ 10 s – sprawdzaj i pokazuj ostrzeżenia. Format czasu: `M:SS`, od godziny
  `H:MM:SS`.
- Okno z podglądem tekstu, „Kopiuj” i „Zapisz .txt”; opcjonalnie dopisanie do opisu w eksporcie.

## Pliki

Nowe: `tools/bench_video.py`, `docs/ETAP9-pomiary.md`, `video/chapters.py`, `tests/test_video_long.py`.
Zmieniane (zależnie od pomiarów): `video/document.py`, `video/transform.py`, `video/edit.py`,
`video/compositor.py`, `video/export.py`, `video/decoder.py`, `ui/video/timeline_view.py`,
`ui/video/workspace.py`, `core/project.py`.

## Testy (minimum)

- Cofanie różnicowe: losowa seria 200 edycji + cofnij wszystko = stan początkowy; ponów = stan końcowy.
- Indeks czasu daje te same wyniki co pełne przejście (test porównawczy na losowych sekwencjach).
- Zagnieżdżanie/rozbijanie bez zmiany obrazu (render przed/po w kilku chwilach), wykrycie cyklu.
- Rozdziały: formaty czasu, walidacja reguł YouTube.
- Test wydajności (oznacz `@pytest.mark.slow`, pomijany domyślnie): edycja w sekwencji z 400 klipami < 50 ms.

## Prompt startowy dla nowego czatu

> Zaczynamy etap 9 Trybu Wideo w Studio-HD (gałąź `dev`). Przeczytaj
> `docs/etapy/00-KONTEKST.md` i `docs/etapy/ETAP-09-dlugie-filmy.md`, zadaj mi pytania z sekcji „Do
> potwierdzenia”, zacznij od pomiarów, potem realizuj etap. Na koniec commit i push na `dev`.
