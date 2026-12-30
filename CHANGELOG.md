# Zmiany

Format: wersja – data – co nowego. Numeracja: `MAJOR.MINOR.PATCH`; gałąź `main` = wydania, `dev` = następna wersja.

## 2.3.12 – (w przygotowaniu)

- **Aktualizacja jednym przyciskiem**: gdy przy starcie program znajdzie nową wersję, od razu – już nad oknem
  powitalnym – pokazuje okno z listą zmian ze wszystkich wersji nowszych od Twojej. **Aktualizuj** pobiera nową wersję
  (z paskiem postępu i sprawdzeniem sumy kontrolnej), pyta o zapis projektu, instaluje ją i uruchamia program ponownie;
  **Później** przypomni przy kolejnym sprawdzeniu, a **Pomiń tę wersję** – dopiero przy następnej wersji.
- **Eksport wielu sekwencji**: pasek całości idzie według klatek, a nie liczby plików – długi film nie kończy się już
  na 50 %, gdy po nim jest jeden krótki Short. Obok czasu do końca pliku widać czas do końca całej serii,
  a przygotowanie dźwięku (odszumianie, pomiar głośności) pokazuje swój postęp na pasku pliku.
- Poprawka: „zostało ok.” na początku eksportu nie jest już wielokrotnie zawyżone – czas przygotowania dźwięku nie
  wlicza się do szybkości eksportu (także w oknie eksportu jednego filmu).
- Poprawka: wklejanie (Ctrl+V) w Grafice mogło skończyć się błędem SHD-E-95DEF8, gdy przy kopiowaniu schowek był
  zajęty przez inny program. Kopiowanie próbuje teraz dłużej i mówi, gdy się nie uda, a **Wytnij** nie usuwa wtedy
  obiektów ani klipów.

## 2.3.11 – 2026-12-29

- Poprawka: zmiana parametru efektu (**Właściwości → Efekty**) mogła zamknąć program błędem SHD-N-C0000005. Pola
  parametrów nie są już tworzone od nowa po każdej zmianie, więc da się wpisać całą liczbę („42”, nie tylko „4”)
  i płynnie przeciągać suwak.

## 2.3.10 – 2026-12-29

- **„Opublikuj…”**: otwiera bieżący odcinek w Studio-HD Publikatorze (osobny program, który wysyła film i Shorts na
  YouTube). Przycisk jest na górnym pasku obok eksportu, w menu **Plik** i w oknie eksportu wideo po zapisaniu pliku
  w folderze odcinka. Działa dla projektów w folderze odcinka; bez Publikatora na komputerze w ogóle się nie pokazuje.

## 2.3.9 – 2026-12-23

- **Znaczniki prosto z OBS-a**: skrypt do OBS-a (**Ustawienia → OBS → Zapisz skrypt**) dodaje klawisze „znacznik”,
  „highlight – początek / koniec” i „rozdział”. Naciśnięte w trakcie nagrywania pojawiają się na osi czasu razem ze
  wstawianym nagraniem (jedno Ctrl+Z cofa całość). Działa z każdym formatem nagrań, z pauzą i z dzieleniem nagrania na
  pliki. Bez skryptu program wczytuje też rozdziały zapisane przez OBS w plikach Hybrid MP4 / MOV.
- **Odcinki z OBS-a**: przy starcie nagrywania OBS zakłada folder odcinka z następnym numerem – według tego samego
  szablonu co Studio-HD – i nagrywa do niego plik o tej samej nazwie („Odcinek 044”). Projekt z nagraniem i znacznikami
  na osi tworzysz potem z okna startowego, z **Plik → Odcinki z OBS…** albo przyciskiem na pasku stanu; przy okazji
  można dopisać tytuł. Folder nagrań ustawiony w OBS zostaje bez zmian.
- **„Nagraj nowy odcinek”**: przycisk w oknie skryptu OBS i klawisz, które od razu zaczynają nagrywanie. Zwykły start
  nagrywania działa tak, jak wybrano w oknie skryptu.
- **„Nagraj w wybranym projekcie…”**: klawisz i przycisk w OBS pokazują okno ze wszystkimi projektami (odcinki
  i zwykłe pliki .shd, ostatnio używane na górze, z wyszukiwaniem). Enter – OBS nagrywa do wybranego: do podfolderu
  nagrań odcinka albo obok pliku projektu, jako „Odcinek 044 (2)”. Po otwarciu tego projektu przycisk na pasku stanu
  wstawia nagranie na koniec osi razem ze znacznikami.
- **Własne schematy skrótów Trybu Wideo**: **Edytuj skróty…** (menu Wideo → „Schemat skrótów” albo **Ustawienia →
  Tryb Wideo → Montaż**) – zmiana skrótu każdej akcji, kilka skrótów na akcję, tworzenie, zmiana nazwy i usuwanie
  schematów. Program od razu pokazuje, że skrót jest już używany i przez którą akcję – można go przenieść;
  skrótów całego programu (np. Ctrl+S) nie da się zająć.
- Schematy wbudowane nazywają się teraz **Base 1** i **Base 2**; dotychczasowy wybór zostaje.
- Poprawka: tekst, klipy i obiekty skopiowane w Studio-HD (np. rozdziały na YouTube) zostają w schowku po zamknięciu
  programu. Raport skopiowany w oknie awarii da się też wkleić po **Uruchom ponownie** – wcześniej program, w którym
  go wklejano, zawisał.

## 2.3.8 – 2026-12-22

- **Miejsce bazowe animacji Social**: w **Ustawienia → Social media** na przykładowym kadrze ustawisz, gdzie i w jakim
  rozmiarze pojawia się każda animacja – osobno dla filmu 16:9 i pionowego Shorta 9:16 (z zaznaczonymi obszarami, które
  zasłania aplikacja). Miejsca używa zakładka Social i „Co X minut…”; w obu, i we Właściwościach animacji, jest
  odnośnik do tego ustawienia.
- **Domyślne Shortsy**: **Ustawienia → Tryb Wideo → Shortsy** – szablon bazowy, napisy, styl, tło i wzór nazwy Shorta
  (`{highlight}`, `{nr}`, `{źródło}`, `{projekt}`). „Napis u góry = nazwa highlightu” jest teraz domyślnie odznaczone.
- **Layout bazowy grafik**: **Ustawienia → Grafika** – layout, od którego zaczyna się nowa grafika, osobno dla formatów
  poziomych, pionowych i kwadratowych. Przy tworzeniu grafiki można go wyłączyć.
- **Sprawdzanie aktualizacji**: raz na dobę, kilka sekund po starcie, program sprawdza w tle, czy na GitHubie jest
  nowsza wersja. Jeśli jest – okno z numerem wersji, opisem zmian i przyciskami **Pobierz instalator** (pobieranie
  w przeglądarce; instalator aktualizuje program w miejscu), **Strona wydania**, **Pomiń tę wersję** i **Później**.
  Ręcznie: **Pomoc → Sprawdź aktualizacje…** (pokazuje też „Masz najnowszą wersję” albo powód błędu). Wyłączysz to
  w **Ustawienia → Ogólne → Aktualizacje**. Program wysyła tylko zapytanie o numer wersji – żadnych danych o Tobie,
  komputerze ani projektach; bez internetu nic się nie dzieje.

- **Szybsza biblioteka**: miniatury wczytują się w tle i tylko dla widocznych kafelków, więc wyszukiwanie z tysiącami
  wyników nie zacina programu; pamięć zajmowana przez miniatury ma limit.

## 2.3.7 – 2026-12-09

- **Kolekcje zagnieżdżone**: podfoldery importowanego albo synchronizowanego folderu stają się podkolekcjami –
  plik `Nagrania/Minecraft/Odcinek 1/a.mp4` z folderu o kolekcji „Nagrania” trafia do „Nagrania/Minecraft/Odcinek 1”.
  Kolekcja nadrzędna pokazuje też pliki swoich podkolekcji. Opcja „Podfoldery jako podkolekcje” w oknie importu
  folderu i w **Ustawienia → Biblioteka → Foldery synchronizowane** (domyślnie włączona; foldery już
  synchronizowane przechodzą na podkolekcje przy najbliższej synchronizacji). Podfolder usunięty z dysku zabiera
  swoją pustą podkolekcję.
- **Podkolekcje w całej bibliotece**: ukośnik w nazwie tworzy podkolekcję („Gry/Minecraft”), w menu kolekcji jest
  „Nowa podkolekcja w bieżącej…”. Zmiana nazwy i usuwanie obejmują całe drzewo, a zmiana nazwy może przenieść
  kolekcję („Gry” → „Archiwum/Gry”). W Trybie Grafika podkolekcje są wcięte na liście kolekcji, w bibliotece Trybu
  Wideo – gałęziami drzewa kategorii.
- Poprawka: po zmianie nazwy kolekcji folderu synchronizowanego nowe pliki trafiały do kolekcji o starej nazwie.

## 2.3.6 – 2026-12-07

