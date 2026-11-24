# Etap 7 – Przejścia i efekty

Najpierw przeczytaj `docs/etapy/00-KONTEKST.md`. Szacunek: ok. 2 tygodnie.
Wymaga: etap 5 (klatki kluczowe – parametry efektów animowane, `timemap` – czas źródła na przejściach).

## Cel

Przejścia między klipami przeciągane na cięcie (Filmora), efekty klipu: **shake, flash, glitch, rozmycie**,
rozmyte tło w szablonach pionowych, filtry kolorów z trybu Grafika na klipach wideo + presety kolorystyczne.

## Do potwierdzenia z użytkownikiem na początku

1. Lista przejść v1 (plan): przenikanie, przez czerń, przez biel, przesunięcie (4 kierunki), wipe
   (4 kierunki), zoom, rozmycie, whip (szybkie przesunięcie z rozmyciem). Domyślna długość 0,5 s?
2. Gdy klip nie ma zapasu materiału za cięciem (np. koniec nagrania) – Filmora wydłuża ostatnią klatkę,
   Camtasia skraca klipy. Propozycja: stopklatka brakującej części (bez zmiany długości filmu).
3. Efekty jako właściwość klipu (lista w panelu) czy też jako **klip efektu na ścieżce nad** (działa na
   wszystko pod spodem – „warstwa dopasowania”)? Propozycja: najpierw efekty klipu, warstwa dopasowania jako
   drugi krok tego etapu, jeśli starczy czasu.
4. Które filtry z trybu Grafika mają działać na wideo (muszą być szybkie): jasność, kontrast, nasycenie,
   ekspozycja, temperatura, odcień, czarno-biały, sepia, winieta, wyostrzenie, rozmycie? Presety
   kolorystyczne – ok. 8 (ciepły, chłodny, kino, wyblakły, żywy, noc, retro, czarno-biały kontrast)?

## Stan wyjściowy

- `compositor.visible_at(seq, t)` zwraca **jeden** klip na ścieżkę – przejście potrzebuje dwóch.
- Filtry Grafiki: `studio_hd/core/filters.py` – działają na `PIL.Image` (`apply_filters(img, filters)`,
  `FilterDef`, `Param`, `default_filter`) – **za wolne na 60 fps** (PIL + konwersje HSV w numpy na 1080p to
  dziesiątki ms). Panel filtrów Grafiki: `ui/filters_panel.py`.
- Szablony pionowe (`video/layouts.py`): pasy nad i pod grą są czarne (szablon „napisy”).
- Klatka wideo w kompozytorze: numpy `arr` (BGRA) → `QImage` → `drawImage` (`_draw_video`).

## Zakres

### A. Przejścia – model i kompozytor
- Zapis na ścieżce: `Track.transitions = [{"uid", "at": ticki_cięcia, "kind", "dur", "params"}]` – albo
  w klipie prawym: `props["trans_in"]`. Propozycja: **w klipie prawym** (przesuwa się z klipem, podział/usunięcie
  łatwe do obsłużenia); przejście istnieje tylko, gdy lewy klip kończy się dokładnie na `start` prawego.
- Przejście wyśrodkowane na cięciu: okno `[cut − d/2, cut + d/2]`. W oknie lewy klip pokazuje źródło **za**
  `src_out` (zapas), prawy – **przed** `src_in`. `timemap.src_time` musi pozwalać wyjść poza [src_in, src_out)
  w tym oknie; brak materiału → stopklatka skrajnej klatki.
- `visible_at` → dla ścieżki z aktywnym przejściem zwraca obie strony + postęp `p ∈ [0,1]`; `_draw_clip`
  rysuje obie z maską/kryciem/przesunięciem zależnie od rodzaju. Każdy rodzaj = funkcja
  `(painter, img_a, img_b, p, rect)` w `video/transitions.py`; najprościej: każdą stronę wyrenderować do
  bufora ARGB w rozmiarze ścieżki (to samo, co robi maska w `_draw_video`) i złożyć.
- Audio: w oknie przejścia automatyczne przenikanie dźwięku połączonych klipów (równa moc).
- `edit.py`: przy podziale/usuwaniu/przesuwaniu klipu usuń przejście, które przestało mieć sens; przycinanie
  ogranicza długość przejścia do połowy krótszego klipu.
- Eksport: klatki w oknie przejścia nie idą szybką ścieżką.

### B. Efekty klipu
- `props["fx"] = [{"kind": "shake", "amount": 0.5, ...}, ...]` – kolejność = kolejność stosowania; parametry
  mogą mieć klatki kluczowe (`props["kf"]["fx.0.amount"]`).
- **Shake**: przesunięcie/obrót z szumu deterministycznego (seed = uid klipu + czas) – nie przetwarza
  pikseli, tylko transformację. **Flash**: biała (lub kolorowa) warstwa z kryciem w czasie (krótki impuls).
  **Glitch**: przesunięcie pasków poziomych + rozdzielenie kanałów RGB (numpy na klatce w rozdzielczości
  renderu, kilka ms). **Rozmycie**: szybkie – pomniejszenie ×1/4–1/8, rozmycie, powiększenie
  (`QImage.scaled` z wygładzaniem albo box blur w numpy na małym obrazie).
