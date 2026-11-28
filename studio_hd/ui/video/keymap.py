"""Skróty trybu Wideo: schemat jak w Filmorze (domyślny) albo jak w Camtasii."""
from __future__ import annotations

SCHEMES = {"filmora": "Filmora", "camtasia": "Camtasia"}
DEFAULT_SCHEME = "filmora"

# id: (etykieta, Filmora, Camtasia)
KEYS: dict[str, tuple[str, str | tuple, str | tuple]] = {
    "play": ("Odtwórz / pauza", "Space", "Space"),
    "split": ("Podziel w miejscu głowicy", "Ctrl+B", "S"),
    "delete": ("Usuń klip", ("Delete", "Backspace"), ("Delete", "Backspace")),
    "ripple_delete": ("Usuń i zamknij lukę", "Shift+Delete", ("Ctrl+Delete", "Shift+Delete")),
    "marker": ("Dodaj znacznik", "M", "M"),
    "next_marker": ("Następny znacznik", "Shift+M", "Ctrl+]"),
    "prev_marker": ("Poprzedni znacznik", "Ctrl+Shift+M", "Ctrl+["),
    "highlight": ("Początek / koniec highlightu", "H", "H"),
    "save_highlight": ("Zapisz zakres I/O jako highlight", "Ctrl+H", "Ctrl+H"),
    "short_from_range": ("Utwórz Shorta z highlightu…", "", ""),
    "batch_export": ("Eksportuj Shortsy…", "", ""),
    "mark_in": ("Początek zakresu", "I", "I"),
    "mark_out": ("Koniec zakresu", "O", "O"),
    "clear_range": ("Wyczyść zakres", "Alt+X", "Alt+X"),
    "shuttle_back": ("Odtwarzaj do tyłu (J)", "J", "J"),
    "shuttle_stop": ("Zatrzymaj (K)", "K", "K"),
    "shuttle_fwd": ("Odtwarzaj / przyspiesz (L)", "L", "L"),
    "play_faster": ("Szybsze odtwarzanie podglądu", "Ctrl+Shift+.", "Ctrl+Shift+."),
    "play_slower": ("Wolniejsze odtwarzanie podglądu", "Ctrl+Shift+,", "Ctrl+Shift+,"),
    "prev_frame": ("Poprzednia klatka", "Left", "Left"),
    "next_frame": ("Następna klatka", "Right", "Right"),
    "prev_edit": ("Poprzednie cięcie", "Up", "Ctrl+Left"),
    "next_edit": ("Następne cięcie", "Down", "Ctrl+Right"),
    "go_start": ("Na początek", "Home", "Home"),
    "go_end": ("Na koniec", "End", "End"),
    "zoom_in": ("Przybliż oś czasu", ("Ctrl+=", "Ctrl++"), ("Ctrl+=", "Ctrl++")),
    "zoom_out": ("Oddal oś czasu", "Ctrl+-", "Ctrl+-"),
    "zoom_fit": ("Cała oś czasu", "Shift+Z", "Ctrl+9"),
    "trim_start": ("Przytnij początek do głowicy", "Alt+[", "Alt+["),
    "trim_end": ("Przytnij koniec do głowicy", "Alt+]", "Alt+]"),
    "snapping": ("Przyciąganie", "N", "N"),
    "linking": ("Łączenie obrazu i dźwięku", "Ctrl+Alt+L", "Ctrl+Alt+L"),
    "unlink": ("Odłącz dźwięk od obrazu", "Ctrl+Alt+D", "Ctrl+Alt+D"),
    "link": ("Połącz obraz i dźwięk", "", ""),
    "mute_clip": ("Wycisz dźwięk klipu", "Ctrl+Alt+M", "Ctrl+Alt+M"),
    "normalize_clip": ("Normalizuj głośność klipu", "", ""),
    "toggle_clip": ("Włącz / wyłącz klip", "Shift+E", "Shift+E"),
    "select_all": ("Zaznacz wszystkie klipy", "Ctrl+A", "Ctrl+A"),
    "fullscreen": ("Pełny ekran", "Alt+Return", "Alt+Return"),
    "export": ("Eksportuj wideo…", "Ctrl+E", ("Ctrl+E", "Ctrl+Shift+P")),
    "save_frame": ("Zapisz klatkę jako PNG…", "Ctrl+Alt+S", "Ctrl+Alt+S"),
    "frame_to_thumb": ("Wyślij klatkę do miniatury", "Ctrl+Alt+T", "Ctrl+Alt+T"),
    "export_voice": ("Eksportuj głos (WAV / MP3)…", "", ""),
    "add_text": ("Dodaj napis", "Ctrl+T", "Ctrl+T"),
    "vertical": ("Szablon pionowy (Shorts)…", "", ""),
    "sync_audio": ("Synchronizuj po dźwięku", "", ""),
    "freeze": ("Stopklatka", "Alt+F", "Alt+F"),
    "reverse": ("Odwróć klip", "", ""),
    "zoom_region": ("Zoom na fragment", "Alt+Z", "Alt+Z"),
    "add_transition": ("Dodaj domyślne przejście", "Ctrl+Shift+T", "Ctrl+Shift+T"),
    "blur_bg": ("Rozmyte tło pod klipem", "", ""),
    "nudge_left": ("Przesuń klip o klatkę w lewo", "Alt+Left", "Alt+Left"),
    "nudge_right": ("Przesuń klip o klatkę w prawo", "Alt+Right", "Alt+Right"),
    "nudge_left10": ("Przesuń klip o 10 klatek w lewo", "Alt+Shift+Left", "Alt+Shift+Left"),
    "nudge_right10": ("Przesuń klip o 10 klatek w prawo", "Alt+Shift+Right", "Alt+Shift+Right"),
    "chapter": ("Dodaj rozdział", "Ctrl+M", "Ctrl+M"),
    "chapters": ("Rozdziały YouTube…", "", ""),
    "nest": ("Zagnieźdź zaznaczone", "", ""),
    "unnest": ("Rozbij sekwencję zagnieżdżoną", "", ""),
    "open_nested": ("Otwórz sekwencję zagnieżdżoną", "", ""),
    "parent_seq": ("Wróć do sekwencji nadrzędnej", "Ctrl+Backspace", "Ctrl+Backspace"),
    "properties": ("Właściwości klipu", "Alt+P", "Alt+P"),
    "library": ("Pokaż bibliotekę", "", ""),
}


def keys_for(action: str, scheme: str) -> list[str]:
    _label, filmora, camtasia = KEYS[action]
    k = camtasia if scheme == "camtasia" else filmora
    return [x for x in (k if isinstance(k, tuple) else (k,)) if x]