- **Okno „Otwieranie projektu”**: po wybraniu projektu w oknie powitalnym od razu pojawia się mała karta z nazwą
  pliku, bieżącym etapem („Wczytywanie pliku projektu…”, „Rozpakowywanie obrazów: 4 z 12”, „Uruchamianie Trybu
  Wideo…”, „Otwieranie osi czasu: SHORT 4”…) i paskiem postępu. Znika dopiero, gdy okno programu jest narysowane –
  dotąd przez kilka sekund nie było widać żadnego okna i wyglądało to tak, jakby program się zamknął. Ma własny
  przycisk na pasku zadań. To samo przy tworzeniu nowego projektu wideo, odzyskiwaniu autozapisu, otwieraniu
  projektu z menu Plik i przy pierwszym przełączeniu na Tryb Wideo. Przy błędzie albo pytaniu o brakujące pliki
  karta chowa się i nie zasłania komunikatu.
- **Eksportuj wideo ▾**: strzałka przy przycisku eksportu otwiera menu – bieżąca sekwencja (Ctrl+E), „Eksportuj
  wszystkie sekwencje…” (wszystkie niepuste sekwencje po kolei, jednym kliknięciem), „Eksportuj zaznaczone
  sekwencje…” (lista z polami wyboru) i „Eksportuj Shortsy…”. Obie nowe pozycje są też w menu Wideo → Eksport.
- **Nazwy plików: „Projekt - Nazwa” i jeden wzorzec**: nowe pole **Ustawienia → Wideo → Eksport → Nazwa pliku**
  (domyślnie `{projekt} - {nazwa}`) nadaje nazwy wszystkiemu, co eksportujesz z sekwencji: filmowi, eksportowi
  wielu sekwencji naraz, klatce PNG, ścieżce głosu, napisom .srt (także „wszystkie języki”) i scenariuszowi .md.
  Dotąd eksport wielu sekwencji nazywał pliki według filmu źródłowego i highlightu, a napisy i scenariusz – samą
  nazwą sekwencji. Zmienne: `{projekt}`, `{nazwa}` (sekwencja), `{źródło}` (film źródłowy Shorta; dawne
  `{sekwencja}` nadal działa), `{highlight}`; pusta zmienna znika razem z separatorem. Pole nazwy w oknie eksportu
  wielu sekwencji zmienia ten sam wzorzec. Własny wzorzec ustawiony tam wcześniej zostaje.
- **Przewijanie osi czasu w poziomie**: poza paskiem pod osią i Shift+kółkiem działają teraz gładzik (przesunięcie
  dwoma palcami w bok) i kółko poziome myszy (pochylenie) – dotąd taki ruch przewijał ścieżki w pionie. Kółko nad
  linijką czasu zawsze przewija w poziomie, a przeciąganie środkowym przyciskiem myszy przesuwa widok w obu
  kierunkach.
- **Prędkość filmu razem z napisami**: zaznacz klip filmu i napisy nad nim, a potem zmień prędkość (menu klipu
  albo zakładka Prędkość, która teraz pokazuje się też przy kilku zaznaczonych klipach). Napisy, teksty i naklejki
  zostają w tych samych chwilach nagrania: ich początek, długość i klatki kluczowe przeliczają się jak czas klipu
  pod spodem. Napis, pod którym nie ma zmienianego klipu, zostaje w miejscu; gdy coś nachodziłoby na niezaznaczony
  bloczek, zmiana jest odrzucana.
- **Prędkość grupy (sekwencji zagnieżdżonej)**: klocek z „Zagnieźdź zaznaczone” ma teraz zakładkę Prędkość –
  obraz, dźwięk i napisy w środku przyspieszają razem. „Rozbij” zostawia kopie z tą samą prędkością i przeliczonymi
  napisami. Odwrócenia grupy nie ma.
- **„Rozciągnij górne bloczki do następnego”**: nowe pole w zakładce Prędkość (zapamiętywane). Po zmianie prędkości
  każdy zaznaczony napis wydłuża się do początku następnego bloczka na swojej ścieżce, ostatni – do końca klipu pod
  spodem, więc tekst nie znika w przerwach. Zmienia się tylko długość bloczka, animacje wejścia i wyjścia zostają.
  To samo bez zmiany prędkości: **Rozciągnij do następnego** w menu napisu, w menu Efekty i przyciskiem
  „Rozciągnij teraz”.

## 2.3.5 – 2026-12-06

- **Pliki z Eksploratora można upuścić na panel Media**: przeciągnięcie myszką nagrania, dźwięku albo obrazu
  z folderu na zakładkę Media / Audio dodaje je do biblioteki i do mediów projektu – tak samo jak „Importuj
  media”. Działa na siatce kafelków, na liście kategorii i na pasku nad nią (a w Trybie Grafika – na panelu
  biblioteki). Dotąd upuszczenie nic nie robiło. Plik jest zawsze kopiowany: Shift przy upuszczaniu nie usuwa
  już oryginału z folderu, a Eksplorator nie czeka zawieszony, aż skończy się import dużego nagrania.
- **Ctrl+Shift+→ / ← – dosuń do sąsiedniego klipu**: zaznaczone klipy przesuwają się jednym skokiem razem, aż
  pierwszy z nich dotknie następnego (albo poprzedniego) klipu na swojej ścieżce – np. żeby zamknąć przerwę po
  wycięciu fragmentu. Napisy i mniejsze bloczki nad dużym klipem zachowują swoje odstępy, połączony dźwięk jedzie
  razem z obrazem, w lewo klipy dochodzą najdalej do początku osi. Jedno Ctrl+Z cofa całe przesunięcie. Skróty
  są też w menu **Klip**.
- **Polskie litery w polach tekstowych**: AltGr+L, AltGr+S, AltGr+A… (ł, ś, ą, ę, ż, ź, ó, ć, ń) wpisują
  literę zamiast uruchamiać skrót programu – wcześniej np. „ł” w napisie przełączało łączenie obrazu i dźwięku
  (Ctrl+Alt+L). Gdy piszesz w polu tekstowym, skróty z Alt nie działają; Ctrl+S, Ctrl+Z i pozostałe skróty
  z samym Ctrl – tak jak dotąd.

## 2.3.4 – 2026-12-06

- **Własny pasek tytułu okna**: zamiast białego/szarego paska Windows okno główne ma ciemny, niższy pasek w kolorach
  motywu (ikona, nazwa projektu, minimalizuj / maksymalizuj / zamknij). Przeciąganie okna, dwuklik (maksymalizacja),
  przyciąganie do krawędzi ekranu, zmiana rozmiaru za krawędzie i menu systemowe (Alt+Spacja, klik w ikonę) działają
  jak dotąd. W tytule zamiast długiej pauzy jest półpauza: „Odcinek 5 – Studio-HD”. Okna dialogowe mają systemowy
  pasek, ale w kolorach motywu (Windows 11). Powrót do paska Windows: **Ustawienia → Wygląd → Okno** (po ponownym
  uruchomieniu).
- **Zakładki sekwencji znikały po wczytaniu projektu**: projekt zapisany w Trybie Grafika, a potem przełączony na
  Tryb Wideo, pokazywał pod osią czasu tylko „+” i „▾” – zakładki filmów i Shortsów były, ale miały 0 px wysokości.
  Teraz są widoczne od razu.
- **Klik w jeden z kilku zaznaczonych elementów zaznacza tylko jego** – na osi czasu (klipy) i na płótnie Grafiki.
  Wciśnięcie i przeciągnięcie nadal przesuwa całe zaznaczenie; Ctrl/Shift+klik działa jak dotąd, a klik w element
  grupy w Grafice nadal zaznacza całą grupę. Nie trzeba już klikać w puste miejsce, żeby odznaczyć resztę.
- **Znaczniki**: dwuklik na nazwie (albo notatce) na liście Znaczniki zmienia ją w miejscu. Dwuklik w pozostałych
  kolumnach – jak dotąd – przenosi głowicę i ustawia zakres I/O highlightu.

## 2.3.3 – 2026-12-05

- **Bloczek „Zadania w tle”** (Tryb Wideo): w prawym dolnym rogu osi czasu pojawia się mała karta z tym, co program
  robi w tle – **na jakim jest etapie**, pasek postępu, procent i **ile jeszcze zostało**. Przy **napisach z głosu**
  widać kolejne kroki: w kolejce → wczytywanie dźwięku → wczytywanie modelu (karta NVIDIA / procesor) →
  „Rozpoznawanie mowy · klip 2 z 5 · fragment 14 z 37” z **ostatnio rozpoznanym zdaniem** („Zdanie 52: „…””),
  przy dwóch językach także „Tłumaczenie na angielski (2/2)”, a na końcu „Gotowe – napisy: N”. Karta pokazuje też
  **wczytywanie mediów** (miniatury i fala dźwięku nowego nagrania), tworzenie plików podglądowych (proxy),
  odszumianie, pobieranie modeli mowy i ocenę sprzętu. Przycisk ✕ anuluje zadanie (napisy, pobieranie), strzałka
  zwija kartę do jednej linii ze wspólnym postępem (program to zapamiętuje). Krótkie zadania (np. miniatury już
  policzone wcześniej) nie migają kartą, a zakończone znikają po kilku sekundach. Eksport ma – jak dotąd – własne
  okno z postępem.

