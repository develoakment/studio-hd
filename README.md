# Studio-HD

Desktopowe studio do tworzenia miniatur YouTube, okładek rolek Instagram i innych grafik social media – a od wersji
**2.0** także do **montażu nagrań z gier** (Tryb Wideo: filmy na YouTube i Shortsy 9:16 z nagrań OBS).
Python + PySide6 (Qt) + PyAV (FFmpeg), ciemny interfejs, polski i angielski. Windows 10/11 (64-bit).

Kod źródłowy: https://github.com/develoakment/studio-hd · licencja GPL-3.0-or-later · zmiany: [CHANGELOG.md](CHANGELOG.md)

## Uruchomienie ze źródeł

Python 3.11–3.13:

```powershell
pip install -r requirements.txt
python -m studio_hd
```

Opcjonalnie usuwanie tła AI (offline, model ~170 MB pobierany przy pierwszym użyciu):

```powershell
pip install "rembg[cpu]"
```

Testy: `python -m pytest` (ok. 10 min; testy wydajności tylko z `STUDIOHD_SLOW=1`).
Testy pilnują też tłumaczeń (`tests/test_i18n.py` – każdy tekst `tr("…")` i każda podpowiedź musi mieć wpis w
`studio_hd/i18n/en.json`) i podpowiedzi przycisków.

## Instalator Windows

Gotowy instalator: `build\installer\Studio-HD-Setup-<wersja>.exe`. Pozwala wybrać instalację dla bieżącego
użytkownika (bez uprawnień administratora) albo dla wszystkich. Tworzy skrót w menu Start, opcjonalnie
na pulpicie i skojarzenie plików `.shd`, a także deinstalator.

Przebudowanie (wymaga Inno Setup 6: `winget install JRSoftware.InnoSetup`):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

`build.ps1` buduje program (PyInstaller, `packaging/studio_hd.spec`), uruchamia na nim `--selftest`, buduje
instalator i zapisuje sumy kontrolne `build\installer\SHA256SUMS.txt`. Sam program bez instalatora:
`build\dist\Studio-HD\Studio-HD.exe`.

Test wersji spakowanej: `Studio-HD.exe --selftest C:\jakis\folder [koder,…]` – grafika (eksport PNG, zapis projektu)
i Tryb Wideo: generuje próbkę MP4, układa sekwencję z dwoma ujęciami, przenikaniem i napisem, eksportuje 2 s
(sprawdza liczbę klatek i dźwięk), zapisuje i wczytuje projekt, sprawdza wyjście dźwięku. Wynik w `selftest.txt`,
kod wyjścia 0 = wszystko działa. Kodery: `auto` (domyślnie), `h264_nvenc`, `h264_amf`, `h264_qsv`, `libx264`,
`h264_mf`, np. `--selftest C:\st auto,h264_mf`. Dane programu (stan koderów) trafiają do `<folder>\data`.

Usuwanie tła AI (rembg) nie jest dołączone do instalatora – działa w wersji uruchamianej z Pythona.

Instalator 2.0 jest większy od 1.0 o biblioteki FFmpeg z PyAV (ok. 65 MB, z kodekami x264/x265/AV1) i Qt Multimedia
(wyjście dźwięku). Program nie potrzebuje osobnego `ffmpeg.exe`.

## Tryb Wideo

Przełącznik **Tryb Grafika / Tryb Wideo** na górnym pasku – ten sam projekt `.shd`. Krótki przewodnik jest
w programie: *Pomoc → Pierwsze kroki w Trybie Wideo* (F1 pokazuje też skróty obu schematów).

- **Nagrania z OBS**: MP4/MKV/MOV 1080p60 do 2 h, każda ścieżka dźwięku OBS (gra, mikrofon, Discord) na osobnej
  ścieżce audio, nagrania o zmiennej liczbie klatek (VFR). Nagrania są **linkowane**, nie kopiowane.
- **Oś czasu** jak w Filmorze / Camtasii (schemat skrótów do wyboru): cięcie, ripple delete, przycinanie,
  przyciąganie, znaczniki w trakcie odtwarzania (M), J/K/L, klatka po klatce, miniatury i fale dźwięku, kilka
  sekwencji w projekcie, **sekwencje zagnieżdżone**.
- **Nakładki i układy pionowe**: napisy, kształty, obrazy i zapisane elementy z trybu Grafika jako klipy; edycja na
  podglądzie (przesuwanie, skala, kadr, obrót, maski, obrys, cień); szablon Shorts 9:16 (kamerka + gra, rozmyte tło).
