// Side-by-side viewer: Italian original and English translation, one scroll position and one zoom for both.
import * as pdfjsLib from "./pdfjs/pdf.min.mjs";
import { difference } from "./compare.js";
import { loadPair, savePair } from "./store.js";

pdfjsLib.GlobalWorkerOptions.workerSrc = "./pdfjs/pdf.worker.min.mjs";

const PAD = 16; // around the page column, px
const GAP = 12; // between pages, px
const MIN_SCALE = 0.25;
const MAX_SCALE = 4;
const STEPS = [0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4];
document.documentElement.style.setProperty("--pad", `${PAD}px`);
document.documentElement.style.setProperty("--page-gap", `${GAP}px`);

const $ = (sel) => document.querySelector(sel);
const main = $("#panes");
const message = $("#message");
const pageInput = $("#page");
const zoomSelect = $("#zoom");

const state = {
  mode: localStorage.getItem("viewer.mode") || "both", // "it" | "both" | "en"
  zoom: localStorage.getItem("viewer.zoom") || "page-width", // "page-width" | "page-fit" | number as text
  scale: 1,
  current: 0, // index into the shown pages
  count: 0,
  labels: [], // page number shown to the user for each index (the original's numbering)
};

class Pane {
  constructor(el, doc, pageNumbers) {
    this.el = el;
    this.scroller = el.querySelector(".scroller");
    this.container = el.querySelector(".pages");
    this.doc = doc;
    this.numbers = pageNumbers; // 1-based page numbers in this PDF, one per shown page
    this.pages = [];
    this.tops = [];
    this.expected = null; // scroll position we set ourselves: its scroll event is not echoed back
  }

  async init() {
    const sizes = await Promise.all(this.numbers.map(async (n) => {
      const vp = (await this.doc.getPage(n)).getViewport({ scale: 1 });
      return { w: vp.width, h: vp.height };
    }));
    this.pages = sizes.map((size, i) => {
      const div = document.createElement("div");
      div.className = "page";
      div.dataset.index = i;
      const text = document.createElement("div");
      text.className = "textLayer";
      div.append(text);
      this.container.append(div);
      return { ...size, div, text, canvas: null, task: null, renderedScale: 0, visible: false, textBuilt: false };
    });
    this.observer = new IntersectionObserver((entries) => {
      for (const e of entries) {
        const page = this.pages[e.target.dataset.index];
        page.visible = e.isIntersecting;
        if (page.visible) this.render(page);
        else this.release(page);
      }
    }, { root: this.scroller, rootMargin: "100% 0px" }); // one screen above and below
    for (const p of this.pages) this.observer.observe(p.div);
  }

  get shown() { return this.el.offsetParent !== null; }
  get maxWidth() { return Math.max(...this.pages.map((p) => p.w)); }
  get maxHeight() { return Math.max(...this.pages.map((p) => p.h)); }

  // Positions come from the page sizes, not from the DOM, so a hidden pane can be scrolled into place too.
  // Each page's slot starts at the gap above it: going to a page leaves that gap visible.
  layout(scale) {
    let y = PAD;
    this.tops = this.pages.map((p, i) => {
      const top = y - (i ? GAP : PAD);
      p.div.style.width = `${Math.floor(p.w * scale)}px`;
      p.div.style.height = `${Math.floor(p.h * scale)}px`;
      p.div.style.setProperty("--scale-factor", scale);
      y += Math.floor(p.h * scale) + GAP;
      return top;
    });
    this.end = y - GAP + PAD;
  }

  slotHeight(i) { return (this.tops[i + 1] ?? this.end) - this.tops[i]; }

  // where the view is: page index, fraction down that page, and horizontal position (0..1)
  anchor() {
    if (!this.tops.length) return { i: state.current, f: 0, x: 0.5 }; // not laid out yet
    const y = this.scroller.scrollTop;
    let i = 0;
    while (i + 1 < this.tops.length && this.tops[i + 1] <= y) i++;
    const room = this.scroller.scrollWidth - this.scroller.clientWidth;
    const f = Math.min(1, Math.max(0, (y - this.tops[i]) / this.slotHeight(i)));
    return { i, f, x: room > 0 ? this.scroller.scrollLeft / room : 0.5 };
  }

  scrollTo({ i, f = 0, x = 0.5 }) {
    if (!this.tops.length) return;
    i = Math.max(0, Math.min(i, this.tops.length - 1));
    const room = this.scroller.scrollWidth - this.scroller.clientWidth;
    this.scroller.scrollTop = this.tops[i] + f * this.slotHeight(i);
    this.scroller.scrollLeft = x * Math.max(0, room);
    this.expected = { top: this.scroller.scrollTop, left: this.scroller.scrollLeft };
  }

