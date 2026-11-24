# Etap 6 – Audio

Najpierw przeczytaj `docs/etapy/00-KONTEKST.md`. Szacunek: ok. 2 tygodnie.
Wymaga: etap 5 (klatki kluczowe → obwiednia głośności, `timemap` → prędkość w miksie).
Jeśli etap 5 nie jest skończony, obwiednię zrób na końcu tego etapu albo przenieś do etapu 7.

## Cel

Pełna kontrola dźwięku jak w Filmorze/Camtasii: głośność klipu i ścieżki (w dB), obwiednia, wejście/wyjście
(fade), wycisz/solo, wskaźniki poziomu, odłączanie dźwięku od obrazu, ściszanie muzyki pod głosem,
odszumianie mikrofonu, normalizacja głośności do −14 LUFS (YouTube) i eksport samego głosu do WAV/MP3.

## Do potwierdzenia z użytkownikiem na początku

1. Ściszanie muzyki pod głosem: które ścieżki są „muzyką”? Propozycja: nowa flaga ścieżki **„muzyka”**
   (ikona nuty w nagłówku, obok „głos”) + automatycznie dla klipów z kategorii biblioteki *Muzyka*.
   Domyślnie −12 dB, atak 0,2 s, zwolnienie 0,6 s.
2. Normalizacja −14 LUFS: tylko przy eksporcie (opcja w oknie eksportu, domyślnie włączona dla YouTube)
   czy także jako przycisk „Normalizuj klip”? Propozycja: oba – klip dostaje stałą korektę głośności, eksport
   ma ogranicznik −1 dBTP.
3. Odszumianie: jedno pokrętło „Siła” (0–100%) z automatycznym profilem szumu z najcichszego fragmentu – OK?
4. Eksport głosu: WAV już jest (etap 3). Dodać MP3 (libmp3lame jest w PyAV) – 192 kb/s wystarczy?

## Stan wyjściowy

- `AudioMixer.mix` (`video/compositor.py`): 48 kHz stereo float32, `props["volume"]` (mnożnik), `track.muted`,
  zbiór solo (`Player.set_solo` istnieje, **brak przycisku w UI**), `_edge_fades` – 5 ms przeciw trzaskom.
- `Track.voice` – flaga z ikoną mikrofonu w nagłówku ścieżki (`timeline_view.py`, `TRACK_TOGGLES`).
- `export_audio_wav` + akcja „Eksportuj głos do WAV…” (`workspace.export_voice`).
- Odtwarzanie: `AudioWorker` w wątku, `QAudioSink`, porcje 20 ms; zegarem jest dźwięk (`playback.py`).
- Fala dźwięku na klipie uwzględnia `volume` (`timeline_view._paint_wave`).
- Brak: UI głośności, fade, poziomów, efektów audio, pan, głośności ścieżki.

## Zakres

### A. Model
- Klip: `props["volume"]` zostaje mnożnikiem (UI w dB: −60…+12, „−∞” = 0), `props["fade_in"]`,
  `props["fade_out"]` (ticki, krzywa równej mocy), `props["pan"]` (−1…1), `props["kf"]["volume"]`
  (obwiednia z etapu 5), `props["denoise"]` (0–1), `props["gain_norm"]` (dB z normalizacji klipu).
- Ścieżka: nowe pola `Track.volume` (mnożnik), `Track.solo`, `Track.music` – dopisz do `to_dict/from_dict`
  (domyślne, gdy brak klucza) i do `SequenceDocument.restore` (pola sekwencji – nie trzeba, tracks są
  podmieniane całe). Solo w modelu zamiast tylko w `Player` – zapisuje się z projektem.
- Klip wideo z linkiem audio: „Odłącz dźwięk” = wyczyść `link` w obu (cofanie); „Połącz” = wspólny link.

### B. Mikser (`AudioMixer`) – wydajność
- Miks jest wywoływany co 20 ms w wątku dźwięku – wszystkie operacje wektorowo w numpy, bez pętli po próbkach.
- Kolejność na klip: odczyt (z prędkością z etapu 5) → odszumianie (z bufora, patrz D) → volume·obwiednia·fade
  → pan → suma na ścieżkę → `Track.volume` → ducking → suma → (eksport: normalizacja + ogranicznik).
- Obwiednia: wartości `value_at` co ~5 ms i `np.interp` na próbki porcji.
- Ten sam mikser używa eksport – wynik podglądu i eksportu musi być identyczny (test).

### C. Ściszanie muzyki pod głosem (ducking)
- Sygnał sterujący: RMS sumy ścieżek `voice` w oknach 10 ms → bramka (próg ok. −40 dBFS) → wygładzenie
  atak/zwolnienie → wzmocnienie dla ścieżek `music`.
- W podglądzie mikser liczy porcjami – stan wygładzenia trzymaj między porcjami, a przy skoku głowicy
  licz „rozbieg” z 0,6 s wstecz, żeby wynik nie zależał od miejsca startu (test: miks od 0 i od środka daje
  te same próbki w środku).

### D. Odszumianie mikrofonu
- Bramkowanie widmowe (STFT 1024/256, profil szumu = mediana widma najcichszych 0,5 s klipu, odjęcie
  z wygładzeniem). Na żywo w porcjach 20 ms to za drogie i daje artefakty na granicach →
  **przetwarzanie z góry** do pliku w cache (`%APPDATA%\StudioHD\cache\media\…`, klucz: sygnatura pliku +
  ścieżka audio + siła), w tle z paskiem postępu; do czasu gotowości miks używa oryginału.
