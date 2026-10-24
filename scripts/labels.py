"""Find text inside raster figures (labels, slide text boxes, tables drawn as pictures) with tesseract.

Instead of OCR-ing the embedded images (which may be cropped, scaled or placed several times), each page is
rendered with its real text blanked out and the render is OCR'd, so coordinates are what the reader sees.

Two passes per page: tesseract's page-layout mode gives paragraphs and table cells; sparse mode adds the loose
labels of diagrams that layout analysis skips. Returns blocks shaped like extract.py's, with kind="label".
Needs `tesseract` on PATH and tessdata/ita.traineddata in the repo (TESSDATA_PREFIX is set automatically).
"""
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import typeset  # noqa: E402
DPI = 300
MIN_CONF = 55
MIN_MEAN_CONF = 65
MAX_BG_SPREAD = 28   # per-channel std-dev of the ring around a label; above this the background is a photo
MIN_CONTRAST = 70    # colour distance between text and background; below this the "text" is probably texture
SIZE_PER_WORD_HEIGHT = 1.2
BULLETS = {"•", "*", "°", "·", "«", "©", "¢", "¤", "o", "-", "–"}
COLUMN_GAP = 1.4     # a gap wider than this many line heights splits a line into separate columns


def available():
    return bool(shutil.which("tesseract")) and (ROOT / "tessdata" / "ita.traineddata").exists()


def tesseract(png, psm):
    env = dict(os.environ, TESSDATA_PREFIX=str(ROOT / "tessdata"))
    out = subprocess.run(["tesseract", str(png), "stdout", "-l", "ita", "--psm", str(psm), "-c", "tessedit_create_tsv=1"],
                         capture_output=True, text=True, errors="replace", env=env).stdout
    rows = [r.split("\t") for r in out.splitlines()[1:]]
    return [dict(block=(int(r[2]), int(r[3])), line=int(r[4]), x=int(r[6]), y=int(r[7]), w=int(r[8]), h=int(r[9]),
                 conf=float(r[10]), text=r[11], ok=float(r[10]) >= MIN_CONF) for r in rows
            if len(r) == 12 and r[0] == "5" and r[11].strip() and int(r[9]) >= 10
            and not (len(r[11]) >= 4 and int(r[8]) < 0.8 * int(r[9]))]  # rotated words come out taller than wide


def render(page):
    """The page as the reader sees it, with real text blanked out so only picture text remains."""
    pix = page.get_pixmap(dpi=DPI, alpha=False)
    k = DPI / 72
    for w in page.get_text("words"):
        pix.set_rect(pymupdf.IRect(int(w[0] * k) - 2, int(w[1] * k) - 2, int(w[2] * k) + 2, int(w[3] * k) + 2), (255, 255, 255))
    return pix


def ring_and_ink(arr, x, y, w, h):
    """Background colour, its spread, the ink colour and the ink density (share of strongly inked pixels) of a text box."""
    H, W, _ = arr.shape
    pad = 4
    x0, y0, x1, y1 = max(x - pad, 0), max(y - pad, 0), min(x + w + pad, W), min(y + h + pad, H)
    mask = np.ones((y1 - y0, x1 - x0), bool)
    mask[max(y - y0, 0):max(y + h - y0, 0), max(x - x0, 0):max(x + w - x0, 0)] = False
    ring = arr[y0:y1, x0:x1][mask].astype(np.int16)
    if len(ring) == 0:
        return (255, 255, 255), 0, (0, 0, 0), 0.0
    bg = np.median(ring, axis=0)
    spread = float(max(ring.std(axis=0)))
    box = arr[max(y, 0):y + h, max(x, 0):x + w].reshape(-1, 3).astype(np.int16)
    dist = np.abs(box - bg).sum(axis=1)
    far = box[dist >= np.quantile(dist, 0.94)]
    ink = far.mean(axis=0) if len(far) else np.array([0, 0, 0])
    density = float((dist > 0.5 * dist.max()).mean()) if len(dist) and dist.max() else 0.0
    return tuple(bg), spread, tuple(ink), density


