# Etap 0 – wyniki testu technicznego

Data: 2026-11-20 · gałąź `development/studio-hd` · skrypty: `spikes/stage0/`

## Materiał testowy

Twoje nagrania z OBS z folderu Wideo (4 pliki, 25–47 min, 1,1–2,2 GB). Ustawienia OBS: tryb *Simple*, NVENC,
jakość *Small*, format *Hybrid MP4*, 1 ścieżka audio.

| Parametr | Wartość |
|---|---|
| Wideo | H.264 High, 1920×1080, **60 fps stałe** (CFR), yuv420p, BT.709, ~6 Mb/s |
| Audio | AAC LC, 48 kHz, stereo, ~200 kb/s |
| Klatki kluczowe | co **~4,17 s** (250 klatek) |

## Wyniki

Sprzęt: RTX 5060 Ti, Python 3.13, PySide6 6.12, PyAV 19.0.2 (FFmpeg 9.0.2).

### Dekodowanie (`bench_decode.py`, 600 klatek od 10. minuty)

| Sposób | kl./s |
|---|---|
| PyAV, programowo, samo dekodowanie | **2376** |
| PyAV, programowo + konwersja do RGB | **843** |
| PyAV, 1 wątek + RGB | 346 |
| PyAV, sprzętowo CUDA + RGB | 449 |
| PyAV, sprzętowo D3D11VA + RGB | 422 |
| `ffmpeg.exe` przez pipe + RGB | 228 |

**Przewijanie do dokładnej klatki** (20 losowych miejsc w 47-min. pliku): mediana **72 ms**, p90 107 ms, maks. 114 ms.

### Złożenie klatki 1080×1920 – szablon „kamerka u góry / gra na dole” (`bench_composite.py`)

| Wariant | 12 nakładek | 30 nakładek |
|---|---|---|
| Same kadry wideo | 2,5 ms | 2,5 ms |
| + nakładki statyczne (jeden obraz) | 2,8 ms | 2,8 ms |
| + nakładki rysowane od nowa co klatkę | 24 ms | 45 ms |
| + nakładki animowane, rysowane od nowa | 25 ms | 48 ms |
| **+ nakładki animowane, cache każdego elementu** | **3,7 ms** | **5,1 ms** |

Budżet przy 60 fps: 16,7 ms na klatkę. Nakładki to teksty z obrysami, cieniem i poświatą oraz kształty z gradientem.

### Eksport próbny 10 s Shorta 1080×1920 60 fps + AAC (`export_sample.py`)

Cały proces w jednym wątku: dekodowanie → złożenie w Qt z 4 animowanymi nakładkami („pop”) → kodowanie.

| Koder | kl./s | vs czas rzeczywisty | Rozmiar 10 s |
|---|---|---|---|
| **h264_nvenc** (NVIDIA, wejście BGRA) | **94–100** | **1,6×** | 7,1 MB (CQ 21) |
| h264_mf (Media Foundation – każdy Windows) | 47 | 0,8× | 3,3 MB (jakość do dostrojenia) |
| libx264 (tylko porównanie – GPL) | 49 | 0,8× | 3,6 MB |

Pliki są poprawne: 600 klatek, 60 fps, 10,0 s, BT.709, AAC. Klatka kontrolna: tekst z wyróżnieniem `[MOMENT]`,
obrys, poświata gwiazdy – wyglądają jak w edytorze grafik. Przykłady leżą lokalnie w `spikes/stage0/out/`
(poza gitem).

**Szacunek czasu eksportu (NVENC):** Short 60 s ≈ 40 s; film YouTube 20 min 1080p60 ≈ 12–13 min w jednym wątku,
cel po rozdzieleniu dekodowania/złożenia/kodowania na wątki: ok. 6–7 min.

## Wnioski i zmiany w planie

1. **PyAV zamiast `ffmpeg.exe`** – jest 3,7× szybszy niż pipe i ma własny FFmpeg 9 w środku.
   Nie trzeba dołączać osobnego `ffmpeg.exe`/`ffprobe`. Instalator rośnie o ok. 67 MB bibliotek (przed kompresją).
