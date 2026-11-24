# Etap 9 – pomiary długiego filmu

Data: 2026-11-24 · gałąź `dev` · skrypt: `tools/bench_video.py` · sprzęt jak w `ETAP0-wyniki.md` (RTX 5060 Ti,
Python 3.13, PySide6 6.12, PyAV 19).

## Projekt testowy

Materiał: 4 Twoje nagrania z OBS (`C:/Users/hdabe/Videos/2026-11-1*.mp4`), razem **144 min** 1080p60. Do pomiaru
skoku w jednym długim pliku złożyłem 3 nagrania w jeden plik **112,8 min** (remux bez rekompresji, 5,7 GB).

Sekwencja generowana przez `build_project` (20 min, 1080p60):

| Element | Ile |
|---|---|
| Ścieżki | 10 (V1 gra, V2 kamerka PIP, 5 nakładek, 3 audio) |
| Klipy razem / na V1 | 1185 / 400 cięć (źródło po kolei z przeskokami) |
| Przejścia | 100 (co 4. cięcie) |
| Efekty | kolor, shake, zoom na części klipów |
| Nakładki | 60 / 40 / 30 / 20 / 20 elementów (napisy z animacją wejścia) |
| Audio | głos (A1), muzyka WAV z duckingiem (A2), 80 efektów (A3) |
| Znaczniki | 30 punktów + 10 highlightów |
| JSON sekwencji | 493 KB (plik projektu 55 KB po kompresji) |

Uruchomienie:

```
python -u tools/bench_video.py --media "C:/Users/hdabe/Videos/2026-11-1*.mp4" --only undo,model,io --json a.json
python -u tools/bench_video.py --media "..." --only render,edits,paint,player --long long2h.mp4 --json b.json
python -u tools/bench_video.py --media "..." --only export --export film.mp4 --json c.json
```

## Wyniki: przed → po

Mediany (ms), w nawiasie p90 / maks., gdy ważne.

### Model i cofanie

| Pomiar | Przed | Po | Co zmieniło |
|---|---|---|---|
| Migawka sekwencji (`to_dict`) | 6,7 | 2,1 | `jcopy` zamiast `deepcopy` |
| Odtworzenie (`from_dict`) | 6,4 | 2,3 | j.w. |
| Porównanie migawek | 6,3 | 2,4 | j.w. |
| `doc.edit` (sam model, split) | **16,9** | **1,1** | `StateCache`: niezmienione klipy współdzielą słownik |
| Cofnij (sam model) | 7,4 | 0,7 | `restore` zostawia niezmienione obiekty klipów |
| `layers_at` (10 ścieżek) | 0,47 | 0,43 | indeks czasu w kopii zamrożonej (bisect) |
| Miks 20 ms dźwięku | 1,15 (maks. 86) | 1,2 (maks. 81) | maks. = otwarcie/seek czytnika audio |
| Zapis / odczyt projektu | 34 / 20 | 26 / 9 | |

### Edycja end-to-end (z odświeżeniem osi, podglądu i Właściwości)

| Operacja | Przed | Po |
|---|---|---|
| Podział (split) | 46 (p90 51) | 30 (p90 41) |
| Przesunięcie | 47 (p90 52) | 21 (p90 24) |
| Przycięcie | 51 (p90 55) | 22 (p90 25) |
| Usuń i zamknij lukę | 53 (p90 67) | 26 (p90 32) |
| Cofnij | 41 (p90 42) | 29 (p90 37) |
| Krok przeciągania (ruch myszy) | 38 | 22 |

Cel z planu – edycja na 400 klipach < 50 ms – spełniony z zapasem (test `slow`: model + kopia dla podglądu).

### Oś czasu (rysowanie całego widżetu)

| Powiększenie | Przed | Po |
|---|---|---|
| Cały film | 5,4 | 5,3 |
| 40 px/s | 5,6 | 5,5 |
| 200 px/s | 3,7 | 3,4 |
| Maksymalne | 4,4 | 3,0 |

Rysowane są już tylko widoczne klipy (od etapu 2) – **bez zmian**, nie ma potrzeby cache tła w QPixmap.

### Render klatki i skok głowicy

| Pomiar | ½ (960×540) | pełna (1080p) |
|---|---|---|
| Sam film | 3,4 | 5,1 |
| 5 nakładek z animacją | 13,1 | 15,2 |
| Przejście | 5,0 | 6,8 |
| Skok w losowe miejsce + render | 86 (p90 231) | 86 (p90 222) |

