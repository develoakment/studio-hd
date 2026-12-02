"""Scenariusz (etap 24): napisy scenariusza i jeden tekst ze wszystkimi napisami sekwencji.

Napis scenariusza to zwykły klip elementu tekstowego z ``props["script"] = {"style": "<id>"}`` – zapis, cofanie,
kopiowanie i eksport działają jak dla każdego napisu. Style żyją w sekwencji (``Sequence.script_styles``; ``None``
= domyślne „Narracja” i „Gra”). Styl::

    {"id", "name", "text": {klucze stylu napisu z Grafiki}, "size": % krótszego boku kadru,
     "pos": "bottom"|"center"|"top", "margin": % wysokości od krawędzi, "width": % szerokości (zawijanie)}

Tekst Scenariusza (Markdown)::

    # Scenariusz – Odcinek 12

    ## 1 · 0:00:04.20 · Narracja
    Treść napisu
    z enterami

Blok zaczyna linia ``## <numer>``; po ``·`` – czas (tylko informacyjnie) i nazwa stylu. Numery idą po kolejności na
osi (początek, potem ścieżka od góry), więc wstawienie napisu między 1 a 2 przenumerowuje resztę. Przy zapisie
bloki wiąże **mapa numer → uid z chwili wczytania tekstu** (``entries`` → ``mapping``), nie bieżąca numeracja.
Linia treści zaczynająca się od ``#`` dostaje ``\\`` na początku (``_escape`` / ``_unescape``).
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

from studio_hd.video import edit
from studio_hd.video import elements as E
from studio_hd.video.timeline import Clip, MediaPool, Sequence, Track, frame_ticks, new_uid, s_to_ticks, \
    snap_to_frame, ticks_to_s

SCRIPT_DURATION_S = 3.0           # długość nowego napisu scenariusza
PLACEHOLDER = "…"                 # tekst nowego napisu (do uzupełnienia w oknie Scenariusza)
TRACK_NAME = "Napisy"
POSITIONS = {"bottom": "Na dole", "center": "Na środku", "top": "Na górze"}
PLAIN = "Napis"                   # nazwa „stylu” zwykłego napisu w nagłówku bloku

_BASE = dict(font_family="Segoe UI", weight=700, italic=False, underline=False, uppercase=False, letter_spacing=0.0,
             line_height=1.1, fill_type="solid", color_grad=None, outline1_width=5.0, outline1_color="#000000",
             outline1_color_grad=None, outline2_width=0.0, outline3_width=0.0, bg=False, shadow=True,
             shadow_color="#000000", shadow_opacity=60, shadow_dx=0, shadow_dy=4, shadow_blur=10, glow=False)

DEFAULT_STYLES = [
    {"id": "story", "name": "Narracja", "text": dict(_BASE, color="#ffffff", highlight_color="#ffd400"),
     "size": 5.5, "pos": "bottom", "margin": 8.0, "width": 80.0},
    {"id": "game", "name": "Gra", "text": dict(_BASE, color="#ffe600", highlight_color="#ffffff"),
     "size": 5.5, "pos": "bottom", "margin": 8.0, "width": 80.0},
]


# ================================================================ style

def default_styles() -> list[dict]:
    return copy.deepcopy(DEFAULT_STYLES)


def styles_of(seq: Sequence) -> list[dict]:
    """Style sekwencji (kopia nie jest robiona – nie zmieniaj w miejscu poza ``doc.edit``)."""
    return seq.script_styles if seq.script_styles else DEFAULT_STYLES


def style(seq: Sequence, sid: str | None) -> dict:
    """Styl o danym id; brak – pierwszy styl sekwencji."""
    ss = styles_of(seq)
    return next((s for s in ss if s.get("id") == sid), ss[0])


def find_style(seq: Sequence, sid: str | None) -> dict | None:
    return next((s for s in styles_of(seq) if s.get("id") == sid), None)


def style_by_name(seq: Sequence, name: str) -> dict | None:
    key = name.strip().casefold()
    return next((s for s in styles_of(seq) if str(s.get("name", "")).strip().casefold() == key), None)


def new_style_id(seq: Sequence) -> str:
    used = {s.get("id") for s in styles_of(seq)}
    n = 1
    while f"s{n}" in used:
        n += 1
    return f"s{n}"


def merge_styles(seq: Sequence, styles) -> int:
    """Dopisuje do sekwencji style o id, których jeszcze nie ma (wklejka, rozbicie zagnieżdżenia). Zwraca liczbę."""
    have = {s.get("id") for s in styles_of(seq)}
    add = [copy.deepcopy(s) for s in styles or [] if isinstance(s, dict) and s.get("id") and s["id"] not in have]
    if add:
        seq.script_styles = copy.deepcopy(styles_of(seq)) + add
    return len(add)


def used_styles(seq: Sequence, clips) -> list[dict]:
    """Style użyte przez podane klipy (kopie – do schowka)."""
    ids = {c.props["script"].get("style") for c in clips if is_script(c)}
    return [copy.deepcopy(s) for s in styles_of(seq) if s.get("id") in ids]


# ================================================================ klipy

def is_script(c: Clip) -> bool:
    return isinstance(c.props.get("script"), dict)


def is_text(c: Clip) -> bool:
    return c.stream == "element" and E.single_text(c.props.get("element") or {}) is not None


def text_of(c: Clip) -> str:
    return text_of_data(c.props.get("element") or {})


def text_of_data(data: dict) -> str:
    d = E.single_text(data or {})
    return str(d["props"].get("text", "")) if d else ""


def style_id(c: Clip) -> str | None:
    return c.props["script"].get("style") if is_script(c) else None


def _font_size(seq: Sequence, st: dict) -> float:
    return max(8.0, round(min(seq.width, seq.height) * float(st.get("size", 5.5)) / 100.0))


def make_element(seq: Sequence, st: dict, text: str) -> dict:
    """Element napisu w stylu ``st`` w skali 1:1 (piksele sekwencji); za szeroki tekst się zawija."""
    data = E.text_element(text, st.get("text") or {}, _font_size(seq, st))
    limit = seq.width * float(st.get("width", 80.0)) / 100.0
    if data["w"] > limit > 0:
        pad = data["w"] - _inner_width(data)
        data = E.with_text(data, props={"box_width": max(40.0, limit - pad)})
    return data


def _inner_width(data: dict) -> float:
    from studio_hd.canvas.items.text import layout_text, TEXT_DEFAULTS
    d = E.single_text(data)
    p = dict(TEXT_DEFAULTS, **(d["props"] if d else {}))
    lay = layout_text(p)
    return lay.w - 2 * lay.pad_x


def place(seq: Sequence, st: dict, w: float, h: float) -> list[float]:
    """Prostokąt napisu w kadrze według ``pos`` / ``margin`` stylu (dół – rośnie w górę)."""
    s = min(1.0, seq.width * 0.96 / max(1.0, w), seq.height * 0.9 / max(1.0, h))
    w, h = w * s, h * s
    m = seq.height * float(st.get("margin", 8.0)) / 100.0
    pos = st.get("pos", "bottom")
    if pos == "top":
        y = m
    elif pos == "center":
        y = (seq.height - h) / 2
    else:
        y = seq.height - m - h
    return [(seq.width - w) / 2, y, w, h]


def _name(text: str) -> str:
    return text.replace("\n", " ")[:40]


def restyle(seq: Sequence, c: Clip, st: dict, text: str | None = None) -> None:
    """Napis ``c`` w stylu ``st`` (od nowa: wygląd i położenie ze stylu)."""
    old_data = c.props.get("element") or {}
    text = text_of(c) if text is None else text
    data = make_element(seq, st, text)
    c.props["element"] = data
    old = c.props.get("script") if isinstance(c.props.get("script"), dict) else {}
    c.props["script"] = {**old, "style": st["id"]}           # etap 28: „from” / „edited” zostają
    if text != text_of_data(old_data):
        mark_edited(c)
    c.props["rect"] = place(seq, st, data["w"], data["h"])
    c.name = _name(text)


def replace_element(seq: Sequence, pool: MediaPool | None, c: Clip, new: dict) -> None:
    """Nowe dane elementu z zachowaniem skali i położenia: napis scenariusza trzyma krawędź ze stylu (dół / górę –
    dłuższy tekst rośnie od niej), inne elementy – środek (Właściwości → Tekst, Scenariusz)."""
    from studio_hd.video.transform import clip_rect
    data = c.props.get("element") or {}
    r = clip_rect(seq, c, pool)
    s = r[2] / float(data.get("w") or 1)
    w, h = new["w"] * s, new["h"] * s
    cx, cy = r[0] + r[2] / 2, r[1] + r[3] / 2
    pos = style(seq, style_id(c)).get("pos") if is_script(c) else "center"
    if pos == "bottom":
        y = r[1] + r[3] - h
    elif pos == "top":
        y = r[1]
    else:
        y = cy - h / 2
    c.props["element"] = new
    c.props["rect"] = [cx - w / 2, y, w, h]


def set_text(seq: Sequence, pool: MediaPool | None, c: Clip, text: str) -> None:
    if text != text_of(c):
        mark_edited(c)
    replace_element(seq, pool, c, E.with_text(c.props.get("element") or {}, text=text))
    c.name = _name(text)


def mark_edited(c: Clip) -> None:
    """Etap 28: napis z rozpoznanej mowy (``props["script"]["from"]``) poprawiony ręcznie – ponowne „Voice to text”
    go nie nadpisze. Etap 30: tak samo tłumaczenie (``"tr"`` – uid napisu źródłowego) – ponowne wklejenie
    odpowiedzi z czatu zostawia poprawione."""
    sc = c.props.get("script")
    if isinstance(sc, dict) and (sc.get("from") or sc.get("tr")):
        sc["edited"] = True


def script_tracks(seq: Sequence) -> list[Track]:
    """Ścieżki obrazu z napisami scenariusza, od góry."""
    return [t for t in reversed(seq.visual_stack()) if any(is_script(c) for c in t.clips)]


def _track_name(seq: Sequence) -> str:
    used = {t.name for t in seq.tracks}
    name, n = TRACK_NAME, 2
    while name in used:
        name, n = f"{TRACK_NAME} {n}", n + 1
    return name


def _room(track: Track, t: int, dur: int, fr: int, trim: bool) -> int | None:
    """Koniec nowego napisu na ``track`` od ``t`` (None – brak miejsca). ``trim`` – napis scenariusza trwający
    w ``t`` zostaje skrócony do ``t`` (stukanie w rytm mowy kończy poprzedni)."""
    for c in track.clips:
        if c.start < t < c.end:
            if not (trim and is_script(c) and t - c.start >= fr):
                return None
        elif c.start == t:
            return None
    nxt = min((c.start for c in track.clips if c.start > t), default=None)
    end = t + dur if nxt is None else min(t + dur, nxt)
    return end if end - t >= fr else None


def insert_line(seq: Sequence, t: int, sid: str | None = None, duration: int | None = None,
                text: str = PLACEHOLDER, anims: dict | None = None) -> Clip:
    """Nowy napis scenariusza w chwili ``t`` na ścieżce napisów (najwyższa z napisami scenariusza; brak miejsca /
    brak ścieżki – nowa „Napisy” na wierzchu). Napis scenariusza trwający w ``t`` jest skracany do ``t``."""
    st = style(seq, sid)
    fr = int(round(frame_ticks(seq.fps)))
    t = snap_to_frame(max(0, int(t)), seq.fps)
    dur = max(fr, snap_to_frame(s_to_ticks(SCRIPT_DURATION_S) if duration is None else duration, seq.fps))
    track, end = None, None
    for tr_ in script_tracks(seq):
        if tr_.locked:
            continue
        end = _room(tr_, t, dur, fr, trim=True)
        if end is not None:
            track = tr_
            break
    if track is None:
        track = seq.add_track("overlay", _track_name(seq))
        end = t + dur
    for c in track.clips:                      # skrócenie napisu, który trwa w chwili t
        if c.start < t < c.end and is_script(c):
            c.src_out = c.src_in + (t - c.start)
    data = make_element(seq, st, text)
    c = Clip(new_uid(), "", t, 0, end - t, "element", "", _name(text),
             props={"element": data, "script": {"style": st["id"]}, "rect": place(seq, st, data["w"], data["h"])})
    if anims:                                  # domyślne animacje nowych napisów (Ustawienia → Tryb Wideo)
        from studio_hd.video.presets import apply_anims
        apply_anims(c, anims)
    track.clips.append(c)
    return c


# ================================================================ lista napisów

@dataclass
class Entry:
    n: int
    uid: str
    start: int
    end: int
    style: str | None          # id stylu scenariusza; None – zwykły napis
    text: str


def entries(seq: Sequence, plain: bool = False, tracks=None) -> list[Entry]:
    """Napisy scenariusza (z ``plain`` – też zwykłe napisy) po kolejności na osi: początek, potem ścieżka od góry.
    ``tracks`` – uid-y ścieżek (etap 30: filtr okna Scenariusz, np. jeden język); None – wszystkie."""
    stack = seq.visual_stack()
    found = []
    for t in stack:
        if tracks is not None and t.uid not in tracks:
            continue
        for c in t.clips:
            if is_text(c) and (plain or is_script(c)):
                found.append((c.start, -stack.index(t), c))
    found.sort(key=lambda x: (x[0], x[1]))
    return [Entry(i + 1, c.uid, c.start, c.end, style_id(c), text_of(c)) for i, (_s, _k, c) in enumerate(found)]


def fmt_time(ticks: int) -> str:
    """„0:00:04.20” (godziny, minuty, sekundy, setne)."""
    cs = int(round(ticks_to_s(max(0, ticks)) * 100))
    s, cs = divmod(cs, 100)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape(line: str) -> str:
    return "\\" + line if re.match(r"^\\*#", line) else line


def _unescape(line: str) -> str:
    return line[1:] if re.match(r"^\\+#", line) else line


def style_label(seq: Sequence, e: Entry, plain_label: str = PLAIN) -> str:
    if e.style is None:
        return plain_label
    return str(style(seq, e.style).get("name", ""))


def to_markdown(seq: Sequence, items: list[Entry], title: str = "Scenariusz", plain_label: str = PLAIN) -> str:
    out = [f"# {title} – {seq.name}", ""]
    for e in items:
        out.append(f"## {e.n} · {fmt_time(e.start)} · {style_label(seq, e, plain_label)}")
        out += [_escape(x) for x in e.text.split("\n")]
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


_HEAD = re.compile(r"^##(?!#)\s*(.*)$")
_NUM = re.compile(r"^(\d+)\b\s*(.*)$")
_TIME = re.compile(r"^\d+:\d{1,2}(:\d{1,2})?([.,]\d+)?$")


@dataclass
class Block:
    n: int
    style: str | None          # nazwa stylu z nagłówka (None – brak)
    text: str
    line: int                  # numer linii nagłówka (od 1)


@dataclass
class ParseError:
    line: int
    kind: str                  # "nonum" – nagłówek bez numeru, "dup" – powtórzony numer
    n: int | None = None


def parse(text: str) -> tuple[list[Block], list[ParseError]]:
    """Bloki tekstu Scenariusza. Tekst przed pierwszym nagłówkiem (tytuł) jest pomijany."""
    blocks: list[Block] = []
    errors: list[ParseError] = []
    cur: Block | None = None
    body: list[str] = []
    seen: set[int] = set()

    def close():
        if cur is not None:
            while body and not body[-1].strip():
                body.pop()
            while body and not body[0].strip():
                body.pop(0)
            cur.text = "\n".join(_unescape(x) for x in body)
            blocks.append(cur)

    for i, raw in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        m = _HEAD.match(raw)
        if m is None:
            if cur is not None:
                body.append(raw.rstrip())
            continue
        num = _NUM.match(m.group(1).strip())
        if num is None:
            errors.append(ParseError(i, "nonum"))
            continue
        close()
        n = int(num.group(1))
        if n in seen:
            errors.append(ParseError(i, "dup", n))
        seen.add(n)
        parts = [p.strip() for p in re.split(r"[·|]", num.group(2)) if p.strip()]
        names = [p for p in parts if not _TIME.match(p)]
        cur, body = Block(n, names[-1] if names else None, "", i), []
    close()
    return blocks, errors


@dataclass
class Plan:
    texts: list[int] = field(default_factory=list)      # numery ze zmienioną treścią
    styles: list[int] = field(default_factory=list)     # numery ze zmienionym stylem
    new: list[Block] = field(default_factory=list)      # numery spoza mapy – nowe napisy
    missing: list[int] = field(default_factory=list)    # numery z mapy, których nie ma w tekście
    gone: list[int] = field(default_factory=list)       # napisy usunięte z osi od wczytania
    unknown: list[int] = field(default_factory=list)    # nieznana nazwa stylu (zostaje bez zmian)

    @property
    def changes(self) -> int:
        return len(set(self.texts) | set(self.styles)) + len(self.new)


def _target_style(seq: Sequence, c: Clip, b: Block, plain_label: str) -> tuple[str | None, bool]:
    """(id stylu po zmianie albo None = zwykły napis, czy nazwa była znana)."""
    if b.style is None:
        return style_id(c), True
    if b.style.strip().casefold() in (plain_label.casefold(), PLAIN.casefold()):
        return None, True
    st = style_by_name(seq, b.style)
    if st is None:
        return style_id(c), False
    return st["id"], True


def plan(seq: Sequence, mapping: list[str], blocks: list[Block], plain_label: str = PLAIN) -> Plan:
    """Co zmieni ``apply`` (do podglądu w oknie)."""
    p = Plan()
    by_n = {b.n: b for b in blocks}
    for n, uid in enumerate(mapping, 1):
        b = by_n.get(n)
        if b is None:
            p.missing.append(n)
            continue
        _t, c = edit.find_clip(seq, uid)
        if c is None or not is_text(c):
            p.gone.append(n)
            continue
        if b.text != text_of(c):
            p.texts.append(n)
        sid, known = _target_style(seq, c, b, plain_label)
        if not known:
            p.unknown.append(n)
        elif sid != style_id(c):
            p.styles.append(n)
    p.new = sorted((b for b in blocks if b.n > len(mapping) or b.n < 1), key=lambda b: b.n)
    return p


def apply(seq: Sequence, pool: MediaPool | None, mapping: list[str], blocks: list[Block], add_new: bool = True,
          plain_label: str = PLAIN, anims: dict | None = None, duration: int | None = None) -> Plan:
    """Zapisuje tekst Scenariusza w sekwencji (wywołujący – w jednym ``doc.edit``). Zwraca ``plan`` wykonanych zmian.

    Nowe bloki (numery spoza mapy) – z ``add_new`` jako napisy scenariusza jeden za drugim po ostatnim napisie,
    każdy na ``duration`` ticków (None – ``SCRIPT_DURATION_S``)."""
    p = plan(seq, mapping, blocks, plain_label)
    by_n = {b.n: b for b in blocks}
    for n in sorted(set(p.texts) | set(p.styles)):
        b = by_n[n]
        _t, c = edit.find_clip(seq, mapping[n - 1])
        sid, _known = _target_style(seq, c, b, plain_label)
        if sid != style_id(c):
            if sid is None:                     # napis scenariusza → zwykły napis (wygląd zostaje)
                c.props.pop("script", None)
                set_text(seq, pool, c, b.text)
            else:
                restyle(seq, c, style(seq, sid), b.text)
        else:
            set_text(seq, pool, c, b.text)
    if add_new and p.new:
        t = max((c.end for _t, c in edit.all_clips(seq) if is_script(c)), default=None)
        if t is None:
            t = max((e.end for e in entries(seq, plain=True)), default=0)
        dur = s_to_ticks(SCRIPT_DURATION_S) if duration is None else duration
        for b in p.new:
            st = style_by_name(seq, b.style) if b.style else None
            c = insert_line(seq, t, st["id"] if st else None, dur, b.text, anims)
            t = c.end
    else:
        p.new = []
    return p


# ================================================================ SRT

def _srt_time(ticks: int) -> str:
    ms = int(round(ticks_to_s(max(0, ticks)) * 1000))
    s, ms = divmod(ms, 1000)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(items: list[Entry]) -> str:
    """Napisy w formacie SubRip (numeracja od 1 po kolejności na osi; znaczniki wyróżnienia [ ] usunięte)."""
    out = []
    for i, e in enumerate(items, 1):
        text = e.text.replace("[", "").replace("]", "").strip() or " "
        out += [str(i), f"{_srt_time(e.start)} --> {_srt_time(e.end)}", text, ""]
    return "\n".join(out)


# ================================================================ języki ścieżek i import SRT (etap 30)

def lang_of(c: Clip) -> str:
    """Kod języka napisu (``props["script"]["lang"]``; "" – nieznany / oryginał bez oznaczenia)."""
    sc = c.props.get("script")
    return str(sc.get("lang") or "") if isinstance(sc, dict) else ""


def track_lang(track: Track) -> str:
    """Język ścieżki napisów – najczęstszy ``lang`` jej napisów scenariusza ("" – brak)."""
    counts: dict[str, int] = {}
    for c in track.clips:
        k = lang_of(c) if is_script(c) else ""
        if k:
            counts[k] = counts.get(k, 0) + 1
    return max(counts, key=lambda k: (counts[k], k)) if counts else ""


def lang_tag(code: str) -> str:
    """„en” → „EN” (nazwa ścieżki „Napisy – Głos (EN)”)."""
    return str(code or "").strip().upper()


def lang_files(seq: Sequence, default: str = "pl") -> list[tuple[str, Track]]:
    """Ścieżki napisów scenariusza → kody języków do „Zapisz wszystkie języki” (``<nazwa>.<kod>.srt``). Ścieżka bez
    oznaczenia języka dostaje ``default``; powtórzony kod – ``kod-2``, ``kod-3``…"""
    out: list[tuple[str, Track]] = []
    used: dict[str, int] = {}
    for t in script_tracks(seq):
        code = (track_lang(t) or default or "und").lower()
        used[code] = used.get(code, 0) + 1
        out.append((code if used[code] == 1 else f"{code}-{used[code]}", t))
    return out


def track_entries(seq: Sequence, track: Track) -> list[Entry]:
    return entries(seq, tracks={track.uid})


_SRT_TIME = re.compile(r"(\d+):(\d{1,2}):(\d{1,2})(?:[,.](\d{1,3}))?")
_SRT_ARROW = re.compile(r"^\s*(\S+)\s*-->\s*(\S+)")
_TAG = re.compile(r"</?\s*(?:i|b|u|s|font)(?:\s[^>]*)?>|\{\\[^}]*\}", re.IGNORECASE)


def _srt_s(v: str) -> float | None:
    m = _SRT_TIME.fullmatch(v.strip())
    if m is None:
        return None
    ms = (m.group(4) or "0").ljust(3, "0")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(ms) / 1000.0


def decode_srt(data: bytes) -> str:
    """UTF-8 (z BOM albo bez), UTF-16 z BOM, inaczej cp1250 (polskie pliki z Windows)."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1250", errors="replace")


