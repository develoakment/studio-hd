"""Skróty Trybu Wideo: dwa schematy wbudowane (Base 1 – domyślny, Base 2) i schematy własne użytkownika.

Własny schemat to wbudowany + same różnice (``Scheme.keys``), więc akcje dodane w nowszej wersji programu dostają
skróty z bazy. Schemat nigdy nie ma jednego klawisza na dwóch akcjach (Qt nie wykonałby wtedy żadnej): skrót nadany
przez użytkownika wygrywa z domyślnym, a ``assign`` zabiera go poprzedniej akcji.

QSettings: ``video/keymap`` – id bieżącego schematu, ``video/keymaps`` – JSON z listą własnych.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

from PySide6.QtGui import QKeySequence

SCHEMES = {"base1": "Base 1", "base2": "Base 2"}
DEFAULT_SCHEME = "base1"
LEGACY = {"filmora": "base1", "camtasia": "base2"}         # id zapisane przez wersje do 2.3.8
KEY_ACTIVE, KEY_CUSTOM = "video/keymap", "video/keymaps"

# id: (etykieta, Base 1, Base 2)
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
    "batch_export": ("Eksportuj sekwencje…", "", ""),
    "batch_shorts": ("Eksportuj Shortsy…", "", ""),
    "export_all": ("Eksportuj wszystkie sekwencje…", "", ""),           # ▾ przy „Eksportuj wideo”
    "export_pick": ("Eksportuj zaznaczone sekwencje…", "", ""),
    "mark_in": ("Początek zakresu", "I", "I"),
    "mark_out": ("Koniec zakresu", "O", "O"),
    "clear_in": ("Usuń początek zakresu", "Alt+I", "Alt+I"),
    "clear_out": ("Usuń koniec zakresu", "Alt+O", "Alt+O"),
    "clear_range": ("Wyczyść zakres", "Alt+X", "Alt+X"),
    "shuttle_back": ("Odtwarzaj do tyłu", "J", "J"),
    "shuttle_stop": ("Zatrzymaj", "K", "K"),
    "shuttle_fwd": ("Odtwarzaj / przyspiesz", "L", "L"),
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
    "select_right": ("Zaznacz klipy w prawo od głowicy", "Ctrl+Alt+Shift+Right", "Ctrl+Alt+Shift+Right"),
    "select_left": ("Zaznacz klipy w lewo od głowicy", "Ctrl+Alt+Shift+Left", "Ctrl+Alt+Shift+Left"),
    # etap 20: schowek klipów – w obu schematach te same skróty
    "copy": ("Kopiuj", "Ctrl+C", "Ctrl+C"),
    "cut": ("Wytnij", "Ctrl+X", "Ctrl+X"),
    "paste": ("Wklej", "Ctrl+V", "Ctrl+V"),
    "paste_insert": ("Wklej z rozsunięciem", "Ctrl+Shift+V", "Ctrl+Shift+V"),
    "paste_attrs": ("Wklej atrybuty…", "Ctrl+Alt+V", "Ctrl+Alt+V"),
    "duplicate": ("Duplikuj", "Ctrl+D", "Ctrl+D"),
    "fullscreen": ("Pełny ekran", "Alt+Return", "Alt+Return"),
    "export": ("Eksportuj wideo…", "Ctrl+E", ("Ctrl+E", "Ctrl+Shift+P")),
    "save_frame": ("Zapisz klatkę jako PNG…", "Ctrl+Alt+S", "Ctrl+Alt+S"),
    "frame_to_thumb": ("Wyślij klatkę do miniatury", "Ctrl+Alt+T", "Ctrl+Alt+T"),
    "export_voice": ("Eksportuj głos (WAV / MP3)…", "", ""),
    "record_voice": ("Nagraj głos", "Ctrl+Shift+R", "Ctrl+Shift+R"),          # etap 28 (● w pasku transportu)
    "add_text": ("Dodaj napis", "Ctrl+T", "Ctrl+T"),
    "script_line1": ("Napis scenariusza – 1. styl", "T", "T"),
    "script_line2": ("Napis scenariusza – 2. styl", "G", "G"),
    "script": ("Scenariusz…", "Alt+S", "Alt+S"),
    "script_styles": ("Style napisów scenariusza…", "", ""),
    "vertical": ("Szablon pionowy (Shorts)…", "", ""),
    "sync_audio": ("Synchronizuj po dźwięku", "", ""),
    "freeze": ("Stopklatka", "Alt+F", "Alt+F"),
    "reverse": ("Odwróć klip", "", ""),
    "stretch_next": ("Rozciągnij do następnego", "", ""),                    # etap 35
    "zoom_region": ("Zoom na fragment", "Alt+Z", "Alt+Z"),
    "add_transition": ("Dodaj domyślne przejście", "Ctrl+Shift+T", "Ctrl+Shift+T"),
    "blur_bg": ("Rozmyte tło pod klipem", "", ""),
    "nudge_left": ("Przesuń klip o klatkę w lewo", "Alt+Left", "Alt+Left"),
    "nudge_right": ("Przesuń klip o klatkę w prawo", "Alt+Right", "Alt+Right"),
    "nudge_left10": ("Przesuń klip o 10 klatek w lewo", "Alt+Shift+Left", "Alt+Shift+Left"),
    "nudge_right10": ("Przesuń klip o 10 klatek w prawo", "Alt+Shift+Right", "Alt+Shift+Right"),
    "slide_left": ("Dosuń zaznaczenie do klipu po lewej", "Ctrl+Shift+Left", "Ctrl+Shift+Left"),
    "slide_right": ("Dosuń zaznaczenie do klipu po prawej", "Ctrl+Shift+Right", "Ctrl+Shift+Right"),
    "chapter": ("Dodaj rozdział", "Ctrl+M", "Ctrl+M"),
    "chapters": ("Rozdziały YouTube…", "", ""),
    "nest": ("Zagnieźdź zaznaczone", "", ""),
    "unnest": ("Rozbij sekwencję zagnieżdżoną", "", ""),
    "open_nested": ("Otwórz sekwencję zagnieżdżoną", "", ""),
    "parent_seq": ("Wróć do sekwencji nadrzędnej", "Ctrl+Backspace", "Ctrl+Backspace"),
    "next_seq": ("Następna zakładka sekwencji", "Ctrl+Tab", "Ctrl+Tab"),
    "prev_seq": ("Poprzednia zakładka sekwencji", "Ctrl+Shift+Tab", "Ctrl+Shift+Tab"),
    "close_seq": ("Zamknij zakładkę sekwencji", "Ctrl+W", "Ctrl+W"),
    "rename_seq": ("Zmień nazwę sekwencji…", "", ""),
    "duplicate_seq": ("Duplikuj sekwencję", "", ""),
    "seq_from_sel": ("Nowa sekwencja z zaznaczenia", "", ""),
    "seq_from_io": ("Nowa sekwencja z zakresu I/O", "", ""),
    "properties": ("Właściwości klipu", "Alt+P", "Alt+P"),
    "library": ("Pokaż bibliotekę", "", ""),
}


# ---------------------------------------------------------------- porównywanie klawiszy
# znak z Shiftem → klawisz (układ US / polski programisty): „Ctrl++” i „Ctrl+Shift+=” to te same klawisze
SHIFTED = dict(zip('~!@#$%^&*()_+{}|:"<>?', "`1234567890-=[]\\;',./"))


def canon(key: str) -> str:
    """Postać do porównań: ta sama dla różnych zapisów tych samych klawiszy („Delete” / „Del”, „Ctrl++” / „Ctrl+Shift+=”)."""
    s = QKeySequence(key).toString(QKeySequence.SequenceFormat.PortableText)
    if not s:
        return ""
    if s.endswith("+"):
        mods, base = s[:-1], "+"
    else:
        mods, _sep, base = s.rpartition("+")
    ms = {m for m in mods.split("+") if m}
    if base in SHIFTED:
        base = SHIFTED[base]
        ms.add("Shift")
    return "+".join([*sorted(ms), base])


def display(keys: list[str]) -> str:
    return " / ".join(QKeySequence(k).toString(QKeySequence.SequenceFormat.NativeText) for k in keys)


# ---------------------------------------------------------------- schemat
def _base_keys(action: str, base: str) -> list[str]:
    k = KEYS[action][2 if base == "base2" else 1]
    return [x for x in (k if isinstance(k, tuple) else (k,)) if x]


@dataclass
class Scheme:
    sid: str
    name: str
    base: str = DEFAULT_SCHEME
    keys: dict[str, list[str]] = field(default_factory=dict)      # tylko akcje zmienione względem bazy

    @property
    def builtin(self) -> bool:
        return self.sid in SCHEMES

    def resolved(self) -> dict[str, list[str]]:
        """Skróty wszystkich akcji, bez powtórzeń: najpierw zmienione przez użytkownika, potem reszta z bazy."""
        out: dict[str, list[str]] = {}
        used: set[str] = set()
        for aid in KEYS:
            if aid in self.keys:
                out[aid] = []
                for k in self.keys[aid]:
                    if canon(k) and canon(k) not in used:
                        used.add(canon(k))
                        out[aid].append(k)
        return {aid: out[aid] if aid in out else [k for k in _base_keys(aid, self.base) if canon(k) not in used]
                for aid in KEYS}

    def owners(self, key: str) -> list[str]:
        """Akcje, które używają tego skrótu."""
        c = canon(key)
        return [aid for aid, keys in self.resolved().items() if c and c in map(canon, keys)]

    def assign(self, action: str, key: str, add: bool = False) -> list[str]:
        """Nadaje skrót (``add`` – obok obecnych) i zabiera go innym akcjom; zwraca te akcje."""
        now = self.resolved()
        c = canon(key)
        taken = [aid for aid in self.owners(key) if aid != action]
        for aid in taken:
            self.keys[aid] = [k for k in now[aid] if canon(k) != c]
        self.keys[action] = [*(k for k in now[action] if add and canon(k) != c), key]
        return taken

    def clear(self, action: str) -> None:
        self.keys[action] = []

    def reset(self, action: str) -> list[str]:
        """Skrót akcji z bazy. Zwraca skróty, które się nie wróciły, bo ma je teraz inna akcja."""
        self.keys.pop(action, None)
        got = self.resolved()[action]
        return [k for k in _base_keys(action, self.base) if k not in got]

    def changed(self, action: str) -> bool:
        return self.resolved()[action] != _base_keys(action, self.base)

    def copy(self, name: str) -> "Scheme":
        return Scheme("own-" + uuid.uuid4().hex[:8], name, self.base, {a: list(k) for a, k in self.keys.items()})


def builtin_schemes() -> list[Scheme]:
    return [Scheme(sid, name, sid) for sid, name in SCHEMES.items()]


def custom_schemes(settings) -> list[Scheme]:
    """Własne schematy z ustawień; uszkodzone wpisy i nieznane akcje są pomijane."""
    try:
        data = json.loads(str(settings.value(KEY_CUSTOM, "[]") or "[]"))
    except ValueError:
        return []
    out: list[Scheme] = []
    for d in data if isinstance(data, list) else []:
        if not isinstance(d, dict) or not d.get("id") or d["id"] in SCHEMES or any(s.sid == d["id"] for s in out):
            continue
        keys = d.get("keys") if isinstance(d.get("keys"), dict) else {}
        out.append(Scheme(str(d["id"]), str(d.get("name") or d["id"]),
                          d["base"] if d.get("base") in SCHEMES else DEFAULT_SCHEME,
                          {a: [str(k) for k in v] for a, v in keys.items() if a in KEYS and isinstance(v, list)}))
    return out


def save_custom(settings, schemes: list[Scheme]) -> None:
    settings.setValue(KEY_CUSTOM, json.dumps(
        [{"id": s.sid, "name": s.name, "base": s.base, "keys": s.keys} for s in schemes if not s.builtin],
        ensure_ascii=False))


def all_schemes(settings) -> list[Scheme]:
    return builtin_schemes() + custom_schemes(settings)


def find(settings, sid: str | None = None) -> Scheme:
    """Schemat o danym id (bez id – bieżący z ustawień); nieznany albo usunięty = domyślny."""
    sid = str(sid or settings.value(KEY_ACTIVE, DEFAULT_SCHEME) or DEFAULT_SCHEME)
    sid = LEGACY.get(sid, sid)
    schemes = all_schemes(settings)
    return next((s for s in schemes if s.sid == sid), schemes[0])
