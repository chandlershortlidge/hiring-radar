// The test bench's comparison (e2e/bench/compare.js, HIR-1007): what counts as a difference
// between a known job's written-down answer and what the browser showed, the sentence a
// failure prints, and the rule for a case marked as a known open bug.
import { describe, expect, it } from "vitest";
import { compare, rowPay, verdict } from "../e2e/bench/compare.js";

const shown = (over = {}) => ({
  state: "shown", title: "AI Engineer", company: "Tidewater AI", cities: ["New York"], salary: "$150k–180k per year",
  seniority: "Not specified", language: null, required: ["Python", "RAG"], nice_to_have: ["AWS"],
  lists: [{ city: "New York", track: "ai-engineer", listed: true, pay: "$150k–180k", us: true }], jobIds: [7], otherJobIds: [], ...over,
});
const want = (over = {}) => ({
  listed: true, title: "AI Engineer", company: "Tidewater AI", cities: ["New York"], track: "ai-engineer",
  salary: "$150k–180k per year", required: ["RAG", "Python"], nice_to_have: ["AWS"], ...over,
});
const fields = (ds) => ds.map((d) => d.field);

describe("compare", () => {
  it("finds nothing when the page shows the written-down answer, in any order", () => {
    expect(compare(want(), shown())).toEqual([]);
    expect(compare(want({ cities: ["Berlin", "Munich"] }), shown({ cities: ["Munich", "Berlin"], lists: [] }))).toEqual([]);
  });

  it("says a yearly salary shown as monthly in plain words, once", () => {
    const seen = shown({ salary: "$150,000–180,000 per month", lists: [{ city: "New York", track: "ai-engineer", listed: true, pay: "$150,000–180,000 per month", us: true }] });
    const ds = compare(want(), seen);
    expect(fields(ds)).toEqual(["salary"]);
    expect(ds[0].says).toBe("shows a salary of $150,000–180,000 per month; it should show a salary of $150k–180k per year.");
  });

  it("treats a salary where none should show, and none where one should, as differences", () => {
    expect(compare(want({ salary: null }), shown({ lists: [] }))[0].says).toBe('shows a salary of $150k–180k per year; it should show no salary ("Not specified").');
    expect(fields(compare(want(), shown({ salary: null, lists: [] })))).toEqual(["salary"]);
  });

  it("checks the pay on a US job's list row, and leaves a row elsewhere alone", () => {
    const row = (pay, us) => [{ city: "New York", track: "ai-engineer", listed: true, pay, us }];
    expect(fields(compare(want(), shown({ lists: row(null, true) })))).toEqual(["salary"]);
    expect(compare(want(), shown({ lists: row(null, false) }))).toEqual([]);
    expect(rowPay("$85–110 per hour")).toBe("$85–110 per hour");
    expect(rowPay("$165k per year")).toBe("$165k");
    expect(rowPay(null)).toBeNull();
  });

  it("does not check a salary the case says nothing about", () => {
    const e = want();
    delete e.salary;
    expect(compare(e, shown({ salary: "$1 per hour", lists: [] }))).toEqual([]);
  });

  it("names the list a job is missing from", () => {
    const ds = compare(want(), shown({ lists: [{ city: "New York", track: "ai-engineer", listed: false, pay: null, us: true }] }), { "ai-engineer": "AI Engineer" });
    expect(ds).toEqual([{ field: "track", says: "does not have this job in New York's AI Engineer job list." }]);
  });

  it("reports a wrong title, employer, city, level, language and skills", () => {
    const seen = shown({ title: "AI Engineer (m/w/d) - Voll", company: "via Clera", cities: ["Berlin"], seniority: "Junior", language: "English", required: ["Python"], nice_to_have: [], lists: [] });
    const ds = compare(want({ seniority: "Not specified", language: "German required", salary: "$150k–180k per year" }), seen);
    expect(fields(ds)).toEqual(["title", "company", "cities", "seniority", "language", "required", "nice_to_have"]);
    expect(ds[0].says).toBe('shows the title "AI Engineer (m/w/d) - Voll"; it should be "AI Engineer".');
  });

  it("a job that should be on the site and is not is one difference, whatever else is unknown", () => {
    expect(fields(compare(want(), { state: "never stored" }))).toEqual(["listed"]);
    expect(fields(compare(want(), { state: "gone" }))).toEqual(["listed"]);
    expect(fields(compare(want(), { state: "unread" }))).toEqual(["read"]);
  });

  it("a job that should not be on the site passes only when it is not", () => {
    expect(compare({ listed: false }, { state: "never stored" })).toEqual([]);
    expect(compare({ listed: false }, { state: "gone" })).toEqual([]);
    expect(fields(compare({ listed: false }, shown()))).toEqual(["listed"]);
  });

  it("two roles shown as one job, and one posting's copy shown as two, are differences", () => {
    expect(fields(compare(want({ separate_from: "other" }), shown({ otherJobIds: [7] })))).toEqual(["separate"]);
    expect(compare(want({ separate_from: "other" }), shown({ otherJobIds: [8] }))).toEqual([]);
    expect(fields(compare(want({ same_job_as: "other" }), shown({ otherJobIds: [8] })))).toEqual(["copies"]);
    expect(compare(want({ same_job_as: "other" }), shown({ otherJobIds: [7] }))).toEqual([]);
    expect(fields(compare(want(), shown({ jobIds: [7, 9] })))).toEqual(["copies"]);
  });
});

describe("verdict", () => {
  const plain = { visitor_sees: "An AI Engineer job with a salary of $150k–180k per year.", expected_to_fail: null, wrong_today: [] };
  const known = { ...plain, expected_to_fail: "HIR-922", wrong_today: ["salary"] };
  const salary = [{ field: "salary", says: "shows a salary of $150,000–180,000 per month; it should show a salary of $150k–180k per year." }];
  const title = [{ field: "title", says: 'shows the title "X"; it should be "Y".' }];

  it("an ordinary case passes with no difference and fails with one, saying both sides", () => {
    expect(verdict("c", plain, []).ok).toBe(true);
    const v = verdict("c", plain, salary);
    expect(v.ok).toBe(false);
    expect(v.message).toBe(`${plain.visitor_sees}\n\nBut the site ${salary[0].says}`);
  });

  it("a known open bug passes while it is wrong in exactly the fields the bug explains", () => {
    const v = verdict("c", known, salary);
    expect(v.ok).toBe(true);
    expect(v.message).toContain("known open bug HIR-922");
  });

  it("a known open bug that now shows the right answer fails, and says to take the mark off", () => {
    const v = verdict("salary-case", known, []);
    expect(v.ok).toBe(false);
    expect(v.message).toContain("HIR-922 looks fixed");
    expect(v.message).toContain("testbench/cases/salary-case/case.json");
  });

  it("a known open bug that is wrong in some other way fails: the mark hides nothing else", () => {
    expect(verdict("c", known, title).ok).toBe(false);
    expect(verdict("c", known, [...salary, ...title]).ok).toBe(false);
    expect(verdict("c", known, title).message).toContain("That is something else");
  });
});
