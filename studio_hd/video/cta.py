"""Animowane CTA dla social media: Subskrybuj, Obserwuj, Like, Komentarz, Udostępnij, Zapisz, Dzwonek.

Klip CTA to zwykły klip elementu (``stream="element"``, ``props["element"] = {"w", "h", "items": []}``), więc
położenie, skala, obrót, przejścia, efekty i animacje wejścia/wyjścia działają jak dla każdej nakładki. Treść
opisuje ``props["cta"]`` (zob. ``make_spec``), a kompozytor rysuje ją **klatka po klatce** (``CtaRenderer``):
kursor klika przycisk, przycisk zmienia stan, dzwonek się kołysze, licznik rośnie.

Profil kanału (awatar, nazwa, @handle, liczba subskrybentów) pochodzi z Ustawień → Social media i jest
kopiowany do klipu przy wstawieniu – projekt wygląda tak samo na innym komputerze, a awatar jedzie w .shd.

Ikony są własne (``cta_icons``) – w kolorach platform, bez oficjalnych logotypów.
"""
from __future__ import annotations

import copy
import json
import math
import os
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen

from studio_hd.i18n import language, tr
from studio_hd.video.cta_icons import STROKED, icon_path
from studio_hd.video.keyframes import ease
from studio_hd.video.lru import LRU

SPEC_VERSION = 1
FPS_KEY = 60                     # klatki animacji liczone co 1/60 s (podgląd = eksport, bufor po numerze klatki)
INTRO_S = 0.5
OUTRO_S = 0.4
FONT = "Segoe UI"
PROFILE_KEYS = ("name", "handle", "count", "avatar")


# ---------------------------------------------------------------- platformy

@dataclass(frozen=True)
class Platform:
    label: str          # nazwa własna – bez tłumaczenia
    accent: str
    verb: str           # "subscribe" | "follow" – teksty przycisku z wersji językowej (TEXT_KEYS)
    glyph: str          # ikona w przycisku (cta_icons)
    like: str           # "thumb" | "heart"
    audience: str       # "subscribers" | "followers" (TEXT_KEYS)
    bell: bool          # dzwonek przy przycisku domyślnie włączony

    @property
    def done_key(self) -> str:
        return "subscribed" if self.verb == "subscribe" else "following"


PLATFORMS: dict[str, Platform] = {
    "youtube": Platform("YouTube", "#e62117", "subscribe", "play", "thumb", "subscribers", True),
    "tiktok": Platform("TikTok", "#fe2c55", "follow", "note", "heart", "followers", False),
    "instagram": Platform("Instagram", "#e1306c", "follow", "camera", "heart", "followers", False),
    "facebook": Platform("Facebook", "#1877f2", "follow", "thumb", "thumb", "followers", False),
    "twitch": Platform("Twitch", "#9146ff", "follow", "heart", "heart", "followers", False),
}
DEFAULT_PLATFORM = "youtube"


# ---------------------------------------------------------------- wersje językowe
# Teksty animacji nie zależą od języka interfejsu: każdy klip ma własny język (``spec["lang"]``), a wbudowane
# teksty każdego języka można zmienić w Ustawieniach → Social media (zapis na tym komputerze, ``lang_pack``).

LANGS: dict[str, str] = {"pl": "Polski", "en": "English", "de": "Deutsch", "es": "Español", "fr": "Français",
                         "it": "Italiano", "pt": "Português", "cs": "Čeština", "uk": "Українська"}
# klucze wersji językowej edytowalne w Ustawieniach (etykiety – przez tr)
TEXT_KEYS: dict[str, str] = {
    "subscribe": "Subskrybuj", "subscribed": "Subskrybuj – po kliknięciu", "follow": "Obserwuj",
    "following": "Obserwuj – po kliknięciu", "share": "Udostępnij", "save": "Zapisz", "bell": "Dzwonek",
    "comment": "Komentarz", "subscribers": "subskrybentów", "followers": "obserwujących",
}
_K = ("subscribe", "subscribed", "follow", "following", "share", "save", "bell", "comment", "subscribers",
      "followers", "channel", "you")
STRINGS: dict[str, dict[str, str]] = {lang: dict(zip(_K, vals)) for lang, vals in {
    "pl": ("SUBSKRYBUJ", "SUBSKRYBUJESZ", "Obserwuj", "Obserwujesz", "Udostępnij", "Zapisz", "Powiadomienia",
           "Napisz w komentarzu, co myślisz!", "subskrybentów", "obserwujących", "Twój kanał", "Ty"),
    "en": ("SUBSCRIBE", "SUBSCRIBED", "Follow", "Following", "Share", "Save", "Notifications",
           "Tell us what you think in the comments!", "subscribers", "followers", "Your channel", "You"),
    "de": ("ABONNIEREN", "ABONNIERT", "Folgen", "Gefolgt", "Teilen", "Speichern", "Benachrichtigungen",
           "Schreib uns in die Kommentare, was du denkst!", "Abonnenten", "Follower", "Dein Kanal", "Du"),
    "es": ("SUSCRIBIRSE", "SUSCRITO", "Seguir", "Siguiendo", "Compartir", "Guardar", "Notificaciones",
           "¡Cuéntanos en los comentarios qué opinas!", "suscriptores", "seguidores", "Tu canal", "Tú"),
    "fr": ("S'ABONNER", "ABONNÉ", "Suivre", "Suivi", "Partager", "Enregistrer", "Notifications",
           "Dis-nous en commentaire ce que tu en penses !", "abonnés", "abonnés", "Ta chaîne", "Toi"),
    "it": ("ISCRIVITI", "ISCRITTO", "Segui", "Segui già", "Condividi", "Salva", "Notifiche",
           "Scrivi nei commenti cosa ne pensi!", "iscritti", "follower", "Il tuo canale", "Tu"),
    "pt": ("INSCREVER-SE", "INSCRITO", "Seguir", "Seguindo", "Compartilhar", "Salvar", "Notificações",
           "Conta nos comentários o que você achou!", "inscritos", "seguidores", "Seu canal", "Você"),
    "cs": ("ODEBÍRAT", "ODEBÍRÁTE", "Sledovat", "Sledujete", "Sdílet", "Uložit", "Oznámení",
           "Napište do komentářů, co si myslíte!", "odběratelů", "sledujících", "Váš kanál", "Vy"),
    "uk": ("ПІДПИСАТИСЯ", "ВИ ПІДПИСАНІ", "Стежити", "Ви стежите", "Поділитися", "Зберегти", "Сповіщення",
           "Напишіть у коментарях, що думаєте!", "підписників", "читачів", "Ваш канал", "Ви"),
}.items()}
# liczby: separator tysięcy, przecinek dziesiętny, „tysiące”, „miliony”
NUMBERS: dict[str, tuple[str, str, str, str]] = {
    "pl": (" ", ",", " tys.", " mln"), "en": (",", ".", "K", "M"), "de": (".", ",", " Tsd.", " Mio."),
    "es": (".", ",", " mil", " M"), "fr": (" ", ",", " k", " M"), "it": (".", ",", "K", " Mln"),
    "pt": (".", ",", " mil", " mi"), "cs": (" ", ",", " tis.", " mil."), "uk": (" ", ",", " тис.", " млн"),
}


def default_lang() -> str:
    """Język nowych animacji, gdy nie wybrano innego: język interfejsu (albo angielski)."""
    lang = language()
    return lang if lang in LANGS else "en"


def spec_lang(spec: dict) -> str:
    lang = spec.get("lang")
    return lang if lang in LANGS else default_lang()


def builtin_texts(lang: str) -> dict[str, str]:
    return dict(STRINGS.get(lang) or STRINGS["en"])


# ---------------------------------------------------------------- pomocnicze: czas

def _c(x: float) -> float:
    return 0.0 if x <= 0 else 1.0 if x >= 1 else x


def _ph(t: float, a: float, d: float) -> float:
    """Postęp 0–1 fazy zaczynającej się w ``a`` i trwającej ``d`` s."""
    return _c((t - a) / d) if d > 0 else float(t >= a)


def _bump(x: float, d: float = 0.2) -> float:
    """Garb 0 → 1 → 0 w czasie ``d`` (wciśnięcie)."""
    return math.sin(math.pi * x / d) if 0 <= x <= d else 0.0


def _mix(a: QColor, b: QColor, f: float) -> QColor:
    f = _c(f)
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * f, a.greenF() + (b.greenF() - a.greenF()) * f,
                           a.blueF() + (b.blueF() - a.blueF()) * f, a.alphaF() + (b.alphaF() - a.alphaF()) * f)


