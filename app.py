"""Local UI for the Italian -> English PDF translator.  Run: uv run app.py"""
import atexit
import json
import os
import signal
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

import gradio as gr
import pymupdf

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
from common import inspect_pdf, original_for, sidecar  # noqa: E402

DEFAULT_FOLDER = os.environ.get("TRANSLATOR_FOLDER", str(ROOT / "input"))  # put the PDFs you want translated here
MODELS = ["sonnet", "opus", "haiku"]
EFFORTS = ["medium", "high", "low", "xhigh", "max"]
CHARS_PER_CHUNK, CHARS_PER_TOKEN = 5500, 3.6
proc = {"p": None}
viewer = {"p": None}  # the side-by-side viewer server, one at a time
atexit.register(lambda: viewer["p"] and viewer["p"].poll() is None and viewer["p"].terminate())


@lru_cache(maxsize=64)
def facts(path, mtime):
    return inspect_pdf(path)


def out_path(folder, name, pages=""):
    stem = Path(name).stem + (f".p{pages}" if pages else "")
    return Path(folder) / "translated" / f"{stem}.en.pdf"


def scan(folder):
    """Rows for the table and the list of translatable (digital) files."""
    rows, digital = [], []
    for f in sorted(Path(folder).expanduser().glob("*.pdf")):
        try:
            info = facts(str(f), f.stat().st_mtime)
        except Exception as e:  # unreadable file
            rows.append([f.name, "?", "?", f"error: {str(e)[:40]}"])
            continue
        if not info["digital"]:
            status = "scan (skipped)"
        else:
            status = "translated" if out_path(folder, f.name).exists() else "new"
            digital.append(f.name)
        rows.append([f.name, info["pages"], round(info["chars"] / 1000), status])
    return rows, digital


def refresh(folder):
    Path(folder).expanduser().mkdir(parents=True, exist_ok=True)
    rows, digital = scan(folder)
    new = [n for n, r in zip([r[0] for r in rows], rows) if r[3] == "new"]
    return rows, gr.update(choices=digital, value=new), review_choices(folder)


def estimate(folder, names, pages):
    if not names:
        return "Select at least one file."
    chars = 0
    for n in names:
        info = facts(str(Path(folder).expanduser() / n), (Path(folder).expanduser() / n).stat().st_mtime)
        share = 1.0
        if pages:
            a, _, b = pages.partition("-")
            share = (int(b or a) - int(a) + 1) / info["pages"]
        chars += info["chars"] * min(share, 1.0)
    chunks = max(1, round(chars / CHARS_PER_CHUNK))
    tokens = chars / CHARS_PER_TOKEN
    return (f"About {chars / 1000:,.0f}k characters, {chunks} model calls, roughly {tokens / 1000:,.0f}k tokens in "
            f"and {tokens / 1000:,.0f}k out (figure labels add a little).")


def bar(done, total, width=24):
    n = int(width * done / total) if total else 0
    return "█" * n + "░" * (width - n)


def run(folder, names, model, effort, pages, bilingual, labels, overwrite):
    folder = Path(folder).expanduser()
    if not names:
        yield "", "Nothing selected."
        return
    log, status = "", ""
    (folder / "translated").mkdir(exist_ok=True)
    for i, name in enumerate(names, 1):
        out = out_path(folder, name, pages)
        head = f"[{i}/{len(names)}] {name}"
        if out.exists() and not overwrite:
            log += f"{head}: output exists, skipped (tick 'Re-translate' to redo)\n"
            yield log, status
            continue
        cmd = [sys.executable, "-u", str(ROOT / "scripts/translate_pdf.py"), str(folder / name), "--out", str(out),
               "--model", model, "--effort", effort, "--tag", f"ui {model}/{effort} {name[-20:]}"]
        if pages:
            cmd += ["--pages", pages]
        if bilingual:
            cmd += ["--bilingual"]
        if not labels:
            cmd += ["--no-labels"]
        log += f"{head}\n"
        proc["p"] = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     start_new_session=True, cwd=ROOT)
        stage = ""
        try:
            for line in proc.get("p").stdout:
                line = line.rstrip()
                if line.startswith("STAGE"):
                    stage = line[6:]
                    log += f"  {stage}\n"
                elif line.startswith("PROGRESS"):
                    d, t = map(int, line.split()[1].split("/"))
                    status = f"**{head}** — {stage}\n\n`{bar(d, t)}` {d}/{t}"
                elif line.startswith("WARN") or "Error" in line or "Traceback" in line:
                    log += f"  {line}\n"
                yield log, status or f"**{head}** — {stage}"
        finally:
            if proc["p"] and proc["p"].poll() is None:
                os.killpg(proc["p"].pid, signal.SIGTERM)
            rc = proc["p"].wait()
        if rc == 0:
            m = json.loads(Path(str(out) + ".json").read_text())["metrics"]
            log += (f"  done: {m['blocks']} blocks, {m.get('labels', 0)} figure labels, overflow {m['overflow']}, "
                    f"shrunk {m['shrunk_pct']}%, untranslated {m['untranslated']}\n")
        else:
            log += f"  FAILED (exit {rc}); finished chunks are cached, run again to resume\n"
        yield log, status
    yield log + "All done.\n", "Finished."


def stop():
    p = proc.get("p")
    if p and p.poll() is None:
        os.killpg(p.pid, signal.SIGTERM)
    return "Stopped. Finished chunks are kept; start again to resume."