Skok w pliku:

| Plik | Mediana | p90 | Maks. |
|---|---|---|---|
| 24,6 min | 71,7 | 98 | 119 |
| **112,8 min** | 71,7 | 122 | 133 |

Seek w 2-godzinnym pliku kosztuje tyle samo co w krótkim (MP4 ma indeks próbek) – **indeks klatek kluczowych
niepotrzebny**. p90 skoku z renderem (~230 ms) to dekodowanie od klatki kluczowej (OBS: co ~4,17 s).

### Odtwarzanie (6 s od 1:55 – fragment z nakładkami, cięciami i przejściem; dźwięk wyłączony)

| Jakość | Przed | Po |
|---|---|---|
| ½ | 53,6 kl/s, najdłuższa przerwa **339 ms** | 56,5 kl/s, najdłuższa przerwa **57 ms** |
| pełna | 51,5 kl/s, najdłuższa przerwa **351 ms** | 54,7 kl/s, najdłuższa przerwa **46 ms** |

Przyczyna przycięć: na każdym cięciu w tym samym nagraniu czytnik skakał (seek + dekodowanie od klatki
kluczowej, do ~340 ms). Teraz `Prefetcher` przygotowuje w tle drugi czytnik 0,8 s przed cięciem, a kompozytor
podmienia go w chwili cięcia (także w sekwencjach zagnieżdżonych). Na prawdziwym nagraniu, klatka po
klatce w tempie 60 kl/s: najdłuższa klatka na cięciu 79 → 7 ms. Średnie kl/s ogranicza render nakładek (13–15 ms) – przy samym filmie podgląd
trzyma 60.

### Eksport 20 min (NVENC, 1080p60, normalizacja wyłączona)

| Pomiar | Przed | Po |
|---|---|---|
| Szybkość | 44,8 kl/s (**0,75×** czasu filmu) | **65,3 kl/s (1,09×)** |
| Czas eksportu 20 min | 26,8 min | **18,4 min** |
| Kl/s w kolejnych minutach | 36–54 | 58–79 (bez spadku w czasie) |
| Pamięć (RSS) | rośnie do **3,6 GB** | 1,3–1,8 GB, maks. 2,2 GB, bez wzrostu |
| Klatki szybką ścieżką (bez składania) | 23 238 z 71 993 | bez zmian |
| Czas na klatkę: składanie / YUV / koder / dźwięk | 13,1 / 6,6 / 0,7 / 1,9 ms – **po kolei** | 14,2 / 4,7 / 2,8 / 2,6 ms – **równolegle** |
| Plik | 734 MB | 734 MB |

Przed: wszystko w jednym wątku, czas klatki = suma etapów (~22 ms). Po: potok – składanie, konwersja i koder
działają jednocześnie, czas klatki ≈ najwolniejszy etap (składanie z nakładkami). Pamięć rosła, bo pula trzymała
do 16 otwartych czytników (każdy: dekoder z wątkami + 12 klatek 1080p ≈ 100 MB) – teraz czytniki nieużywane od
300 klatek są zamykane, a bufory mają limit bajtów (eksport: 2 klatki na czytnik).

Cel z planu (eksport nie wolniejszy niż 2× czas filmu, bez FFmpeg `filter_complex`) – spełniony z zapasem; film
z samymi cięciami idzie szybką ścieżką ~300 kl/s jak dotąd.

## Co zrobiono (część B planu)

| Pomysł z planu | Decyzja |
|---|---|
| Indeks czasu | ✅ `TrackIndex` (posortowane starty + maks. końców, bisect) w kopiach zamrożonych – podgląd, eksport, miks |
| Cofanie różnicowe | ✅ `StateCache` – współdzielone słowniki niezmienionych klipów, API `edit/edit_merge/begin/commit` bez zmian |
| Oś czasu | bez zmian – już rysuje tylko widoczne klipy (3–6 ms) |
| Eksport | ✅ potok 3 wątków (składanie → YUV → koder + dźwięk) i czytniki przygotowane przed cięciem |
| Seek w długich plikach | bez zmian – 2 h = 24 min (72 ms) |
| Limit pamięci | ✅ LRU z limitem bajtów (klatki 48 MB/czytnik, eksport 2 klatki, elementy, cienie), zamykanie czytników nieużywanych od 300 klatek |
| FFmpeg `filter_complex` | niepotrzebny |