def hexcolor(rgb):
    return "#" + "".join(f"{int(round(max(0, min(255, c)))):02x}" for c in rgb)


def split_gutters(words):
    """Split a tesseract block into side-by-side columns at vertical strips that no line crosses. Adjacent captions
    and table columns have such a gutter even when it is narrower than a word gap in justified text."""
    lines = {}
    for w in words:
        lines.setdefault(w["line"], []).append(w)
    if len(lines) < 3:
        return [words]
    x_min = min(w["x"] for w in words)
    x_max = max(w["x"] + w["w"] for w in words)
    h = statistics.median(w["h"] for w in words)
    covered = np.zeros(x_max - x_min + 1, int)
    for lw in lines.values():
        cov = np.zeros(x_max - x_min + 1, bool)
        for w in lw:
            cov[w["x"] - x_min:w["x"] + w["w"] - x_min + 1] = True
        covered += cov
    empty = covered <= (1 if len(lines) >= 6 else 0)
    cuts, start = [], None
    for i, e in enumerate(list(empty) + [False]):
        if e and start is None:
            start = i
        elif not e and start is not None:
            if i - start >= 0.7 * h and start > 0 and i < len(empty):
                cuts.append(x_min + (start + i) // 2)
            start = None
    if not cuts:
        return [words]
    cols = [[] for _ in range(len(cuts) + 1)]
    for w in words:
        mid = w["x"] + w["w"] / 2
        cols[sum(mid > c for c in cuts)].append(w)
    return [c for c in cols if c]


def regroup(words):
    """Rebuild paragraphs from the words of one tesseract block. Lines are cut at column gaps (table rows and
    side-by-side captions are read as one long line) and segments are stacked into paragraphs per column."""
    lines = {}
    for w in words:
        lines.setdefault(w["line"], []).append(w)
    segs = []
    for lw in lines.values():
        lw.sort(key=lambda w: w["x"])
        h = statistics.median(w["h"] for w in lw)
        gaps = [b["x"] - (a["x"] + a["w"]) for a, b in zip(lw, lw[1:])]
        typical = statistics.median(gaps) if len(gaps) >= 3 else 0
        cur = [lw[0]]
        for a, b in zip(lw, lw[1:]):
            gap = b["x"] - (a["x"] + a["w"])
            # a gap that is wide in absolute terms, or clearly wider than the other gaps of this line (a cell border)
            if gap > COLUMN_GAP * h or (gap > 0.8 * h and gap > 2.5 * max(typical, 1)):
                segs.append(cur)
                cur = [b]
            else:
                cur.append(b)
        segs.append(cur)

    def geom(sg):
        return (min(w["x"] for w in sg), min(w["y"] for w in sg), max(w["x"] + w["w"] for w in sg),
                max(w["y"] + w["h"] for w in sg))

    paras = []
    for sg in sorted(segs, key=lambda sg: geom(sg)[1]):
        x0, y0, x1, y1 = geom(sg)
        best, best_overlap = None, 0.4
        for p in paras:
            lx0, ly0, lx1, ly1 = geom(p[-1])
            frac = (min(x1, lx1) - max(x0, lx0)) / max(1, min(x1 - x0, lx1 - lx0))
            tol = 0.7 * (ly1 - ly0)
            aligned = abs(x0 - lx0) < tol or abs(x1 - lx1) < tol or abs((x0 + x1) / 2 - (lx0 + lx1) / 2) < tol
            if (frac > best_overlap and aligned and -0.3 * (ly1 - ly0) <= y0 - ly1 <= 1.2 * (ly1 - ly0)
                    and y0 >= ly0):
                best, best_overlap = p, frac
        if best is None or sg[0]["text"] in BULLETS:
            paras.append([sg])
        else:
            best.append(sg)
    out = []
    for p in paras:
        for part in split_forced_breaks(p, geom):
            ws = []
            for i, sg in enumerate(part):
                ws += [dict(w, line=i) for w in sg]
            out.append(ws)
    return out


def split_forced_breaks(para, geom):
    """Cut a stack of lines where one stops early although the next line's first word would have fitted:
    that is a deliberate break (table rows, short items), not a wrap."""
    if len(para) < 2:
        return [para]
    right = max(geom(sg)[2] for sg in para)
    left = min(geom(sg)[0] for sg in para)
    parts, cur = [], [para[0]]
    for a, b in zip(para, para[1:]):
        x1, h = geom(a)[2], geom(a)[3] - geom(a)[1]
        first = b[0]["w"]
        if x1 + 0.35 * h + first < right - 0.03 * (right - left):
            parts.append(cur)
            cur = [b]
        else:
            cur.append(b)
    parts.append(cur)
    return parts


def clean(text):
    text = re.sub(r"(^|\s)[*°·»«©¢¤]\s", r"\1• ", text)                # bullets read as other symbols
    text = re.sub(r"(?<=\w)- (?=[a-zà-ú])", "", text)           # dehyphenate wrapped lines
    text = re.sub(r"(^|\s)[|¦\\_~=]+(?=\s|$)", " ", text)        # stray rules read as characters
    return re.sub(r"\s+", " ", text).strip()


def font_size(slots, texts, bold, word_height):
    """Font size at which the original lines would span their measured widths (robust to OCR box noise);
    word height only bounds it, since boxes of lines without ascenders read short."""
    f = typeset.font(False, 1 if bold else 0)
    ests = []
    for sl, t in zip(slots, texts):
        w1 = f.text_length(t, fontsize=10) / 10
        if w1 > 0:
            ests.append((sl["x1"] - sl["x0"]) / w1)
    by_height = word_height * SIZE_PER_WORD_HEIGHT
    if not ests:
        return round(by_height, 1)
    return round(min(max(statistics.median(ests), 0.9 * by_height), 1.7 * by_height), 1)


def make_block(arr, words, pno, n, kx, min_word=4):
    """One paragraph / label from OCR words that tesseract grouped together. Returns None if it looks like noise."""
    lines = {}
    for w in words:
        lines.setdefault(w["line"], []).append(w)
    slots, texts = [], []
    for lw in sorted(lines.values(), key=lambda l: min(w["y"] for w in l)):
        lw.sort(key=lambda w: w["x"])
        x0, x1 = lw[0]["x"], max(w["x"] + w["w"] for w in lw)
        y0, y1 = min(w["y"] for w in lw), max(w["y"] + w["h"] for w in lw)
        texts.append(" ".join(w["text"] for w in lw if w["ok"]))
        slots.append({"x0": round(x0 * kx, 1), "x1": round(x1 * kx, 1), "y0": round(y0 * kx, 1), "y1": round(y1 * kx, 1),
                      "base": round((y1 - 0.2 * (y1 - y0)) * kx, 1)})
    if not any(w["ok"] for w in words):
        return None
    text = clean(" ".join(texts))
    if not re.search(r"[^\W\d_]{%d,}" % min_word, text) or statistics.mean(w["conf"] for w in words if w["ok"]) < MIN_MEAN_CONF:
        return None
    gx, gy = min(w["x"] for w in words), min(w["y"] for w in words)
    gw = max(w["x"] + w["w"] for w in words) - gx
    gh = max(w["y"] + w["h"] for w in words) - gy
    bg, spread, ink, density = ring_and_ink(arr, gx, gy, gw, gh)
    if spread > MAX_BG_SPREAD or sum(abs(a - b) for a, b in zip(bg, ink)) < MIN_CONTRAST:
        return None  # a photo or texture: painting over it would leave a visible patch, keep the Italian
    x0s = [s["x0"] for s in slots]
    cs = [(s["x0"] + s["x1"]) / 2 for s in slots]
    if len(slots) == 1 or (max(x0s) - min(x0s) > 2.5 and max(cs) - min(cs) < 3):
        align = "center"
    else:
        align = "left"
    bold = density > (0.33 if len(slots) <= 2 else 0.25)   # measured: bold 0.35-0.46, regular 0.16-0.30
    size = font_size(slots, texts, bold, statistics.median(w["h"] for w in words) * kx)
    return {"id": f"p{pno}_L{n}", "page": pno, "kind": "label",
            "bbox": [min(x0s), slots[0]["y0"], max(s["x1"] for s in slots), slots[-1]["y1"]],
            "lines": slots, "size": size, "bold": bold, "color": hexcolor(ink), "bg": hexcolor(bg),
            "serif": False, "src": text, "align": align}


def inside(w, boxes, pad=6):
    cx, cy = w["x"] + w["w"] / 2, w["y"] + w["h"] / 2
    return any(b[0] - pad <= cx <= b[2] + pad and b[1] - pad <= cy <= b[3] + pad for b in boxes)


def normalised(arr, tmp, pno):
    """Grayscale with the local background subtracted: text on saturated fills (red, grey, blue table cells),
    which tesseract's global thresholding loses, comes out dark on white; light-on-dark text too."""
    gray = Image.fromarray(arr).convert("L")
    g = np.asarray(gray, dtype=np.float32)
    blur = np.asarray(gray.filter(ImageFilter.GaussianBlur(40)), dtype=np.float32)
    png = Path(tmp) / f"n{pno}.png"
    Image.fromarray((255 - np.clip(np.abs(g - blur) * 2.0, 0, 255)).astype(np.uint8)).save(png)
    return png


def box_of(ws):
    return (min(w["x"] for w in ws), min(w["y"] for w in ws), max(w["x"] + w["w"] for w in ws),
            max(w["y"] + w["h"] for w in ws))


def blocks_for_page(arr, png, pno):
    """Passes, each adding only text the earlier ones did not cover: page layout (paragraphs, table cells), sparse
    (loose diagram labels), and layout again on the background-normalised page (text on saturated fills)."""
    kx = 72 / DPI
    out, boxes = [], []
    with tempfile.TemporaryDirectory() as tmp:
        passes = [(png, 3, 3), (png, 11, 4), (normalised(arr, tmp, pno), 3, 4)]
        for image, psm, min_word in passes:
            groups = {}
            for w in tesseract(image, psm):
                if not inside(w, boxes):
                    groups.setdefault(w["block"], []).append(w)
            for ws in (para for g in groups.values() for col in split_gutters(g) for para in regroup(col)):
                b = make_block(arr, ws, pno, len(out), kx, min_word)
                if b:
                    out.append(b)
                    boxes.append(box_of(ws))
    infer_alignment(out)
    return out


def infer_alignment(blocks):
    """A one-line block has no alignment of its own: copy it from its neighbours. Cells sharing a left edge are
    left-aligned; cells sharing a centre line are centred; an isolated label stays centred."""
    for b in blocks:
        if len(b["lines"]) != 1:
            continue
        me = b["lines"][0]
        c = (me["x0"] + me["x1"]) / 2
        left = centre = 0
        for o in blocks:
            if o is b:
                continue
            for ol in o["lines"]:
                if abs(ol["x0"] - me["x0"]) < 2.5 and ol is not me:
                    left += 1
                if abs((ol["x0"] + ol["x1"]) / 2 - c) < 2.5 and ol is not me:
                    centre += 1
        b["align"] = "left" if left and left >= centre else "center"


def detect_all(doc, workers=4):
    """{page number: [label blocks]} for every page that contains images (the only place picture text can be)."""
    todo = [i for i, p in enumerate(doc) if p.get_images()]
    result = {}
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(workers) as ex:
        jobs = []
        for i in todo:
            pix = render(doc[i])
            png = Path(tmp) / f"p{i}.png"
            pix.save(png)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n).copy()
            jobs.append((i, ex.submit(blocks_for_page, arr, png, i)))
        for i, job in jobs:
            result[i] = job.result()
    return result