- Efekty pikselowe działają na klatce **w rozdzielczości renderu** (podgląd ½ → tanio), nie na źródle 1080p.

### C. Filtry kolorów na wideo
- Szybka ścieżka: jasność/kontrast/nasycenie/ekspozycja/temperatura/odcień/sepia/cz-b złożone w **jedną
  macierz 3×4** i zastosowane jednym `np.dot`/einsum na BGRA (albo LUT 3×256 dla krzywych na kanał);
  winieta – przeliczona raz maska dla rozmiaru; wyostrzenie – unsharp na małym jądrze.
- Zachowaj zgodność wyglądu z filtrami Grafiki (te same nazwy i zakresy parametrów, `FilterDef` jako
  źródło opisu), ale implementacja wideo osobno w `video/vfilters.py`. Test porównujący wynik z
  `core/filters.py` na małym obrazku (tolerancja kilku poziomów).
- Presety kolorystyczne = gotowe listy filtrów.

### D. Rozmyte tło w szablonach pionowych
- Opcja w oknie szablonu pionowego (i w panelu dla klipu): pod klipem gry ten sam klip w trybie „wypełnij”
  (cover) z rozmyciem i przyciemnieniem – zamiast czarnych pasów. W `layouts.vertical_sequence` dodaj
  ścieżkę „Tło” z kopią klipu i `props["fx"]=[{"kind":"blur","amount":...}]`, `props["dim"]`.

### E. Interfejs
- Zakładki biblioteki jak w Filmorze: **Przejścia** i **Efekty** – siatka kafelków z animowaną miniaturką
  (lub statyczną ikoną na start), przeciąganie na oś: przejście na cięcie (podświetlenie cięcia pod kursorem),
  efekt na klip. Sprawdź, jak panel biblioteki (`ui/asset_browser.py`) i `workspace.insert_asset` obsługują
  przeciąganie – przejścia/efekty to nie assety, użyj własnego typu MIME.
- Na osi: przejście jako półprzezroczysty blok na cięciu (przeciąganie krawędzi = długość, Delete usuwa,
  dwuklik → właściwości). Efekty: małe znaczki „fx” na klipie.
- Panel Właściwości: grupa „Efekty” (lista z kolejnością, włącz/wyłącz, parametry), grupa „Kolor”
  (filtry + presety), dla przejścia – rodzaj, długość, kierunek.
- Skróty: „Dodaj domyślne przejście” (Filmora: Ctrl+T zajęte przez napis – wybierz inny, np. Ctrl+Shift+T;
  sprawdź kolizje w `keymap.py`).

## Pliki

Nowe: `video/transitions.py`, `video/vfx.py` (shake/flash/glitch/blur), `video/vfilters.py`,
`ui/video/fx_browser.py`, `tests/test_video_fx.py`.
Zmieniane: `video/compositor.py`, `video/transform.py` (`visible_at`, `is_identity`), `video/edit.py`,
`video/timemap.py`, `video/layouts.py`, `ui/video/timeline_view.py`, `ui/video/inspector.py`,
`ui/video/workspace.py`, `ui/video/layout_dialog.py`, `ui/video/keymap.py`, `ui/tips.py`, `i18n/en.json`.

## Testy (minimum)

- Przenikanie w połowie = średnia obu klipów (dwa jednolite kolory); przez czerń w połowie = czerń.
- Przejście bez zapasu materiału → stopklatka (brak czarnej klatki); długość filmu bez zmian.
- Podział/usunięcie klipu z przejściem – brak „wiszących” przejść; cofanie przywraca.
- Każde przejście i efekt renderuje się w p=0, 0,5, 1 bez błędu; shake deterministyczny (dwa rendery tej
  samej chwili identyczne – podgląd = eksport).
- `vfilters` vs `core.filters` – zgodność na próbce; czas filtra na 960×540 < 4 ms.
- Szablon pionowy z rozmytym tłem: brak czarnych pikseli w pasach.
- UI: przeciągnięcie przejścia na cięcie (symulacja dropu), podpowiedzi.

## Sprawdzenie na prawdziwym nagraniu

Dwa cięcia z przenikaniem i whip, shake 1 s, flash, glitch, preset koloru „kino”, Shorts z rozmytym tłem;
PNG klatek w środku przejść, czas klatki z 2 klipami + filtrem (cel podglądu ½: < 20 ms), eksport 15 s.

## Pułapki

- Dwa dekodowania naraz z **tego samego pliku** (przejście w obrębie jednego nagrania po cięciu) – `ReaderPool`
  ma klucz `(media, track.uid)`; dwa klipy z tej samej ścieżki i pliku dostaną ten sam czytnik i będą się
  przewijać tam i z powrotem → klucz czytnika musi rozróżniać stronę przejścia (np. `(media, track.uid, "b")`).
- Glitch i shake z `random` bez seeda = różny podgląd i eksport.

## Prompt startowy dla nowego czatu

> Zaczynamy etap 7 Trybu Wideo w Studio-HD (gałąź `dev`). Przeczytaj
> `docs/etapy/00-KONTEKST.md` i `docs/etapy/ETAP-07-przejscia-efekty.md`, zadaj mi pytania z sekcji „Do
> potwierdzenia”, potem realizuj etap. Na koniec commit i push na `dev`.
