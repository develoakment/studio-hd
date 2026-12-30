"""Podpowiedzi po najechaniu myszą: nazwa przycisku, skrót klawiszowy i opis, czego dotyczy.

Opisy są w jednym miejscu (``TIPS``, klucz = polska etykieta przycisku). Globalny filtr zdarzeń
(``install_tips``) przechwytuje zdarzenia podpowiedzi dla wszystkich przycisków – także tych tworzonych
dynamicznie (panel właściwości, pasek opcji narzędzia, okna dialogowe) – i pokazuje opis.
Przycisk można też jawnie powiązać z opisem: ``set_tip(btn, "Klucz")``.
"""
from __future__ import annotations

import html
import re

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QAbstractButton, QApplication, QCheckBox, QMenu, QToolButton, QToolTip, QWidget

from studio_hd.i18n import language, tr

_SHAPE = "Kształt do rysowania: przeciągnij na płótnie (Shift = zachowaj proporcje) albo kliknij, aby wstawić."

TIPS: dict[str, str] = {
    # --- plik
    "Nowy projekt": "Tworzy nowy projekt: najpierw wybierasz tryb (Grafika albo Wideo), potem format – miniatury, "
                    "posty i layouty albo format sekwencji filmu.",
    "Otwórz": "Otwiera zapisany projekt Studio-HD (.shd).",
    "Otwórz projekt": "Otwiera zapisany projekt Studio-HD (.shd).",
    "Zapisz": "Zapisuje projekt do pliku .shd razem z użytymi obrazami.",
    "Zapisz jako": "Zapisuje projekt pod nową nazwą lub w innym miejscu.",
    "Eksportuj": "Eksportuje artboardy do PNG, JPG lub WebP – kilka wariantów naraz, z limitem rozmiaru pliku.",
    "Szybki eksport PNG bieżącego": "Od razu zapisuje bieżący artboard jako plik PNG.",
    "Importuj do biblioteki": "Dodaje obrazy, czcionki, wideo i audio z dysku do biblioteki assetów.",
    "Importuj czcionki": "Dodaje czcionki z plików TTF, OTF, TTC, OTC lub WOFF – od razu pojawiają się na liście czcionek.",
    "Importuj czcionkę": "Dodaje czcionkę z pliku (TTF, OTF, TTC, OTC, WOFF) i od razu ustawia ją w zaznaczonym tekście.",
    "Zakończ": "Zamyka program (zapyta o niezapisane zmiany).",
    "Gradient / tęcza": "Zamienia kolor na gradient, tęczę albo paski – gotowe wzory lub własny gradient (liniowy, radialny, wokół obiektu). \"Jednolity kolor\" przywraca zwykły kolor.",
    "Edytuj gradient": "Otwiera edytor gradientu: kolory na pasku, typ, kąt, powtórzenia i ostre pasy.",
    # --- edycja
    "Cofnij": "Cofa ostatnią zmianę.",
    "Ponów": "Przywraca cofniętą zmianę.",
    "Kopiuj": "Kopiuje zaznaczone elementy do schowka. W Trybie Wideo – zaznaczone klipy razem z połączonym "
              "dźwiękiem, przejściami, efektami i animacjami (można je wkleić też w innym projekcie).",
    "Wytnij": "Wycina zaznaczone elementy do schowka. W Trybie Wideo klipy znikają z osi, a luka zostaje.",
    "Wklej": "Wkleja elementy albo obraz ze schowka. W Trybie Wideo – w miejscu głowicy, na ostatnio klikniętej "
             "ścieżce; gdy miejsce jest zajęte, na nowej ścieżce nad nią (dźwięk – pod nią).",
    "Duplikuj": "Tworzy kopię zaznaczonych elementów obok oryginału. W Trybie Wideo – zaraz za zaznaczonymi "
                "klipami.",
    "Wklej z rozsunięciem": "Wkleja klipy ze schowka w miejscu głowicy i przesuwa dalszą część filmu w prawo "
                            "(klip pod głowicą zostaje podzielony).",
    "Wklej atrybuty…": "Przenosi wybrane właściwości klipu ze schowka (efekty, kolor, animacje, położenie, "
                       "prędkość, dźwięk) na zaznaczone klipy.",
    "Wklej tutaj": "Wkleja klipy albo obraz ze schowka w klikniętym miejscu tej ścieżki.",
    "Położenie, skala i kadr": "Prostokąt, obrót, kadr, krycie, maska, obrys i cień (z klatkami kluczowymi).",
    "Efekty klipu": "Lista efektów (trzęsienie, błysk, glitch, rozmycie, kluczowanie koloru) z parametrami.",
    "Kolor klipu": "Filtry koloru i przyciemnienie.",
    "Animacje klipu": "Animacje wejścia, wyjścia i w trakcie.",
    "Prędkość i odwrócenie": "Prędkość odtwarzania i odwrócenie klipu (długość na osi się zmienia).",
    "Dźwięk klipu": "Głośność (z obwiednią), wyciszenie, panorama, wejście / wyjście, odszumianie.",
    "Usuń": "Usuwa zaznaczone elementy z artboardu.",
    "Zaznacz wszystko": "Zaznacza wszystkie elementy na artboardzie.",
    # --- obiekt
    "Grupuj / rozgrupuj": "Łączy zaznaczone elementy w grupę albo rozbija zaznaczoną grupę. Grupę zaznacza się "
                          "jednym kliknięciem; Alt+klik wybiera pojedynczy element w grupie.",
    "Zapisz zaznaczenie jako asset": "Zapisuje zaznaczone elementy (np. grupę) w bibliotece – potem wstawisz je "
                                     "jednym dwuklikiem w dowolnym projekcie i formacie.",
    "Zapisz w bibliotece": "Zapisuje zaznaczone elementy jako jeden asset w bibliotece.",
    "Zgrupuj zaznaczone elementy na płótnie": "Po zapisaniu elementy na płótnie zostaną też połączone w grupę.",
    "Na wierzch": "Przenosi zaznaczony element nad wszystkie inne.",
    "Wyżej": "Przesuwa zaznaczony element o jedną warstwę wyżej.",
    "Niżej": "Przesuwa zaznaczony element o jedną warstwę niżej.",
    "Na spód": "Przenosi zaznaczony element pod wszystkie inne.",
    "Zablokuj / odblokuj": "Blokuje element przed przypadkowym przesunięciem albo go odblokowuje.",
    "Zablokuj element": "Blokuje element przed przypadkowym przesunięciem i zmianą rozmiaru.",
    "Odbij poziomo": "Odbija zaznaczony element lustrzanie w poziomie.",
    "Odbij pionowo": "Odbija zaznaczony element w pionie.",
    "Do lewej": "Wyrównuje zaznaczone elementy do lewej krawędzi (pojedynczy element – do artboardu).",
    "Środek poziomo": "Wyrównuje środki zaznaczonych elementów w poziomie (pojedynczy element – do środka artboardu).",
    "Do prawej": "Wyrównuje zaznaczone elementy do prawej krawędzi (pojedynczy element – do artboardu).",
    "Do góry": "Wyrównuje zaznaczone elementy do górnej krawędzi (pojedynczy element – do artboardu).",
    "Środek pionowo": "Wyrównuje środki zaznaczonych elementów w pionie (pojedynczy element – do środka artboardu).",
    "Do dołu": "Wyrównuje zaznaczone elementy do dolnej krawędzi (pojedynczy element – do artboardu).",
    "Rozłóż poziomo": "Rozkłada co najmniej trzy zaznaczone elementy w równych odstępach w poziomie.",
    "Rozłóż pionowo": "Rozkłada co najmniej trzy zaznaczone elementy w równych odstępach w pionie.",
    "Pokaż / ukryj": "Ukrywa element na płótnie i w eksporcie albo ponownie go pokazuje.",
    # --- widok
    "Powiększ": "Przybliża widok płótna.",
    "Pomniejsz": "Oddala widok płótna.",
    "Dopasuj do okna": "Dopasowuje powiększenie tak, by cały artboard był widoczny.",
    "Rozmiar 100%": "Pokazuje artboard w rzeczywistym rozmiarze (1 piksel = 1 piksel ekranu).",
    "Zoom do zaznaczenia": "Przybliża widok do zaznaczonych elementów.",
    "Pokaż sekcje": "Pokazuje lub ukrywa ramki sekcji i placeholdery na płótnie (nie trafiają do eksportu).",
    "Strefy bezpieczne platformy": "Pokazuje obszary zasłaniane przez interfejs platformy (np. przyciski na rolce) "
                                   "i margines, w którym warto trzymać napisy.",
    "Siatka": "Włącza siatkę pomocniczą na płótnie.",
    "Przyciąganie": "Przyciąga elementy do krawędzi i środków artboardu oraz innych obiektów podczas przesuwania.",
    "Przyciąganie do krawędzi i środków": "Przyciąga elementy do krawędzi i środków artboardu oraz innych obiektów.",
    "Linijki": "Pokazuje lub ukrywa linijki wokół płótna.",
    "Pokaż linijki": "Pokazuje linijki wokół płótna.",
    "Podgląd w feedzie": "Pokazuje, jak grafika wygląda w feedzie YouTube albo w siatce profilu Instagram.",
    "Ciemny motyw platformy": "Przełącza podgląd między jasnym a ciemnym motywem platformy.",
    # --- formaty i layouty
    "Generuj warianty formatów": "Automatycznie tworzy wersje dla innych platform (rolka, post, story…) "
                                 "na podstawie sekcji i ról elementów.",
    "Nowa grafika": "Dodaje grafikę do projektu: pustą w wybranym formacie, wariant przeliczony z Mastera, kopię "
                    "bieżącej albo grafikę z layoutu.",
    "Format grafiki": "Rozmiar i proporcje grafiki dla wybranej platformy.",
    "Szerokość własnego formatu": "Szerokość grafiki w pikselach (własny rozmiar).",
    "Wysokość własnego formatu": "Wysokość grafiki w pikselach (własny rozmiar).",
    "Utwórz grafikę w tym rozmiarze": "Tworzy projekt z grafiką o podanym własnym rozmiarze.",
    "Nazwa nowej grafiki": "Nazwa zakładki nowej grafiki. Domyślnie nazwa formatu (bez powtórek).",
    "Kolor tła nowej grafiki": "Kolor tła pustej grafiki (domyślnie biały).",
    "Nazwa kopii": "Nazwa zakładki kopii bieżącej grafiki.",
    "Dodaj grafikę do projektu": "Dodaje grafikę wybraną na bieżącej karcie i przechodzi na jej zakładkę.",
    "Przelicz wariant z Mastera": "Układa bieżący wariant od nowa na podstawie Mastera "
                                  "(ręczne poprawki w tym wariancie zostaną zastąpione).",
    "Przelicz z Mastera": "Układa bieżący wariant od nowa na podstawie Mastera "
                          "(ręczne poprawki w tym wariancie zostaną zastąpione).",
    "Ustaw jako Master": "Ustawia bieżący artboard jako główny – z niego powstają warianty formatów.",
    "Zapisz jako layout": "Zapisuje układ sekcji i styli jako własny layout do ponownego użycia.",
    "Zastosuj layout": "Wstawia zaznaczony layout do bieżącego artboardu (zastępuje jego zawartość).",
    "Nowy projekt z layoutu": "Tworzy nowy projekt na podstawie zaznaczonego layoutu.",
    "Przezroczyste tło": "Eksportuje artboard bez tła (PNG/WebP z przezroczystością).",
    # --- wstaw
    "Obraz z pliku": "Wstawia obraz z dysku na płótno i dodaje go do biblioteki.",
    "Tekst": "Dodaje napis. Czcionkę, obrysy, kolory i cień zmienisz w panelu Właściwości.",
    "Naklejka emoji": "Wstawia emoji jako naklejkę w wysokiej rozdzielczości.",
    "Wstaw obraz z pliku": "Wypełnia placeholder obrazem z dysku.",
    # --- narzędzia
    "Zaznaczanie": "Zaznaczaj, przesuwaj, skaluj i obracaj elementy. Kilka elementów: przeciągnij ramkę po pustym "
                   "miejscu albo Ctrl+klik / Shift+klik. Alt+klik wybiera element wewnątrz grupy, narożniki ramki "
                   "skalują całe zaznaczenie.",
    "Rączka": "Przesuwa widok płótna (to samo: przytrzymaj spację i przeciągnij).",
    "Kształty": "Rysuje kształty: prostokąty, strzałki, dymki, gwiazdy… Rodzaj wybierzesz na pasku opcji.",
    "Pisak": "Rysowanie odręczne. Pociągnięcia są osobnymi obiektami – możesz je przesuwać i zmieniać im kolor.",
    "Marker": "Gruby, kryjący marker do rysowania odręcznego.",
    "Zakreślacz": "Półprzezroczysty zakreślacz – podkreśla, nie zasłania.",
    "Strzałka odręczna": "Rysujesz ogon strzałki jak pędzlem – od początku do miejsca, w które ma wskazywać. Po "
                         "puszczeniu myszy grot dokleja się sam, skierowany wzdłuż końcówki linii. Groty na obu "
                         "końcach i wielkość grota ustawisz na pasku opcji albo we Właściwościach.",
    "Gumka (usuwa rysunki)": "Usuwa pociągnięcia pisaka, po których przeciągniesz.",
    "Pipeta": "Pobiera kolor z płótna i nadaje go zaznaczonemu elementowi.",
    "Sekcja": "Zaznacza obszar z rolą (tło, tytuł, główny obiekt…) – na tej podstawie powstają warianty formatów.",
    "Kadrowanie obrazu": "Przesuwa i powiększa obraz wewnątrz ramki oraz przycina ramkę.",
    "Gotowe": "Kończy kadrowanie (to samo: Enter lub Esc).",
    "Usuń tło zaznaczonego obrazu (AI)": "Automatycznie wycina tło zaznaczonego obrazu (np. zostawia samą osobę).",
    "Lupa – powiększenie fragmentu": "Tworzy powiększony wycinek obrazu w okrągłej ramce – do pokazania detalu.",
    "Wyciągnij paletę z obrazu": "Dodaje najważniejsze kolory zaznaczonego obrazu do palety projektu.",
    "Ustawienia": "Ustawienia programu: język, autozapis, motyw wyglądu i kolor akcentu, płótno Grafiki, Tryb "
                  "Wideo, podgląd i sprzęt, biblioteka.",
    # --- okno Ustawień (etap 17)
    "Język interfejsu": "Język menu, przycisków i podpowiedzi. Zmiana działa po ponownym uruchomieniu programu.",
    "Autozapis": "Co ile minut zapisywać kopię otwartego projektu (0 = wyłączony). Po awarii program zaproponuje "
                 "jej odzyskanie.",
    "Pokazuj okno powitalne przy starcie": "Wyłączone: program od razu otwiera nowy projekt w ostatnio używanym "
                                           "trybie (Grafika albo Wideo).",
    "Motyw wyglądu": "Kolory okien, paneli, osi czasu i tła płótna. Zmianę widać od razu.",
    "Kolor akcentu": "Kolor zaznaczeń, aktywnych przycisków, suwaków i głównych przycisków.",
    "Wielkość czcionki interfejsu": "Wielkość tekstu w menu, panelach i oknach programu.",
    "Schemat skrótów": "Skróty klawiszowe Trybu Wideo: Base 1, Base 2 albo własny schemat (to samo co w menu "
                       "Trybu Wideo).",
    "Edytuj skróty…": "Zmienia skróty Trybu Wideo i tworzy własne schematy. Pokazuje, gdy skrót jest już zajęty.",
    "Nowy schemat…": "Tworzy własny schemat – kopię aktualnie wybranego.",
    "Zmień nazwę schematu…": "Zmienia nazwę własnego schematu. Base 1 i Base 2 mają stałe nazwy.",
    "Usuń schemat": "Usuwa własny schemat. „Anuluj” na dole okna cofa usunięcie.",
    "Przypisz skrót": "Nadaje wybranej akcji naciśnięty skrót zamiast obecnego. Zajęty skrót zabiera tamtej akcji.",
    "Dodaj jako kolejny": "Dodaje naciśnięty skrót obok obecnych – akcja będzie działać z każdego z nich.",
    "Usuń skrót": "Zostawia wybraną akcję bez skrótu – nadal działa z menu.",
    "Przywróć domyślny skrót": "Przywraca wybranej akcji skrót ze schematu, z którego powstał własny.",
    "Folder biblioteki": "Gdzie program przechowuje pliki dodane do biblioteki.",
    "Otwórz folder biblioteki": "Otwiera folder biblioteki w Eksploratorze.",
    "Folder danych programu": "Folder z biblioteką, layoutami, autozapisem, cache i logami programu.",
    "Otwórz folder danych programu": "Otwiera folder danych programu w Eksploratorze.",
    "Otwórz folder z logami": "Otwiera folder z logami i raportami błędów – przydatne przy zgłaszaniu problemu.",
    "Zgłoś problem": "Otwiera w przeglądarce formularz zgłoszeń na stronie Studio-HD wypełniony raportem: wersja "
                     "i system, a przy błędzie także kod, opis i końcówka logu – bez nazwy użytkownika, komputera "
                     "i ścieżki katalogu domowego. Przed wysłaniem zobaczysz całą treść; wysyłasz ją sam.",
    # --- aktualizacje
    "Sprawdź aktualizacje": "Pyta GitHub o numer najnowszej wersji Studio-HD. Gdy jest nowsza, pokazuje listę zmian "
                            "i pozwala zaktualizować program. Nie wysyła żadnych danych o Tobie ani o projektach.",
    "Sprawdzaj aktualizacje przy starcie": "Raz na dobę, przy uruchomieniu, program sprawdza w tle, czy jest nowa "
                                           "wersja. Bez internetu nic się nie dzieje.",
    "Aktualizuj": "Pobiera nową wersję, zamyka program, instaluje ją i uruchamia program ponownie. Niezapisany projekt "
                  "możesz najpierw zapisać.",
    "Przerwij pobieranie aktualizacji": "Przerywa pobieranie. Pobrana część zostaje – następnym razem program dokończy.",
    "Pobierz instalator": "Otwiera w przeglądarce pobieranie instalatora nowej wersji. Uruchom go po pobraniu – "
                          "zaktualizuje program, a projekty i ustawienia zostaną.",
    "Pomiń tę wersję": "Nie przypomina o tej wersji przy starcie. Pomoc → „Sprawdź aktualizacje…” nadal ją pokaże.",
    "Strona wydania": "Otwiera stronę wydania na GitHubie: pełny opis zmian, instalator i sumy kontrolne SHA-256.",
    "Przypomnij później": "Zamyka okno – przypomnienie wróci przy kolejnym sprawdzeniu (najwcześniej za dobę).",
    "Otwórz stronę wydań": "Otwiera w przeglądarce stronę z najnowszym wydaniem Studio-HD.",
    # --- okno błędu
    "Pokaż szczegóły": "Pokazuje pełny raport błędu: system, stos wywołań i ostatnie linie logu.",
    "Ukryj szczegóły": "Chowa pełny raport błędu.",
    "Kopiuj raport": "Kopiuje pełny raport błędu do schowka – do wklejenia w zgłoszeniu.",
    "Spróbuj ponownie": "Uruchamia program jeszcze raz.",
    "Uruchom ponownie": "Uruchamia program jeszcze raz. Ostatni autozapis projektu będzie do odzyskania "
                        "na ekranie startowym.",
    "Kontynuuj": "Zamyka okno błędu i wraca do pracy. Zalecamy zapisać projekt.",
    "Kopiuj informacje o systemie": "Kopiuje do schowka wersję programu, system, biblioteki i stan koderów wideo – "
                                    "do wklejenia w zgłoszeniu błędu.",
    "Przywróć ustawienia domyślne": "Wraca do domyślnych wartości ustawień z tego okna. Lista ostatnich projektów, "
                                    "układ okna i biblioteka zostają.",
    "Konwerter / kompresja obrazów": "Zmienia rozmiar i format oraz kompresuje wiele obrazów naraz.",
    "Skróty klawiszowe": "Pomoc: skróty trybu Grafika i Trybu Wideo (wszystkie schematy) oraz pierwsze kroki "
                         "w Trybie Wideo.",
    "O programie": "Wersja Studio-HD, licencja GPL, link do kodu źródłowego i wersje użytych bibliotek.",
    "Pierwsze kroki w Trybie Wideo": "Krótki przewodnik: od nagrania z OBS na osi czasu do eksportu filmu i Shortsów.",
    "Licencja GPL…": "Pokazuje pełny tekst licencji GNU GPL v3, na której jest udostępniany Studio-HD.",
    "Licencje bibliotek…": "Pokazuje licencje bibliotek dołączonych do programu (Qt, PyAV, FFmpeg, kodeki, NumPy, Pillow).",
    # --- biblioteka
    "Importuj pliki do biblioteki": "Dodaje do biblioteki obrazy, czcionki, wideo, audio, cały folder albo nową paletę kolorów.",
    "Importuj pliki": "Wybierz obrazy, czcionki, wideo lub audio z dysku i dodaj je do biblioteki. Wideo jest tylko połączone (nie kopiowane).",
    "Importuj cały folder": "Dodaje wszystkie obrazy, czcionki, wideo i audio z folderu (z podfolderami lub bez), "
                            "opcjonalnie do kolekcji. Folder można zsynchronizować – nowe pliki dojdą same.",
    # --- foldery synchronizowane (etap 22)
    "Folder do importu": "Folder, z którego pliki trafią do biblioteki.",
    "Kolekcja folderu": "Kolekcja, do której trafiają pliki z tego folderu (pusta – bez kolekcji). Domyślnie nazwa "
                        "folderu.",
    "Synchronizuj ten folder": "Program pilnuje folderu: nowe pliki (np. nagrania OBS) trafiają do biblioteki same, gdy "
                               "skończy się ich zapis, a pliki usunięte z dysku znikają z biblioteki. Lista folderów: "
                               "Ustawienia → Biblioteka.",
    "Z podfolderami": "Razem z plikami z podfolderów. Wyłączone – tylko pliki leżące bezpośrednio w folderze.",
    "Podfoldery jako podkolekcje": "Każdy podfolder staje się kolekcją zagnieżdżoną w kolekcji folderu, np. "
                                   "„Nagrania/Minecraft/Odcinek 1”. Kolekcja nadrzędna pokazuje też pliki podkolekcji. "
                                   "Wyłączone – wszystkie pliki w jednej kolekcji.",
    "Nowa podkolekcja": "Tworzy kolekcję zagnieżdżoną w bieżącej kolekcji (zaznaczone assety możesz od razu do niej "
                        "przenieść).",
    "Foldery synchronizowane": "Foldery pilnowane przez program – nowe pliki dochodzą do biblioteki same, usunięte z "
                               "dysku znikają. Dwuklik zmienia kolekcję i podfoldery.",
    "Dodaj folder synchronizowany": "Wybierz folder, którego pliki mają same trafiać do biblioteki.",
    "Zmień folder synchronizowany": "Zmienia kolekcję i podfoldery wybranego folderu. Pliki z folderu przechodzą do "
                                    "nowej kolekcji.",
    "Usuń folder z listy": "Przestaje synchronizować folder. Zapyta, czy jego pliki zostają w bibliotece.",
    "Synchronizuj teraz": "Od razu sprawdza folder: dodaje nowe pliki, usuwa z biblioteki te, których nie ma już na "
                          "dysku.",
    "Synchronizuj od nowa": "Synchronizuje folder i przywraca pliki wcześniej usunięte z biblioteki ręcznie (zwykle "
                            "nie wracają).",
    "Otwórz w Eksploratorze": "Otwiera folder w Eksploratorze Windows.",
    "Odszukaj brakujące pliki": "Pokazuje pliki wideo/audio projektu, których nie ma pod zapisaną ścieżką, i pozwala je odnaleźć.",
    "Szukaj w folderze": "Przeszukuje folder (z podfolderami) i odnajduje brakujące pliki po nazwie i zawartości.",
    "Wskaż plik": "Wybierz ręcznie nowe położenie zaznaczonego pliku. Inne brakujące pliki z tego folderu odnajdą się same.",
    "Pomiń brakujące pliki": "Zamyka okno. Brakujące pliki zostaną w projekcie i możesz je odszukać później (Plik → Odszukaj brakujące pliki).",
    "Nowa paleta kolorów": "Zapisuje zestaw kolorów HEX jako paletę w bibliotece.",
    "Szukaj w bibliotece": "Wpisz nazwę, kolekcję albo #tag – wyniki filtrują się na bieżąco.",
    "Wyczyść wyszukiwanie": "Czyści wpisany tekst i pokazuje znowu wszystkie assety.",
    "Tylko ulubione": "Pokazuje tylko assety oznaczone gwiazdką.",
    "Filtruj po kolorze dominującym": "Pokazuje assety o kolorze podobnym do wybranego.",
    "Kolor do filtrowania": "Kolor, według którego filtrowana jest biblioteka.",
    "Zarządzaj kolekcjami": "Tworzenie, zmiana nazwy i usuwanie kolekcji – także razem z ich assetami.",
    "Nowa kolekcja": "Tworzy nową, pustą kolekcję (zaznaczone assety możesz od razu do niej przenieść).",
    "Zmień nazwę kolekcji": "Zmienia nazwę kolekcji; podanie istniejącej nazwy łączy obie kolekcje.",
    "Usuń kolekcję": "Usuwa kolekcję – same assety mogą zostać w bibliotece albo zostać usunięte razem z nią.",
    "Zamknij okno": "Zamyka to okno.",
    # --- filtry
    "Dodaj filtr": "Dodaje filtr do zaznaczonego obrazu – oryginał zostaje nienaruszony.",
    "Przesuń filtr wyżej": "Filtry działają od góry do dołu – przenosi filtr wcześniej w kolejce.",
    "Przesuń filtr niżej": "Filtry działają od góry do dołu – przenosi filtr później w kolejce.",
    "Usuń filtr": "Usuwa zaznaczony filtr z obrazu.",
    "Wyczyść wszystko": "Usuwa wszystkie filtry z zaznaczonego obrazu.",
    # --- właściwości
    "Zapisz bieżący styl tekstu": "Zapisuje wygląd napisu (czcionka, obrysy, kolory, cień) jako styl w bibliotece.",
    "Dodaj / usuń z ulubionych czcionek": "Dodaje bieżącą czcionkę do ulubionych albo ją z nich usuwa.",
    "Ulubione czcionki": "Szybki wybór jednej z ulubionych czcionek.",
    "Kursywa": "Pochyla litery.",
    "Podkreślenie": "Podkreśla tekst.",
    "WERSALIKI": "Wyświetla tekst wielkimi literami (treść zostaje bez zmian).",
    "Włącz cień": "Dodaje cień pod elementem – kolor, przesunięcie i rozmycie ustawisz poniżej.",
    "Włącz poświatę": "Dodaje świecącą obwódkę wokół elementu.",
    "Ramka pod tekstem": "Dodaje kolorowe tło (prostokąt) pod napisem.",
    "Odbicie poziome": "Odbija obraz lustrzanie w poziomie.",
    "Odbicie pionowe": "Odbija obraz w pionie.",
    "Placeholder na obraz": "Sekcja czeka na obraz: przeciągnij na nią asset albo kliknij ją dwukrotnie, aby wybrać plik.",
    "Kadruj / przesuń treść": "Przesuwaj i powiększaj obraz wewnątrz ramki (to samo: dwuklik na obrazie).",
    "Wypełnij ramkę": "Dopasowuje obraz tak, by wypełnił całą ramkę bez pustych miejsc.",
    "Resetuj kadr": "Przywraca oryginalne kadrowanie obrazu.",
    "Usuń tło (AI)": "Automatycznie wycina tło (np. zostawia samą osobę). Wynik trafia też do biblioteki.",
    "Lupa – powiększ fragment": "Tworzy powiększony wycinek obrazu w okrągłej ramce – do pokazania detalu.",
    "Paleta z obrazu": "Dodaje najważniejsze kolory obrazu do palety projektu.",
    "Zamień obraz": "Podmienia obraz w ramce na inny plik z zachowaniem pozycji, rozmiaru i filtrów.",
    "Szybkie wyszarzenie": "Włącza lub wyłącza filtr szarości dla obrazu.",
    # --- okna dialogowe
    "Limit rozmiaru pliku (YouTube: 2 MB)": "Automatycznie obniża jakość, aby plik zmieścił się w limicie "
                                            "(YouTube przyjmuje miniatury do 2 MB).",
    "Wybierz folder docelowy": "Wybierz folder, w którym zostaną zapisane pliki.",
    "Przywróć": "Przywraca projekt z autozapisu (np. po awarii programu).",
    "Odrzuć": "Usuwa ten autozapis.",
    "Utwórz": "Tworzy nowy projekt o podanym własnym rozmiarze.",
    # --- okno startowe (etap 13)
    "Wstecz": "Wraca do wyboru trybu (Grafika / Wideo). Klawisz Esc działa tak samo.",
    "Dopasuj do nagrania": "Sekwencja przyjmie rozmiar i liczbę klatek pierwszego nagrania, które wstawisz na oś "
                           "czasu – najprostszy wybór dla nagrań z OBS.",
    "Sekwencja w tym formacie": "Tworzy projekt Trybu Wideo z sekwencją w tym formacie. Rozmiar i liczbę klatek "
                                "zmienisz później w ustawieniach sekwencji.",
    "Utwórz sekwencję": "Tworzy projekt Trybu Wideo z sekwencją o podanym rozmiarze i liczbie klatek na sekundę.",
    "Dodaj pliki": "Dodaje obrazy do listy do przetworzenia.",
    "Wyczyść": "Czyści listę plików.",
    "Przetwórz": "Przetwarza wszystkie pliki z listy i zapisuje je w folderze wyjściowym.",
    # --- tryb wideo
    "Tryb Grafika": "Projektowanie miniatur i grafik na artboardach.",
    "Tryb Wideo": "Montaż filmów: podgląd, oś czasu, cięcie i znaczniki. Projekt zawiera grafiki i sekwencje wideo.",
    "Odtwórz / pauza": "Odtwarza sekwencję od głowicy albo zatrzymuje odtwarzanie.",
    "Podziel w miejscu głowicy": "Tnie zaznaczone klipy (albo wszystkie pod głowicą) na dwie części w miejscu głowicy.",
    "Usuń klip": "Usuwa zaznaczone klipy i zostawia w ich miejscu lukę.",
    "Usuń i zamknij lukę": "Usuwa zaznaczone klipy, a kolejne klipy przesuwają się w lewo, zamykając lukę.",
    "Dodaj znacznik": "Zaznacza bieżący moment (działa w trakcie odtwarzania) – np. ciekawy moment do highlightów.",
    "Następny znacznik": "Przenosi głowicę do następnego znacznika.",
    "Poprzedni znacznik": "Przenosi głowicę do poprzedniego znacznika.",
    "Początek zakresu": "Ustawia początek zakresu (np. fragment do eksportu) w miejscu głowicy.",
    "Koniec zakresu": "Ustawia koniec zakresu w miejscu głowicy.",
    "Usuń początek zakresu": "Usuwa tylko początek zakresu – koniec zostaje na miejscu.",
    "Usuń koniec zakresu": "Usuwa tylko koniec zakresu – początek zostaje na miejscu.",
    "Wyczyść zakres": "Usuwa zaznaczony zakres początek–koniec.",
    "Odtwarzaj do tyłu": "Odtwarza wstecz; kolejne naciśnięcia przyspieszają (2×, 4×, 8×).",
    "Zatrzymaj": "Zatrzymuje odtwarzanie.",
    "Odtwarzaj / przyspiesz": "Odtwarza do przodu; kolejne naciśnięcia przyspieszają (2×, 4×, 8×).",
    "Poprzednia klatka": "Cofa głowicę o jedną klatkę.",
    "Następna klatka": "Przesuwa głowicę o jedną klatkę do przodu.",
    "Poprzednie cięcie": "Przenosi głowicę do poprzedniego początku lub końca klipu.",
    "Następne cięcie": "Przenosi głowicę do następnego początku lub końca klipu.",
    "Na początek": "Przenosi głowicę na początek sekwencji.",
    "Na koniec": "Przenosi głowicę na koniec sekwencji.",
    "Przybliż oś czasu": "Powiększa oś czasu (także Ctrl + kółko myszy).",
    "Oddal oś czasu": "Pomniejsza oś czasu (także Ctrl + kółko myszy).",
    "Cała oś czasu": "Dopasowuje powiększenie tak, aby widać było całą sekwencję.",
    "Przytnij początek do głowicy": "Obcina początek klipu pod głowicą (albo zaznaczonego) do miejsca głowicy.",
    "Przytnij koniec do głowicy": "Obcina koniec klipu pod głowicą (albo zaznaczonego) do miejsca głowicy.",
    "Przyciąganie": "Krawędzie klipów, głowica i znaczniki przyciągają przeciągane klipy.",
    "Łączenie obrazu i dźwięku": "Obraz i dźwięk z jednego pliku są zaznaczane, przesuwane i cięte razem.",
    "Odłącz dźwięk od obrazu": "Rozdziela zaznaczone klipy – dźwięk i obraz można potem przesuwać osobno.",
    "Włącz / wyłącz klip": "Wyłączony klip zostaje na osi, ale nie jest widoczny ani słyszalny.",
    "Zaznacz wszystkie klipy": "Zaznacza wszystkie klipy w sekwencji.",
    "Zaznacz klipy w prawo od głowicy": "Zaznacza klipy od głowicy do końca sekwencji na wszystkich ścieżkach "
                                        "(także klip pod głowicą).",
    "Zaznacz klipy w lewo od głowicy": "Zaznacza klipy od początku sekwencji do głowicy na wszystkich ścieżkach "
                                       "(także klip pod głowicą).",
    "Pełny ekran": "Podgląd na cały ekran (Esc – powrót). Skróty odtwarzania działają dalej.",
    "Jakość podglądu": "Niższa jakość podglądu odciąża komputer. Eksport zawsze jest w pełnej jakości.",
    "Usuń znacznik": "Usuwa zaznaczone znaczniki.",
    # --- highlighty i Shortsy seryjnie (etap 8)
    "Początek / koniec highlightu": "Pierwsze naciśnięcie zaznacza początek ciekawego momentu, drugie – koniec. "
                                    "Działa w trakcie odtwarzania, bez pauzy. Highlight trafia na listę Znaczniki.",
    "Zapisz zakres I/O jako highlight": "Zakres ustawiony klawiszami I i O zapisuje jako highlight – do precyzyjnego "
                                        "zaznaczenia początku i końca.",
    "Utwórz Shorta z highlightu…": "Z zaznaczonych highlightów (albo tego pod głowicą) tworzy sekwencje 9:16 według "
                                   "szablonu. Znacznik punktowy daje Shorta od 20 s przed do 10 s po.",
    "Eksportuj Shortsy…": "Okno eksportu wielu sekwencji z filtrem „Shortsy” – wszystkie sekwencje pionowe naraz "
                          "do jednego folderu, po kolei, z postępem i raportem na końcu.",
    "Eksportuj sekwencje…": "Eksportuje wiele sekwencji projektu naraz (Shortsy i poziome filmy) do jednego folderu – "
                            "każdą w jej rozdzielczości i kl/s, po kolei, z postępem i raportem. Pamięta, co już "
                            "wyeksportowano i co zmieniło się od eksportu.",
    "Eksportuj wszystkie sekwencje…": "Ustawia w kolejce wszystkie sekwencje projektu (filmy i Shortsy) – w oknie są "
                                      "już zaznaczone, jeden klik „Eksportuj” i pliki powstają po kolei.",
    "Eksportuj zaznaczone sekwencje…": "Lista sekwencji z polami wyboru, jak eksport w Grafice – zaznacz, które mają "
                                       "trafić do kolejki eksportu (na starcie zaznaczona jest bieżąca).",
    "Tylko zakresy": "Pokazuje na liście tylko highlighty (zakresy), bez znaczników punktowych.",
    "Napis u góry = nazwa highlightu": "Każdy Short dostaje u góry napis z nazwą swojego highlightu.",
    "Początek zakresu Shorta": "Początek fragmentu filmu, z którego powstanie Short (sekundy).",
    "Koniec zakresu Shorta": "Koniec fragmentu filmu, z którego powstanie Short (sekundy).",
    "Osobny Short z każdego": "Zamiast jednego sklejonego Shorta tworzy osobnego Shorta z każdego zaznaczonego "
                              "highlightu – ten sam szablon i styl, każdy z własną nazwą.",
    "Zaznacz wszystkie sekwencje": "Zaznacza do eksportu wszystkie sekwencje widoczne na liście.",
    "Odznacz wszystkie sekwencje": "Odznacza wszystkie sekwencje widoczne na liście.",
    "Folder Shortsów": "Folder, do którego trafią wszystkie wyeksportowane Shortsy.",
    "Folder eksportu seryjnego": "Folder, do którego trafią wszystkie wyeksportowane sekwencje.",
    "Które sekwencje pokazać": "Filtr listy: Shortsy (pionowe), Poziome (filmy 16:9), Wszystkie (też zagnieżdżone) "
                               "albo Otwarte zakładki – w kolejności zakładek. Zaznaczenie zostaje przy zmianie filtra.",
    "Zaznacz zmienione od eksportu": "Zaznacza tylko sekwencje wyeksportowane już wcześniej, które od tamtej chwili "
                                     "się zmieniły (↻ na zakładce) – do ponownego eksportu po poprawkach.",
    "Pokaż wyeksportowany plik w folderze": "Otwiera folder z ostatnim eksportem zaznaczonej na liście sekwencji "
                                            "(albo pierwszym plikiem z tego eksportu).",
    "Eksportuj zaznaczone sekwencje": "Eksportuje zaznaczone sekwencje po kolei do MP4 we wspólnym folderze – każdą w "
                                      "jej rozdzielczości i kl/s (albo z krótszym bokiem 1080 / 720 px).",
    "Wybierz folder": "Wybór folderu na dysku.",
    "Wzorzec nazwy pliku": "Nazwa plików eksportu (wideo, klatki, głos, napisy): {projekt} – nazwa projektu, {nazwa} – "
                           "nazwa sekwencji, {źródło} – film źródłowy Shorta, {highlight} – nazwa highlightu (bez "
                           "highlightu – nazwa sekwencji). Domyślnie „{projekt} - {nazwa}”; zmiana tutaj zmienia "
                           "wzorzec w Ustawieniach.",
    "Pomiń bieżący plik": "Przerywa eksport bieżącego pliku (niedokończony plik jest usuwany) i przechodzi do "
                          "następnego.",
    "Eksportuj Shortsy": "Eksportuje zaznaczone sekwencje po kolei do MP4 we wspólnym folderze.",
    "Anuluj eksport seryjny": "Zamyka okno; w trakcie eksportu przerywa całą serię – gotowe pliki zostają.",
    "Sekwencja": "Wybór sekwencji (filmu) w projekcie – np. odcinek 16:9 i short 9:16 z tego samego nagrania.",
    "Nowa sekwencja": "Dodaje do projektu nową sekwencję (np. Shorts 9:16) z wybraną rozdzielczością i klatkażem.",
    "Ustawienia sekwencji": "Zmienia nazwę, rozdzielczość i liczbę klatek na sekundę bieżącej sekwencji.",
    "Format sekwencji": "Gotowe formaty (YouTube, Shorts, kwadrat) albo własna rozdzielczość.",
    "Ukryj ścieżkę": "Ukrywa obraz ścieżki w podglądzie i eksporcie.",
    "Zablokuj ścieżkę": "Blokuje ścieżkę – jej klipów nie można przesuwać ani przycinać.",
    "Wycisz ścieżkę": "Wycisza dźwięk ścieżki.",
    "Ścieżka z głosem": "Oznacza ścieżkę z głosem (mikrofon) – do napisów i eksportu głosu do tłumaczenia.",
    "Solo ścieżki": "Słychać tylko ścieżki z włączonym solo (S). Wyciszenie ścieżki ma pierwszeństwo przed solo.",
    "Ścieżka z muzyką": "Muzyka jest automatycznie ściszana o 12 dB, gdy na ścieżce z głosem ktoś mówi (i wraca po 0,6 s ciszy).",
    "Głośność klipu": "Głośność dźwięku klipu w dB (−∞ = cisza). Gdy klip ma punkty głośności (◆), zmienia punkt w miejscu głowicy. Na osi czasu: przeciągnij linię głośności w pionie.",
    "Panorama": "Przesuwa dźwięk w lewo (−100) albo w prawo (100) prawem równej mocy; 0 = bez zmian.",
    "Wejście dźwięku": "Płynne narastanie głośności na początku klipu (w sekundach). Można też przeciągnąć uchwyt w lewym górnym rogu klipu na osi czasu.",
    "Wyjście dźwięku": "Płynne wyciszenie na końcu klipu (w sekundach). Można też przeciągnąć uchwyt w prawym górnym rogu klipu na osi czasu.",
    "Odszumianie": "Usuwa stały szum mikrofonu (szum tła, wentylator, brum). Profil szumu jest brany z najcichszego fragmentu nagrania; pierwsze liczenie trwa chwilę w tle.",
    "Normalizuj klip": "Mierzy głośność klipu (LUFS) i ustawia stałą korektę do −14 LUFS – poziomu YouTube.",
    "Normalizuj głośność klipu": "Mierzy głośność zaznaczonego klipu (LUFS) i ustawia stałą korektę do −14 LUFS – poziomu YouTube.",
    "Usuń korektę głośności": "Usuwa korektę głośności z normalizacji klipu.",
    "Normalizuj głośność (−14 LUFS)": "Przed zapisem mierzy głośność całego filmu i ustawia ją na −14 LUFS (jak YouTube); ogranicznik pilnuje, by szczyty nie przekroczyły −1 dBTP.",
    "Połącz obraz i dźwięk": "Łączy zaznaczone klipy (np. obraz i osobno nagrany dźwięk) – znów zaznaczają się i przesuwają razem.",
    # --- eksport wideo
    "Eksportuj wideo": "Zapisuje sekwencję (albo zakres początek–koniec) jako film MP4 gotowy na YouTube.",
    "Eksportuj głos (WAV / MP3)": "Zapisuje same ścieżki oznaczone jako głos do pliku WAV albo MP3 (192 kb/s) – "
                                  "np. do tłumaczenia albo przygotowania napisów w innym programie.",
    "Zapisz klatkę jako PNG": "Zapisuje bieżącą klatkę w pełnej rozdzielczości do pliku PNG.",
    "Wyślij klatkę do miniatury": "Dodaje bieżącą klatkę do biblioteki i wstawia ją jako tło miniatury w trybie Grafika.",
    "Wybierz plik wideo": "Wybierz folder i nazwę pliku MP4.",
    "Zakres eksportu": "Cała sekwencja albo tylko zakres zaznaczony klawiszami I i O.",
    "Rozdzielczość pliku": "Rozdzielczość filmu – jak sekwencja albo mniejsza (np. 720p na szybki podgląd).",
    "Jakość eksportu": "Wysoka – najlepszy obraz; Standardowa – mniejszy plik; Mała – do szybkiego wysłania.",
    "Koder wideo": "Automatycznie wybiera najszybszy działający koder: karta graficzna (NVENC, AMF, Quick Sync), "
                   "potem procesor (x264) i Windows Media Foundation. Gdy koder zawiedzie, eksport sam zaczyna się "
                   "od nowa na następnym z listy.",
    # --- pliki podglądowe i ocena sprzętu (etap 10)
    "Pliki podglądowe": "Lżejsze kopie nagrań (960×540) tylko do podglądu – płynniejsze przewijanie. Eksport zawsze "
                        "używa oryginału. Automatycznie: dla nagrań 4K, HEVC/AV1 10-bit, z rzadkimi klatkami "
                        "kluczowymi albo gdy komputer jest słaby.",
    "Limit cache plików podglądowych": "Ile miejsca na dysku mogą zająć pliki podglądowe. Po przekroczeniu "
                                       "usuwane są najdawniej używane.",
    "Wyczyść cache plików podglądowych": "Usuwa wszystkie pliki podglądowe. Nagrania i projekty zostają – proxy "
                                         "powstaną od nowa, gdy będą potrzebne.",
    "Oceń sprzęt ponownie": "Krótki pomiar (kilka sekund): dekodowanie i składanie klatek 1080p60, kodery. Na jego "
                            "podstawie program dobiera jakość podglądu i pliki podglądowe.",
    "Limit rozmiaru pliku wideo": "Film zmieści się w podanym rozmiarze (np. limit Discorda) – jakość "
                                  "dopasowuje się do długości filmu.",
    "Odtwórz film": "Otwiera gotowy film w domyślnym odtwarzaczu.",
    "Anuluj eksport": "Przerywa eksport (niedokończony plik jest usuwany) albo zamyka okno.",
    "Pokaż w folderze": "Otwiera folder z plikiem i zaznacza go.",
    # --- nakładki i szablony pionowe
    "Dodaj napis": "Wstawia napis w miejscu głowicy na ścieżkę nakładek (5 s). Tekst i styl zmienisz w panelu "
                   "Właściwości, położenie – przeciągając na podglądzie.",
    "Dodaj kształt": "Wstawia kształt (strzałka, gwiazda, dymek…) jako klip nakładki w miejscu głowicy.",
    "Szablon pionowy (Shorts)": "Tworzy sekwencję 9:16 z bieżącej: kamerka u góry i gra na dole albo napis u góry, "
                                "gra na środku i napis na dole.",
    "Synchronizuj po dźwięku": "Zaznacz klipy z dwóch nagrań (np. gry i osobnej kamerki) – drugie przesunie się tak, "
                               "by dźwięk się pokrył.",
    "Przesuń klip o klatkę w lewo": "Przesuwa zaznaczone klipy o jedną klatkę wcześniej (ręczna korekta synchronizacji).",
    "Przesuń klip o klatkę w prawo": "Przesuwa zaznaczone klipy o jedną klatkę później (ręczna korekta synchronizacji).",
    "Przesuń klip o 10 klatek w lewo": "Przesuwa zaznaczone klipy o 10 klatek wcześniej.",
    "Przesuń klip o 10 klatek w prawo": "Przesuwa zaznaczone klipy o 10 klatek później.",
    "Treść napisu": "Tekst napisu. [Słowa w nawiasach] dostają kolor wyróżnienia stylu.",
    "Styl napisu": "Gotowy styl (obrysy, cień, kolory) – ten sam co w trybie Grafika, także Twoje zapisane style.",
    "Kolor napisu": "Kolor wypełnienia liter.",
    "Środek klipu w poziomie": "Położenie środka klipu w kadrze (piksele sekwencji). Klip przesuniesz też myszą "
                               "na podglądzie.",
    "Środek klipu w pionie": "Położenie środka klipu w kadrze (piksele sekwencji).",
    "Skala klipu": "Rozmiar względem oryginału (100% = piksel w piksel). Narożniki na podglądzie robią to samo.",
    "Obrót klipu": "Obrót wokół środka. Na podglądzie: kółko nad ramką (Shift – co 15°).",
    "Krycie klipu": "Przezroczystość klipu – 0% to klip niewidoczny.",
    "Dopasuj do kadru": "Cały obraz w kadrze, z zachowaniem proporcji (mogą być pasy).",
    "Wypełnij kadr": "Obraz pokrywa cały kadr bez pasów – nadmiar jest przycinany.",
    "Wyśrodkuj klip": "Ustawia klip na środku kadru.",
    "Resetuj położenie": "Usuwa przesunięcie, skalę, obrót i kadrowanie klipu.",
    "Kadr z lewej": "Odcina część obrazu z lewej strony (np. żeby wyciąć kamerkę z nagrania).",
    "Kadr od góry": "Odcina część obrazu od góry.",
    "Kadr z prawej": "Odcina część obrazu z prawej strony.",
    "Kadr od dołu": "Odcina część obrazu od dołu.",
    "Zaznacz kamerkę w nagraniu": "Wskaż prostokąt kamerki na klatce nagrania – szablon pionowy wytnie ją "
                                  "z tego miejsca. Ustawiasz raz dla nagrania.",
    "Kształt klipu": "Prostokąt, zaokrąglone rogi albo koło (np. okrągła kamerka).",
    "Zaokrąglenie rogów": "Promień rogów przy masce „Zaokrąglona”.",
    "Grubość obrysu": "Ramka wokół klipu (0 = bez ramki).",
    "Kolor obrysu": "Kolor ramki wokół klipu.",
    "Cień klipu": "Rozmyty cień pod klipem – oddziela kamerkę od tła.",
    "Rozmycie cienia": "Jak bardzo rozmyty jest cień.",
    "Krycie cienia": "Jak ciemny jest cień.",
    "Szablon pionowy": "Układ sekwencji 9:16.",
    "Wysokość kamerki": "Jaką część wysokości pionowego kadru zajmuje kamerka (reszta to gra).",
    "Napis u góry": "Tytuł nad grą (np. o czym jest Short).",
    "Napis na dole": "Napis pod grą (np. zachęta do subskrypcji).",
    "Styl napisów": "Styl obu napisów szablonu.",
    # --- wideo: animacje, klatki kluczowe, prędkość (etap 5)
    "Klatka kluczowa": "Dodaje klatkę kluczową tej właściwości w miejscu głowicy (albo usuwa istniejącą – wtedy "
                       "przycisk świeci). Gdy właściwość ma klatki, każda zmiana w panelu i na podglądzie zapisuje "
                       "się jako klatka w głowicy, a klip płynnie przechodzi między klatkami.",
    "Poprzednia klatka kluczowa": "Przenosi głowicę do poprzedniej klatki kluczowej tej właściwości.",
    "Następna klatka kluczowa": "Przenosi głowicę do następnej klatki kluczowej tej właściwości.",
    "Zoom na fragment": "Przybliża wybrany fragment nagrania (jak Zoom-n-Pan w Camtasii): zaznacz prostokąt na "
                        "podglądzie i kliknij „Gotowe”. Powstają klatki kadru: 0,5 s wjazdu, 2 s trzymania, "
                        "0,5 s powrotu (od miejsca głowicy).",
    "Animacja wejścia": "Gotowa animacja na początku klipu (np. wyskok, wjazd z boku, maszyna do pisania). "
                        "Dopasowuje się sama do długości klipu.",
    "Czas animacji wejścia": "Jak długo trwa animacja wejścia – sekundy, strzałka zmienia o 1 klatkę. Długość "
                             "zmienisz też uchwytem strefy na osi czasu.",
    "Animacja wyjścia": "Gotowa animacja na końcu klipu – ta sama co wejście, odtworzona od końca.",
    "Czas animacji wyjścia": "Jak długo trwa animacja wyjścia – sekundy, strzałka zmienia o 1 klatkę. Długość "
                             "zmienisz też uchwytem strefy na osi czasu.",
    "Animacja w trakcie": "Animacja przez cały czas trwania klipu: potrząśnięcie albo migotanie neonu.",
    "Prędkość klipu": "Zwolnienie (0,25×, 0,5×) albo przyspieszenie (1,5×–4×) klipu razem z dźwiękiem. Początek "
                      "zostaje w miejscu, zmienia się długość klipu na osi. Napisy zaznaczone razem z klipem zostają "
                      "w tych samych chwilach nagrania.",
    "Dowolna prędkość": "Stała prędkość klipu od 0,1× do 10× – suwak w skali logarytmicznej (1× w środku), pole "
                        "przyjmuje dokładną wartość. Zmiana po puszczeniu suwaka.",
    "Odwróć klip": "Odtwarza klip od końca (obraz i dźwięk). Przy długich klipach podgląd jest wolniejszy.",
    "Rozciągnij górne bloczki do następnego": "Przy zmianie prędkości napisy i inne elementy z zaznaczenia "
                                               "wydłużają się do początku następnego bloczka na swojej ścieżce "
                                               "(ostatni – do końca klipu pod spodem). Tekst zostaje na ekranie "
                                               "bez przerw.",
    "Rozciągnij do następnego": "Zaznaczone napisy i inne elementy wydłużają się do początku następnego bloczka "
                                "na swojej ścieżce, najdalej do końca klipu pod spodem.",
    "Wycisz dźwięk klipu": "Wycisza dźwięk połączony z tym klipem (np. przy przyspieszeniu, gdy dźwięk brzmi "
                           "jak przyspieszona taśma).",
    "Stopklatka": "Zatrzymuje obraz w miejscu głowicy na 2 s: klip jest dzielony, a reszta ścieżki i dźwięku "
                  "przesuwa się dalej (w stopklatce cisza).",
    "Zatwierdź zoom": "Dodaje zoom na zaznaczony fragment (Enter albo dwuklik w prostokąt).",
    "Anuluj zoom": "Zamyka zaznaczanie fragmentu bez zmian (Esc).",
    "Pop (wyskok)": "Napis wyskakuje z lekkim przeskalowaniem i wraca do rozmiaru.",
    "Wjazd z boku": "Napis wjeżdża zza lewej krawędzi kadru.",
    "Maszyna do pisania": "Litery pojawiają się po kolei, jak na maszynie do pisania.",
    "Słowo po słowie": "Słowa pojawiają się kolejno.",
    "Podskok": "Napis podskakuje od dołu na swoje miejsce.",
    "Potrząśnięcie": "Napis drga przez cały czas trwania (np. przy wybuchu albo krzyku).",
    "Zanikanie z rozmyciem": "Napis pojawia się z rozmycia i przezroczystości.",
    "Zoom z obrotem": "Napis rośnie od zera z obrotem.",
    "Neon (migotanie)": "Napis świeci jak neon i co jakiś czas przygasa.",
    "Odbicie": "Napis spada z góry kadru i odbija się kilka razy.",
    # --- szablony folderów odcinka
    "Szablon folderów odcinka": "Szablon struktury folderów nowego odcinka. „Bez folderu” – projekt jak dotąd, zapis przy pierwszym „Zapisz”. Szablony edytujesz w Ustawieniach → Szablony folderów.",
    "Edytuj szablony folderów": "Otwiera Ustawienia → Szablony folderów: nowe szablony, podfoldery i ich role.",
    "Folder bazowy odcinków": "Folder, w którym powstają foldery kolejnych odcinków (np. folder serii albo kanału).",
    "Wybierz folder bazowy": "Wybór folderu, w którym powstanie folder odcinka.",
    "Numer odcinka": "Numer odcinka w nazwie folderu – podpowiadany jako następny wolny w folderze bazowym.",
    "Tytuł odcinka": "Tytuł w nazwie folderu i pliku projektu (pusty – sam numer).",
    "Zostaw nagranie na miejscu": "Projekt tylko linkuje plik – zostaje tam, gdzie jest.",
    "Kopiuj nagranie do odcinka": "Kopia pliku trafia do folderu Nagrania odcinka; oryginał zostaje.",
    "Przenieś nagranie do odcinka": "Plik trafia do folderu Nagrania odcinka (na tym samym dysku od razu, między dyskami – kopiowanie i usunięcie oryginału).",
    "Zapamiętaj wybór importu": "Następnym razem bez pytania. Zmienisz to w Ustawieniach → Szablony folderów.",
    "Eksport do folderów odcinka": "Filmy trafiają do folderu Film odcinka, a sekwencje pionowe do folderu Shorts – pole folderu jest wtedy nieaktywne.",
    "Lista szablonów folderów": "Szablony folderów odcinka. Wbudowany „Odcinek YouTube” jest tylko do odczytu – zrób jego kopię przyciskiem „Duplikuj”.",
    "Nowy szablon folderów": "Dodaje pusty szablon folderów do edycji.",
    "Duplikuj szablon folderów": "Kopia zaznaczonego szablonu – także wbudowanego – do własnych zmian.",
    "Usuń szablon folderów": "Usuwa zaznaczony szablon (po „Zastosuj” albo „OK”). Istniejące foldery odcinków zostają.",
    "Nazwa szablonu folderów": "Nazwa widoczna na liście szablonów w oknie nowego projektu.",
    "Wzór nazwy folderu odcinka": "Nazwa folderu odcinka ze zmiennymi {nr}, {tytuł}, {data}.",
    "Cyfry numeru odcinka": "Ile cyfr ma numer {nr} – 3 daje „007”, 1 daje „7”.",
    "Wzór nazwy pliku projektu": "Nazwa pliku .shd; {folder} = nazwa folderu odcinka.",
    "Podfoldery szablonu": "Podfoldery tworzone w folderze odcinka. Kliknij dwukrotnie nazwę, aby ją zmienić; rola mówi, co Studio-HD tam zapisuje.",
    "Dodaj podfolder": "Dodaje podfolder do szablonu.",
    "Usuń podfolder": "Usuwa zaznaczony podfolder z szablonu.",
    "Podfolder wyżej": "Przesuwa zaznaczony podfolder w górę listy.",
    "Podfolder niżej": "Przesuwa zaznaczony podfolder w dół listy.",
    "Rola podfolderu": "Co trafia do tego podfolderu: nagrania OBS, film główny, Shortsy, miniatury, napisy i opis albo głos. Każda rola raz.",
    "Import nagrań spoza odcinka": "Co zrobić z nagraniem spoza folderu odcinka przy imporcie do projektu odcinka.",
}
for _label in ("Prostokąt", "Elipsa", "Trójkąt", "Linia", "Strzałka", "Strzałka podwójna", "Gwiazda", "Wielokąt",
               "Dymek", "Odznaka / wybuch", "Serce", "Ptaszek", "Krzyżyk"):
    TIPS[_label] = _SHAPE

