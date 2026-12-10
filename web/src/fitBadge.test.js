// What the row says about a match, on the two pure text builders only: no DOM, no network.
// HIR-604: the row's pill reads "NN% match" (docs/city-page-ux-spec.md §2), and there is
// never a 0% pill. HIR-738: its tiny ring fills to the share; no colour bands.
// HIR-154: a job that lists fewer required skills than a posting normally does is never
// called a full match (HIR-626 took its "1/3" count away: it prints a percentage too). HIR-161 put "fewer" at 3 or
// fewer, so the cases below are written in absolute counts as well as in SKILL_FLOOR: a
// test that only ever says SKILL_FLOOR - 1 passes at any threshold, including the 7 that
// was the bug.
import { describe, expect, it } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MatchBox, fitTitle, matchPill } from "./JobList.jsx";
import { fit, EMPTY, LOW_MATCH, SKILL_FLOOR } from "./profile.js";

const me = (skills) => ({ ...EMPTY, skills });
const job = (required) => ({ id: 1, required_skills: required, nice_skills: [] });

// A job asking `total` required skills of which the profile covers `covered`.
const cov = (covered, total) => {
  const have = Array.from({ length: covered }, (_, i) => `have${i}`);
  const lack = Array.from({ length: total - covered }, (_, i) => `lack${i}`);
  return fit(me(have), job([...have, ...lack]));
};

const TAX = { lack0: "Kubernetes", lack1: "Go" };

// The pill's words: `text`, beside the ring it fills to `share`.
const fitBadge = (c) => matchPill(c)?.text ?? null;

