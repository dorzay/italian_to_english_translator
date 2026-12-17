# Third-party material bundled in this repository

| Path | What | Licence |
|---|---|---|
| `fonts/PT_Serif-Web-*.ttf` | PT Serif (ParaType) | SIL Open Font License 1.1, see `fonts/OFL-ptserif.txt` |
| `fonts/Carlito-*.ttf` | Carlito, metric-compatible with Calibri (Lukasz Dziedzic) | SIL Open Font License 1.1, see `fonts/OFL-carlito.txt` |
| `tessdata/ita.traineddata` | Tesseract "fast" Italian model (tesseract-ocr/tessdata_fast) | Apache License 2.0 |
| `viewer/pdfjs/` | PDF.js 6.5.438 core and worker (Mozilla, pdfjs-dist), used by the side-by-side viewer | Apache License 2.0, see `viewer/pdfjs/LICENSE` |

Runtime dependencies (not bundled): PyMuPDF (AGPL-3.0 / commercial), NumPy, Pillow, Tesseract OCR, Claude Code CLI.
Note that PyMuPDF is AGPL-licensed: check that this suits how you distribute the project.