# Tryb Wideo, etap 7: przejścia, efekty, kolor
TIPS.update({
    "Przejście – Przenikanie": "Obraz jednego klipu płynnie przechodzi w drugi. Przeciągnij na cięcie albo kliknij.",
    "Przejście – Przez czerń": "Pierwszy klip gaśnie do czerni, drugi się z niej wyłania. Przeciągnij na cięcie.",
    "Przejście – Przez biel": "Przejście przez biały błysk – dobre na zmianę sceny. Przeciągnij na cięcie.",
    "Przejście – Przesunięcie": "Drugi klip wsuwa się i wypycha pierwszy w wybranym kierunku. Przeciągnij na cięcie.",
    "Przejście – Wipe": "Twarda krawędź odsłania drugi klip w wybranym kierunku. Przeciągnij na cięcie.",
    "Przejście – Zoom": "Najazd na pierwszy klip i odjazd z drugiego z przenikaniem. Przeciągnij na cięcie.",
    "Przejście – Rozmycie": "Pierwszy klip rozmywa się, a drugi wyostrza z rozmycia. Przeciągnij na cięcie.",
    "Przejście – Whip": "Szybki obrót kamery z rozmyciem ruchu (whip pan). Przeciągnij na cięcie.",
    "Domyślna długość przejścia": "Długość nowych przejść (z kafelka, przeciągania i skrótu Ctrl+Shift+T).",
    "Rodzaj przejścia": "Zmień rodzaj zaznaczonego przejścia.",
    "Kierunek przejścia": "Kierunek ruchu przejścia (przesunięcie, wipe, whip).",
    "Długość przejścia": "Czas trwania przejścia. Możesz też ciągnąć krawędź bloku przejścia na osi czasu.",
    "Usuń przejście": "Usuwa zaznaczone przejście – zostaje zwykłe cięcie (Delete).",
    "Dodaj domyślne przejście": "Przenikanie na cięciach zaznaczonego klipu, a bez zaznaczenia – na cięciu najbliższym "
                                "głowicy.",
    "Efekt – Potrząśnięcie": "Drgania kamery (np. przy wybuchu). Przeciągnij na klip albo kliknij.",
    "Efekt – Błysk": "Krótki błysk koloru w wybranym momencie, opcjonalnie powtarzany. Przeciągnij na klip.",
    "Efekt – Glitch": "Zakłócenia cyfrowe: rozjechane kanały i przesunięte pasy obrazu. Przeciągnij na klip.",
    "Efekt – Rozmycie": "Rozmycie całego klipu; siłę można animować klatkami kluczowymi. Przeciągnij na klip.",
    "Efekt – Kluczowanie koloru": "Green screen: usuwa zielone (albo niebieskie) tło nagrania – widać pod nim ścieżki "
                                  "niżej. Przeciągnij na klip, potem dobierz kolor i tolerancję w zakładce Efekty.",
    "Dodaj efekt": "Dodaje efekt do klipu. Efekty działają po kolei od góry listy.",
    "Efekt wyżej": "Przesuwa zaznaczony efekt wyżej na liście (wcześniej w kolejności).",
    "Efekt niżej": "Przesuwa zaznaczony efekt niżej na liście (później w kolejności).",
    "Usuń efekt": "Usuwa zaznaczony efekt z klipu.",
    "Kolor efektu": "Kolor błysku.",
    "Parametr efektu": "Ustawienie zaznaczonego efektu – zmiana widoczna od razu w podglądzie.",
    "Kolor – Ciepły": "Cieplejsze, złote barwy. Przeciągnij na klip wideo albo kliknij.",
    "Kolor – Chłodny": "Chłodniejsze, niebieskawe barwy. Przeciągnij na klip wideo albo kliknij.",
    "Kolor – Kino": "Kinowy wygląd: mocniejszy kontrast, przygaszone kolory i winieta.",
    "Kolor – Wyblakły": "Spłaszczony kontrast i mniej nasycone barwy, jak stara fotografia.",
    "Kolor – Żywy": "Mocniejsze nasycenie i kontrast – kolory gry wyskakują z ekranu.",
    "Kolor – Noc": "Ciemniej i chłodniej, jak scena nocna.",
    "Kolor – Retro": "Ciepła sepia z winietą, klimat starego filmu.",
    "Kolor – Czarno-biały kontrast": "Czarno-biały obraz z mocnym kontrastem.",
    "Preset kolorystyczny": "Gotowy zestaw ustawień koloru; suwaki poniżej możesz potem dostroić.",
    "Resetuj kolor": "Usuwa wszystkie korekty koloru klipu.",
    "Jasność klipu": "Rozjaśnia albo przyciemnia obraz klipu.",
    "Kontrast klipu": "Zwiększa albo zmniejsza różnicę między jasnymi a ciemnymi partiami.",
    "Nasycenie klipu": "Intensywność kolorów: w lewo do szarości, w prawo – mocniejsze barwy.",
    "Ekspozycja klipu": "Jak przysłona w aparacie: mnoży jasność całego obrazu.",
    "Temperatura barw klipu": "W lewo – chłodniej (niebiesko), w prawo – cieplej (pomarańczowo).",
    "Odcień klipu": "Obraca wszystkie barwy po kole kolorów.",
    "Czarno-biały klip": "Odbarwia obraz – częściowo albo całkiem.",
    "Sepia klipu": "Nadaje brązowawy ton starej fotografii.",
    "Winieta klipu": "Przyciemnia brzegi kadru i kieruje wzrok na środek.",
    "Rozmiar winiety": "Jak daleko od brzegów sięga przyciemnienie winiety.",
    "Wyostrzenie klipu": "Wyostrza krawędzie obrazu.",
    "Rozmycie klipu (filtr)": "Stałe rozmycie obrazu klipu (do animacji użyj efektu Rozmycie).",
    "Przyciemnienie klipu": "Przyciemnia klip, np. tło pod napisami albo rozmyte tło w pionie.",
    "Rozmyte tło pod klipem": "Dodaje pod klipem jego rozmytą, powiększoną kopię zamiast czarnych pasów.",
    "Rozmyte tło zamiast czarnych pasów": "Wolne miejsce w kadrze pionowym wypełnia rozmyta, przyciemniona kopia gry.",
})