def parse_srt(text: str) -> list[tuple[float, float, str]]:
    """Napisy SubRip → ``[(start_s, end_s, tekst)]`` po kolejności czasu. Numeracja dowolna (albo brak), tagi
    ``<i>`` / ``<b>`` / ``<font>`` i ``{\\an8}`` usunięte, ``,`` i ``.`` w czasie; blok zaczyna linia z ``-->``
    (numer przed nią jest pomijany)."""
    if text.startswith("﻿"):
        text = text[1:]
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[tuple[float, float, str]] = []
    cur: tuple[float, float] | None = None
    body: list[str] = []

    def close():
        if cur is None:
            return
        while body and not body[-1].strip():
            body.pop()
        if body and re.fullmatch(r"\s*\d+\s*", body[-1]):      # numer następnego bloku
            body.pop()
        txt = "\n".join(x for x in (_TAG.sub("", y).strip() for y in body) if x).strip()
        if txt and cur[1] > cur[0]:
            out.append((cur[0], cur[1], txt))

    for raw in lines:
        m = _SRT_ARROW.match(raw)
        a = _srt_s(m.group(1)) if m else None
        b = _srt_s(m.group(2)) if m else None
        if m and a is not None and b is not None:
            close()
            cur, body = (a, b), []
            continue
        if cur is not None:
            body.append(raw.rstrip())
    close()
    out.sort(key=lambda x: (x[0], x[1]))
    return out


