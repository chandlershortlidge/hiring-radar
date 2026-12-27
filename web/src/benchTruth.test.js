// What every page of the bench site should show (e2e/bench/truth.js, HIR-1010): one entry
// per stored job from the known postings, the lists and orders a page must show, and the
// rule that a field a known open bug gets wrong is left out of the comparison.
import { describe, expect, it } from "vitest";
import { jobsFrom, listOf, openOnly, salaryMax, skillCounts, SORT_ORDER, sure, unsureIn } from "../e2e/bench/truth.js";

const model = (over = {}) => ({
  record_skills: {
    skills: [{ skill_id: "python", requirement: "required" }, { skill_id: "aws", requirement: "nice_to_have" }],
    seniority: null, german: null, degree: null, degree_requirement: null, degree_or_equivalent: false, production: null, ...over,
  },
  record_facts: {},
});
const kase = (jobIds, expect, extra = {}) => ({ job_ids: jobIds, expect: { listed: true, ...expect }, ...extra });

describe("salaryMax", () => {
  it("reads the highest figure the job page words", () => {
    expect(salaryMax("$95k–115k per year")).toBe(115000);
    expect(salaryMax("$85–110 per hour")).toBe(110);
    expect(salaryMax("Up to $170k per year")).toBe(170000);
    expect(salaryMax("€70k–90k per year")).toBe(90000);
    expect(salaryMax(null)).toBeNull();
  });
});

describe("jobsFrom", () => {
  const cases = {
    berlin: kase([17], { track: "ml-engineer", cities: ["Berlin"], company: "Riverbend", title: "ML Engineer" }),
    munich: kase([17], { track: "ml-engineer", cities: ["Munich"] }),
    gone: kase([], { listed: false }, {}),
    turned: { job_ids: [3], expect: { listed: false } },
    hidden: kase([4], { track: "ai-engineer", cities: ["Berlin"], company: "Tessellate" }, { expected_to_fail: "HIR-927", wrong_today: ["listed"] }),
    pay: kase([9], { track: "ai-engineer", cities: ["Berlin"], salary: "€70k–90k per year" }, { expected_to_fail: "HIR-925", wrong_today: ["salary"] }),
    closes: kase([38], { track: "ai-engineer", cities: ["Chicago"] }, { closes: true }),
  };
  const models = Object.fromEntries(Object.keys(cases).map((k) => [k, model(k === "pay" ? { seniority: "senior", german: "required" } : {})]));
  const postings = { munich: { company: "Riverbend" }, pay: { company: "Spreewald" } };
  const jobs = jobsFrom(cases, models, postings);
  const one = (id) => jobs.find((j) => j.id === id);

  it("makes one job of a posting and its copies, in all their cities", () => {
    expect(jobs.map((j) => j.id).sort()).toEqual([17, 4, 9, 38].sort());
    expect(one(17)).toMatchObject({ cities: ["Berlin", "Munich"], track: "ml-engineer", company: "Riverbend", title: "ML Engineer" });
  });

  it("leaves out postings the site must not show", () => {
    expect(one(3)).toBeUndefined();
  });

  it("takes the employer from the board when the answer does not name it", () => {
    expect(one(9).company).toBe("Spreewald");
  });

  it("reads level, German, required and mentioned skills from the recorded answer", () => {
    expect(one(9)).toMatchObject({ seniority: "senior", german: "required", required: ["python"], mentioned: ["python", "aws"] });
    expect(one(17).seniority).toBe("unstated");
  });

  it("marks the fields a known open bug gets wrong, and nothing else", () => {
    expect([...one(4).unsure]).toEqual(["listed"]);
    expect([...one(9).unsure]).toEqual(["salary"]);
    expect([...one(17).unsure]).toEqual([]);
    expect(unsureIn(jobs, "listed")).toEqual(new Set([4]));
    expect(sure([9, 4, 17], unsureIn(jobs, "listed"))).toEqual([9, 17]);
  });

  it("keeps a closed job in its city's list and out of every count of open jobs", () => {
    expect(one(38).closed).toBe(true);
    expect(one(17).closed).toBe(false);
    expect(listOf(jobs, { cities: ["Chicago"] })).toEqual([]);
    expect(listOf(jobs, { cities: ["Chicago"], includeClosed: true }).map((j) => j.id)).toEqual([38]);
    expect(openOnly(listOf(jobs, { cities: ["Chicago"], includeClosed: true }))).toEqual([]);
    expect(openOnly(listOf(jobs, { cities: ["Berlin"] })).map((j) => j.id).sort()).toEqual([17, 4, 9].sort());
  });

  it("lists a city's jobs, one track's, or the ones a filter keeps", () => {
    expect(listOf(jobs, { cities: ["Munich"] }).map((j) => j.id)).toEqual([17]);
    expect(listOf(jobs, { cities: ["Berlin"], track: "ai-engineer" }).map((j) => j.id).sort()).toEqual([4, 9]);
    expect(listOf(jobs, { keep: (j) => j.german === "required" }).map((j) => j.id)).toEqual([9]);
  });
});

describe("SORT_ORDER", () => {
  const j = (id, company, salaryMax = null) => ({ id, company, salaryMax });
  const order = (sort, list) => [...list].sort(SORT_ORDER[sort]).map((x) => x.id);
  const list = [j(1, "beta", 90000), j(2, "Alpha"), j(3, "alpha", 165000), j(4, "Zeta", 110)];

  it("Newest is the highest job number first, Oldest the lowest", () => {
    expect(order("newest", list)).toEqual([4, 3, 2, 1]);
    expect(order("oldest", list)).toEqual([1, 2, 3, 4]);
  });

  it("Company is by name ignoring case, Newest among one employer", () => {
    expect(order("company", list)).toEqual([3, 2, 1, 4]);
  });

  it("Salary is the highest stated figure first and no pay last, whatever the period", () => {
    expect(order("salary", list)).toEqual([3, 1, 4, 2]);
  });
});

describe("skillCounts", () => {
  it("counts each job once per required skill, and no skill off the skill list", () => {
    const jobs = [{ required: ["python", "python", "sql"] }, { required: ["python", "new:Quillscript"] }];
    expect(skillCounts(jobs)).toEqual({ python: 2, sql: 1 });
  });
});
