"""Czas klipu: prędkość (slow motion / przyspieszenie), stopklatka i odwrócenie.

To **jedyne** miejsce przeliczania czasu osi na czas w pliku źródłowym. Klucze w ``clip.props``:

- ``speed``   – mnożnik prędkości 0,25–4 (brak = 1); 0 = stopklatka,
- ``len``     – długość klipu na osi (ticki) przy prędkości ≠ 1 – zapisana jawnie, żeby cięcia zostały
  wyrównane do klatek (``(src_out - src_in) / speed`` rzadko jest liczbą całkowitą),
- ``hold``    – długość stopklatki na osi (ticki); źródło to jedna klatka ``[src_in, src_out)``,
- ``reverse`` – odtwarzanie od końca.

Klip z prędkością 1 bez odwrócenia nie ma żadnego z tych kluczy (stare projekty działają bez zmian).
Moduł nie importuje ``timeline`` (``Clip.duration`` korzysta z niego bez pętli importów).
"""
from __future__ import annotations

MIN_SPEED = 0.1                  # etap 16: zakres suwaka „Stała prędkość” jak w Filmorze (0,1×–10×)
MAX_SPEED = 10.0
SPEED_PRESETS = (0.25, 0.5, 1.0, 1.5, 2.0, 4.0)
FREEZE_S = 2.0              # domyślna długość stopklatki
REVERSE_WARN_S = 60.0       # odwrócenie dłuższych klipów – ostrzeżenie (dekodowanie wstecz jest wolne)
TIME_KEYS = ("speed", "len", "hold", "reverse")


def speed(c) -> float:
    if c.stream == "element":
        return 1.0
    v = c.props.get("speed")
    return 1.0 if v is None else float(v)


def is_freeze(c) -> bool:
    return c.stream != "element" and c.props.get("speed") is not None and float(c.props["speed"]) == 0.0


def is_reversed(c) -> bool:
    return c.stream != "element" and bool(c.props.get("reverse"))


def is_retimed(c) -> bool:
    """Czas klipu różni się od czasu pliku (prędkość, stopklatka albo odwrócenie)."""
    return speed(c) != 1.0 or is_reversed(c)


def src_span(c) -> int:
    return c.src_out - c.src_in


def clip_duration(c) -> int:
    """Długość klipu na osi (ticki)."""
    if c.stream == "element":
        return c.src_out - c.src_in
    sp = speed(c)
    if sp == 0.0:
        return int(c.props.get("hold") or src_span(c))
    if sp != 1.0:
        n = c.props.get("len")
        return int(n) if n else int(round(src_span(c) / sp))
    return src_span(c)


def src_offset(c, rel: int) -> int:
    """Ile ticków źródła odpowiada ``rel`` tickom osi (bez kierunku)."""
    sp = speed(c)
    return int(round(rel * sp)) if sp != 1.0 else int(rel)


def src_time(c, t: int, extend: bool = False) -> int:
    """Czas w pliku źródłowym (ticki) dla czasu osi ``t``; poza klipem – wartość na brzegu.

    ``extend`` (okno przejścia, etap 7): poza klipem czas biegnie dalej – za ``src_out`` albo przed ``src_in``;
    najwyżej do początku pliku (koniec pliku obcina dekoder – zostaje ostatnia klatka)."""
    if is_freeze(c):
        return c.src_in
    if extend:
        off = src_offset(c, t - c.start)
        if is_reversed(c):
            return max(0, c.src_out - 1 - off)
        return max(0, c.src_in + off)
    rel = min(max(0, t - c.start), max(0, clip_duration(c) - 1))
    off = src_offset(c, rel)
    if is_reversed(c):
        # od końca: pierwsza chwila klipu pokazuje ostatnią klatkę źródła (src_out jest wyłączny)
        return max(c.src_in, c.src_out - 1 - off)
    return min(c.src_in + off, max(c.src_in, c.src_out - 1))