- **„Zgłoś problem”**: okno błędu (także okno awarii przy starcie) ma przycisk, który otwiera w przeglądarce
  formularz na stronie **studio-hd.hdabek.com** wypełniony raportem – kod błędu, wersja, system, opis błędu
  i końcówka logu. Przed wysłaniem widzisz całą treść, możesz ją poprawić albo usunąć i dopisać, co robiłeś;
  zgłoszenie wysyłasz sam. Z raportu znikają nazwa użytkownika, nazwa komputera, ścieżka katalogu domowego
  i adresy e-mail. Raport jedzie w części adresu, której przeglądarka nie wysyła do serwera; gdy nie zmieści się
  w linku, pełny raport trafia do schowka. To samo bez kodu błędu: **Pomoc → „Zgłoś problem…”**.

## 2.3.2 – 2026-12-04

- **Szablony folderów odcinka**: w oknie nowego projektu (Grafika i Wideo) sekcja **„Folder odcinka”** – szablon,
  folder bazowy, numer (podpowiadany jako następny wolny) i tytuł, z podglądem drzewa. Studio-HD tworzy np.
  „Odcinek 013 – Boss fight/” z podfolderami **Nagrania, Film, Shorts, Miniatury, Napisy, Głos** i od razu zapisuje
  w nim projekt (gdy projekt o tej nazwie już tam jest – proponuje jego otwarcie). Projekt pamięta role podfolderów:
  eksport sekwencji trafia do **Film**, sekwencje pionowe do **Shorts** (także w „Eksportuj sekwencje…” – pole
  „Według folderów odcinka”), eksport grafik i klatki PNG do **Miniatury**, napisy .srt, scenariusz i rozdziały do
  **Napisy**, nagrania komentarza i eksport głosu do **Głos**, a okno importu startuje w **Nagrania**. Import nagrania
  spoza folderu odcinka pyta: zostaw na miejscu / kopiuj / przenieś do Nagrania (z „Zapamiętaj wybór”). Własne
  szablony (wzór nazwy ze zmiennymi `{nr}`, `{tytuł}`, `{data}`, podfoldery z rolami, także zagnieżdżone) – nowa
  strona **Ustawienia → Szablony folderów**. Projekty bez szablonu działają jak dotąd.

- **Zaznacz klipy od głowicy w prawo / w lewo** (Tryb Wideo): **Ctrl+Alt+Shift+→** / **Ctrl+Alt+Shift+←** zaznacza
  klipy wszystkich ścieżek od głowicy do końca / od początku sekwencji, razem z klipem pod głowicą. W obu schematach
  skrótów; polecenia są też w menu Klip, Edycja i w menu prawego przycisku osi czasu.

## 2.3.1 – 2026-12-03

- **Ścieżka mikrofonu z nagrania OBS** (Tryb Wideo): nagranie z kilkoma ścieżkami dźwięku, w którym ścieżka nazywa
  się jak mikrofon („Mikrofon”, „Mikro”, „Mic/Aux”, „Głos”, „Komentarz”…), przy wstawianiu trafia od razu na
  **ścieżkę z głosem** – działa „Generuj napisy z głosu” (rozpoznawana jest tylko ta ścieżka, bez dźwięku gry)
  i ściszanie muzyki pod głosem. Dźwięk gry i Discord omijają ścieżkę z głosem; kolejne nagrania trafiają na te
  same ścieżki. Wszystkie ścieżki nadal są przypięte do obrazu.
- Ręcznie: nowa pozycja **„Ścieżka z głosem”** (zaznaczana) w menu prawego przycisku klipu dźwięku i nagłówka
  ścieżki (obok ikony mikrofonu w nagłówku i pola we Właściwościach). Wyłącznik automatu: Ustawienia → Mowa
  i napisy → „Rozpoznawaj ścieżkę mikrofonu w nagraniach z OBS”.
- **Instalator rozpoznaje aktualizację**: nie pyta o folder, na stronie „Gotowy do instalacji” pokazuje
  „Aktualizacja Studio-HD X → Y” i **nie zaznacza żadnego modelu mowy** – poza tymi, których poprzednia instalacja
  nie zdążyła pobrać (brak sieci, przerwanie). Model usunięty w Ustawieniach programu nie wraca przy aktualizacji,
  a aktualizacja ze starszej wersji nie proponuje już polecanego modelu (do 1,6 GB) jak przy pierwszej instalacji.
  Pobrane modele, jak dotąd, nie pobierają się drugi raz.
- **Okno Scenariusza** jest samodzielnym oknem – ma przycisk na pasku zadań i miejsce w Alt+Tab.

## 2.3.0 – 2026-12-02

- **Modele mowy w instalatorze**: nowa strona **„Rozpoznawanie mowy (napisy z głosu)”** opisuje każdy model po
  ludzku (rozmiar, jakość polskiego, szybkość na procesorze, dla jakiego komputera, czy tłumaczy na angielski) i
  zaznacza polecany – **large-v3 turbo** przy wykrytej karcie NVIDIA, **small** bez niej (nic, gdy jakiś model już
  jest). **Pakiet przyspieszenia NVIDIA** – osobne pole, tylko przy karcie NVIDIA, niezaznaczone. Pod listą: ile do
  pobrania i wolne miejsce na dysku.
- Zaznaczone modele pobierają się w trakcie instalacji (postęp, sprawdzanie SHA-256, „Przerwij”) do tego samego
  folderu, którego używa program – po instalacji napisy z głosu działają od razu, bez wchodzenia w Ustawienia.
  **Brak sieci nie przerywa instalacji** („Spróbować ponownie?” / pobierzesz później w Ustawieniach → Mowa i
  napisy). Przy aktualizacji pobrane modele są oznaczone „✓ zainstalowany” i nie pobierają się drugi raz.
- Instalacja cicha: **`/MODELS=small,medium,cuda`** (bez parametru – nic się nie pobiera).
- Odinstalowanie pyta **„Usunąć też pobrane modele rozpoznawania mowy (X GB)?”** – domyślnie **Nie** (przydadzą się
  po ponownej instalacji). Folder modeli przeniesiony w Ustawieniach nie jest ruszany.
- Okno instalatora jest wyższe (opisy modeli). Sam instalator nie urósł – modeli w nim nie ma.

- **Napisy w innym języku – bez klucza API** (Tryb Wideo). Dwie drogi:
  - **Whisper → angielski**: w oknie „Generuj napisy z głosu” nowy wybór **„Język napisów: jak w nagraniu /
    angielski / oba”**. Angielski trafia na osobną ścieżkę **„Napisy – Głos (EN)”** nad oryginałem, z własnymi
    czasami (Whisper dzieli zdania po swojemu); „oba” to dwa przebiegi modelu w jednym zadaniu, ze wspólnym paskiem
    postępu i jednym krokiem Ctrl+Z. Model large-v3 turbo nie tłumaczy – program sam bierze najlepszy zainstalowany
    model, który tłumaczy (medium / large-v3 / small…), a gdy żadnego nie ma – proponuje pobranie medium (1,5 GB).
  - **Tłumaczenie przez czat z AI** (Claude.ai, ChatGPT, DeepL – dowolny język): Scenariusz → **„Tłumacz z AI…”**
    albo prawy klik na nagłówku ścieżki napisów → **„Przetłumacz ścieżkę…”**. „Kopiuj do schowka” daje gotowe
    polecenie (zachowaj numery bloków, podział linii, nazwy gier i postaci; słownik z Ustawień) i napisy w blokach
    `## 1`, `## 2`…; „Otwórz Claude.ai” otwiera czat. Odpowiedź wklejasz z powrotem – program pomija wstęp, bloki
    kodu i komentarz czatu, pokazuje pary oryginał → tłumaczenie, brakujące numery (zostaną w oryginale) i za długie
    napisy. **„Utwórz napisy (EN)”** robi ścieżkę „<źródło> (EN)” z **tymi samymi czasami, stylem i animacjami**
    (jeden krok cofania); ponowne wklejenie zastępuje tylko napisy, których nie poprawiałeś ręcznie.
- Nowa ścieżka tłumaczenia jest **ukryta** (dwa języki w tym samym miejscu kadru by się nakładały) – włączasz ją
  okiem w nagłówku ścieżki, a eksport filmu bierze widoczne.
- **Scenariusz**: filtr **„Ścieżka napisów: wszystkie / …”** (zapamiętany dla każdej sekwencji) – zmiany w jednym
  języku nie ruszają drugiego. **„Zapisz .srt…”** zapisuje wybraną ścieżkę z kodem języka w nazwie
  („Odcinek 12.en.srt” – YouTube rozpoznaje język); przy „wszystkie” i kilku językach – każdy język do osobnego
  pliku. Także w menu nagłówka ścieżki: „Zapisz ścieżkę jako .srt…”.
- **Import `.srt`** (Scenariusz → „Importuj .srt…” albo Wideo → Scenariusz): nowa ścieżka napisów w stylu
  „Narracja”, kodowanie UTF-8 / UTF-8 z BOM / UTF-16 / Windows-1250, tagi `<i>` usuwane. Gdy plik ma tyle samo
  napisów co ścieżka w projekcie – może przejąć jej czasy, styl i animacje (tłumaczenie zrobione poza programem).
- **Ustawienia → Mowa i napisy → „Tłumaczenie przez czat z AI”**: czat do otwarcia (Claude.ai domyślnie, ChatGPT,
  DeepL) i **edytowalne polecenie** (`{lang}`, `{glossary}`) z przyciskiem „Przywróć domyślne polecenie”.
- F1 → Pierwsze kroki: „Napisy w innym języku”.

