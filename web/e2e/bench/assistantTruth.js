// What the AI assistant connection must answer on the bench (HIR-1009), worked out from the
// answers written down for the known postings (testbench/cases/*/case.json). Pure, so the
// unit tests (src/benchAssistant.test.js) check it without a server.
//
// Does: turn each case's written-down answer into what the job is, per stored job; say for a
// filter which jobs a search must return and which it may; give the counts skill demand,
// related skills and profile matching must show; and turn one job as a tool returns it into
// what a visitor would read (the same shape compare.js takes), so a tool's job is held to
// exactly the rules the job page is held to.
// Does NOT: call the server, or decide whether a difference is a known open bug (verdict in
// compare.js does that for one job; here a known open bug makes a job "maybe" for the fields
// it gets wrong, so it can neither pass nor fail a count).
//
// A job is "sure" for a field when a case that became it writes that field down and no open
// bug marked on that case gets it wrong; otherwise it is "maybe". A count is only checked
// where every job it could include is sure: a count with a maybe in it is skipped, and the
// spec checks that enough counts were left to mean something.
import { salaryBox, seniorityBox, languageBox } from "../../src/jobFacts.js";

const FIELDS = ["title", "company", "cities", "track", "salary", "seniority", "required", "nice_to_have"];
const MAYBE = Symbol("maybe");

// Company names and titles come back between markers that tell a model they are the
// employer's words (app/mcp_output.py); the visitor reads the words alone.
export function unwrap(text) {
  if (typeof text !== "string") return text;
  return text
    .replace(/^\[EMPLOYER (?:TEXT|POSTING) START:[^\]]*\]\s*/, "")
    .replace(/\s*\[EMPLOYER (?:TEXT|POSTING) END\]$/, "");
}

const sameJSON = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const norm = (v) => (Array.isArray(v) ? [...v].sort() : v);

// job id -> { listed: true | false | MAYBE, closed: boolean, title, company, cities, track,
// salary, seniority, required (skill ids), nice_to_have (shown names), cases: [case id] }.
// Every field is a value, MAYBE, or undefined (no case writes it down).
export function jobsFromCases(cases, skillIdOf) {
  const jobs = new Map();
  for (const [caseId, c] of Object.entries(cases)) {
    for (const id of c.job_ids) {
      if (!jobs.has(id)) jobs.set(id, { id, closed: false, cases: [], votes: {} });
      const j = jobs.get(id);
      j.cases.push(caseId);
      // A case marked `closes` is on its board during the first collection only, so the
      // bench holds it as a closed job (HIR-1240): get_job still opens it, but the
      // assistant's open-job searches and counts leave it out.
      if (c.closes) j.closed = true;
      // A field an open bug gets wrong is in doubt; the rest of the case still holds (a job
      // wrongly hidden is still in the city its case names).
      const wrong = new Set(c.wrong_today || []);
      const vote = (f, v) => (j.votes[f] ||= []).push(wrong.has(f) ? MAYBE : norm(v));
      vote("listed", c.expect.listed);
      for (const f of FIELDS) if (f in c.expect) vote(f, f === "required" ? c.expect.required.map(skillIdOf) : c.expect[f]);
      // Two postings stored as one job, or one stored twice, when they should not be: which
      // job holds what is in doubt.
      if (wrong.has("copies") || wrong.has("separate")) j.votes.listed.push(MAYBE);
    }
  }
  for (const j of jobs.values()) {
    for (const [f, vs] of Object.entries(j.votes)) {
      const trusted = vs.filter((v) => v !== MAYBE);
      // A known bug makes the field "maybe" unless another case vouches for the job. A job
      // that is in doubt as a whole (not listed, merged by mistake) stays in doubt.
      if (f === "listed" && vs.includes(MAYBE)) j[f] = MAYBE;
      else if (!trusted.length) j[f] = MAYBE;
      else j[f] = trusted.every((v) => sameJSON(v, trusted[0])) ? trusted[0] : MAYBE;
    }
    delete j.votes;
  }
  return jobs;
}

export const isMaybe = (v) => v === MAYBE || v === undefined;

// Whether an open job falls under a filter of places and career tracks: true, false or MAYBE.
function inScope(j, { city = [], family = [] } = {}) {
  if (j.listed === false || j.closed) return false;
  const checks = [j.listed === MAYBE ? MAYBE : true];
  if (city.length) checks.push(isMaybe(j.cities) ? MAYBE : j.cities.some((c) => city.includes(c)));
  if (family.length) checks.push(isMaybe(j.track) ? MAYBE : family.includes(j.track));
  if (checks.includes(false)) return false;
  return checks.includes(MAYBE) ? MAYBE : true;
}

// The jobs a search over these places and tracks must return, and those it may.
export function searchSets(jobs, filter) {
  const sure = [], maybe = [];
  for (const j of jobs.values()) {
    const s = inScope(j, filter);
    if (s === true) sure.push(j.id);
    else if (s === MAYBE) maybe.push(j.id);
  }
  return { sure: sure.sort((a, b) => a - b), maybe: maybe.sort((a, b) => a - b) };
}

