# Etap 5 – Animacje, zoom na fragment, prędkość klipu

Najpierw przeczytaj `docs/etapy/00-KONTEKST.md`. Szacunek: ok. 2,5 tygodnia pracy.
Wymaga: etapy 0–4 (jest). Od tego etapu zależą: 6 (obwiednia głośności używa klatek kluczowych),
7 (efekty animowane), 9 (wydajność).

## Cel

Klipy i nakładki przestają być statyczne: klatki kluczowe położenia/skali/obrotu/krycia/kadru, gotowe
animacje wejścia i wyjścia (jak „Behaviors” w Camtasii), 10 presetów animowanego tekstu, zoom na fragment
nagrania (jak „Zoom-n-Pan”), slow motion / przyspieszenie, stopklatka i odwrócenie klipu.

## Do potwierdzenia z użytkownikiem na początku

1. **Lista 10 presetów tekstu** (propozycja z planu): pop (wyskok), wjazd z boku, maszyna do pisania,
   słowo po słowie, podskok, potrząśnięcie, zanikanie + rozmycie, zoom z obrotem, neon/migotanie, odbicie.
   Czy każdy ma mieć wariant „wejście” i „wyjście”? (propozycja: tak, oprócz potrząśnięcia/neonu, które są
   „w trakcie”).
2. Dźwięk przy zmianie prędkości: (a) zmienia wysokość jak przyspieszona taśma (proste, domyślne),
   (b) zachowuje wysokość (time-stretch – wolniejsze, gorsza jakość przy 0,25×), (c) wycisz. Propozycja:
   (a) domyślnie + opcja „Wycisz dźwięk klipu”, (b) na później.
3. Krzywe klatek kluczowych: liniowa, ease in, ease out, ease in-out, sprężyna, odbicie, skok (bez
   przejścia). Wystarczy?
4. Odwrócenie klipu przy długich nagraniach jest kosztowne (dekodowanie wstecz po grupach klatek) – czy
   potrzebne w v1, czy można je odłożyć? Propozycja: zrobić, ale z ostrzeżeniem przy klipach > 60 s.

## Stan wyjściowy (co już jest)

- Właściwości wizualne klipu w `props` (`transform.py`): `rect`, `rot`, `crop`, `opacity`, maska, obrys, cień.
  Edycja na podglądzie (`ui/video/preview_edit.py`) i w panelu Właściwości (`ui/video/inspector.py`).
- `Clip.duration = src_out - src_in` – **brak prędkości**. Czas źródła liczony jako
  `c.src_in + (t - c.start)` w wielu miejscach (lista niżej).
- Elementy (napisy) renderowane przez `ElementRenderer` z buforem LRU 48 (klucz: json elementu + rozmiar).
- Brak modułu `keyframes.py`.

## Zakres

### A. Model czasu klipu (zrób jako pierwsze, z testami)

Nowy moduł `studio_hd/video/timemap.py` – **jedyne** miejsce przeliczania czasu:

```python
speed(c) -> float                      # props["speed"], domyślnie 1.0, zakres 0.25–4 (plus 0 = stopklatka)
clip_duration(c) -> int                # długość na osi: round((src_out-src_in)/speed), stopklatka: props["hold"]
src_time(c, t) -> int                  # czas w źródle dla czasu osi t (uwzględnia speed i reverse)
timeline_time(c, src) -> int           # odwrotność (potrzebna przy przycinaniu i synchronizacji)
```

- `Clip.duration` ma zwracać `clip_duration(self)` – wtedy `end`, `overlaps`, `Sequence.duration` działają same.
  **Uwaga:** dziś `duration` to różnica źródła i tak jest używane w kilku miejscach jako długość źródła –
  przejrzyj każde użycie.
- Miejsca do przepięcia na `src_time` / długość źródła (stan po etapie 4):
  - `video/compositor.py:111` (`direct_frame`) i `:162` (`_draw_video`) – czas klatki,
  - `video/compositor.py:266` (`AudioMixer.mix`) – próbki źródła; przy speed≠1 trzeba **przepróbkować**
    fragment (np. `np.interp` po indeksach; dla 0,25–4× wystarczy liniowa interpolacja + wygładzenie
    przed zmniejszaniem częstotliwości),
  - `video/edit.py:83–86` (`split`: offset w źródle = (t − start)·speed), `:108`, `:147`, `:229`, `:249`
    (`trim`: zmiana długości na osi ↔ zmiana źródła ·speed; limit materiału źródłowego),
  - `video/timeline.py:362` (`insert_media`), `video/sync.py:130` (przesunięcie po synchronizacji –
    zakłada speed 1, zostaw, ale odrzuć klipy ze speed≠1 z komunikatem),
  - `ui/video/timeline_view.py:766, 784` (miniatury i fala dźwięku na klipie – rozciągnij/ściśnij),
  - `ui/video/workspace.py:942` (klatka do okna kamerki).
- `transform.is_identity` – klip ze speed≠1, reverse, stopklatką lub klatkami kluczowymi **nie** idzie szybką
  ścieżką eksportu.
