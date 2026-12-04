// What the row says about a match, on the two pure text builders only: no DOM, no network.
// HIR-604: the row's pill reads "NN% match" in one of four plum bands (docs/city-page-ux-spec.md
// §2, §6), and there is never a 0% pill.
// HIR-154: a job that lists fewer required skills than a posting normally does shows the
// count without a percentage and is never called a full match. HIR-161 put "fewer" at 3 or
// fewer, so the cases below are written in absolute counts as well as in SKILL_FLOOR: a
// test that only ever says SKILL_FLOOR - 1 passes at any threshold, including the 7 that
// was the bug.
import { describe, expect, it } from "vitest";
import { fitTitle, matchPill } from "./JobList.jsx";
import { fit, EMPTY, SKILL_FLOOR } from "./profile.js";

const me = (skills) => ({ ...EMPTY, skills });
const job = (required) => ({ id: 1, required_skills: required, nice_skills: [] });

// A job asking `total` required skills of which the profile covers `covered`.
const cov = (covered, total) => {
  const have = Array.from({ length: covered }, (_, i) => `have${i}`);
  const lack = Array.from({ length: total - covered }, (_, i) => `lack${i}`);
  return fit(me(have), job([...have, ...lack]));
};

const TAX = { lack0: "Kubernetes", lack1: "Go" };

// The pill's words: `text`, with the band it is drawn in.
const fitBadge = (c) => matchPill(c)?.text ?? null;

describe("fitBadge", () => {
  it("names the count plainly, without a percentage, at 3 asks or fewer", () => {
    expect(fitBadge(cov(2, 2))).toBe("2/2 match");
    expect(fitBadge(cov(1, 3))).toBe("1/3 match");
    expect(fitBadge(cov(3, 3))).toBe("3/3 match");
    // The last thin width, whatever the threshold is set to.
    expect(fitBadge(cov(SKILL_FLOOR - 1, SKILL_FLOOR - 1)))
      .toBe(`${SKILL_FLOOR - 1}/${SKILL_FLOOR - 1} match`);
    // ...and the tooltip is where "few skills listed" is said.
    expect(fitTitle(cov(2, 2), TAX)).toContain("few skills listed");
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

  // Spec §6: four bands, stepped. A thin job is banded on the ratio it is judged by
  // (2 of 2 reads as 2 of SKILL_FLOOR), the same ratio the list sorts it by.
  it("draws the pill in the band its score falls in", () => {
    expect(matchPill(cov(8, 10)).band).toBe("m80");    // 80%
    expect(matchPill(cov(10, 10)).band).toBe("m80");
    expect(matchPill(cov(6, 10)).band).toBe("m60");    // 60%
    expect(matchPill(cov(7, 10)).band).toBe("m60");
    expect(matchPill(cov(5, 10)).band).toBe("m45");    // 50%
    expect(matchPill(cov(2, 4)).band).toBe("m45");     // 50%, the floor width
    expect(matchPill(cov(4, 10)).band).toBe("m0");     // 40%
    expect(matchPill(cov(1, 10)).band).toBe("m0");
    expect(matchPill(cov(2, 2)).band).toBe("m45");     // judged as 2 of 4
    expect(matchPill(cov(3, 3)).band).toBe("m60");     // judged as 3 of 4
  });
});

describe("fitTitle", () => {
  it("refuses 'a full match' to a job that listed too little, and says why", () => {
    expect(fitTitle(cov(2, 2), TAX)).toBe(
      "You cover 2 of 2 required skills — but few skills listed, so this is not a full match");
  });

  it("still calls a full list fully covered a full match", () => {
    expect(fitTitle(cov(SKILL_FLOOR, SKILL_FLOOR), TAX))
      .toBe(`You cover ${SKILL_FLOOR} of ${SKILL_FLOOR} required skills — a full match`);
    // HIR-161: at 4 asks this is now a full match rather than "few skills listed".
    expect(fitTitle(cov(4, 4), TAX)).toBe("You cover 4 of 4 required skills — a full match");
  });

  // HIR-161: 3 asks is still too few to call a match, 4 is not.
  it("draws the 'not a full match' line between 3 asks and 4", () => {
    expect(fitTitle(cov(3, 3), TAX)).toBe(
      "You cover 3 of 3 required skills — but few skills listed, so this is not a full match");
  });

  it("names the missing skills first whatever the list's length", () => {
    expect(fitTitle(cov(1, 3), TAX)).toBe(
      "You cover 1 of 3 required skills. Missing, most asked for first: Kubernetes, Go");
    expect(fitTitle(cov(8, 10), TAX)).toContain("Missing, most asked for first: Kubernetes, Go");
  });
});