def lang_from_filename(name: str) -> str:
    """„Odcinek 12.en.srt” → „en” (YouTube: kod języka przed rozszerzeniem); brak – ""."""
    m = re.search(r"\.([A-Za-z]{2,3}(?:[-_][A-Za-z]{2,4})?)\.srt$", name or "", re.IGNORECASE)
    return m.group(1).lower().replace("_", "-") if m else ""


def unique_track_name(seq: Sequence, name: str) -> str:
    used = {t.name for t in seq.tracks}
    out, n = name, 2
    while out in used:
        out, n = f"{name} {n}", n + 1
    return out


def import_srt(seq: Sequence, items: list[tuple[float, float, str]], name: str = TRACK_NAME, lang: str = "",
               sid: str | None = None, anims: dict | None = None) -> Track | None:
    """Napisy z pliku .srt jako nowa ścieżka napisów scenariusza na wierzchu (czasy od początku sekwencji, styl
    ``sid`` – domyślnie pierwszy, „Narracja”). Nachodzące bloki są przycinane do końca poprzedniego (wywołujący –
    w jednym ``doc.edit``)."""
    if not items:
        return None
    st = style(seq, sid)
    fr = int(round(frame_ticks(seq.fps)))
    track = seq.add_track("overlay", unique_track_name(seq, name))
    prev_end = 0
    for a_s, b_s, text in sorted(items, key=lambda x: x[0]):
        a = max(prev_end, snap_to_frame(s_to_ticks(max(0.0, a_s)), seq.fps))
        b = snap_to_frame(s_to_ticks(max(0.0, b_s)), seq.fps)
        if b - a < fr:
            continue
        data = make_element(seq, st, text)
        sc = {"style": st["id"]}
        if lang:
            sc["lang"] = lang
        c = Clip(new_uid(), "", a, 0, b - a, "element", "", _name(text),
                 props={"element": data, "script": sc, "rect": place(seq, st, data["w"], data["h"])})
        if anims:
            from studio_hd.video.presets import apply_anims
            apply_anims(c, anims)
        track.clips.append(c)
        prev_end = c.end
    if not track.clips:
        edit.remove_track(seq, track.uid)
        return None
    return track
