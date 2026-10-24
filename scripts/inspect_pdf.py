"""Say whether a PDF can be translated and roughly what it will cost.   Usage: uv run scripts/inspect_pdf.py FILE_OR_FOLDER ..."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import inspect_pdf  # noqa: E402

CHARS_PER_CHUNK, CHARS_PER_TOKEN = 5500, 3.6


def main():
    paths = []
    for arg in sys.argv[1:] or ["."]:
        p = Path(arg)
        paths += sorted(p.glob("*.pdf")) if p.is_dir() else [p]
    for f in paths:
        info = inspect_pdf(str(f))
        tokens = info["chars"] / CHARS_PER_TOKEN
        verdict = "digital" if info["digital"] else "SCAN: needs OCR first (ocrmypdf -l ita --skip-text), skipped by translate_all"
        print(f"{f.name}: {info['pages']} pages, {info['chars'] // 1000}k chars of text, {info['textless']} pages without text -> {verdict}")
        if info["digital"]:
            print(f"   about {max(1, round(info['chars'] / CHARS_PER_CHUNK))} model calls, ~{tokens / 1000:.0f}k tokens in and out")


if __name__ == "__main__":
    main()