# Tryb Wideo, etap 9: długie filmy – sekwencje zagnieżdżone i rozdziały YouTube
TIPS.update({
    "Dodaj rozdział": "Dodaje w miejscu głowicy znacznik-rozdział YouTube (niebieska chorągiewka). Nazwę zmienisz "
                      "dwuklikiem. Na istniejącym znaczniku – oznacza go jako rozdział.",
    "Rozdziały YouTube…": "Lista rozdziałów do opisu filmu na YouTube (0:00 Intro, …) z oznaczonych rozdziałów – "
                          "a gdy ich brak, ze wszystkich znaczników. Sprawdza zasady YouTube; kopiuj albo zapisz .txt.",
    "Zagnieźdź zaznaczone": "Przenosi zaznaczone klipy (z połączonym dźwiękiem) do nowej sekwencji i wstawia ją w ich "
                            "miejsce jako jeden klip – np. intro albo powtarzalny segment. Dwuklik otwiera ją do edycji.",
    "Rozbij sekwencję zagnieżdżoną": "Zastępuje klip sekwencji kopiami jej klipów z użytego fragmentu. Sekwencja "
                                     "zostaje w projekcie.",
    "Otwórz sekwencję zagnieżdżoną": "Otwiera sekwencję z zaznaczonego klipu do edycji (jak dwuklik). Zmiany widać "
                                     "wszędzie, gdzie jest użyta.",
    "Wróć do sekwencji nadrzędnej": "Wraca do sekwencji, z której otwarto zagnieżdżoną.",
    "Nowa sekwencja w zakładce": "Nowa sekwencja (np. Short 9:16) albo kopia bieżącej – otwiera się w nowej zakładce, "
                                 "w tym samym projekcie.",
    "Wszystkie sekwencje projektu": "Lista wszystkich filmów projektu: Filmy, Shortsy i sekwencje zagnieżdżone. "
                                    "Klik otwiera zamkniętą zakładkę i przechodzi do niej.",
    "Zamknij zakładkę": "Zamyka zakładkę (Ctrl+W, środkowy przycisk myszy) – sekwencja zostaje w projekcie, "
                        "otworzysz ją z listy ▾.",
    "Następna zakładka sekwencji": "Przechodzi do następnej otwartej zakładki sekwencji (w kółko).",
    "Poprzednia zakładka sekwencji": "Przechodzi do poprzedniej otwartej zakładki sekwencji (w kółko).",
    "Zamknij zakładkę sekwencji": "Zamyka bieżącą zakładkę – sekwencja zostaje w projekcie, w liście ▾ pod osią. "
                                  "Ostatniej zakładki nie można zamknąć.",
    "Zmień nazwę sekwencji…": "Zmienia nazwę bieżącej sekwencji (też dwuklik na zakładce). Ctrl+Z przywraca "
                              "poprzednią nazwę.",
    "Duplikuj sekwencję": "Pełna, niezależna kopia sekwencji w nowej zakładce – np. druga wersja Shorta do "
                          "porównania.",
    "Nowa sekwencja z zaznaczenia": "Kopia zaznaczonych klipów (z dźwiękiem, efektami i napisami) w nowej "
                                    "sekwencji od 0 – ten sam rozmiar i kl/s. Otwiera się w nowej zakładce.",
    "Nowa sekwencja z zakresu I/O": "Cały materiał zakresu I/O (wszystkie ścieżki, cięcia na granicach) w nowej "
                                    "sekwencji – np. 20-minutowy film z 2-godzinnego nagrania.",
    "Rozdziały z zakresu I/O": "Tylko znaczniki z zakresu I/O, czasy liczone od jego początku – jak w eksporcie "
                               "zakresu.",
    "Kopiuj rozdziały": "Kopiuje listę rozdziałów do schowka – wklej ją w opis filmu na YouTube.",
    "Zapisz rozdziały do pliku": "Zapisuje listę rozdziałów do pliku tekstowego (UTF-8).",
    "Zapisz rozdziały obok filmu": "Po eksporcie zapisuje obok pliku MP4 tekst z rozdziałami YouTube (czasy względem "
                                   "początku eksportowanego zakresu).",
})

