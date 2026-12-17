"""Extract translatable text blocks from a PDF into compact JSON chunks.

Usage: uv run scripts/extract.py input.pdf workdir [--chunk-chars 6000]

Writes:
  workdir/blocks.json        full block metadata (bbox, font size, ...) used by apply.py
  workdir/chunks/NNN.json    {id: "italian text with <b>/<i> tags"} for the translator
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import labels  # noqa: E402

BOLD, ITALIC, SERIF = 16, 2, 4


SANS = re.compile(r"calibri|carlito|arial|helvet|verdana|tahoma|segoe|sans|roboto|lato|open|gothic|myriad|futura|ubuntu", re.I)
SERIF_NAMES = re.compile(r"serif|times|georgia|cambria|garamond|palatino|book|minion|roman|charter|baskerville|caslon", re.I)


def is_serif(span):
    """Decide from the font name; the PDF's serif flag is unreliable (it is set on Calibri in some files)."""
    name = span["font"]
    if SERIF_NAMES.search(name) and not re.search(r"sans", name, re.I):
        return True
    if SANS.search(name):
        return False
    return bool(span["flags"] & SERIF)


def unspace(chars, size):
    """Text of a span; letter-spaced text ("C A P I T O L O  1") is closed up into words. A space that is
    only letter spacing touches the next character, while a real word space leaves a gap after it."""
    text = "".join(c["c"] for c in chars)
    words = text.split()
    if len(words) < 6 or sum(len(w) == 1 and w.isalpha() for w in words) < 0.8 * len(words):  # not ") / Stadio A ("
        return text
    return "".join(c["c"] for i, c in enumerate(chars)
                   if not (c["c"] == " " and i + 1 < len(chars) and chars[i + 1]["bbox"][0] - c["bbox"][2] < 0.2 * size))


def text_dict(page, clip=None):
    """page.get_text("dict"), with letter-spaced spans closed up (built from "rawdict", which has character boxes)."""
    d = page.get_text("rawdict", clip=clip)
    for blk in d["blocks"]:
        for line in blk.get("lines", []):
            for s in line["spans"]:
                s["text"] = unspace(s.pop("chars"), s["size"])
    return d


def table_cells(page):
    """Ruled tables: their areas, and one text block per cell. PyMuPDF's own blocks can run a line across
    several cells, which scrambles the cells' text."""
    try:
        tables = page.find_tables().tables
    except Exception:  # table detection is a heuristic: never let it stop the extraction
        return [], []
    areas, cells = [], []
    for ti, t in enumerate(tables):
        areas.append(pymupdf.Rect(t.bbox))
        rects = sorted((pymupdf.Rect(c) for c in t.cells if c), key=lambda r: (round(r.y0), r.x0))  # row by row
        for ci, r in enumerate(rects):
            lines = [l for b in text_dict(page, r)["blocks"] if b["type"] == 0 for l in b["lines"]]
            if lines:
                cells.append({"number": f"t{ti}c{ci}", "lines": lines, "box": [round(v, 1) for v in r]})
    return areas, cells


def in_areas(bbox, areas):
    x, y = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    return any(a.x0 <= x <= a.x1 and a.y0 <= y <= a.y1 for a in areas)


