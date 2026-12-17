// Is the second PDF a translation of the first? A translation keeps the page count, the page sizes and the numbers.
const SAMPLES = 12;
const MIN_SHARED = 0.6; // share of numbers two matching files have in common on the sampled pages
const MIN_NUMBERS = 8; // fewer than this and numbers prove nothing either way

async function pageFacts(doc, n) {
  const page = await doc.getPage(n);
  const { width, height } = page.getViewport({ scale: 1 });
  const text = (await page.getTextContent()).items.map((i) => i.str).join(" ");
  return { width, height, numbers: (text.match(/\d+/g) || []).filter((x) => x !== String(n) && x !== String(n - 1)) };
}

// Returns null when the files match, otherwise a sentence saying how they differ.
export async function difference(itDoc, enDoc) {
  if (itDoc.numPages !== enDoc.numPages) {
    return `The page counts differ: the Italian file has ${itDoc.numPages} pages, the English file has ${enDoc.numPages}.`;
  }
  for (let n = 1; n <= itDoc.numPages; n++) {
    const a = (await itDoc.getPage(n)).getViewport({ scale: 1 });
    const b = (await enDoc.getPage(n)).getViewport({ scale: 1 });
    if (Math.abs(a.width - b.width) > 2 || Math.abs(a.height - b.height) > 2) return `The size of page ${n} differs.`;
  }
  const count = Math.min(SAMPLES, itDoc.numPages);
  let shared = 0, total = 0;
  for (let k = 0; k < count; k++) {
    const n = 1 + Math.round((k * (itDoc.numPages - 1)) / Math.max(1, count - 1));
    const [a, b] = await Promise.all([pageFacts(itDoc, n), pageFacts(enDoc, n)]);
    const left = new Map();
    for (const x of a.numbers) left.set(x, (left.get(x) || 0) + 1);
    for (const x of b.numbers) if (left.get(x) > 0) { left.set(x, left.get(x) - 1); shared++; }
    total += a.numbers.length + b.numbers.length;
  }
  if (total >= MIN_NUMBERS && (2 * shared) / total < MIN_SHARED) {
    return "The text does not match: these look like two different documents.";
  }
  return null;
}
