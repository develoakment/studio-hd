# Tryb Wideo – kontekst dla nowego czatu

Ten plik czyta **każdy nowy czat** przed rozpoczęciem etapu. Razem z plikiem etapu (`ETAP-NN-*.md`)
zastępuje historię poprzednich rozmów. Plan ogólny i decyzje: `docs/PLAN-montaz-wideo.md`
(tabela „Ustalenia” w sekcji 1 jest wiążąca).

Stan na 2026-11-24: etapy 0–11 zrobione na `dev` (commit etapu 11: „Tryb Wideo, etap 11: pakowanie, jakość i wydanie
2.0.0”), wersja **2.0.0**, 269 testów przechodzi (+1 wydajnościowy `slow`, pomijany domyślnie). Merge do `main`, tag
`v2.0.0`, upublicznienie repo i GitHub Release – tylko na wyraźne polecenie użytkownika.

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
| `dev` | 2.0.0 (do wydania) | **cała praca nad Trybem Wideo** |

- Repozytorium: **`github.com/develoakment/studio-hd`** (prywatne do wydania 2.0.0, potem publiczne – decyzja
  2026-11-24), zdalne `origin`. Instalator: GitHub Releases, bez podpisu, z `SHA256SUMS.txt`.
- Pracuj na `dev`. Commit po zakończeniu etapu (albo gdy użytkownik poprosi), **potem `git push` na
  `origin dev`** (zgoda użytkownika z 2026-11-23). Na `main`, tagi i `--force` – tylko na wyraźne polecenie.
  Tytuł commita: `Tryb Wideo, etap N: <temat>`, w treści lista zmian, na końcu:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Wersje są w `studio_hd/__init__.py`, `pyproject.toml`, `packaging/installer.iss`,
  `packaging/version_info.txt` (wszystkie cztery naraz) + wpis w `CHANGELOG.md`. Adres źródeł: `studio_hd.SOURCE_URL`.
- Każdy etap kończy się aktualizacją jego sekcji w `docs/PLAN-montaz-wideo.md` (✅ + co zrobiono +
  liczba testów), tak jak etapy 0–4.

## 3. Architektura (stan po etapie 10)