- **Napisy z głosu – rozpoznawanie mowy offline** (Tryb Wideo, Whisper): prawy klik na klipie głosu → **„Generuj
  napisy z głosu…”**, menu nagłówka ścieżki głosu albo przycisk w zakładce **„Głos”**. Zakres: ten klip, cała ścieżka
  głosu albo zakres I/O; okno pokazuje model, język nagrania i szacowany czas. Napisy trafiają na ścieżkę
  **„Napisy – Głos”** nad obrazem (styl „Narracja”), długie zdania są dzielone **dokładnie między słowami**, a całe
  generowanie to jeden krok **Ctrl+Z**. Ponowne generowanie zastępuje tylko napisy, których nie poprawiałeś ręcznie.
- **Działa na tym komputerze, bez internetu i bez opłat** – rozpoznawanie biegnie w osobnym procesie (program się nie
  zacina, a „Anuluj” przerywa od razu), kolejne klipy czekają w kolejce z paskiem postępu w zakładce „Głos”.
  Opcja **„Twórz napisy po nagraniu komentarza”** rozpoznaje każde nowe nagranie w tle.
- **Ustawienia → „Mowa i napisy”**: lista modeli (tiny, base, small, medium, large-v3 turbo, large-v3) z rozmiarem,
  jakością polskiego i szybkością; **pobieranie z wznawianiem** po przerwaniu i sprawdzaniem sumy SHA-256, usuwanie,
  zajęte miejsce i **zmiana folderu** (domyślnie `%LOCALAPPDATA%\StudioHD\models`, pliki przenoszone od razu).
  Model domyślny: **large-v3 turbo** z kartą NVIDIA, **small** na procesorze.
- **Pakiet przyspieszenia NVIDIA** (opcjonalny, 1,2 GB pobierania): biblioteki cuBLAS i cuDNN z oficjalnych pakietów
  NVIDIA. Na RTX 5060 Ti 10 min mowy rozpoznaje się w ok. 30 s (model turbo), na procesorze ok. 1,5 min (model small).
  Błąd karty graficznej → program sam przechodzi na procesor.
- **Słownik**: nazwy gier, postaci i nicki po przecinku – model zapisze je poprawnie („Shadowheart” zamiast
  „Shadow of Art”). Język nagrania (domyślnie polski albo „Wykryj automatycznie”) i dzielenie po słowach – wspólne
  dla wszystkich projektów.
- **Mniej zmyślonych napisów**: własne wykrywanie mowy dopasowane do głośności nagrania (ciche komentarze z OBS),
  odrzucanie typowych „halucynacji” Whispera na ciszy i dźwiękach gry („Dzięki za oglądanie!”, „Napisy stworzone
  przez społeczność…”) oraz powtórzeń.
- Selftest sprawdza silnik rozpoznawania mowy (CTranslate2, liczba kart CUDA, proces rozpoznawania, a gdy jest
  zainstalowany – prawdziwy model). Instalator urósł o ok. 20 MB (silnik CTranslate2); modele nie są w instalatorze.

(Etap 29 był przygotowywany jako 2.2.9 – wydany razem z etapami 30–31 jako 2.3.0.)

## 2.2.8 – 2026-12-02

- **Nagrywanie komentarza z mikrofonu** (Tryb Wideo): przycisk **●** pod podglądem, **Ctrl+Shift+R** (oba schematy
  skrótów) albo zakładka **„Głos”** w bibliotece. **● przy lecącym filmie** zaczyna komentarz od razu – bez
  zatrzymywania i odliczania – a klip ląduje na osi **dokładnie tam, gdzie padły słowa** (start liczony z zegara
  podglądu, nie z chwili kliknięcia). Drugie ● kończy komentarz i film gra dalej, **Spacja** kończy i zatrzymuje,
  **Esc** odrzuca nagranie. Przy zatrzymanym filmie – odliczanie 3-2-1 na podglądzie i nagrywanie od głowicy.
- **W trakcie nagrywania** na osi rośnie czerwony klip „● Nagrywanie…” z falą na żywo, w kadrze świeci „● REC 0:12”,
  a ścieżki z głosem są wyciszone (opcja **„Wycisz cały dźwięk”** – do nagrywania bez słuchawek; przy pierwszym
  nagraniu podpowiedź o słuchawkach). Skok głowicy (klik na linijce, J / L, pętla) najpierw kończy komentarz,
  klik na osi pyta „Zatrzymać nagrywanie?”, podobnie zmiana zakładki sekwencji. Podgląd z inną prędkością przełącza
  się na 1×.
- **Zakładka „Głos”**: wybór mikrofonu (z odświeżaniem listy), wskaźnik poziomu z ostrzeżeniem „Za głośno”, czułość
  25–400 %, **Test mikrofonu** (sam wskaźnik), duży przycisk ● Nagraj / ■ Zatrzymaj z czasem i nazwą pliku.
  Ostrzeżenie, gdy mikrofon nic nie słyszy (wyciszony albo zablokowany w ustawieniach prywatności Windows).
- **Duble**: nagranie w miejscu, gdzie już jest głos, trafia na nową ścieżkę **„Głos 2”** (oba zostają – wybierzesz
  lepszy); opcja **„Nadpisz fragment”** tnie stary głos w tym zakresie (bez rozsuwania osi i bez ruszania obrazu).
  **„Nagrywaj tylko w zakresie I/O”** – odtwarzanie od 2 s przed In, nagranie od In do Out i automatyczny stop.
- **Normalizacja po nagraniu** (domyślnie włączona): głośność mierzona w trakcie nagrywania, korekta do −14 LUFS w tym
  samym kroku cofania. Każde nagranie to jeden krok **Ctrl+Z** („Nagraj głos”) – plik zostaje na dysku.
- **Pliki**: WAV 48 kHz mono 16-bit (24-bit w Ustawieniach) obok projektu, w folderze **„<nazwa> – nagrania”**
  („Głos 001.wav”…). Projekt jeszcze niezapisany nagrywa do folderu danych programu, a „Zapisz jako” proponuje
  przeniesienie nagrań obok projektu. Nagranie trafia też do biblioteki (Dźwięk → Projekt).
- **Ustawienia → Tryb Wideo → „Nagrywanie głosu”**: mikrofon, folder nagrań, format 16 / 24-bit, opóźnienie
  mikrofonu (ms) i przypomnienie o słuchawkach.
- **Voice to text – przygotowane**: opcja „Twórz napisy z nagrania” i „Generuj napisy z głosu…” w menu klipu głosu
  są jeszcze wyszarzone („wkrótce”). Logika jest gotowa: rozpoznane zdania staną się napisami scenariusza w nowej
  linii **„Napisy – Głos”** nad obrazem (styl „Narracja”, najwyżej 2 linijki), a ręcznie poprawione napisy przetrwają
  ponowne generowanie.
- Selftest sprawdza wejście dźwięku (lista mikrofonów i 0,5 s nagrania z domyślnego); brak mikrofonu nie jest błędem.

## 2.2.7 – 2026-12-02

- **Kilka filmów w jednym projekcie – zakładki sekwencji** (Tryb Wideo): pod osią czasu jest pasek zakładek, jak
  plansze w Grafice. Film i jego Shortsy leżą w jednym pliku projektu i przełączasz je jednym kliknięciem albo
  **Ctrl+Tab / Ctrl+Shift+Tab**. **×** (albo **Ctrl+W**, środkowy przycisk myszy) zamyka zakładkę – sekwencja zostaje
  w projekcie. **▾** pokazuje wszystkie sekwencje w grupach Filmy / Shortsy / Zagnieżdżone (✓ – otwarte), klik
  otwiera zamkniętą; „Otwórz wszystkie Shortsy”, „Zamknij wszystkie oprócz bieżącej”. **+** – nowa sekwencja,
  nowa pionowa 9:16 albo kopia bieżącej. Zakładki przeciągniesz, żeby zmienić kolejność.
- **Każda zakładka pamięta miejsce pracy**: głowicę, powiększenie, przewinięcie osi i zaznaczone klipy – także po
  zapisie i ponownym otwarciu projektu (otwarte zakładki, ich kolejność i aktywna zapisują się w pliku). Samo
  przełączanie zakładek nie oznacza projektu jako zmienionego.
- **Zmień nazwę** (dwuklik na zakładce, Ctrl+Z ją przywraca) i **Duplikuj sekwencję** (pełna, niezależna kopia w
  nowej zakładce za oryginałem) – też w menu zakładki (prawy przycisk) obok Ustawień sekwencji, Eksportu, Zamknij /
  Zamknij inne i Usuń. „•” przy nazwie – sekwencja ma niezapisane zmiany.
- **Shortsy zostają w projekcie filmu**: Short z highlightu otwiera się w nowej zakładce (kilka naraz – każdy w swojej,
  aktywny pierwszy), a Ctrl+S zapisuje ten sam plik – nie ma już pytania o nowy projekt „… – Shorts.shd”.
  Sekwencje zagnieżdżone nie dostają zakładki, dopóki nie otworzysz ich dwuklikiem na klipie.
- **Kopiuj / Przenieś do sekwencji** (prawy przycisk na klipie, menu Edycja, menu Wideo → Sekwencje): zaznaczone
  klipy – z dźwiękiem, efektami, animacjami, przejściami między nimi i highlightami z zakresu – lądują **na końcu**
  wybranej sekwencji projektu albo **w miejscu jej głowicy** (zajęte miejsce → nowa ścieżka, jak przy Ctrl+V). Inne
  kl/s – cięcia wyrównane do klatek celu; klip 16:9 trafia do Shorta 9:16 bez zmian kadru.
