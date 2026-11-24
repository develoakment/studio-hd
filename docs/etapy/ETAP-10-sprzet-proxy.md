# Etap 10 – Inne karty graficzne, słabsze komputery, proxy

Najpierw przeczytaj `docs/etapy/00-KONTEKST.md`. Szacunek: ok. 1 tydzień.
Wymaga: etap 9 (pomiary wydajności – wiadomo, gdzie jest wąskie gardło). Można zrobić wcześniej, jeśli
użytkownik będzie miał dostęp do komputera z AMD/Intel.

## Cel

Program działa przyzwoicie poza komputerem użytkownika (RTX 5060 Ti): kodery AMD AMF i Intel Quick Sync
sprawdzone, ostrzeżenie o słabym sprzęcie, automatyczne pliki podglądowe (proxy) dla ciężkich nagrań
(4K, HEVC/AV1 10-bit, rzadkie klatki kluczowe) i słabych komputerów.

## Do potwierdzenia z użytkownikiem na początku

1. Czy jest dostęp do komputera z kartą AMD lub Intel (albo zintegrowaną grafiką Intel w laptopie)? Bez tego
   AMF/QSV zostają „zaimplementowane, niesprawdzone na sprzęcie” – trzeba to uczciwie napisać w README.
2. Proxy: ustawienia *Automatycznie / Zawsze / Nigdy*, cache 20 GB, sprzątanie najstarszych – zostaje jak
   w planie (sekcja 3.2)? Rozdzielczość proxy 960×540 czy 1280×720?
3. Ostrzeżenie o słabym sprzęcie: jednorazowe przy pierwszym otwarciu Trybu Wideo + informacja w Ustawieniach?

## Stan wyjściowy

- `video/export.py`: `ENCODERS` = NVENC → AMF → QSV → x264 → Media Foundation; `_try_encoder` sprawdza koder
  krótką próbą (w tle po otwarciu projektu), `available_encoders()`, `best_encoder()`. AMF i QSV są na liście,
  ale **nigdy nie były uruchomione na prawdziwym sprzęcie** (na RTX próba kończy się błędem – to OK).
- Media Foundation działa tylko poza głównym wątkiem Qt (COM MTA) – eksport zawsze w wątku.
- Podgląd ma jakość pełna/½/¼ (`Player.set_scale`) i pomijanie klatek.
- `media.probe`: kodek, VFR, obrót, przestrzeń barw; cache mediów w `%APPDATA%\StudioHD\cache\media`.
- Proxy nie istnieje; plan: sekcja 3.2 w `PLAN-montaz-wideo.md`.

## Zakres

### A. Kodery
- Przejrzyj opcje AMF/QSV w `encoder_options` (jakość, profil high, GOP, b-frames, pix_fmt nv12) z
  dokumentacją FFmpeg dla wersji w PyAV (`python -c "import av; print(av.library_versions)"`).
- Test „sprzętowy” uruchamiany ręcznie: `tools/encoder_check.py` – próba każdego kodera, 5 s eksportu,
  pomiar kl/s i PSNR do źródła (jak w etapie 3), raport do pliku – użytkownik może go puścić u znajomego.
- Okno eksportu: przy koderze niesprawdzonym (AMF/QSV pierwszy raz) – jeśli eksport się nie uda, automatyczny
  ponowny start na następnym koderze z listy i komunikat.

### B. Ocena sprzętu
- `video/hwcheck.py`: krótki pomiar przy pierwszym uruchomieniu Trybu Wideo (w tle): dekodowanie 2 s próbki
  1080p60 (generowanej) – kl/s; kompozycja 30 klatek w ½; liczba rdzeni, RAM, wykryte kodery.
  Wynik w ustawieniach (cache), na jego podstawie domyślna jakość podglądu (½ lub ¼) i decyzja o proxy.
- Komunikat zrozumiały dla nie-technicznego użytkownika („Ten komputer może nie nadążać z podglądem
  nagrań 1080p60 – włączyłem lżejszy podgląd. Eksport będzie pełnej jakości.”).

### C. Proxy
- `video/proxy.py`: transkodowanie przez PyAV do H.264 (koder sprzętowy, jeśli jest) w rozdzielczości proxy,
  GOP 1 s (szybkie przewijanie), dźwięk kopiowany lub bez dźwięku (mikser i tak czyta oryginał – prościej:
  proxy tylko obraz). Plik w cache, klucz = sygnatura oryginału + ustawienia.
- `MediaRef` dostaje `proxy` (ścieżka, w cache – **nie** zapisywana w projekcie albo zapisywana tylko jako
  wskazówka); `ReaderPool.get` w podglądzie bierze proxy, w eksporcie zawsze oryginał (flaga w `Compositor`,
  który już ma tryb `export=True`). Proporcje i czasy identyczne → kadry `crop/rect` działają bez zmian
  (ułamki źródła).
- Zadania w tle z postępem na liście mediów (biblioteka/oś: znaczek „proxy 45%”), anulowanie przy zamknięciu.
- Ustawienia (`ui/dialogs.py`, `SettingsDialog`): *Pliki podglądowe: Automatycznie / Zawsze / Nigdy*,
  limit cache (GB), „Wyczyść cache”. Automatycznie = proxy, gdy probe pokazuje 4K, HEVC/AV1 10-bit, GOP > 5 s
  albo ocena sprzętu słaba.
- Sprzątanie: LRU po czasie ostatniego użycia, gdy cache > limitu.

## Pliki

Nowe: `video/proxy.py`, `video/hwcheck.py`, `tools/encoder_check.py`, `tests/test_video_proxy.py`.
Zmieniane: `video/export.py`, `video/decoder.py`, `video/compositor.py`, `video/timeline.py` (MediaRef),
`video/media.py`, `ui/dialogs.py`, `ui/video/workspace.py`, `ui/video/export_dialog.py`, `ui/tips.py`,
`i18n/en.json`.

## Testy (minimum)

- Proxy z próbki: długość i liczba klatek zgodne, ta sama klatka (po skali) w tych samych czasach.
- Podgląd używa proxy, eksport oryginału (sprawdź ścieżkę czytnika).
- Sprzątanie cache przy przekroczeniu limitu (małe pliki, mały limit).
- Wybór kodera zapasowego po błędzie (koder „zepsuty” przez monkeypatch).
- `hwcheck` nie blokuje GUI (wątek), wynik zapisany w ustawieniach.

## Sprawdzenie

Proxy prawdziwego nagrania (czas tworzenia, rozmiar, przewijanie po proxy vs oryginale), eksport Media
Foundation 30 s na tym komputerze (jedyny niezależny od NVIDII koder, który da się tu sprawdzić).

## Prompt startowy dla nowego czatu

> Zaczynamy etap 10 Trybu Wideo w Studio-HD (gałąź `dev`). Przeczytaj
> `docs/etapy/00-KONTEKST.md` i `docs/etapy/ETAP-10-sprzet-proxy.md`, zadaj mi pytania z sekcji „Do
> potwierdzenia”, potem realizuj etap. Na koniec commit i push na `dev`.
