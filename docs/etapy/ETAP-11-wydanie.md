# Etap 11 – Pakowanie, jakość i wydanie 2.0.0

Najpierw przeczytaj `docs/etapy/00-KONTEKST.md`. Szacunek: ok. 1 tydzień (część zadań „ciągle”).
Wymaga: etapy 5–10.

## Cel

Instalator 2.0.0 z działającym Trybem Wideo na czystym Windows, komplet licencji, testy i `--selftest`
obejmujące wideo, tłumaczenia PL/EN, podpowiedzi, pomoc F1, README; merge do `main` i tag `v2.0.0`.

## Do potwierdzenia z użytkownikiem na początku

1. **Czy repozytorium będzie publiczne?** GPL-3.0 wymaga udostępnienia kodu źródłowego odbiorcom instalatora
   (najprościej: publiczne repo + link w „O programie” i README). Bez tego nie wydajemy.
2. Gdzie publikujemy instalator (GitHub Releases?) i czy podpisujemy plik (certyfikat – raczej nie).
3. LICENSE na `main` (1.0.x) – dodać przy merge?
4. Zakres „na później” (sekcja 5 planu – napisy automatyczne, SRT) – potwierdzić, że nie wchodzi do 2.0.0.

## Stan wyjściowy

- `packaging/`: `studio_hd.spec` (PyInstaller), `installer.iss` (Inno Setup – już kopiuje `LICENSE` i
  `THIRD-PARTY-LICENSES.md`), `build.ps1`, `launcher.py`, `version_info.txt`.
- **Błąd w `studio_hd.spec`**: w liście `EXCLUDES` komentarz `# QtMultimedia potrzebne…` „połknął” wpis
  `"PySide6.QtDataVisualization"` (jest za `#` w tej samej linii) – moduł nie jest wykluczany. Popraw
  (QtMultimedia ma zostać w buildzie – dźwięk w Trybie Wideo).
- Pakiet dźwięków CC0: `studio_hd/resources/sfx/` (z `LICENSE.txt`), generator `tools/make_sfx.py`,
  dodawany do biblioteki raz (`core/assets_db.py`, `app.py`).
- `--selftest` (`studio_hd/app.py: selftest`) sprawdza tylko grafikę (eksport PNG, zapis `.shd`).
- F1 = okno skrótów klawiszowych (`main_window.show_shortcuts`).
- Wersja `2.0.0.dev0` w `studio_hd/__init__.py`, `pyproject.toml`, `packaging/installer.iss`,
  `packaging/version_info.txt`.

## Zakres

### A. Build
- PyInstaller: dołączone PyAV (biblioteki FFmpeg ~67 MB), `PySide6.QtMultimedia` + wtyczki
  (`multimedia/` – backend Windows Media Foundation/FFmpeg Qt), zasoby `sfx`. Sprawdź `hiddenimports` dla
  `av` (submoduły Cython) – najpewniej przez `collect_submodules("av")`.
- Test na **czystej maszynie** (VM/Windows Sandbox bez Pythona): uruchomienie, Tryb Wideo, import MP4,
  odtwarzanie z dźwiękiem, eksport (NVENC i Media Foundation), zapis/odczyt projektu.
- Rozmiar instalatora – porównaj z 1.0 (plan: +70–90 MB przed kompresją).

### B. Licencje
- `THIRD-PARTY-LICENSES.md`: PySide6/Qt (LGPL), PyAV (BSD) + FFmpeg (GPL z x264/x265 – wersja i
  konfiguracja z `av.library_versions` / `av._core`), numpy, Pillow, rembg (opcjonalnie), czcionki z
  `resources/fonts`, dźwięki CC0 z listą źródeł.
- „O programie”: licencja GPL-3.0-or-later, link do kodu źródłowego, lista bibliotek.

### C. Jakość
- `--selftest` rozszerzony o wideo: wygenerowana próbka (jak `tests/media_samples.make_video`, ale bez
  zależności od testów) → sekwencja z napisem i przejściem → eksport 2 s → sprawdzenie liczby klatek.
  `build.ps1` uruchamia selftest na zbudowanej aplikacji.
- Brakujące tłumaczenia: skrypt sprawdzający (AST: wszystkie `tr("…")` + `TIPS` + `KEYS`) jako **test** w
  `tests/` – żeby kolejne zmiany nie gubiły tłumaczeń. (Etapy 3–4 robiły to skryptem jednorazowym.)
- Przegląd podpowiedzi i F1: okno skrótów ma też sekcję Trybu Wideo dla obu schematów (Filmora/Camtasia);
  krótka pomoc „Pierwsze kroki w Trybie Wideo” (np. strona w oknie F1).
- README: Tryb Wideo, wymagania sprzętowe, kodery, proxy, licencja, budowanie ze źródeł.
- Raporty błędów (`crash_handler.py`, `diagnostics.py`) – dopisz informacje o Trybie Wideo (wersje PyAV/FFmpeg,
  wybrany koder, ostatnia akcja). Etap 10 dał gotowe źródła: `hwcheck.system_info()`, wynik oceny
  (`ui/video/proxy_jobs.hw_result`) i stan koderów (`export.encoder_state()`).
- Etap 10: AMF/QSV niesprawdzone na sprzęcie – jeśli przed wydaniem będzie raport `tools/encoder_check.py` z komputera
  AMD/Intel, popraw README (sekcja „Karty graficzne i słabsze komputery”).

### D. Wydanie
- Wersja 2.0.0 we wszystkich czterech plikach, `CHANGELOG` (jeśli jest – inaczej sekcja w README).
- Merge `main` → `dev` (poprawki 1.0.x), pełne testy, potem merge do `main`, tag `v2.0.0`.
  **Push `main`, tag `v2.0.0` i publikacja tylko na wyraźne polecenie użytkownika.**

## Testy (minimum)

- Test tłumaczeń (wszystkie teksty mają EN), test podpowiedzi dla wszystkich okien Trybu Wideo.
- `--selftest` z wideo w testach (tymczasowy katalog).
- Ręcznie: instalacja na czystym Windows, lista kontrolna z sekcji A.

## Prompt startowy dla nowego czatu

> Zaczynamy etap 11 (wydanie 2.0.0) Studio-HD (gałąź `dev`). Przeczytaj
> `docs/etapy/00-KONTEKST.md` i `docs/etapy/ETAP-11-wydanie.md`, zadaj mi pytania z sekcji „Do
> potwierdzenia”, potem realizuj etap. Push na `dev` po etapie; merge do `main`, tag i publikacja tylko za moją zgodą.