- **Przeciągnij klip na zakładkę** innej sekwencji: bez klawisza – przeniesienie na jej koniec, z **Ctrl** – kopia;
  zakładka-cel się podświetla, a ty zostajesz w bieżącej. Przeniesienie zostawia w źródle lukę (jak Ctrl+X); Ctrl+Z
  cofa osobno w każdej zakładce („Wklej z …” w celu, „Przenieś do …” w źródle). Kafelek biblioteki albo plik
  upuszczony na zakładkę – przejście na nią i wstawienie na końcu.
- **Nowa sekwencja z zaznaczenia, z zakresu I/O albo z highlightu** (np. 20-minutowy film z 2-godzinnego nagrania) –
  ten sam rozmiar i kl/s, zawartość od 0, otwiera się w nowej zakładce. Menu highlightu (linijka i panel
  Znaczników): „Kopiuj highlight do sekwencji ▸”; prawy przycisk na pustej linijce – zakres I/O.
- **Highlight ↔ Short w obie strony**: dwuklik w kolumnie „Short” panelu Znaczników (albo „Otwórz Shorta” w menu
  highlightu) przechodzi do zakładki Shorta, a menu zakładki Shorta → **„Pokaż highlight w źródle”** wraca do filmu
  z zaznaczonym highlightem i głowicą na jego początku. Lista ▾ grupuje Shortsy według filmu: „Shortsy z „…””.
- **Short pamięta szablon** (układ, styl napisów, rozmyte tło, napisy): prawy przycisk na highlighcie → **„Dodaj do
  Shorta ▸”** przerabia go tym samym szablonem i dokleja na końcu Shorta (napis u góry zostaje z pierwszego), a po
  poprawce zakresu highlightu w filmie **„Utwórz ponownie z highlightów…”** składa Shorta od nowa – z ostrzeżeniem,
  że ręczne zmiany w nim znikną, i jednym krokiem Ctrl+Z w jego zakładce. Usunięty highlight jest pomijany. Shortsy
  z wcześniejszych wersji nie mają przepisu – te polecenia są dla nich wyszarzone.
- **Status „opublikowany” ✓** na zakładce i w ▾: menu zakładki → „Oznacz jako opublikowany” (każda sekwencja, też
  film poziomy). Jest spójny z „Gotowe (opublikowane)” highlightów w panelu Znaczników – zmiana w jednym miejscu
  zmienia drugie. Usunięcie Shorta zdejmuje powiązanie z highlightów (Ctrl+Z w filmie je przywraca).
- **„Eksportuj sekwencje…”** (dawniej „Eksportuj Shortsy…”, ta pozycja w menu Shorts otwiera to samo okno z filtrem
  Shortsy): filtr Shortsy / Poziome / Wszystkie / Otwarte zakładki, lista w grupach jak ▾, kolumny rozmiar, długość,
  ostatni eksport. Jedne ustawienia jakości, ale **każdy plik w rozdzielczości i kl/s swojej sekwencji** (Shorty
  1080×1920 i film 1920×1080 w jednej kolejce) – albo krótszy bok 1080 / 720 px.
- **Pamięć eksportu**: projekt zapisuje, kiedy i dokąd wyeksportowano każdą sekwencję (okno eksportu całej sekwencji
  i eksport seryjny). Podpowiedź zakładki: „Wyeksportowano 12:31 – plik.mp4”; **↻** przy nazwie – sekwencja zmieniła
  się od eksportu (zmiana nazwy i ✓ się nie liczą, Ctrl+Z do stanu z eksportu – ↻ znika). W oknie eksportu: **„Zaznacz
  zmienione od eksportu”** i „Pokaż w folderze”.

## 2.2.6 – 2026-12-01

- **14 nowych layoutów w Studiu graficznym** (panel Layouty, okno „Nowa grafika”), opartych na najczęściej
  klikanych układach miniatur: osoba w ok. 1/3 kadru i krótki hook do 3 słów, jeden wskaźnik zamiast kilku.
  **YouTube:** Twarz po lewej + hook, Wielka liczba, Kontra (VS), Zakreślone + strzałka, Dobrze / Źle, Sam obraz +
  odznaka, Poradnik ze zrzutem, Pytanie / zagadka – napisy omijają róg z czasem trwania filmu. **TikTok / Shorts:**
  hook w białej ramce, seria / część 2, przed / po w pionie, twarz + dymek, lista kroków, wielka liczba – tytuł
  w środkowym pasie, z dala od opisu i przycisków.
- **Okładka TikTok pokazuje przycięcie siatki profilu** (3:4 i 1:1), tak jak okładka rolki Instagram.

- **Strzałka odręczna** (Grafika → Pisak → „Strzałka odręczna”): ogon strzałki rysujesz jak pędzlem, od początku
  do miejsca, w które ma wskazywać – grot dokleja się sam, skierowany wzdłuż końcówki linii (widać go już w trakcie
  rysowania). Drżenie ręki jest wygładzane. Grot na końcu albo na obu końcach i jego wielkość ustawisz na pasku
  opcji pisaka i we Właściwościach; kolor, gradient i grubość jak w pisaku. Strzałkę, jak każde zaznaczenie,
  zapiszesz jako asset (Ctrl+Alt+S) i wstawisz w innym projekcie albo w trybie Wideo (Biblioteka → Elementy).

- **Animacje social media co X minut** (zakładka Social → „Co X minut…”, menu Wideo → Wstaw): wzór rozkłada
  animacje w stałym rytmie przez cały film na osobnej ścieżce **Social** – np. Subskrybuj co 5 minut, pierwsza po
  minucie. Kilka zaznaczonych animacji idzie po kolei w kółko (Subskrybuj → Like → Dzwonek…), do wyboru platforma,
  język i zapas przed końcem filmu (żeby nie zasłaniać ekranu końcowego); okno od razu pokazuje, kiedy się pojawią.
  Animacje biorą profil, wersję językową i zapisane domyślne z tego komputera i dają się edytować jak każda inna.
  Ponowne „Wstaw” (np. po dograniu materiału) zastępuje poprzednio rozłożone, „Usuń rozłożone” zdejmuje je razem
  ze ścieżką; ręcznie wstawione animacje zostają. Ostatni wzór zapamiętuje się na tym komputerze.

- **Animacje social media w wersjach językowych:** napisy w 9 językach (polski, angielski, niemiecki, hiszpański,
  francuski, włoski, portugalski, czeski, ukraiński) – SUBSKRYBUJ / SUBSCRIBE / ABONNIEREN…, także słowo przy
  liczbie subskrybentów i format licznika. Język wybierasz w zakładce Social (obok platformy), a każda animacja ma
  własny – zmienisz go we Właściwościach → Social, także **dla wszystkich animacji w sekwencji naraz** (np. do
  eksportu wersji filmu w innym języku). Własne teksty poprzedniego języka zostają w klipie i wracają po
  przełączeniu z powrotem.
- **Zapis na tym komputerze:** Właściwości → Social → **Zapisz jako domyślne** zapamiętuje wygląd animacji (kolory,
  kursor, dzwonek, licznik, chwilę kliknięcia…) i jej teksty w bieżącym języku – każda nowa animacja tego rodzaju
  na tej platformie zaczyna od nich, a miniatury w zakładce Social je pokazują. „Usuń zapisane domyślne” wraca do
  ustawień fabrycznych.
- **Ustawienia → Social media → Teksty animacji:** język nowych animacji i własne teksty każdej wersji językowej
  (Subskrybuj, Obserwuj, Udostępnij, Zapisz, Dzwonek, komentarz…) dla wszystkich nowych animacji; usuwanie
  wszystkich zapisanych domyślnych.

- **Menu Wideo pogrupowane w kategorie** (Eksport, Wstaw, Scenariusz, Klip, Efekty, Dźwięk, Shorts, Znaczniki
  i zakres, Odtwarzanie, Oś czasu, Sekwencje); na końcu „Pokaż wszystkie” z pełną listą poleceń, jak dawniej.

## 2.2.5 – 2026-11-29

- **Animacje social media** (Tryb Wideo, nowa zakładka biblioteki **Social**): Subskrybuj / Obserwuj z kursorem
  (przycisk zmienia kolor i tekst, dzwonek się kołysze), przycisk z błyskiem, karta kanału z awatarem, nazwą,
  @handle i liczbą subskrybentów, awatar z plusem (TikTok / Instagram), reakcje – like z licznikiem, komentarz,
  udostępnij, zapisz, dzwonek – oraz pasek Like + Subskrybuj + Dzwonek. Kolory i teksty dla YouTube, TikToka,
  Instagrama, Facebooka i Twitcha; ikony własne, bez logotypów. Animacja rysuje się klatka po klatce (podgląd =
  eksport), a położenie, skala, wejście/wyjście i efekty działają jak dla każdej nakładki.
- **Ustawienia → Social media:** awatar, nazwa kanału, @handle i liczba subskrybentów – wspólny profil i osobno dla
  każdej platformy. Profil jest kopiowany do wstawionej animacji, a awatar zapisuje się w pliku projektu.
