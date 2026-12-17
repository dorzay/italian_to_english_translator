"""Flow styled English words into the original line slots of a paragraph.

Fonts are bundled in fonts/ (PT Serif and Carlito, both OFL) because the source documents use PT Serif and
Calibri; measuring words with the real font keeps line breaks honest.
"""
import html
import re
from functools import lru_cache
from pathlib import Path

import pymupdf

FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"
FAMILIES = {True: "PT_Serif-Web-{}", False: "Carlito-{}"}
STYLE_NAMES = ["Regular", "Bold", "Italic", "BoldItalic"]  # index = bold + 2 * italic
TOKEN = re.compile(r"(<\/?(?:b|i|sup)>)|([^<\s]+)")
SUP_SCALE, SUP_RAISE = 0.65, 0.35
MIN_SCALE = 0.7


@lru_cache(maxsize=None)
def font(serif, style):
    return pymupdf.Font(fontfile=str(FONT_DIR / (FAMILIES[serif].format(STYLE_NAMES[style]) + ".ttf")))


@lru_cache(maxsize=None)
def fallbacks():
    return [pymupdf.Font(n) for n in ("symb", "zadb", "helv")]


def pick(ch, main):
    """The main font if it has the glyph, else the first fallback that does (symbols, check marks, ...)."""
    if main.has_glyph(ord(ch)):
        return main
    return next((f for f in fallbacks() if f.has_glyph(ord(ch))), main)


def parse(html_text):
    """'a <b>b</b>, c' -> [[('a', 0)], [('b', 1), (',', 0)], [('c', 0)]].

    A word is a list of (text, style) pieces, so punctuation right after a closing tag stays attached.
    Style bits: 1 = bold, 2 = italic, 4 = superscript.
    """
    text = html.unescape(html_text.replace("&lt;", "\x01").replace("&gt;", "\x02"))
    bold = ital = sup = 0
    words, end, broke = [], -1, False  # broke: whitespace seen since the last word
    for m in TOKEN.finditer(text):
        if m.start() != end:
            broke = True
        end = m.end()
        tag, word = m.groups()
        if tag:
            on = not tag.startswith("</")
            name = tag.strip("<>/")
            if name == "b":
                bold = int(on)
            elif name == "i":
                ital = int(on)
            else:
                sup = int(on)
            continue
        piece = (word.replace("\x01", "<").replace("\x02", ">"), bold + 2 * ital + 4 * sup)
        if words and not broke:
            words[-1].append(piece)
        else:
            words.append([piece])
        broke = False
    return words


def segments(word, serif, style):
    """Split a word into (text, Font) runs, using a symbol font for characters the main font lacks."""
    main, runs = font(serif, style & 3), []
    for ch in word:
        f = pick(ch, main)
        if runs and runs[-1][1] is f:
            runs[-1][0] += ch
        else:
            runs.append([ch, f])
    return runs


def piece_size(size, st):
    return size * SUP_SCALE if st & 4 else size


def width(word, serif, size):
    return sum(f.text_length(t, fontsize=piece_size(size, st)) for text, st in word for t, f in segments(text, serif, st))


def layout(words, widths, serif, size):
    """Greedy fill. Returns lines = [[(word, x_offset)]]; the line count may exceed len(widths)."""
    space = font(serif, 0).text_length(" ", fontsize=size)
    lines, cur, x, i = [], [], 0.0, 0
    for w in words:
        ww = width(w, serif, size)
        cap = widths[min(i, len(widths) - 1)]
        if cur and x + space + ww > cap:
            lines.append(cur)
            cur, x, i = [], 0.0, i + 1
            cap = widths[min(i, len(widths) - 1)]
        if cur:
            x += space
        cur.append((w, x))
        x += ww
    if cur:
        lines.append(cur)
    return lines


def fit(words, widths, serif, size, spill=0):
    """Choose a scale and layout. Preference order: keep the slots' line count with at most a 10% shrink; wrap onto up
    to `spill` extra lines at full size (room below); shrink further (down to MIN_SCALE) to keep the line count."""
    n = len(widths)
    for scale in (1.0, 0.97, 0.94, 0.91):
        lines = layout(words, widths, serif, size * scale)
        if len(lines) <= n:
            return lines, scale
    lines = layout(words, widths, serif, size)
    if spill and len(lines) <= n + spill:
        return lines, 1.0
    scale = 0.88
    while True:
        lines = layout(words, widths, serif, size * scale)
        if len(lines) <= n or scale <= MIN_SCALE:
            break
        scale = round(scale - 0.03, 2)
    if len(lines) > n + spill:  # it would run into the text below: a smaller font is the lesser evil
        for last in (0.67, 0.64, 0.61):
            smaller = layout(words, widths, serif, size * last)
            if len(smaller) <= n:
                return smaller, last
    return lines, scale


def line_width(line, serif, size):
    last, x = line[-1]
    return x + width(last, serif, size)


def draw(page, writers, lines, slots, serif, size, color, pitch, align="left"):
    """Write laid-out lines at each slot's baseline; extra lines continue below at the usual pitch."""
    if color not in writers:
        writers[color] = pymupdf.TextWriter(page.rect, color=_rgb(color))
    writer = writers[color]
    for n, line in enumerate(lines):
        if n < len(slots):
            x0, base = slots[n]["x0"], slots[n]["base"]
        else:
            x0, base = slots[-1]["x0"], slots[-1]["base"] + pitch * (n - len(slots) + 1)
        if align == "center" and n < len(slots):
            lw = line_width(line, serif, size)
            x0 = (slots[n]["x0"] + slots[n]["x1"] - lw) / 2
        elif align == "right" and len(slots) == 1:
            x0 = slots[0]["x1"] - line_width(line, serif, size)
        for w, dx in line:
            x = x0 + dx
            for piece, st in w:
                fs = piece_size(size, st)
                for text, f in segments(piece, serif, st):
                    writer.append((x, base - (SUP_RAISE * size if st & 4 else 0)), text, font=f, fontsize=fs)
                    x += f.text_length(text, fontsize=fs)


def _rgb(hexcolor):
    h = hexcolor.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