# poprawki 2.1, etap 15: układ okna Trybu Wideo jak w Filmorze (panel biblioteki z zakładkami)
TIPS.update({
    "Biblioteka – Media": "Nagrania i obrazy: media projektu, sekwencje do zagnieżdżenia, biblioteka, kolekcje. "
                          "Przeciągnij kafelek na oś czasu albo kliknij go dwukrotnie.",
    "Biblioteka – Audio": "Muzyka, efekty dźwiękowe i nagrania głosu. Kliknij środek kafelka, aby odsłuchać; "
                          "przeciągnij na oś, aby wstawić.",
    "Biblioteka – Tytuły": "Napisy z gotową animacją – klik wstawia napis w miejscu głowicy.",
    "Biblioteka – Przejścia": "Przejścia między klipami – przeciągnij na cięcie albo kliknij.",
    "Biblioteka – Efekty": "Efekty klipu (potrząśnięcie, błysk, glitch, rozmycie) i presety kolorystyczne.",
    "Biblioteka – Elementy": "Kształty, zapisane elementy z Grafiki, ikony, naklejki i wycięte PNG jako klipy "
                             "nakładek.",
    "Biblioteka – Układy": "Szablony pionowe 9:16 (Shorts, TikTok) tworzone z bieżącej sekwencji.",
    "Biblioteka – Znaczniki": "Znaczniki, highlighty i rozdziały YouTube bieżącej sekwencji.",
    "Pokaż / ukryj kategorie": "Zwija lub rozwija listę kategorii po lewej – więcej miejsca na kafelki. Przy wąskim "
                               "panelu kategorie zwijają się same.",
    "Duże kafelki": "Przełącza między małymi i dużymi miniaturami w siatce.",
    "Zamknij Właściwości": "Wraca do biblioteki (na ostatnio używaną zakładkę). Skrót: Esc, gdy kursor jest w panelu.",
    "Właściwości klipu": "Otwiera Właściwości zaznaczonego klipu w miejscu biblioteki (jak dwuklik na klipie).",
    "Pokaż bibliotekę": "Zamyka Właściwości i pokazuje bibliotekę.",
})