LIGATURES = str.maketrans({"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})


def span_html(span, sup=False):
    text = html.escape(span["text"].translate(LIGATURES))
    if not text.strip():
        return text
    if sup:
        return f"<sup>{text}</sup>"
    if span["flags"] & ITALIC:
        text = f"<i>{text}</i>"
    if span["flags"] & BOLD or "bold" in span["font"].lower():
        text = f"<b>{text}</b>"
    return text


def is_bullet(span, followed_by_text):
    text = span["text"].strip()
    if text[:1] in "([{\"'“‘«":  # an opening bracket or quote before a style change, not a bullet: "(<i>firm</i>)"
        return False
    return bool(text) and (not re.search(r"[^\W_]", text) or (text == "o" and followed_by_text))


def strip_bullets(block):
    """Drop leading bullet spans/lines so they stay untouched. Returns the bbox of the remaining text.
    Sets block["bullet"] when a bullet was removed."""
    kept, leading = [], True
    for line in block["lines"]:
        spans = list(line["spans"])
        if leading:
            while spans:
                rest = any(s["text"].strip() for s in spans[1:])
                if spans[0]["text"].strip() and not is_bullet(spans[0], rest):
                    break
                spans.pop(0)
                block["bullet"] = True
        line["spans"][:] = spans
        text_spans = [s for s in spans if s["text"].strip()]
        if text_spans:
            leading = False
            kept += text_spans
    if not kept:
        return None
    return [min(s["bbox"][0] for s in kept), min(s["bbox"][1] for s in kept),
            max(s["bbox"][2] for s in kept), max(s["bbox"][3] for s in kept)]


def is_sup(span, line_spans, ref):
    """Superscript flag, or a clearly smaller span sitting above the baseline of its line (footnote markers)."""
    if span["flags"] & 1:
        return True
    base = max(line_spans, key=lambda s: s["size"])["origin"][1]
    return span["size"] < 0.78 * ref and span["origin"][1] < base - 0.15 * ref and span["text"].strip().isalnum()


def block_html(block):
    lines = []
    sizes = [(s["size"], len(s["text"])) for l in block["lines"] for s in l["spans"] if s["text"].strip()]
    ref = max(sizes, key=lambda t: t[1])[0] if sizes else 10
    for line in block["lines"]:
        spans = [s for s in line["spans"] if s["text"].strip()] or line["spans"]
        lines.append("".join(span_html(s, is_sup(s, spans, ref)) for s in line["spans"]).strip())
    text = " ".join(lines)
    text = re.sub(r"(\w)- (\w)", r"\1\2", text)  # dehyphenate line breaks
    text = re.sub(r"</b>(\s*)<b>|</i>(\s*)<i>", lambda m: m.group(1) or m.group(2) or "", text)  # keep source spacing
    text = re.sub(r"</sup><sup>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def join_baseline(block):
    """PyMuPDF sometimes emits one visual line as several lines (e.g. a bullet glyph apart from its text)."""
    lines = []
    for line in sorted(block["lines"], key=lambda l: (l["spans"][0]["origin"][1], l["bbox"][0])):
        size = max(s["size"] for s in line["spans"])
        # a bullet glyph in another font can sit up to ~1.6pt off its text's baseline; lines are ~1.1 x size apart
        if lines and abs(lines[-1]["spans"][0]["origin"][1] - line["spans"][0]["origin"][1]) < max(1.5, 0.2 * size):
            # left to right: a bullet set in another font can sit a little lower and sort after its text
            lines[-1]["spans"] = sorted(lines[-1]["spans"] + line["spans"], key=lambda s: s["bbox"][0])
            lines[-1]["bbox"] = tuple(map(min, lines[-1]["bbox"][:2], line["bbox"][:2])) + tuple(
                map(max, lines[-1]["bbox"][2:], line["bbox"][2:]))
        else:
            lines.append(dict(line, spans=list(line["spans"])))
    block["lines"] = lines
    return block


def first_word_width(line, size):
    text = "".join(sp["text"] for sp in line["spans"]).split()
    return 0.52 * size * len(text[0]) if text else 0


def forced_break(line, nxt, right, images):
    """True if the line stops early although the next line's first word would still have fitted
    (a deliberate line break, such as a title above its description) rather than a wrap around an image."""
    sp = [x for x in line["spans"] if x["text"].strip()]
    if not sp:
        return False
    x1, size = max(x["bbox"][2] for x in sp), max(x["size"] for x in sp)
    limit = right
    for r in images:
        if r.y0 < line["bbox"][3] and r.y1 > line["bbox"][1] and line["bbox"][0] + 5 < r.x0 < limit:
            limit = r.x0 - 4
    centered = abs((line["bbox"][0] + line["bbox"][2]) / 2 - (nxt["bbox"][0] + nxt["bbox"][2]) / 2) < 3 \
        and abs(line["bbox"][0] - nxt["bbox"][0]) > 3
    return not centered and x1 + size * 0.3 + first_word_width(nxt, size) < limit - 2


def split_paragraphs(block, images=()):
    """Split a block at blank lines, bullets, forced line breaks, or where the baseline pitch jumps."""
    join_baseline(block)
    right = max((sp["bbox"][2] for l in block["lines"] for sp in l["spans"] if sp["text"].strip()), default=0)
    groups, prev_y, after_blank, prev_line = [], None, False, None
    for line in block["lines"]:
        spans = line["spans"]
        if not any(sp["text"].strip() for sp in spans):
            after_blank = True
            continue
        y = spans[0]["origin"][1]
        size = max(sp["size"] for sp in spans)
        first = next(sp for sp in spans if sp["text"].strip())
        starts_bullet = is_bullet(first, len([sp for sp in spans if sp["text"].strip()]) > 1)
        if (prev_y is None or after_blank or starts_bullet or y - prev_y > 1.7 * size
                or forced_break(prev_line, line, right, images)):
            groups.append([])
        groups[-1].append(line)
        prev_y, after_blank, prev_line = y, False, line
    return [{"lines": g, "number": f"{block['number']}_{i}", "box": block.get("box")} for i, g in enumerate(groups)]


def line_slots(block):
    """Geometry of each remaining text line: where the translator may place English text."""
    slots = []
    for line in block["lines"]:
        sp = [x for x in line["spans"] if x["text"].strip()]
        if sp:
            slots.append({"x0": round(min(x["bbox"][0] for x in sp), 1), "x1": round(max(x["bbox"][2] for x in sp), 1),
                          "y0": round(min(x["bbox"][1] for x in sp), 1), "y1": round(max(x["bbox"][3] for x in sp), 1),
                          "base": round(sp[0]["origin"][1], 1)})
    return slots


SENTENCE_END = re.compile(r"[.!?:;)\"”»]\s*$")


def merge_fragments(blocks):
    """Join consecutive blocks that are one sentence split by the PDF (typically text wrapped around an image)."""
    out = []
    for b in blocks:
        prev = out[-1] if out else None
        if (prev and prev["page"] == b["page"] and prev.get("box") == b.get("box")  # never across table cells
                and abs(prev["size"] - b["size"]) < 0.6 and not b["bullet"]
                and abs(prev["lines"][0]["x0"] - b["lines"][0]["x0"]) < 8):
            plain_prev = re.sub(r"<[^>]+>", "", prev["src"])
            plain_next = re.sub(r"<[^>]+>", "", b["src"]).lstrip()
            gap = b["lines"][0]["y0"] - prev["lines"][-1]["y1"]
            if (not SENTENCE_END.search(plain_prev) and plain_next[:1].islower()
                    and -2 <= gap < 1.2 * b["size"]):
                prev["src"] = re.sub(r"(\w)- (\w)", r"\1\2", prev["src"] + " " + b["src"])
                prev["lines"] += b["lines"]
                prev["merged"] = prev.get("merged", 1) + 1
                continue
        out.append(b)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("workdir")
    ap.add_argument("--chunk-chars", type=int, default=6000)
    ap.add_argument("--labels", action="store_true", help="also OCR text inside images (needs tesseract)")
    args = ap.parse_args()

    work = Path(args.workdir)
    (work / "chunks").mkdir(parents=True, exist_ok=True)
    for old in (work / "chunks").glob("*.json"):
        old.unlink()  # a re-extraction may produce fewer chunks
    doc = pymupdf.open(args.pdf)
    blocks = []
    picture_text = labels.detect_all(doc) if args.labels else {}
    for pno, page in enumerate(doc):
        page_blocks = []
        images = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        areas, cells = table_cells(page)
        raw = []
        for blk in text_dict(page)["blocks"]:
            if blk["type"] == 0:
                blk["lines"] = [l for l in blk["lines"] if not in_areas(l["bbox"], areas)]  # table text comes from cells
                if blk["lines"]:
                    raw += split_paragraphs(blk, images)
        raw += [x for cell in cells for x in split_paragraphs(cell, images)]
        for b in raw:
            if any(l["dir"] != (1.0, 0.0) for l in b["lines"]):
                continue  # skip rotated text
            bbox = strip_bullets(b)
            if bbox is None:
                continue
            src = block_html(b)
            if not re.search(r"[^\W\d_]{2,}", re.sub(r"<[^>]+>", "", src)):
                continue  # page numbers, bullets, lone symbols
            spans = [s for l in b["lines"] for s in l["spans"] if s["text"].strip()]
            main_span = max(spans, key=lambda s: len(s["text"]))
            page_blocks.append({
                "id": f"p{pno}_b{b['number']}",
                "page": pno,
                "bbox": bbox,
                "lines": line_slots(b),
                "bullet": bool(b.get("bullet")),
                "size": round(main_span["size"], 1),
                "color": f"#{main_span['color']:06x}",
                "serif": is_serif(main_span),
                "src": src,
                **({"box": b["box"]} if b.get("box") else {}),  # table cell: the typesetter stays inside it
            })
        blocks += merge_fragments(page_blocks)
        blocks += picture_text.get(pno, [])
    (work / "blocks.json").write_text(json.dumps(blocks, ensure_ascii=False, indent=1))

    chunk, size, n = {}, 0, 0
    for blk in blocks:
        chunk[blk["id"]] = blk["src"]
        size += len(blk["src"])
        if size >= args.chunk_chars:
            (work / "chunks" / f"{n:03d}.json").write_text(json.dumps(chunk, ensure_ascii=False))
            chunk, size, n = {}, 0, n + 1
    if chunk:
        (work / "chunks" / f"{n:03d}.json").write_text(json.dumps(chunk, ensure_ascii=False))
        n += 1
    print(f"{len(doc)} pages, {len(blocks)} blocks, {n} chunks -> {work}")


if __name__ == "__main__":
    main()