- **Animacje**: klatki kluczowe z krzywymi, 10 animacji napisów (wejście / wyjście / w trakcie), zoom na fragment,
  prędkość, stopklatka, odwracanie.
- **Dźwięk**: głośność i obwiednia, wejście/wyjście, panorama, **ściszanie muzyki pod głosem**, normalizacja
  (−14 LUFS dla YouTube), odszumianie, synchronizacja dwóch nagrań po dźwięku, eksport samego głosu (WAV/MP3).
- **Przejścia, efekty, kolor**: 8 przejść (przenikanie, przez czerń/biel, przesunięcia…), efekty (wstrząs, błysk,
  glitch, rozmycie), filtry koloru z trybu Grafika i 8 presetów.
- **Highlighty i Shortsy seryjnie**: H zaznacza highlight w trakcie oglądania, z highlightów powstają Shortsy 9:16,
  eksport wszystkich naraz z wzorcem nazw.
- **Długie filmy**: rozdziały YouTube ze znaczników (tekst do opisu filmu), eksport potokowy, mała pamięć przy 2 h.
- **Eksport MP4** (H.264 + AAC, Ctrl+E): rozdzielczość, jakość, limit rozmiaru pliku, zakres I/O, normalizacja
  głośności, rozdziały do `.txt`.

### Wymagania sprzętowe

| | Minimum | Zalecane (1080p60, filmy 20 min – 2 h) |
|---|---|---|
| System | Windows 10 64-bit | Windows 11 64-bit |
| Procesor | 4 rdzenie (x86-64) | 6–8 rdzeni |
| Pamięć | 8 GB | 16 GB |
| Karta graficzna | dowolna (podgląd ½ / ¼, pliki podglądowe) | z koderem H.264: NVIDIA GTX 10xx / RTX, AMD RX 400+, Intel 6. gen.+ |
| Dysk | miejsce na nagrania + cache podglądu (domyślnie do 20 GB) | SSD na nagrania i cache |

Przy pierwszym otwarciu Trybu Wideo program w kilka sekund ocenia komputer i na słabszym sam włącza lżejszy podgląd
i pliki podglądowe. Eksport jest zawsze w pełnej jakości – słabszy komputer eksportuje po prostu wolniej.

## Co potrafi

- **Projekty** `.shd` (zip z obrazami – przenośne), autozapis i odzyskiwanie po awarii, ostatnie projekty, cofanie/ponawianie.
- **Biblioteka assetów** (SQLite): import plików/folderów (okno postępu z możliwością anulowania i raportem błędów),
  przeciąganie z Eksploratora, wklejanie ze schowka, typy (zdjęcia, wycięte PNG, tła, ikony, czcionki, palety,
  style tekstu), tagi (`#tag` w wyszukiwarce), ulubione, filtr po kolorze dominującym, drag & drop na płótno.
- **Wideo i audio w bibliotece** (Studio-HD 2.0): import MP4/MKV/MOV/WebM/…
  oraz MP3/WAV/FLAC/OGG/M4A/…, miniatura z klatki i czas trwania, **podgląd po najechaniu** (ruch myszy po miniaturze
  przewija klatki), opis w podpowiedzi (rozdzielczość, fps, kodek, wszystkie ścieżki audio – np. osobne ścieżki z OBS).
  **Wideo jest tylko połączone**, nie kopiowane (nagranie 2 h to kilka GB); audio do 200 MB trafia do biblioteki.
  Przeniesiony plik oznaczony jest „Brak pliku” – *prawy przycisk → Odszukaj plik…*. W projektach `.shd` media też są
  linkowane: po przeniesieniu całego folderu (projekt + nagrania) odnajdują się same, a w innym przypadku program pokazuje
  okno *Odszukaj brakujące pliki* (szukanie w folderze po nazwie i zawartości).
- **Karty graficzne i słabsze komputery** (Tryb Wideo): eksport koderem karty graficznej – **NVIDIA NVENC**
  (sprawdzony), **AMD AMF** i **Intel Quick Sync** (*zaimplementowane, ale jeszcze niesprawdzone na prawdziwym
  sprzęcie AMD/Intel*), potem x264 (procesor) i Windows Media Foundation (działa na każdym Windows; gdy sterownik
  karty odrzuci ustawienia, program używa programowego kodera Microsoftu). Gdy koder zawiedzie, eksport sam zaczyna
  się od nowa na następnym. Test koderów do uruchomienia na dowolnym komputerze:
  `python -u tools/encoder_check.py` (raport z kl/s i PSNR do odesłania). Przy pierwszym otwarciu trybu Wideo program
  w kilka sekund ocenia sprzęt; na słabym komputerze włącza lżejszy podgląd (¼) i **pliki podglądowe (proxy)** –
  lżejsze kopie 960×540 tylko do podglądu (eksport zawsze z oryginału). Ustawienia → *Tryb Wideo – podgląd i sprzęt*:
  proxy *Automatycznie / Zawsze / Nigdy* (automatycznie: 4K, HEVC/AV1 10-bit, rzadkie klatki kluczowe, słaby komputer),
  limit cache (20 GB, sprzątanie najdawniej używanych), *Wyczyść cache*, *Oceń ponownie*. Pojedynczy plik: prawy
  przycisk na klipie → *Utwórz plik podglądowy*.
