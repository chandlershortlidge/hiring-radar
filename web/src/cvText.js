// A chosen CV file → its plain text, in the browser. The thin I/O half of the CV pre-fill;
// the matching logic is cvSkills.js and is what the tests cover.
//
// Does: read a PDF (pdf.js), a .docx (mammoth) or a plain-text file into a string, and
// refuse a file that yields too little text to match against.
//
// Does NOT: upload anything, keep anything, or look at what the text says. The File never
// leaves the page and the string is dropped when the drawer closes
// (DECISIONS 2026-11-01, HIR-14).
//
// Invariants:
//   - A scanned PDF (images, no text layer) yields almost nothing and is rejected with a
//     message that says to paste the text instead, rather than silently matching zero skills.
//   - Errors are CvReadError with a sentence meant for the person, not a stack trace.
//   - A PDF line ends in a line break only when it is a section heading ("Experience",
//     "SKILLS"); every other line joins the next with a space (HIR-1165). pdf.js marks the
//     end of every visual line, soft wraps inside a sentence included, and the degree and
//     role readers must read a wrapped "currently pursuing a / Master's" as one sentence.
//     The heading's line break is what ends the CV's header for the role reader.
//   - Two-column PDFs are read left column then right column after peeling full-width
//     top/bottom bands (HIR-1359). Ambiguous layouts, rotated pages, and transform-less
//     items fall back to the raw stream order.

import { HEADING_LINE } from "./cvProfile.js";

export const MAX_BYTES = 10 * 1024 * 1024;
export const MIN_CHARS = 200;

export class CvReadError extends Error {}

const SIDEBAR_HEADING_LINE =
  /^\s*(?:languages|spoken languages|language skills|sprachen|sprachkenntnisse|fremdsprachen|technical skills|core skills|tools|contact|kontakt|projekte|education & training|certifications|zertifikate|publications|interests|hobbies|references)\s*:?\s*$/i;

const DATE_TOKEN_RE =
  /\b(?:jan(?:uary|uar)?|feb(?:ruary|ruar)?|mar(?:ch)?|märz|apr(?:il)?|may|mai|jun(?:e|i)?|jul(?:y|i)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|okt(?:ober)?|nov(?:ember)?|dec(?:ember)?|dez(?:ember)?|(?:19|20)\d{2}|\d{1,2}[./]\d{4}|present|now|current|heute|laufend|aktuell|seit|since|expected|voraussichtlich|until|bis|to|page|seite|of|von|\d+)\b|[–—\-/.,·|()•:]+/giu;
const DATE_ANCHOR_RE = /\b(?:(?:19|20)\d{2}|present|heute|laufend|aktuell)\b|\b(?:page|seite)\s+\d+/iu;
const PLACE_LINE_RE =
  /^(?:remote|hybrid|vor ort|home\s?office|(?:berlin|munich|münchen|hamburg|frankfurt|cologne|köln|stuttgart|heidelberg|düsseldorf|bremen|leipzig|dresden|london|paris|zurich|zürich|vienna|wien|amsterdam|new york|san francisco|chicago|boston|seattle)(?:\s*[/·(,-]\s*(?:germany|deutschland|austria|österreich|switzerland|schweiz|remote|hybrid|[a-zäöü]{2,})\)?)?|[\p{Lu}][\p{L}.'-]+(?:\s+[\p{Lu}][\p{L}.'-]+){0,2}\s*[,·/]\s*(?:germany|deutschland|austria|österreich|switzerland|schweiz|uk|united kingdom|usa|united states|france|spain|italy|netherlands|poland|india|canada|ireland|sweden|denmark|norway|finland|belgium|portugal|czechia|remote|hybrid|[A-Z]{2}))$/iu;

function extOf(name) {
  const m = /\.([a-z0-9]+)$/i.exec(name || "");
  return m ? m[1].toLowerCase() : "";
}

function isHeadingLine(text) {
  return HEADING_LINE.test(text) || SIDEBAR_HEADING_LINE.test(text);
}

