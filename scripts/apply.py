"""Write translated text back into the PDF, leaving images and graphics untouched.

Usage: uv run scripts/apply.py input.pdf workdir output.pdf [--bilingual]

Reads workdir/blocks.json and workdir/out/*.json ({id: english text}).
Blocks missing a translation are left as the original Italian.
"""
import argparse
import json
import statistics
import sys
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import typeset  # noqa: E402



def alignment(block, page_left, page_right, page_width):
    """Single-line blocks keep their centred / right-aligned placement."""
    if len(block["lines"]) != 1:
        return "left"
    sl = block["lines"][0]
    if block.get("box"):  # table cell: judge against the cell, not the page
        x0, _, x1, _ = block["box"]
        left_pad, right_pad = sl["x0"] - x0, x1 - sl["x1"]
        if abs(left_pad - right_pad) < 4 and left_pad > 6:
            return "center"
        return "right" if right_pad < left_pad - 6 else "left"
    narrow = sl["x1"] - sl["x0"] < 0.75 * (page_right - page_left)  # a full-width line only looks centred
    if narrow and abs((sl["x0"] + sl["x1"]) / 2 - page_width / 2) < 6 and sl["x0"] > 30:
        return "center"
    if sl["x0"] > 0.45 * page_width and abs(sl["x1"] - page_right) < 4:
        return "right"
    return "left"


def room_below(block, slots, siblings, images, page_height):
    """Free vertical space under the paragraph: distance to the next text line or image that overlaps it sideways."""
    x0, x1 = min(sl["x0"] for sl in slots), max(sl["x1"] for sl in slots)
    bottom = slots[-1]["y1"]
    limit = min(page_height - 45, block["box"][3] - 1) if block.get("box") else page_height - 45
    for o in siblings:
        if o is block:
            continue
        for ol in o["lines"]:
            if ol["y0"] >= bottom - 1 and ol["x0"] < x1 and ol["x1"] > x0:
                limit = min(limit, ol["y0"])
    for r in images:
        if r.y1 > bottom and r.y0 >= bottom - 1 and r.x0 < x1 and r.x1 > x0:
            limit = min(limit, r.y0)
    return max(0.0, limit - bottom - 2)