- **Właściwości → Social:** szablon, platforma, teksty przed i po kliknięciu, komentarz, kolory, kursor, dzwonek,
  licznik, chwila kliknięcia, „Pobierz profil z Ustawień” i osobny awatar dla klipu.
- **Długość napisu scenariusza** (Ustawienia → Tryb Wideo → Nowe napisy): ile trwa nowy blok scenariusza – wstawiony
  na osi (T / G) i dodany z okna Scenariusza. Domyślnie jak dotąd 3 s, do wyboru od 0,5 do 60 s.
- **Scenariusz:** Ctrl+S w oknie Scenariusza działa jak „Zastosuj” (obok Ctrl+Enter).
- **Poprawka:** przy długim scenariuszu „Zastosuj” i odświeżenie (także po zmianie na osi czy zapisie) nie
  przesuwają już tekstu – widok i kursor zostają w tym samym miejscu.

## 2.2.4 – 2026-11-29

- **Poprawka:** panele Trybu Grafika (Assety, Edycja, Warstwy) znikały w każdym nowym projekcie i trzeba było je
  włączać od nowa. Wybór z menu Widok (albo krzyżykiem na panelu) jest teraz zapamiętywany jako ustawienie
  i przywracany przy nowym projekcie, przy otwarciu okna i po powrocie z Trybu Wideo.
- **Short jako nowy projekt:** po utworzeniu Shorta (z highlightu albo szablonem pionowym) pierwszy zapis idzie przez
  „Zapisz jako” z podpowiedzią „<nazwa> – Shorts.shd” obok oryginału – pierwotny projekt zostaje bez zmian.
- **Usuwanie jednego punktu zakresu** (Tryb Wideo): „Usuń początek zakresu” (Alt+I) i „Usuń koniec zakresu” (Alt+O)
  w obu schematach skrótów i w menu sekwencji – drugi punkt zakresu zostaje na miejscu.

## 2.2.3 – 2026-11-28

- **Poprawka:** po zamknięciu programu (np. samego okna powitalnego) pojawiało się okno awarii
  `SHD-N-C0000005` (naruszenie pamięci), choć wszystko zostało zapisane. Błąd powstawał przy zwalnianiu bibliotek Qt
  już po poprawnym zakończeniu – program kończy się teraz z pominięciem tego kroku, a nadzorca nie zgłasza awarii,
  która wystąpiła dopiero po poprawnym zamknięciu (zostaje tylko wpis w logu).

## 2.2.2 – 2026-11-28

- **Domyślna animacja nowych napisów** (Tryb Wideo): we Właściwościach → Animacja przy Wejściu i Wyjściu przycisk
  „Ustaw jako domyślną” zapamiętuje bieżącą animację razem z czasem trwania. Dostaje ją każdy nowy napis – Ctrl+T,
  T / G scenariusza, wklejony tekst, nowe bloki z okna Scenariusz (Tytuły zostają z własnymi animacjami). Już wstawione
  napisy się nie zmieniają. „Brak” + „Ustaw jako domyślną” czyści domyślną; podgląd i zmiana także w Ustawieniach →
  Tryb Wideo → Nowe napisy.

## 2.2.1 – 2026-11-28

- **Scenariusz** (Tryb Wideo): napisy do opowiadania historii wstawiasz jednym klawiszem w miejscu głowicy – **T**
  napis narracji (biały), **G** napis o grze (żółty). Działa też w trakcie odtwarzania: stukasz w rytm wypowiedzi,
  poprzedni napis kończy się w tej chwili, a nowy ląduje na ścieżce „Napisy” na dole kadru.
- Okno **Scenariusz** (Alt+S, menu Wideo → Scenariusz, przycisk na pasku): wszystkie napisy scenariusza jako jeden
  tekst Markdown – blok `## numer · czas · styl`, pod nim treść z enterami. Numeracja idzie po kolejności na osi
  (wstawienie napisu między 1 a 2 przenumerowuje resztę). Tekst można poprawić w oknie albo skopiować, przetłumaczyć /
  sprawdzić na zewnątrz i wkleić z powrotem – **Zastosuj** (Ctrl+Enter) wpisuje teksty do tych samych napisów jednym
  krokiem cofania; zmiana nazwy stylu w nagłówku zmienia styl napisu, nowe numery za ostatnim dodają nowe napisy.
  „Pokaż też zwykłe napisy” dokłada pozostałe napisy z osi, „Śledź głowicę” przesuwa głowicę za kursorem, zapis do
  **.md** i **.srt** (np. dla YouTube).
- **Style napisów scenariusza** zapisane w projekcie: kolor, obrys, styl tekstu (gotowe z Grafiki i z biblioteki),
  wielkość, położenie (dół / środek / góra), odstęp od krawędzi i szerokość z zawijaniem. Można dodać kolejne style;
  zmiana stylu od razu poprawia wszystkie jego napisy. Na osi napisy scenariusza mają pasek w kolorze stylu i numer.
- Właściwości → Tekst: pole „Styl scenariusza” – zmiana stylu napisu albo zamiana zwykłego napisu w napis scenariusza.

## 2.2.0 – 2026-11-28

- Nowe okno **Ustawień** (Plik → Ustawienia…) w układzie jak w OBS: kategorie z ikonami po lewej (Ogólne, Wygląd,
  Grafika, Tryb Wideo, Podgląd i sprzęt, Biblioteka, Zaawansowane), po prawej grupy ustawień, na dole OK / Anuluj /
  Zastosuj. Okno pamięta ostatnią kategorię i rozmiar.
- **Motywy wyglądu**: Ciemny (dotychczasowy), Grafitowy (neutralnie szary), Jasny i Wysoki kontrast – do wyboru na
  kafelkach z miniaturą, razem z kolorem akcentu i wielkością czcionki interfejsu (12 / 13 / 14 px). Zmianę widać od
  razu, bez ponownego uruchamiania; „Anuluj” przywraca poprzedni wygląd. Motyw obejmuje też oś czasu, nagłówki
  ścieżek, linijki, tło płótna Grafiki, podgląd wideo, kafelki biblioteki i ikony (kolory klipów i znaczników się nie
  zmieniają).
- Kolor akcentu działa teraz także na przycisku „Eksportuj” i na linijkach / uchwytach płótna (wcześniej zawsze
  fioletowe).
- Ogólne: „Pokazuj okno powitalne przy starcie” – po wyłączeniu program od razu otwiera nowy projekt w ostatnio
  używanym trybie (okno powitalne i tak pojawi się, gdy jest autozapis do odzyskania).
- Tryb Wideo w Ustawieniach: schemat skrótów Filmora / Camtasia (zostaje też w menu Trybu Wideo), domyślna długość
  przejścia, normalizacja głośności i limit rozmiaru pliku przy eksporcie.
- Zaawansowane: folder danych programu, folder z logami, „Kopiuj informacje o systemie” (do zgłoszeń błędów) i
  „Przywróć ustawienia domyślne…” (tylko ustawienia z okna – ostatnie projekty, układ okna i biblioteka zostają).
- Oś czasu: **fala dźwięku rośnie od dolnej krawędzi klipu** (jak w Camtasii) – lepiej widać głośne i ciche
  fragmenty. Dawna, symetryczna fala i skala w **decybelach** (ciche dźwięki wyraźniejsze) do wyboru w Ustawieniach →
  Tryb Wideo → Oś czasu. Linia głośności ma ciemny obrys, żeby była widoczna na fali.
- Oś czasu: **animacje wejścia / wyjścia widać na całej wysokości klipu** (zacieniona strefa ze skośną linią i
  podpisem „Pop 0,50 s”). Uchwyt na granicy strefy zmienia długość animacji przeciąganiem – z dymkiem „Wejście: Pop ·
  0,50 s (30 kl.)”, wyrównaniem do klatki i przyciąganiem; Esc anuluje. Dwuklik na strefie otwiera zakładkę Animacja.
- Zakładka Animacja: długość w sekundach z dwoma miejscami po przecinku, strzałka zmienia ją o **1 klatkę**, obok
  liczba klatek; bez dawnego limitu 10 s – wejście i wyjście razem do długości klipu.
- Tryb Wideo: **prędkość odtwarzania podglądu** od 0,25× do 10× – przycisk „1×” pod podglądem (obok jakości
  podglądu, wyróżniony kolorem, gdy prędkość jest inna niż 1×), menu Trybu Wideo, skróty Ctrl+Shift+. (szybciej) i
  Ctrl+Shift+, (wolniej) oraz Ustawienia → Podgląd i sprzęt. Do 2× dźwięk gra z **zachowaną wysokością** (jak na
  YouTube), szybciej – bez dźwięku. Wybrana prędkość dotyczy Spacji i przycisku Odtwórz i jest pamiętana; J / L
  działają jak dotąd (1×, 2×, 4×, 8×). Nie zmienia filmu ani eksportu. Przy dużych prędkościach podgląd pokazuje
  ok. 30 klatek na sekundę (1080p60: płynnie także przy 10×).
- Tryb Wideo: **głowicę można postawić za końcem projektu** – kliknięciem i przeciąganiem na linijce (oś rośnie i
  przewija się razem z głowicą), strzałką w prawo / „Następna klatka”. Za końcem podgląd jest czarny; napis (Ctrl+T),
  kształt, znacznik i wstawianie „na głowicę” trafiają w to miejsce. Spacja za końcem odtwarza od początku, „Na
  koniec” (End) dalej skacze na ostatnią klatkę, a „Zapisz klatkę” / „Wyślij klatkę do miniatury” za końcem pokazują
  komunikat zamiast czarnego obrazu.
