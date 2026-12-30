import { describe, expect, it } from "vitest";
import { CvReadError, MAX_BYTES, MIN_CHARS, pageText, readCvFile } from "./cvText.js";

// The PDF and .docx readers need real binaries and a browser worker, so they are exercised
// by hand (see the PR). What is tested here is every guard that decides whether text is
// usable at all — the paths a person actually hits when something is wrong.

const txt = (body, name = "cv.txt") => new File([body], name, { type: "text/plain" });
const long = (word) => (word + " ").repeat(Math.ceil(MIN_CHARS / (word.length + 1)) + 5);

describe("readCvFile", () => {
  it("reads a plain-text CV", async () => {
    const body = long("Python and PyTorch and Kubernetes");
    await expect(readCvFile(txt(body))).resolves.toContain("PyTorch");
  });

  it("reads .md and .markdown too", async () => {
    const body = long("- Python");
    await expect(readCvFile(txt(body, "cv.md"))).resolves.toContain("Python");
    await expect(readCvFile(txt(body, "cv.markdown"))).resolves.toContain("Python");
  });

  it("refuses a file with almost no text, naming the scanned-CV case", async () => {
    await expect(readCvFile(txt("Jane Doe"))).rejects.toThrow(CvReadError);
    await expect(readCvFile(txt("Jane Doe"))).rejects.toThrow(/scanned or image-only/i);
  });

  it("counts only non-whitespace toward the minimum", async () => {
    await expect(readCvFile(txt(" ".repeat(MIN_CHARS * 2)))).rejects.toThrow(CvReadError);
  });

  it("refuses an unsupported extension by name", async () => {
    await expect(readCvFile(txt(long("Python"), "cv.pages"))).rejects.toThrow(/\.pages/);
  });

  it("refuses a file with no extension", async () => {
    await expect(readCvFile(txt(long("Python"), "cv"))).rejects.toThrow(CvReadError);
  });

  it("refuses a file over the size cap before reading it", async () => {
    const big = new File([new Uint8Array(MAX_BYTES + 1)], "cv.pdf");
    await expect(readCvFile(big)).rejects.toThrow(/over 10 MB/);
  });

  it("refuses nothing at all", async () => {
    await expect(readCvFile(null)).rejects.toThrow(CvReadError);
  });
});

