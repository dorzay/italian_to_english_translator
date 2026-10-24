# Evaluation notes

How quality is measured, what each change did, and what is still unmeasured. Numbers come from runs on five real course-notes
PDFs (two layouts: a typeset textbook-style document and a slide-style document whose text boxes and tables are pictures).

## Metrics (`scripts/evaluate.py`, one row per run in `eval/history.jsonl`, git-ignored)

| Metric | Meaning |
|---|---|
| coverage | translated blocks / all blocks (should be 1.0) |
| overflow, shrunk_pct | blocks that needed more lines than the original had / blocks set below 0.8x font size |
| untranslated | output blocks that still read as Italian |
| ratio_outliers, len_ratio | English/Italian length per block; outliers hint at dropped or invented text |
| fragments_pct | source blocks that end mid-sentence (PDF line splitting; the best predictor of layout trouble) |
| collisions vs collisions_orig | output text lines overlapping an image or another line, against the source's own overlaps. Picture-text blocks are excluded |
| labels | picture-text blocks (figure labels, text boxes, table cells drawn as images) that were translated |

`scripts/verify.py` applies thresholds to these and picks the pages to look at; the reference run met all of them.

## Reference result (192-page slide-style document, sonnet / medium, about 10 minutes)

192 of 192 pages, 3,611 blocks (476 of them picture text), overflow 1, shrunk 0.06%, untranslated 0, collisions 171 (source 217).
All 23 blocks the validator still flags are false positives (ordinals such as "2°" becoming "2nd", decimal commas).

## What each change did

| Change | Effect |
|---|---|
| Translate paragraphs, not PDF fragments; set English line by line in the original line slots (own typesetter with PT Serif / Carlito) | collisions 98 -> 81 on the first test document; wrapped-around-image text keeps its shape |
| Join lines sharing a baseline; split at forced breaks and bullets | collisions 81 -> 29 (source: 30); fixed overlapping sub-bullets |
| Retry blocks the model echoed back in Italian | untranslated 33 -> 0 |
| Work directory keyed by file hash, cache keyed by source+prompt hash | removed cross-document cache contamination |
| Picture text: OCR of the *rendered page with real text blanked* (not the embedded images) | fixed text drawn several times at wrong offsets when a slide image is placed repeatedly with crops |
| Page-layout OCR plus sparse OCR plus a background-normalised pass; split lines at column gaps and gutters; forced-break paragraphs | table cells and side-by-side captions stay separate units; text on saturated fills is found |
| Font size from line width, bold from ink density, colour sampled from pixels | picture text matches the original's look |
| Validator (leftover Italian, length, numbers, tags, duplicated outputs) with small-batch retries | caught a model mix-up that put one block's text under another id |
| Font chosen from the font name, not the PDF serif flag | sans documents are no longer set in a serif face |

## Lessons

- **fragments_pct predicts trouble.** The document with 54% mid-sentence blocks was the worst on every layout metric until merging.
- **Collisions must be read against the source's own.** Sources overlap text and pictures themselves.
- **Metrics miss** wrong alignment, wrong size, lost indentation and garbled labels. Those were all found by looking at pages, so
  `verify.py` renders the flagged pages and an even spread for a human (or Claude) to inspect.
- **Source text can be damaged.** One document's text layer maps the ligatures "ti" and "tt" to 6, ?, A, G, R. The prompt tells the model;
  stronger models repair it well, and ordinary digits inside words must not be treated as numbers by the validator.
- **Haiku** is fine for layout experiments but occasionally echoes Italian or mixes up ids on large batches. **Sonnet at medium effort**
  was the reference quality; Opus reads a little more idiomatic on dense text.
- **Gradio** validates submitted values against the choices a component was built with, so dynamically filled lists need
  `allow_custom_value=True`.

## Known gaps / not measured

- Translation accuracy has no automatic metric. Spot-check terminology and extend `glossary.md`.
- Picture-text OCR has no precision/recall number; labels on photos are deliberately left in Italian.
- Rotated labels stay Italian. A few image-table cells can still merge when their gap is very narrow.
- Scanned PDFs are not handled automatically (run `ocrmypdf -l ita --skip-text` first); not tested.