- **Pakiet efektów dźwiękowych** (kolekcja *Studio-HD – efekty dźwiękowe*): whoosh, swish, pop, click, ding, bass drop,
  riser, impact, glitch, notification, shutter, error, coin, level up – syntezowane przez `tools/make_sfx.py`,
  licencja CC0 (możesz ich używać w dowolnych filmach). Usunięte z biblioteki nie wracają.
- **Kolekcje** (przycisk ⚙ obok listy kolekcji albo *Narzędzia → Zarządzaj kolekcjami…*): tworzenie, zmiana nazwy
  (z łączeniem), usuwanie samej kolekcji albo kolekcji razem z assetami. Pliki usuniętych assetów są sprzątane
  z dysku przy następnym uruchomieniu programu.
- **Import czcionek** (*Plik → Importuj czcionki…*, przycisk **+** przy liście czcionek, przeciągnięcie pliku):

  | Format | Obsługa |
  |---|---|
  | `.ttf` TrueType, `.otf` OpenType | tak |
  | `.ttc` / `.otc` kolekcje (kilka krojów w pliku) | tak – dodawane są wszystkie kroje |
  | `.woff` (WOFF 1.0) | tak – konwertowany do TTF/OTF przy imporcie |
  | `.woff2`, `.eot`, `.fon`/`.fnt`, Type 1 (`.pfb`/`.pfm`) | nie – program podaje powód i co zrobić |

  Uszkodzone pliki są odrzucane z komunikatem. Zaimportowane czcionki są dostępne od razu i przy każdym starcie.
- **Zaznaczanie wielu elementów i grupy**: Ctrl+klik lub Shift+klik dodaje/usuwa element z zaznaczenia,
  ramka po pustym miejscu zaznacza obszar (z Ctrl/Shift – dodaje do zaznaczenia), `Ctrl+G` grupuje
  (klik zaznacza całą grupę, Alt+klik pojedynczy element w niej), narożniki ramki zaznaczenia skalują całą grupę
  (Alt = od środka).
- **Zapisane elementy** (`Ctrl+Alt+S` / *Obiekt → Zapisz zaznaczenie jako asset…*): zaznaczenie lub grupa trafia do
  biblioteki jako jeden asset (typ *Elementy / grupy*, z kolekcją i tagami). Dwuklik lub przeciągnięcie wstawia go
  w dowolnym projekcie – jako grupę, pomniejszoną, jeśli nie mieści się w formacie. Użyte obrazy są kopiowane do biblioteki.
- **Okno postępu** przy imporcie, otwieraniu i zapisie projektu, eksporcie, generowaniu wariantów,
  konwerterze obrazów i usuwaniu assetów/kolekcji.
- **Podpowiedzi**: każdy przycisk po najechaniu pokazuje nazwę, skrót klawiszowy i opis działania.
- **Kształty**: prostokąt, elipsa, trójkąt, linia, strzałki, gwiazda, wielokąt, dymek, odznaka, serce, ptaszek, krzyżyk;
  wypełnienie kolor/gradient, obrys, cień, poświata, tryby mieszania.
- **Tekst**: dowolne czcionki (systemowe + importowane, ulubione), do 3 obrysów, gradient, słowa w `[nawiasach]`
  w kolorze wyróżnienia, ramka pod tekstem, odstępy, interlinia, zawijanie, gotowe i własne style.
- **Obrazy**: kadrowanie i przesuwanie treści w ramce (dwuklik), maski (zaokrąglenie, koło), ramka, obrys naklejki,
  lupa (powiększenie fragmentu), paleta z obrazu, usuwanie tła AI.
