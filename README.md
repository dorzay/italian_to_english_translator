# Italian → English PDF translator

Translates Italian medical and scientific PDFs to English **in place**: the layout, images, bullets, tables and the text *inside*
figures stay where they were. It runs on your Claude subscription through the Claude Code CLI (`claude -p`), so no API key is needed,
and it keeps token use low because the model only ever sees plain text.

Built and tuned on course-notes PDFs: a typeset textbook-style document and a slide-style document whose text boxes and tables are
pictures. The reference run translated a 192-page slide-style document in about 10 minutes.

## Quick start

```sh
brew install uv tesseract            # macOS; on Linux use your package manager
uv sync                              # Python dependencies
uv run scripts/check_setup.py        # verifies Claude Code CLI, tesseract, OCR model, fonts

mkdir -p input && cp ~/my-pdfs/*.pdf input/
uv run scripts/inspect_pdf.py input                 # digital or scan? rough cost
uv run scripts/translate_all.py input               # -> input/translated/NAME.en.pdf
uv run scripts/verify.py input/NAME.pdf input/translated/NAME.en.pdf   # quality gate + pages to look at
uv run scripts/view.py input/translated/NAME.en.pdf                    # read it side by side with the original
```

Prerequisite: [Claude Code](https://claude.com/claude-code) installed and signed in (found on `PATH`, in the VS Code extension, or via `CLAUDE_BIN`).

Single file: `uv run scripts/translate_pdf.py FILE.pdf [--model sonnet|opus|haiku] [--effort medium] [--pages 1-20] [--bilingual] [--no-labels]`.
Defaults (`sonnet`, `medium`) are the reference quality. A partial `--pages` run is a cheap preview.

## Side-by-side viewer

`uv run scripts/view.py input/translated/NAME.en.pdf` opens the Italian original and the English translation in your browser
(the Gradio app has an **Open side-by-side viewer** button that does the same).

Run `uv run scripts/view.py` with no file, or click **Load Files**, to pick the two PDFs from your computer. The viewer shows an
error if they do not match: different page counts, page sizes or numbers in the text.
The browser keeps a copy of the pair you loaded, so a refresh shows it again.

The viewer is also published at <https://dorzay.github.io/italian_to_english_translator/> (no install needed): `viewer/` is a
static site, deployed by GitHub Pages on every push to `master` that changes it. The PDFs stay in the visitor's browser.

- **Italian / Side by side / English** buttons (keys `1` `2` `3`).
- Scrolling, page changes and zoom apply to both sides. Jump with the page box, `←` `→`.
- Zoom with `+` `−` `0` (fit width), the zoom menu, pinch, or Ctrl/Cmd + wheel.
- Text is selectable and the browser's Find (Cmd/Ctrl+F) works, using the bundled PDF.js. Everything stays on your computer:
  the server listens on `127.0.0.1` only.

## Using it with Claude Code

The project skill [`.claude/skills/translate-italian-pdf/SKILL.md`](.claude/skills/translate-italian-pdf/SKILL.md) describes the full flow
(triage, preview, full run, verification, fix loop, delivery). In this repository just ask Claude to *"translate the PDFs in input/"* and it
follows that skill.

## How it works

```
input.pdf ─► extract.py ─► chunks/*.json ─► claude -p ─► out/*.json ─► apply.py ─► output.en.pdf
             text blocks   {id: Italian}    translate    {id: English}  redact + typeset
             + labels.py                    + validate
             picture text
```

1. **Extract** (`extract.py`): PyMuPDF reads every text block with its geometry, font, colour and bold/italic/superscript runs. Blocks
   are joined into paragraphs (text wrapped around an image stays one sentence; list items stay separate) and grouped into chunks of
   about 6,000 characters of `{id: text}`. Ruled tables are read cell by cell (PyMuPDF's lines can run across cells), and
   letter-spaced headings ("C A P I T O L O") are closed up into words. Geometry never goes to the model.
2. **Picture text** (`labels.py`): many PDFs hold text in pictures (anatomy labels, slide text boxes, tables drawn as images). The page is
   rendered with its real text blanked and OCR'd with tesseract in three passes (page layout, sparse labels, background-normalised for
   text on coloured fills). Lines are split at column gaps and gutters into paragraphs and table cells; size, bold and colour are
   estimated from the pixels. Labels on photos are skipped rather than painted over.
3. **Translate** (`translate_pdf.py`): each chunk goes to `claude -p` (no tools, minimal system prompt, glossary included) and is
   cached; when a code change re-extracts a document, blocks whose text did not change reuse their earlier translation, so
   only the changed ones go to the model. A **validator** rejects blocks that are still Italian, implausibly long or short, changed numbers or markup, or copied under
   another id, and retranslates them in small batches. The prompt tells the model about damaged ligatures some PDFs have ("ti" as 6 or ?).
4. **Apply** (`apply.py`, `typeset.py`): original text is redacted (images and vector art untouched) and the English is set line by line
   into the original line slots with bundled PT Serif / Carlito, so wrapped text keeps its shape. Picture text is covered with the
   sampled background and re-set. Short lines may grow sideways, long paragraphs wrap onto free space below, shrinking is the last resort.
5. **Evaluate / verify** (`evaluate.py`, `verify.py`, `qa.py`): objective metrics per run, a pass/review verdict, and side-by-side
   images of the pages that deserve a look. See [docs/EVALUATION.md](docs/EVALUATION.md).

## Repository layout

```
.claude/skills/translate-italian-pdf/   the main skill: how to operate everything
scripts/   check_setup, inspect_pdf, translate_pdf, translate_all, verify, qa      (commands)
           extract, labels, typeset, apply, evaluate, common                       (pipeline)
           view                                                                    (side-by-side viewer)
viewer/    the viewer page (HTML, CSS, JS) and bundled PDF.js
app.py     optional local Gradio UI:  uv run --extra ui app.py
glossary.md   Italian → English terms added to every prompt; grow it as you spot errors
fonts/ tessdata/   bundled PT Serif, Carlito and the tesseract Italian model (see THIRD_PARTY.md)
tests/     uv run pytest   (unit tests and a no-model pipeline test)
docs/EVALUATION.md   metrics, what each change did, lessons, gaps
input/ work/ eval/ translated/   your documents, per-document cache, metrics log, outputs (all git-ignored)
```

## Known limits

- Translation accuracy is not measured automatically; spot-check terminology and extend `glossary.md`.
- Picture text depends on OCR: small or stylised text can be missed or garbled, rotated labels and labels on photos stay Italian,
  and a few narrow image-table cells may still merge.
- A dense paragraph wrapped around a small picture can overflow by a line when its English is longer (flagged by `verify.py`).
- Small inline text (e.g. a size-reduced "(5% dei casi)") is set at the paragraph size; justified text becomes left-aligned.
- Scanned PDFs (no text layer) are skipped; run `ocrmypdf -l ita --skip-text` first (not tested).
- Output fonts are PT Serif / Carlito, close to but not the originals.

## Licence and third-party material

No licence is chosen yet; add one before publishing. Bundled fonts and the OCR model are redistributable, and PyMuPDF is AGPL:
see [THIRD_PARTY.md](THIRD_PARTY.md).