// The jobs under a filter, when every one of them is sure and has its required skills
// written down; null when any is in doubt.
export function sureScope(jobs, filter, fields = ["required"]) {
  const { sure, maybe } = searchSets(jobs, filter);
  if (maybe.length) return null;
  const scoped = sure.map((id) => jobs.get(id));
  return scoped.every((j) => fields.every((f) => !isMaybe(j[f]))) ? scoped : null;
}

const pct = (n, d) => Math.round((1000 * n) / d) / 10;

// skill_demand's right answer for a filter: total, and per skill id the jobs requiring it.
export function skillDemand(jobs, filter) {
  const scoped = sureScope(jobs, filter);
  if (!scoped) return null;
  const counts = {};
  for (const j of scoped) for (const s of new Set(j.required)) counts[s] = (counts[s] || 0) + 1;
  const skills = Object.fromEntries(Object.entries(counts).map(([s, n]) => [s, { count: n, pct: pct(n, scoped.length) }]));
  return { total: scoped.length, skills };
}

// related_skills' right numbers for given skills under a filter: total, selected_count, and
// per other skill its count among the selected jobs, pct and base_pct.
export function relatedSkills(jobs, given, filter) {
  const scoped = sureScope(jobs, filter);
  if (!scoped) return null;
  const selected = scoped.filter((j) => given.every((g) => j.required.includes(g)));
  const per = {};
  for (const j of scoped) {
    for (const s of new Set(j.required)) {
      if (given.includes(s)) continue;
      per[s] ||= { count: 0, base: 0 };
      per[s].base += 1;
      if (selected.includes(j)) per[s].count += 1;
    }
  }
  const skills = {};
  for (const [s, { count, base }] of Object.entries(per)) {
    skills[s] = { count, pct: selected.length ? pct(count, selected.length) : 0, base_pct: pct(base, scoped.length) };
  }
  return { total: scoped.length, selected_count: selected.length, skills };
}

// The skills a profile has, with every broader skill they fall under (AWS meets Cloud).
export function withParents(skills, parentsOf) {
  const have = new Set();
  const add = (s) => { if (have.has(s)) return; have.add(s); for (const p of parentsOf[s] || []) add(p); };
  skills.forEach(add);
  return have;
}

// match_profile's right covered/total for each job under a filter, for a profile's skills.
export function profileFit(jobs, skills, parentsOf, filter) {
  const scoped = sureScope(jobs, filter);
  if (!scoped) return null;
  const have = withParents(skills, parentsOf);
  const out = {};
  for (const j of scoped) {
    const units = [...new Set(j.required)];
    const covered = units.filter((u) => have.has(u)).length;
    out[j.id] = { covered, total: units.length, score: units.length ? covered / units.length : null };
  }
  return out;
}

// One job as get_job returns it, read as the job page reads it (the `seen` of compare.js).
// `displayOf`: skill id -> the name a chip shows; `isUS`: whether a place is in the US.
export function seenFromTool(job, displayOf, isUS) {
  if (!job) return { state: "gone" };
  if (job.read === false) return { state: "unread" };
  const flat = (units) => units.flatMap((u) => (Array.isArray(u) ? u : [u])).map((s) => displayOf(s));
  const nice = flat(job.nice_to_have_skills || []);
  // The job page adds "German" to Nice to have outside the US when German is a plus.
  if (job.german === "nice_to_have" && !job.places.some(isUS)) nice.push("German");
  const s = job.salary;
  const box = salaryBox({ facts: s ? { salary_min: s.min, salary_max: s.max, salary_currency: s.currency, salary_period: s.period } : null });
  return {
    state: "shown",
    title: unwrap(job.title),
    company: unwrap(job.company),
    cities: job.places,
    salary: box.value === "Not specified" ? null : [box.value, box.sub].filter(Boolean).join(" "),
    seniority: seniorityBox({ seniority: job.seniority, facts: null }).value,
    language: languageBox({ german: job.german }).value,
    required: flat(job.required_skills || []),
    nice_to_have: nice,
  };
}

// The jobs whose posting mentions a word, as search_postings finds them (a whole word, any
// case), from the postings as written (testbench/cases/<id>/posting.txt): those it must
// return and those it may. `postingsOf`: job -> the posting texts of the cases that became it.
export function mentionSets(jobs, postingsOf, word, filter = {}) {
  const re = new RegExp(`\\b${word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "i");
  const sure = [], maybe = [];
  for (const j of jobs.values()) {
    const s = inScope(j, filter);
    if (s === false) continue;
    const hits = postingsOf(j).map((t) => re.test(t));
    if (!hits.some(Boolean)) continue;
    // A job stored from several postings that disagree may carry either one's text.
    if (s === true && hits.every(Boolean)) sure.push(j.id);
    else maybe.push(j.id);
  }
  return { sure: sure.sort((a, b) => a - b), maybe: maybe.sort((a, b) => a - b) };
}