def slot_widths(block, siblings, images, page_right):
    """Usable width of each line slot: up to the paragraph's right edge, stopping short of images and neighbours.

    A one-line paragraph may use the page's text column (page_right) because its own width says nothing about
    how much room there is."""
    right = max(sl["x1"] for sl in block["lines"])
    if block.get("box"):  # table cell: its whole width, never beyond it
        right = block["box"][2] - 3
    elif len(block["lines"]) == 1:
        right = max(right, page_right)
    others = [sl for o in siblings if o is not block for sl in o["lines"]]
    widths = []
    for sl in block["lines"]:
        limit = right
        for r in images:
            if r.y0 < sl["y1"] and r.y1 > sl["y0"] and sl["x0"] + 5 < r.x0 < limit:
                limit = r.x0 - 4
        for o in others:
            if o["y0"] < sl["y1"] - 1 and o["y1"] > sl["y0"] + 1 and sl["x0"] + 5 < o["x0"] < limit:
                limit = o["x0"] - 3
        widths.append(max(limit - sl["x0"], sl["x1"] - sl["x0"]))
    return widths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("workdir")
    ap.add_argument("output")
    ap.add_argument("--bilingual", action="store_true",
                    help="append the original page after each translated page")
    args = ap.parse_args()

    work = Path(args.workdir)
    blocks = json.loads((work / "blocks.json").read_text())
    en = {}
    for f in sorted((work / "out").glob("*.json")):
        en.update(json.loads(f.read_text()))
    def same(a, b):
        return "".join(ch for ch in a.lower() if ch.isalnum()) == "".join(ch for ch in b.lower() if ch.isalnum())

    # figure labels the translation left unchanged were already English (or a name): do not repaint them
    todo = [b for b in blocks if b["id"] in en and not (b.get("kind") == "label" and same(b["src"], en[b["id"]]))]
    print(f"{len(todo)}/{len(blocks)} blocks translated")

    src = pymupdf.open(args.pdf)
    doc = pymupdf.open(args.pdf)
    problems = []
    stats = {}  # block id -> fit scale (negative = needs more lines than the original had)
    for pno, page in enumerate(doc):
        mine = [b for b in todo if b["page"] == pno]
        for b in mine:
            if b.get("kind") == "label":
                continue  # figure labels are covered, not redacted
            for sl in b["lines"]:
                page.add_redact_annot(pymupdf.Rect(sl["x0"] - 1, sl["y0"] - 0.5, sl["x1"] + 1, sl["y1"] + 0.5), fill=False)
        # keep images and vector graphics, remove only the text
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        images = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        # vertical rules (table borders) also stop text
        images += [d["rect"] for d in page.get_drawings() if d["rect"].width < 2.5 and d["rect"].height > 8]
        page_left = min((sl["x0"] for b in mine for sl in b["lines"]), default=0)
        page_right = max((sl["x1"] for b in mine for sl in b["lines"]), default=page.rect.width)
        writers = {}
        for b in mine:
            slots = b["lines"]
            if b.get("kind") == "label":
                # picture text: every line may use the paragraph's full width (table cell, text box)
                ox0, ox1 = min(sl["x0"] for sl in slots), max(sl["x1"] for sl in slots)
                bx0, bx1 = ox0, ox1
                if len(slots) == 1:  # a short one-liner may grow sideways (English is often longer), up to its neighbours
                    grow = max(0.4 * (ox1 - ox0), 12)
                    left, right = (ox0 if b.get("align") == "left" else ox0 - grow), ox1 + grow
                    for o in mine:
                        if o is b:
                            continue
                        for ol in o["lines"]:
                            if ol["y0"] < slots[0]["y1"] and ol["y1"] > slots[0]["y0"]:
                                if ol["x1"] <= ox0:
                                    left = max(left, ol["x1"] + 3)
                                elif ol["x0"] >= ox1:
                                    right = min(right, ol["x0"] - 3)
                    bx0, bx1 = max(left, 6), min(right, page.rect.width - 6)
                slots = [dict(sl, x0=bx0, x1=bx1) for sl in slots]
                b = dict(b, lines=slots)
                widths = [(bx1 - bx0) * 1.04] * len(slots)
            else:
                widths = slot_widths(b, mine, images, page_right)
            text = en[b["id"]]
            words = typeset.parse(f"<b>{text}</b>" if b.get("bold") else text)
            if not words:
                continue
            bases = [sl["base"] for sl in slots]
            pitch = statistics.median(y - x for x, y in zip(bases, bases[1:])) if len(bases) > 1 else 1.25 * b["size"]
            room = room_below(b, slots, mine, images, page.rect.height)
            lines, scale = typeset.fit(words, widths, b["serif"], b["size"], spill=min(2, int(room // pitch)))
            if b.get("box"):  # table cell: a word too long to wrap must not run across the column rule
                widest = max(typeset.width(w, b["serif"], b["size"] * scale) for w in words)
                if widest > max(widths):
                    scale = max(typeset.MIN_SCALE, scale * max(widths) / widest)
                    lines = typeset.layout(words, widths, b["serif"], b["size"] * scale)
            size = b["size"] * scale
            if b.get("kind") == "label":  # cover the whole original paragraph (and any extra lines) in the background colour
                extra = max(0, len(lines) - len(slots))
                bottom = max(slots[-1]["y1"], slots[-1]["base"] + pitch * extra + 0.3 * size)
                page.draw_rect(pymupdf.Rect(ox0 - 2, min(sl["y0"] for sl in slots) - 1.5, ox1 + 2, bottom + 1.5),
                               color=None, fill=typeset._rgb(b["bg"]))
            typeset.draw(page, writers, lines, slots, b["serif"], size, b["color"], pitch,
                         b.get("align", "center") if b.get("kind") == "label" else alignment(b, page_left, page_right, page.rect.width))
            if len(lines) > len(slots) + min(2, int(room // pitch)):
                stats[b["id"]] = -1
                problems.append((pno + 1, b["id"], f"overflow by {len(lines) - len(slots)} line(s)"))
            else:
                stats[b["id"]] = scale
                if scale < 0.8:
                    problems.append((pno + 1, b["id"], f"shrunk to {scale:.2f}"))
        for w in writers.values():
            w.write_text(page)

    if args.bilingual:
        out = pymupdf.open()
        for i in range(len(doc)):
            out.insert_pdf(doc, from_page=i, to_page=i)
            out.insert_pdf(src, from_page=i, to_page=i)
        doc = out
    (work / "fit.json").write_text(json.dumps(stats))
    doc.save(args.output, garbage=3, deflate=True)
    for p in problems:
        print("WARN page %d %s: %s" % p)
    print(f"saved {args.output} ({len(problems)} warnings)")


if __name__ == "__main__":
    main()