function hasValidTransform(item) {
  return Array.isArray(item.transform) && item.transform.length === 6 && item.transform.every(Number.isFinite);
}

function fontSizeOf(item) {
  const t = item.transform;
  const fromMatrix = Math.hypot(t[2], t[3]) || Math.hypot(t[0], t[1]);
  if (fromMatrix > 0) return fromMatrix;
  return typeof item.height === "number" && item.height > 0 ? item.height : 10;
}

function isRotated(item, fontSize) {
  const t = item.transform;
  return Math.abs(t[1]) > 0.15 * fontSize || Math.abs(t[2]) > 0.15 * fontSize;
}

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = sorted.length >> 1;
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function streamText(items) {
  let out = "";
  let line = [];
  const endLine = () => {
    const text = line.join(" ");
    if (text) out += text + (HEADING_LINE.test(text) ? "\n" : " ");
    line = [];
  };
  for (const i of items || []) {
    if (i.str) line.push(i.str);
    if (i.hasEOL) endLine();
  }
  endLine();
  return out.replace(/[ \t]+$/gm, "");
}

function groupVisualLines(positioned) {
  const sorted = [...positioned].sort((a, b) => b.y - a.y || a.x - b.x);
  const lines = [];
  for (const item of sorted) {
    const last = lines[lines.length - 1];
    if (last && Math.abs(item.y - last.y) <= Math.max(2.5, Math.min(item.fontSize, last.minFont) * 0.45)) {
      last.items.push(item);
      if (item.fontSize < last.minFont) last.minFont = item.fontSize;
    } else {
      lines.push({ y: item.y, minFont: item.fontSize, items: [item] });
    }
  }
  for (const line of lines) line.items.sort((a, b) => a.x - b.x);
  return lines;
}

function joinLineItems(items) {
  if (!items.length) return "";
  let text = items[0].str;
  for (let k = 1; k < items.length; k++) {
    const prev = items[k - 1];
    const curr = items[k];
    const gap = curr.x - prev.xEnd;
    const minFont = Math.min(prev.fontSize, curr.fontSize);
    const hasSpace = /\s$/.test(text) || /^\s/.test(curr.str);
    if (!hasSpace && gap > minFont * 0.16) text += " ";
    text += curr.str;
  }
  return text.replace(/[ \t]+/g, " ").trim();
}

function emitLines(lineTexts) {
  let out = "";
  for (const text of lineTexts) {
    if (!text) continue;
    out += text + (isHeadingLine(text) ? "\n" : " ");
  }
  return out.replace(/[ \t]+$/gm, "").trim();
}

function nonSpaceLen(text) {
  return text.replace(/\s+/g, "").length;
}

function isDateOrPlaceLine(text) {
  const trimmed = text.trim();
  if (!trimmed) return false;
  if (PLACE_LINE_RE.test(trimmed)) return true;
  if (!DATE_ANCHOR_RE.test(trimmed)) return false;
  return trimmed.replace(DATE_TOKEN_RE, "").trim().length === 0;
}

function isDateMetadataSide(texts) {
  if (texts.some((t) => isHeadingLine(t))) return false;
  let dateOrPlaceCount = 0;
  let nonDateChars = 0;
  for (const t of texts) {
    if (isDateOrPlaceLine(t)) {
      dateOrPlaceCount++;
    } else {
      nonDateChars += nonSpaceLen(t.replace(DATE_TOKEN_RE, ""));
    }
  }
  return dateOrPlaceCount / texts.length > 0.5 || nonDateChars < 80;
}

function classifyLine(line, gx, minGutter) {
  let hasLeft = false;
  let hasRight = false;
  let maxLeftEnd = -Infinity;
  let minRightX = Infinity;
  for (const item of line.items) {
    if (item.x < gx && item.xEnd > gx) return "spanning";
    if (item.xEnd <= gx) {
      hasLeft = true;
      if (item.xEnd > maxLeftEnd) maxLeftEnd = item.xEnd;
    } else {
      hasRight = true;
      if (item.x < minRightX) minRightX = item.x;
    }
  }
  if (hasLeft && hasRight) return minRightX - maxLeftEnd < minGutter ? "spanning" : "split";
  return hasLeft ? "leftOnly" : "rightOnly";
}