  // the page most of the reader's attention is on: the one at a third of the window's height
  currentIndex() {
    const y = this.scroller.scrollTop + this.scroller.clientHeight / 3;
    let i = 0;
    while (i + 1 < this.tops.length && this.tops[i + 1] <= y) i++;
    return i;
  }

  async render(page) {
    this.buildText(page);
    if (page.renderedScale === state.scale) return;
    const scale = state.scale;
    page.task?.cancel();
    const pdfPage = await this.doc.getPage(this.numbers[page.div.dataset.index]);
    const outputScale = Math.min(window.devicePixelRatio || 1, 2);
    const viewport = pdfPage.getViewport({ scale: scale * outputScale });
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(viewport.width);
    canvas.height = Math.floor(viewport.height);
    page.task = pdfPage.render({ canvas, viewport });
    try {
      await page.task.promise;
    } catch (err) {
      if (err?.name === "RenderingCancelledException") return;
      throw err;
    }
    if (scale !== state.scale || !page.visible) return; // zoomed or scrolled away meanwhile
    page.canvas?.remove();
    page.div.prepend(canvas); // under the text layer
    page.canvas = canvas;
    page.renderedScale = scale;
  }

  release(page) {
    page.task?.cancel();
    if (page.canvas) {
      page.canvas.width = page.canvas.height = 0; // give the memory back now
      page.canvas.remove();
      page.canvas = null;
    }
    page.renderedScale = 0;
  }

  // the text layer does not depend on the zoom (it scales with --scale-factor), so it is built once
  async buildText(page) {
    if (page.textBuilt) return;
    page.textBuilt = true;
    const pdfPage = await this.doc.getPage(this.numbers[page.div.dataset.index]);
    const layer = new pdfjsLib.TextLayer({
      textContentSource: pdfPage.streamTextContent(),
      container: page.text,
      viewport: pdfPage.getViewport({ scale: 1 }),
    });
    await layer.render();
    const end = document.createElement("div");
    end.className = "endOfContent";
    page.text.append(end);
  }

  rerenderVisible() {
    for (const p of this.pages) if (p.visible) this.render(p);
  }
}

let panes = [];
const visiblePanes = () => panes.filter((p) => p.shown);

// ---------- scroll sync ----------
let leader = null;
let pending = false;

function onScroll(pane) {
  const e = pane.expected;
  if (e && Math.abs(pane.scroller.scrollTop - e.top) <= 1 && Math.abs(pane.scroller.scrollLeft - e.left) <= 1) {
    pane.expected = null; // our own scrollTo: do not bounce it back
    return;
  }
  pane.expected = null;
  leader = pane;
  if (pending) return;
  pending = true;
  requestAnimationFrame(() => {
    pending = false;
    const a = leader.anchor();
    for (const other of visiblePanes()) if (other !== leader) other.scrollTo(a);
    setCurrent(leader.currentIndex());
  });
}

function anchorNow() {
  const shown = visiblePanes();
  const from = shown.includes(leader) ? leader : shown[0];
  return from ? from.anchor() : { i: state.current, f: 0, x: 0.5 };
}

function scrollAll(a) {
  for (const p of visiblePanes()) p.scrollTo(a);
  setCurrent(a.i);
}

// ---------- pages ----------
function setCurrent(i) {
  const changed = i !== state.current;
  state.current = i;
  if (document.activeElement !== pageInput) pageInput.value = state.labels[i] ?? i + 1;
  if (changed) history.replaceState(null, "", `#page=${state.labels[i] ?? i + 1}`); // Safari limits how often
}

function goTo(i) {
  if (!state.count) return;
  scrollAll({ i: Math.max(0, Math.min(i, state.count - 1)), f: 0, x: anchorNow().x });
}

function indexForLabel(label) {
  const i = state.labels.indexOf(label);
  if (i >= 0) return i;
  return label < state.labels[0] ? 0 : state.count - 1;
}

// ---------- zoom ----------
function computeScale(zoom) {
  const shown = visiblePanes();
  if (!shown.length) return state.scale;
  const width = shown[0].scroller.clientWidth - 2 * PAD;
  const maxW = Math.max(...shown.map((p) => p.maxWidth));
  if (zoom === "page-width") return width / maxW;
  if (zoom === "page-fit") {
    const maxH = Math.max(...shown.map((p) => p.maxHeight));
    return Math.min(width / maxW, (shown[0].scroller.clientHeight - 2 * PAD) / maxH);
  }
  return Number(zoom);
}

let renderTimer = null;

function applyZoom(zoom, { keep = anchorNow(), deferRender = false } = {}) {
  const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, computeScale(zoom)));
  state.zoom = String(zoom);
  state.scale = scale;
  localStorage.setItem("viewer.zoom", state.zoom);
  for (const p of panes) p.layout(scale);
  scrollAll(keep);
  showZoom();
  clearTimeout(renderTimer);
  // while pinching, the canvases are only stretched; they are redrawn once the zoom settles
  renderTimer = setTimeout(() => panes.forEach((p) => p.rerenderVisible()), deferRender ? 180 : 0);
}