- Zmiana prędkości w panelu: klip zachowuje początek, zmienia długość; jeśli zachodziłby na następny klip –
  komunikat (jak przy przesuwaniu), bez nadpisywania.
- **Stopklatka** (Freeze frame): akcja „Stopklatka” (skrót do ustalenia, np. Alt+F / w Camtasii „Extend
  frame”): dzieli klip w głowicy i wstawia 2-sekundowy klip tej samej klatki (`props["speed"]=0`,
  `props["hold"]=ticki`, `src_in=src_out-1 klatka`), odpychając resztę (ripple) na tej ścieżce i połączonym
  audio (audio w stopklatce: cisza).
- **Odwrócenie** (`props["reverse"]`): `src_time` liczy od końca. Dekodowanie wstecz: `VideoReader` musi umieć
  zdekodować grupę klatek (od klatki kluczowej) i oddawać je od końca – osobny bufor „wstecz” (np. ostatnie
  2 GOP-y). Nagrania OBS mają klatkę kluczową co ~4 s → 240 klatek 1080p w pamięci przy pełnej rozdzielczości
  to ~2 GB, więc bufor trzymaj w rozdzielczości podglądu/eksportu i ogranicz do 1 GOP-a.

### B. Klatki kluczowe (`studio_hd/video/keyframes.py`)

- Zapis w klipie: `props["kf"] = {"rect": [[t, [x,y,w,h], "ease"], ...], "rot": [...], "opacity": [...],
  "crop": [...], "volume": [...]}` – **t względem początku klipu na osi** (przesunięcie klipu nie psuje
  animacji; przy przycięciu początku klatki trzeba przesunąć o deltę, przy podziale rozdzielić listę i dodać
  klatkę na granicy, żeby obie części wyglądały jak przedtem).
- `value_at(c, key, t_rel)` – interpolacja (liczby i listy po współrzędnych), przed pierwszą i po ostatniej
  klatce wartość stała. Krzywe: `linear`, `ease_in`, `ease_out`, `ease_in_out` (cubic), `spring`
  (tłumiona sinusoida), `bounce`, `hold`. Krzywa zapisana w klatce **początkowej** odcinka.
- `resolved_props(c, t_rel) -> dict` – props z podstawionymi wartościami w chwili t (plus animacje presetów,
  punkt C). **Kompozytor i `transform.clip_rect` dostają czas**: `clip_rect(seq, c, pool, t=None)`;
  `_draw_clip` używa `resolved_props`. `hit_test` i edytor podglądu też muszą liczyć w czasie głowicy.
- Rect a skala: animujemy `rect` (środek + rozmiar), więc skalowanie „od środka” wychodzi samo, gdy środek
  stały.

### C. Animacje wejścia/wyjścia i presety tekstu

- `props["anim_in"] = {"preset": "pop", "dur": ticki}`, `props["anim_out"] = {...}`,
  `props["anim_loop"] = {"preset": "shake", "amount": ...}` (w trakcie). Liczone **proceduralnie** przy renderze
  (nie zapisywane jako klatki) – po zmianie długości klipu same się dopasowują. Wynik: przesunięcie, skala,
  obrót, krycie, rozmycie, a dla tekstu „ile widać” (liczba znaków/słów).
- Moduł `studio_hd/video/presets.py`: słownik presetów `{id: (etykieta, funkcja(progress, params) -> zmiany)}`.
- Maszyna do pisania / słowo po słowie: `ElementRenderer` renderuje element z obciętym tekstem
  (`elements.with_text`) – klucz bufora zawiera liczbę widocznych znaków; tekst nie może „skakać” przy
  wyrównaniu do środka → renderuj pełny tekst dla rozmiaru, a niewidoczne znaki rysuj przezroczyście
  (albo oblicz układ raz i maskuj). Sprawdź, jak `TextItem.paint` układa tekst (`canvas/items/text.py`).
- Rozmycie (zanikanie + rozmycie): rozmyte wersje obrazu elementu w kilku poziomach (np. 4) w buforze,
  wybór najbliższego – bez rozmywania co klatkę.
- Neon/migotanie: krycie i poświata zależna od czasu (deterministyczny pseudolos z czasu, żeby eksport i
  podgląd były identyczne).
- Interfejs: w panelu Właściwości grupa **„Animacja”**: Wejście (lista + czas), Wyjście (lista + czas),
  W trakcie (lista). Podgląd presetu po najechaniu w liście byłby miły (opcjonalnie). Na osi czasu na klipie
  zaznacz wejście/wyjście (trójkąty na początku/końcu jak w Camtasii).
- Zakładka **„Tytuły”/„Animacje”** w panelu bocznym (Filmora): lista gotowych napisów z animacją do
  przeciągnięcia na oś – można zrobić prosto: przycisk na preset → wstawia napis z tym presetem.

### D. Klatki kluczowe w interfejsie (Camtasia)

- W panelu Właściwości przy polach Położenie/Skala/Obrót/Krycie/Kadr – przycisk ◆ „Dodaj klatkę kluczową”
  (podświetlony, gdy głowica stoi na klatce) i strzałki poprzednia/następna klatka.