- Tryb Wideo: **kopiuj, wytnij i wklej klipy** – Ctrl+C / Ctrl+X / Ctrl+V (oba schematy skrótów), menu Edycja i
  menu klipu. Kopia zabiera połączony dźwięk, przejścia między kopiowanymi klipami, efekty, kolor, animacje, klatki
  kluczowe i prędkość. Wklejanie idzie **w miejsce głowicy** na ostatnio klikniętą ścieżkę (albo tę, z której
  skopiowano); gdy miejsce jest zajęte – na nową ścieżkę nad nią (dźwięk – pod nią). Kilka klipów zachowuje odstępy i
  układ ścieżek, a głowica przechodzi na koniec wklejonego fragmentu, więc kolejne Ctrl+V wkleja dalej. Wycięcie
  zostawia lukę (jak „Usuń klip”). Kopiowany fragment materiału zabiera też swoje znaczniki i highlighty.
- **Wklej z rozsunięciem** (Ctrl+Shift+V): klip pod głowicą jest dzielony, a dalsza część filmu przesuwa się w prawo
  o długość wklejki. **Duplikuj** (Ctrl+D): kopia zaraz za zaznaczonymi klipami. **Wklej atrybuty…** (Ctrl+Alt+V):
  okno z wyborem, co przenieść z klipu w schowku na zaznaczone klipy – położenie / skala / kadr, efekty, kolor,
  animacje, prędkość, dźwięk.
- Schowek klipów działa **między sekwencjami, projektami i dwoma oknami programu** – pliki nagrań są dopisywane do
  projektu (ten sam plik nie pojawia się dwa razy). Sekwencji zagnieżdżonej nie da się wkleić do niej samej ani do
  innego projektu (komunikat zamiast błędu).
- Ctrl+V w Trybie Wideo wkleja też **obraz ze schowka** (zrzut ekranu Win+Shift+S, obraz z przeglądarki) jako klip
  obrazu – trafia do biblioteki jako „Wklejony obraz”, **obiekty skopiowane w Grafice** (tekst zostaje edytowalny),
  pliki skopiowane w Eksploratorze i **tekst** (nowy napis). W polach tekstowych Ctrl+C / V / X działają jak zwykle.
- Kluczowanie koloru: **pipeta na podglądzie** – przycisk z pipetą obok koloru tła, potem kliknięcie w tło nagrania
  na podglądzie ustawia kolor do usunięcia (jeden krok cofania). Pipeta bierze obraz samego klipu **bez
  kluczowania** (z korekcją koloru i efektami), więc kolejne kliknięcia nie trafiają w to, co prześwituje spod spodu.
  Kolor to mediana z kwadratu 5×5 pikseli (szum kompresji), a przeciągnięcie pipetą zaznacza obszar do uśrednienia.
  Lupa przy kursorze pokazuje powiększone piksele i kolor próbki; Esc albo prawy przycisk anuluje. Tolerancja się nie
  zmienia.
- Pipeta także przy innych kolorach Trybu Wideo – **kolor błysku**, **obrysu** i **cienia** klipu (nowe pole „Kolor
  cienia” w zakładce Wideo) oraz **kolor napisu** – tu próbka pochodzi z kadru, tak jak go widać na podglądzie.
- Biblioteka: **folder synchronizowany** – „Importuj cały folder…” otwiera okno z kolekcją, polem **„Synchronizuj ten
  folder”** i „Z podfolderami”. Program pilnuje takiego folderu (przy starcie i na bieżąco): nowe pliki – np.
  nagrania OBS – trafiają do biblioteki same, **dopiero gdy skończy się ich zapis** (plik nagrywany w tej chwili nie
  trafi do biblioteki uszkodzony), a pliki usunięte z dysku znikają z biblioteki (w otwartym projekcie zostają jako
  brakujące). Zmieniony obraz czy dźwięk jest podmieniany z zachowaniem nazwy, tagów i kolekcji; przeniesienie pliku
  w obrębie folderu nie tworzy duplikatu. Plik usunięty z biblioteki ręcznie nie wraca („Synchronizuj od nowa” go
  przywraca). Krótki komunikat na pasku stanu, bez okien. Działa w obu trybach.
- Ustawienia → Biblioteka: lista folderów synchronizowanych (folder, kolekcja, podfoldery, ostatnia synchronizacja)
  z przyciskami Dodaj folder… / Zmień… / Usuń z listy… (pyta, czy pliki zostają w bibliotece) / Synchronizuj teraz /
  Synchronizuj od nowa / Otwórz w Eksploratorze. Kolekcja folderu synchronizowanego ma w bibliotece znaczek ze
  strzałkami i pozycję „Synchronizuj teraz” (menu kolekcji w Grafice, prawy przycisk na kategorii w Trybie Wideo).
- Grafika: **„+” obok zakładek otwiera okno „Nowa grafika”** z wyborem, zamiast zawsze przeliczać Mastera:
  **Pusta** (siatka formatów jak w oknie powitalnym albo własny rozmiar, nazwa i kolor tła – domyślnie biały),
  **Wariant z Mastera** (dotychczasowe przeliczenie na wybrane formaty; istniejący wariant jest przeliczany),
  **Kopia bieżącej** (z podglądem i nazwą) i **Z layoutu** (szablon z galerii jako nowa grafika). Domyślnie zaznaczony
  jest format bieżącej grafiki, nazwy nie powtarzają się („Miniatura YouTube 2”), dwuklik na formacie / layoucie od
  razu tworzy grafikę, a okno pamięta ostatnią kartę. To samo okno: menu Formaty → „Nowa grafika…” i menu zakładki.

## 2.1.1 – 2026-11-27

- Tryb Wideo: prawy przycisk na klipie na osi czasu nie wywraca już programu (błąd `SHD-E-F41586` w 2.1.0).

## 2.1.0 – 2026-11-27

Poprawki po wydaniu 2.0.0.

- Kółko myszy nie zmienia już pól liczbowych, list rozwijanych ani suwaków, nad którymi tylko przejeżdża kursor –
  przewija panel (Właściwości w Grafice i Trybie Wideo, okna ustawień). Wartość zmienia się kółkiem dopiero po
  kliknięciu w pole; klik w tło panelu znowu je blokuje.
- Tryb Wideo: bez zakładki „Layouty” (szablony miniatur), bez przełączników paneli Grafiki w menu Widok i bez
  narzędzi płótna w menu Narzędzia (usuwanie tła zaznaczenia, lupa, paleta z obrazu). Biblioteka nie pokazuje palet
  i czcionek, a w menu kontekstowym jest „Wstaw na oś czasu” zamiast „Wstaw na płótno” i „Ustaw jako tło”.
- Nowe okno powitalne: najpierw wybór trybu – **Grafika** (miniatury, posty, banery) albo **Wideo** (montaż nagrań) –
  potem format. Grafika: siatka formatów, własny rozmiar i layouty. Wideo: „Dopasuj do nagrania” (rozmiar i kl/s
  pierwszego wstawionego pliku), YouTube 1080p60 / 1440p60 / 1080p30, Shorts 9:16, kwadrat 1:1, własny rozmiar z
  liczbą klatek i nazwa sekwencji. Program otwiera się od razu w wybranym trybie; okno główne pokazuje się dopiero
  po wyborze, a zamknięcie okna powitalnego kończy program. Okno pamięta ostatnio wybrany tryb, a lista ostatnich
  projektów ma ikonkę trybu. Plik → Nowy projekt (Ctrl+N) otwiera to samo okno („← Wstecz” albo Esc wraca do wyboru
  trybu).
- Projekt zapamiętuje tryb, w którym go zapisano, i otwiera się w nim (starsze projekty – w Grafice, chyba że mają
  klipy na osi czasu i jedną pustą planszę).
- Ustawienia sekwencji pokazują właściwy preset i liczbę klatek (wcześniej zawsze „Własne” i podwójna pozycja „60”).
- Tryb Wideo, oś czasu: klipy przeciąga się swobodnie między ścieżkami – obraz (nagranie, napis, obraz, kształt,
  sekwencja) na dowolną ścieżkę obrazu, dźwięk na dowolną ścieżkę dźwięku. Ścieżki obrazu to jeden stos numerowany
  jak w Filmorze („Ścieżka 1, 2, 3…” od dołu, „Audio 1, 2…” od góry; nazwa nadana ręcznie ma pierwszeństwo) –
  kolejność wierszy na osi to kolejność warstw w obrazie.
- Przeciągnięcie klipu nad najwyższą ścieżkę obrazu (albo pod najniższą ścieżkę dźwięku) tworzy nową ścieżkę – w
  trakcie widać ją jako „Nową ścieżkę”, upuszczenie zapisuje jeden krok cofania, Esc anuluje. Najwyżej jedna pusta:
  gdy najwyższa ścieżka jest pusta, klip ląduje na niej. Tak samo działa upuszczanie plików z biblioteki.
- Ścieżka, z której zabrano (przeniesiono albo usunięto) ostatni klip, znika sama – zostaje zawsze jedna ścieżka
  obrazu i jedna dźwięku. Puste ścieżki dodane ręcznie zostają.
