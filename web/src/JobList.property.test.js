// The rule the job pane must keep for every list (HIR-494, HIR-625). The bug: after a sort
// change the pane said "Pick a job on the left" while the list had rows, because the job
// the address named was not in the new list. The rule it broke: whenever the list has
// rows, the pane's job is one of them; it is the address's job or the clicked one only
// while that job is in the list, else the first row; with no rows there is no job.
//
// Same fixed seed and the same sweep switch as profile.property.test.js.
import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { paneJobId } from "./JobList.jsx";

const SWEEP = process.env.HYPOTHESIS_PROFILE === "sweep";
const RUNS = SWEEP ? { numRuns: 2000 } : { numRuns: 200, seed: 625 };
const check = (property) => fc.assert(property, RUNS);

const rowsArb = fc.uniqueArray(fc.integer({ min: 1, max: 30 }), { maxLength: 8 }).map((ids) => ids.map((id) => ({ id })));
const idArb = fc.option(fc.integer({ min: 1, max: 30 }), { nil: null });

describe("the job pane's job", () => {
  it("is a row of the list whenever the list has rows, and none when it has none", () => {
    check(fc.property(rowsArb, idArb, idArb, (rows, openId, picked) => {
      const id = paneJobId(rows, openId, picked);
      if (rows.length) expect(rows.map((j) => j.id)).toContain(id);
      else expect(id).toBe(null);
    }));
  });

  it("keeps the address's job when it is in the list, and falls to the first row when neither job is", () => {
    check(fc.property(rowsArb.filter((r) => r.length > 0), idArb, idArb, (rows, openId, picked) => {
      const has = (x) => rows.some((j) => j.id === x);
      const id = paneJobId(rows, openId, picked);
      if (has(openId)) expect(id).toBe(openId);
      if (!has(openId) && !has(picked)) expect(id).toBe(rows[0].id);
    }));
  });
});
