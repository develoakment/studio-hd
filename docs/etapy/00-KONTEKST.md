# Tryb Wideo – kontekst dla nowego czatu

Ten plik czyta **każdy nowy czat** przed rozpoczęciem etapu. Razem z plikiem etapu (`ETAP-NN-*.md`)
zastępuje historię poprzednich rozmów. Plan ogólny i decyzje: `docs/PLAN-montaz-wideo.md`
(tabela „Ustalenia” w sekcji 1 jest wiążąca).

Stan na 2026-11-24: etapy 0–8 zrobione (commit etapu 8: „Tryb Wideo, etap 8: highlighty i Shortsy seryjnie”), 229 testów
przechodzi.

---

## 1. Projekt w skrócie

- **Studio-HD** – edytor grafik (miniatury YouTube itd.) w **PySide6**, rozwijany o **Tryb Wideo** (montaż
  nagrań gry z OBS: MP4 1080p60, do 2 h; filmy ~20 min na YouTube i Shortsy 9:16).
- Wzorce obsługi: **Camtasia Studio** (ulubiony) i **Filmora 11** (obecnie używany).
- Licencja **GPL-3.0-or-later** (`LICENSE`, `THIRD-PARTY-LICENSES.md`). PyAV z PyPI (FFmpeg w środku, bez
  osobnego `ffmpeg.exe`). Dźwięki tylko CC0.
- Komputer użytkownika: Windows 11, RTX 5060 Ti (NVENC). Python 3.13, PySide6 6.12, PyAV 19, numpy.

## 2. Gałęzie, wersje, commity

| Gałąź | Wersja | Zasady |
|---|---|---|
| `main` (tag `v1.0.0`) | 1.0.x | tylko poprawki błędów |
| `dev` | 2.0.0.dev0 | **cała praca nad Trybem Wideo** |

- Repozytorium: **`github.com/develoakment/studio-hd`** (prywatne, organizacja użytkownika), zdalne `origin`.
- Pracuj na `dev`. Commit po zakończeniu etapu (albo gdy użytkownik poprosi), **potem `git push` na
  `origin dev`** (zgoda użytkownika z 2026-11-23). Na `main`, tagi i `--force` – tylko na wyraźne polecenie.
  Tytuł commita: `Tryb Wideo, etap N: <temat>`, w treści lista zmian, na końcu:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Wersje są w `studio_hd/__init__.py`, `pyproject.toml`, `packaging/installer.iss`,
  `packaging/version_info.txt` (zmieniamy dopiero w etapie 11).
- Każdy etap kończy się aktualizacją jego sekcji w `docs/PLAN-montaz-wideo.md` (✅ + co zrobiono +
  liczba testów), tak jak etapy 0–4.

## 3. Architektura (stan po etapie 8)

