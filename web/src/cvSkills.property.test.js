// Rules reading skills off a CV must keep for every CV, not just the ones in the example
// tests (HIR-494). The bug this family grew from: "Prompt-Engineering" and "SQLite/Postgres"
// were not found, because a hyphen or a slash between a skill's words stopped the match
// (HIR-100). The rule it broke: a skill written in a CV is found however its words are
// joined (space, hyphen, slash, a line break) and in any letter case.
//
// Same fixed seed and the same sweep switch as profile.property.test.js.
import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { CASE_SENSITIVE, MIN_PHRASE, matchCvSkills } from "./cvSkills.js";

const SWEEP = process.env.HYPOTHESIS_PROFILE === "sweep";
const RUNS = SWEEP ? { numRuns: 2000 } : { numRuns: 200, seed: 494 };
const check = (property) => fc.assert(property, RUNS);

const TAX = [
  { id: "prompt-engineering", display: "Prompt engineering", aliases: [] },
  { id: "machine-learning", display: "Machine Learning", aliases: ["ML"] },
  { id: "postgres", display: "PostgreSQL", aliases: ["Postgres"] },
  { id: "sqlite", display: "SQLite", aliases: [] },
  { id: "rag", display: "RAG", aliases: ["retrieval-augmented generation"] },
  { id: "triton", display: "Triton Inference Server", aliases: ["NVIDIA Triton"] },
  { id: "python", display: "Python", aliases: [] },
];

// Every phrase that can match: long enough, and not one whose case is part of its name.
const PHRASES = TAX.flatMap((s) => [s.display, ...s.aliases].map((p) => ({ id: s.id, p })))
  .filter(({ p }) => p.length >= MIN_PHRASE && !CASE_SENSITIVE.has(p));

const joiner = fc.constantFrom(" ", "-", "/", "\n", "  ", " - ", "\n-");
const recase = fc.constantFrom((s) => s, (s) => s.toLowerCase(), (s) => s.toUpperCase());
const filler = fc.constantFrom("", "Built ", "Erfahrung mit ", "• ", "(");
const after = fc.constantFrom("", ".", " in production", "-Konzepten", ")", ", 3 years");

describe("a skill written in a CV", () => {
  it("is found however its words are joined and in any case", () => {
    check(fc.property(fc.constantFrom(...PHRASES), fc.array(joiner, { minLength: 4, maxLength: 4 }),
      recase, filler, after, ({ id, p }, joins, rc, before, end) => {
        const words = p.split(/[\s/-]+/);
        const written = words.map((w, i) => (i ? joins[(i - 1) % joins.length] : "") + w).join("");
        const cv = `${before}${rc(written)}${end}`;
        expect(matchCvSkills(cv, TAX).ids).toContain(id);
      }));
  });

  it("is found as either side of a slash pair", () => {
    check(fc.property(fc.constantFrom(...PHRASES), fc.constantFrom(...PHRASES), recase, ({ id: a, p: pa }, { id: b, p: pb }, rc) => {
      const ids = matchCvSkills(rc(`${pa}/${pb}`), TAX).ids;
      expect(ids).toContain(a);
      expect(ids).toContain(b);
    }));
  });
});