2. **Proxy dla Twoich nagrań są niepotrzebne.** 1080p60 H.264 dekoduje się 14× szybciej niż czas rzeczywisty.
   Proxy zostają tylko jako opcja dla 4K/HEVC/AV1 i słabych komputerów (etap 10).
3. **Dekodowanie sprzętowe niepotrzebne** – po kopiowaniu klatki z karty jest wolniejsze od programowego.
4. **Eksport w całości w Pythonie (PyAV + Qt)**, bez hybrydy `filter_complex`. Prostsza architektura,
   jeden kompozytor dla podglądu i eksportu, a NVENC i tak jest szybszy niż czas rzeczywisty.
   Hybryda FFmpeg wraca tylko wtedy, gdy etap 9 (długie filmy) pokaże, że to za wolno.
5. **Cache każdego elementu jest obowiązkowy.** Element renderuje się raz (z cieniem, poświatą, obrysami) i dopiero
   ten obraz jest przesuwany, skalowany, obracany i rozjaśniany. Ponowny render tylko po zmianie treści/stylu
   albo przy dużym powiększeniu (żeby tekst nie był rozmyty). Dzięki temu 10+ ścieżek nakładek mieści się w 60 fps.
6. **Przewijanie po osi czasu:** 72 ms na dokładną klatkę wystarcza do „klik w oś → klatka”. Do płynnego przeciągania
   suwaka: pasek miniatur + cache ostatnich klatek + najpierw pokazanie najbliższej klatki kluczowej.
7. **Kolory:** źródło jest BT.709 (zakres TV). Konwersja musi to podawać jawnie (domyślna jest BT.601 – przesunięcie barw).
   W eksporcie BT.709 jest już ustawione.
8. **NVENC przyjmuje BGRA bezpośrednio** – konwersja kolorów na karcie, oszczędza ~5 ms na klatkę.
   AMF (AMD) też ma BGRA; QSV i Media Foundation potrzebują NV12. Wszystkie cztery kodery są w buildzie PyAV.
9. **Czcionki w trybie bez okna:** platforma Qt `offscreen` nie widzi czcionek systemowych (tekst = prostokąty).
   Eksport idzie w procesie programu, więc to nie problem, ale `--selftest` i testy muszą ładować czcionki z pliku.
10. **Jakość Media Foundation** trzeba dostroić (3,3 MB/10 s to za mało na 1080×1920 60 fps). Cel: ~12 Mb/s jak zaleca YouTube.

## Licencja – rozstrzygnięta

Wheel PyAV 19 z PyPI zawiera biblioteki **libx264 i libx265 (licencja GPL)**, mimo że same biblioteki FFmpeg
zgłaszają LGPL v3. Studio-HD ich nie używa (kodujemy NVENC/AMF/QSV/Media Foundation), ale **są w paczce**,
więc rozpowszechnianie programu z tym wheelem podlega GPL.

| Opcja | Co to znaczy | Praca |
|---|---|---|
| **A. Studio-HD jako open source na GPL-3.0** | Kod programu publiczny na licencji GPL-3.0. PyAV z PyPI bez zmian. PySide6 (LGPL) jest zgodny. | Plik `LICENSE` + `THIRD-PARTY-LICENSES.txt` |
| **B. Własny build FFmpeg LGPL + PyAV ze źródeł** | Bez x264/x265; licencja Studio-HD dowolna, także zamknięty kod. | 1–3 dni na skrypt budowania + utrzymanie przy aktualizacjach |

**Wybrano opcję A (2026-11-20):** Studio-HD jest na licencji GPL-3.0-or-later – pliki `LICENSE`
i `THIRD-PARTY-LICENSES.md` w repozytorium i w instalatorze.

## Nie testowane w etapie 0

- Odtwarzanie dźwięku i synchronizacja A/V w podglądzie (QtMultimedia `QAudioSink`) – etap 2.
- Facecam: w nagraniach nie ma kamerki (górny kadr w teście to HUD gry). Kadr kamerki ustawisz ręcznie w etapie 4.
- AMF/QSV – brak takiej karty; dostępność potwierdzona tylko w buildzie.
- Wielowątkowy tor eksportu – zaplanowany w etapie 3.