```
studio_hd/video/                    (logika, bez widżetów)
  media.py      probe() → MediaInfo (fps, VFR, ścieżki audio z nazwami, obrót, kolor), cache miniatur/fal
  timeline.py   MediaRef/MediaPool, Clip, Track, Sequence; ticki; insert_media/insert_element
  edit.py       operacje: split, delete (ripple), move, trim, close_gap, znaczniki i zakresy (highlighty), snap,
                remove_track
  subseq.py     extract_range (fragment sekwencji → nowa sekwencja od 0), short_from_marker (highlight → Short 9:16)
  document.py   SequenceDocument: cofanie przez migawki (edit / edit_merge / begin-preview-commit)
  decoder.py    VideoReader (seek + dekodowanie do przodu, cache klatek), AudioReader, ReaderPool
  compositor.py Compositor.render(seq, t, scale|size) → QImage; direct_frame (szybki eksport); AudioMixer
  transform.py  geometria klipu: rect/rot/crop/opacity/mask/obrys/cień, visible_at, hit_test, fit
                (clip_rect/clip_rot/clip_opacity/crop_of z parametrem t – wartość z klatek kluczowych)
  timemap.py    czas klipu: speed / len / hold (stopklatka) / reverse; src_time, timeline_time, split_at,
                grow_start/grow_end, media_room – JEDYNE miejsce przeliczania czasu osi ↔ pliku
  keyframes.py  klatki kluczowe props["kf"], krzywe (EASES), value_at/values_at, set/remove/move_kf,
                split_kf, shift_kf, apply_value (auto-klucz)
  presets.py    animacje wejścia/wyjścia/w trakcie (10 presetów tekstu), anim_at → dx/dy/scale/rot/opacity/
                blur/glow/reveal
  elements.py   elementy Studio-HD jako klipy (napis/obraz/kształt), ElementRenderer (działa w wątkach)
  layouts.py    szablony pionowe 9:16 (vertical_sequence; blur_bg=True – ścieżka „Tło” z rozmytą kopią)
  transitions.py przejścia na cięciach: KINDS (8 rodzajów), okno, pary, sloty dekoderów, compose (Qt),
                xfade_windows (przenikanie dźwięku), miniatury
  vfx.py        efekty klipu props["fx"]: shake / flash / glitch / blur (deterministyczne, parametry z klatkami
                kluczowymi fx.<i>.<param>), edycja listy z przemapowaniem klatek
  vfilters.py   filtry koloru Grafiki na klatkach wideo (LUT Pillow + macierz 3×4 + winieta Multiply), 8 presetów
  sync.py       synchronizacja dwóch nagrań po dźwięku
  audiofx.py    dB, wejście/wyjście, panorama, obwiednia, ducking (VAD), LUFS (BS.1770), true-peak,
                ogranicznik, NormalizedSource, odszumianie (Denoiser, build_denoised → FLAC w cache)
  playback.py   Player: RenderWorker (QThread), AudioWorker (QAudioSink), zegar = dźwięk
  export.py     export_sequence (H.264+AAC, wątki, kodery z listy, normalizacja 2-przebiegowa),
                export_many (kolejka – pomiń bieżący / anuluj wszystko, raport, unique_path „ (2)”),
                export_audio (WAV / MP3 po rozszerzeniu), prepare_denoise, measure_mix
studio_hd/ui/video/
  workspace.py      VideoWorkspace – cały tryb: akcje, menu, pasek, panele boczne, wstawianie
  timeline_view.py  oś czasu (rysowana ręcznie), nagłówki ścieżek, przeciąganie/przycinanie
  preview.py        PreviewWidget (ma hak .overlay do rysowania uchwytów)
  preview_edit.py   PreviewEditor – przesuwanie/skala/kadr/obrót klipów na podglądzie
  inspector.py      ClipInspector – panel „Właściwości”
  titles_panel.py   zakładka „Tytuły” – napis z animacją jednym kliknięciem
  fx_browser.py     zakładki „Przejścia” i „Efekty” – kafelki z miniaturą, przeciąganie (FX_MIME) i klik
  fx_inspector.py   grupy Właściwości: Przejście, Efekty (lista + parametry), Kolor (preset + 12 suwaków)
  export_dialog.py  VideoExportDialog + ExportSettings (wspólny widżet ustawień jakości), ExportRunner
  batch_export_dialog.py  „Eksportuj Shortsy…” – wiele sekwencji pionowych, wzorzec nazwy, postęp, raport
  markers_panel.py  Znaczniki i highlighty: kolumny, filtr zakresów, menu (Short, eksport zakresu, I/O, gotowe)
  layout_dialog.py, keymap.py (skróty Filmora/Camtasia), visuals.py
```

Tryb Grafika (stary kod) jest w `studio_hd/canvas`, `studio_hd/core`, `studio_hd/ui/*.py`.
`studio_hd/ui/main_window.py` przełącza tryby (`set_mode("video")`, `w.video` = VideoWorkspace).

### 3.1 Czas
- Wszystko w **tickach**: `TICKS_PER_SECOND = 705_600_000` (int, dzieli się przez typowe fps i częstotliwości).
  `s_to_ticks`, `ticks_to_s`, `frame_ticks(fps)`, `snap_to_frame`. Cięcia zawsze wyrównane do klatek.
- Sygnały Qt niosące ticki: `Signal(object)` (int64 nie mieści się w `int` Qt).