def timeline_time(c, src: int) -> int:
    """Odwrotność ``src_time``: czas osi, w którym klip pokazuje moment ``src`` pliku."""
    if is_freeze(c):
        return c.start
    sp = speed(c) or 1.0
    off = (c.src_out - 1 - src) if is_reversed(c) else (src - c.src_in)
    return c.start + int(round(off / sp))


# ---------------------------------------------------------------- zmiany długości (przycinanie, podział)

def set_timeline_len(c, n: int) -> None:
    """Zapisuje długość na osi dla klipu z prędkością ≠ 1 / stopklatki (źródło ustawia wywołujący)."""
    if is_freeze(c):
        c.props["hold"] = int(n)
    elif speed(c) != 1.0:
        c.props["len"] = int(n)


def grow_start(c, delta: int) -> None:
    """Przycięcie początku o ``delta`` ticków osi (>0 skraca, <0 wydłuża) – czas źródła zgodny z prędkością."""
    n = clip_duration(c) - delta
    if is_freeze(c):
        c.props["hold"] = int(n)
        return
    d_src = src_offset(c, delta)
    if is_reversed(c):
        c.src_out -= d_src                     # początek klipu = koniec źródła
    else:
        c.src_in += d_src
    set_timeline_len(c, n)


def grow_end(c, delta: int) -> None:
    """Przycięcie końca o ``delta`` ticków osi (>0 wydłuża)."""
    n = clip_duration(c) + delta
    if is_freeze(c):
        c.props["hold"] = int(n)
        return
    d_src = src_offset(c, delta)
    if is_reversed(c):
        c.src_in -= d_src
    else:
        c.src_out += d_src
    set_timeline_len(c, n)


def media_room(c, full: int | None, edge: str) -> int | None:
    """Ile ticków osi można dodać na brzegu ``edge`` („start”/„end”), zanim skończy się materiał."""
    if c.stream == "element" or is_freeze(c):
        return None
    sp = speed(c)
    at_file_start = (edge == "start") != is_reversed(c)       # brzeg, który zjada początek pliku
    if at_file_start:
        return int(c.src_in / sp)
    if full is None:
        return None
    return int(max(0, full - c.src_out) / sp)


def split_at(c, right, off: int) -> None:
    """Dzieli klip w ``off`` tickach osi od początku: ``c`` zostaje lewą częścią, ``right`` (kopia) prawą."""
    total = clip_duration(c)
    if is_freeze(c):
        c.props["hold"] = int(off)
        right.props["hold"] = int(total - off)
        right.src_in, right.src_out = c.src_in, c.src_out
        return
    d_src = src_offset(c, off)
    if is_reversed(c):
        cut = c.src_out - d_src               # lewa część pokazuje koniec źródła
        right.src_in, right.src_out = c.src_in, cut
        c.src_in = cut
    else:
        cut = c.src_in + d_src
        right.src_in, right.src_out = cut, c.src_out
        c.src_out = cut
    set_timeline_len(c, off)
    set_timeline_len(right, total - off)


def apply_speed(c, sp: float, new_len: int) -> None:
    """Nowa prędkość klipu; ``new_len`` – długość na osi (wyrównana do klatek przez wywołującego).

    Zachowuje początek źródła (koniec przy odwróceniu); długość źródła = ``new_len * sp``.
    """
    sp = max(MIN_SPEED, min(MAX_SPEED, float(sp)))
    unit = abs(sp - 1.0) < 1e-9
    span = int(new_len) if unit else int(round(new_len * sp))
    if is_reversed(c):
        c.src_in = c.src_out - span
    else:
        c.src_out = c.src_in + span
    c.props.pop("hold", None)
    if unit:
        c.props.pop("speed", None)
        c.props.pop("len", None)
    else:
        c.props["speed"] = round(sp, 4)
        c.props["len"] = int(new_len)


def speed_label(sp: float) -> str:
    """„0,5×”, „2×”, „1,25×”."""
    s = f"{sp:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return s + "×"