# etap 16 – Właściwości klipu w zakładkach (Filmora)
TIPS.update({
    "Resetuj zakładkę": "Przywraca wartości domyślne tylko w bieżącej zakładce (np. Wideo albo Dźwięk) – jednym "
                        "krokiem, który cofniesz Ctrl+Z.",
    "Poziom ścieżki": "Poziom dźwięku ścieżki tego klipu podczas odtwarzania (zielony – średni, jasna kreska – "
                      "szczyt, czerwony – przesterowanie).",
    "Siła odszumiania": "Jak mocno usuwać szum tła: słabe zostawia więcej naturalnego brzmienia, mocne czyści "
                        "dokładniej, ale głos może brzmieć sztucznie.",
    "Czas trwania klipu": "Długość klipu na osi czasu. Zmiana długości zmienia prędkość (dłużej = wolniej).",
    "Klatki kluczowe klipu": "Wszystkie klatki kluczowe klipu z czasem i właściwościami. Kliknięcie przenosi głowicę "
                             "do klatki.",
    "Usuń klatki kluczowe w tej chwili": "Usuwa klatki kluczowe wszystkich właściwości w miejscu głowicy (albo w "
                                         "klatce zaznaczonej na liście).",
    "Kolor tła do usunięcia": "Kolor płótna, który ma zniknąć (zwykle zielony albo niebieski). Wybierz odcień "
                              "najbliższy tłu w nagraniu.",
    "Zielone tło": "Ustawia kolor klucza na typowe zielone płótno (green screen).",
    "Niebieskie tło": "Ustawia kolor klucza na typowe niebieskie płótno (blue screen).",
    # etap 21 – pipeta na podglądzie
    "Pobierz kolor tła z podglądu": "Pipeta: kliknij w tło na podglądzie – ten kolor zniknie. Liczy się obraz "
                                    "samego klipu bez kluczowania (mediana 5×5 pikseli); przeciągnięcie zaznacza "
                                    "obszar do uśrednienia. Esc albo prawy przycisk – anuluj.",
    "Pobierz kolor z podglądu": "Pipeta: kliknij na podglądzie, aby pobrać kolor z kadru (mediana 5×5 pikseli); "
                                "przeciągnięcie zaznacza obszar do uśrednienia. Esc albo prawy przycisk – anuluj.",
    "Kolor cienia": "Kolor cienia pod klipem.",
})

