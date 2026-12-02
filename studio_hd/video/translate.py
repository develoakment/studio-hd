"""Tłumaczenie napisów przez czat z AI (etap 30) – bez klucza API, bez Qt.

Droga „A”: program kopiuje napisy ścieżki z poleceniem do schowka (``export_text``), użytkownik wkleja je do czatu
(Claude.ai, ChatGPT, DeepL), a odpowiedź wkleja z powrotem (``parse_reply``). Z odpowiedzi powstaje **nowa ścieżka**
z tymi samymi czasami, stylami i animacjami (``make_translation``) – „<źródło> (EN)”, ``props["script"]["lang"]``.

Format wymiany – uproszczony Scenariusz (bez czasu i nazwy stylu w nagłówkach – AI nie ma czego w nich „tłumaczyć”)::

    ## 1
    Treść napisu
    z enterami

    ## 2
    …

Polecenie i parser nie zależą od okna – później (klucz API Claude'a w Ustawieniach) ta sama para posłuży do
tłumaczenia jednym przyciskiem.

Napis tłumaczenia: ``props["script"] = {"style", "lang", "tr": uid napisu źródłowego}`` (+ ``"edited"`` po ręcznej
poprawce – ``script.mark_edited``). Ponowne utworzenie dla tej samej pary źródło + język zastępuje tylko
nieedytowane napisy.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from studio_hd.video import script as SC
from studio_hd.video.timeline import Clip, MediaPool, Sequence, Track, new_uid

# (kod, nazwa) – lista w oknie „Tłumacz z AI”; nazwa trafia do polecenia („na język: angielski”)
LANGS = [("en", "angielski"), ("de", "niemiecki"), ("es", "hiszpański"), ("fr", "francuski"), ("it", "włoski"),
         ("pt", "portugalski"), ("cs", "czeski"), ("sk", "słowacki"), ("uk", "ukraiński"), ("ru", "rosyjski"),
         ("nl", "niderlandzki"), ("sv", "szwedzki"), ("ja", "japoński"), ("ko", "koreański"),
         ("zh", "chiński"), ("pl", "polski")]

PROMPT = (
    "Przetłumacz poniższe napisy z filmu z gry na język: {lang}.\n"
    "Zasady:\n"
    "- Zachowaj każdą linię „## numer” dokładnie bez zmian. Nie łącz i nie dziel bloków, nie pomijaj żadnego.\n"
    "- Zachowaj podział na linie w bloku i długość zbliżoną do oryginału (to napisy na ekranie).\n"
    "- Słowa w nawiasach [ ] to wyróżnienie – zostaw nawiasy wokół ich tłumaczenia.\n"
    "- Nazwy gier, postaci, miejsc i przedmiotów zostaw w oryginale. Zachowaj luźny styl i slang z gier.{glossary}\n"
    "- Odpowiedz wyłącznie tekstem napisów w tym samym formacie – bez wstępu i komentarzy.")
GLOSSARY = "\n- Tych nazw nie tłumacz: {words}."

# czaty do otwarcia w przeglądarce (Ustawienia → Mowa i napisy → „Czat do tłumaczenia”)
CHATS = {"claude": ("Claude.ai", "https://claude.ai/new"),
         "chatgpt": ("ChatGPT", "https://chatgpt.com/"),
         "deepl": ("DeepL", "https://www.deepl.com/translator")}
DEFAULT_CHAT = "claude"


def lang_name(code: str, names=None) -> str:
    """Nazwa języka do polecenia; nieznany kod – sam kod."""
    d = dict(names or LANGS)
    return d.get(code, code)


def prompt_text(lang: str, template: str | None = None, glossary: str = "") -> str:
    """Polecenie z językiem docelowym ``lang`` (nazwa) i słownikiem (nazwy po przecinku). Wzór z Ustawień może
    używać ``{lang}`` i ``{glossary}`` (brak ``{glossary}`` – słownik dopisany na końcu)."""
    tpl = (template or "").strip() or PROMPT
    words = ", ".join(w.strip() for w in str(glossary or "").replace("\n", ",").split(",") if w.strip())
    g = GLOSSARY.replace("{words}", words) if words else ""
    out = tpl.replace("{lang}", lang)
    if "{glossary}" in out:
        out = out.replace("{glossary}", g)
    elif g:
        out = out.rstrip() + g
    return out


def blocks_text(texts: list[str]) -> str:
    """Bloki ``## 1``… z treścią (linie od ``#`` – z ``\\`` jak w Scenariuszu)."""
    out = []
    for i, t in enumerate(texts, 1):
        out.append(f"## {i}")
        out += [SC._escape(x) for x in str(t).split("\n")]
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def export_text(entries, dst_lang: str, template: str | None = None, glossary: str = "") -> str:
    """Tekst do schowka: polecenie + bloki. ``entries`` – ``script.Entry`` albo same teksty; ``dst_lang`` – nazwa
    języka docelowego („angielski”)."""
    texts = [e if isinstance(e, str) else e.text for e in entries]
    return prompt_text(dst_lang, template, glossary) + "\n\n" + blocks_text(texts)


