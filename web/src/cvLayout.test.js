// HIR-1359: Adversarial PDF layout tests for coordinate-aware `pageText` reading.
// Reads the pre-generated PDFs in fixtures/layout-cvs/ directly via pdfjs-dist in Node (no browser
// at test time), passes each page's content.items through `pageText`, and checks semantic profile
// and skill extraction plus raw-stream preconditions proving each PDF carries its layout trap.
import { readFileSync } from "node:fs";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";
import { describe, expect, it } from "vitest";
import { readCvProfile } from "./cvProfile.js";
import { matchCvSkills } from "./cvSkills.js";
import { MIN_CHARS, pageText } from "./cvText.js";

const taxonomy = JSON.parse(
  readFileSync(new URL("../../taxonomy/skills.json", import.meta.url), "utf8")
).skills;

const YEAR = 2026;

async function loadPdf(filename) {
  const bytes = readFileSync(new URL(`./fixtures/layout-cvs/${filename}`, import.meta.url));
  const loadingTask = pdfjs.getDocument({ data: new Uint8Array(bytes), verbosity: 0 });
  const doc = await loadingTask.promise;
  const rawPages = [];
  const pages = [];
  for (let n = 1; n <= doc.numPages; n++) {
    const page = await doc.getPage(n);
    const content = await page.getTextContent();
    rawPages.push(content.items);
    pages.push(pageText(content.items));
  }
  await loadingTask.destroy();
  return { rawPages, pages, text: pages.join("\n") };
}

function nonEmptyItems(items) {
  return (items || []).filter((i) => i.str && i.str.trim());
}

function columnSwitches(items, splitX = 195, maxDy = 10) {
  const list = nonEmptyItems(items);
  let switches = 0;
  for (let k = 1; k < list.length; k++) {
    const prevLeft = list[k - 1].transform[4] < splitX;
    const curLeft = list[k].transform[4] < splitX;
    if (prevLeft !== curLeft && Math.abs(list[k].transform[5] - list[k - 1].transform[5]) < maxDy) {
      switches++;
    }
  }
  return switches;
}

function hasVerticalGutter(items, minX, maxX, yBelow = 730) {
  const list = nonEmptyItems(items).filter((i) => i.transform[5] < yBelow);
  for (let x = minX; x <= maxX; x += 5) {
    const crosses = list.some((i) => i.transform[4] < x && i.transform[4] + i.width > x);
    if (!crosses) return true;
  }
  return false;
}

function expectDateAttached(text, anchor, date, maxGap = 80) {
  const aIdx = text.indexOf(anchor);
  expect(aIdx, `missing anchor "${anchor}"`).toBeGreaterThanOrEqual(0);
  const dIdx = text.indexOf(date, aIdx + anchor.length);
  expect(dIdx, `missing date "${date}" after "${anchor}"`).toBeGreaterThanOrEqual(0);
  const between = text.slice(aIdx + anchor.length, dIdx);
  expect(
    between.length,
    `date "${date}" detached (${between.length} chars) from "${anchor}": ${JSON.stringify(between)}`
  ).toBeLessThanOrEqual(maxGap);
  expect(
    between,
    `intervening section heading between "${anchor}" and "${date}": ${JSON.stringify(between)}`
  ).not.toMatch(/\b(?:EXPERIENCE|EDUCATION|SKILLS|LANGUAGES|PROJECTS|SUMMARY)\b/);
}

