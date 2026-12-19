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

import { HEADING_LINE } from "./cvProfile.js";

export const MAX_BYTES = 10 * 1024 * 1024;
export const MIN_CHARS = 200;

export class CvReadError extends Error {}

function extOf(name) {
  const m = /\.([a-z0-9]+)$/i.exec(name || "");
  return m ? m[1].toLowerCase() : "";
}

/**
 * One PDF page's text pieces → its text: the pieces joined with spaces, and a line break
 * after a line that is only a section heading.
 */
export function pageText(items) {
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