- **Gradienty i tęcze w kolorach** (przycisk 🌈 obok każdego koloru): obrys naklejki, ramka obrazu, obrysy i wypełnienie
  tekstu, wyróżnienie, tło napisu, wypełnienie i obrys kształtów, pisak, cień i poświata. Gotowe wzory (tęcza, tęcza
  wokół, neon, ogień, złoto, chrom, holo, paski…) albo własny gradient: kolory na pasku, typ liniowy / radialny /
  wokół obiektu, kąt, powtórzenia i ostre pasy. Style tekstu *Tęcza* i *Holo naklejka*.
- **Filtry nieniszczące**: jasność, kontrast, nasycenie, ekspozycja, temperatura, odcień, wyszarzenie, sepia, negatyw,
  rozmycie, wyostrzenie, winieta, posteryzacja, próg, duotone, przebarwienie, zamiana koloru, ziarno + presety.
- **Pisak**: pisak, marker, zakreślacz, gumka – pociągnięcia jako edytowalne obiekty.
- **Sekcje i formaty**: oznaczanie obszarów rolami (tło, główny obiekt, tytuł, podtytuł, logo, dekoracja),
  automatyczne generowanie wariantów (YouTube, Rolki/Shorts/TikTok, posty IG, Story, FB, X) ze strefami bezpiecznymi.
- **Layouty**: gotowe szablony z placeholderami (przeciągnij obraz na sekcję) i zapisywanie własnych.
- **Eksport** PNG/JPG/WebP, skala, limit rozmiaru (2 MB dla YouTube), eksport wszystkich wariantów naraz.
- **Podgląd w feedzie** YouTube / siatce profilu IG, warstwy, wyrównywanie, przyciąganie, linijki, siatka, pipeta,
  emoji jako naklejki, konwerter/kompresja obrazów wsadowo.

Pomoc i skróty klawiszowe (Grafika, Tryb Wideo – Filmora / Camtasia): `F1` w aplikacji. Dane biblioteki:
`%APPDATA%\StudioHD`.

## Logi i awarie

- Każde uruchomienie ma własny folder `%APPDATA%\StudioHD\logs\<data>_<pid>\`: `app.log` (log programu i ostrzeżenia Qt),
  `fault.txt` (stos wywołań Pythona przy awarii natywnej), `report.txt` (raport pokazany użytkownikowi).
  Zostaje 20 ostatnich uruchomień. Skrót: *Pomoc → Otwórz folder z logami*.
- `Studio-HD.exe` działa jako lekki nadzorca: właściwy program startuje jako proces potomny (`--child`). Gdy program
  się wywróci (także awaria natywna w Qt) albo nie może wystartować, zamiast cichego zamknięcia pojawia się okno
  z kodem błędu, opisem, raportem do skopiowania, ścieżką do logów i przyciskiem ponownego uruchomienia.
- Nieobsłużony wyjątek Pythona w trakcie pracy nie zamyka programu – pokazuje okno z kodem błędu i program działa dalej.
- Kody błędów: `SHD-N-C0000005` – awaria natywna (kod wyjątku Windows), `SHD-S-xxxxxx` – błąd uruchamiania,
  `SHD-E-xxxxxx` – błąd w trakcie pracy (ten sam błąd w tym samym miejscu ma zawsze ten sam kod).
- Raport błędu ma też sekcję **Tryb Wideo**: wersje PyAV/FFmpeg, karty graficzne, wynik oceny sprzętu, ostatni
  eksport (koder, wynik), ostatnią zmianę na osi czasu i stan koderów (sprawdzony / zawodny).
- Diagnostyka: `--no-supervisor` (bez nadzorcy), `STUDIOHD_DEBUG=1` (szczegółowy log),
  `STUDIOHD_CRASH_TEST=native|error|startup` (wywołuje testową awarię, żeby sprawdzić okno błędu).
Własne czcionki można też wrzucić do `studio_hd/resources/fonts` – ładowane przy starcie.

## Licencja

Studio-HD jest wolnym oprogramowaniem na licencji **GNU General Public License v3.0 lub nowszej**
(`GPL-3.0-or-later`) – pełny tekst w pliku [LICENSE](LICENSE). Możesz go używać, zmieniać i rozpowszechniać,
także w zmienionej wersji, pod warunkiem udostępnienia kodu źródłowego na tej samej licencji.
Program jest dostarczany bez żadnej gwarancji.

Kod źródłowy każdej wersji (tag `vX.Y.Z`) razem ze skryptami budowania instalatora:
https://github.com/develoakment/studio-hd. Okno *Pomoc → O programie* pokazuje licencję, link do źródeł i wersje
bibliotek.

Licencje bibliotek i kodeków (Qt – LGPL, FFmpeg z x264/x265 – GPL i inne):
[THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md). Dźwięki z pakietu efektów – CC0.
