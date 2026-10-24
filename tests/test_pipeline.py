"""End-to-end: extract -> (stand-in translation) -> apply, without calling any model."""
import json
import re
import shutil
import subprocess
import sys

import pymupdf
import pytest

from conftest import ROOT

PY = [sys.executable, "-I"]


def make_pdf(path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "Il tumore presenta una crescita lenta.", fontsize=14)
    page.insert_text((72, 110), "Esso colpisce prevalentemente i soggetti anziani e può recidivare.", fontsize=11)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 60), False)
    pix.set_rect(pix.irect, (200, 60, 80))
    page.insert_image(pymupdf.Rect(72, 160, 232, 280), pixmap=pix)
    doc.save(path)


@pytest.fixture
def worked(tmp_path):
    pdf, work, out = tmp_path / "in.pdf", tmp_path / "work", tmp_path / "out.pdf"
    make_pdf(pdf)
    subprocess.run([*PY, ROOT / "scripts/extract.py", pdf, work], check=True, capture_output=True)
    (work / "out").mkdir()
    for chunk in (work / "chunks").glob("*.json"):  # stand-in "translation": a fixed English sentence per block
        src = json.loads(chunk.read_text())
        (work / "out" / chunk.name).write_text(json.dumps({k: f"English text number {i}" for i, k in enumerate(src)}))
    subprocess.run([*PY, ROOT / "scripts/apply.py", pdf, work, out], check=True, capture_output=True)
    return pdf, work, out


def test_blocks_and_chunks_are_extracted(worked):
    _, work, _ = worked
    blocks = json.loads((work / "blocks.json").read_text())
    assert len(blocks) == 2 and all("lines" in b and b["src"] for b in blocks)


def test_output_has_english_text_no_italian_and_the_image_survives(worked):
    pdf, _, out = worked
    text = pymupdf.open(out)[0].get_text()
    assert "English text number" in text and "tumore" not in text
    assert len(pymupdf.open(out)[0].get_images()) == len(pymupdf.open(pdf)[0].get_images()) == 1


def test_translated_text_stays_where_the_original_was(worked):
    pdf, _, out = worked
    first = [b for b in pymupdf.open(out)[0].get_text("dict")["blocks"] if b["type"] == 0][0]
    assert abs(first["bbox"][0] - 72) < 3 and 60 < first["bbox"][1] < 85


@pytest.mark.skipif(not shutil.which("tesseract") or not (ROOT / "tessdata/ita.traineddata").exists(), reason="tesseract not installed")
def test_text_drawn_inside_a_picture_is_found(tmp_path):
    import labels
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (900, 300), (235, 245, 235))
    font = ImageFont.truetype(str(ROOT / "fonts/Carlito-Regular.ttf"), 56)
    ImageDraw.Draw(img).text((40, 100), "Tessuto osseo spugnoso", fill=(20, 20, 20), font=font)
    png = tmp_path / "pic.png"
    img.save(png)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(50, 100, 500, 250), filename=str(png))
    found = labels.detect_all(doc)
    texts = [re.sub(r"\W+", " ", b["src"]).lower() for b in found.get(0, [])]
    assert any("tessuto" in t and "osseo" in t for t in texts)
