"""Render pages of original and translated PDFs side by side as PNGs for visual QA.

Usage: uv run scripts/qa.py original.pdf translated.pdf outdir page [page ...]   (pages 1-based)
"""
import sys
from pathlib import Path

import pymupdf

orig, trans, outdir, *pages = sys.argv[1:]
Path(outdir).mkdir(parents=True, exist_ok=True)
a, b = pymupdf.open(orig), pymupdf.open(trans)
for n in map(int, pages):
    pa = a[n - 1].get_pixmap(dpi=60)
    pb = b[n - 1].get_pixmap(dpi=60)
    sheet = pymupdf.open()
    page = sheet.new_page(width=pa.width + pb.width, height=pa.height)
    page.insert_image(pymupdf.Rect(0, 0, pa.width, pa.height), pixmap=pa)
    page.insert_image(pymupdf.Rect(pa.width, 0, pa.width + pb.width, pa.height), pixmap=pb)
    page.get_pixmap(dpi=72).save(f"{outdir}/page{n:03d}.png")
print(f"wrote {len(pages)} comparison images to {outdir}")