### 3.2 Model klipu
- `Clip(uid, media, start, src_in, src_out, stream, link, name, enabled, props)`.
  `duration` = długość **na osi** (`timemap.clip_duration`: z prędkością / stopklatką), `end = start + duration`.
  Długość materiału to `src_out - src_in`. Czas w pliku dla chwili osi: **zawsze** `timemap.src_time(c, t)`
  (nigdy `src_in + (t - start)`). Przycinanie/podział – `timemap.grow_start/grow_end/split_at`.
  `stream`: `"video"`, `"audio:<n>"`, `"element"` (wtedy `media == ""`, dane w `props["element"]`).
  `link` łączy obraz i dźwięk z jednego wstawienia.
- `props` – brak klucza = wartość domyślna (stare projekty się nie zmieniają). Klucze wizualne w
  `transform.VISUAL_DEFAULTS`: `rect [x,y,w,h]` (piksele sekwencji, przed obrotem), `rot`, `crop [l,t,r,b]`
  (ułamki źródła), `opacity` (0–100), `mask` (none/rounded/ellipse), `radius`, `border_width`,
  `border_color`, `shadow*`. Audio: `volume` (mnożnik), `muted` (wyciszony klip dźwięku); etap 6: `pan`
  (−1…1), `fade_in` / `fade_out` (ticki), `denoise` (0–1), `gain_norm` (dB z *Normalizuj klip*), klatki `volume`
  (mnożnik). Operacje: `edit.set_fades`, `edit.unlink/link`, `edit.audio_clips`. Odczyt stałej wartości
  przez `vprop(c, key)`; wartość w chwili t (klatki kluczowe) – `clip_rect(seq, c, pool, t)`, `clip_rot(c, t)`,
  `clip_opacity(c, t)`, `crop_of(c, t)`.
- Etap 5 – klucze czasu: `speed` (brak = 1, 0 = stopklatka), `len` (długość na osi przy speed≠1), `hold`
  (długość stopklatki), `reverse`. Klatki: `kf = {klucz: [[t_rel, wartość, krzywa], …]}` – t względem
  początku klipu, krzywa w klatce początkowej odcinka; klatki mogą leżeć poza klipem (podział nie zmienia
  obrazu). Animacje: `anim_in` / `anim_out` = `{"preset", "dur"}`, `anim_loop` = `{"preset", "phase"}`.
  Edycja wartości animowalnej z UI: `keyframes.apply_value(c, key, v, t_rel, tol)` (auto-klucz).
- `Track(uid, kind, name, clips, muted, locked, hidden, voice, music, solo, volume)`; `kind` ∈
  video/overlay/audio. `voice` i `music` wykluczają się (UI); `music` = ściszanie pod głosem.
  Kolejność `seq.tracks`: rysowanie od dołu do góry według `visible_at`.
- `Sequence`: rozmiar, fps (`fps_num/fps_den`), `sample_rate`, ścieżki, `markers` (lista dictów
  `{"uid","time","name","color","note"}`), `in_point/out_point`.
- Etap 8: znacznik z `"end"` = **highlight** (zakres [time, end); brak = punkt), `"short"` = uid sekwencji Shorta,
  `"done"` = opublikowany. Odczyt przez `edit.is_range / marker_span / find_marker`, zmiany `edit.add_range /
  update_marker(end=None → punkt) / set_marker_edge / move_marker`. Ripple delete i „Zamknij lukę” na
  `edit.main_track(seq)` przesuwają znaczniki. `Sequence.origin = {"seq", "seq_name", "marker", "name", "start",
  "end"}` – Short z highlightu (nazwy plików przy eksporcie seryjnym). Short = **kopia** klipów
  (`subseq.extract_range` tnie przez `edit.split`), nie sekwencja zagnieżdżona.
- Etap 7: `trans_in = {"kind", "dur", "dir"}` na **prawym** klipie cięcia (dwa przylegające klipy jednej
  ścieżki); okno `[cut − dur/2, cut − dur/2 + dur)`, długość ≤ krótszy klip. Brak materiału za cięciem =
  stopklatka (`timemap.src_time(c, t, extend=True)`), długość filmu się nie zmienia. Operacje w `edit.py`
  (split / delete / move / trim / speed…) wołają `fix_transitions` – przejście znika, gdy klipy przestają
  przylegać. `fx = [{"kind", "on", …parametry}]` (kolejność = kolejność działania), `color` = lista filtrów
  w formacie Grafiki (`core/filters`), `dim` (0–100, przyciemnienie). Edycja: `edit.add_transition /
  set_transition / remove_transition / default_transitions / add_effect / apply_color_preset /
  add_blur_background`.