# ================================================================ odpowiedź

@dataclass
class ReplyError:
    kind: str              # "none" – brak bloków, "missing" – brak numeru, "range" – spoza 1…n, "dup", "empty"
    n: int | None = None
    line: int | None = None


_FENCE = re.compile(r"^\s*(```|~~~)")
_RHEAD = re.compile(r"^\s*(?:\*\*|__)?\s*#{1,3}\s*(?:\*\*|__)?\s*(\d+)\s*[.:)]?\s*(?:\*\*|__)?\s*(.*?)\s*(?:\*\*|__)?\s*$")


def _is_head(line: str):
    m = _RHEAD.match(line)
    if m is None:
        return None
    rest = m.group(2).strip(" ·|-–—:*")
    if rest and re.fullmatch(r"\d+:\d{1,2}(:\d{1,2})?([.,]\d+)?(\s*[·|].*)?", rest):
        rest = ""                    # „## 3 · 0:00:04.20 · Narracja” – pełny nagłówek Scenariusza
    return int(m.group(1)), rest


def parse_reply(text: str, n: int, originals: list[str] | None = None) -> tuple[dict[int, str], list[ReplyError]]:
    """Odpowiedź czatu → ``{numer: tekst}`` i błędy. Tolerancyjnie: tekst przed pierwszym nagłówkiem („Oto
    tłumaczenie:”) i po ostatnim bloku (pusta linia, a za nią zdanie od czatu; zamknięcie bloku kodu) jest
    pomijany; linie ``````` ``` ```````, nagłówki ``##1``, ``## 1.``, ``**## 1**``, ``### 1``. Duplikat – pierwszy
    wygrywa. ``originals`` – teksty źródłowe (ostatni blok bez pustych linii → koniec na pierwszej pustej)."""
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    raw: list[tuple[int, int, list[str]]] = []           # (numer, linia, treść)
    in_fence, fence_had_head, stop = False, False, False
    for i, line in enumerate(lines, 1):
        if stop:
            break
        if _FENCE.match(line):
            if in_fence and fence_had_head:
                stop = True                               # koniec bloku kodu z napisami – dalej komentarz czatu
            in_fence = not in_fence
            continue
        h = _is_head(line)
        if h is not None:
            if in_fence:
                fence_had_head = True
            raw.append((h[0], i, [h[1]] if h[1] else []))
            continue
        if raw:
            raw[-1][2].append(line.rstrip())
    errors: list[ReplyError] = []
    if not raw:
        return {}, [ReplyError("none")]
    out: dict[int, str] = {}
    for k, (num, line, body) in enumerate(raw):
        last = k == len(raw) - 1
        while body and not body[0].strip():
            body.pop(0)
        if last:                                          # po ostatnim bloku – zdanie od czatu za pustą linią
            orig = originals[num - 1] if originals and 1 <= num <= len(originals) else ""
            if "\n\n" not in orig and "" in [x.strip() for x in body]:
                body = body[:[x.strip() for x in body].index("")]
        while body and not body[-1].strip():
            body.pop()
        txt = "\n".join(SC._unescape(x.strip()) for x in body).strip()
        if not 1 <= num <= n:
            errors.append(ReplyError("range", num, line))
            continue
        if num in out:
            errors.append(ReplyError("dup", num, line))
            continue
        if not txt:
            errors.append(ReplyError("empty", num, line))
            continue
        out[num] = txt
    seen = {num for num, _l, _b in raw}
    errors += [ReplyError("missing", i) for i in range(1, n + 1) if i not in seen]
    return out, errors


# ================================================================ długość

