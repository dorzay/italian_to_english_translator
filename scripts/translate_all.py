"""Translate every digital PDF in a folder, smallest first, one file at a time.

Usage: uv run scripts/translate_all.py FOLDER [--model sonnet] [--effort medium] [--overwrite]
Outputs go to FOLDER/translated/NAME.en.pdf; existing outputs are skipped; scans are skipped.
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from common import inspect_pdf  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()

    folder = Path(args.folder).expanduser()
    (folder / "translated").mkdir(exist_ok=True)
    files = []
    for f in folder.glob("*.pdf"):
        info = inspect_pdf(str(f))
        if not info["digital"]:
            print(f"SKIP (scan) {f.name}", flush=True)
        else:
            files.append((info["chars"], f))
    for chars, f in sorted(files):
        out = folder / "translated" / f"{f.stem}.en.pdf"
        if out.exists() and not args.overwrite:
            print(f"SKIP (exists) {f.name}", flush=True)
            continue
        print(f"START {f.name} ({chars // 1000}k chars)", flush=True)
        t = time.time()
        rc = subprocess.run([sys.executable, "-u", str(ROOT / "scripts/translate_pdf.py"), str(f), "--out", str(out),
                             "--model", args.model, "--effort", args.effort,
                             "--tag", f"batch {args.model}/{args.effort} {f.stem[-14:]}"]).returncode
        print(f"{'DONE' if rc == 0 else 'FAILED'} {f.name} in {(time.time() - t) / 60:.1f} min", flush=True)


if __name__ == "__main__":
    main()