function evaluateSplit(lines, gx, minGutter) {
  const kinds = lines.map((line) => classifyLine(line, gx, minGutter));
  let bestStart = -1;
  let bestEnd = -1;
  let runStart = -1;
  for (let i = 0; i <= kinds.length; i++) {
    if (i < kinds.length && kinds[i] !== "spanning") {
      if (runStart < 0) runStart = i;
    } else if (runStart >= 0) {
      if (i - runStart > bestEnd - bestStart + 1) {
        bestStart = runStart;
        bestEnd = i - 1;
      }
      runStart = -1;
    }
  }
  if (bestStart < 0) return null;

  const maxTop = Math.min(8, Math.floor(lines.length * 0.35));
  const maxBottom = Math.min(6, Math.floor(lines.length * 0.25));
  const bodyLen = bestEnd - bestStart + 1;
  if (bestStart > maxTop || lines.length - 1 - bestEnd > maxBottom || bodyLen / lines.length < 0.6) {
    return null;
  }

  const leftTexts = [];
  const rightTexts = [];
  let splitLines = 0;
  for (let i = bestStart; i <= bestEnd; i++) {
    const kind = kinds[i];
    if (kind === "split") {
      splitLines++;
      leftTexts.push(joinLineItems(lines[i].items.filter((it) => it.xEnd <= gx)));
      rightTexts.push(joinLineItems(lines[i].items.filter((it) => it.x >= gx)));
    } else if (kind === "leftOnly") {
      leftTexts.push(joinLineItems(lines[i].items));
    } else {
      rightTexts.push(joinLineItems(lines[i].items));
    }
  }

  if (leftTexts.length < 4 || rightTexts.length < 4 || splitLines < 3) return null;

  const leftChars = leftTexts.reduce((n, t) => n + nonSpaceLen(t), 0);
  const rightChars = rightTexts.reduce((n, t) => n + nonSpaceLen(t), 0);
  const totalChars = leftChars + rightChars;
  const minSideChars = Math.min(leftChars, rightChars);
  if (totalChars === 0 || minSideChars < 80 || minSideChars / totalChars < 0.14) return null;

  if (isDateMetadataSide(leftTexts) || isDateMetadataSide(rightTexts)) return null;

  const bodyCoverage = bodyLen / lines.length;
  const minSideRatio = minSideChars / totalChars;
  const score = bodyCoverage * 0.45 + (splitLines / lines.length) * 0.45 + minSideRatio * 0.1;
  return { gx, start: bestStart, end: bestEnd, leftTexts, rightTexts, score };
}

function findTwoColumnSplit(lines, positioned) {
  if (lines.length < 6) return { split: null, ambiguous: false };
  const pageLeft = Math.min(...positioned.map((i) => i.x));
  const pageRight = Math.max(...positioned.map((i) => i.xEnd));
  const pageWidth = pageRight - pageLeft;
  if (pageWidth < 200) return { split: null, ambiguous: false };

  const minGutter = Math.max(12, median(positioned.map((i) => i.fontSize)) * 1.15);
  const scanStart = pageLeft + 0.22 * pageWidth;
  const scanEnd = pageLeft + 0.78 * pageWidth;
  const passing = [];
  for (let gx = scanStart; gx <= scanEnd; gx += 4) {
    const candidate = evaluateSplit(lines, gx, minGutter);
    if (candidate) passing.push(candidate);
  }
  if (!passing.length) return { split: null, ambiguous: false };

  const corridors = [[passing[0]]];
  for (let i = 1; i < passing.length; i++) {
    const prev = corridors[corridors.length - 1];
    if (passing[i].gx - prev[prev.length - 1].gx <= 4.01) prev.push(passing[i]);
    else corridors.push([passing[i]]);
  }

  const ranked = corridors
    .map((group) => {
      const midGx = (group[0].gx + group[group.length - 1].gx) / 2;
      const picked = group.reduce((best, cur) =>
        Math.abs(cur.gx - midGx) < Math.abs(best.gx - midGx) ? cur : best
      );
      const peakScore = Math.max(...group.map((g) => g.score));
      return { picked, peakScore };
    })
    .sort((a, b) => b.peakScore - a.peakScore);

  if (ranked.length >= 2 && ranked[1].peakScore / ranked[0].peakScore >= 0.85) {
    return { split: null, ambiguous: true };
  }
  return { split: ranked[0].picked, ambiguous: false };
}

