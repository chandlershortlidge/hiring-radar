// The job list in three age sections (HIR-741, docs/city-page-ux-spec.md §8a): This week,
// This month, Older, by when the job was first posted. The rows keep the order they were
// given (Best match or Newest) inside each section, so a section is the sort, split by age.
//
// Does: say which section a job is in, split a sorted list into its non-empty sections,
// and say whether Older starts folded. Pure: `now` is a parameter so a test can pin the day.
// Does NOT: sort (orderByMatch and the server do), or remember the fold (the list does).

const DAY_MS = 24 * 60 * 60 * 1000;

// Posted in the last 7 days; 8 to 30 days ago; more than 30 days ago. A job first seen
// exactly 7 days ago is still this week, exactly 30 days ago still this month. A job with
// no readable date counts as Older: nothing shows it is recent.
export const WEEK_DAYS = 7;
export const MONTH_DAYS = 30;

// Chandler's wording (10 Dec), final; the header draws it in capitals.
export const SECTIONS = [
  { key: "week", label: "This week" },
  { key: "month", label: "This month" },
  { key: "older", label: "Older" },
];

// Under this many jobs in This week and This month together, Older starts open, so a thin
// list never looks empty with everything folded away.
export const THIN_LIST = 5;

export function ageSection(job, now = Date.now()) {
  const seen = Date.parse(job?.first_seen);
  if (Number.isNaN(seen)) return "older";
  const age = now - seen;
  if (age <= WEEK_DAYS * DAY_MS) return "week";
  if (age <= MONTH_DAYS * DAY_MS) return "month";
  return "older";
}

// [{ key, label, jobs }] in section order, empty sections left out, each section's jobs in
// the order given. Returns new arrays; never mutates `jobs`.
export function splitByAge(jobs, now = Date.now()) {
  const by = { week: [], month: [], older: [] };
  for (const job of jobs) by[ageSection(job, now)].push(job);
  return SECTIONS.filter((s) => by[s.key].length).map((s) => ({ ...s, jobs: by[s.key] }));
}

// Older starts folded unless the two sections above it hold fewer than THIN_LIST jobs.
export function olderStartsOpen(sections) {
  const recent = sections.filter((s) => s.key !== "older").reduce((n, s) => n + s.jobs.length, 0);
  return recent < THIN_LIST;
}

// "3 jobs", "1 job".
export const jobCount = (n) => `${n} ${n === 1 ? "job" : "jobs"}`;