def too_long(seq: Sequence, c: Clip, text: str, max_lines: int = 2) -> bool:
    """Tłumaczenie dłuższe niż ``max_lines`` linii przy szerokości stylu napisu ``c`` (ostrzeżenie w podglądzie)."""
    if not SC.is_script(c):
        return False
    from studio_hd.video import stt
    return stt._lines(seq, SC.style(seq, SC.style_id(c)), text) > max_lines


# ================================================================ ścieżka tłumaczenia

def track_name(src: Track, lang: str) -> str:
    return f"{src.name} ({SC.lang_tag(lang)})"


def _is_translation_track(t: Track) -> bool:
    return any(SC.is_script(c) and c.props["script"].get("tr") for c in t.clips)


def find_translation(seq: Sequence, src: Track, lang: str) -> Track | None:
    """Ścieżka tłumaczenia ``src`` na ``lang`` z poprzedniego wklejenia (napisy z ``tr`` wskazującym napisy
    ``src``), albo None."""
    srcs = {c.uid for c in src.clips}
    for t in seq.visual_stack():
        if t is src:
            continue
        if any(SC.is_script(c) and c.props["script"].get("tr") in srcs and SC.lang_of(c) == lang for c in t.clips):
            return t
    return None


def make_translation(seq: Sequence, pool: MediaPool | None, src: Track, lang: str, texts: dict[str, str],
                     replace: bool = True, hidden: bool = True) -> tuple[Track, list[Clip]]:
    """Ścieżka „<źródło> (<KOD>)” nad ``src``: kopie napisów scenariusza ``src`` (czasy, style, animacje) z tekstem
    z ``texts`` (uid napisu źródłowego → tłumaczenie; brak – zostaje oryginał). Poprzednie tłumaczenie tej pary
    źródło + język: nieedytowane napisy zastąpione, poprawione ręcznie zostają. ``hidden`` – nowa ścieżka z
    wyłączonym okiem (dwa języki w tym samym miejscu kadru nakładałyby się). Wywołujący – w jednym ``doc.edit``."""
    track = find_translation(seq, src, lang) if replace else None
    if track is None:
        name = track_name(src, lang)
        clash = next((t for t in seq.tracks if t.name == name), None)
        if clash is not None and (clash.clips and not _is_translation_track(clash)):
            name = SC.unique_track_name(seq, name)
        elif clash is not None:
            track = clash
        if track is None:
            track = seq.add_track("overlay", name, index=seq.tracks.index(src) + 1)
            track.hidden = hidden
    kept: dict[str, Clip] = {}
    for c in list(track.clips):
        sc = c.props.get("script") if isinstance(c.props.get("script"), dict) else None
        if sc is None or not sc.get("tr"):
            continue
        if sc.get("edited"):
            kept[sc["tr"]] = c
        else:
            track.clips.remove(c)
    out: list[Clip] = []
    for c in sorted(src.clips, key=lambda x: x.start):
        if not SC.is_script(c) or not SC.is_text(c) or c.uid in kept:
            continue
        if any(k.start < c.end and c.start < k.end for k in track.clips):
            continue                                       # miejsce zajęte (poprawiony / inny napis)
        d = c.to_dict()
        d["uid"] = new_uid()
        n = Clip.from_dict(d)
        n.link = ""
        sc = {k: v for k, v in n.props["script"].items() if k not in ("from", "edited", "tr", "lang", "task")}
        n.props["script"] = sc
        SC.set_text(seq, pool, n, texts.get(c.uid, SC.text_of(c)))
        n.props["script"] = {**sc, "lang": lang, "tr": c.uid}
        track.clips.append(n)
        out.append(n)
    track.clips.sort(key=lambda x: x.start)
    return track, out


def match_import(seq: Sequence, pool: MediaPool | None, src: Track, lang: str,
                 items: list[tuple[float, float, str]]) -> tuple[Track, list[Clip]] | None:
    """Import .srt „dopasuj do ścieżki <źródło>”: tyle samo bloków co napisów ``src`` → tłumaczenie blok w blok
    z czasami źródła (``make_translation``); inna liczba – None."""
    es = SC.track_entries(seq, src)
    if len(es) != len(items) or not es:
        return None
    texts = {e.uid: it[2] for e, it in zip(es, items)}
    return make_translation(seq, pool, src, lang, texts)
