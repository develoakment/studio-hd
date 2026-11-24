# Studio-HD

Desktopowe studio do tworzenia miniatur YouTube, okładek rolek Instagram i innych grafik social media.
Python + PySide6 (Qt), ciemny interfejs, polski i angielski.

## Uruchomienie

```powershell
pip install -r requirements.txt
python -m studio_hd
```

Opcjonalnie usuwanie tła AI (offline, model ~170 MB pobierany przy pierwszym użyciu):

```powershell
pip install "rembg[cpu]"
```

Testy: `python -m pytest`

## Instalator Windows

Gotowy instalator: `build\installer\Studio-HD-Setup-<wersja>.exe`. Pozwala wybrać instalację dla bieżącego
użytkownika (bez uprawnień administratora) albo dla wszystkich. Tworzy skrót w menu Start, opcjonalnie
na pulpicie i skojarzenie plików `.shd`, a także deinstalator.

Przebudowanie (wymaga Inno Setup 6: `winget install JRSoftware.InnoSetup`):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

Sam program bez instalatora: `build\dist\Studio-HD\Studio-HD.exe`.
Test wersji spakowanej: `Studio-HD.exe --selftest C:\jakis\folder` (eksportuje przykładowe PNG i projekt).
Usuwanie tła AI (rembg) nie jest dołączone do instalatora – działa w wersji uruchamianej z Pythona.

## Co potrafi

- **Projekty** `.shd` (zip z obrazami – przenośne), autozapis i odzyskiwanie po awarii, ostatnie projekty, cofanie/ponawianie.
- **Biblioteka assetów** (SQLite): import plików/folderów (okno postępu z możliwością anulowania i raportem błędów),
  przeciąganie z Eksploratora, wklejanie ze schowka, typy (zdjęcia, wycięte PNG, tła, ikony, czcionki, palety,
  style tekstu), tagi (`#tag` w wyszukiwarce), ulubione, filtr po kolorze dominującym, drag & drop na płótno.
- **Wideo i audio w bibliotece** (Studio-HD 2.0, tryb Wideo w budowie – etap 1): import MP4/MKV/MOV/WebM/…
  oraz MP3/WAV/FLAC/OGG/M4A/…, miniatura z klatki i czas trwania, **podgląd po najechaniu** (ruch myszy po miniaturze
  przewija klatki), opis w podpowiedzi (rozdzielczość, fps, kodek, wszystkie ścieżki audio – np. osobne ścieżki z OBS).
  **Wideo jest tylko połączone**, nie kopiowane (nagranie 2 h to kilka GB); audio do 200 MB trafia do biblioteki.
  Przeniesiony plik oznaczony jest „Brak pliku” – *prawy przycisk → Odszukaj plik…*. W projektach `.shd` media też są
  linkowane: po przeniesieniu całego folderu (projekt + nagrania) odnajdują się same, a w innym przypadku program pokazuje
  okno *Odszukaj brakujące pliki* (szukanie w folderze po nazwie i zawartości).
- **Karty graficzne i słabsze komputery** (tryb Wideo, etap 10): eksport koderem karty graficznej – **NVIDIA NVENC**
  (sprawdzony), **AMD AMF** i **Intel Quick Sync** (*zaimplementowane, ale jeszcze niesprawdzone na prawdziwym
  sprzęcie AMD/Intel*), potem x264 (procesor) i Windows Media Foundation (działa na każdym Windows). Gdy koder zawiedzie,
  eksport sam zaczyna się od nowa na następnym. Test koderów do uruchomienia na dowolnym komputerze:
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

Skróty klawiszowe: `F1` w aplikacji. Dane biblioteki: `%APPDATA%\StudioHD`.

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
- Diagnostyka: `--no-supervisor` (bez nadzorcy), `STUDIOHD_DEBUG=1` (szczegółowy log),
  `STUDIOHD_CRASH_TEST=native|error|startup` (wywołuje testową awarię, żeby sprawdzić okno błędu).
Własne czcionki można też wrzucić do `studio_hd/resources/fonts` – ładowane przy starcie.

## Licencja

Studio-HD jest wolnym oprogramowaniem na licencji **GNU General Public License v3.0 lub nowszej**
(`GPL-3.0-or-later`) – pełny tekst w pliku [LICENSE](LICENSE). Możesz go używać, zmieniać i rozpowszechniać,
także w zmienionej wersji, pod warunkiem udostępnienia kodu źródłowego na tej samej licencji.
Program jest dostarczany bez żadnej gwarancji.

Licencje bibliotek i kodeków: [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md).