function showZoom() {
  const preset = [...zoomSelect.options].find((o) => o.value === state.zoom && !o.hidden);
  const custom = zoomSelect.querySelector('option[value="custom"]');
  if (preset) {
    zoomSelect.value = state.zoom;
    custom.hidden = true;
  } else {
    custom.hidden = false;
    custom.textContent = `${Math.round(state.scale * 100)}%`;
    zoomSelect.value = "custom";
  }
}

function zoomStep(direction) {
  const s = state.scale;
  const next = direction > 0 ? STEPS.find((z) => z > s + 0.001) : [...STEPS].reverse().find((z) => z < s - 0.001);
  if (next) applyZoom(next);
}

// ---------- view mode ----------
function setMode(mode) {
  const keep = anchorNow();
  state.mode = mode;
  localStorage.setItem("viewer.mode", mode);
  main.dataset.mode = mode;
  for (const b of document.querySelectorAll(".modes button")) b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
  applyZoom(state.zoom, { keep }); // a fit zoom depends on the pane width
}

// ---------- opening files ----------
let docs = [];
let served = "null"; // what view.py was started with; a stored pair only replaces that same start

const openPdf = (source) => pdfjsLib.getDocument(source).promise;

// replace whatever is shown with these two documents
async function show({ itDoc, enDoc, itName, enName, itPages, enPages }) {
  for (const p of panes) {
    p.observer.disconnect();
    for (const page of p.pages) p.release(page);
    p.container.replaceChildren();
  }
  for (const d of docs) if (d !== itDoc && d !== enDoc) d.loadingTask.destroy();
  docs = [itDoc, enDoc];
  leader = null;
  state.count = 0;
  $("#pane-it .name").textContent = itName;
  $("#pane-en .name").textContent = enName;
  document.title = `${enName} – Italian ↔ English`;
  panes = [new Pane($("#pane-it"), itDoc, itPages), new Pane($("#pane-en"), enDoc, enPages)];
  await Promise.all(panes.map((p) => p.init()));

  state.count = itPages.length;
  state.labels = itPages;
  state.current = 0;
  pageInput.min = pageInput.value = itPages[0];
  pageInput.max = itPages[state.count - 1];
  $("#count").textContent = `/ ${itPages[state.count - 1]}`;
  message.hidden = true;
  setMode(["it", "both", "en"].includes(state.mode) ? state.mode : "both");
  goTo(0);
  backgroundText(panes);
}

async function openChosen(itFile, enFile, { remember = true } = {}) {
  const load = async (file, label) => {
    try {
      return await openPdf({ data: await file.arrayBuffer() });
    } catch {
      throw new Error(`The ${label} file “${file.name}” could not be read as a PDF.`);
    }
  };
  const [itDoc, enDoc] = await Promise.all([load(itFile, "Italian"), load(enFile, "English")]);
  const problem = itDoc.fingerprints[0] === enDoc.fingerprints[0] && itFile.size === enFile.size && itFile.name === enFile.name
    ? "You chose the same file twice."
    : await difference(itDoc, enDoc);
  if (problem) {
    itDoc.loadingTask.destroy();
    enDoc.loadingTask.destroy();
    throw new Error(problem);
  }
  const pages = Array.from({ length: itDoc.numPages }, (_, i) => i + 1);
  if (remember) {
    history.replaceState(null, "", location.pathname);
    // a full disk or a private window must not stop the files from opening
    await savePair({ it: itFile, en: enFile, served }).catch((err) => console.warn("not stored:", err));
  }
  await show({ itDoc, enDoc, itName: itFile.name, enName: enFile.name, itPages: pages, enPages: pages });
}

function wireDialog() {
  const dialog = $("#open-dialog");
  const error = $("#open-error");
  const submit = $("#open-form .primary");
  const ask = () => {
    error.hidden = true;
    $("#open-cancel").hidden = !panes.length; // nothing to go back to before the first files
    dialog.showModal();
  };
  $("#open-files").addEventListener("click", ask);
  $("#open-cancel").addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (e) => { if (!panes.length) e.preventDefault(); });
  for (const input of dialog.querySelectorAll("input")) input.addEventListener("change", () => { error.hidden = true; });
  $("#open-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    error.hidden = true;
    submit.disabled = true;
    submit.textContent = "Checking…";
    try {
      await openChosen($("#file-it").files[0], $("#file-en").files[0]);
      dialog.close();
    } catch (err) {
      console.warn(err);
      error.textContent = err.message || String(err);
      error.hidden = false;
    } finally {
      submit.disabled = false;
      submit.textContent = "Open";
    }
  });
  return ask;
}