- `MediaRef.facecam` – prostokąt kamerki w nagraniu (ułamki), zapisywany w projekcie.
- Projekt `.shd` (zip) – `core/project.py`; sekwencje i pula mediów w JSON; obrazy elementów pakowane do
  `assets/`. Nagrania wideo są **linkowane**, nie kopiowane.

### 3.3 Cofanie
- Każda zmiana sekwencji przez `ws.doc.edit(tekst, fn)` – migawka `seq.to_dict()` przed i po.
  `edit_merge(tekst, klucz, fn)` łączy kolejne zmiany z tym samym kluczem (pola liczbowe, Alt+strzałki).
  Przeciąganie: `begin()` → wiele `preview(fn)` → `commit(tekst)` / `cancel()`.
- `Clip.to_dict/from_dict` robią **deepcopy props** (od etapu 4) – zmiany w miejscu są bezpieczne.
- `restore()` podmienia `seq.tracks[:]` w tym samym obiekcie (widoki trzymają referencję) – nowe pola
  `Sequence` dopisz do listy w `restore()`.
- Od etapu 8 `Sequence.to_dict/from_dict` robią **deepcopy znaczników** (wcześniej zmiana znacznika w miejscu nie
  trafiała do historii). Zakres I/O nie jest w historii cofania (jak w Filmorze).

### 3.4 Kompozytor, podgląd, eksport
- `Compositor.render` skaluje malarza i rysuje w pikselach sekwencji; dla każdej ścieżki **jeden** (najwyższy)
  klip w czasie t (`visible_at`). Wideo dekodowane tylko w potrzebnej rozdzielczości. Elementy z bufora LRU.
- **Szybka ścieżka eksportu** (`direct_frame`): gdy jeden klip wypełnia kadr bez zmian (`is_identity`), klatka
  idzie z dekodera prosto do kodera. Każda nowa właściwość wizualna musi być uwzględniona w `is_identity`
  (nieznany klucz w `props` = nie identyczny; prędkość, odwrócenie, klatki i animacje wyłączają szybką ścieżkę).
- Etap 5 w kompozytorze: `_draw_clip` liczy geometrię w chwili t + `presets.anim_at`; napisy z animacją przez
  `ElementRenderer.render_anim` (osobny bufor LRU 256: odsłonięte znaki/słowa, 5 poziomów rozmycia).
  `VideoReader.frame(..., backward=True)` – bufor „wstecz” dla klipów odwróconych. `AudioMixer` przepróbkowuje
  klipy ze zmienioną prędkością (`_retimed`), stopklatka = cisza, `volume` z klatek per próbka.
- Etap 7: `transform.layers_at(seq, t)` → lista `Layer` (klip, slot dekodera, druga strona przejścia, postęp).
  W oknie przejścia obie strony rysowane do osobnych buforów i składane `TR.compose`; dwa odczyty z jednego
  pliku idą przez naprzemienne **sloty** czytników (klucz `(media, track.uid, slot)`). `direct_frame` jest
  wyłączony w oknie przejścia. Kolor: `VF.apply` na tablicy klatki (LUT + macierz, ~2–4 ms przy 960×540),
  winieta i błysk/`dim` jako nakładka Qt; glitch na tablicy, shake/blur w geometrii. Dźwięk: przenikanie
  równej mocy (cos/sin) w oknie przejścia na bezwzględnej siatce próbek (`TR.xfade_windows`).
  `is_identity` pomija `trans_in`, puste/wyłączone `fx`/`color` i `dim == 0`.
- Podgląd: `Player` – RenderWorker w QThread, „wygrywa najnowsze żądanie”; zegarem jest dźwięk.
- Eksport: `export_sequence(ExportJob)` w osobnym wątku; kolejność koderów NVENC → AMF → QSV → x264 →
  Media Foundation; konwersja do NV12 macierzą BT.709. Plik powstaje jako `.part.mp4`.