- Prawy przycisk: „Dodaj ścieżkę obrazu / dźwięku powyżej / poniżej” na nagłówku i na pustym miejscu ścieżki,
  „Dodaj ścieżkę obrazu / dźwięku” poza ścieżkami, „Usuń puste ścieżki”. Wiersz docelowy przeciągania jest
  podświetlony (na czerwono – ścieżka zablokowana); przy krawędzi osi widok przewija się sam.
- Tryb Wideo: nowy układ okna jak w Filmorze. W lewym górnym rogu **biblioteka z zakładkami** – Media, Audio,
  Tytuły, Przejścia, Efekty, Elementy, Układy, Znaczniki – z kategoriami po lewej (Projekt, Sekwencje projektu,
  Biblioteka i jej rodzaje, Kolekcje, Ulubione), paskiem „Importuj / Szukaj / Duże kafelki” i siatką kafelków 16:9.
  Obok podgląd, a na dole pasek narzędzi i oś czasu **na całą szerokość okna** – bez paneli bocznych (doki Grafiki
  są w Trybie Wideo schowane i wracają po przejściu do Grafiki). Rozmiary podziałów okna są zapamiętywane.
- **Właściwości klipu** otwierają się dwuklikiem na klipie (albo Alt+P, „Właściwości” w menu klipu) w miejscu
  biblioteki, z nazwą klipu w tytule; „OK”, ✕ albo Esc wraca do biblioteki na tę samą zakładkę. Pojedyncze
  kliknięcie tylko zaznacza; przy otwartych Właściwościach zaznaczenie innego klipu pokazuje jego ustawienia.
  Dwuklik na klipie sekwencji zagnieżdżonej dalej otwiera tę sekwencję.
- Media: import z zakładki wrzuca plik do biblioteki i od razu do mediów projektu (kategoria „Projekt”, kafelek
  „Importuj media” albo upuszczenie plików z Eksploratora). Sekwencje projektu są kafelkami do przeciągnięcia na oś
  (bieżąca i te, które ją zawierają, są wyszarzone). Kafelek z ✓ – plik jest już na osi; „Usuń z projektu” dla
  nieużytych. Biblioteka odświeża się sama po zmianach w Grafice i odwrotnie.
- Audio: muzyka, efekty dźwiękowe i nagrania głosu z odsłuchem – klik w środek kafelka (▶ / ■), wyjście z zakładki
  zatrzymuje odsłuch. Elementy: kształty, zapisane elementy z Grafiki, ikony, naklejki i wycięte PNG – przeciągnięcie
  albo dwuklik wstawia klip nakładki. Tytuły, przejścia i efekty mają kategorie, wyszukiwanie i duże kafelki;
  tytuły też da się przeciągnąć na oś. Układy: szablony pionowe 9:16 z miniaturami.
- Lista kategorii zwija się sama, gdy panel biblioteki jest węższy niż ok. 520 px (przycisk w pasku zwija i rozwija
  ją ręcznie).
- Oś czasu: nowa sekwencja nie startuje już z ekstremalnym oddaleniem (dopasowanie po rozłożeniu okna), a pierwszy
  klip wstawiony na pustą oś jest widoczny w całości.
- Tryb Wideo: **Właściwości klipu w zakładkach jak w Filmorze** – Tekst (napisy), Wideo (przekształcenie, kadrowanie,
  wygląd), Efekty, Dźwięk, Kolor, Animacja, Prędkość; dla zaznaczonego przejścia – zakładka Przejście. Widać tylko
  zakładki pasujące do klipu, ostatnio wybrana jest pamiętana. Szeroki formularz z etykietami po lewej i krótkimi
  polami w dwóch kolumnach (np. X i Y w jednym wierszu). W stopce **Resetuj** – wartości domyślne tylko bieżącej
  zakładki, jednym krokiem cofania – i **OK** (powrót do biblioteki; Esc działa tak samo). Zmiany widać na żywo.
- Para obraz + dźwięk: zakładki obrazu edytują klip wideo, zakładka Dźwięk – jego dźwięk; dwuklik na części
  dźwiękowej otwiera od razu zakładkę Dźwięk.
- Zakładka Dźwięk: pokrętło panoramy (dwuklik – środek), pionowy wskaźnik poziomu ścieżki klipu podczas odtwarzania,
  głośność w dB z suwakiem w skali linii głośności, wejście / wyjście z suwakami, ściszanie pod głosem (muzyka /
  głos – dla całej ścieżki), normalizacja i odszumianie (słabe – mocne) jako pola wyboru.
- Zakładka Animacja: kafelki presetów z podglądem zamiast list (Wejście, W trakcie, Wyjście, „Brak” pierwszy) i lista
  klatek kluczowych klipu z przejściem do poprzedniej / następnej i usuwaniem.
- Zakładka Prędkość: suwak „Stała prędkość” w skali logarytmicznej, zakres **0,1×–10×** (było 0,25×–4×), czas trwania
  klipu (zmiana długości = zmiana prędkości), odwrócenie i stopklatka.
- Nowy efekt **Kluczowanie koloru (green screen)** – usuwa zielone albo niebieskie tło nagrania (tolerancja,
  miękkość krawędzi, usuwanie zielonej poświaty, kolor klucza z próbnika albo „Zielone / Niebieskie tło”); widać
  pod spodem ścieżki niżej. Tolerancja może mieć klatki kluczowe. Działa też na obrazach i w sekwencjach
  zagnieżdżonych.

## 2.0.0 – 2026-11-24

**Tryb Wideo** – montaż nagrań z gier (OBS, 1080p60, do 2 h) w tym samym programie i projekcie co miniatury.
Obsługa wzorowana na Camtasii i Filmorze (schemat skrótów do wyboru).

- Media: import nagrań wideo i audio do biblioteki (linkowane, nie kopiowane), podgląd po najechaniu, każda ścieżka
  dźwięku OBS osobno, nagrania VFR, odszukiwanie przeniesionych plików.
- Oś czasu i odtwarzacz: kilka sekwencji w projekcie, cięcie / ripple delete / przycinanie / przyciąganie, znaczniki
  w trakcie odtwarzania, J/K/L, pełny ekran, podgląd w jakości pełnej / ½ / ¼ zsynchronizowany z dźwiękiem.
- Eksport MP4 (H.264 + AAC): NVIDIA NVENC, AMD AMF, Intel Quick Sync, x264, Windows Media Foundation; koder zapasowy,
  gdy wybrany zawiedzie; limit rozmiaru pliku; zakres I/O; klatka do PNG i do miniatury.
- Nakładki: napisy, kształty, obrazy i zapisane elementy z trybu Grafika jako klipy, edycja na podglądzie,
  szablony pionowe 9:16 (kamerka + gra, rozmyte tło).
- Animacje: klatki kluczowe z krzywymi, 10 animacji napisów, zoom na fragment, prędkość, stopklatka, odwracanie.
- Audio: miks, obwiednia, panorama, ściszanie muzyki pod głosem, normalizacja −14 LUFS, odszumianie, synchronizacja
  nagrań po dźwięku, eksport głosu do WAV / MP3, pakiet 14 efektów dźwiękowych CC0.
- Przejścia (8), efekty (wstrząs, błysk, glitch, rozmycie), filtry koloru i presety.
- Highlighty (H) i Shortsy 9:16 z highlightów, eksport seryjny Shortsów.
- Długie filmy: sekwencje zagnieżdżone, rozdziały YouTube ze znaczników, eksport potokowy, mniejsze zużycie pamięci.
- Słabsze komputery: ocena sprzętu przy pierwszym uruchomieniu, pliki podglądowe (proxy) z limitem cache.
- Pomoc (F1): skróty Grafiki i Trybu Wideo (Filmora / Camtasia), „Pierwsze kroki w Trybie Wideo”.
- „O programie”: licencja GPL, link do kodu źródłowego, wersje bibliotek, pełne teksty licencji.
- Raport błędu z sekcją Trybu Wideo (wersje PyAV/FFmpeg, koder, ostatnia akcja, stan koderów).
- `--selftest` sprawdza też Tryb Wideo (eksport próbki, przejście, napis, wyjście dźwięku); `build.ps1` uruchamia go
  na zbudowanej aplikacji i zapisuje sumy SHA-256 instalatora.

Licencja programu: **GPL-3.0-or-later** (wcześniej bez wskazanej licencji) – wymagana przez dołączone FFmpeg z x264/x265.
Kod źródłowy: https://github.com/develoakment/studio-hd.

Poprawki względem 1.0: kilka tekstów menu bez tłumaczenia angielskiego (import czcionek, schemat skrótów); instalator
nie zawiera już nieużywanych modułów Qt (m.in. QtDataVisualization, programowy OpenGL).

Na później (poza 2.0): automatyczne napisy (Whisper), eksport / import napisów SRT, 1440p/4K, GIF/WebM.

## 1.0.0 – 2026-11-20

Pierwsze wydanie: studio miniatur YouTube i grafik social media – projekty `.shd`, biblioteka assetów, tekst,
kształty, obrazy, gradienty, filtry, sekcje i automatyczne warianty formatów, layouty, eksport PNG/JPG/WebP,
nadzorca z raportami awarii, instalator Windows.