- Gdy właściwość ma klatki, zmiana na podglądzie lub w panelu **tworzy/aktualizuje klatkę w głowicy**
  (auto-klucz); bez klatek – zmienia wartość stałą jak teraz.
- Na klipie na osi: romby klatek (przeciąganie w czasie, Delete usuwa, prawy przycisk → krzywa).
- Cofanie: przeciąganie rombu = jeden wpis (`begin/preview/commit`); pola liczbowe przez `edit_merge`.

### E. Zoom na fragment (Zoom-n-Pan)

- Akcja „Zoom na fragment” (skrót do ustalenia): na klipie wideo w głowicy dodaje klatki kluczowe `crop`
  (pełny kadr → wybrany prostokąt → trzymaj → powrót). Domyślnie: 0,5 s wjazd, 2 s trzymanie, 0,5 s wyjazd,
  krzywa ease_in_out.
- Na podglądzie prostokąt zoomu z zablokowanymi proporcjami kadru sekwencji (przeciąganie/skalowanie jak w
  `layout_dialog.RectPicker`), przycisk „Gotowe”.
- Kadr przy zoomie ×2 i więcej na 1080p traci ostrość – dekoder już dekoduje w potrzebnej rozdzielczości,
  sprawdź tylko, czy `_draw_video` nie zaokrągla rozmiaru za mocno.

### F. Prędkość w interfejsie

- Panel Właściwości → grupa „Prędkość”: 0,25× / 0,5× / 1× / 1,5× / 2× / 4× + pole, „Odwróć”, „Wycisz dźwięk”.
- Na klipie etykieta „0,5×” i inny wzór fali. Menu kontekstowe klipu: Prędkość ▸, Stopklatka, Odwróć.
- Slow motion z 60 fps do 30 fps efektywnie – opcjonalne mieszanie klatek (frame blending) na później.

## Pliki

Nowe: `video/timemap.py`, `video/keyframes.py`, `video/presets.py`, `tests/test_video_animation.py`.
Zmieniane: `video/timeline.py` (duration), `video/edit.py`, `video/compositor.py`, `video/transform.py`,
`video/elements.py`, `video/decoder.py` (wstecz), `ui/video/inspector.py`, `ui/video/preview_edit.py`,
`ui/video/timeline_view.py`, `ui/video/workspace.py`, `ui/video/keymap.py`, `ui/tips.py`, `i18n/en.json`.

## Testy (minimum)

- `timemap`: split/trim/move klipu 0,5× i 2× – zgodność źródła przed i po (klatka w tym samym miejscu),
  `Sequence.duration` po zmianie prędkości, stopklatka (ripple), reverse (pierwsza klatka = ostatnia źródła).
- Klatki kluczowe: interpolacja liczb i list, każda krzywa w 0, 0,5, 1; split klipu z klatkami zachowuje obraz
  (render przed i po podziale identyczny w kilku chwilach); trim początku przesuwa klatki.
- Kompozytor: krycie z klatek w połowie przejścia; `is_identity` fałsz przy klatkach/speed.
- Presety: każdy z 10 renderuje się bez błędu w 0/środku/końcu; maszyna do pisania – rosnąca liczba znaków,
  stały rozmiar.
- Audio: klip 2× daje dwa razy krótszy miks o tej samej energii; 0,5× – dłuższy.
- Eksport: krótka sekwencja z animacją i klipem 0,5× → liczba klatek = długość sekwencji.
- UI: auto-klucz z podglądu, ◆ w panelu, podpowiedzi wszystkich nowych przycisków.

## Sprawdzenie na prawdziwym nagraniu

Zoom na fragment 2× na nagraniu 1080p60, napis z presetem „pop” i „maszyna do pisania”, klip 0,5× i 2×,
stopklatka; render kilku klatek do PNG i pomiar czasu klatki (cel: podgląd ½ < 16 ms, pełny < 30 ms);
eksport 10 s – sprawdź liczbę klatek i synchronizację dźwięku.

## Pułapki

- Największe ryzyko: rozjazd obrazu i dźwięku po zmianie prędkości – testuj długość miksu i pozycję klatek.
- Bufor elementów LRU 48 przy animowanym tekście (każda liczba znaków = nowy wpis) – zwiększ albo osobny
  bufor dla animowanych.
- Migawki cofania rosną z `props["kf"]` – OK przy kilkuset klatkach, ale nie zapisuj klatek co klatkę filmu.
- Edytor podglądu musi znać czas głowicy (`ws._t()`), bo prostokąt klipu zależy od czasu.

## Prompt startowy dla nowego czatu

> Zaczynamy etap 5 Trybu Wideo w Studio-HD (gałąź `dev`). Przeczytaj
> `docs/etapy/00-KONTEKST.md` i `docs/etapy/ETAP-05-animacje.md`, zadaj mi pytania z sekcji „Do
> potwierdzenia”, potem realizuj etap zgodnie z plikiem. Na koniec commit i push na `dev`.
