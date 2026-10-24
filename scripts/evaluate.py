"""Score a finished translation and append the result to eval/history.jsonl.

Usage: uv run scripts/evaluate.py input.pdf workdir output.pdf --tag "what changed"

Metrics (all objective, no LLM calls):
  coverage        translated blocks / all blocks
  shrunk_pct      share of blocks fitted at scale < 0.8;  overflow = blocks that did not fit
  mean_scale      average fit scale (1.0 = original font size kept)
  italian_leak    share of output words that are common Italian function words (should be ~0)
  len_ratio       median English/Italian character ratio per block (outliers hint at dropped/added text)
  ratio_outliers  blocks with ratio < 0.5 or > 1.6 (possible omission or hallucination)
  untranslated    blocks whose output still reads as Italian
  fragments_pct   source blocks that end mid-sentence (PDF line-splitting; hurts translation and layout)
  collisions      output lines overlapping an image or another text line (compare with collisions_orig: the
                  source PDF's own overlaps, e.g. text drawn on top of pictures)
  labels          picture-text blocks (figure labels, text boxes, table cells drawn as images) that were translated
"""
import argparse
import json
import re
import sys
import statistics
import time
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import IT_WORDS, TAGS, looks_italian, plain  # noqa: E402


def fragments_pct(blocks):
    """Share of blocks that end without sentence punctuation and are followed by a lowercase-start block."""
    n = bad = 0
    for a, b in zip(blocks, blocks[1:]):
        if a["page"] != b["page"] or len(plain(a["src"])) < 15:
            continue
        n += 1
        if not re.search(r"[.:;!?)\"”»]\s*$", plain(a["src"])) and plain(b["src"]).lstrip()[:1].islower():
            bad += 1
    return round(100 * bad / max(n, 1), 1)


def collisions(pdf, per_page=False, skip=()):
    """Count text lines that overlap an image by >30% or another line by >30% of the smaller one."""
    n, pages = 0, []
    for pno, page in enumerate(pymupdf.open(pdf)):
        before = n
        labels = [pymupdf.Rect(b["bbox"]) + (-3, -3, 3, 3) for b in skip if b["page"] == pno]  # labels sit on images by design
        imgs = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info() if pymupdf.Rect(i["bbox"]).width > 40]
        lines = [pymupdf.Rect(l["bbox"]) for b in page.get_text("dict")["blocks"] if b["type"] == 0
                 for l in b["lines"] if l["spans"] and l["spans"][0]["text"].strip()]
        lines = [r for r in lines if not any(r.intersects(m) for m in labels)]
        for i, r in enumerate(lines):
            area = max(r.get_area(), 1)
            if any((r & m).get_area() / area > 0.3 for m in imgs):
                n += 1
            elif any((r & o).get_area() / min(area, max(o.get_area(), 1)) > 0.3 for o in lines[i + 1:]):
                n += 1
        pages.append(n - before)
    return pages if per_page else n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("workdir")
    ap.add_argument("output")
    ap.add_argument("--tag", default="")
    args = ap.parse_args()

    work = Path(args.workdir)
    blocks = json.loads((work / "blocks.json").read_text())
    fit = json.loads((work / "fit.json").read_text())
    en = {}
    for f in (work / "out").glob("*.json"):
        en.update(json.loads(f.read_text()))

    scales = [v for v in fit.values() if v > 0]
    ratios, outliers = [], []
    for b in blocks:
        if b["id"] in en:
            a, e = len(TAGS.sub("", b["src"])), len(TAGS.sub("", en[b["id"]]))
            if a > 25:
                r = e / a
                ratios.append(r)
                if r < 0.5 or r > 1.6:
                    outliers.append(b["id"])
    words = re.findall(r"[^\W\d_]+", " ".join(TAGS.sub("", t) for t in en.values()).lower())
    row = {
        "ts": time.strftime("%Y-%m-%d %H:%M"),
        "doc": Path(args.pdf).stem[-14:],
        "tag": args.tag,
        "pages": len(pymupdf.open(args.pdf)),
        "blocks": len(blocks),
        "coverage": round(len(en) / max(len(blocks), 1), 3),
        "overflow": sum(1 for v in fit.values() if v < 0),
        "shrunk_pct": round(100 * sum(1 for v in scales if v < 0.8) / max(len(fit), 1), 2),
        "mean_scale": round(statistics.mean(scales), 3) if scales else None,
        "italian_leak": round(sum(w in IT_WORDS for w in words) / max(len(words), 1), 4),
        "len_ratio": round(statistics.median(ratios), 2) if ratios else None,
        "ratio_outliers": len(outliers),
        "labels": sum(1 for b in blocks if b.get("kind") == "label"),
        "untranslated": sum(looks_italian(t) for t in en.values()),
        "fragments_pct": fragments_pct(blocks),
        "collisions": collisions(args.output, skip=[b for b in blocks if b.get("kind") == "label"]),
        "collisions_orig": collisions(args.pdf),
    }
    Path("eval").mkdir(exist_ok=True)
    with open("eval/history.jsonl", "a") as fh:
        fh.write(json.dumps(row) + "\n")
    print(json.dumps(row, indent=1))
    if outliers:
        print("ratio outliers:", outliers[:15])


if __name__ == "__main__":
    main()