def _alpha(c: QColor, a: float) -> QColor:
    out = QColor(c)
    out.setAlphaF(_c(a) * c.alphaF())
    return out


# ---------------------------------------------------------------- pomocnicze: rysowanie

def _font(px: float, weight=QFont.Weight.Bold) -> QFont:
    f = QFont(FONT)
    f.setPixelSize(max(6, int(round(px))))
    f.setWeight(weight)
    return f


def _tw(font: QFont, text: str) -> float:
    return QFontMetricsF(font).horizontalAdvance(text)


def _fit_font(text: str, px: float, width: float, weight=QFont.Weight.Bold) -> QFont:
    """Czcionka ``px`` zmniejszona tak, by ``text`` zmieścił się w ``width``."""
    f = _font(px, weight)
    w = _tw(f, text)
    if w > width > 0:
        f = _font(px * width / w, weight)
    return f


def _text(p: QPainter, rect: QRectF, text: str, font: QFont, color: QColor,
          align=Qt.AlignmentFlag.AlignCenter, outline: QColor | None = None, ow: float = 0.0) -> None:
    if not text:
        return
    if outline is None or ow <= 0:
        p.setFont(font)
        p.setPen(color)
        p.drawText(rect, int(align | Qt.AlignmentFlag.AlignVCenter), text)
        return
    fm = QFontMetricsF(font)
    tw = fm.horizontalAdvance(text)
    if align & Qt.AlignmentFlag.AlignLeft:
        x = rect.left()
    elif align & Qt.AlignmentFlag.AlignRight:
        x = rect.right() - tw
    else:
        x = rect.center().x() - tw / 2
    y = rect.center().y() + (fm.ascent() - fm.descent()) / 2
    path = QPainterPath()
    path.addText(QPointF(x, y), font, text)
    p.setPen(QPen(outline, ow, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPath(path)


def _icon(p: QPainter, name: str, rect: QRectF, fill: QColor | None = None, line: QColor | None = None,
          width: float = 6.0) -> None:
    path = icon_path(name, rect)
    if name in STROKED:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(fill or line or QColor("white"), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)
        return
    p.setBrush(fill if fill is not None else Qt.BrushStyle.NoBrush)
    p.setPen(QPen(line, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
             if line is not None else Qt.PenStyle.NoPen)
    p.drawPath(path)


def _scaled(p: QPainter, center: QPointF, s: float, rot: float = 0.0) -> None:
    p.translate(center)
    if rot:
        p.rotate(rot)
    p.scale(s, s)
    p.translate(-center)


def _shadow_round(p: QPainter, rect: QRectF, r: float, alpha: float = 0.3, dy: float = 8.0) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    for i, k in enumerate((1.0, 0.6)):
        p.setBrush(QColor(0, 0, 0, int(255 * alpha * k * 0.6)))
        g = 4.0 * (i + 1)
        p.drawRoundedRect(rect.adjusted(-g / 2, dy - g / 2, g / 2, dy + g / 2), r + g / 2, r + g / 2)


def _chip(p: QPainter, center: QPointF, r: float, dark: bool) -> None:
    """Okrągłe tło ikony reakcji (z cieniem)."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 60))
    p.drawEllipse(QPointF(center.x(), center.y() + 7), r + 2, r + 2)
    p.setBrush(QColor(24, 24, 24, 225) if dark else QColor(255, 255, 255, 245))
    p.drawEllipse(center, r, r)


def _ripple(p: QPainter, center: QPointF, t: float, tc: float, r0: float, r1: float, color: QColor,
            clip: QPainterPath | None = None) -> None:
    e = ease("ease_out", _ph(t, tc, 0.45))
    if not 0 < e < 1:
        return
    p.save()
    if clip is not None:
        p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_alpha(color, 0.45 * (1 - e)))
    p.drawEllipse(center, r0 + (r1 - r0) * e, r0 + (r1 - r0) * e)
    p.restore()


def _burst(p: QPainter, center: QPointF, t: float, tc: float, r0: float, r1: float, dot: float,
           colors: tuple[QColor, QColor], n: int = 10) -> None:
    """Wybuch kropek i pierścień po kliknięciu (like, serce, dzwonek)."""
    e = ease("ease_out", _ph(t, tc + 0.04, 0.55))
    if not 0 < e < 1:
        return
    p.setPen(QPen(_alpha(colors[0], 1 - e), max(1.0, dot * 0.6 * (1 - e))))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(center, r0 + (r1 - r0) * 0.6 * e, r0 + (r1 - r0) * 0.6 * e)
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(n):
        a = 2 * math.pi * i / n - math.pi / 2
        d = r0 + (r1 - r0) * e
        p.setBrush(_alpha(colors[i % 2], 1 - e * 0.8))
        p.drawEllipse(QPointF(center.x() + math.cos(a) * d, center.y() + math.sin(a) * d),
                      dot * (1 - e), dot * (1 - e))


def _initials(profile: dict) -> str:
    src = (profile.get("name") or profile.get("handle") or "").strip().lstrip("@")
    parts = [w for w in src.replace("_", " ").split() if w]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return src[:2].upper() if src else "?"


def handle_text(profile: dict) -> str:
    h = str(profile.get("handle") or "").strip()
    return ("@" + h) if h and not h.startswith("@") else h


# ---------------------------------------------------------------- kontekst klatki

class _Ctx:
    """Dane jednej klatki: specyfikacja, czas, rozmiar bazowy i źródło awatarów."""

    def __init__(self, spec: dict, t: float, dur: float, W: float, H: float, avatars: "AvatarCache | None"):
        self.s, self.t, self.dur, self.W, self.H = spec, t, max(0.5, dur), W, H
        self.avatars = avatars
        self.accent = QColor(spec.get("accent") or "#e62117")
        self.fg = QColor(spec.get("fg") or "#ffffff")
        self.done = QColor(spec.get("done_color") or "#3f3f3f")
        self.dark = bool(spec.get("dark", True))
        self.tc = click_time(spec, self.dur)
        self.pin = max(0.0, ease("spring", _ph(t, 0.0, INTRO_S)))
        self.pout = ease("ease_in", _ph(t, self.dur - OUTRO_S, OUTRO_S))
        self.fade = _c(t / 0.12) * (1 - self.pout)

    def pop(self, delay: float = 0.0) -> float:
        """Skala wejścia (sprężyna) × wyjścia z opóźnieniem ``delay``."""
        return max(0.0, ease("spring", _ph(self.t, delay, INTRO_S))) * (1 - self.pout)

    def state(self, tc: float) -> float:
        """0 przed kliknięciem w ``tc``, 1 po (krótkie przenikanie)."""
        return ease("ease_in_out", _ph(self.t, tc + 0.06, 0.18))

    def avatar(self, p: QPainter, center: QPointF, r: float) -> None:
        prof = self.s.get("profile") or {}
        img = None
        path = str(prof.get("avatar") or "")
        if path and self.avatars is not None:
            dev = abs(p.transform().m11()) or 1.0
            img = self.avatars.get(path, max(8, int(math.ceil(2 * r * dev))))
        rect = QRectF(center.x() - r, center.y() - r, 2 * r, 2 * r)
        if img is not None:
            p.drawImage(rect, img)
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_mix(self.accent, QColor("black"), 0.25))
        p.drawEllipse(rect)
        _text(p, rect, _initials(prof), _font(r * 0.8), QColor("white"))


def click_time(spec: dict, dur: float) -> float:
    """Chwila (s) pierwszego kliknięcia – w granicach klipu, z miejscem na wejście i wyjście."""
    tc = float(spec.get("click_at", 1.2) or 1.2)
    return max(0.55, min(tc, max(0.55, dur - 1.0)))


# ---------------------------------------------------------------- kursor

def _cursor(p: QPainter, ctx: _Ctx, targets: list[tuple[float, QPointF]], size: float = 80.0,
            enter: tuple[float, float] = (190.0, 150.0)) -> None:
    """Kursor dojeżdża do kolejnych celów (chwila kliknięcia, punkt), klika i odjeżdża."""
    if not targets or not ctx.s.get("cursor", True):
        return
    t = ctx.t
    first, last = targets[0], targets[-1]
    start = QPointF(first[1].x() + enter[0], first[1].y() + enter[1])
    end = QPointF(last[1].x() + enter[0] * 1.1, last[1].y() + enter[1] * 1.2)
    kfs: list[tuple[float, QPointF]] = []
    prev_t, prev_pt = None, start
    for i, (tc, pt) in enumerate(targets):
        gap = (tc - prev_t) if prev_t is not None else 1.0
        travel = min(0.55, max(0.15, gap - 0.3))
        kfs.append((tc - 0.08 - travel, prev_pt))
        kfs.append((tc - 0.08, pt))
        prev_t, prev_pt = tc, pt
    kfs.append((last[0] + 0.35, last[1]))
    kfs.append((last[0] + 0.85, end))
    if t <= kfs[0][0]:
        pos = kfs[0][1]
    elif t >= kfs[-1][0]:
        pos = kfs[-1][1]
    else:
        pos = kfs[-1][1]
        for (ta, pa), (tb, pb) in zip(kfs, kfs[1:]):
            if ta <= t <= tb:
                f = ease("ease_in_out", (t - ta) / (tb - ta)) if tb > ta else 1.0
                pos = QPointF(pa.x() + (pb.x() - pa.x()) * f, pa.y() + (pb.y() - pa.y()) * f)
                break
    op = _ph(t, kfs[0][0], 0.2) * (1 - _ph(t, kfs[-1][0] - 0.25, 0.25)) * (1 - ctx.pout)
    if op <= 0.001:
        return
    press = max(_bump(t - tc, 0.2) for tc, _pt in targets)
    k = size / 86.0 * (1 - 0.18 * press)
    p.save()
    p.setOpacity(p.opacity() * op)
    p.translate(pos)
    p.scale(k, k)
    shadow = icon_path("cursor", QRectF(4, 6, 100, 100))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 70))
    p.drawPath(shadow)
    _icon(p, "cursor", QRectF(0, 0, 100, 100), QColor("white"), QColor(20, 20, 20), 5)
    p.restore()


# ---------------------------------------------------------------- przycisk (wspólny dla kilku szablonów)

def _button(p: QPainter, ctx: _Ctx, rect: QRectF, tc: float, scale: float, font_px: float,
            sheen: bool = False) -> None:
    """Przycisk „Subskrybuj / Obserwuj” w ``rect``: wciśnięcie w ``tc``, potem kolor i tekst „po”."""
    if scale <= 0.001:
        return
    s, t = ctx.s, ctx.t
    f = ctx.state(tc)
    press = _bump(t - tc, 0.22)
    r = rect.height() / 2
    p.save()
    _scaled(p, rect.center(), scale * (1 - 0.08 * press))
    _shadow_round(p, rect, r, 0.35, rect.height() * 0.07)
    body = QPainterPath()
    body.addRoundedRect(rect, r, r)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_mix(ctx.accent, ctx.done, f))
    p.drawPath(body)
    p.save()
    p.setClipPath(body)
    if sheen:                                         # błysk przesuwający się po przycisku przy kliknięciu
        e = _ph(t, tc - 0.1, 0.5)
        if 0 < e < 1:
            x = rect.left() - rect.height() + (rect.width() + 2 * rect.height()) * e
            band = QPainterPath()
            band.moveTo(x, rect.bottom())
            band.lineTo(x + rect.height() * 0.5, rect.top())
            band.lineTo(x + rect.height() * 0.9, rect.top())
            band.lineTo(x + rect.height() * 0.4, rect.bottom())
            band.closeSubpath()
            p.setBrush(QColor(255, 255, 255, 90))
            p.drawPath(band)
    _ripple(p, QPointF(rect.center().x() + rect.width() * 0.18, rect.center().y()), t, tc, r * 0.3,
            rect.width() * 0.7, QColor("white"))
    pad = r * 0.62
    icon = rect.height() * 0.5
    gap = rect.height() * 0.14
    glyph = bool(s.get("glyph", True))
    slot = (icon + gap) * (1.0 if glyph else f)
    irect = QRectF(rect.left() + pad, rect.center().y() - icon / 2, icon, icon)
    if glyph and f < 1:
        p.save()
        p.setOpacity(p.opacity() * (1 - f))
        _scaled(p, irect.center(), 1 - 0.5 * f)
        _icon(p, PLATFORMS.get(s.get("platform"), PLATFORMS[DEFAULT_PLATFORM]).glyph, irect, ctx.fg)
        p.restore()
    if f > 0:
        k = max(0.0, ease("spring", _ph(t, tc + 0.06, 0.45)))
        p.save()
        p.setOpacity(p.opacity() * f)
        _scaled(p, irect.center(), k)
        _icon(p, "check", irect, ctx.fg, width=icon * 0.16)
        p.restore()
    trect = QRectF(rect.left() + pad + slot, rect.top(), rect.width() - 2 * pad - slot, rect.height())
    for txt, op, dy in ((s.get("text", ""), 1 - f, -rect.height() * 0.3 * f),
                        (s.get("done", ""), f, rect.height() * 0.3 * (1 - f))):
        if op > 0.001 and txt:
            p.save()
            p.setOpacity(p.opacity() * op)
            _text(p, trect.translated(0, dy), txt, _fit_font(txt, font_px, trect.width()), ctx.fg)
            p.restore()
    p.restore()
    p.restore()


def _button_width(ctx: _Ctx, height: float, font_px: float) -> float:
    s = ctx.s
    f = _font(font_px)
    tw = max(_tw(f, s.get("text", "")), _tw(f, s.get("done", "")), height)
    return height * 0.62 * 2 + height * 0.64 + tw


def _bell(p: QPainter, ctx: _Ctx, center: QPointF, r: float, tc: float, scale: float, chip: bool = True) -> None:
    """Dzwonek: po kliknięciu w ``tc`` wypełnia się, kołysze, rozchodzą się fale i pojawia się kropka."""
    if scale <= 0.001:
        return
    t = ctx.t
    f = ctx.state(tc)
    p.save()
    _scaled(p, center, scale * (1 - 0.1 * _bump(t - tc, 0.2)))
    if chip:
        _chip(p, center, r, ctx.dark)
    line = ctx.fg if ctx.dark else QColor(30, 30, 30)
    dt = t - tc
    wig = 24 * math.exp(-3.0 * dt) * math.sin(2 * math.pi * 3.0 * dt) if dt > 0 else 0.0
    ir = QRectF(center.x() - r * 0.58, center.y() - r * 0.6, r * 1.16, r * 1.16)
    for k in range(2):                                # fale po obu stronach
        e = _ph(t, tc + 0.05 + k * 0.35, 0.7)
        if 0 < e < 1:
            rr = r * (0.75 + 0.45 * e)
            p.setPen(QPen(_alpha(ctx.accent, 1 - e), r * 0.08, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            box = QRectF(center.x() - rr, center.y() - rr, 2 * rr, 2 * rr)
            p.drawArc(box, int(16 * 20), int(16 * 40))
            p.drawArc(box, int(16 * 120), int(16 * 40))
    p.save()
    _scaled(p, QPointF(center.x(), ir.top() + ir.height() * 0.08), 1.0, wig)
    _icon(p, "bell", ir, _alpha(line, f) if f > 0 else None, line, r * 0.08)
    p.restore()
    k = max(0.0, ease("spring", _ph(t, tc + 0.15, 0.45)))
    if k > 0:
        dot = QPointF(center.x() + r * 0.38, center.y() - r * 0.42)
        p.setPen(QPen(QColor(24, 24, 24) if ctx.dark else QColor("white"), r * 0.05))
        p.setBrush(ctx.accent)
        p.drawEllipse(dot, r * 0.2 * k, r * 0.2 * k)
    p.restore()


# ---------------------------------------------------------------- szablony

def draw_button(p: QPainter, ctx: _Ctx) -> None:
    W, H, s = ctx.W, ctx.H, ctx.s
    bell = bool(s.get("bell"))
    bh, fpx = 120.0, 52.0
    bell_d, gap = (132.0, 28.0) if bell else (0.0, 0.0)
    bw = min(_button_width(ctx, bh, fpx), W - 20 - bell_d - gap)
    x0 = (W - (bw + gap + bell_d)) / 2
    btn = QRectF(x0, (H - bh) / 2, bw, bh)
    tb = ctx.tc + 0.8
    p.save()
    p.setOpacity(ctx.fade)
    _button(p, ctx, btn, ctx.tc, ctx.pop(), fpx)
    if bell:
        _bell(p, ctx, QPointF(btn.right() + gap + bell_d / 2, H / 2), bell_d / 2, tb, ctx.pop(0.12))
    p.restore()
    targets = [(ctx.tc, QPointF(btn.center().x() + bw * 0.18, btn.center().y() + bh * 0.12))]
    if bell:
        targets.append((tb, QPointF(btn.right() + gap + bell_d / 2 + 8, H / 2 + 14)))
    _cursor(p, ctx, targets)


def draw_button_minimal(p: QPainter, ctx: _Ctx) -> None:
    W, H = ctx.W, ctx.H
    bh, fpx = 112.0, 50.0
    bw = min(_button_width(ctx, bh, fpx), W - 20)
    btn = QRectF((W - bw) / 2, (H - bh) / 2, bw, bh)
    p.save()
    p.setOpacity(ctx.fade)
    _button(p, ctx, btn, ctx.tc, ctx.pop(), fpx, sheen=True)
    p.restore()
    _cursor(p, ctx, [(ctx.tc, QPointF(btn.center().x() + bw * 0.18, btn.center().y() + bh * 0.12))])


def draw_card(p: QPainter, ctx: _Ctx) -> None:
    W, H, s, t = ctx.W, ctx.H, ctx.s, ctx.t
    prof = s.get("profile") or {}
    e = ease("ease_out", _ph(t, 0.0, 0.6))
    dx = -(1 - e) * 160 - ctx.pout * 120
    p.save()
    p.setOpacity(_c(e * 1.4) * (1 - ctx.pout))
    p.translate(dx, 0)
    card = QRectF(10, 10, W - 20, H - 20)
    _shadow_round(p, card, 36, 0.35, 10)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(18, 18, 18, 230) if ctx.dark else QColor(255, 255, 255, 245))
    p.drawRoundedRect(card, 36, 36)
    main = QColor("white") if ctx.dark else QColor(20, 20, 20)
    sub = QColor(170, 170, 170) if ctx.dark else QColor(100, 100, 100)
    # awatar z pierścieniem w kolorze platformy (puls przy kliknięciu)
    ac = QPointF(40 + 100, H / 2)
    pulse = _bump(t - ctx.tc, 0.35)
    ka = max(0.0, ease("spring", _ph(t, 0.15, 0.5)))
    p.save()
    _scaled(p, ac, ka * (1 + 0.06 * pulse))
    p.setPen(QPen(ctx.accent, 9))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(ac, 100 + 8 * (1 + pulse), 100 + 8 * (1 + pulse))
    ctx.avatar(p, ac, 96)
    p.restore()
    # przycisk (i dzwonek) po prawej
    bell = bool(s.get("bell"))
    bh, fpx = 96.0, 38.0
    bell_d = 96.0 if bell else 0.0
    right = card.right() - 30 - (bell_d + 20 if bell else 0)
    bw = min(_button_width(ctx, bh, fpx), 440.0)
    btn = QRectF(right - bw, H / 2 - bh / 2 + 4, bw, bh)
    tb = ctx.tc + 0.8
    _button(p, ctx, btn, ctx.tc, max(0.0, ease("spring", _ph(t, 0.3, INTRO_S))), fpx)
    if bell:
        _bell(p, ctx, QPointF(card.right() - 30 - bell_d / 2, btn.center().y()), bell_d / 2, tb,
              max(0.0, ease("spring", _ph(t, 0.4, INTRO_S))))
    # nazwa, @handle, liczba subskrybentów
    tx = ac.x() + 100 + 40
    tw = max(40.0, btn.left() - 24 - tx)
    L = builtin_texts(spec_lang(s))
    name = str(prof.get("name") or "").strip() or handle_text(prof) or L["channel"]
    fn = _font(54)
    name = QFontMetricsF(fn).elidedText(name, Qt.TextElideMode.ElideRight, tw)
    te = ease("ease_out", _ph(t, 0.25, 0.5))
    p.save()
    p.setOpacity(p.opacity() * te)
    p.translate((1 - te) * 30, 0)
    _text(p, QRectF(tx, 52, tw, 80), name, fn, main, Qt.AlignmentFlag.AlignLeft)
    parts = [handle_text(prof)] if prof.get("name") and prof.get("handle") else []
    if s.get("counter", True) and prof.get("count"):
        plat = PLATFORMS.get(s.get("platform"), PLATFORMS[DEFAULT_PLATFORM])
        parts.append(f"{prof['count']} {s.get('audience') or L[plat.audience]}")
    line2 = " · ".join(x for x in parts if x)
    if line2:
        f2 = _font(32, QFont.Weight.Medium)
        _text(p, QRectF(tx, 134, tw, 60), QFontMetricsF(f2).elidedText(line2, Qt.TextElideMode.ElideRight, tw),
              f2, sub, Qt.AlignmentFlag.AlignLeft)
    p.restore()
    targets = [(ctx.tc, QPointF(btn.center().x() + bw * 0.15, btn.center().y() + bh * 0.15))]
    if bell:
        targets.append((tb, QPointF(card.right() - 30 - bell_d / 2 + 6, btn.center().y() + 12)))
    p.restore()
    p.save()
    p.translate(dx, 0)
    _cursor(p, ctx, targets, 70, (160, 120))
    p.restore()


def draw_avatar_follow(p: QPainter, ctx: _Ctx) -> None:
    W, s, t = ctx.W, ctx.s, ctx.t
    prof = s.get("profile") or {}
    k = ctx.pop()
    ac = QPointF(W / 2, 160)
    p.save()
    p.setOpacity(ctx.fade)
    _scaled(p, QPointF(W / 2, 230), k)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 70))
    p.drawEllipse(QPointF(ac.x(), ac.y() + 8), 140, 140)
    p.setBrush(QColor("white"))
    p.drawEllipse(ac, 138, 138)
    ctx.avatar(p, ac, 128)
    # odznaka „+” → ✓
    bc = QPointF(W / 2, ac.y() + 132)
    f = ctx.state(ctx.tc)
    kb = max(0.0, ease("spring", _ph(t, 0.25, INTRO_S))) * (1 - 0.15 * _bump(t - ctx.tc, 0.2))
    p.save()
    _scaled(p, bc, kb, 90 * ease("ease_in_out", _ph(t, ctx.tc, 0.3)))
    p.setPen(QPen(QColor("white"), 6))
    p.setBrush(_mix(ctx.accent, QColor("white"), f))
    p.drawEllipse(bc, 44, 44)
    ir = QRectF(bc.x() - 30, bc.y() - 30, 60, 60)
    if f < 1:
        p.setOpacity(p.opacity() * (1 - f))
        _icon(p, "plus", ir, QColor("white"), width=10)
    p.restore()
    if f > 0:
        p.save()
        p.setOpacity(p.opacity() * f)
        kc = max(0.0, ease("spring", _ph(t, ctx.tc + 0.1, 0.45)))
        _scaled(p, bc, kc)
        _icon(p, "check", QRectF(bc.x() - 30, bc.y() - 30, 60, 60), ctx.accent, width=10)
        p.restore()
    _ripple(p, bc, t, ctx.tc, 30, 120, QColor("white"))
    label = handle_text(prof) or str(prof.get("name") or "")
    if label:
        f2 = _fit_font(label, 40, W - 20)
        _text(p, QRectF(0, 350, W, 70), label, f2, QColor("white"), outline=QColor(0, 0, 0, 200), ow=8)
    p.restore()
    _cursor(p, ctx, [(ctx.tc, QPointF(bc.x() + 10, bc.y() + 12))], 70, (120, 110))


def _reaction(p: QPainter, ctx: _Ctx, icon: str, label: str, fill_mode: str = "fill", like: bool = False) -> None:
    """Okrągła ikona reakcji z podpisem pod spodem: kliknięcie wypełnia ikonę kolorem platformy."""
    W, t, tc = ctx.W, ctx.t, ctx.tc
    c = QPointF(W / 2, 160)
    r = 130.0
    f = ctx.state(tc)
    k = _ph(t, tc, 0.6)
    s_icon = 1 - 0.2 * _bump(t - tc, 0.15) + 0.3 * math.sin(math.pi * k) * (1 - k)
    rot = -18 * math.sin(math.pi * k) if icon == "thumb" else 0.0
    line = ctx.fg if ctx.dark else QColor(30, 30, 30)
    p.save()
    p.setOpacity(ctx.fade)
    _scaled(p, QPointF(W / 2, 200), ctx.pop())
    _chip(p, c, r, ctx.dark)
    _burst(p, c, t, tc, r * 0.95, r * 1.45, 11, (ctx.accent, line))
    ir = QRectF(c.x() - 72, c.y() - 72, 144, 144)
    p.save()
    if icon == "share":                               # strzałka odlatuje w prawo i wraca z lewej
        e = _ph(t, tc, 0.5)
        if 0 < e < 1:
            dxs = 110 * ease("ease_in", e * 2) if e < 0.5 else -110 * (1 - ease("ease_out", (e - 0.5) * 2))
            op = 1 - ease("ease_in", e * 2) if e < 0.5 else ease("ease_out", (e - 0.5) * 2)
            p.translate(dxs, 0)
            p.setOpacity(p.opacity() * op)
    _scaled(p, ir.center(), s_icon, rot)
    if fill_mode == "rise":                           # zakładka wypełnia się od dołu
        _icon(p, icon, ir, None, line, 7)
        if f > 0:
            p.save()
            h = ir.height() * ease("ease_out", f)
            p.setClipRect(QRectF(ir.left() - 5, ir.bottom() - h, ir.width() + 10, h + 5))
            _icon(p, icon, ir, ctx.accent, ctx.accent, 7)
            p.restore()
    elif fill_mode == "solid":                        # udostępnij: pełna ikona zmienia kolor
        _icon(p, icon, ir, _mix(line, ctx.accent, f))
    else:
        _icon(p, icon, ir, _alpha(ctx.accent, f) if f > 0 else None, _mix(line, ctx.accent, f), 7)
    p.restore()
    _ripple(p, c, t, tc, 20, r, QColor("white"))
    # podpis albo licznik
    lab = QRectF(0, 300, W, 90)
    tcol = QColor("white")
    if like and ctx.s.get("counter", True):
        n = int(ctx.s.get("likes", 0) or 0)
        e2 = ease("ease_out", _ph(t, tc + 0.1, 0.35))
        p.save()
        p.setClipRect(lab)
        for val, op, dy in ((n, 1 - e2, -44 * e2), (n + 1, e2, 44 * (1 - e2))):
            if op > 0.001:
                p.setOpacity(ctx.fade * op)
                txt = format_count(val, spec_lang(ctx.s))
                _text(p, lab.translated(0, dy), txt, _fit_font(txt, 56, W - 20), tcol, outline=QColor(0, 0, 0, 200),
                      ow=8)
        p.restore()
    elif label:
        _text(p, lab, label, _fit_font(label, 44, W - 20), tcol, outline=QColor(0, 0, 0, 200), ow=8)
    p.restore()
    _cursor(p, ctx, [(tc, QPointF(c.x() + 24, c.y() + 30))], 70, (130, 120))


def draw_like(p: QPainter, ctx: _Ctx) -> None:
    icon = ctx.s.get("icon") if ctx.s.get("icon") in ("thumb", "heart") else "heart"
    _reaction(p, ctx, icon, ctx.s.get("text", ""), like=True)


def draw_share(p: QPainter, ctx: _Ctx) -> None:
    _reaction(p, ctx, "share", ctx.s.get("text", ""), fill_mode="solid")


def draw_save(p: QPainter, ctx: _Ctx) -> None:
    _reaction(p, ctx, "bookmark", ctx.s.get("text", ""), fill_mode="rise")


def draw_bell(p: QPainter, ctx: _Ctx) -> None:
    W, t = ctx.W, ctx.t
    c = QPointF(W / 2, 160)
    p.save()
    p.setOpacity(ctx.fade)
    k = ctx.pop()
    _bell(p, ctx, c, 130, ctx.tc, k)
    lab = ctx.s.get("text", "")
    if lab:
        p.save()
        _scaled(p, QPointF(W / 2, 200), k)
        _text(p, QRectF(0, 300, W, 90), lab, _fit_font(lab, 44, W - 20), QColor("white"),
              outline=QColor(0, 0, 0, 200), ow=8)
        p.restore()
    p.restore()
    _cursor(p, ctx, [(ctx.tc, QPointF(c.x() + 24, c.y() + 30))], 70, (130, 120))


def draw_comment(p: QPainter, ctx: _Ctx) -> None:
    W, H, s, t, tc = ctx.W, ctx.H, ctx.s, ctx.t, ctx.tc
    prof = s.get("profile") or {}
    c = QPointF(130, H / 2)
    f = ctx.state(tc)
    line = ctx.fg if ctx.dark else QColor(30, 30, 30)
    p.save()
    p.setOpacity(ctx.fade)
    k = ctx.pop()
    p.save()
    _scaled(p, c, k * (1 - 0.15 * _bump(t - tc, 0.2)))
    _chip(p, c, 110, ctx.dark)
    ir = QRectF(c.x() - 60, c.y() - 58, 120, 120)
    _icon(p, "bubble", ir, _alpha(ctx.accent, f) if f > 0 else None, _mix(line, ctx.accent, f), 7)
    p.restore()
    _ripple(p, c, t, tc, 20, 110, QColor("white"))
    # dymek z treścią – wysuwa się z ikony
    e = ease("ease_out", _ph(t, 0.25, 0.45)) * (1 - ctx.pout)
    box = QRectF(262, 36, W - 262 - 14, H - 72)
    if e > 0.001:
        p.save()
        clip = QPainterPath()
        clip.addRect(QRectF(box.left() - 20, 0, (box.width() + 40) * e, H))
        p.setClipPath(clip)
        _shadow_round(p, box, 30, 0.3, 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 245) if not ctx.dark else QColor(24, 24, 24, 230))
        p.drawRoundedRect(box, 30, 30)
        tail = QPainterPath()
        tail.moveTo(box.left() + 2, box.center().y() - 18)
        tail.lineTo(box.left() - 22, box.center().y())
        tail.lineTo(box.left() + 2, box.center().y() + 18)
        tail.closeSubpath()
        p.drawPath(tail)
        main = QColor(20, 20, 20) if not ctx.dark else QColor("white")
        sub = QColor(110, 110, 110) if not ctx.dark else QColor(170, 170, 170)
        ac = QPointF(box.left() + 62, box.center().y())
        ctx.avatar(p, ac, 40)
        tx = box.left() + 120
        tw = box.right() - 24 - tx
        who = handle_text(prof) or str(prof.get("name") or "") or builtin_texts(spec_lang(s))["you"]
        fw = _font(28)
        _text(p, QRectF(tx, box.top() + 14, tw, 40), QFontMetricsF(fw).elidedText(who, Qt.TextElideMode.ElideRight, tw),
              fw, sub, Qt.AlignmentFlag.AlignLeft)
        body = QRectF(tx, box.top() + 56, tw, box.height() - 70)
        text = str(s.get("comment") or "")
        if t < tc + 0.06 or not text:                 # „pisze…” – trzy podskakujące kropki
            for i in range(3):
                b = abs(math.sin(2 * math.pi * 1.6 * t - i * 0.7))
                p.setBrush(_alpha(sub, 0.5 + 0.5 * b))
                p.drawEllipse(QPointF(tx + 18 + i * 30, body.top() + 26 - 10 * b), 9, 9)
        else:
            dur = max(0.4, min(1.6, len(text) * 0.04))
            n = int(math.floor(len(text) * _ph(t, tc + 0.06, dur) + 1e-6))
            fb = _font(32, QFont.Weight.DemiBold)
            fm = QFontMetricsF(fb)
            lines = max(1, int(fm.boundingRect(QRectF(0, 0, tw, 1e4), int(Qt.TextFlag.TextWordWrap), text).height()
                               // max(1.0, fm.lineSpacing())))
            if lines * fm.lineSpacing() > body.height():
                fb = _font(32 * math.sqrt(body.height() / (lines * fm.lineSpacing())), QFont.Weight.DemiBold)
            p.setFont(fb)
            p.setPen(main)
            p.drawText(body, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                       text[:n])
        p.restore()
    p.restore()
    _cursor(p, ctx, [(tc, QPointF(c.x() + 24, c.y() + 26))], 70, (120, 100))


def draw_combo(p: QPainter, ctx: _Ctx) -> None:
    W, H, s, t = ctx.W, ctx.H, ctx.s, ctx.t
    bell = bool(s.get("bell", True))
    d, gap = 170.0, 34.0
    bh, fpx = 116.0, 48.0
    bw = min(_button_width(ctx, bh, fpx), W - 40 - (d + gap) * (2 if bell else 1))
    total = d + gap + bw + ((gap + d) if bell else 0)
    x0 = (W - total) / 2
    lc = QPointF(x0 + d / 2, H / 2)
    btn = QRectF(x0 + d + gap, H / 2 - bh / 2, bw, bh)
    bc = QPointF(btn.right() + gap + d / 2, H / 2)
    t1, t2, t3 = ctx.tc, ctx.tc + 0.85, ctx.tc + 1.7
    p.save()
    p.setOpacity(ctx.fade)
    # like
    icon = s.get("icon") if s.get("icon") in ("thumb", "heart") else "thumb"
    f = ctx.state(t1)
    k = _ph(t, t1, 0.6)
    p.save()
    _scaled(p, lc, ctx.pop(0.0))
    _chip(p, lc, d / 2, ctx.dark)
    _burst(p, lc, t, t1, d * 0.45, d * 0.72, 7, (ctx.accent, ctx.fg))
    ir = QRectF(lc.x() - d * 0.28, lc.y() - d * 0.28, d * 0.56, d * 0.56)
    line = ctx.fg if ctx.dark else QColor(30, 30, 30)
    p.save()
    _scaled(p, ir.center(), 1 - 0.2 * _bump(t - t1, 0.15) + 0.3 * math.sin(math.pi * k) * (1 - k),
            -18 * math.sin(math.pi * k) if icon == "thumb" else 0.0)
    _icon(p, icon, ir, _alpha(ctx.accent, f) if f > 0 else None, _mix(line, ctx.accent, f), 6)
    p.restore()
    p.restore()
    _button(p, ctx, btn, t2, ctx.pop(0.12), fpx)
    if bell:
        _bell(p, ctx, bc, d / 2, t3, ctx.pop(0.24))
    p.restore()
    targets = [(t1, QPointF(lc.x() + 14, lc.y() + 18)),
               (t2, QPointF(btn.center().x() + bw * 0.15, btn.center().y() + bh * 0.12))]
    if bell:
        targets.append((t3, QPointF(bc.x() + 12, bc.y() + 16)))
    _cursor(p, ctx, targets)


# ---------------------------------------------------------------- rejestr szablonów

@dataclass(frozen=True)
class Template:
    label: str
    category: str
    size: tuple[float, float]       # rozmiar bazowy (proporcje elementu)
    dur: float                      # domyślna długość klipu (s)
    click_at: float                 # domyślna chwila kliknięcia (s)
    draw: Callable
    cursor: bool = True
    width: float = 0.35             # szerokość po wstawieniu – ułamek szerokości kadru 16:9
    anchor: str = "bottom"          # bottom | bottom_left | center
    text: str = "action"            # domyślny tekst: action (z platformy) | klucz TEXT_KEYS | ""


CATEGORIES = [("buttons", "Przyciski"), ("cards", "Karty z awatarem"), ("reactions", "Reakcje"),
              ("bars", "Paski")]

TEMPLATES: dict[str, Template] = {
    "button": Template("Przycisk z kursorem", "buttons", (760, 220), 4.5, 1.3, draw_button, width=0.38),
    "button_minimal": Template("Przycisk z błyskiem", "buttons", (640, 170), 4.0, 1.1, draw_button_minimal,
                               cursor=False, width=0.3),
    "card": Template("Karta kanału", "cards", (1300, 280), 5.0, 1.6, draw_card, width=0.52, anchor="bottom_left"),
    "avatar_follow": Template("Awatar z plusem", "cards", (360, 440), 4.0, 1.3, draw_avatar_follow, cursor=False,
                              width=0.15, anchor="center"),
    "like": Template("Like", "reactions", (320, 400), 3.5, 1.1, draw_like, cursor=False, width=0.13,
                     anchor="center", text=""),
    "comment": Template("Komentarz", "reactions", (720, 260), 5.0, 1.4, draw_comment, cursor=False, width=0.4,
                        anchor="bottom", text=""),
    "share": Template("Udostępnij", "reactions", (320, 400), 3.5, 1.1, draw_share, cursor=False, width=0.13,
                      anchor="center", text="share"),
    "save": Template("Zapisz", "reactions", (320, 400), 3.5, 1.1, draw_save, cursor=False, width=0.13,
                     anchor="center", text="save"),
    "bell": Template("Dzwonek", "reactions", (320, 400), 3.5, 1.1, draw_bell, cursor=False, width=0.13,
                     anchor="center", text="bell"),
    "combo": Template("Like + Subskrybuj + Dzwonek", "bars", (1240, 240), 6.0, 1.3, draw_combo, width=0.6),
}
DEFAULT_TEMPLATE = "button"


def margin(template: str) -> float:
    """Zapas wokół prostokąta (px bazowe) na kursor, sprężynę i wybuch kropek."""
    W, H = TEMPLATES.get(template, TEMPLATES[DEFAULT_TEMPLATE]).size
    return max(120.0, 0.16 * max(W, H))


# ---------------------------------------------------------------- specyfikacja klipu

def empty_profile() -> dict:
    return {k: "" for k in PROFILE_KEYS}


def norm_profile(profile: dict | None) -> dict:
    out = empty_profile()
    for k in PROFILE_KEYS:
        out[k] = str((profile or {}).get(k) or "").strip()
    return out


CLIP_TEXTS = ("text", "done", "comment", "audience")          # teksty klipu zależne od języka
STYLE_KEYS = ("accent", "fg", "done_color", "icon", "cursor", "bell", "counter", "glyph", "dark", "likes",
              "click_at")                                     # wygląd zapisywany jako domyślny (bez języka)
_FIXED = ("v", "template", "platform", "lang", "profile", "versions")


def default_texts(template: str, platform: str, lang: str | None = None,
                  pack: dict | None = None) -> dict[str, str]:
    """Teksty nowego klipu w języku ``lang``; ``pack`` – wersja językowa z Ustawień (``lang_pack``)."""
    T = TEMPLATES.get(template, TEMPLATES[DEFAULT_TEMPLATE])
    P = PLATFORMS.get(platform, PLATFORMS[DEFAULT_PLATFORM])
    L = dict(pack) if pack else builtin_texts(lang if lang in LANGS else default_lang())
    if T.text == "action":
        text, done = L.get(P.verb, ""), L.get(P.done_key, "")
    else:
        text, done = (L.get(T.text, "") if T.text else ""), ""
    return {"text": text, "done": done, "comment": L.get("comment", "") if template == "comment" else "",
            "audience": L.get(P.audience, "")}


def _style_ok(spec: dict, k: str, v) -> bool:
    if k not in STYLE_KEYS:
        return False
    if k == "click_at":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return type(v) is type(spec[k])


def make_spec(template: str, platform: str, profile: dict | None = None, lang: str | None = None,
              pack: dict | None = None, preset: dict | None = None) -> dict:
    """Pełna specyfikacja nowego CTA (``props["cta"]``): teksty w języku ``lang`` (z wersji językowej ``pack``),
    kolory platformy i – jeśli zapisano – domyślne ustawienia tej animacji z tego komputera (``preset``)."""
    template = template if template in TEMPLATES else DEFAULT_TEMPLATE
    platform = platform if platform in PLATFORMS else DEFAULT_PLATFORM
    lang = lang if lang in LANGS else default_lang()
    T, P = TEMPLATES[template], PLATFORMS[platform]
    spec = {
        "v": SPEC_VERSION, "template": template, "platform": platform, "lang": lang,
        **default_texts(template, platform, lang, pack),
        "accent": P.accent, "fg": "#ffffff", "done_color": "#3f3f3f", "icon": P.like,
        "cursor": T.cursor, "bell": P.bell if template in ("button", "card") else template == "combo",
        "counter": True, "glyph": True, "dark": True, "likes": 1234, "click_at": T.click_at,
        "profile": norm_profile(profile),
    }
    if preset:
        for k, v in (preset.get("style") or {}).items():
            if _style_ok(spec, k, v):
                spec[k] = v
        for k, v in ((preset.get("texts") or {}).get(lang) or {}).items():
            if k in CLIP_TEXTS and isinstance(v, str):
                spec[k] = v
    return spec


def _carry(old: dict, old_def: dict, new: dict, skip=()) -> dict:
    """Zmiany wprowadzone w klipie (różne od jego ustawień domyślnych) przechodzą do ``new``."""
    for k, v in old.items():
        if k in _FIXED or k in skip or k not in new:
            continue
        if k not in old_def or old_def[k] != v:
            new[k] = copy.deepcopy(v)
    if old.get("versions"):
        new["versions"] = copy.deepcopy(old["versions"])
    return new


Defaults = Callable[[str, str, str], dict]      # (szablon, platforma, język) -> domyślna specyfikacja


def _pure(template: str, platform: str, lang: str) -> dict:
    return make_spec(template, platform, None, lang)


def with_platform(spec: dict, platform: str, profile: dict | None = None, defaults: Defaults | None = None) -> dict:
    """Ta sama animacja na innej platformie: kolor, ikona i teksty domyślne platformy, własne zmiany zostają."""
    if platform not in PLATFORMS:
        return spec
    defaults = defaults or _pure
    old = copy.deepcopy(spec)
    tpl, lang = old.get("template", DEFAULT_TEMPLATE), spec_lang(old)
    new = defaults(tpl, platform, lang)
    new["profile"] = norm_profile(profile if profile is not None else old.get("profile"))
    return _carry(old, defaults(tpl, old.get("platform", DEFAULT_PLATFORM), lang), new, skip=("accent", "icon"))


def with_template(spec: dict, template: str, defaults: Defaults | None = None) -> dict:
    """Inny szablon z zachowaniem platformy, języka, profilu i własnych zmian (teksty – gdy pasują do szablonu)."""
    if template not in TEMPLATES:
        return spec
    defaults = defaults or _pure
    old = copy.deepcopy(spec)
    otpl, plat, lang = old.get("template", DEFAULT_TEMPLATE), old.get("platform", DEFAULT_PLATFORM), spec_lang(old)
    new = defaults(template, plat, lang)
    new["profile"] = norm_profile(old.get("profile"))
    same_text = TEMPLATES[template].text == TEMPLATES.get(otpl, TEMPLATES[DEFAULT_TEMPLATE]).text
    skip = ("cursor", "click_at") + (() if same_text else ("text", "done"))
    return _carry(old, defaults(otpl, plat, lang), new, skip=skip)


def with_lang(spec: dict, lang: str, defaults: Defaults | None = None) -> dict:
    """Wersja językowa klipu: teksty w języku ``lang``. Własne teksty poprzedniego języka zostają zapamiętane
    w klipie (``versions``) i wracają po przełączeniu z powrotem."""
    if lang not in LANGS:
        return spec
    defaults = defaults or _pure
    new = copy.deepcopy(spec)
    tpl, plat, old_lang = new.get("template", DEFAULT_TEMPLATE), new.get("platform", DEFAULT_PLATFORM), spec_lang(new)
    if lang == old_lang and new.get("lang") == lang:
        return new
    old_def = defaults(tpl, plat, old_lang)
    versions = dict(new.get("versions") or {})
    own = {k: new[k] for k in CLIP_TEXTS if k in new and new[k] != old_def.get(k, "")}
    if own:
        versions[old_lang] = own
    else:
        versions.pop(old_lang, None)
    nd = defaults(tpl, plat, lang)
    for k in CLIP_TEXTS:
        new[k] = nd.get(k, "")
    new.update({k: v for k, v in (versions.get(lang) or {}).items() if k in CLIP_TEXTS})
    new["lang"] = lang
    if versions:
        new["versions"] = versions
    else:
        new.pop("versions", None)
    return new


def element_data(template: str) -> dict:
    """Zastępczy element (rozmiar bazowy szablonu) – prostokąt klipu i uchwyty działają jak dla każdej nakładki."""
    W, H = TEMPLATES.get(template, TEMPLATES[DEFAULT_TEMPLATE]).size
    return {"w": float(W), "h": float(H), "items": []}


def initial_rect(template: str, seq_w: float, seq_h: float) -> list[float]:
    """Prostokąt po wstawieniu: rozmiar względem kadru (większy w pionie 9:16) i kotwica szablonu."""
    T = TEMPLATES.get(template, TEMPLATES[DEFAULT_TEMPLATE])
    W, H = T.size
    frac = T.width if seq_w >= seq_h else min(0.92, T.width * 1.9)
    w = seq_w * frac
    h = w * H / W
    if h > seq_h * 0.6:
        h = seq_h * 0.6
        w = h * W / H
    if T.anchor == "bottom_left":
        x, y = seq_w * 0.05, seq_h * (0.86 if seq_w >= seq_h else 0.74) - h
    elif T.anchor == "center":
        x, y = (seq_w - w) / 2, (seq_h - h) / 2
    else:
        x, y = (seq_w - w) / 2, seq_h * (0.84 if seq_w >= seq_h else 0.72) - h
    return [x, y, w, h]


# ---------------------------------------------------------------- miejsce bazowe z Ustawień
# social/place/<płótno>/<szablon> = "cx;cy;szer" – środek i szerokość w ułamkach kadru; brak = ``initial_rect``

CANVASES: dict[str, tuple[str, tuple[int, int]]] = {
    "landscape": ("Poziome 16:9 (film)", (1920, 1080)),
    "portrait": ("Pionowe 9:16 (Shorts, TikTok, Rolki)", (1080, 1920)),
}
MIN_PLACE_W = 0.05


def canvas_of(seq_w: float, seq_h: float) -> str:
    """Płótno sekwencji: pionowa – ``portrait``, pozioma i kwadratowa – ``landscape``."""
    return "landscape" if seq_w >= seq_h else "portrait"


def place_key(canvas: str, template: str) -> str:
    return f"social/place/{canvas}/{template}"


def place_rect(place, template: str, seq_w: float, seq_h: float) -> list[float]:
    """Miejsce (środek i szerokość w ułamkach kadru) → prostokąt w pikselach, w całości w kadrze."""
    W, H = TEMPLATES.get(template, TEMPLATES[DEFAULT_TEMPLATE]).size
    w = seq_w * min(1.0, max(MIN_PLACE_W, place[2]))
    w = min(w, seq_h * W / H)
    h = w * H / W
    x = min(max(0.0, place[0] * seq_w - w / 2), seq_w - w)
    y = min(max(0.0, place[1] * seq_h - h / 2), seq_h - h)
    return [x, y, w, h]


def rect_place(rect, seq_w: float, seq_h: float) -> tuple[float, float, float]:
    x, y, w, h = rect
    return ((x + w / 2) / seq_w, (y + h / 2) / seq_h, w / seq_w)


def default_place(canvas: str, template: str) -> tuple[float, float, float]:
    size = CANVASES[canvas][1]
    return rect_place(initial_rect(template, *size), *size)


def load_place(settings, canvas: str, template: str) -> tuple[float, float, float] | None:
    """Miejsce ustawione przez użytkownika (None – domyślne albo zapis uszkodzony)."""
    raw = settings.value(place_key(canvas, template), "") if settings is not None else ""
    try:
        cx, cy, w = (float(v) for v in str(raw or "").split(";"))
    except ValueError:
        return None
    return (cx, cy, w) if all(math.isfinite(v) and 0 <= v <= 1 for v in (cx, cy, w)) else None


def save_place(settings, canvas: str, template: str, place) -> None:
    if place is None:
        settings.remove(place_key(canvas, template))
    else:
        settings.setValue(place_key(canvas, template), ";".join(f"{v:.5f}" for v in place))


def base_rect(settings, template: str, seq_w: float, seq_h: float) -> list[float]:
    """Prostokąt nowej animacji: miejsce z Ustawień dla płótna sekwencji, a bez niego ``initial_rect``."""
    place = load_place(settings, canvas_of(seq_w, seq_h), template)
    return place_rect(place, template, seq_w, seq_h) if place else initial_rect(template, seq_w, seq_h)


def is_cta(c) -> bool:
    return getattr(c, "stream", "") == "element" and isinstance(c.props.get("cta"), dict)


def label(spec: dict) -> str:
    T = TEMPLATES.get(spec.get("template"), TEMPLATES[DEFAULT_TEMPLATE])
    P = PLATFORMS.get(spec.get("platform"), PLATFORMS[DEFAULT_PLATFORM])
    return f"{tr(T.label)} · {P.label}"


def format_count(n: int, lang: str | None = None) -> str:
    """Licznik like'ów w języku ``lang``: 1 234 / 12,3 tys. / 1,2 mln (PL), 1,234 / 12.3K / 1.2M (EN)…"""
    sep, dec, k, m = NUMBERS.get(lang if lang in LANGS else default_lang(), NUMBERS["en"])
    if n < 10_000:
        return f"{n:,}".replace(",", sep)
    v, suf = (n / 1000, k) if n < 1_000_000 else (n / 1_000_000, m)
    return f"{v:.1f}".rstrip("0").rstrip(".").replace(".", dec) + suf


# ---------------------------------------------------------------- profil z Ustawień

def profile_from_settings(settings, platform: str) -> dict:
    """Profil platformy z Ustawień → Social media; puste pola biorą wartości z profilu wspólnego."""
    out = empty_profile()
    if settings is None:
        return out
    for k in PROFILE_KEYS:
        v = str(settings.value(f"social/{platform}/{k}", "") or "").strip()
        if not v:
            v = str(settings.value(f"social/default/{k}", "") or "").strip()
        if k == "avatar" and v and not os.path.isfile(v):
            fb = str(settings.value("social/default/avatar", "") or "").strip()
            v = fb if fb and os.path.isfile(fb) else ""
        out[k] = v
    return out


# ---------------------------------------------------------------- wersje językowe i domyślne z Ustawień
# Klucze QSettings (ten komputer):
#   social/lang                         – język nowych animacji
#   social/texts/<lang>/<klucz>         – własny tekst wersji językowej (puste = wbudowany, TEXT_KEYS)
#   social/preset/<szablon>/<platforma> – JSON {"style": {...}, "texts": {<lang>: {...}}} („Zapisz jako domyślne”)

def current_lang(settings) -> str:
    v = str(settings.value("social/lang", "") or "") if settings is not None else ""
    return v if v in LANGS else default_lang()


def lang_pack(settings, lang: str) -> dict[str, str]:
    """Teksty wersji językowej: wbudowane, nadpisane własnymi z Ustawień → Social media."""
    out = builtin_texts(lang)
    if settings is not None:
        for k in TEXT_KEYS:
            v = str(settings.value(f"social/texts/{lang}/{k}", "") or "").strip()
            if v:
                out[k] = v
    return out


def _preset_key(template: str, platform: str) -> str:
    return f"social/preset/{template}/{platform}"


def load_preset(settings, template: str, platform: str) -> dict:
    if settings is None:
        return {}
    raw = settings.value(_preset_key(template, platform), "")
    try:
        data = json.loads(raw) if isinstance(raw, str) and raw else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def has_preset(settings, template: str, platform: str, lang: str | None = None) -> bool:
    data = load_preset(settings, template, platform)
    if lang is None:
        return bool(data.get("style") or data.get("texts"))
    return bool(data.get("style") or (data.get("texts") or {}).get(lang))


def save_preset(settings, spec: dict) -> None:
    """„Zapisz jako domyślne”: wygląd tej animacji i jej teksty w bieżącym języku – dla nowych klipów
    tego szablonu na tej platformie (teksty innych języków zapisanych wcześniej zostają)."""
    tpl, plat, lang = spec.get("template", DEFAULT_TEMPLATE), spec.get("platform", DEFAULT_PLATFORM), spec_lang(spec)
    data = load_preset(settings, tpl, plat)
    data["style"] = {k: spec[k] for k in STYLE_KEYS if k in spec}
    texts = dict(data.get("texts") or {})
    texts[lang] = {k: str(spec.get(k, "")) for k in CLIP_TEXTS}
    data["texts"] = texts
    settings.setValue(_preset_key(tpl, plat), json.dumps(data, ensure_ascii=False, sort_keys=True))


def clear_preset(settings, template: str, platform: str) -> None:
    settings.remove(_preset_key(template, platform))


def preset_count(settings) -> int:
    if settings is None:
        return 0
    return sum(1 for t in TEMPLATES for p in PLATFORMS if has_preset(settings, t, p))


def clear_all_presets(settings) -> None:
    settings.remove("social/preset")


def spec_from_settings(settings, template: str, platform: str, lang: str | None = None,
                       profile: dict | None = None) -> dict:
    """Nowy klip z Ustawień tego komputera: język, wersja językowa, profil platformy i zapisane domyślne."""
    lang = lang if lang in LANGS else current_lang(settings)
    prof = profile if profile is not None else profile_from_settings(settings, platform)
    return make_spec(template, platform, prof, lang, lang_pack(settings, lang),
                     load_preset(settings, template, platform))


def settings_defaults(settings) -> Defaults:
    """Domyślne specyfikacje z Ustawień (do ``with_platform`` / ``with_template`` / ``with_lang``)."""
    return lambda t, p, lang: spec_from_settings(settings, t, p, lang, empty_profile())


# ---------------------------------------------------------------- renderowanie

class AvatarCache:
    """Awatary przycięte do koła w żądanej średnicy (klucz: ścieżka, czas zmiany pliku, średnica)."""

    def __init__(self, limit: int = 24):
        self._d: OrderedDict = OrderedDict()
        self.limit = limit

    def get(self, path: str, d: int) -> QImage | None:
        try:
            mt = os.path.getmtime(path)
        except OSError:
            return None
        d = int(min(2048, max(8, d)))
        key = (path, mt, d)
        hit = self._d.get(key)
        if hit is not None:
            self._d.move_to_end(key)
            return hit
        src = QImage(path)
        if src.isNull():
            return None
        side = min(src.width(), src.height())
        src = src.copy((src.width() - side) // 2, (src.height() - side) // 2, side, side)
        src = src.scaled(d, d, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        out = QImage(d, d, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addEllipse(QRectF(0, 0, d, d))
        p.setClipPath(clip)
        p.drawImage(0, 0, src)
        p.end()
        self._d[key] = out
        while len(self._d) > self.limit:
            self._d.popitem(last=False)
        return out


def render_frame(spec: dict, t: float, dur: float, w: int, h: int,
                 avatars: AvatarCache | None = None) -> tuple[QImage, float, float]:
    """Klatka CTA w chwili ``t`` (s od początku klipu) rozciągnięta do ``w``×``h`` px; zwraca (obraz, mx, my)."""
    tpl = spec.get("template") if spec.get("template") in TEMPLATES else DEFAULT_TEMPLATE
    T = TEMPLATES[tpl]
    W, H = T.size
    m = margin(tpl)
    sx, sy = w / W, h / H
    mx, my = int(math.ceil(m * sx)), int(math.ceil(m * sy))
    img = QImage(w + 2 * mx, h + 2 * my, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.translate(mx, my)
    p.scale(sx, sy)
    try:
        T.draw(p, _Ctx(spec, t, dur, W, H, avatars))
    finally:
        p.end()
    return img, float(mx), float(my)


class CtaRenderer:
    """Klatki CTA dla kompozytora (jeden na wątek). Bufor LRU po (spec, rozmiar, numer klatki @60, długość)."""

    def __init__(self):
        self._cache = LRU(120, 128)
        self.avatars = AvatarCache()
        self.renders = 0

    def render(self, spec: dict, t_s: float, dur_s: float, w: float, h: float) -> tuple[QImage, float, float]:
        w, h = max(1, int(round(w))), max(1, int(round(h)))
        frame = int(math.floor(max(0.0, t_s) * FPS_KEY + 1e-6))
        dkey = int(round(dur_s * FPS_KEY))
        key = (json.dumps(spec, sort_keys=True, default=str), w, h, frame, dkey)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        out = render_frame(spec, frame / FPS_KEY, dkey / FPS_KEY, w, h, self.avatars)
        self.renders += 1
        self._cache.put(key, out)
        return out


_THUMB_AVATARS = AvatarCache()          # miniatury rysuje tylko wątek interfejsu


def still_time(spec: dict) -> float:
    """Chwila nieruchomej miniatury: przyciski – tuż przed kliknięciem (kolor platformy), reakcje – po."""
    tpl = spec.get("template") if spec.get("template") in TEMPLATES else DEFAULT_TEMPLATE
    dur = TEMPLATES[tpl].dur
    tc = click_time(spec, dur)
    t = {"button": tc - 0.05, "button_minimal": tc - 0.15, "card": tc - 0.05, "avatar_follow": tc - 0.05,
         "combo": tc + 0.9, "comment": tc + 1.6}.get(tpl, tc + 0.9)
    return min(t, dur - OUTRO_S - 0.01)


def thumbnail(spec: dict, w: int, h: int, t: float | None = None, bg: QColor | None = None) -> QImage:
    """Miniatura do panelu biblioteki: klatka tuż po kliknięciu (albo w chwili ``t``) wpisana w ``w``×``h``."""
    tpl = spec.get("template") if spec.get("template") in TEMPLATES else DEFAULT_TEMPLATE
    T = TEMPLATES[tpl]
    dur = T.dur
    if t is None:
        t = still_time(spec)
    W, H = T.size
    m = margin(tpl) * 0.35
    s = min(w / (W + 2 * m), h / (H + 2 * m))
    img, mx, my = render_frame(spec, t, dur, max(1, int(W * s)), max(1, int(H * s)), _THUMB_AVATARS)
    out = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(bg if bg is not None else QColor(0, 0, 0, 0))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(QPointF((w - W * s) / 2 - mx, (h - H * s) / 2 - my), img)
    p.end()
    return out
