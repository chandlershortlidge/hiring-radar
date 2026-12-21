// Deterministic CV files for the browser test bench (HIR-1008): a real PDF, a real Word
// (.docx) file, and the four bad files a visitor might pick (empty, image, oversized, non-CV).
//
// Built in memory from plain text so the repository carries no binary blobs and every word
// the browser's CV reader (pdf.js / mammoth) extracts is visible here.

// --- PDF 1.4 (Type1 Helvetica, one text stream) -------------------------------------------

function pdfEscape(s) {
  return s.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)");
}

export function makePdf(lines) {
  const ops = [
    "BT",
    "/F1 11 Tf",
    "40 750 Td",
    "14 TL",
    ...lines.map((line) => `(${pdfEscape(line)}) Tj T*`),
    "ET",
  ].join("\n");
  const stream = Buffer.from(ops, "latin1");
  const objects = [
    Buffer.from("1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n", "latin1"),
    Buffer.from("2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n", "latin1"),
    Buffer.from(
      "3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
      "latin1",
    ),
    Buffer.from("4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n", "latin1"),
    Buffer.concat([
      Buffer.from(`5 0 obj\n<< /Length ${stream.length} >>\nstream\n`, "latin1"),
      stream,
      Buffer.from("\nendstream\nendobj\n", "latin1"),
    ]),
  ];

  const chunks = [Buffer.from("%PDF-1.4\n", "latin1")];
  let offset = chunks[0].length;
  const offsets = [0];
  for (const obj of objects) {
    offsets.push(offset);
    chunks.push(obj);
    offset += obj.length;
  }
  const xrefOffset = offset;
  const xref = [
    `xref\n0 ${objects.length + 1}\n`,
    "0000000000 65535 f \n",
    ...offsets.slice(1).map((o) => `${String(o).padStart(10, "0")} 00000 n \n`),
    `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`,
  ].join("");
  chunks.push(Buffer.from(xref, "latin1"));
  return Buffer.concat(chunks);
}

// --- DOCX (uncompressed ZIP with [Content_Types].xml, _rels/.rels, word/document.xml) -----

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[i] = c >>> 0;
  }
  return table;
})();

function crc32(buf) {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function makeZip(entries) {
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const { name, data } of entries) {
    const nameBuf = Buffer.from(name, "utf8");
    const crc = crc32(data);
    const local = Buffer.alloc(30 + nameBuf.length);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0, 6);
    local.writeUInt16LE(0, 8); // STORE
    local.writeUInt16LE(0, 10);
    local.writeUInt16LE(0, 12);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(nameBuf.length, 26);
    local.writeUInt16LE(0, 28);
    nameBuf.copy(local, 30);
    locals.push(local, data);

    const central = Buffer.alloc(46 + nameBuf.length);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0, 8);
    central.writeUInt16LE(0, 10);
    central.writeUInt16LE(0, 12);
    central.writeUInt16LE(0, 14);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(data.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(nameBuf.length, 28);
    central.writeUInt16LE(0, 30);
    central.writeUInt16LE(0, 32);
    central.writeUInt16LE(0, 34);
    central.writeUInt16LE(0, 36);
    central.writeUInt32LE(0, 38);
    central.writeUInt32LE(offset, 42);
    nameBuf.copy(central, 46);
    centrals.push(central);

    offset += local.length + data.length;
  }
  const centralDir = Buffer.concat(centrals);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  eocd.writeUInt16LE(0, 4);
  eocd.writeUInt16LE(0, 6);
  eocd.writeUInt16LE(entries.length, 8);
  eocd.writeUInt16LE(entries.length, 10);
  eocd.writeUInt32LE(centralDir.length, 12);
  eocd.writeUInt32LE(offset, 16);
  eocd.writeUInt16LE(0, 20);
  return Buffer.concat([...locals, centralDir, eocd]);
}

function xmlEscape(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function makeDocx(lines) {
  const contentTypes =
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' +
    "</Types>";
  const rels =
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>' +
    "</Relationships>";
  const paragraphs = lines
    .map((line) => `<w:p><w:r><w:t xml:space="preserve">${xmlEscape(line)}</w:t></w:r></w:p>`)
    .join("");
  const documentXml =
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    `<w:body>${paragraphs}</w:body></w:document>`;
  return makeZip([
    { name: "[Content_Types].xml", data: Buffer.from(contentTypes, "utf8") },
    { name: "_rels/.rels", data: Buffer.from(rels, "utf8") },
    { name: "word/document.xml", data: Buffer.from(documentXml, "utf8") },
  ]);
}

// --- The bench CV fixtures ----------------------------------------------------------------

const PDF_CV_LINES = [
  "MAXIME WEBER",
  "AI Engineer",
  "Berlin, Germany - maxime@example.com",
  "SUMMARY",
  "Applied AI engineer building retrieval-augmented systems and model evaluation pipelines in production.",
  "SKILLS",
  "Python, PyTorch, SQL, Docker, Kubernetes, FastAPI, LangChain, PostgreSQL",
  "EXPERIENCE",
  "AI Engineer - Example Labs (2022 - Present)",
  "Built and deployed production LLM services with Python, FastAPI, Docker, and Kubernetes.",
  "EDUCATION",
  "M.Sc. in Computer Science, Technical University of Munich (2022)",
  "LANGUAGES",
  "German (native), English (fluent)",
];

const DOCX_CV_LINES = [
  "CLARA ROSSI",
  "Data Scientist",
  "Munich, Germany - clara@example.com",
  "SUMMARY",
  "Data scientist focused on experimentation, forecasting, and statistical modelling for consumer products.",
  "SKILLS",
  "Python, SQL, pandas, scikit-learn, Airflow, dbt, Tableau, Git",
  "EXPERIENCE",
  "Data Scientist - Sample Retail (2021 - Present)",
  "Designed A/B experiments and built forecasting models with Python, scikit-learn, and SQL.",
  "EDUCATION",
  "B.Sc. in Statistics, University of Milan (2021)",
  "LANGUAGES",
  "Italian (native), English (fluent), French (conversational)",
];

const NON_CV_TEXT =
  "Sunday afternoon baking notes for sourdough bread and cinnamon rolls. " +
  "Mix flour, warm water, salt, and starter in a large ceramic bowl until no dry patches remain. " +
  "Rest thirty minutes, fold gently four times over two hours, shape into round loaves, " +
  "proof overnight in the fridge, and bake in a preheated cast iron pot until deep golden brown.";

// 1x1 transparent PNG.
const TINY_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=",
  "base64",
);

export const CV_PDF = {
  name: "maxime-weber-cv.pdf",
  mimeType: "application/pdf",
  buffer: makePdf(PDF_CV_LINES),
};

export const CV_DOCX = {
  name: "clara-rossi-cv.docx",
  mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  buffer: makeDocx(DOCX_CV_LINES),
};

export const BAD_CV_EMPTY = {
  name: "empty.txt",
  mimeType: "text/plain",
  buffer: Buffer.alloc(0),
};

export const BAD_CV_IMAGE = {
  name: "headshot.png",
  mimeType: "image/png",
  buffer: TINY_PNG,
};

export const BAD_CV_OVERSIZED = {
  name: "oversized.pdf",
  mimeType: "application/pdf",
  buffer: Buffer.alloc(10 * 1024 * 1024 + 1024, 0x20),
};

export const BAD_CV_NON_CV = {
  name: "recipe-notes.txt",
  mimeType: "text/plain",
  buffer: Buffer.from(NON_CV_TEXT, "utf8"),
};