const CASES = [
  {
    name: "Trap 1 — single-col-right-dates.pdf (single-column regression)",
    file: "single-col-right-dates.pdf",
    expectedPages: 1,
    profile: {
      role: "AI engineer",
      languages: ["English", "German"],
      degree: { level: "bachelor", field: "Computer Science" },
    },
    mustSkills: [
      "a-b-testing",
      "airflow",
      "aws",
      "docker",
      "embeddings",
      "fastapi",
      "fine-tuning",
      "git",
      "kubernetes",
      "langgraph",
      "mlflow",
      "postgresql",
      "python",
      "pytorch",
      "rag",
      "scikit-learn",
      "sql",
      "transformers",
      "vector-databases",
    ],
    forbidSkills: ["testing", "spring-boot", "go"],
    attachedDates: [
      { page: 0, anchor: "AI Engineer — Nordlicht Robotics GmbH", date: "2022 – Present" },
      { page: 0, anchor: "Data Scientist — Havel Analytics AG", date: "2019 – 2022" },
      { page: 0, anchor: "M.Sc. in Artificial Intelligence", date: "2025 – expected 2027" },
      { page: 0, anchor: "B.Sc. in Computer Science", date: "2021 – 2024" },
    ],
    checkLayout(rawPages) {
      const items = nonEmptyItems(rawPages[0]);
      // Full-width single-column prose crosses x=200 and leaves no mid-page column gutter.
      const cross200 = items.filter((i) => i.transform[4] < 200 && i.transform[4] + i.width > 200);
      expect(cross200.length).toBeGreaterThanOrEqual(10);
      expect(hasVerticalGutter(items, 160, 220)).toBe(false);
      // Right-aligned dates sit far right past x=460 (flush against the right margin at x=556).
      const rightDates = items.filter((i) => i.transform[4] >= 460 && /\d{4}/.test(i.str));
      expect(rightDates.length).toBeGreaterThanOrEqual(4);
    },
  },
  {
    name: "Trap 2 — hybrid-banner-two-col.pdf (banner + interleaved two-column body)",
    file: "hybrid-banner-two-col.pdf",
    expectedPages: 1,
    profile: {
      role: "AI engineer",
      languages: ["English", "German", "Spanish"],
      degree: { level: "master", field: "Computer Science" },
    },
    mustSkills: [
      "a-b-testing",
      "aws",
      "docker",
      "embeddings",
      "fastapi",
      "fine-tuning",
      "git",
      "hugging-face",
      "kubernetes",
      "langchain",
      "nlp",
      "postgresql",
      "python",
      "pytorch",
      "rag",
      "redis",
      "scikit-learn",
      "sql",
      "terraform",
      "transformers",
      "vector-databases",
      "vllm",
      "xgboost",
    ],
    forbidSkills: ["testing", "spring-boot", "go"],
    attachedDates: [],
    checkLayout(rawPages) {
      const items = nonEmptyItems(rawPages[0]);
      // Full-width banner contact line spans across the page above y=730.
      const bannerSpan = items.some(
        (i) => i.transform[5] > 730 && i.transform[4] < 100 && i.transform[4] + i.width > 350
      );
      expect(bannerSpan).toBe(true);
      // Body below the banner has a clean two-column gutter and interleaved left/right rows.
      expect(hasVerticalGutter(items, 175, 210, 730)).toBe(true);
      expect(columnSwitches(items, 195, 10)).toBeGreaterThanOrEqual(10);
    },
  },
  {
    name: "Trap 3a — two-col-sidebar-interleaved.pdf (interleaved sidebar rows)",
    file: "two-col-sidebar-interleaved.pdf",
    expectedPages: 1,
    profile: {
      role: "ML engineer",
      languages: ["German", "English", "Spanish"],
      degree: { level: "master", field: "Informatik" },
    },
    mustSkills: [
      "airflow",
      "apache-spark",
      "aws",
      "docker",
      "git",
      "grafana",
      "java",
      "kafka",
      "kubernetes",
      "mlflow",
      "mlops",
      "numpy",
      "pandas",
      "postgresql",
      "prometheus",
      "python",
      "pytorch",
      "ray",
      "scikit-learn",
      "sql",
      "terraform",
      "xgboost",
    ],
    forbidSkills: ["testing", "spring-boot", "go"],
    attachedDates: [],
    checkLayout(rawPages) {
      const items = nonEmptyItems(rawPages[0]);
      expect(hasVerticalGutter(items, 165, 210, 842)).toBe(true);
      expect(columnSwitches(items, 195, 10)).toBeGreaterThanOrEqual(10);
      const expIdx = items.findIndex((i) => i.str.trim() === "BERUFSERFAHRUNG");
      const roleIdx = items.findIndex((i) => i.str.trim() === "ML Engineer");
      expect(expIdx).toBeGreaterThanOrEqual(0);
      expect(roleIdx).toBeGreaterThan(expIdx);
    },
  },
  {
    name: "Trap 3b — two-col-sidebar-right-first.pdf (right column before header)",
    file: "two-col-sidebar-right-first.pdf",
    expectedPages: 1,
    profile: {
      role: "AI engineer",
      languages: ["English", "German", "Italian"],
      degree: { level: "bachelor", field: "Mathematics" },
    },
    mustSkills: [
      "a-b-testing",
      "docker",
      "embeddings",
      "evaluation",
      "fastapi",
      "gcp",
      "git",
      "kafka",
      "kubernetes",
      "langgraph",
      "postgresql",
      "python",
      "pytorch",
      "rag",
      "react",
      "redis",
      "software-architecture",
      "sql",
      "terraform",
      "typescript",
      "vector-databases",
    ],
    forbidSkills: ["testing", "react-agent-pattern", "spring-boot", "go"],
    attachedDates: [],
    checkLayout(rawPages) {
      const items = nonEmptyItems(rawPages[0]);
      expect(hasVerticalGutter(items, 175, 210, 842)).toBe(true);
      // Raw stream emits the entire right column (including EXPERIENCE) before the left header role.
      const expIdx = items.findIndex((i) => i.str.trim() === "EXPERIENCE");
      const roleIdx = items.findIndex((i) => i.str.trim() === "AI Engineer");
      expect(expIdx).toBeGreaterThanOrEqual(0);
      expect(roleIdx).toBeGreaterThan(expIdx);
    },
  },
  {
    name: "Trap 4 — multipage-two-to-one.pdf (page 1 two-col -> page 2 single-col)",
    file: "multipage-two-to-one.pdf",
    expectedPages: 2,
    profile: {
      role: "Data scientist",
      languages: ["English", "German", "Dutch"],
      degree: { level: "phd", field: "Statistics" },
    },
    mustSkills: [
      "a-b-testing",
      "airflow",
      "bigquery",
      "dbt",
      "docker",
      "duckdb",
      "git",
      "machine-learning",
      "numpy",
      "pandas",
      "polars",
      "python",
      "scikit-learn",
      "snowflake",
      "sql",
      "statistics",
      "xgboost",
    ],
    forbidSkills: ["testing", "spring-boot", "go"],
    attachedDates: [
      { page: 1, anchor: "Research Assistant — LMU Munich", date: "2019 – 2021" },
      { page: 1, anchor: "Ph.D. in Statistics", date: "2015 – 2019" },
      { page: 1, anchor: "M.Sc. in Mathematics", date: "2012 – 2015" },
    ],
    checkLayout(rawPages) {
      const p1 = nonEmptyItems(rawPages[0]);
      const p2 = nonEmptyItems(rawPages[1]);
      // Page 1 is right-first two-column.
      expect(hasVerticalGutter(p1, 170, 210, 842)).toBe(true);
      const expIdx = p1.findIndex((i) => i.str.trim() === "EXPERIENCE");
      const roleIdx = p1.findIndex((i) => i.str.trim() === "Data Scientist");
      expect(expIdx).toBeGreaterThanOrEqual(0);
      expect(roleIdx).toBeGreaterThan(expIdx);
      // Page 2 switches back to single-column prose with right-aligned dates.
      const p2Cross200 = p2.filter((i) => i.transform[4] < 200 && i.transform[4] + i.width > 200);
      expect(p2Cross200.length).toBeGreaterThanOrEqual(8);
      const p2RightDates = p2.filter((i) => i.transform[4] >= 480 && /\d{4}/.test(i.str));
      expect(p2RightDates.length).toBeGreaterThanOrEqual(4);
    },
  },
];