// HIR-1165: pdf.js marks the end of every visual line; only a heading's line keeps its break.
describe("pageText", () => {
  const eol = (...lines) => lines.flatMap((l) => l.split("|").map((str, k, a) => ({ str, hasEOL: k === a.length - 1 })));
  it("puts a line break after a heading line, a space after every other line", () => {
    expect(pageText(eol("Jane|Doe", "EXPERIENCE", "Data Scientist, Acme|2021-2024")))
      .toBe("Jane Doe EXPERIENCE\nData Scientist, Acme 2021-2024");
    expect(pageText(eol("Jane Doe", "Work Experience:", "Acme"))).toBe("Jane Doe Work Experience:\nAcme");
  });
  it("joins a sentence wrapped over two lines with a space", () => {
    expect(pageText(eol("currently pursuing a", "Master's in Data Science"))).toBe("currently pursuing a Master's in Data Science");
  });
  it("joins with spaces when no piece is marked", () => {
    expect(pageText([{ str: "Jane" }, { str: "Doe" }])).toBe("Jane Doe");
  });
  it("reads nothing as nothing", () => expect(pageText(undefined)).toBe(""));

  const item = (str, x, y, width, { fontSize = 10, hasEOL = false, transform } = {}) => ({
    str,
    width,
    height: fontSize,
    hasEOL,
    transform: transform || [fontSize, 0, 0, fontSize, x, y],
  });

  it("falls back to stream order when any non-empty item lacks a valid 6-element transform", () => {
    const items = [
      { str: "First", hasEOL: true, transform: [10, 0, 0, 10, 200, 700], width: 30 },
      { str: "EXPERIENCE", hasEOL: true },
      { str: "Second", hasEOL: true, transform: [10, 0, 0, 10, 40, 720], width: 40 },
    ];
    expect(pageText(items)).toBe("First EXPERIENCE\nSecond");
  });

  it("falls back to stream order when more than 10% of items are rotated", () => {
    const rot = [0, 10, -10, 0, 20, 400];
    const items = [
      item("StreamFirst", 300, 700, 60, { hasEOL: true, transform: rot }),
      item("StreamSecond", 40, 750, 60, { hasEOL: true }),
      item("StreamThird", 40, 730, 60, { hasEOL: true }),
    ];
    expect(pageText(items)).toBe("StreamFirst StreamSecond StreamThird");
  });

  it("joins tightly kerned glyphs without inserting spaces and separates spaced words", () => {
    const items = [
      item("Py", 40, 700, 12),
      item("Torch", 52.5, 700, 26),
      item("API", 82, 700, 16),
    ];
    expect(pageText(items)).toBe("PyTorch API");
  });

  it("keeps a single-column CV with right-aligned dates intact with dates attached", () => {
    const rows = [
      ["AI Engineer at Nordlicht Robotics GmbH", "2022 – Present"],
      ["Built RAG services with Python, FastAPI, and PostgreSQL", "Berlin, Germany"],
      ["Data Scientist at Havel Analytics AG", "2019 – 2022"],
      ["Trained forecasting models with scikit-learn and PyTorch", "Munich, Germany"],
      ["B.Sc. in Computer Science at LMU Munich", "2015 – 2019"],
      ["Thesis on dense passage retrieval and ranking", "Munich, Germany"],
      ["Core stack: Python, SQL, Docker, Kubernetes, AWS", "2015 – 2026"],
    ];
    const items = rows.flatMap(([left, right], i) => {
      const y = 700 - i * 18;
      return [
        item(left, 40, y, 280, { hasEOL: false }),
        item(right, 450, y, 80, { hasEOL: true }),
      ];
    });
    const out = pageText(items);
    expect(out).toContain("AI Engineer at Nordlicht Robotics GmbH 2022 – Present");
    expect(out).toContain("Data Scientist at Havel Analytics AG 2019 – 2022");
    expect(out).toContain("B.Sc. in Computer Science at LMU Munich 2015 – 2019");
  });

  it("does not split a German tabellarischer Lebenslauf with a left-aligned date column", () => {
    const rows = [
      ["01/2022 – heute", "Senior AI Engineer, SpreeCloud GmbH, Python und PyTorch"],
      ["Berlin", "Aufbau produktiver Retrieval-Pipelines auf Kubernetes und AWS"],
      ["06/2019 – 12/2021", "Data Scientist, Isar Analytics AG, SQL und scikit-learn"],
      ["München", "Entwicklung von Prognosemodellen mit XGBoost und Airflow"],
      ["10/2016 – 05/2019", "M.Sc. Informatik, Technische Universität München"],
      ["München", "Schwerpunkt maschinelles Lernen und verteilte Systeme"],
      ["10/2013 – 09/2016", "B.Sc. Mathematik, Humboldt-Universität zu Berlin"],
    ];
    const items = rows.flatMap(([date, body], i) => {
      const y = 700 - i * 18;
      return [
        item(date, 40, y, 95, { hasEOL: false }),
        item(body, 175, y, 320, { hasEOL: true }),
      ];
    });
    const out = pageText(items);
    expect(out).toContain("01/2022 – heute Senior AI Engineer, SpreeCloud GmbH");
    expect(out).toContain("06/2019 – 12/2021 Data Scientist, Isar Analytics AG");
    expect(out).toContain("10/2016 – 05/2019 M.Sc. Informatik");
  });

  it("peels a full-width top banner and emits left column before right column", () => {
    const items = [
      item("Nadia Klein", 32, 790, 120),
      item("AI Engineer", 32, 770, 80),
      item("Berlin, Germany | nadia@example.invalid | +49 30 5550148", 32, 748, 380),
      item("LANGUAGES", 26, 700, 70),
      item("SUMMARY", 220, 700, 60),
      item("English", 26, 680, 40),
      item("Applied AI builder focused on low-latency retrieval pipelines.", 220, 680, 310),
      item("German", 26, 662, 42),
      item("Delivered production assistant features with strict latency budgets.", 220, 662, 310),
      item("SKILLS", 26, 640, 40),
      item("EXPERIENCE", 220, 640, 70),
      item("Python, PyTorch, FastAPI, Docker", 26, 620, 150),
      item("AI Engineer at SpreeCloud GmbH building RAG systems.", 220, 620, 290),
      item("Kubernetes, AWS, Terraform, Redis", 26, 602, 155),
      item("Served quantized models with vLLM behind FastAPI APIs.", 220, 602, 290),
    ];
    const out = pageText(items);
    const idxBanner = out.indexOf("Nadia Klein");
    const idxLang = out.indexOf("LANGUAGES\nEnglish German");
    const idxSkills = out.indexOf("SKILLS\nPython, PyTorch");
    const idxSummary = out.indexOf("SUMMARY\nApplied AI builder");
    const idxExp = out.indexOf("EXPERIENCE\nAI Engineer at SpreeCloud");
    expect(idxBanner).toBe(0);
    expect(idxLang).toBeGreaterThan(idxBanner);
    expect(idxSkills).toBeGreaterThan(idxLang);
    expect(idxSummary).toBeGreaterThan(idxSkills);
    expect(idxExp).toBeGreaterThan(idxSummary);
  });

  it("reorders a right-column-first PDF stream into left-then-right reading order", () => {
    const rightCol = [
      item("SUMMARY", 220, 760, 60),
      item("Experienced backend and ML engineer building APIs.", 220, 740, 280),
      item("EXPERIENCE", 220, 710, 70),
      item("Senior Engineer at Alster Commerce GmbH.", 220, 690, 260),
      item("Built event-driven services with Kafka and Redis.", 220, 672, 270),
      item("Deployed Kubernetes workloads with Terraform on GCP.", 220, 654, 285),
    ];
    const leftCol = [
      item("Miriam Hoffmann", 24, 760, 120),
      item("AI Engineer", 24, 740, 75),
      item("LANGUAGES", 24, 710, 70),
      item("English, German, Italian", 24, 690, 125),
      item("SKILLS", 24, 672, 40),
      item("Python, PyTorch, FastAPI, Docker, SQL, Git", 24, 654, 150),
    ];
    const out = pageText([...rightCol, ...leftCol]);
    expect(out.indexOf("Miriam Hoffmann")).toBeLessThan(out.indexOf("LANGUAGES\nEnglish, German, Italian"));
    expect(out.indexOf("LANGUAGES\nEnglish, German, Italian")).toBeLessThan(out.indexOf("SUMMARY\nExperienced backend"));
  });

  it("falls back to stream order when a 3-column table presents ambiguous gutters", () => {
    const rows = [
      ["RowOneA alpha beta gamma", "RowOneB delta epsilon zeta", "RowOneC eta theta iota"],
      ["RowTwoA lambda mu nu xi", "RowTwoB omicron pi rho sigma", "RowTwoC tau upsilon phi chi"],
      ["RowThreeA psi omega alpha", "RowThreeB beta gamma delta", "RowThreeC epsilon zeta eta"],
      ["RowFourA theta iota kappa", "RowFourB lambda mu nu xi", "RowFourC omicron pi rho sigma"],
      ["RowFiveA tau upsilon phi", "RowFiveB chi psi omega alpha", "RowFiveC beta gamma delta"],
      ["RowSixA epsilon zeta eta", "RowSixB theta iota kappa", "RowSixC lambda mu nu xi"],
    ];
    const items = rows.flatMap(([c1, c2, c3], i) => {
      const y = 700 - i * 18;
      return [
        item(c1, 30, y, 130, { hasEOL: false }),
        item(c2, 210, y, 135, { hasEOL: false }),
        item(c3, 395, y, 135, { hasEOL: true }),
      ];
    });
    const out = pageText(items);
    // Stream order keeps RowOneA, RowOneB, RowOneC together instead of grouping all Col1 before Col2.
    expect(out.indexOf("RowOneB")).toBeLessThan(out.indexOf("RowTwoA"));
    expect(out.indexOf("RowOneC")).toBeLessThan(out.indexOf("RowTwoA"));
  });
});