def review_choices(folder):
    outs = sorted((Path(folder).expanduser() / "translated").glob("*.en.pdf"))
    return gr.update(choices=[o.name for o in outs], value=outs[0].name if outs else None)


def translated_path(folder, translated):
    return Path(folder).expanduser() / "translated" / translated


def show(folder, translated, page):
    if not translated:
        return None, gr.update(), None
    t = translated_path(folder, translated)
    meta = sidecar(t)
    o = original_for(t)
    td = pymupdf.open(t)
    page = max(1, min(int(page), len(td)))
    pix_t = td[page - 1].get_pixmap(dpi=90)
    sheet = pymupdf.open()
    if o.exists():
        od = pymupdf.open(o)
        pix_o = od[meta["first_page"] - 2 + page].get_pixmap(dpi=90)
        pg = sheet.new_page(width=pix_o.width + pix_t.width, height=max(pix_o.height, pix_t.height))
        pg.insert_image(pymupdf.Rect(0, 0, pix_o.width, pix_o.height), pixmap=pix_o)
        pg.insert_image(pymupdf.Rect(pix_o.width, 0, pix_o.width + pix_t.width, pix_t.height), pixmap=pix_t)
    else:
        pg = sheet.new_page(width=pix_t.width, height=pix_t.height)
        pg.insert_image(pg.rect, pixmap=pix_t)
    png = Path(tempfile.gettempdir()) / "translator_review.png"
    sheet[0].get_pixmap(dpi=72).save(png)
    flagged = meta.get("flagged", [])
    note = f"{len(td)} pages. Pages needing a look: {', '.join(map(str, flagged)) or 'none'}"
    return str(png), gr.update(maximum=len(td), info=note), str(t)


def jump_flagged(folder, translated, page):
    flagged = sidecar(translated_path(folder, translated))["flagged"] if translated else []
    nxt = next((p for p in flagged if p > int(page)), flagged[0] if flagged else page)
    return nxt


def open_viewer(folder, translated):
    """Start scripts/view.py for this file (it opens the browser) and link to it."""
    if not translated:
        return "Pick a translated file first."
    if viewer["p"] and viewer["p"].poll() is None:
        viewer["p"].terminate()  # one viewer at a time
    viewer["p"] = subprocess.Popen([sys.executable, str(ROOT / "scripts/view.py"), str(translated_path(folder, translated))],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    first = viewer["p"].stdout.readline().strip()  # the URL, or the reason it could not start
    if not first.startswith("http"):
        return f"Could not open the viewer: {first or 'it stopped without a message'}"
    return f"Opened in your browser: [{first}]({first}) (Italian, side by side, English; synced scrolling and zoom)"


with gr.Blocks(title="Italian → English PDF translator") as demo:
    gr.Markdown("# Italian → English PDF translator\nKeeps layout, images and figure labels. "
                "Translation runs through your Claude plan (`claude -p`).")
    with gr.Tab("Translate"):
        with gr.Row():
            folder = gr.Textbox(DEFAULT_FOLDER, label="Folder with PDFs", scale=4)
            refresh_btn = gr.Button("Refresh", scale=1)
        table = gr.Dataframe(headers=["File", "Pages", "Text (k chars)", "Status"], interactive=False)
        # allow_custom_value: the choices are filled in after load, and Gradio rejects values not in the initial list
        names = gr.Dropdown(multiselect=True, allow_custom_value=True, label="Translate these (scans are not listed)")
        with gr.Row():
            model = gr.Dropdown(MODELS, value="sonnet", label="Model")
            effort = gr.Dropdown(EFFORTS, value="medium", label="Effort")
            pages = gr.Textbox(label="Pages (optional, e.g. 1-20)", placeholder="all")
        with gr.Row():
            bilingual = gr.Checkbox(False, label="Also add the original pages (bilingual)")
            labels = gr.Checkbox(True, label="Translate text inside figures")
            overwrite = gr.Checkbox(False, label="Re-translate if output exists")
        est = gr.Markdown()
        with gr.Row():
            go = gr.Button("Translate selected", variant="primary")
            stop_btn = gr.Button("Stop")
        status = gr.Markdown()
        log = gr.Textbox(label="Log", lines=12, autoscroll=True, interactive=False)
    with gr.Tab("Review"):
        with gr.Row():
            which = gr.Dropdown(allow_custom_value=True, label="Translated file", scale=3)
            page = gr.Slider(1, 100, value=1, step=1, label="Page", scale=3)
            flag_btn = gr.Button("Next flagged page", scale=1)
            viewer_btn = gr.Button("Open side-by-side viewer", variant="primary", scale=1)
        viewer_note = gr.Markdown()
        view = gr.Image(label="Original (left) | Translation (right)", show_label=True)
        dl = gr.File(label="Download translated PDF")

    refresh_btn.click(refresh, folder, [table, names, which])
    demo.load(refresh, folder, [table, names, which])
    for c in (names, pages, folder):
        c.change(estimate, [folder, names, pages], est)
    ev = go.click(run, [folder, names, model, effort, pages, bilingual, labels, overwrite], [log, status])
    stop_btn.click(stop, None, status, cancels=[ev])
    ev.then(refresh, folder, [table, names, which])
    for c in (which, page):
        c.change(show, [folder, which, page], [view, page, dl])
    flag_btn.click(jump_flagged, [folder, which, page], page)
    viewer_btn.click(open_viewer, [folder, which], viewer_note)

if __name__ == "__main__":
    demo.queue(default_concurrency_limit=1).launch(server_name="127.0.0.1", inbrowser=True)