# etap 28 – nagrywanie głosu (zakładka „Głos”, ● w pasku transportu, Ustawienia → Wideo)
TIPS.update({
    "Biblioteka – Głos": "Nagrywanie komentarza z mikrofonu: wybór mikrofonu, wskaźnik poziomu, czułość, tryb dubli i duży przycisk ● Nagraj. Nagranie trafia na ścieżkę „Głos” w miejscu mowy.",
    "Nagraj głos": "Nagrywa komentarz z mikrofonu. Przy lecącym filmie – od razu, w miejscu mowy; przy zatrzymanym – odliczanie 3 s i nagrywanie od głowicy. Ponowne ● albo Spacja kończy, Esc odrzuca nagranie.",
    "Zatrzymaj nagrywanie": "Kończy komentarz – nagranie trafia na oś czasu jednym krokiem (Ctrl+Z je cofnie), film gra dalej. Spacja kończy i zatrzymuje film, Esc odrzuca nagranie.",
    "Nie znaleziono mikrofonu": "Windows nie widzi żadnego mikrofonu. Podłącz go i kliknij „Odśwież listę mikrofonów” – sprawdź też Ustawienia → Prywatność i zabezpieczenia → Mikrofon.",
    "Mikrofon": "Mikrofon, z którego nagrywasz głos. „Domyślny mikrofon systemu” – ten wybrany w Windows.",
    "Odśwież listę mikrofonów": "Ponownie wyszukuje mikrofony – np. po podłączeniu słuchawek z mikrofonem.",
    "Czułość mikrofonu": "Wzmocnienie nagrania (25–400 %). Ustaw tak, by wskaźnik przy normalnym mówieniu dochodził do żółtego pola, a nie do czerwonego.",
    "Test mikrofonu": "Włącza sam wskaźnik poziomu bez nagrywania – powiedz kilka słów i sprawdź, czy nie jest za cicho ani za głośno.",
    "Tryb dubli": "Co się dzieje, gdy nagrywasz w miejscu, gdzie już jest głos: nowa ścieżka „Głos 2” (oba duble zostają, wybierzesz lepszy) albo nadpisanie fragmentu na pierwszej ścieżce głosu.",
    "Nagrywaj tylko w zakresie I/O": "Odtwarza od 2 s przed punktem In, nagrywa od In do Out i zatrzymuje się sama na Out – do poprawek konkretnego zdania.",
    "Odliczanie przed nagraniem": "Przy zatrzymanym filmie odlicza 3-2-1 na podglądzie przed startem nagrywania. Przy lecącym filmie nagrywanie zawsze startuje od razu.",
    "Wycisz ścieżki z głosem": "Podczas nagrywania nie słychać wcześniejszych nagrań głosu – nie mylą i nie nagrywają się ponownie. Reszta dźwięku filmu gra.",
    "Wycisz cały dźwięk": "Podczas nagrywania podgląd jest zupełnie cichy – do nagrywania bez słuchawek, gdy dźwięk z głośników nagrałby się razem z głosem.",
    "Normalizuj po nagraniu": "Mierzy głośność nagrania i od razu ustawia ją na −14 LUFS (jak YouTube) – w tym samym kroku cofania.",
    "Voice to text": "Po nagraniu tworzy napisy z rozpoznanej mowy w nowej linii „Napisy – Głos” nad obrazem (styl „Narracja”).",
    "Panel nagrywania głosu": "Otwiera zakładkę „Głos” w bibliotece: mikrofon, poziom, czułość i opcje nagrywania.",
    "Folder nagrań": "Gdzie zapisywać nagrania głosu. Puste pole – obok pliku projektu, w folderze „<nazwa projektu> – nagrania”.",
    "Wybierz folder nagrań": "Wybiera folder na nagrania głosu.",
    "Format nagrania": "WAV 48 kHz mono, 16-bit (wystarczy do komentarza) albo 24-bit (większy zapas przy cichym mikrofonie).",
    "Opóźnienie mikrofonu": "Przesunięcie nagrań względem obrazu w milisekundach. Gdy głos na osi jest za późno względem tego, co widziałeś, wpisz wartość dodatnią.",
    "Przypominaj o słuchawkach przed nagraniem": "Przy pierwszym nagraniu w sesji przypomina, by nagrywać w słuchawkach – inaczej dźwięk filmu nagra się razem z głosem.",
    "Voice to text – niedostępne": "Napisy z mowy wymagają modelu rozpoznawania – pobierz go w Ustawieniach → Mowa i napisy (działa na tym komputerze, bez internetu i bez opłat).",
    "Generuj napisy z głosu": "Rozpoznaje mowę (Whisper, na tym komputerze) w klipie albo całej ścieżce głosu i tworzy napisy w linii „Napisy – Głos”. Ponowne użycie zastępuje napisy, których nie poprawiałeś ręcznie.",
})

# etap 29 – rozpoznawanie mowy (Ustawienia → Mowa i napisy, okno „Generuj napisy z głosu”)
TIPS.update({
    "Anuluj rozpoznawanie mowy": "Przerywa rozpoznawanie mowy (także zadania w kolejce). Napisy już na osi zostają.",
    # --- etap 33: bloczek „Zadania w tle”
    "Anuluj zadanie": "Przerywa to zadanie w tle (np. rozpoznawanie mowy albo pobieranie modelu). To, co już "
                      "powstało na osi, zostaje.",
    "Zwiń / rozwiń zadania w tle": "Zwija bloczek „Zadania w tle” do jednej linii ze wspólnym postępem albo "
                                   "rozwija listę zadań z etapem i czasem do końca.",
    "Rozpoznawaj ścieżkę mikrofonu": "Nagranie z OBS z kilkoma ścieżkami dźwięku: ścieżka nazwana np. „Mikrofon”, „Mikro”, „Mic” albo „Głos” trafia przy wstawianiu na ścieżkę z głosem – od razu działa „Generuj napisy z głosu” i ściszanie muzyki. Dźwięk gry i Discord omijają tę ścieżkę.",
    "Zakres napisów z głosu": "Ten klip – tylko kliknięty klip głosu. Cała ścieżka głosu – wszystkie klipy tej ścieżki po kolei. Zakres I/O – klipy ścieżki między punktami In i Out.",
    "Model rozpoznawania mowy": "Zainstalowany model Whisper. Większy model to lepsza jakość polskiego, ale dłuższe rozpoznawanie.",
    "Pobierz modele…": "Otwiera Ustawienia → Mowa i napisy, gdzie pobierzesz albo usuniesz modele rozpoznawania mowy.",
    "Język nagrania": "Język, w którym mówisz. „Wykryj automatycznie” myli się przy krótkich klipach i okrzykach w grze – lepiej wybrać język.",
    "Język napisów": "Napisy w języku oryginału, po angielsku albo w obu wersjach (tłumaczenie – w kolejnej wersji).",
    "Folder modeli": "Gdzie leżą pobrane modele (domyślnie %LOCALAPPDATA%\\StudioHD\\models – nie wędrują z profilem Windows).",
    "Otwórz folder modeli": "Otwiera folder z pobranymi modelami w Eksploratorze.",
    "Zmień folder modeli": "Przenosi modele do innego folderu (np. na inny dysk) – pliki są przenoszone od razu.",
    "Urządzenie rozpoznawania": "Automatycznie – karta NVIDIA, gdy jest Pakiet przyspieszenia, inaczej procesor. Procesor działa wszędzie, karta NVIDIA jest kilka–kilkanaście razy szybsza.",
    "Model domyślny": "Model używany, gdy nie wybierzesz innego w oknie generowania. Automatycznie: large-v3 turbo z kartą NVIDIA, small na procesorze.",
    "Słownik": "Nazwy gier, postaci, miejsc i nicki po przecinku – model zapisze je poprawnie (np. „Shadowheart” zamiast „Shadow of Art”).",
    "Dziel napisy po słowach": "Długie zdania są dzielone dokładnie między słowami według czasu wypowiedzi (rozpoznawanie ok. 10–20 % wolniej).",
    "Pobierz model": "Pobiera model z serwera (Hugging Face / NVIDIA) i sprawdza sumę kontrolną. Przerwane pobieranie wznowi się od miejsca przerwania.",
    "Anuluj pobieranie": "Przerywa pobieranie – pobrana część zostaje i następne „Pobierz” wznowi od tego miejsca.",
    "Usuń model": "Usuwa model z dysku, zwalniając miejsce. Można go pobrać ponownie.",
})

# stałe opisy kontrolek rozpoznawanych po typie / właściwości
GENERIC = {
    "color": "Kliknij, aby wybrać kolor – zmiana widoczna od razu. Ostatnio używane kolory są w próbniku.",
    "swatch": "Kliknij, aby nadać ten kolor zaznaczonemu elementowi.",
    "collapsible": "Kliknij, aby zwinąć lub rozwinąć tę sekcję.",
    "emoji": "Kliknij, aby wstawić to emoji jako naklejkę.",
    "format_new": "Kliknij, aby utworzyć projekt w tym formacie.",
    "format_variant": "Zaznacz, aby wygenerować ten wariant z Mastera (układ według sekcji i stref bezpiecznych).",
}

_SHORTCUT_SUFFIX = re.compile(r"\s{2}\(.*\)$")
_index: dict[str, str] = {}
_index_lang = ""


