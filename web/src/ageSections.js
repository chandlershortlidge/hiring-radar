// The job list under Newest in three age sections (HIR-741, docs/city-page-ux-spec.md §8a):
// This week, This month, Older, by when the job was first posted. The rows keep the order
// they were given inside each section, so a section is the sort, split by age. Best match
// has no sections since HIR-662: it is one list in match order.
//
// Does: say which section a job is in, split a sorted list into its non-empty sections,
// say which sections are fully loaded (so their counts are whole), and say whether Older
// starts open. Pure: `now` is a parameter so a test can pin the day.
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

// The sections whose every job is in hand (HIR-885), as a Set of keys. The list loads 20
// jobs at a time, newest first, so a section is complete once a job of a later section has
// loaded, and every section is complete once the whole list has. Until then its count
// would be the jobs loaded so far, not the jobs in the section, so the list leaves it out.
// `loaded` is the server's rows in its order (newest first), archived ones included: an
// archived row still shows how far the loading has got.
export function completeSections(loaded, allLoaded, now = Date.now()) {
  const keys = SECTIONS.map((s) => s.key);
  if (allLoaded) return new Set(keys);
  if (!loaded.length) return new Set();
  const reached = keys.indexOf(ageSection(loaded[loaded.length - 1], now));
  return new Set(keys.slice(0, reached));
}

// Older starts open on every list; it folds only when the visitor clicks Hide (Chandler,
// 10 Dec, HIR-756 — replaces HIR-741's "folded unless the list is thin").
export const OLDER_STARTS_OPEN = true;

// "3 jobs", "1 job".
export const jobCount = (n) => `${n} ${n === 1 ? "job" : "jobs"}`;