- Lokalizacja cache – zobacz, jak `media.py` buduje ścieżki cache (fale, miniatury).

### E. Normalizacja −14 LUFS
- Głośność zintegrowana wg ITU-R BS.1770-4 (filtr K: shelf + high-pass, bloki 400 ms z nakładaniem 75%,
  bramka bezwzględna −70 LUFS i względna −10 LU) – ok. 60 linii numpy/scipy-free (biquady przez
  `lfilter` napisz ręcznie albo sprawdź, czy scipy jest w zależnościach – raczej nie, nie dodawaj).
- Test na sinusie 1 kHz 0 dBFS = −3,01 LUFS (wartość wzorcowa standardu dla mono w obu kanałach – sprawdź
  w specyfikacji) i na szumie różowym.
- Eksport: dwa przejścia po audio (pomiar, potem miks z korektą) – audio jest tanie w porównaniu z obrazem;
  ogranicznik true-peak −1 dBTP (nadpróbkowanie ×4 do detekcji).

### F. Interfejs
- Nagłówek ścieżki audio: przycisk **S** (solo), suwak/pole głośności ścieżki (dB), flaga „muzyka”;
  wskaźnik poziomu (pionowy pasek peak + RMS) obok nagłówka – `AudioWorker` emituje poziomy co porcję
  (sygnał z wątku → kolejka, rysowanie w GUI co ~30 ms).
- Na klipie audio: uchwyty fade w górnych rogach (przeciąganie = długość wejścia/wyjścia, jak w Filmorze),
  pozioma linia głośności (przeciąganie w pionie zmienia volume – Camtasia), punkty obwiedni (klik z Ctrl
  dodaje punkt).
- Panel Właściwości dla klipu audio (dziś pokazuje tylko wizualne): grupa „Dźwięk” – Głośność (dB), Pan,
  Wejście/Wyjście (s), Odszumianie, „Normalizuj klip”, „Odłącz dźwięk od obrazu”. Dla klipu wideo z linkiem
  pokazuj obie grupy.
- Okno eksportu: „Normalizuj głośność (−14 LUFS)”. Eksport głosu: wybór WAV/MP3.
- Skróty (do `keymap.py`): wyciszenie klipu, odłączenie audio (Filmora: Ctrl+Alt+D).

## Pliki

Nowe: `video/audiofx.py` (fade, pan, ducking, LUFS, ogranicznik, odszumianie), `tests/test_video_audio.py`.
Zmieniane: `video/timeline.py` (Track), `video/compositor.py` (AudioMixer), `video/playback.py` (poziomy),
`video/export.py` (normalizacja, MP3), `ui/video/timeline_view.py`, `ui/video/inspector.py`,
`ui/video/export_dialog.py`, `ui/video/workspace.py`, `ui/video/keymap.py`, `ui/tips.py`, `i18n/en.json`,
`ui/icons.py` (nuta, solo).

## Testy (minimum)

- Fade: pierwsza próbka 0, w połowie fade ≈ −3 dB (równa moc), po fade pełna głośność.
- Volume w dB ↔ mnożnik, „−∞”; głośność ścieżki mnoży klipy; solo wycisza resztę, mute ma pierwszeństwo.
- Ducking: muzyka cichsza o ~12 dB, gdy na ścieżce głosu jest sygnał; ten sam wynik przy miksie od 0 i od
  środka.
- LUFS: wartości wzorcowe (sinus, szum), normalizacja daje −14 ± 0,5 LUFS, szczyt ≤ −1 dBTP.
- Odszumianie: szum biały + sinus → SNR rośnie o > 10 dB, sinus prawie bez zmian.
- Odłączenie/połączenie audio z cofaniem. Eksport MP3 – plik czyta się PyAV-em, długość zgodna.
- Podgląd = eksport: `AudioMixer.mix` dla tej samej sekwencji w porcjach 20 ms i jednym kawałku – identyczne.

## Sprawdzenie na prawdziwym nagraniu

Normalizacja nagrania z OBS (zmierz LUFS przed/po), ducking z dowolną muzyką z biblioteki pod ścieżką
oznaczoną jako głos (nagranie ma tylko 1 ścieżkę – użyj jej jako „głosu” i pliku z `tools/make_sfx.py` jako
muzyki), odsłuch 30 s eksportu, czas miksu porcji 20 ms przy 10 ścieżkach (cel < 3 ms).

## Pułapki

- `STUDIOHD_NO_AUDIO=1` w testach – `AudioWorker` nie otwiera urządzenia; poziomy testuj na mikserze.
- Wątek dźwięku nie może czekać na GUI ani na dysk (odszumiony plik ładuj poza wątkiem dźwięku).
- Pan prawem równej mocy (cos/sin), nie liniowo.

## Prompt startowy dla nowego czatu

> Zaczynamy etap 6 Trybu Wideo w Studio-HD (gałąź `dev`). Przeczytaj
> `docs/etapy/00-KONTEKST.md` i `docs/etapy/ETAP-06-audio.md`, zadaj mi pytania z sekcji „Do
> potwierdzenia”, potem realizuj etap. Na koniec commit i push na `dev`.
