"""Check that everything the pipeline needs is installed.   Usage: uv run scripts/check_setup.py"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from common import find_claude  # noqa: E402


def check(name, ok, fix):
    print(f"{'ok     ' if ok else 'MISSING'} {name}" + ("" if ok else f"  ->  {fix}"))
    return ok


def main():
    results = []
    try:
        claude = find_claude()
        out = subprocess.run([claude, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
        results.append(check(f"Claude Code CLI ({out})", True, ""))
    except Exception:
        results.append(check("Claude Code CLI", False, "install Claude Code and sign in, or set CLAUDE_BIN to the binary"))
    results.append(check("tesseract (picture-text OCR)", bool(shutil.which("tesseract")), "brew install tesseract"))
    results.append(check("Italian OCR model (tessdata/ita.traineddata)", (ROOT / "tessdata/ita.traineddata").exists(),
                         "download ita.traineddata from github.com/tesseract-ocr/tessdata_fast into tessdata/"))
    fonts = ["PT_Serif-Web-Regular", "PT_Serif-Web-Bold", "PT_Serif-Web-Italic", "PT_Serif-Web-BoldItalic",
             "Carlito-Regular", "Carlito-Bold", "Carlito-Italic", "Carlito-BoldItalic"]
    results.append(check("bundled fonts (fonts/)", all((ROOT / f"fonts/{f}.ttf").exists() for f in fonts),
                         "restore the fonts/ directory from the repository"))
    for module in ("pymupdf", "numpy", "PIL"):
        try:
            __import__(module)
            results.append(check(f"python module {module}", True, ""))
        except ImportError:
            results.append(check(f"python module {module}", False, "uv sync"))
    if not shutil.which("ocrmypdf"):
        print("note    ocrmypdf not installed: only needed for scanned PDFs (brew install ocrmypdf)")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