- `AudioMixer.mix(seq, start_sample, n, solo)` – miks 48 kHz stereo float32 na **bezwzględnej siatce
  próbek** (wynik nie zależy od wielkości porcji – podgląd = eksport; tak trzymaj każdy nowy efekt).
  Kolejność w klipie: odczyt → odszumianie (mieszanie z FLAC z cache) → głośność × `gain_norm` / obwiednia →
  wejście/wyjście → panorama → wygaszenia brzegów; potem × `track.volume`, ścieżki muzyki × ducking.
  Solo = parametr ∪ `track.solo`; mute ma pierwszeństwo. `mixer.levels` (szczyt, RMS na ścieżkę) →
  `Player.current_levels()` → wskaźniki na osi; w eksporcie `mixer.meter = False`.
- Odszumianie w tle: `ws.denoise` (`DenoiseJobs` w `workspace.py`), `ws.ensure_denoise(seq)`; eksport
  najpierw liczy brakujące pliki (`prepare_denoise`).

### 3.5 Interfejs – obowiązkowe zasady
- **Każdy tekst przez `tr("…")`** (`studio_hd/i18n`), polskie źródło, tłumaczenie w
  `studio_hd/i18n/en.json` (zapis `json.dumps(..., ensure_ascii=False, indent=2)`).
- **Każdy przycisk/pole ma podpowiedź**: `set_tip(widget, "Klucz")` + wpis w `TIPS` w `studio_hd/ui/tips.py`.
  Testy sprawdzają to funkcją `_all_buttons_without_tip` (`tests/test_ui.py`) – brak podpowiedzi = czerwony test.
- Akcje trybu Wideo definiowane w `keymap.py` (`KEYS`: id → (etykieta, skrót Filmora, skrót Camtasia)) i
  tworzone w `VideoWorkspace` (`self.actions_by_id[id]`). Ikony: `studio_hd/ui/icons.py` (nazwy jak „shape”,
  „phone”, „waves” – sprawdź, czy ikona istnieje, zanim jej użyjesz).
- Panele boczne trybu Wideo: zakładki `ws.side` (Właściwości, Znaczniki, Tytuły, Przejścia, Efekty).
- Etap 5: wszystko, co rysuje albo edytuje geometrię klipu w UI, liczy w czasie głowicy (`ws._t()`):
  `PreviewEditor._geom`, `ClipInspector._load_timed` (odświeżane przy ruchu głowicy przez `refresh_time`).
  Zaznaczony romb klatki na osi: `timeline.kf_sel` – akcja „Usuń klip” usuwa wtedy klatkę.
- Etap 6: `timeline.anchor` – ostatnio kliknięty klip; gdy to klip dźwięku, Właściwości pokazują tylko
  grupę *Dźwięk* tego klipu (`ws.selected_audio_clips()`), choć zaznaczona jest cała połączona para.
- Etap 7: zaznaczone przejście na osi – `timeline.trans_sel` (uid prawego klipu); Właściwości pokazują wtedy tylko
  grupę *Przejście*, Delete usuwa przejście. Upuszczenie kafelka (`FX_MIME`) → `timeline.fx_dropped` →
  `ws._on_fx_drop`. W testach nie zamykaj okna `w.close()` po zmianach – otwiera pytanie o zapis i test wisi.
- Etap 8: skróty **H** (`highlight` – początek/koniec, stan `ws._hl_start`, pasek `timeline.hl_pending`),
  **Ctrl+H** (`save_highlight` – I/O jako highlight). Shortsy: `ws.short_from_highlights(uids)` (okno) →
  `ws.create_shorts(uids, template, spans, names, **kw)` (bez okna – do testów); `ws.batch_export(run=False)`
  zwraca okno bez `exec`. Trafienia znaczników na linijce: `timeline._marker_part(pos)` → (uid, point/start/end/body).
  Okno eksportu i eksport seryjny dzielą `export_dialog.ExportSettings` – nowe ustawienie jakości dodawaj tam.
- Styl kodu: komentarze i docstringi po polsku, krótkie; `from __future__ import annotations`.

## 4. Testy i sprawdzanie

- `python -m pytest -q` (ok. 5–13 min, 229 testów po etapie 8). Pełny zestaw uruchamiaj w tle i zapisuj log do
  pliku: `python -m pytest -q -p no:cacheprovider > log 2>&1`.
