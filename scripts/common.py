"""Helpers shared by the scripts."""
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IT_WORDS = set("""il lo la le gli di del della dei delle degli dello dell che una nel nella nei nelle sono è anche più viene
vengono presenta presentano caratterizzato caratterizzata dalla dal dai dalle sul sulla sui può possono quando dove cui
questo questa questi queste essi esso talvolta spesso ed alla alle agli quelli quella quello hanno ha quindi perché cioè
ovvero invece oppure tutti tutte negli nello ai al allo dall dallo dagli mentre ogni stato stata""".split())
ACCENTED = re.compile(r"[àèéìòù]")
NUMBERS = re.compile(r"(?<!\w)\d+(?:[.,]\d+)?(?!\w)")  # standalone numbers; a digit inside a word is a broken ligature
TAGS = re.compile(r"<[^>]+>")


def plain(text):
    return html.unescape(TAGS.sub("", text))


def looks_italian(text):
    """True if the text still reads as Italian (a block the model left untranslated)."""
    t = plain(text).lower()
    words = re.findall(r"[^\W\d_]+", t)
    if len(words) < 3:
        return False
    hits = sum(w in IT_WORDS for w in words)
    return (hits >= 2 and hits / len(words) > 0.09) or len(ACCENTED.findall(t)) >= 3


def problems(src, out):
    """Why a translation cannot be trusted ([] if it looks fine): leftover Italian, implausible length, numbers or
    markup that differ from the source."""
    bad = []
    ps, po = plain(src), plain(out)
    if looks_italian(out):
        bad.append("italian")
    if len(ps) > 30 and not 0.35 <= len(po) / len(ps) <= 2.5:
        bad.append("length")
    ns, no = sorted(NUMBERS.findall(ps)), sorted(NUMBERS.findall(po))
    if ns != no and len(ns) <= 12:
        bad.append("numbers")
    for tag in ("b", "i", "sup"):
        if abs(src.count(f"<{tag}>") - out.count(f"<{tag}>")) > 1:
            bad.append("tags")
            break
    return bad


def find_claude():
    """Locate the Claude Code CLI: $CLAUDE_BIN, PATH, then the VS Code extension's bundled binary."""
    import glob
    import os
    import shutil
    for cand in (os.environ.get("CLAUDE_BIN"), shutil.which("claude")):
        if cand:
            return cand
    found = sorted(glob.glob(os.path.expanduser("~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude")))
    if found:
        return found[-1]
    raise FileNotFoundError("Claude Code CLI not found: install it or set CLAUDE_BIN")


def inspect_pdf(pdf):
    """Quick facts for the UI: pages, text characters, and whether the PDF has a usable text layer.

    A PDF counts as digital when at most 10% of its pages lack text (cover pages are fine)."""
    import pymupdf
    doc = pymupdf.open(pdf)
    chars = [len(p.get_text().strip()) for p in doc]
    textless = sum(1 for c in chars if c < 20)
    return {"pages": len(doc), "chars": sum(chars), "textless": textless,
            "digital": textless <= 0.1 * max(len(doc), 1)}


def work_dir(pdf, pages=None):
    """Per-document working directory (chunks, translations, fit data), stable across runs so a rerun resumes."""
    import hashlib
    pdf = Path(pdf)
    digest = hashlib.sha1((str(pdf.resolve()) + str(pages)).encode()).hexdigest()[:6]
    return ROOT / "work" / f"{pdf.stem[-24:].replace(' ', '_')}-{digest}"


def original_for(translated):
    """The source PDF of a translation: FOLDER/translated/NAME.en.pdf (or NAME.p5-20.en.pdf, a page preview)
    comes from FOLDER/NAME.pdf."""
    translated = Path(translated)
    stem = translated.name[: -len(".en.pdf")]
    head, _, tail = stem.rpartition(".p")
    if head and tail[:1].isdigit():
        stem = head
    return translated.parent.parent / (stem + ".pdf")


def translation_for(original):
    """FOLDER/NAME.pdf -> FOLDER/translated/NAME.en.pdf (where translate_pdf.py writes it by default)."""
    original = Path(original)
    return original.parent / "translated" / (original.stem + ".en.pdf")


def sidecar(translated):
    """Facts translate_pdf.py stores next to a translation: the first original page, the pages that need a look,
    and whether the original pages were interleaved (--bilingual)."""
    import json
    f = Path(str(translated) + ".json")
    data = json.loads(f.read_text()) if f.exists() else {}
    return {"first_page": data.get("first_page", 1), "flagged": data.get("flagged", []),
            "bilingual": data.get("bilingual", False)}
