"""Napisy z wieloma obrysami, gradientem, wyróżnieniami [w nawiasach] i tłem."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPainterPath, QPen

from studio_hd.canvas.items.base import BaseItem
from studio_hd.canvas.items.shape import make_brush
from studio_hd.core.paint import is_gradient, paint_brush, preset_spec

ALIGNS = {"left": "Do lewej", "center": "Środek", "right": "Do prawej"}
TEXT_FILL_TYPES = {"solid": "Kolor", "linear": "Gradient"}

TEXT_DEFAULTS = {
    "text": "TWÓJ TEKST",
    "font_family": "Impact",
    "font_size": 96,
    "weight": 700,
    "italic": False,
    "underline": False,
    "uppercase": False,
    "letter_spacing": 0.0,
    "line_height": 1.05,
    "align": "left",
    "fill_type": "solid",
    "color": "#ffffff",
    "color_grad": None,
    "color2": "#ffd400",
    "grad_angle": 90,
    "highlight_color": "#ffd400",
    "highlight_color_grad": None,
    "outline1_width": 0.0,
    "outline1_color": "#000000",
    "outline1_color_grad": None,
    "outline2_width": 0.0,
    "outline2_color": "#ff2d55",
    "outline2_color_grad": None,
    "outline3_width": 0.0,
    "outline3_color": "#ffffff",
    "outline3_color_grad": None,
    "bg": False,
    "bg_color": "#000000",
    "bg_color_grad": None,
    "bg_opacity": 85,
    "bg_padding": 18.0,
    "bg_radius": 10.0,
    "box_width": 0.0,  # 0 = bez zawijania
}

STYLE_KEYS = [k for k in TEXT_DEFAULTS if k not in ("text", "box_width")] + [
    "shadow", "shadow_color", "shadow_color_grad", "shadow_opacity", "shadow_dx", "shadow_dy", "shadow_blur",
    "glow", "glow_color", "glow_color_grad", "glow_size", "glow_opacity"]

# gradienty stylu – brak klucza w stylu oznacza kolor jednolity
STYLE_GRAD_KEYS = [k for k in STYLE_KEYS if k.endswith("_grad")]

BUILTIN_TEXT_STYLES = {
    "YouTube klasyk": dict(font_family="Impact", color="#ffffff", outline1_width=7, outline1_color="#000000",
                           shadow=True, shadow_dx=6, shadow_dy=8, shadow_blur=10, fill_type="solid", bg=False,
                           outline2_width=0, glow=False, highlight_color="#ffd400"),
    "Żółty krzyk": dict(font_family="Impact", color="#ffe600", outline1_width=6, outline1_color="#000000",
                        outline2_width=6, outline2_color="#ff2d2d", shadow=True, fill_type="solid", bg=False,
                        glow=False, highlight_color="#ffffff"),
    "Neon": dict(font_family="Arial Black", color="#e9fbff", outline1_width=3, outline1_color="#00e5ff",
                 outline2_width=0, glow=True, glow_color="#00e5ff", glow_size=18, shadow=False, bg=False,
                 fill_type="solid", highlight_color="#ff4fd8"),
    "Minimal": dict(font_family="Segoe UI", weight=700, color="#ffffff", outline1_width=0, outline2_width=0,
                    shadow=True, shadow_blur=18, shadow_dx=0, shadow_dy=4, shadow_opacity=55, glow=False,
                    bg=False, fill_type="solid", highlight_color="#7c5cff"),
    "Ramka": dict(font_family="Arial Black", color="#111111", bg=True, bg_color="#ffd400", bg_opacity=100,
                  outline1_width=0, outline2_width=0, shadow=False, glow=False, fill_type="solid",
                  highlight_color="#e1001a"),
    "Gradient ogień": dict(font_family="Impact", fill_type="linear", color="#ffe259", color2="#ff4e00",
                           grad_angle=90, outline1_width=5, outline1_color="#2b0000", shadow=True, glow=False,
                           bg=False, highlight_color="#ffffff"),
    "Tęcza": dict(font_family="Impact", fill_type="solid", color="#ff1e1e", color_grad=preset_spec("Tęcza"),
                  outline1_width=5, outline1_color="#ffffff", outline2_width=5, outline2_color="#111111",
                  shadow=True, glow=False, bg=False, highlight_color="#ffffff"),
    "Holo naklejka": dict(font_family="Arial Black", fill_type="solid", color="#ffffff", outline1_width=8,
                          outline1_color="#ff9de2", outline1_color_grad=preset_spec("Tęcza wokół"),
                          outline2_width=4, outline2_color="#111111", shadow=True, glow=False, bg=False,
                          highlight_color="#ffd400"),
}


@dataclass
class Run:
    text: str
    highlight: bool
    x: float
    baseline: float
    width: float


@dataclass
class TextLayout:
    runs: list[Run]
    w: float
    h: float
    font: QFont
    pad_x: float
    pad_y: float


def make_font(p: dict) -> QFont:
    f = QFont(p["font_family"])
    f.setPixelSize(max(4, int(round(p["font_size"]))))
    f.setWeight(QFont.Weight(int(max(100, min(900, p["weight"])))))
    f.setItalic(bool(p["italic"]))
    if p["letter_spacing"]:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, float(p["letter_spacing"]))
    f.setKerning(True)
    return f


def _tokens(paragraph: str) -> list[tuple[str, bool]]:
    """Dzieli akapit na słowa z flagą wyróżnienia ([...])."""
    words: list[tuple[str, bool]] = []
    hl = False
    cur = ""
    cur_hl = False
    for ch in paragraph:
        if ch == "[" and not hl:
            if cur:
                words.append((cur, cur_hl))
                cur = ""
            hl = True
            continue
        if ch == "]" and hl:
            if cur:
                words.append((cur, cur_hl))
                cur = ""
            hl = False
            continue
        if ch == " ":
            if cur:
                words.append((cur, cur_hl))
                cur = ""
            words.append((" ", hl))
            continue
        if not cur:
            cur_hl = hl
        cur += ch
    if cur:
        words.append((cur, cur_hl))
    return words


def outline_total(p: dict) -> float:
    return float(p["outline1_width"]) + float(p["outline2_width"]) + float(p["outline3_width"])


def layout_text(p: dict) -> TextLayout:
    font = make_font(p)
    fm = QFontMetricsF(font)
    text = p["text"] or " "
    if p["uppercase"]:
        text = text.upper()
    wrap = float(p["box_width"] or 0)
    lines: list[list[tuple[str, bool]]] = []
    for para in text.split("\n"):
        toks = _tokens(para)
        if wrap <= 0:
            lines.append(toks)
            continue
        line: list[tuple[str, bool]] = []
        for tok in toks:
            trial = "".join(t for t, _ in line) + tok[0]
            if line and tok[0] != " " and fm.horizontalAdvance(trial.rstrip()) > wrap:
                while line and line[-1][0] == " ":
                    line.pop()
                lines.append(line)
                line = [] if tok[0] == " " else [tok]
            else:
                if tok[0] == " " and not line:
                    continue
                line.append(tok)
        lines.append(line)

    # łączenie słów w ciągi o tym samym wyróżnieniu
    merged: list[list[tuple[str, bool]]] = []
    for line in lines:
        runs: list[tuple[str, bool]] = []
        for t, hl in line:
            if runs and runs[-1][1] == hl:
                runs[-1] = (runs[-1][0] + t, hl)
            else:
                runs.append((t, hl))
        merged.append(runs)

    widths = [fm.horizontalAdvance("".join(t for t, _ in ln)) for ln in merged]
    inner_w = wrap if wrap > 0 else max(widths + [1.0])
    o = outline_total(p)
    bgp = float(p["bg_padding"]) if p["bg"] else 0.0
    pad_x = o + bgp + 2
    pad_y = o + bgp * 0.7 + 2
    lh = fm.height() * float(p["line_height"])
    n = max(1, len(merged))
    h = (n - 1) * lh + fm.height() + 2 * pad_y
    w = inner_w + 2 * pad_x
    runs_out: list[Run] = []
    for i, (ln, lw) in enumerate(zip(merged, widths)):
        if p["align"] == "center":
            x = pad_x + (inner_w - lw) / 2
        elif p["align"] == "right":
            x = pad_x + inner_w - lw
        else:
            x = pad_x
        base = pad_y + i * lh + fm.ascent()
        for t, hl in ln:
            rw = fm.horizontalAdvance(t)
            runs_out.append(Run(t, hl, x, base, rw))
            x += rw
    return TextLayout(runs_out, w, h, font, pad_x, pad_y)


class TextItem(BaseItem):
    TYPE = "text"
    LABEL = "Tekst"
    DEFAULTS = TEXT_DEFAULTS

    def __init__(self, props=None, w=10, h=10, uid=None):
        super().__init__(props, w, h, uid)
        self._layout: TextLayout | None = None
        self.relayout(anchor=False)

    def display_name(self) -> str:
        if self.props.get("name"):
            return self.props["name"]
        t = self.props["text"].replace("\n", " ").replace("[", "").replace("]", "")
        return (t[:22] + "…") if len(t) > 22 else (t or self.LABEL)

    def main_color_key(self) -> str | None:
        return "color"

    def _anchor_fx(self) -> float:
        return {"left": 0.0, "center": 0.5, "right": 1.0}.get(self.props["align"], 0.0)

    def relayout(self, anchor: bool = True, fx: float | None = None, fy: float = 0.0) -> None:
        self._layout = layout_text(self.props)
        if anchor:
            self.set_size_anchored(self._layout.w, self._layout.h, self._anchor_fx() if fx is None else fx, fy)
        else:
            self._set_size_raw(self._layout.w, self._layout.h)
            self.setTransformOriginPoint(self._w / 2, self._h / 2)

    def on_prop_changed(self, key: str) -> None:
        if key == "*":
            self.relayout(anchor=False)
        else:
            self.relayout(anchor=True)

    def scale_props(self, s: float) -> None:
        super().scale_props(s)
        p = self.props
        for k in ("font_size", "outline1_width", "outline2_width", "outline3_width", "letter_spacing",
                  "bg_padding", "bg_radius", "box_width"):
            p[k] = float(p[k]) * s

    def scale_uniform(self, s: float) -> None:
        self.scale_props(s)
        self.relayout(anchor=False)

    def on_resize(self, sx, sy, handle, ax, ay) -> None:
        if handle in ("l", "r"):
            lay = self._layout or layout_text(self.props)
            new_inner = max(30.0, self._w * sx - 2 * lay.pad_x)
            self.props["box_width"] = new_inner
            self.relayout(anchor=True, fx=ax, fy=0.0)
            return
        if handle in ("t", "b"):
            s = sy
        else:
            s = sx if abs(sx - 1) > abs(sy - 1) else sy
        s = max(0.05, s)
        self.scale_props(s)
        self._layout = layout_text(self.props)
        self.set_size_anchored(self._layout.w, self._layout.h, ax, ay)

    def fit_into(self, max_w: float, max_h: float, min_size: float = 12) -> None:
        """Zawija tekst do szerokości i zmniejsza czcionkę, aż zmieści się w ramce."""
        p = self.props
        for _ in range(60):
            lay = layout_text(p)
            if lay.w <= max_w + 0.5 and lay.h <= max_h + 0.5:
                break
            if p["font_size"] <= min_size:
                break
            p["box_width"] = max(20.0, max_w - 2 * lay.pad_x)
            lay = layout_text(p)
            if lay.w <= max_w + 0.5 and lay.h <= max_h + 0.5:
                break
            factor = 0.93
            for k in ("font_size", "outline1_width", "outline2_width", "outline3_width", "letter_spacing",
                      "bg_padding", "bg_radius"):
                p[k] = float(p[k]) * factor
        self.relayout(anchor=False)

    def text_path(self) -> tuple[QPainterPath, QPainterPath, list[Run]]:
        lay = self._layout or layout_text(self.props)
        normal = QPainterPath()
        hl = QPainterPath()
        for r in lay.runs:
            if not r.text.strip():
                continue
            (hl if r.highlight else normal).addText(r.x, r.baseline, lay.font, r.text)
        return normal, hl, lay.runs

    def paint_content(self, painter: QPainter) -> None:
        p = self.props
        lay = self._layout or layout_text(p)
        if p["bg"]:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(paint_brush(self.local_rect(), p["bg_color"], p.get("bg_color_grad"), p["bg_opacity"]))
            o = outline_total(p)
            painter.drawRoundedRect(QRectF(o, o, self._w - 2 * o, self._h - 2 * o), p["bg_radius"], p["bg_radius"])
        normal, hl, runs = self.text_path()
        full = QPainterPath(normal)
        full.addPath(hl)
        # obrysy: od najbardziej zewnętrznego
        o1, o2, o3 = float(p["outline1_width"]), float(p["outline2_width"]), float(p["outline3_width"])
        layers = []
        if o3 > 0:
            layers.append((o1 + o2 + o3, "outline3_color"))
        if o2 > 0:
            layers.append((o1 + o2, "outline2_color"))
        if o1 > 0:
            layers.append((o1, "outline1_color"))
        area = self.local_rect()
        for width, key in layers:
            pen = QPen(paint_brush(area, p[key], p.get(key + "_grad")), width * 2)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.strokePath(full, pen)
        text_rect = QRectF(lay.pad_x, lay.pad_y, self._w - 2 * lay.pad_x, self._h - 2 * lay.pad_y)
        if is_gradient(p.get("color_grad")):
            fill = paint_brush(text_rect, p["color"], p["color_grad"])
        else:
            fill = make_brush(text_rect, p["fill_type"], p["color"], p["color2"], p["grad_angle"])
        hl_fill = paint_brush(text_rect, p["highlight_color"], p.get("highlight_color_grad"))
        painter.fillPath(normal, fill)
        painter.fillPath(hl, hl_fill)
        if p["underline"]:
            fm = QFontMetricsF(lay.font)
            th = max(1.5, p["font_size"] * 0.06)
            for r in runs:
                if r.text.strip():
                    painter.fillRect(QRectF(r.x, r.baseline + fm.underlinePos(), r.width, th),
                                     hl_fill if r.highlight else fill)
