"""Side-by-side viewer: the Italian original and its English translation, with synced scrolling and zoom.

Usage:
  uv run scripts/view.py                                      (the page asks for the two PDFs)
  uv run scripts/view.py FOLDER/translated/NAME.en.pdf        (finds FOLDER/NAME.pdf)
  uv run scripts/view.py FOLDER/NAME.pdf                      (finds FOLDER/translated/NAME.en.pdf)
  uv run scripts/view.py ORIGINAL.pdf TRANSLATED.pdf          (any two files)
  options: --port N (default: 8765, or a free port if taken), --no-browser

Serves the two PDFs and the viewer (viewer/, PDF.js bundled) on 127.0.0.1 only, then opens the browser.
Stop with Ctrl+C.
"""
import argparse
import json
import sys
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from common import original_for, sidecar, translation_for  # noqa: E402

VIEWER = ROOT / "viewer"
PORT = 8765
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".pdf": "application/pdf", ".json": "application/json"}


def pair(paths):
    """(original, translated) from one or two command-line paths."""
    if len(paths) == 2:
        return Path(paths[0]), Path(paths[1])
    p = Path(paths[0])
    return (original_for(p), p) if p.name.endswith(".en.pdf") else (p, translation_for(p))


def page_count(pdf):
    import pymupdf
    with pymupdf.open(pdf) as doc:
        return len(doc)


def meta(original, translated):
    """What the page needs to line the two files up: for each shown page, its page number in each file (1-based).
    A page preview (--pages 5-20) starts later in the original; a --bilingual file interleaves the originals."""
    info = sidecar(translated)
    first, step = info["first_page"], 2 if info["bilingual"] else 1
    n = min(page_count(original) - first + 1, page_count(translated) // step)
    return {"original": {"name": original.name, "pages": [first + i for i in range(n)]},
            "translated": {"name": translated.name, "pages": [1 + step * i for i in range(n)]}}


def make_handler(original, translated):
    files = {"/original.pdf": original, "/translated.pdf": translated} if original else {}
    info = json.dumps(meta(original, translated) if original else None).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/meta.json":
                return self.send(info, ".json")
            if path in files:
                return self.send(files[path].read_bytes(), ".pdf")
            target = (VIEWER / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
            if not target.is_file() or VIEWER.resolve() not in target.parents:  # nothing outside viewer/
                return self.send_error(HTTPStatus.NOT_FOUND)
            self.send(target.read_bytes(), target.suffix)

        def send(self, body, suffix):
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", TYPES.get(suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")  # a re-translated file must show up on reload
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass  # keep the terminal quiet

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf", nargs="*", help="nothing, a translation, an original, or ORIGINAL TRANSLATED")
    ap.add_argument("--port", type=int)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    if len(args.pdf) > 2:
        ap.error("give one file, or the original and the translation")
    original, translated = pair(args.pdf) if args.pdf else (None, None)
    for label, f in (("original", original), ("translation", translated)):
        if f and not f.is_file():
            sys.exit(f"{label} not found: {f}")
    handler = make_handler(original, translated)
    try:  # the same port each time keeps the browser's stored files and settings
        server = ThreadingHTTPServer(("127.0.0.1", PORT if args.port is None else args.port), handler)
    except OSError:
        if args.port is not None:
            raise
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(url, flush=True)  # first line: app.py reads it to link to the viewer
    if original:
        print(f"Italian: {original}\nEnglish: {translated}", flush=True)
    print("Ctrl+C to stop.", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