/**
 * One PDF page's text pieces → its text: coordinates reconstruct visual lines, peel full-width
 * top/bottom bands around a validated two-column body, and emit left column then right column.
 * Falls back to the raw `hasEOL` stream order when items lack transforms, are mostly rotated,
 * or have ambiguous column geometry.
 */
export function pageText(items) {
  const nonEmpty = (items || []).filter((i) => typeof i?.str === "string" && i.str.trim().length > 0);
  if (nonEmpty.length < 2 || !nonEmpty.every(hasValidTransform)) return streamText(items);

  let rotatedCount = 0;
  const positioned = nonEmpty.map((i) => {
    const fontSize = fontSizeOf(i);
    if (isRotated(i, fontSize)) rotatedCount++;
    const width = typeof i.width === "number" && i.width > 0 ? i.width : i.str.length * fontSize * 0.5;
    const x = i.transform[4];
    const y = i.transform[5];
    return { str: i.str, x, y, width, xEnd: x + width, fontSize };
  });

  if (rotatedCount / positioned.length > 0.1) return streamText(items);

  const lines = groupVisualLines(positioned);
  const { split, ambiguous } = findTwoColumnSplit(lines, positioned);
  if (ambiguous) return streamText(items);

  if (!split) return emitLines(lines.map((line) => joinLineItems(line.items)));

  const topTexts = lines.slice(0, split.start).map((line) => joinLineItems(line.items));
  const bottomTexts = lines.slice(split.end + 1).map((line) => joinLineItems(line.items));
  return [emitLines(topTexts), emitLines(split.leftTexts), emitLines(split.rightTexts), emitLines(bottomTexts)]
    .filter(Boolean)
    .join("\n\n");
}

async function pdfText(file) {
  const [pdfjs, worker] = await Promise.all([
    import("pdfjs-dist"),
    import("pdfjs-dist/build/pdf.worker.min.mjs?url"),
  ]);
  pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
  const data = new Uint8Array(await file.arrayBuffer());
  const doc = await pdfjs.getDocument({ data }).promise;
  const pages = [];
  for (let n = 1; n <= doc.numPages; n++) {
    const page = await doc.getPage(n);
    const content = await page.getTextContent();
    pages.push(pageText(content.items));
  }
  return pages.join("\n");
}

async function docxText(file) {
  const mammoth = await import("mammoth");
  const { value } = await mammoth.extractRawText({ arrayBuffer: await file.arrayBuffer() });
  return value || "";
}

/** Read `file` into text, or throw CvReadError with something worth showing the person. */
export async function readCvFile(file) {
  if (!file) throw new CvReadError("No file chosen.");
  if (file.size > MAX_BYTES) throw new CvReadError("That file is over 10 MB. Try a smaller one.");

  const ext = extOf(file.name);
  let text;
  try {
    if (ext === "pdf") text = await pdfText(file);
    else if (ext === "docx") text = await docxText(file);
    else if (ext === "txt" || ext === "md" || ext === "markdown") text = await file.text();
    else throw new CvReadError(`Can't read a .${ext || "?"} file. Use a PDF, a .docx or plain text.`);
  } catch (e) {
    if (e instanceof CvReadError) throw e;
    throw new CvReadError("That file could not be read. Try exporting it again, or paste the text.");
  }

  if ((text || "").trim().length < MIN_CHARS) {
    throw new CvReadError(
      "Almost no text came out — a scanned or image-only CV can't be read here. Paste the text instead."
    );
  }
  return text;
}
