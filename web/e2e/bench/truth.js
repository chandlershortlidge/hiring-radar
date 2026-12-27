// What every page of the bench site should show, worked out from the known postings alone
// (HIR-1010), never from the site's own answers: a page is compared with this, so asking
// the site what it should show would only check the site against itself.
//
// Does: turn the bench's cases (testbench/cases/<id>/case.json for where a posting is and
// what it is, model.json for what a correct reading of it says) into one entry per stored
// job, and answer the questions a page asks: which jobs are in this city's list for this
// track, in which order for each sort, how many ask for each skill, how many under each
// filter. Pure apart from reading the case files, so src/benchTruth.test.js checks it
// without a browser.
// Does NOT: open a page or call the site.
//
// A known open bug: a case marked "expected_to_fail" with "wrong_today" (testbench/README.md)
// is wrong on the site today in exactly those checks. A job is left out of a comparison
// that rests on a field its bug gets wrong ("listed" leaves it out of every list, "salary"
// out of the salary order, "seniority" out of the seniority menu), so the open bug fails
// known-jobs.spec.js, where it is listed, and nothing here. The day its mark comes off,
// the job counts here too, with nothing to change in this file.
import { readFileSync } from "node:fs";
import { join } from "node:path";

// Which fields of a job each of the case's checks stands for.
const CHECK_FIELDS = {
  listed: ["listed"],
  cities: ["listed"],
  track: ["listed"],
  // A copy or a second role is already in the job numbers the bench recorded: one job for
  // two postings is one entry here, so these leave no field unsure.
  copies: [],
  separate: [],
  read: ["listed", "skills"],
  required: ["skills"],
  nice_to_have: ["skills"],
  salary: ["salary"],
  seniority: ["seniority"],
  language: ["german"],
  title: ["title"],
  company: ["company"],
};

// The highest figure in a salary as the job page words it: "$95k–115k per year" -> 115000,
// "$85–110 per hour" -> 110, "Up to $170k per year" -> 170000. The salary sort orders by
// this stored figure, whatever its currency or period (app/queries.py SORTS).
export function salaryMax(words) {
  if (words == null) return null;
  const figures = [...words.matchAll(/(\d[\d,.]*)(k?)/g)].map(([, n, k]) => Number(n.replace(/,/g, "")) * (k ? 1000 : 1));
  return figures.length ? Math.max(...figures) : null;
}

// One entry per stored job: { id, title, company, cities, track, salaryMax, seniority,
// german, degree, production, required, mentioned, closed, unsure }. `closed`: its board
// stopped listing it after the first collection (a case with "closes", HIR-1240). `cases` is the manifest's (case id ->
// { job_ids, expect, wrong_today }); `models` is case id -> model.json, and `postings` case id
// -> case.json (the employer as the board names it, when `expect` does not say). Several
// cases can be one job (a copy on a second board): their cities add up and the first word wins.
export function jobsFrom(cases, models, postings = {}) {
  const byId = new Map();
  for (const [caseId, c] of Object.entries(cases)) {
    const e = c.expect;
    if (!e.listed) continue;
    const r = models[caseId].record_skills;
    for (const id of c.job_ids) {
      const j = byId.get(id) || { id, cities: [], unsure: new Set(), cases: [] };
      j.cases.push(caseId);
      j.title ??= e.title;
      j.company ??= e.company ?? postings[caseId]?.company;
      j.track ??= e.track;
      for (const city of e.cities || []) if (!j.cities.includes(city)) j.cities.push(city);
      if ("salary" in e && !("salary" in j)) { j.salary = e.salary; j.salaryMax = salaryMax(e.salary); }
      j.seniority ??= r.seniority || "unstated";
      j.german ??= r.german;
      j.degree ??= r.degree && !r.degree_or_equivalent && r.degree_requirement === "required" ? "required" : r.degree ? "open" : "none";
      j.production ??= r.production;
      j.required ??= r.skills.filter((s) => s.requirement === "required").map((s) => s.skill_id);
      j.mentioned ??= r.skills.map((s) => s.skill_id);
      j.closed ??= Boolean(c.closes);
      for (const check of c.wrong_today || []) for (const f of CHECK_FIELDS[check] || [check]) j.unsure.add(f);
      byId.set(id, j);
    }
  }
  return [...byId.values()];
}

// Read the bench's own files: the manifest the bench wrote, every case's case.json and model.json.
export function loadTruth(manifestPath, casesDir) {
  const cases = JSON.parse(readFileSync(manifestPath, "utf8")).cases;
  const read = (name) => Object.fromEntries(Object.keys(cases).map((id) => [id, JSON.parse(readFileSync(join(casesDir, id, name), "utf8"))]));
  return jobsFrom(cases, read("model.json"), read("case.json"));
}

// --- what a page should show -----------------------------------------------------------

// The jobs a list holds at the default "Currently open" window (HIR-1316): open jobs in
// any of `cities` (all when empty), on `track` (all when null), and passing `keep`. Pass
// `includeClosed: true` for widened windows ("All"). Jobs a known open bug may keep off the
// list or add to it are in it here; compare with `same`, which leaves them out on both sides.
export function listOf(jobs, { cities = [], track = null, keep = () => true, includeClosed = false } = {}) {
  return jobs.filter((j) => (includeClosed || !j.closed)
    && (!cities.length || j.cities.some((c) => cities.includes(c)))
    && (!track || j.track === track)
    && keep(j));
}

// The jobs of `list` still open (kept as a helper for callers that pass an unfiltered list).
export const openOnly = (list) => list.filter((j) => !j.closed);

// The jobs a known open bug makes wrong in any of `fields`: they are not compared.
export function unsureIn(jobs, ...fields) {
  return new Set(jobs.filter((j) => fields.some((f) => j.unsure.has(f))).map((j) => j.id));
}

// Two lists of job numbers, with the ones in `unsure` taken out of both.
export const sure = (ids, unsure) => ids.filter((id) => !unsure.has(id));

// Every job on the bench came in in one collection, so they share one first-seen time and
// the server's tie-break decides: Newest is the highest job number first, Oldest the
// lowest. Company is by name, A to Z (ties: Newest). Salary is the highest stated figure
// first, then the jobs that state none, Newest among each. (app/queries.py SORTS.)
const NEWEST = (a, b) => b.id - a.id;
// The database's order for text: character by character, not a language's alphabet.
const byText = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
export const SORT_ORDER = {
  newest: NEWEST,
  oldest: (a, b) => a.id - b.id,
  company: (a, b) => byText(a.company.toLowerCase(), b.company.toLowerCase()) || NEWEST(a, b),
  salary: (a, b) => (a.salaryMax == null) - (b.salaryMax == null) || (b.salaryMax ?? 0) - (a.salaryMax ?? 0) || NEWEST(a, b),
};

// How many of `jobs` ask for each skill as required: { skill_id: count }.
export function skillCounts(jobs) {
  const out = {};
  // A skill the model proposed that is not on the skill list ("new:...") has no bar.
  for (const j of jobs) for (const s of new Set(j.required)) if (!s.startsWith("new:")) out[s] = (out[s] || 0) + 1;
  return out;
}