```
studio_hd/video/                    (logika, bez widżetów)
  media.py      probe() → MediaInfo (fps, VFR, ścieżki audio z nazwami, obrót, kolor), cache miniatur/fal
  timeline.py   MediaRef/MediaPool, Clip, Track, Sequence; ticki; insert_media/insert_element
  edit.py       operacje: split, delete (ripple), move, trim, close_gap, znaczniki i zakresy (highlighty), snap,
                remove_track
  subseq.py     extract_range (fragment sekwencji → nowa sekwencja od 0), short_from_marker (highlight → Short 9:16)
  document.py   SequenceDocument: cofanie przez migawki (edit / edit_merge / begin-preview-commit)
  snapshot.py   StateCache (migawki współdzielą słowniki niezmienionych klipów), Freezer / freeze (kopie
                zamrożone dla wątków: indeks czasu + domknięcie sekwencji zagnieżdżonych)
  nesting.py    sekwencje zagnieżdżone: nest / unnest, can_nest (cykle), users, depth
  chapters.py   rozdziały YouTube ze znaczników: build, validate (0:00, ≥ 3, ≥ 10 s), text, format_time
  lru.py        LRU z limitem pozycji i bajtów (klatki, obrazy elementów, cienie)
  decoder.py    VideoReader (seek + dekodowanie do przodu, cache klatek ≤ 48 MB, gap/needs_seek), AudioReader,
                ReaderPool (zamyka czytniki nieużywane od 300 klatek), Prefetcher (czytnik przed cięciem w tle)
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
  playback.py   Player: RenderWorker (QThread), AudioWorker (QAudioSink), zegar = dźwięk; reset_readers (etap 10)
  proxy.py      pliki podglądowe: proxy_size (≤ 960×540), build (H.264, GOP 1 s, bez dźwięku, czasy z oryginału),
                find / attach / attach_existing, keyframe_interval, wanted (auto/always/never), cleanup (LRU), clear
  hwcheck.py    ocena sprzętu: measure (próbka 1080p60 – dekodowanie, składanie), rate/assess, summary, system_info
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
                    (sygnał notice – koder zapasowy), fallback_text
  proxy_jobs.py     ProxyJobs (kolejka proxy w tle, status → znaczek na osi), HwCheckJob (ocena w wątku), odczyt
                    ustawień: proxy_mode, proxy_limit_gb, hw_result / save_hw_result
  batch_export_dialog.py  „Eksportuj Shortsy…” – wiele sekwencji pionowych, wzorzec nazwy, postęp, raport
  markers_panel.py  Znaczniki i highlighty: kolumny, filtr zakresów, menu (Short, eksport zakresu, I/O, gotowe,
                    rozdział YouTube)
  chapters_dialog.py  „Rozdziały YouTube…” – tekst do opisu filmu, ostrzeżenia, Kopiuj / Zapisz .txt
  layout_dialog.py, keymap.py (skróty Filmora/Camtasia), visuals.py
studio_hd/video/selftest.py  (etap 11) test Trybu Wideo dla --selftest: próbka, sekwencja z przejściem i napisem,
                    eksport 2 s, liczba klatek, zapis/odczyt, wyjście dźwięku (check_audio_output)
studio_hd/ui/help_dialog.py  (etap 11) HelpDialog (F1: skróty Grafika / Wideo, Pierwsze kroki – FIRST_STEPS),
                    AboutDialog (GPL, SOURCE_URL, wersje bibliotek, license_path), TextFileDialog
packaging/          studio_hd.spec (wykluczenia i _DROP – co wycinamy z PySide6), build.ps1 (PyInstaller → selftest →
                    Inno Setup → SHA256SUMS), installer.iss, sandbox_test.ps1 (test w Windows Sandbox)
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
- Etap 9 – **sekwencje zagnieżdżone**: klip `stream="sequence"` (obraz, `SEQ_VIDEO`) albo `"seqaudio"` (miks,
  `SEQ_AUDIO`), `media` = uid sekwencji, `src_in/src_out` w jej czasie; `Clip.nested`. Sekwencję znajduje
  `MediaPool.find_sequence(uid)` (pula zna `project.sequences` przez `sequence_source`). `seq.media_uids()` ich
  nie zwraca, `seq.nested_uids()` – tak. Głębokość ≤ `MAX_NEST_DEPTH` (8), cykle blokuje `nesting.can_nest`.
  Wstawianie: `seq.insert_sequence(sub, at)`; zagnieżdżanie / rozbijanie: `nesting.nest / unnest` (wywołujący
  dopisuje nową sekwencję do projektu). Znacznik `"chapter": True` = rozdział YouTube (`edit.add_marker(...,
  chapter=True)`, kolor `edit.CHAPTER_COLOR`).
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
- Etap 9: migawka to `doc.state()` (`StateCache`) – słowniki **niezmienionych klipów są współdzielone** między
  migawkami (porównanie `==` w C), `restore` zostawia obiekty klipów, których słownik się nie zmienił. Migawek nie
  wolno zmieniać w miejscu. Kopia dla wątków: `snapshot.freeze(seq, pool)` / `Freezer` (Player) – ścieżki
  `frozen=True` z indeksem czasu (`Track.index()` → `TrackIndex`: bisect + maks. końców), `seq.nested` = kopie
  zagnieżdżonych. Żywa (edytowana) sekwencja nie ma indeksu – `layers_at` i miks działają na obu.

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
- Etap 9: eksport to **potok** – wątek składania (`comp.render` / `direct_frame`) → wątek konwersji YUV → koder i
  dźwięk w wątku eksportu (kolejki po `PIPE_DEPTH` klatek, `_Pipe` nie wisi przy błędzie/anulowaniu; `pts`
  ustawiane tuż przed kodowaniem). Czytniki: klucz `(ns, media, track.uid, slot)` – `ns` to ścieżka uid klipów
  sekwencji zagnieżdżonej. `Compositor.look_ahead` (eksport; podgląd tylko przy odtwarzaniu) – co 4 klatki
  `_look_ahead` patrzy 0,8 s naprzód i zleca `Prefetcher` czytnik ustawiony na pierwszej klatce nowego ujęcia;
  `_reader` podmienia go, gdy bieżący musiałby skakać (seek albo > 0,3 s dekodowania). Sekwencja zagnieżdżona:
  `render(..., transparent=True)` do bufora ARGB32 Premultiplied, ochrona przed cyklem `_stack`; dźwięk – miksery
  potomne `AudioMixer._children`.
- Pamięć (etap 9): bufor klatek czytnika ≤ 48 MB (eksport – 2 klatki), elementy 192 MB + animowane 160 MB,
  cienie 96 MB; bufor „wstecz” zwalniany po odtwarzaniu wstecz.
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
- Etap 9: dwuklik na klipie sekwencji → `timeline.nested_activated(uid)` → `ws.open_sequence(uid)` (stos
  `ws._trail`, przycisk „Wróć” `ws.parent_btn` / akcja `parent_seq`; wybór z listy sekwencji czyści stos). Akcje
  `nest`, `unnest`, `open_nested`, `chapter` (Ctrl+M), `chapters`; podmenu „Wstaw sekwencję” (`_fill_insert_menu`).
  Usunięcie sekwencji użytej jako zagnieżdżona jest blokowane. Eksport: pole „Zapisz rozdziały YouTube (.txt)”.
- Etap 10: eksport z UI przez `export.export_with_fallback` (koder zapasowy, `notice(zawiódł, następny)`), błąd kodera
  = `EncoderError` (podklasa `ExportError`; kodowanie przez `export._encode` – testy psują koder monkeypatchem). Stan
  koderów `encoders.json` (`mark_encoder`, `failed_encoders`, `reset_encoder_state`). `MediaRef.proxy` / `proxy_info`
  – tylko w pamięci (nie w `to_dict`). `Compositor.use_proxy` (domyślnie `not export`), `Compositor.source(ref)`;
  klucz czytnika obrazu to `(ns, media, track.uid, slot, tag)` – `tag` = `"proxy"` albo `""`. Ustawienia:
  `video/proxy_mode`, `video/proxy_cache_gb`, `video/hwcheck` (JSON), `video/hw_warned`. Okno Ustawień ma grupę
  „Tryb Wideo – podgląd i sprzęt”; po OK główne okno woła `ws.apply_video_settings()`. Workspace: `ws.proxies`,
  `ws.hwjob`, `ws.make_proxy(ref)`, `ws.clear_proxy_cache()`, `ws.maybe_hwcheck(force)`, `ws.hw_box` (komunikat).
  W testach `conftest` ustawia `STUDIOHD_NO_HWCHECK=1` i `STUDIOHD_NO_PROXY=1` (testy etapu 10 je zdejmują).
- Etap 11: F1 = `HelpDialog` (`main_window.show_shortcuts(page)`: graphics / video / start), „O programie” = `AboutDialog`.
  Raport błędu: `diagnostics.note("video", klucz=wartość)` dopisuje do `state.json` bieżącego `RunContext` (bez niego
  nic nie robi); `build_report` drukuje sekcję *Tryb Wideo* + `encoder_summary()` z `encoders.json`. Nowe dane do
  raportu dopisuj przez `diag.note`. `ExportJob.hw` (Media Foundation: sprzętowy MFT / programowy – ponowienie w
  `export_with_fallback`). Wersja spakowana kończy się przez `launch._exit` (`os._exit` – po Media Foundation sprzątanie
  interpretera dawało 0xC0000005).
- **Tłumaczenia pilnuje test** `tests/test_i18n.py`: każdy `tr("…")`, tabele tłumaczone w locie (dopisz nową tabelę do
  `ui_tables()`), zgodność `{…}` PL/EN i przechwytywanie `tr` w działającym oknie. Nowe okno – dopisz je do
  `test_runtime_texts_have_english`. Uwaga: modalne okna (`QMessageBox`, `batch_export()` bez Shortsów) w testach wiszą.
- Styl kodu: komentarze i docstringi po polsku, krótkie; `from __future__ import annotations`.

## 4. Testy i sprawdzanie

- `python -m pytest -q` (ok. 5–13 min, 247 testów po etapie 9). Pełny zestaw uruchamiaj w tle i zapisuj log
  do pliku: `python -m pytest -q -p no:cacheprovider > log 2>&1`. Testy `@pytest.mark.slow` (wydajność) tylko z
  `STUDIOHD_SLOW=1`.
- Pomiary wydajności: `tools/bench_video.py --media "C:/Users/hdabe/Videos/2026-11-1*.mp4"` (projekt 20 min, 400
  cięć, 10 ścieżek; `--only`, `--export plik.mp4`, `--long plik_2h.mp4`, `--json`); wyniki – `docs/ETAP9-pomiary.md`.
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
- Test koderów na dowolnym komputerze: `python -u tools/encoder_check.py [--media plik] [--report raport.txt]`.
- Na koniec etapu: skrypt „smoke” na prawdziwym nagraniu (render klatek do PNG w scratchpadzie, obejrzyj je),
  pomiar czasu renderu, eksport krótkiego fragmentu.
- Build: `powershell -ExecutionPolicy Bypass -File packaging\build.ps1` (ok. 2 min; wymaga Inno Setup 6). Selftest
  ręcznie: `python -m studio_hd --selftest DIR [auto,h264_mf,libx264]` albo na exe przez `Start-Process -Wait -PassThru`
  (exe okienkowy – zwykłe wywołanie nie czeka). Zmiany w paczce sprawdzaj selftestem na **zbudowanym exe** – część
  błędów (Media Foundation + Qt) występuje tylko tam.

## 5. Pułapki środowiska (Windows, Git Bash)

- Długie heredoki z Pythonem w Bashu potrafią się sypać („unexpected EOF”) – skrypt zapisz narzędziem Write do
  scratchpadu i uruchom `python plik.py`.
- Konsola pokazuje polskie znaki jako krzaki – pliki są w UTF-8, to tylko wyświetlanie.
- Git ostrzega o LF→CRLF – nieszkodliwe.

- swscale (PyAV `reformat`) przy szerokości docelowej niebędącej wielokrotnością 8 daje **niepowtarzalne** piksele
  na krawędzi (dwa dekodery tej samej klatki różnią się do ~60). Kompozytor dekoduje więc w szerokości
  wielokrotności 8 i skali zaokrąglonej do 1/16 (etap 7) – nie zmieniaj tego bez testu determinizmu.
- `os._exit` w skrypcie z otwartym oknem Trybu Wideo może skończyć się „access violation”, gdy w tle liczą się
  miniatury/fale (PyAV) – pliki zapisane wcześniej są w porządku; to nie błąd programu.
- Konsola Windows (cp1250) wywraca `print` ze znakami spoza strony kodowej („✓”, „¼”) – `PYTHONIOENCODING=utf-8`
  albo `sys.stdout.reconfigure(errors="replace")`.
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

2. ~~Import przetłumaczonego SRT~~ – „na później” (po 2.0), potwierdzone 2026-11-24.
3. ~~Lista 10 presetów animowanego tekstu (etap 5)~~ – zaakceptowana na początku etapu 5.
4. ~~LICENSE na `main`~~ – trafia tam przez merge 2.0.0 (tag `v1.0.0` bez zmian), 2026-11-24.
5. ~~Repo prywatne~~ – upublicznienie przy wydaniu 2.0.0 (2026-11-24), wydanie w GitHub Releases bez podpisu.
6. Test instalatora na czystym Windows (`packaging/sandbox_test.ps1` – wymaga włączenia Windows Sandbox) i raport
   `tools/encoder_check.py` z karty AMD/Intel – przed albo po wydaniu.
