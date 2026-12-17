"""Run the whole pipeline with `claude -p` (uses your Claude subscription, no API key).

Usage: uv run scripts/translate_pdf.py input.pdf [--out output.pdf] [--model sonnet|opus|haiku] [--effort medium] [--pages 1-20] [--bilingual]

Default output: translated/NAME.en.pdf next to the input. Defaults reproduce the reference quality (sonnet, medium).
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import labels  # noqa: E402
from common import find_claude, problems, work_dir  # noqa: E402
PROMPT = """Translate these Italian medical-text fragments to English.
Input is a JSON object {{id: text}}. Return ONLY a JSON object with the same ids and the translated text.
Keep any <b>, <i> and <sup> tags exactly where they apply (<sup> marks footnote numbers: keep it on the number). Keep numbers, symbols, abbreviations and quotation marks (“ ” ‘ ’) exactly as in the source.
The Italian comes from PDFs with damaged ligatures: "ti" may appear as 6 or ?, "tt" as A, G or R, and some letters are missing
(for example "Pneumopa6e non infeAve" is "Pneumopatie non infettive"). Infer the intended word, and never copy ?, 6 or stray capitals
into the English.
Use standard English medical terminology and this glossary:
{glossary}

{chunk}"""


SYSTEM = "You are a professional medical translator (Italian to English). Reply with the requested JSON only."


def ask(src, model, effort, glossary, extra=""):
    """One `claude -p` call: {id: italian} -> {id: english}. Retries on failures and malformed JSON.

    Runs with no tools and a minimal system prompt (about 800 tokens of overhead per call) from a neutral directory."""
    prompt = extra + PROMPT.format(glossary=glossary, chunk=json.dumps(src, ensure_ascii=False))
    cmd = [find_claude(), "-p", "--model", model, "--tools", "", "--no-session-persistence",
           "--system-prompt", SYSTEM, "--output-format", "text"]
    if effort:
        cmd += ["--effort", effort]
    last = ""
    for _ in range(3):
        try:
            res = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=900, cwd=tempfile.gettempdir())
        except subprocess.TimeoutExpired:
            last = "timeout"
            continue
        if res.returncode:
            last = res.stderr.strip()[-300:] or f"exit {res.returncode}"
            continue
        text = res.stdout.strip().removeprefix("```json").removesuffix("```").strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            last = "malformed JSON"
            continue
        if set(src) <= set(data):  # extra ids are ignored
            return {k: data[k] for k in src}
        last = "missing ids"
    raise ValueError(f"no valid translation after 3 attempts ({last})")


def check(src, data):
    """Ids whose translation fails validation, including outputs copied from another block."""
    bad = {k for k in src if problems(src[k], data[k])}
    seen = {}
    for k in src:
        key = " ".join(data[k].split())
        if len(key) > 40 and key in seen and src[seen[key]] != src[k]:
            bad |= {k, seen[key]}  # the model put one block's text under another id
        seen[key] = k
    return bad


def chunk_digest(chunk_text, glossary, model, effort):
    return hashlib.sha1((chunk_text + glossary + model + str(effort) + PROMPT).encode()).hexdigest()


def known_translations(work, glossary, model, effort):
    """{italian: english} for every block of a cached chunk with the same glossary, model and prompt. Read before a
    re-extraction, so that blocks whose text did not change are not sent to the model again even if the chunk
    boundaries moved. Blocks that still failed validation are reused too: they were already retried when translated."""
    memo = {}
    for path in sorted((work / "chunks").glob("*.json")):
        out = work / "out" / path.name
        stamp = out.with_suffix(".sha")
        if out.exists() and stamp.exists() and stamp.read_text() == chunk_digest(path.read_text(), glossary, model, effort):
            src, data = json.loads(path.read_text()), json.loads(out.read_text())
            memo.update({v: data[k] for k, v in src.items() if k in data})
    return memo


RETRY_NOTE = ("Some earlier translations were wrong (left in Italian, mixed up, or changed numbers). "
              "Translate each fragment faithfully, one by one.\n")


def translate_blocks(src, model, effort, glossary, known=None):
    """{id: italian} -> {id: english}. Blocks in `known` (id -> english) are taken as they are; the others are sent
    to the model, and those failing validation are retried in small batches, then one at a time."""
    data = dict(known or {})
    todo = {k: v for k, v in src.items() if k not in data}
    if todo:
        data.update(ask(todo, model, effort, glossary))
    for size in (6, 1):
        bad = sorted(check(src, data) & set(todo))  # known blocks were already retried when first translated
        for i in range(0, len(bad), size):
            data.update(ask({k: src[k] for k in bad[i:i + size]}, model, effort, glossary, RETRY_NOTE))
    return data


def is_cached(path, out_dir, digest):
    stamp = (out_dir / path.name).with_suffix(".sha")
    return (out_dir / path.name).exists() and stamp.exists() and stamp.read_text() == digest


def translate_new_blocks(chunks, out_dir, memo, model, effort, glossary, jobs, limit=6000):
    """After a re-extraction: translate the blocks that no earlier run translated, in document order and in batches
    of normal chunk size, and add them to memo. A change touching a few blocks on many pages then costs a few calls
    instead of one call per chunk."""
    new, seen = {}, set(memo)
    for path in chunks:
        if is_cached(path, out_dir, chunk_digest(path.read_text(), glossary, model, effort)):
            continue
        for k, v in json.loads(path.read_text()).items():
            if v not in seen:
                new[k] = v
                seen.add(v)
    batches, cur, size = [], {}, 0
    for k, v in new.items():
        cur[k] = v
        size += len(v)
        if size >= limit:
            batches.append(cur)
            cur, size = {}, 0
    if cur:
        batches.append(cur)
    if not batches:
        return
    print(f"STAGE translating {len(new)} new blocks in {len(batches)} batches", flush=True)
    with ThreadPoolExecutor(jobs) as ex:
        futures = {ex.submit(translate_blocks, b, model, effort, glossary): b for b in batches}
        for i, f in enumerate(as_completed(futures), 1):
            batch, data = futures[f], f.result()
            memo.update({v: data[k] for k, v in batch.items()})
            print(f"PROGRESS {i}/{len(batches)}", flush=True)


def translate_chunk(path, out_dir, model, effort, glossary, memo=None):
    out = out_dir / path.name
    src = json.loads(path.read_text())
    digest = chunk_digest(path.read_text(), glossary, model, effort)
    if is_cached(path, out_dir, digest):
        return  # cached: same source text, glossary and model as when it was translated
    known = {k: memo[v] for k, v in src.items() if v in (memo or {})}  # translated before, in another chunk
    data = translate_blocks(src, model, effort, glossary, known)
    out.write_text(json.dumps(data, ensure_ascii=False))
    out.with_suffix(".sha").write_text(digest)
    left = check(src, data) - set(known)
    if left:
        print(f"WARN {path.name}: {len(left)} block(s) still fail validation: {sorted(left)[:4]}", flush=True)


def page_slice(pdf, spec, dest):
    """Write the pages of `spec` ("5-20", 1-based, inclusive) to dest and return it."""
    import pymupdf
    first, _, last = spec.partition("-")
    doc = pymupdf.open(pdf)
    doc.select(list(range(int(first) - 1, min(int(last or first), len(doc)))))
    doc.save(dest, garbage=3, deflate=True)
    return Path(dest)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--out")
    ap.add_argument("--model", default="sonnet", help="sonnet (default, reference quality), opus (dense text) or haiku (layout tests)")
    ap.add_argument("--effort", default="medium", help="low, medium, high, xhigh or max (model dependent)")
    ap.add_argument("--pages", help="only translate these pages, e.g. 1-20")
    ap.add_argument("--bilingual", action="store_true")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--no-labels", action="store_true", help="skip OCR of text inside figures")
    ap.add_argument("--tag", default="", help="label for this run in eval/history.jsonl")
    args = ap.parse_args()

    pdf = Path(args.pdf)
    work = work_dir(pdf, args.pages)
    work.mkdir(parents=True, exist_ok=True)
    out_pdf = args.out or str(pdf.parent / "translated" / (pdf.stem + ".en.pdf"))
    Path(out_pdf).parent.mkdir(parents=True, exist_ok=True)
    py = [sys.executable, "-u", "-I"]
    if args.pages:
        print(f"STAGE slicing pages {args.pages}", flush=True)
        pdf = page_slice(pdf, args.pages, work / "input.pdf")
    glossary = (ROOT / "glossary.md").read_text()
    memo = known_translations(work, glossary, args.model, args.effort)
    print("STAGE extracting text and figure labels", flush=True)
    extract = [*py, ROOT / "scripts/extract.py", pdf, work]
    subprocess.run(extract + (["--labels"] if labels.available() and not args.no_labels else []), check=True)
    out_dir = work / "out"
    out_dir.mkdir(exist_ok=True)
    chunks = sorted((work / "chunks").glob("*.json"))
    for old in out_dir.glob("*.json"):
        if not (work / "chunks" / old.name).exists():  # left over from an extraction with more chunks
            old.unlink()
            old.with_suffix(".sha").unlink(missing_ok=True)
    if memo:
        print(f"reusing {len(memo)} block translations from the cache", flush=True)
        translate_new_blocks(chunks, out_dir, memo, args.model, args.effort, glossary, args.jobs)
    print(f"STAGE translating {len(chunks)} chunks with {args.model}" + (f" ({args.effort})" if args.effort else ""), flush=True)
    with ThreadPoolExecutor(args.jobs) as ex:
        futures = [ex.submit(translate_chunk, c, out_dir, args.model, args.effort, glossary, memo) for c in chunks]
        for i, f in enumerate(as_completed(futures), 1):
            f.result()
            print(f"PROGRESS {i}/{len(chunks)}", flush=True)
    print("STAGE typesetting the translated PDF", flush=True)
    cmd = [*py, ROOT / "scripts/apply.py", pdf, work, out_pdf]
    subprocess.run(cmd + (["--bilingual"] if args.bilingual else []), check=True)
    print("STAGE scoring", flush=True)
    subprocess.run([*py, ROOT / "scripts/evaluate.py", pdf, work, out_pdf, "--tag", args.tag], check=True)
    # sidecar for the UI: metrics row, pages that need a look, and where the page numbering starts
    fit = json.loads((work / "fit.json").read_text())
    flagged = sorted({int(k.split("_")[0][1:]) + 1 for k, v in fit.items() if v < 0.8})
    first = int(args.pages.split("-")[0]) if args.pages else 1
    metrics = json.loads(Path(ROOT / "eval/history.jsonl").read_text().splitlines()[-1])
    Path(out_pdf + ".json").write_text(json.dumps({"first_page": first, "flagged": flagged, "metrics": metrics,
                                                  "model": args.model, "effort": args.effort, "bilingual": args.bilingual}))
    print(f"DONE {out_pdf}", flush=True)


if __name__ == "__main__":
    main()
