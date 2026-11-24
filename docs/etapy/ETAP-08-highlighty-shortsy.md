# Etap 8 – Highlighty i Shortsy seryjnie

Najpierw przeczytaj `docs/etapy/00-KONTEKST.md`. Szacunek: ok. 1,5 tygodnia.
Wymaga: etapy 2–4 (znaczniki, eksport, szablony pionowe). Korzysta z 5–7, jeśli są (animowane napisy,
rozmyte tło), ale nie jest od nich zależny.

## Cel

Oglądasz 2-godzinne nagranie, w trakcie zaznaczasz ciekawe momenty (M) albo zakresy, potem jednym
kliknięciem robisz z zakresu Shorta 9:16 według szablonu i eksportujesz wiele Shortsów naraz.

## Do potwierdzenia z użytkownikiem na początku

1. Jak zaznaczać zakres w trakcie oglądania? Propozycja: **M** – znacznik punktowy (jak teraz),
   **Shift+M przytrzymane**/drugie naciśnięcie… prościej: **H** = „początek highlightu” i drugie **H** =
   „koniec” (w trakcie odtwarzania, bez pauzy); I/O + „Zapisz zakres jako highlight” (Ctrl+H) dla precyzji.
   Sprawdź kolizje w `keymap.py` (Shift+M to „następny znacznik”).
2. Znacznik punktowy → Short: domyślny zakres wokół znacznika (np. 20 s przed, 10 s po)? Długość
   domyślna Shorta (YouTube: do 60 s / 3 min – propozycja: ostrzeżenie > 60 s).
3. Nazwy plików przy eksporcie seryjnym: `<nazwa sekwencji> – <nazwa highlightu>.mp4` w wybranym folderze?
4. Czy Short ma się **odświeżać** po zmianie montażu źródła (sekwencja zagnieżdżona – etap 9), czy wystarczy
   kopia klipów w chwili utworzenia (prościej, przewidywalnie)? Propozycja: kopia.

## Stan wyjściowy

- Znaczniki: `seq.markers = [{"uid","time","name","color","note"}]`, `edit.add_marker/remove_marker/
  update_marker`, panel `ui/video/markers_panel.py` (lista, nazwa, kolor, usuwanie), skrót M w trakcie
  odtwarzania, następny/poprzedni znacznik.
- Zakres I/O w sekwencji (`in_point/out_point`), eksport zakresu.
- `layouts.vertical_sequence(src, pool, template, …)` – robi Shorta z **całej** sekwencji.
  `workspace.make_vertical()` – okno `VerticalDialog` i dodanie sekwencji do projektu.
- `export.export_sequence(ExportJob)` – jedno zadanie; `ui/video/export_dialog.py` – okno jednego eksportu.

## Zakres

### A. Model zakresów
- Znacznik dostaje opcjonalny `"end"` (ticki) → zakres. Zgodność wstecz: brak `end` = punkt.
  Pola dodatkowe: `"short": uid_sekwencji` (gdy z zakresu powstał Short), `"done": bool`.
- `edit.py`: `add_range(seq, start, end, …)`, aktualizacja `update_marker` o `end`, przesuwanie zakresów
  przy ripple delete (dziś znaczniki zostają na miejscu przy usuwaniu z luką? – sprawdź `delete(ripple=True)`
  i ustal spójnie: znaczniki za usuniętym fragmentem przesuwają się razem z materiałem).

### B. Wycinanie podsekwencji
- `video/subseq.py` (albo w `layouts.py`): `extract_range(seq, start, end) -> Sequence` – kopie klipów
  przycięte do zakresu (wszystkie ścieżki, z zachowaniem linków – nowe uid i linki), przesunięte do 0,
  znaczniki z zakresu, właściwości wizualne i klatki kluczowe przycięte (etap 5: przesunięcie `kf`).
  Użyj tej samej logiki co `split` (dwa cięcia), żeby nie dublować przeliczeń czasu źródła.