def _norm(text: str) -> str:
    t = _SHORTCUT_SUFFIX.sub("", (text or "").replace("&", "")).replace("…", "").replace("★", "")
    return " ".join(t.split()).casefold()


def _lookup(text: str) -> str | None:
    global _index, _index_lang
    if _index_lang != language() or not _index:
        _index = {}
        for k in TIPS:
            _index[_norm(k)] = k
        for k in TIPS:
            _index.setdefault(_norm(tr(k)), k)
        _index_lang = language()
    return _index.get(_norm(text)) if text else None


def _clean_title(text: str) -> str:
    return " ".join(_SHORTCUT_SUFFIX.sub("", text.replace("&", "")).split())


def tip_html(title: str, desc: str, shortcut: str = "") -> str:
    head = f"<b>{html.escape(title)}</b>"
    if shortcut:
        from studio_hd.ui.theme import current
        head += f"&nbsp;&nbsp;<span style='color:{current().text_dim}'>{html.escape(shortcut)}</span>"
    if not desc:
        return head
    body = html.escape(desc)
    if len(desc) <= 60:  # krótki opis w jednej linii
        return f"{head}<br><nobr>{body}</nobr>"
    # dłuższy opis łamany do stałej szerokości (tabela jest blokiem, więc bez dodatkowego <br>)
    return (f"{head}<table width='320' cellspacing='0' cellpadding='0' style='margin-top:3px'>"
            f"<tr><td>{body}</td></tr></table>")


def set_tip(obj: QObject, key: str) -> None:
    """Wiąże przycisk/akcję z opisem z ``TIPS`` (klucz = polska etykieta)."""
    obj.setProperty("tip_key", key)
    k = _lookup(key) or key
    if isinstance(obj, (QWidget, QAction)):
        obj.setToolTip(tr(k))
        obj.setStatusTip(tr(TIPS.get(k, "")))


def describe(obj: QObject | None) -> str | None:
    """Zwraca HTML podpowiedzi dla przycisku, akcji lub karty – albo None, gdy brak opisu."""
    if obj is None:
        return None
    action = obj if isinstance(obj, QAction) else (obj.defaultAction() if isinstance(obj, QToolButton) else None)
    shortcut = ""
    if action is not None and not action.shortcut().isEmpty():
        shortcut = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
    sources = [o for o in (action, obj) if o is not None]
    # 1) jawny klucz
    for o in sources:
        key = o.property("tip_key")
        if key:
            k = _lookup(key) or key
            if k in TIPS:
                return tip_html(tr(k), tr(TIPS[k]), shortcut)
    # 2) kontrolki rozpoznawane po właściwościach / typie
    title_p = obj.property("collapsible")
    if title_p:
        return tip_html(tr(str(title_p)), tr(GENERIC["collapsible"]))
    sw = obj.property("swatch")
    if sw:
        return tip_html(str(sw).upper(), tr(GENERIC["swatch"]))
    em = obj.property("emoji")
    if em:
        return tip_html(str(em), tr(GENERIC["emoji"]))
    fk = obj.property("format_key")
    if fk:
        from studio_hd.core.formats import FORMATS
        f = FORMATS.get(str(fk))
        if f is not None:
            kind = "format_variant" if isinstance(obj, QCheckBox) else "format_new"
            return tip_html(f"{tr(f.name)}  {f.w}×{f.h}", tr(GENERIC[kind]))
    from studio_hd.ui.widgets import ColorButton
    if isinstance(obj, ColorButton):
        return tip_html(tr("Kolor") + f": {obj.color().upper()}", tr(GENERIC["color"]))
    # 3) dopasowanie po etykiecie / krótkiej podpowiedzi
    for o in sources:
        for text in (o.text() if hasattr(o, "text") else "", o.toolTip()):
            k = _lookup(text)
            if k:
                return tip_html(_clean_title(text) or tr(k), tr(TIPS[k]), shortcut)
    return None


class _TipFilter(QObject):
    def eventFilter(self, obj, ev):  # noqa: N802 - API Qt
        if ev.type() != QEvent.Type.ToolTip:
            return False
        try:
            if isinstance(obj, QMenu):
                a = obj.actionAt(ev.pos())
                text = describe(a) if a is not None and not a.isSeparator() else None
                if text:
                    QToolTip.showText(ev.globalPos(), text, obj, obj.actionGeometry(a))
                    return True
                return False
            if isinstance(obj, QWidget) and (isinstance(obj, QAbstractButton) or obj.property("format_key")
                                            or obj.property("start_card")):
                text = describe(obj)
                if text:
                    QToolTip.showText(ev.globalPos(), text, obj)
                    return True
        except RuntimeError:  # obiekt usunięty w trakcie
            return False
        return False


_filter: _TipFilter | None = None


def install_tips(app: QApplication) -> None:
    global _filter
    if _filter is None:
        _filter = _TipFilter(app)
        app.installEventFilter(_filter)

# Poprawki 2.2, etap 19: fala dźwięku na osi
TIPS.update({
    "Fala dźwięku": "Jak rysować falę dźwięku na klipach osi czasu: od dolnej krawędzi klipu (lepiej widać głośne i "
                    "ciche fragmenty) albo symetrycznie wokół środka.",
    "Skala fali": "Liniowa – wysokość fali jak głośność; Decybele – ciche dźwięki są lepiej widoczne.",
})

# Poprawki 2.2, etap 18: prędkość podglądu
TIPS.update({
    "Prędkość odtwarzania": "Prędkość podglądu dla Spacji i przycisku Odtwórz (0,25×–10×) – do szybkiego przeglądania "
                            "długich nagrań. Do 2× dźwięk gra z zachowaną wysokością, szybciej – bez dźwięku. Nie "
                            "zmienia filmu ani eksportu. Skróty: Ctrl+Shift+. szybciej, Ctrl+Shift+, wolniej.",
    "Szybsze odtwarzanie podglądu": "Następna prędkość podglądu z listy (do 10×).",
    "Wolniejsze odtwarzanie podglądu": "Poprzednia prędkość podglądu z listy (od 0,25×).",
})

# Nowości 2.3, etap 24: Scenariusz
TIPS.update({
    "Napis scenariusza – 1. styl": "Wstawia napis scenariusza w miejscu głowicy w 1. stylu (domyślnie „Narracja” – "
                                   "biały). Działa w trakcie odtwarzania: stukaj w rytm wypowiedzi, poprzedni napis "
                                   "kończy się w tej chwili. Teksty wpiszesz w oknie Scenariusz.",
    "Napis scenariusza – 2. styl": "Wstawia napis scenariusza w miejscu głowicy w 2. stylu (domyślnie „Gra” – żółty, "
                                   "gdy mówisz o grze).",
    "Scenariusz…": "Wszystkie napisy scenariusza jako jeden tekst (Markdown): blok „## numer · czas · styl”, pod nim "
                   "treść z enterami. Popraw, skopiuj, przetłumacz i wklej z powrotem – teksty trafią do tych samych "
                   "napisów po numerach.",
    "Style napisów scenariusza…": "Wygląd napisów scenariusza: kolor, obrys, wielkość, położenie. Zmiana stylu "
                                  "poprawia wszystkie jego napisy; kolejność to klawisze T i G.",
    "Pokaż też zwykłe napisy": "Dokłada do scenariusza pozostałe napisy z osi (Dodaj napis, Tytuły) – w tej samej "
                               "numeracji po kolejności na osi.",
    "Śledź głowicę": "Przejście kursora do innego bloku przesuwa głowicę na początek jego napisu.",
    "Odśwież z osi": "Wczytuje scenariusz od nowa z osi czasu (niezapisane zmiany w oknie przepadną).",
    "Tekst scenariusza": "Każdy blok zaczyna linia „## numer” (po niej czas i nazwa stylu), pod nią treść napisu – "
                         "entery zostają. Numer wiąże blok z napisem na osi; zmiana nazwy stylu zmienia styl napisu, "
                         "nowy numer za ostatnim dodaje nowy napis. Ctrl+Enter albo Ctrl+S – Zastosuj.",
    "Kopiuj scenariusz": "Kopiuje cały tekst scenariusza do schowka (np. do sprawdzenia albo tłumaczenia).",
    "Zapisz scenariusz (.md)": "Zapisuje tekst scenariusza do pliku Markdown.",
    "Zapisz napisy (.srt)": "Zapisuje napisy w formacie SubRip (.srt) z czasami z osi – np. do YouTube.",
    "Zastosuj scenariusz": "Zapisuje tekst w napisach na osi (jeden krok cofania). Skróty: Ctrl+Enter, Ctrl+S.",
    "Style napisów scenariusza": "Style napisów tej sekwencji. 1. styl wstawia klawisz T, 2. – G.",
    "Dodaj styl napisów": "Nowy styl na wzór zaznaczonego.",
    "Usuń styl napisów": "Usuwa styl – jego napisy dostają 1. styl z listy.",
    "Styl wyżej": "Przesuwa styl wyżej (kolejność = klawisze T i G).",
    "Styl niżej": "Przesuwa styl niżej (kolejność = klawisze T i G).",
    "Nazwa stylu napisów": "Nazwa stylu – w nagłówkach bloków scenariusza i w menu.",
    "Kolor obrysu napisu": "Kolor pierwszego obrysu liter.",
    "Wielkość napisu": "Wielkość liter w procentach krótszego boku kadru (taka sama w 16:9 i 9:16).",
    "Położenie napisu": "Na dole, na środku albo na górze kadru (wieloliniowy napis rośnie od krawędzi).",
    "Odstęp napisu od krawędzi": "Odstęp od dolnej / górnej krawędzi kadru w procentach wysokości.",
    "Szerokość napisu": "Najszersza linia w procentach szerokości kadru – dłuższy tekst się zawija.",
    "Styl scenariusza": "Styl napisu scenariusza (kolor, położenie). Zwykły napis można tu zamienić w napis "
                        "scenariusza i odwrotnie.",
})

# Domyślna animacja nowych napisów (Właściwości → Animacja, Ustawienia → Tryb Wideo)
TIPS.update({
    "Domyślna animacja wejścia": "Animacja wejścia, którą dostaje każdy nowy napis (Ctrl+T, T / G scenariusza, "
                                 "wklejony tekst). „Brak” – nowe napisy bez animacji wejścia. Już wstawione napisy "
                                 "się nie zmieniają.",
    "Domyślna animacja wyjścia": "Animacja wyjścia, którą dostaje każdy nowy napis (Ctrl+T, T / G scenariusza, "
                                 "wklejony tekst). „Brak” – nowe napisy bez animacji wyjścia. Już wstawione napisy "
                                 "się nie zmieniają.",
    "Czas domyślnej animacji": "Czas trwania domyślnej animacji. „Jak w animacji” – długość wybranego presetu. "
                               "Krótki napis przycina animacje do swojej długości.",
    "Długość napisu scenariusza": "Ile trwa nowy napis scenariusza (T / G na osi i nowe bloki z okna Scenariusza). "
                                  "Napis nie zachodzi na następny – kończy się na jego początku. Już wstawione "
                                  "napisy się nie zmieniają.",
})

