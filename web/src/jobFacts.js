// The four fact boxes of an opened job (HIR-545). Pure: each takes the job detail the API
// sends (`facts` comes from the facts reading, the rest from the skill reading) and returns
// { label, value, sub }, where `sub` is the smaller second line or null. Education may also
// carry `you`, the visitor's own degree, shown under a divider.
//
// The same four boxes on every job in a region, never dropped or swapped per job: Europe
// and the UK show Seniority, Education, work mode (labelled "On-site · Hybrid · Remote") and Language; US places show Salary in
// place of Language. A fact the posting does not state reads "Not specified".
//
// Wording is Chandler's (Dec 1, 2026) and never tells the visitor what they lack: a degree
// the profile does not list is shown as the plain fact the posting states.

import { DEGREE_NAMES, PLACES, cap } from "./format.js";

export const NOT_SPECIFIED = "Not specified";
export const LABELS = {
  seniority: "Seniority",
  education: "Education",
  // Middle dots, as on the 22 Nov design: the label names the three values (HIR-631).
  workMode: "On-site · Hybrid · Remote",
  language: "Language",
  salary: "Salary",
};
export const WORK_MODES = { on_site: "On-site", hybrid: "Hybrid", remote: "Remote" };
const CURRENCY_SIGNS = { USD: "$", EUR: "€", GBP: "£", CHF: "CHF " };
const PERIODS = { year: "per year", month: "per month", hour: "per hour" };

// The server says which region a job is in; an older response that does not falls back to
// the job's shown city, so a US job never shows the Europe boxes.
const US_PLACES = new Set(PLACES.filter((p) => p.group === "United States").map((p) => p.name));
export const isUS = (d) => (d?.region ? d.region === "us" : US_PLACES.has(d?.city));

// "6+ years", "3–5 years", "1 year".
export function yearsLine(f) {
  if (!f || f.years_min == null) return null;
  if (f.years_max != null && f.years_max !== f.years_min) return `${f.years_min}–${f.years_max} years`;
  const plus = f.years_max == null ? "+" : "";
  return `${f.years_min}${plus} year${f.years_min === 1 && !plus ? "" : "s"}`;
}


// Seniority's second line is the years the posting asks for, and nothing else
// (Chandler, Dec 1): the level alone needs no explaining.
export function seniorityBox(d) {
  if (!d.seniority) return { label: LABELS.seniority, value: NOT_SPECIFIED, sub: null };
  return { label: LABELS.seniority, value: cap(d.seniority), sub: yearsLine(d.facts) };
}

// Under the job's ask, the visitor's own degree, "You: Bachelor's, Journalism" (level alone
// when the profile has no field), so they can judge whether it counts (HIR-673, spec §7 "In
// the job"). Only when the profile has a degree and the job names one, and never coloured or
// compared: whether a field counts is the visitor's call, not ours.
export function youDegree(profile) {
  const level = DEGREE_NAMES[profile?.degree];
  if (!level) return null;
  const field = (profile.degree_field || "").trim();
  return `You: ${level}${field ? `, ${field}` : ""}`;
}

export function educationBox(d, profile = null) {
  if (!d.degree) return { label: LABELS.education, value: "No degree asked", sub: null };
  const field = d.facts?.education_field || null;
  const preferred = d.degree_requirement === "nice_to_have" ? "preferred" : d.degree_or_equivalent ? "or equivalent" : null;
  const sub = field && preferred ? `${field} · ${preferred}` : field || (preferred ? cap(preferred) : null);
  const box = { label: LABELS.education, value: DEGREE_NAMES[d.degree] || cap(d.degree), sub };
  const you = youDegree(profile);
  return you ? { ...box, you } : box;
}

export function workModeBox(d) {
  const mode = WORK_MODES[d.facts?.work_mode];
  return { label: LABELS.workMode, value: mode || NOT_SPECIFIED, sub: null };
}

// Every posting is checked for German, so this box always has an answer. German required
// is the one disqualifying fact, so it is the one box that gets colour (`warn`, a coral
// edge; spec §4) and it says so in those words, whether the posting asks for German
// outright or is written in it: "German" alone read as "the job is in German" (HIR-698).
export function languageBox(d) {
  if (d.german === "required") return { label: LABELS.language, value: "German required", sub: null, warn: true };
  if (d.german === "nice_to_have") return { label: LABELS.language, value: "English", sub: "German a plus" };
  return { label: LABELS.language, value: "English", sub: null };
}

// "$251k–286k" for yearly figures, the plain amounts otherwise ("$65–80" per hour);
// "Up to £90k" when the posting gives only a top figure (HIR-570).
export function salaryText(f) {
  if (!f || f.salary_max == null) return null;
  const sign = CURRENCY_SIGNS[f.salary_currency] ?? `${f.salary_currency} `;
  const k = f.salary_period === "year" && (f.salary_min ?? f.salary_max) >= 1000;
  const n = (x) => (k ? `${Math.round(x / 1000)}k` : x.toLocaleString("en-US"));
  if (f.salary_min == null) return `Up to ${sign}${n(f.salary_max)}`;
  return f.salary_max != null && f.salary_max !== f.salary_min
    ? `${sign}${n(f.salary_min)}–${n(f.salary_max)}` : `${sign}${n(f.salary_min)}`;
}

// The pay on a list row (HIR-695): US jobs only, in the Salary box's own words, and
// nothing at all when the posting states none. A list job carries its pay as `salary`
// ({min, max, currency, period}, app/queries.py) rather than in `facts`. Pay that is not
// yearly keeps its period ("$65–80 per hour"), which the box shows on its second line, so
// an hourly figure never reads as a year's pay.
export function rowSalary(j) {
  const s = j?.salary;
  if (!s || !isUS(j)) return null;
  const text = salaryText({ salary_min: s.min, salary_max: s.max, salary_currency: s.currency, salary_period: s.period });
  if (!text) return null;
  return s.period && s.period !== "year" && PERIODS[s.period] ? `${text} ${PERIODS[s.period]}` : text;
}

export function salaryBox(d) {
  const text = salaryText(d.facts);
  return { label: LABELS.salary, value: text || NOT_SPECIFIED, sub: text ? PERIODS[d.facts.salary_period] || null : null };
}

export function factBoxes(d, profile = null) {
  return [seniorityBox(d), educationBox(d, profile), workModeBox(d), isUS(d) ? salaryBox(d) : languageBox(d)];
}