// ---------- start ----------
async function start() {
  for (const [i, el] of [...document.querySelectorAll(".scroller")].entries()) {
    el.addEventListener("scroll", () => { if (panes[i]) onScroll(panes[i]); }, { passive: true });
  }
  wireControls();
  const ask = wireDialog();
  // view.py says which files it was started with; on a static host (no server) there is no meta.json
  const res = await fetch("meta.json").catch(() => null);
  const meta = res?.ok ? await res.json() : null;
  served = JSON.stringify(meta && [meta.original.name, meta.translated.name]);
  const fromHash = Number(new URLSearchParams(location.hash.slice(1)).get("page"));
  const stored = await loadPair().catch(() => null);
  let restored = false;
  if (stored && stored.served === served) {
    try {
      await openChosen(stored.it, stored.en, { remember: false });
      restored = true;
    } catch (err) {
      console.warn("stored files could not be opened:", err);
    }
  }
  if (!restored) {
    if (!meta) { // started without files: ask for them
      message.hidden = true;
      ask();
      return;
    }
    const [itDoc, enDoc] = await Promise.all([openPdf({ url: "original.pdf" }), openPdf({ url: "translated.pdf" })]);
    await show({ itDoc, enDoc, itName: meta.original.name, enName: meta.translated.name,
      itPages: meta.original.pages, enPages: meta.translated.pages });
  }
  if (fromHash) goTo(indexForLabel(fromHash));
}

// text layers for every page, a few at a time, so the browser's Find (Cmd/Ctrl+F) sees the whole document
async function backgroundText(mine) {
  for (let i = 0; i < state.count; i++) {
    if (mine !== panes) return; // other files were opened meanwhile
    for (const p of mine) await p.buildText(p.pages[i]);
    if (i % 8 === 7) await new Promise((r) => setTimeout(r, 0));
  }
}

function wireControls() {
  for (const b of document.querySelectorAll(".modes button")) b.addEventListener("click", () => setMode(b.dataset.mode));
  $("#prev").addEventListener("click", () => goTo(state.current - 1));
  $("#next").addEventListener("click", () => goTo(state.current + 1));
  pageInput.addEventListener("change", () => {
    const label = parseInt(pageInput.value, 10);
    if (Number.isFinite(label)) goTo(indexForLabel(label));
    pageInput.value = state.labels[state.current];
  });
  pageInput.addEventListener("keydown", (e) => { if (e.key === "Enter") pageInput.blur(); });
  zoomSelect.addEventListener("change", () => { if (zoomSelect.value !== "custom") applyZoom(zoomSelect.value); });
  $("#zoom-in").addEventListener("click", () => zoomStep(1));
  $("#zoom-out").addEventListener("click", () => zoomStep(-1));

  // pinch or Ctrl/Cmd + wheel zooms both panes instead of the whole page
  main.addEventListener("wheel", (e) => {
    if (!e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    const delta = Math.max(-25, Math.min(25, e.deltaY)); // a mouse notch is ~100, a pinch step a few units
    applyZoom(state.scale * Math.exp(-delta * 0.01), { deferRender: true });
  }, { passive: false });
  let gestureStart = 1;
  main.addEventListener("gesturestart", (e) => { e.preventDefault(); gestureStart = state.scale; });
  main.addEventListener("gesturechange", (e) => { e.preventDefault(); applyZoom(gestureStart * e.scale, { deferRender: true }); });

  document.addEventListener("keydown", (e) => {
    const typing = e.target.closest("input, select, textarea");
    if (typing || e.altKey) return;
    if ((e.ctrlKey || e.metaKey) && ["=", "+", "-", "0"].includes(e.key)) {
      e.preventDefault(); // browser zoom would scale the toolbar too
      if (e.key === "0") applyZoom("page-width"); else zoomStep(e.key === "-" ? -1 : 1);
      return;
    }
    if (e.ctrlKey || e.metaKey) return;
    const actions = {
      ArrowLeft: () => goTo(state.current - 1), ArrowRight: () => goTo(state.current + 1),
      "+": () => zoomStep(1), "=": () => zoomStep(1), "-": () => zoomStep(-1), 0: () => applyZoom("page-width"),
      1: () => setMode("it"), 2: () => setMode("both"), 3: () => setMode("en"),
    };
    if (actions[e.key]) { e.preventDefault(); actions[e.key](); }
  });

  let resizeTimer = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { if (state.zoom.startsWith("page-")) applyZoom(state.zoom); }, 120);
  });
}

start().catch((err) => {
  console.error(err);
  message.textContent = `Could not open the PDFs: ${err.message || err}`;
  message.hidden = false;
});
