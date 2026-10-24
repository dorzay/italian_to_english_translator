"""Check a finished translation against its source and list the pages worth looking at.

Usage: uv run scripts/verify.py SOURCE.pdf TRANSLATED.pdf [--pages 1-20] [--sheet-dir DIR] [--spread 8]

Automatic checks (the reference run of a 192-page document met all of them):
  - same page count, no page that lost all its text
  - no untranslated blocks, overflow at most 3 per 100 pages, shrunk blocks at most 2 or 0.5% of blocks
  - added text collisions per page small (the source's own overlaps are subtracted)
  - per-page text length within 0.6x-1.5x of the document median (missing or garbled text shows up here)
Then it renders side-by-side images (original left, translation right) of the pages that need eyes: flagged, outliers,
worst collisions and an even spread through the document, into SHEET_DIR (default work/review).
"""
import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from common import work_dir  # noqa: E402
from evaluate import collisions  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("translated")
    ap.add_argument("--pages", help="the page range the translation was made with, e.g. 5-20")
    ap.add_argument("--sheet-dir", default=str(ROOT / "work" / "review"))
    ap.add_argument("--spread", type=int, default=8, help="how many evenly spread pages to add to the review sheets")
    args = ap.parse_args()

    first = int(args.pages.split("-")[0]) if args.pages else 1
    src, out = pymupdf.open(args.source), pymupdf.open(args.translated)
    work = work_dir(args.source, args.pages)
    blocks = json.loads((work / "blocks.json").read_text())
    fit = json.loads((work / "fit.json").read_text())
    side = json.loads(Path(str(args.translated) + ".json").read_text()) if Path(str(args.translated) + ".json").exists() else {}
    m = side.get("metrics", {})
    problems, review = [], {}

    def want(page, why):
        review.setdefault(page, []).append(why)

    n = len(out)
    if args.pages is None and len(src) != n:
        problems.append(f"page count differs: source {len(src)}, translation {n}")
    offset = first - 1
    blank = [i + 1 for i in range(n) if not out[i].get_text().strip() and src[offset + i].get_text().strip()]
    if blank:
        problems.append(f"pages that lost all their text: {blank[:10]}")
        for p in blank:
            want(p, "blank")
    if m.get("untranslated"):
        problems.append(f"{m['untranslated']} untranslated blocks")
    if m.get("overflow", 0) > max(3, 0.03 * n):
        problems.append(f"overflow {m['overflow']} (limit {max(3, round(0.03 * n))})")
    shrunk = round(m.get("shrunk_pct", 0) * m.get("blocks", len(blocks)) / 100)
    if shrunk > max(2, 0.005 * m.get("blocks", len(blocks))):
        problems.append(f"{shrunk} shrunk blocks ({m['shrunk_pct']}%; limit 2 or 0.5%)")

    for k, v in fit.items():
        if v < 0.8:
            want(int(k.split("_")[0][1:]) + 1, "shrunk or overflowing")

    ratios = []
    for i in range(n):
        a, b = len(src[offset + i].get_text().strip()), len(out[i].get_text().strip())
        ratios.append((i + 1, a, b / a if a else 0))
    med = statistics.median(r for _, a, r in ratios if a > 300) if any(a > 300 for _, a, _ in ratios) else 1
    for page, a, r in ratios:
        if a > 150 and not 0.6 * med <= r <= 1.5 * med:
            want(page, f"text length x{r:.2f} (median x{med:.2f})")

    labels = [b for b in blocks if b.get("kind") == "label"]
    src_slice = src
    if args.pages:  # collisions of the sliced source pages
        tmp = Path(args.sheet_dir) / "src_slice.pdf"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        doc = pymupdf.open(args.source)
        doc.select(list(range(offset, offset + n)))
        doc.save(tmp)
        src_slice = tmp
    a = collisions(str(args.source if not args.pages else src_slice), True)
    b = collisions(args.translated, True, skip=labels)
    added = sorted(((y - x, i + 1) for i, (x, y) in enumerate(zip(a, b, strict=False))), reverse=True)
    total_added = sum(d for d, _ in added if d > 0)
    for d, page in added[:6]:
        if d > 2:
            want(page, f"{d} added collisions")
    if total_added > 0.05 * max(sum(a), 1) + 10:
        problems.append(f"{total_added} added collisions over the source's {sum(a)}")

    for k in range(args.spread):
        want(1 + round(k * (n - 1) / max(args.spread - 1, 1)), "spread sample")

    print(f"pages: {n}   blocks: {m.get('blocks', len(blocks))}   picture-text blocks: {len(labels)}")
    print(f"overflow: {m.get('overflow', '?')}   shrunk: {m.get('shrunk_pct', '?')}%   untranslated: {m.get('untranslated', '?')}   "
          f"collisions: {sum(b)} (source {sum(a)})")
    print("VERDICT:", "PASS (automatic checks)" if not problems else "REVIEW NEEDED")
    for p in problems:
        print("  -", p)
    pages = sorted(review)
    print(f"pages to look at ({len(pages)}):")
    for p in pages:
        print(f"  page {first + p - 1}: {'; '.join(dict.fromkeys(review[p]))}")
    cmd = [sys.executable, "-I", str(ROOT / "scripts/qa.py"), str(args.source if not args.pages else src_slice), args.translated,
           args.sheet_dir, *map(str, pages)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    print(f"side-by-side images (original left, translation right): {args.sheet_dir}/pageNNN.png  (NNN = page in the translated file)")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