describe("adversarial PDF CV layouts (HIR-1359)", () => {
  for (const tc of CASES) {
    describe(tc.name, () => {
      it("fixture exhibits the intended raw PDF layout pathology", async () => {
        const { rawPages } = await loadPdf(tc.file);
        expect(rawPages).toHaveLength(tc.expectedPages);
        tc.checkLayout(rawPages);
      });

      it("extracts role, languages, degree, skills, and keeps right-aligned dates attached", async () => {
        const { pages, text } = await loadPdf(tc.file);
        expect(text.trim().length).toBeGreaterThanOrEqual(MIN_CHARS);

        const profile = readCvProfile(text, { year: YEAR });
        expect({
          role: profile.role,
          languages: profile.languages,
          degree: profile.degree,
        }).toEqual(tc.profile);

        const matched = new Set(matchCvSkills(text, taxonomy).ids);
        for (const id of tc.mustSkills) {
          expect(matched.has(id), `expected skill "${id}"`).toBe(true);
        }
        for (const id of tc.forbidSkills) {
          expect(matched.has(id), `unexpected forbidden skill "${id}"`).toBe(false);
        }

        for (const { page, anchor, date } of tc.attachedDates) {
          expectDateAttached(pages[page], anchor, date);
        }
      });
    });
  }
});