- `tests/conftest.py` ustawia tymczasowe `STUDIOHD_DATA` i `STUDIOHD_NO_AUDIO=1`.
  **Nigdy nie dotykaj prawdziwej biblioteki użytkownika** – skrypty poza testami też ustawiają
  `STUDIOHD_DATA` na katalog tymczasowy.
- Próbki: `tests/media_samples.py` → `make_video(path, seconds, fps, size)` (czerwony obraz z ruchem + dźwięk),
  `make_wav(path, seconds, freq, vol)`. Okno: `_window(tmp_path)` z `tests/test_ui.py`.
  Pomocnik oczekiwania: `_wait(cond, ms)` w `tests/test_video_ui.py`.
- **Czekanie w testach/skryptach**: nie używaj jednego długiego `QTest.qWait` – głodzi wątek renderujący
  (GIL) i podgląd się nie odświeża. Pętla `app.processEvents(); time.sleep(0.01)`.
- Prawdziwe nagranie do sprawdzeń: `C:/Users/hdabe/Videos/2026-11-17 18-42-41.mp4` (1080p60, ~24,6 min,
  1 ścieżka audio – brak osobnej kamerki/mikrofonu do testów).
- Zrzuty bez okna: `QT_QPA_PLATFORM=offscreen` + `QT_QPA_FONTDIR=C:/Windows/Fonts`.
  Skrypt kończony `os._exit(0)` → uruchamiaj `python -u`, inaczej wydruki giną.
- Na koniec etapu: skrypt „smoke” na prawdziwym nagraniu (render klatek do PNG w scratchpadzie, obejrzyj je),
  pomiar czasu renderu, eksport krótkiego fragmentu.

## 5. Pułapki środowiska (Windows, Git Bash)

- Długie heredoki z Pythonem w Bashu potrafią się sypać („unexpected EOF”) – skrypt zapisz narzędziem Write do
  scratchpadu i uruchom `python plik.py`.
- Konsola pokazuje polskie znaki jako krzaki – pliki są w UTF-8, to tylko wyświetlanie.
- Git ostrzega o LF→CRLF – nieszkodliwe.

- swscale (PyAV `reformat`) przy szerokości docelowej niebędącej wielokrotnością 8 daje **niepowtarzalne** piksele
  na krawędzi (dwa dekodery tej samej klatki różnią się do ~60). Kompozytor dekoduje więc w szerokości
  wielokrotności 8 i skali zaokrąglonej do 1/16 (etap 7) – nie zmieniaj tego bez testu determinizmu.
- Pillow trzyma obraz RGB w 4 bajtach; `convert("RGB", macierz)` zostawia w czwartym 0 → `tobytes("raw", "RGBX")`
  daje przezroczystą klatkę. `vfilters.apply` ustawia alfę 255 (test presetów to sprawdza).

## 6. Jak prowadzić etap (lista kontrolna)

1. Przeczytaj ten plik, plik etapu i sekcję etapu w `PLAN-montaz-wideo.md`. Sprawdź `git log -3` i
   `git status` (powinno być czysto na `dev`).
2. **Pytania z sekcji „Do potwierdzenia” w pliku etapu zadaj użytkownikowi na początku** (jedno okno pytań).
3. Zrób model + logikę z testami, potem interfejs, potem tłumaczenia i podpowiedzi.
4. Pełny zestaw testów, smoke na prawdziwym nagraniu, aktualizacja planu, commit i push na `dev`.
5. W podsumowaniu dla użytkownika: co działa, co sprawdzono na prawdziwym nagraniu, czego nie.

## 7. Otwarte pytania do użytkownika (z wcześniejszych etapów)

2. Import przetłumaczonego SRT jako napisy – w planie „na później”?
3. ~~Lista 10 presetów animowanego tekstu (etap 5)~~ – zaakceptowana na początku etapu 5.
4. LICENSE także na `main`?
5. Repo `develoakment/studio-hd` jest **prywatne** (decyzja 2026-11-23) – czy upublicznić je przy wydaniu 2.0.0
   (wymóg GPL: źródła dla odbiorców instalatora – etap 11)?
