import json
import threading
import urllib.error
import urllib.request
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

import pymupdf
import pytest

import view
from common import original_for, translation_for


def pdf(path, pages):
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page()
    path.parent.mkdir(exist_ok=True)
    doc.save(path)
    return path


def test_translation_and_original_find_each_other(tmp_path):
    original, translated = tmp_path / "Note di AP.pdf", tmp_path / "translated" / "Note di AP.en.pdf"
    assert translation_for(original) == translated
    assert original_for(translated) == original
    assert original_for(tmp_path / "translated" / "Note di AP.p5-20.en.pdf") == original  # page preview
    assert view.pair([str(translated)]) == (original, translated) == view.pair([str(original)])


@pytest.mark.parametrize("sidecar, pages_translated, it_pages, en_pages", [
    ({}, 6, [1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6]),
    ({"first_page": 3}, 2, [3, 4], [1, 2]),                          # --pages 3-4
    ({"first_page": 2, "bilingual": True}, 4, [2, 3], [1, 3]),       # --pages 2-3 --bilingual
])
def test_pages_are_paired(tmp_path, sidecar, pages_translated, it_pages, en_pages):
    original = pdf(tmp_path / "a.pdf", 6)
    translated = pdf(tmp_path / "translated" / "a.en.pdf", pages_translated)
    (tmp_path / "translated" / "a.en.pdf.json").write_text(json.dumps(sidecar))
    meta = view.meta(original, translated)
    assert meta["original"]["pages"] == it_pages and meta["translated"]["pages"] == en_pages


def test_server_serves_the_viewer_and_both_pdfs_and_nothing_else(tmp_path):
    original, translated = pdf(tmp_path / "a.pdf", 1), pdf(tmp_path / "translated" / "a.en.pdf", 1)
    server = ThreadingHTTPServer(("127.0.0.1", 0), view.make_handler(original, translated))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        for path in ("/", "/viewer.js", "/pdfjs/pdf.min.mjs", "/meta.json"):
            assert urllib.request.urlopen(base + path).status == 200
        assert urllib.request.urlopen(base + "/original.pdf").read() == original.read_bytes()
        assert urllib.request.urlopen(base + "/translated.pdf").read() == translated.read_bytes()
        for path in ("/../scripts/view.py", "/pdfjs/../../README.md", "//etc/passwd", "/nope"):
            conn = HTTPConnection("127.0.0.1", server.server_address[1])
            conn.request("GET", path)  # sent as written: urllib would tidy the ".." away
            assert conn.getresponse().status == 404, path
    finally:
        server.shutdown()
        server.server_close()