# animacje social media (zakładka Social, Ustawienia → Social media, Właściwości → Social)
TIPS.update({
    "Biblioteka – Social": "Animowane wezwania do działania: Subskrybuj / Obserwuj z kursorem, karta kanału z "
                           "awatarem, like, komentarz, udostępnij, zapisz, dzwonek i pasek Like + Subskrybuj + "
                           "Dzwonek. Klik wstawia animację w miejscu głowicy.",
    "Platforma animacji": "Kolory, teksty i profil kanału (awatar, nazwa) tej platformy – YouTube, TikTok, Instagram, "
                          "Facebook albo Twitch.",
    "Animacja: Przycisk z kursorem": "Przycisk Subskrybuj / Obserwuj: kursor go klika, przycisk zmienia kolor i "
                                     "tekst, a dzwonek obok się kołysze.",
    "Animacja: Przycisk z błyskiem": "Przycisk Subskrybuj / Obserwuj bez kursora – błysk przesuwa się po nim i "
                                     "przycisk zmienia stan.",
    "Animacja: Karta kanału": "Pasek z awatarem, nazwą kanału, @handle i liczbą subskrybentów oraz przyciskiem, "
                              "który klika kursor.",
    "Animacja: Awatar z plusem": "Awatar w kółku z odznaką „+”, która po stuknięciu zmienia się w ptaszek (styl "
                                 "TikToka i Instagrama).",
    "Animacja: Like": "Kciuk albo serce: wciśnięcie, wybuch kropek i licznik, który rośnie o jeden.",
    "Animacja: Komentarz": "Dymek komentarza: najpierw „pisze…”, potem pojawia się treść komentarza z Twoim "
                           "awatarem.",
    "Animacja: Udostępnij": "Strzałka udostępniania odlatuje i wraca w kolorze platformy.",
    "Animacja: Zapisz": "Zakładka wypełnia się kolorem od dołu.",
    "Animacja: Dzwonek": "Dzwonek kołysze się, rozchodzą się fale i pojawia się kropka powiadomienia.",
    "Animacja: Like + Subskrybuj + Dzwonek": "Kursor klika po kolei: like, przycisk Subskrybuj i dzwonek.",
    "Wybierz awatar": "Wybiera obraz awatara (PNG, JPG, WebP). Program zapisuje jego kopię – kwadrat do 512 px – "
                      "więc przeniesienie oryginału niczego nie psuje.",
    "Usuń awatar": "Usuwa awatar z profilu – animacje pokażą inicjały na kole w kolorze platformy.",
    "Nazwa kanału": "Nazwa kanału na karcie kanału i w komentarzu.",
    "@handle": "Nazwa użytkownika (np. @studiohd) pod awatarem, na karcie kanału i w komentarzu.",
    "Subskrybenci / obserwujący": "Tekst liczby subskrybentów albo obserwujących na karcie kanału, np. „12,3 tys.”.",
    "Szablon animacji": "Rodzaj animacji. Platforma, kolory, profil i własne teksty zostają; skala i środek też.",
    "Tekst animacji": "Tekst przycisku przed kliknięciem (np. SUBSKRYBUJ) albo podpis pod ikoną.",
    "Tekst po kliknięciu": "Tekst przycisku po kliknięciu (np. SUBSKRYBUJESZ).",
    "Treść komentarza": "Komentarz, który „wpisuje się” w dymku po kliknięciu.",
    "Chwila kliknięcia": "Po ilu sekundach od początku klipu kursor klika (kolejne kliknięcia – dzwonek, przycisk w "
                         "pasku – idą za nim).",
    "Kolor platformy": "Kolor przycisku, wypełnienia like'a, fal dzwonka i pierścienia awatara.",
    "Kolor tekstu i ikon": "Kolor tekstu na przycisku i ikon na ciemnym tle.",
    "Kolor po kliknięciu": "Kolor przycisku po kliknięciu (stan „Subskrybujesz”).",
    "Ikona like": "Kciuk w górę albo serce.",
    "Licznik startowy": "Liczba like'ów przed kliknięciem – po kliknięciu rośnie o jeden.",
    "Animacja – Kursor": "Pokazuje kursor, który dojeżdża do przycisku i go klika.",
    "Animacja – Dzwonek": "Dzwonek powiadomień obok przycisku – klikany zaraz po nim.",
    "Animacja – Licznik": "Licznik like'ów pod ikoną albo liczba subskrybentów na karcie kanału.",
    "Animacja – Ikona platformy": "Mała ikona (play, nuta, aparat…) w przycisku przed kliknięciem.",
    "Animacja – Ciemne tło": "Ciemne tło kart i ikon reakcji; wyłączone – jasne.",
    "Pobierz profil z Ustawień": "Wstawia do tej animacji aktualny awatar, nazwę i @handle z Ustawień → Social media "
                                 "(dla wybranej platformy).",
    "Inny awatar dla tego klipu": "Wybiera awatar tylko dla tej animacji – profil w Ustawieniach się nie zmienia.",
    # wersje językowe i zapisane domyślne
    "Język animacji": "Język napisów nowych animacji (SUBSKRYBUJ / SUBSCRIBE / ABONNIEREN…). Wybór zapisuje się "
                      "na tym komputerze – ten sam co w Ustawieniach → Social media.",
    "Język tej animacji": "Wersja językowa napisów tej animacji. Własne teksty poprzedniego języka zostają "
                          "zapamiętane w klipie i wracają po przełączeniu z powrotem.",
    "Słowo przy liczbie subskrybentów": "Słowo po liczbie na karcie kanału, np. „subskrybentów”, „subscribers”.",
    "Zapisz animację jako domyślną": "Zapisuje na tym komputerze wygląd tej animacji i jej teksty w bieżącym "
                                     "języku – każda nowa animacja tego rodzaju na tej platformie zacznie od nich.",
    "Usuń zapisane domyślne animacji": "Nowe animacje tego rodzaju na tej platformie wrócą do ustawień fabrycznych "
                                       "(wstawione klipy się nie zmienią).",
    "Ten język we wszystkich animacjach": "Ustawia język tej animacji we wszystkich animacjach social media "
                                          "w sekwencji – np. żeby wyeksportować wersję filmu w innym języku.",
    "Język nowych animacji": "Język napisów, w którym wstawiają się nowe animacje z zakładki Social.",
    "Edytowana wersja językowa": "Którą wersję językową tekstów edytujesz poniżej.",
    "Tekst wersji językowej": "Własny tekst tej wersji językowej dla wszystkich nowych animacji. Puste pole – tekst "
                              "wbudowany (widoczny w polu).",
    "Usuń wszystkie zapisane domyślne animacji": "Usuwa wszystkie domyślne zapisane przyciskiem „Zapisz jako "
                                                 "domyślne” – po „Zastosuj”.",
    # animacje co X minut
    "Animacje social media co X minut": "Rozkłada animacje social media w stałym rytmie przez cały film (np. "
                                        "Subskrybuj co 5 minut) na osobnej ścieżce „Social” – bez wstawiania ręcznie.",
    "Animacje we wzorze": "Zaznaczone animacje pojawiają się po kolei w kółko – np. Subskrybuj, potem Like, potem "
                          "Dzwonek.",
    "Co ile minut": "Odstęp między kolejnymi animacjami (od początku jednej do początku następnej).",
    "Pierwsza animacja po": "Kiedy pojawia się pierwsza animacja – licząc od początku filmu.",
    "Zapas przed końcem filmu": "Ostatnia animacja kończy się co najmniej tyle sekund przed końcem filmu (np. żeby "
                                "nie zasłaniała ekranu końcowego).",
    "Usuń rozłożone animacje": "Usuwa animacje rozłożone wzorem razem ze ścieżką „Social” – ręcznie wstawione "
                               "zostają.",
    "Anuluj": "Zamyka okno bez zmian.",
    "Wstaw animacje co X minut": "Rozkłada animacje według wzoru; poprzednio rozłożone zastępuje (jeden krok "
                                 "cofania).",
})

# etap 30: tłumaczenie napisów (Whisper → angielski, czat z AI) i pliki .srt
TIPS.update({
    "Język napisów": "„Jak w nagraniu” – napisy w języku mowy. „Angielski” – Whisper tłumaczy od razu na angielski "
                     "(osobna ścieżka „… (EN)” z własnymi czasami). „Oba” – dwie ścieżki, dwa przebiegi modelu.",
    "Tłumacz z AI": "Tłumaczy ścieżkę napisów przez czat z AI (Claude, ChatGPT, DeepL) bez klucza API: kopiujesz "
                    "napisy z poleceniem, wklejasz odpowiedź – powstaje nowa ścieżka z tymi samymi czasami.",
    "Importuj napisy .srt": "Wczytuje plik napisów SubRip jako nową ścieżkę napisów scenariusza (styl „Narracja”). "
                            "Gdy plik ma tyle samo napisów co ścieżka w projekcie – może przejąć jej czasy i styl.",
    "Ścieżka napisów": "Które napisy pokazuje okno: wszystkie albo jedna ścieżka (np. jeden język). „Zapisz .srt…” "
                       "zapisuje wybraną ścieżkę.",
    "Ścieżka źródłowa": "Ścieżka napisów do przetłumaczenia.",
    "Język docelowy": "Na jaki język przetłumaczyć. „Inny…” – wpisz nazwę języka i jego kod (np. węgierski, hu); "
                      "kod trafi do nazwy ścieżki i pliku .srt.",
    "Kod języka": "Dwuliterowy kod języka (np. hu, fi, tr) – YouTube rozpoznaje go w nazwie pliku „Film.hu.srt”.",
    "Kopiuj napisy do tłumaczenia": "Kopiuje do schowka polecenie dla czatu i napisy w blokach „## 1”, „## 2”… – "
                                    "wklej je do czatu (Ctrl+V).",
    "Otwórz czat w przeglądarce": "Otwiera stronę czatu wybranego w Ustawieniach → Mowa i napisy (domyślnie "
                                  "Claude.ai). Najpierw kopiuje napisy, jeśli jeszcze tego nie zrobiłeś.",
    "Odpowiedź czatu": "Wklej tu całą odpowiedź czatu – wstęp („Oto tłumaczenie:”), bloki kodu i komentarz na końcu "
                       "program pominie.",
    "Wklej odpowiedź ze schowka": "Wkleja do pola odpowiedź skopiowaną z czatu.",
    "Podgląd tłumaczenia": "Pary oryginał → tłumaczenie. Szare – brak tłumaczenia (zostanie oryginał), "
                           "pomarańczowe – dłuższe niż 2 linie.",
    "Utwórz napisy w nowym języku": "Tworzy ścieżkę „<źródło> (<KOD>)” nad źródłową: te same czasy, styl i "
                                    "animacje, nowy tekst. Ścieżka jest ukryta – włącz ją okiem. Jeden krok cofania.",
    "Czat do tłumaczenia": "Który czat otwiera przycisk w oknie „Tłumacz z AI”.",
    "Polecenie tłumaczenia": "Polecenie, które program dokleja przed napisami. {lang} – język docelowy, {glossary} – "
                             "słownik nazw.",
    "Przywróć domyślne polecenie": "Wpisuje z powrotem polecenie wbudowane w program.",
})

# własny pasek tytułu okna (Windows)
TIPS.update({
    "Minimalizuj": "Chowa okno na pasek zadań.",
    "Maksymalizuj": "Okno na cały ekran (pasek zadań zostaje). Najechanie pokazuje układy przyciągania Windows 11, "
                    "dwuklik na pasku tytułu robi to samo.",
    "Przywróć okno": "Przywraca poprzedni rozmiar okna.",
    "Własny pasek tytułu okna": "Ciemny, niższy pasek tytułu w kolorach motywu zamiast paska Windows. "
                                "Przeciąganie, przyciąganie do krawędzi i układy Windows 11 działają jak zwykle. "
                                "Zmiana po ponownym uruchomieniu programu.",
})

# miejsca bazowe animacji, domyślne Shortsy, layout bazowy grafik (Ustawienia)
TIPS.update({
    "Płótno miejsca bazowego": (
        "Które miejsce ustawiasz: dla filmów poziomych 16:9 (także kwadratowych) czy pionowych 9:16."),
    "Animacja miejsca bazowego": (
        "Animacja, której miejsce i rozmiar ustawiasz – każda ma własne."),
    "Środek w poziomie": (
        "Położenie środka animacji od lewej krawędzi kadru (50 % = środek)."),
    "Środek w pionie": (
        "Położenie środka animacji od góry kadru (50 % = środek)."),
    "Szerokość animacji": (
        "Szerokość animacji jako część szerokości kadru; wysokość zmienia się proporcjonalnie."),
    "Domyślne miejsce": (
        "Przywraca wbudowane miejsce i rozmiar tej animacji na tym płótnie."),
    "Wzorzec nazwy Shorta": (
        "Nazwa nowego Shorta z highlightu, np. „{źródło} – {highlight}” albo „Short {nr} – {highlight}”."
        " Pusta zmienna znika razem z separatorem."),
    "Wybierz layout bazowy": (
        "Otwiera galerię layoutów (wbudowane i Twoje) pasujących do tej orientacji."),
    "Bez layoutu bazowego": (
        "Nowe grafiki tej orientacji zaczynają się od pustej kartki."),
    "Zacznij od layoutu bazowego": (
        "Nowa grafika dostaje elementy i tło layoutu bazowego z Ustawień → Grafika, dopasowane do "
        "wybranego formatu. Odznacz, aby zacząć od pustej kartki."),
})

# skrypt OBS – znaczniki i odcinki (Ustawienia → OBS, okno „Odcinki z OBS”)
TIPS.update({
    "Zapisz skrypt OBS": "Zapisuje skrypt na dysku i kopiuje jego ścieżkę do schowka. Studio-HD samo go potem aktualizuje.",
    "Kopiuj ścieżkę skryptu OBS": "Kopiuje ścieżkę do pliku – wklej ją w OBS: Narzędzia → Skrypty → „+”.",
    "Pokaż skrypt OBS w folderze": "Otwiera folder, w którym leży skrypt.",
    "OBS zakłada folder odcinka": "Przy starcie nagrywania OBS tworzy folder z następnym wolnym numerem i nagrywa do niego. W skrypcie w OBS wybierzesz też jeden odcinek na kilka nagrań.",
    "Szablon odcinków z OBS": "Podfoldery i wzór nazwy odcinka. „Jak w oknie nowego projektu” – szablon wybrany tam ostatnio.",
    "Folder bazowy odcinków z OBS": "Folder, w którym OBS zakłada odcinki. Puste – ten sam, którego używa okno nowego projektu.",
    "Wstawiaj znaczniki z OBS": "Znaczniki, highlighty i rozdziały naciśnięte w OBS pojawiają się na osi razem ze wstawianym nagraniem. Jedno Ctrl+Z cofa całość.",
    "Utwórz projekt z nagrania OBS": "Nagranie z OBS ma już folder odcinka. Kliknij, aby utworzyć w nim projekt z nagraniem i znacznikami na osi.",
    "Odcinki z OBS": "Nagrania z OBS, które nie mają jeszcze projektu – najnowsze na górze. Dwuklik tworzy projekt.",
    "Tytuł odcinka z OBS": "Tytuł trafi do nazwy folderu i projektu. Pusty – zostaje sam numer.",
    "Wstaw nowe nagranie z OBS": "Nagranie zrobione w OBS do tego projektu nie jest jeszcze na osi. Kliknij, aby wstawić je na koniec otwartej sekwencji razem ze znacznikami.",
    "Szukaj projektu": "Wpisz część nazwy projektu albo folderu. Strzałki góra / dół zmieniają zaznaczenie, Enter zaczyna nagrywanie.",
    "Projekty do nagrywania": "Odcinki i projekty Studio-HD, ostatnio używane na górze. Nagranie trafi do podfolderu nagrań odcinka albo obok pliku projektu. Dwuklik zaczyna nagrywanie.",
    "Pokaż folder odcinka": "Otwiera folder odcinka w Eksploratorze.",
})

# Studio-HD Publikator (osobny program)
TIPS.update({
    "Opublikuj…": "Otwiera ten odcinek w Studio-HD Publikatorze, który wysyła film i Shorts na YouTube. Działa dla projektów w folderze odcinka.",
})
