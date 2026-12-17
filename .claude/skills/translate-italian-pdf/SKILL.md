---
name: translate-italian-pdf
description: Translate Italian medical or scientific PDFs to English while keeping the layout, images and text inside figures in place. Use when the user gives one or more Italian PDFs (or a folder of them) and wants English versions, or asks to re-run, improve or check such a translation.
---

# Translate Italian PDFs to English, layout preserved

The scripts in this repository do all the mechanical work (extraction, OCR of text inside pictures, typesetting, checks).
Claude's job is to **run them in the right order, judge the result, and fix what the checks cannot see**. The translation itself is
done by `claude -p` calls started by `scripts/translate_pdf.py` (the user's Claude subscription, no API key), not in this conversation.

## Golden rules (they keep tokens low and results stable)

1. **Never read a PDF's text into the conversation and never translate chunks yourself.** The scripts do it.
2. **Look at pages only through `scripts/verify.py` sheets** (original left, translation right). About 10-15 images per document is enough.
3. **Use the defaults** (`sonnet`, effort `medium`, picture-text OCR on, validator on): they reproduced the reference result, a 192-page
   slide-style document: 192/192 pages, overflow 1, shrunk 0.06%, untranslated 0, collisions below the source's own, in about 10 minutes.
4. **Never overwrite an existing translation until the new one passes `verify.py`** (keep a copy, then replace).
5. **Run from the repository root**, with `uv run` for every script.

## Flow

### 0. Setup check (first use, or when anything fails)
```sh
uv run scripts/check_setup.py          # Claude CLI, tesseract, Italian OCR model, fonts, Python modules
```
Missing pieces print the fix (`brew install uv tesseract`, `uv sync`). Claude Code must be signed in.

### 1. Triage the input
```sh
uv run scripts/inspect_pdf.py path/to/file.pdf      # or a folder
```
- `digital`: continue. `SCAN`: the PDF has no text layer. Tell the user; scans need `ocrmypdf -l ita --skip-text in.pdf out.pdf` first
  (installed separately, not tested here) and are skipped by the batch script.
- Note the estimated model calls and tokens; mention them to the user for big files (the reference 477k-character document is about
  80 calls and 130k tokens each way).

### 2. Preview a few pages (cheap, always do it for a new document type)
```sh
uv run scripts/translate_pdf.py FILE.pdf --pages 1-5 --out work/preview.pdf
uv run scripts/verify.py FILE.pdf work/preview.pdf --pages 1-5 --sheet-dir work/review
```
Open the PNGs from `work/review/` and check: text sits where it did, figure labels are translated and readable, bullets and numbering
are intact, nothing is drawn twice. If the preview is wrong, fix the cause (see section 5) before spending a full run.
Use `--model haiku --effort low` for pure layout experiments; judge translation quality only on `sonnet` or `opus`.

### 3. Full run
One file:
```sh
uv run scripts/translate_pdf.py FILE.pdf            # -> translated/FILE.en.pdf next to the input (+ FILE.en.pdf.json)
```
A folder (smallest first, skips scans and files that already have output):
```sh
uv run scripts/translate_all.py FOLDER              # add --overwrite to redo, --model/--effort to change
```
Run it in the background and watch the log: stages are `extracting`, `translating N chunks` with `PROGRESS i/N`, `typesetting`, `scoring`,
then `DONE`. Roughly 3 minutes for 60 pages, 10 minutes for 190 pages. Progress is cached per chunk in `work/<name>-<hash>/` (and reused per block after an extraction change), so after
any interruption **run the same command again** and it resumes. Lines starting `WARN` are normal in small numbers (shrunk blocks, a
block the validator still doubts; the validator wrongly flags ordinals like 2° and decimal commas).

### 4. Verify (this is the quality gate)
```sh
uv run scripts/verify.py FILE.pdf translated/FILE.en.pdf
```
It prints `PASS (automatic checks)` or `REVIEW NEEDED` with reasons, lists the pages worth looking at, and renders them to `work/review/`.
Automatic bar: same page count, no page that lost its text, 0 untranslated blocks, overflow at most 3 per 100 pages, shrunk blocks at most 2 or
0.5%, added collisions small, page text length within 0.6-1.5x of the median.
Then **look at the rendered pages** (flagged ones first, then the spread). Things the numbers cannot see, to look for:
- text drawn twice, or Italian showing through under English;
- table cells merged, wrong alignment, tiny or oversized picture text;
- a paragraph carrying another paragraph's text (the validator catches most, but look at flagged pages);
- stray `?`, digits inside words or odd capitals (damaged ligatures in the source that the model copied);
- terminology that is wrong for the field.

### 5. Fix loop (change one thing, re-test on the page range, then redo the file)
| Symptom | Likely cause | Action |
|---|---|---|
| Wrong or inconsistent medical terms | model choice, missing glossary entry | add `Italian -> English` lines to `glossary.md`, rerun (changing the glossary or model retranslates everything; test with `--pages`) |
| Text reads rough or literal | model too small | rerun that file with `--model opus --effort high` (cache is per model) |
| Source text damaged (`Pneumopa6e`) | broken ligatures in the PDF | already handled in the prompt; if output still has `?`/digits, rerun with `opus` |
| Picture text missing or garbled on a page | OCR limits | acceptable for photos (left in Italian on purpose); if systematic, inspect `scripts/labels.py` constants (thresholds, `COLUMN_GAP`) |
| Overlapping or duplicated text | extraction/typesetting bug | reproduce with `--pages N-N --model haiku --effort low`, inspect `work/<name>-<hash>/blocks.json`, fix the script, add a test in `tests/`, run `uv run pytest` |
| A run fails mid-way | rate limit or timeout | run the same command again |
| Output is far slower than expected | opus/high on a big file | prefer sonnet/medium for bulk, opus only for hard files |

After code changes run `uv run pytest` (no model calls) and re-verify one earlier document to catch regressions.

### 6. Deliver
Report to the user: output path(s), page counts, the verify verdict and key numbers, what you looked at, known imperfections you saw,
and the model used. Mention anything skipped (scans) and offer an Opus re-run for files that read rough. Do not claim translation accuracy
beyond what was checked: there is no automatic accuracy metric.

## Optional

- `uv run scripts/view.py FILE.en.pdf` opens the original and the translation side by side in the browser (synced scroll and
  zoom, Italian / Side by side / English buttons). Offer it at delivery; it runs until stopped, so start it in the background.
- `--bilingual` interleaves each translated page with its original (uses page copying; may fail on damaged PDFs).
- `--no-labels` skips picture-text OCR (faster, leaves figure text in Italian).
- Local UI: `uv run --extra ui app.py` (folder picker, cost preview, model and effort choice, side-by-side review).
- `eval/history.jsonl` collects one metrics row per run (`--tag "what changed"`); see `docs/EVALUATION.md` for the metrics and lessons.

## Where things live

`scripts/` pipeline (`extract` -> `labels` -> `translate_pdf` -> `apply` + `typeset` -> `evaluate` -> `verify`), `glossary.md` term list,
`fonts/` and `tessdata/` bundled assets, `work/` per-document cache (git-ignored, safe to delete, deleting it forces a re-translation),
`tests/` unit and pipeline tests.