describe("fitBadge", () => {
  // HIR-626: no more "1/3 match" counts. A thin job prints its plain share (Chandler,
  // 4 Dec: "why would someone who had 2/2 skills show 50% match"); only the order uses the floor.
  it("prints a percentage at 3 asks or fewer too, never an N/M count", () => {
    expect(fitBadge(cov(2, 2))).toBe("100% match");
    expect(fitBadge(cov(3, 3))).toBe("100% match");
    expect(fitBadge(cov(2, 3))).toBe("67% match");
    expect(fitBadge(cov(1, 3))).toBe("33% match");
    expect(fitBadge(cov(1, 2))).toBe("50% match");
    expect(fitBadge(cov(1, 4))).toBe("Low match");   // 25%
    for (let total = 1; total < SKILL_FLOOR; total += 1) {
      for (let covered = 1; covered <= total; covered += 1) expect(fitBadge(cov(covered, total))).not.toMatch(/\//);
    }
    // ...and the tooltip is where the short list is explained.
    expect(fitTitle(cov(2, 2), TAX)).toContain("lists only a few");
  });

  // HIR-626: under LOW_MATCH (30%) the pill says "Low match"; HIR-738 greys it.
  it("says Low match below 30% and the number from 30% up", () => {
    expect(fitBadge(cov(1, 4))).toBe("Low match");   // 25%
    expect(fitBadge(cov(2, 7))).toBe("Low match");   // 28.6%, prints as 29
    expect(fitBadge(cov(3, 10))).toBe("30% match");
    expect(fitBadge(cov(2, 6))).toBe("33% match");
    expect(fitBadge(cov(1, 20))).toBe("Low match");  // 5%
    expect(matchPill(cov(1, 4)).low).toBe(true);
    expect(matchPill(cov(3, 10)).low).toBe(false);
    expect(LOW_MATCH).toBe(0.3);
  });

  it("shows the percentage from 4 asks upwards", () => {
    expect(fitBadge(cov(SKILL_FLOOR, SKILL_FLOOR))).toBe("100% match");
    expect(fitBadge(cov(5, 8))).toBe("63% match");
    expect(fitBadge(cov(10, 14))).toBe("71% match");
  });

  // HIR-161: the rows Chandler saw tagged "few skills listed" on 4 Nov, which are normal
  // lists. These are spelled out in full because they are the bug report.
  it("gives the rows from the bug report their percentage back", () => {
    expect(fitBadge(cov(2, 6))).toBe("33% match");   // Lieferando, ML Engineer, Berlin
    expect(fitBadge(cov(3, 4))).toBe("75% match");   // Anthropic
    expect(fitBadge(cov(3, 6))).toBe("50% match");   // Anthropic
    expect(fitBadge(cov(4, 4))).toBe("100% match");
  });

  // Spec §2: never a 0% pill, and no pill for a job whose skills are unknown.
  it("shows no pill at all when nothing is covered, nothing is required, or the posting is not read", () => {
    expect(matchPill(cov(0, 5))).toBeNull();
    expect(matchPill(cov(0, 0))).toBeNull();
    expect(matchPill(null)).toBeNull();
    expect(matchPill(cov(3, 4), { read: false })).toBeNull();
    expect(matchPill(cov(3, 4), { read: true })).not.toBeNull();
  });

  // HIR-738: the ring fills to the plain share the pill prints, low matches included; the
  // four plum bands are gone, so there is no band to report.
  it("fills the ring to the share it prints, with no colour band", () => {
    expect(matchPill(cov(8, 10)).share).toBe(0.8);
    expect(matchPill(cov(2, 2)).share).toBe(1);
    expect(matchPill(cov(1, 2)).share).toBe(0.5);
    expect(matchPill(cov(1, 10)).share).toBe(0.1);     // "Low match", the arc still real
    expect(matchPill(cov(8, 10))).not.toHaveProperty("band");
  });
});

describe("fitTitle", () => {
  it("says a thinly listed job ranks lower, and why", () => {
    expect(fitTitle(cov(2, 2), TAX)).toBe(
      "You cover 2 of 2 required skills — the posting lists only a few");
  });

  it("still calls a full list fully covered a full match", () => {
    expect(fitTitle(cov(SKILL_FLOOR, SKILL_FLOOR), TAX))
      .toBe(`You cover ${SKILL_FLOOR} of ${SKILL_FLOOR} required skills — a full match`);
    // HIR-161: at 4 asks this is now a full match rather than "few skills listed".
    expect(fitTitle(cov(4, 4), TAX)).toBe("You cover 4 of 4 required skills — a full match");
  });

  // HIR-161: 3 asks is still too few to call a match, 4 is not.
  it("draws the 'lists only a few' line between 3 asks and 4", () => {
    expect(fitTitle(cov(3, 3), TAX)).toBe(
      "You cover 3 of 3 required skills — the posting lists only a few");
  });

  it("names the missing skills first whatever the list's length", () => {
    expect(fitTitle(cov(1, 3), TAX)).toBe(
      "You cover 1 of 3 required skills. Missing, most asked for first: Kubernetes, Go");
    expect(fitTitle(cov(8, 10), TAX)).toContain("Missing, most asked for first: Kubernetes, Go");
  });
});

// HIR-626, spec §3: the opened job's big number matches the row's pill, "Low" under 30%,
// and never an N/M count. The basis line under it keeps the plain count.
describe("MatchBox", () => {
  const box = (c) => renderToStaticMarkup(createElement(MatchBox, { cov: c, job: { read: true } }));
  const big = (c) => box(c).match(/<span class="n">([^<]*)<\/span>/)[1];

  it("prints the same percentage as the pill", () => {
    expect(big(cov(2, 6))).toBe("33%");
    expect(big(cov(8, 10))).toBe("80%");
    expect(big(cov(2, 2))).toBe("100%");
  });

  it("says Low under 30%, with MATCH under it and the count kept on the basis line", () => {
    expect(big(cov(1, 4))).toBe("Low");
    expect(big(cov(1, 5))).toBe("Low");
    expect(big(cov(0, 5))).toBe("Low");
    expect(box(cov(1, 4))).toContain(">Match<");
    expect(box(cov(1, 4))).toContain("1 of 4 skills");
  });

  // Chandler, 4 Dec: no "?%" box. A posting with no required skills reads Low, and says why.
  it("says Low, not ?%, when the posting lists no required skills", () => {
    const html = box({ covered: 0, total: 0, score: null, missing: [], thin: false });
    expect(html).not.toContain("?%");
    expect(big({ covered: 0, total: 0, score: null, missing: [], thin: false })).toBe("Low");
    expect(html).toContain("No required skills listed");
  });

  // HIR-737: the ring fills to the share in near-black at every score; nothing covered
  // draws no arc at all, not a dot.
  it("fills the ring to the share covered, and draws no arc for none", () => {
    const dash = (c) => (box(c).match(/stroke-dasharray="([\d.]+) /) || [])[1];
    const full = 2 * Math.PI * 42;
    expect(Number(dash(cov(7, 9)))).toBeCloseTo((7 / 9) * full, 0);
    expect(Number(dash(cov(1, 4)))).toBeCloseTo(full / 4, 0);
    expect(Number(dash(cov(2, 2)))).toBeCloseTo(full, 0);
    expect(dash(cov(0, 5))).toBeUndefined();
  });

  it("never shows an N/M count as the big number", () => {
    for (let total = 1; total <= 8; total += 1) {
      for (let covered = 0; covered <= total; covered += 1) expect(big(cov(covered, total))).not.toMatch(/\//);
    }
  });
});