- „Utwórz Shorta z zakresu” = `vertical_sequence(extract_range(...), …)`; nazwa = nazwa highlightu.
  Okno `VerticalDialog` z dodatkowym polem „Zakres” (początek/koniec do korekty) i przyciskiem
  „Utwórz dla wszystkich zaznaczonych” (jeden szablon dla wielu zakresów; napis u góry = nazwa highlightu).

### C. Panel highlightów
- Rozbudowa `markers_panel.py`: kolumny – kolor, nazwa, początek, długość, notatka, „Short” (ikona, gdy
  utworzony); filtr „tylko zakresy”; wielokrotne zaznaczenie; menu: Utwórz Shorta, Eksportuj zakres,
  Ustaw I/O z zakresu, Usuń. Dwuklik – skok głowicy i zaznaczenie I/O.
- Na linijce osi czasu zakres jako kolorowy pasek (dziś znaczniki są punktami – `timeline_view.py`),
  krawędzie przeciągane.

### D. Eksport seryjny
- `export.py`: kolejka zadań `export_many(jobs, progress, cancel)` – po kolei (koder sprzętowy i tak jest
  jeden), postęp „Short 3 z 7 – 45%”, anulowanie bieżącego i całości, raport na końcu (udane/nieudane
  z powodem). Pliki: wspólny folder + wzorzec nazwy, bez nadpisywania (dopisz „ (2)”).
- Okno: „Eksportuj Shortsy…” – lista sekwencji pionowych z zaznaczeniem, wspólne ustawienia jakości (jak w
  `export_dialog.py` – wydziel wspólny widżet ustawień zamiast kopiować kod).
- Szybciej: Short z kopii klipów źródła 1080p → kompozycja 1080×1920 zawsze (szybka ścieżka nie zadziała) –
  NVENC robi ~95 kl/s (etap 0), czyli 60 s Shorta ≈ 40 s eksportu.

## Pliki

Nowe: `video/subseq.py`, `ui/video/batch_export_dialog.py`, `tests/test_video_highlights.py`.
Zmieniane: `video/edit.py`, `video/export.py`, `video/layouts.py`, `ui/video/markers_panel.py`,
`ui/video/timeline_view.py`, `ui/video/layout_dialog.py`, `ui/video/export_dialog.py`, `ui/video/workspace.py`,
`ui/video/keymap.py`, `ui/tips.py`, `i18n/en.json`.

## Testy (minimum)

- `extract_range`: klip przecinający granice zakresu przycięty poprawnie (klatka w 0 nowej = klatka w start
  źródła), linki audio/wideo zachowane i nowe, znaczniki z zakresu przesunięte.
- Zakres zapisany/odczytany w projekcie; stary projekt bez `end` się wczytuje.
- Skrót highlightu w trakcie odtwarzania (symulacja), ripple delete przesuwa zakresy.
- Short z zakresu: rozmiar 1080×1920, długość = długość zakresu, napis = nazwa highlightu.
- Eksport seryjny 3 krótkich sekwencji – 3 pliki, poprawne długości; anulowanie w połowie drugiego – pierwszy
  zostaje, częściowy plik usunięty, trzeci nie powstaje; kolizja nazw.

## Sprawdzenie na prawdziwym nagraniu

Na 24-minutowym nagraniu 5 highlightów w różnych miejscach, Shortsy z obu szablonów, eksport seryjny
(czas, rozmiary plików), obejrzyj pierwszą i ostatnią klatkę każdego pliku.

## Prompt startowy dla nowego czatu

> Zaczynamy etap 8 Trybu Wideo w Studio-HD (gałąź `dev`). Przeczytaj
> `docs/etapy/00-KONTEKST.md` i `docs/etapy/ETAP-08-highlighty-shortsy.md`, zadaj mi pytania z sekcji „Do
> potwierdzenia”, potem realizuj etap. Na koniec commit i push na `dev`.
