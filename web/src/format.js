// A posting stored but not read by the model yet (HIR-486). The API marks it `read: false`
// (HIR-484): its skills and its German, degree and production asks are unknown, not absent.
// So the list and the job page say so instead of showing an empty skill list, and Best fit
// does not score it. A row with no `read` field (an older response) counts as read.
export const notRead = (job) => job?.read === false;
export const NOT_READ = "not read yet";

export const SOURCE_CODES = {
  arbeitnow: ["AB", "arbeitnow"],
  startup_jobs: ["SJ", "startup.jobs"],
  greenhouse: ["GH", "Greenhouse"],
  lever: ["LV", "Lever"],
  ashby: ["AS", "Ashby"],
  join: ["JN", "JOIN"],
  arbeitsagentur: ["BA", "Bundesagentur für Arbeit"],
  jsearch: ["JS", "JSearch (Google for Jobs)"],
  url: ["URL", "Pasted link"],
  paste: ["TXT", "Pasted text"],
  screenshot: ["IMG", "Screenshot"],
};
export const sourceCode = (s) => (SOURCE_CODES[s] || [s.toUpperCase().slice(0, 3), s]);

// PLACES is every filterable place, EU-remote included (DECISIONS 2026-10-26). It is the
// option list for the city picker, the market grid and compare mode's tokens, so a newly
// launched city appears in all three by being added here and nowhere else (HIR-188).
// Each entry carries:
//   name    what the server stores in job.city and what a person reads
//   slug    the URL segment — /berlin/ai-engineer
//   group   which heading it sits under, one of PLACE_GROUPS
//   aliases extra words the picker's search box matches, beyond name and group
export const PLACES = [
  { name: "Berlin", slug: "berlin", group: "Germany", aliases: ["deutschland", "de"] },
  { name: "Hamburg", slug: "hamburg", group: "Germany", aliases: ["deutschland", "de", "hh"] },
  { name: "Frankfurt", slug: "frankfurt", group: "Germany", aliases: ["deutschland", "de", "frankfurt am main", "ffm"] },
  { name: "Munich", slug: "munich", group: "Germany", aliases: ["deutschland", "de", "münchen", "muenchen", "muc"] },
  { name: "Remote (EU)", slug: "remote-eu", group: "Remote", aliases: ["remote", "eu", "europe", "anywhere"] },
  { name: "San Francisco", slug: "san-francisco", group: "United States", aliases: ["sf", "bay area", "usa", "us", "california"] },
  { name: "New York", slug: "new-york", group: "United States", aliases: ["nyc", "usa", "us", "manhattan", "brooklyn"] },
  { name: "Austin", slug: "austin", group: "United States", aliases: ["atx", "usa", "us", "texas"] },
  { name: "Boston", slug: "boston", group: "United States", aliases: ["usa", "us", "massachusetts", "cambridge"] },
  { name: "Seattle", slug: "seattle", group: "United States", aliases: ["usa", "us", "washington", "bellevue", "redmond"] },
  { name: "Los Angeles", slug: "los-angeles", group: "United States", aliases: ["la", "usa", "us", "california", "santa monica"] },
  { name: "Chicago", slug: "chicago", group: "United States", aliases: ["usa", "us", "illinois", "chi"] },
  { name: "San Jose", slug: "san-jose", group: "United States", aliases: ["usa", "us", "california", "silicon valley", "south bay", "santa clara", "sunnyvale", "mountain view", "palo alto", "cupertino"] },
  { name: "London", slug: "london", group: "United Kingdom", aliases: ["uk", "england", "great britain", "gb"] },
  { name: "Amsterdam", slug: "amsterdam", group: "Netherlands", aliases: ["nl", "nederland", "holland", "noord-holland"] },
];
// The group headings, in the order the picker and the grid show them.
export const PLACE_GROUPS = ["Germany", "Remote", "United States", "United Kingdom", "Netherlands"];
// Names only, for the callers that just need the list of places.
export const PLACE_NAMES = PLACES.map((p) => p.name);
// "All of Germany" is not a place the server stores: it is every German place at once,
// sent as a repeated city param. It sits at the end of the Germany group.
export const ALL_GERMANY = { name: "All of Germany", slug: "all-germany", group: "Germany", aliases: ["germany", "deutschland", "de"] };
export const placeBySlug = (slug) => (slug === ALL_GERMANY.slug ? ALL_GERMANY : PLACES.find((p) => p.slug === slug) || null);
export const placeByName = (name) => (name === ALL_GERMANY.name ? ALL_GERMANY : PLACES.find((p) => p.name === name) || null);
// The city names a chosen place asks the server for: one name, or every German one.
export const placeCities = (slug) => (slug === ALL_GERMANY.slug
  ? PLACES.filter((p) => p.group === "Germany").map((p) => p.name)
  : (placeBySlug(slug) ? [placeBySlug(slug).name] : []));
// Does this place match what someone typed into the picker's search box? Name, group and
// aliases all count, so "germany" finds Berlin and "sf" finds San Francisco.
// The market grid: every place in one list, busiest first, each card carrying its country
// as a label. It used to be one row per country, but with one or two cities in a group each
// row filled only half the page (HIR-191) — grouping can come back once a group has four or
// more cities to put in a row. Ties break by name, so the grid does not reshuffle between
// visits. Places with no jobs still appear — an empty market is information, and it is where
// a newly launched city starts.
export const gridPlaces = (counts) => [...PLACES]
  .sort((a, b) => (counts[b.name] || 0) - (counts[a.name] || 0) || a.name.localeCompare(b.name));

export function placeMatches(place, q) {
  const t = q.trim().toLowerCase();
  if (!t) return true;
  return [place.name, place.group, ...(place.aliases || [])].some((s) => s.toLowerCase().includes(t));
}

export const COMPARE_DEFAULT = ["Berlin", "San Francisco"];
export const SENIORITIES = ["intern", "junior", "mid", "senior"];
// The seniority menu's "Not stated": jobs whose posting names no level. A filter value only,
// never a level a profile or the model holds; the server's name for it is the same
// (app/queries.py SENIORITY_UNSTATED, checked by tests/test_frontend_lists.py).
export const SENIORITY_UNSTATED = "unstated";

// The option lists below — FAMILIES, FAMILY_LABELS, SENIORITIES and the three attribute
// filters — are the dashboard's copy of keys the server validates against. They hold the
// wording a person reads, so they are not generated; tests/test_frontend_lists.py fails
// whenever a key here and one on the server stop matching (HIR-203).
//
// The job families every posting is sorted into from its title (HIR-186; Forward Deployed
// Engineer, HIR-408; Data Engineer, HIR-399). The order is the order of the picker: most open
// jobs first (the live counts on 3 Dec 2026: 1098, 411, 178, 143, 119, 85), with Data
// Engineer after ML Platform, "All jobs" last, and AI Engineer the home page's starting
// pick (Chandler, 3 Dec). The server validates against the same set. FAMILY_LABELS is what
// a person reads — the stored value is the hyphenated id.
export const FAMILIES = ["ai-engineer", "ml-engineer", "research", "forward-deployed-engineer",
  "data-scientist", "ml-platform", "data-engineer"];
export const DEFAULT_FAMILY = "ai-engineer";
export const ALL_FAMILIES_LABEL = "All jobs";
export const FAMILY_LABELS = {
  "ai-engineer": "AI Engineer",
  "ml-engineer": "ML Engineer",
  "data-scientist": "Data Scientist",
  "ml-platform": "ML Platform",
  research: "Research",
  "forward-deployed-engineer": "Forward Deployed Engineer",
  "data-engineer": "Data Engineer",
};
export const familyLabel = (f) => FAMILY_LABELS[f] || f;

// What the chart's tooltip and "What's rising" call a market's jobs: "AI Engineer jobs" for
// one family, plain "jobs" for every role (HIR-665: "open AI-engineering jobs" under All
// jobs read as one family's count).
export const roleJobs = (family) => (family ? `${familyLabel(family)} jobs` : "jobs");

// Compare mode holds two or three places as removable tokens (HIR-188). The same place is
// never added twice — a place against itself is an empty column — and the third is the last:
// four columns do not fit the row, and reading three markets at once is already the limit.
// Removing is allowed down to one; the caller then leaves compare mode with what is left.
export const COMPARE_MAX = 3;
export const compareAdd = (cities, place) => (cities.includes(place) || cities.length >= COMPARE_MAX ? cities : [...cities, place]);
export const compareRemove = (cities, place) => cities.filter((c) => c !== place);
// The city Compare puts beside `here` when the visitor has not picked one (HIR-663): the
// busiest other city in the same country, so a Berlin visitor opens on Berlin vs the next
// biggest German market rather than San Francisco; the busiest other city anywhere when
// `here` is the only one in its country. `counts` is open jobs per city name.
export function compareOther(here, counts = {}) {
  const group = placeByName(here)?.group;
  const busiest = (names) => [...names].sort((a, b) => (counts[b] || 0) - (counts[a] || 0))[0];
  const others = PLACES.filter((p) => p.name !== here);
  return busiest(others.filter((p) => p.group === group).map((p) => p.name)) || busiest(others.map((p) => p.name));
}
// Compare mode's job-scoped requests (the job list, the related-skills panel) are filtered
// to the compared cities, while the chart's own filters keep cities empty so one request
// covers every city (HIR-196). The compared entries are display names; a name that stands
// for several cities (a place like "All of Germany", should compare ever offer one) expands
// to all of them.
export const compareListCities = (cities) => cities.flatMap((n) => {
  const p = placeByName(n);
  return p ? placeCities(p.slug) : [n];
});
export const listFilters = (filters, compareCities) => (filters.compare
  ? { ...filters, cities: compareListCities(compareCities) }
  : filters);
// What the job list asks the server for (HIR-1316, revisiting HIR-788): the chosen window
// as-is, so "Currently open" queries open jobs and matches the Skill demand chart. Older
// postings stay one pick away in the Time window menu (Last 30 days / Last 90 days / All).
export const listAsk = (f) => f;

// The words of the posting-text search the server actually searches for (HIR-1060). It
// drops a word with no letter or digit ("&", "/", "-") and treats what is left like an
// empty box (app/queries.py fts_query), so the page must not call "&" alone a filter.
// Quotes are dropped from each word first, as the server does.
export const searchedWords = (text) => (text || "").replace(/\0/g, " ").split(/\s+/)
  .map((w) => w.replace(/"/g, "")).filter((w) => /[\p{L}\p{N}]/u.test(w));
// "A", "A and B", "A, B and C" — for the sentences that name the selected skills.
export const listAnd = (xs) => (xs.length < 2 ? xs[0] || "" : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);

export const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);

export function timeAgo(iso, now = Date.now()) {
  if (!iso) return "—";
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "—";
  const s = Math.max(0, (now - t) / 1000);
  if (s < 90) return "just now";
  const m = s / 60; if (m < 60) return `${Math.round(m)} min ago`;
  const h = m / 60; if (h < 36) return `${Math.round(h)} h ago`;
  const d = h / 24; if (d < 14) return `${Math.round(d)} days ago`;
  // Every row date is relative, however old (HIR-626): a list that says "14 days ago" on
  // one row and "19 Oct 2026" on the next makes the reader convert. The full date stays
  // in the opened job's meta line.
  if (d < 56) return `${Math.round(d / 7)} weeks ago`;
  if (d < 365) return `${Math.max(2, Math.round(d / 30.44))} months ago`;
  const y = Math.round(d / 365.25);
  return `${y} year${y === 1 ? "" : "s"} ago`;
}

// A job is "new" for its first 24 hours on the board, counted from when the poll first
// stored it. It marks the row so fresh arrivals stand out while browsing.
export const NEW_FOR_MS = 24 * 60 * 60 * 1000;
export function isNew(iso, now = Date.now()) {
  if (!iso) return false;
  const t = Date.parse(iso);
  return Number.isFinite(t) && now - t >= 0 && now - t < NEW_FOR_MS;
}

export function dateShort(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function dateTime(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export const pct = (n, d) => (d ? Math.round((n / d) * 1000) / 10 : 0);
export const pctInt = (n, d) => (d ? Math.round((n / d) * 100) : 0);

// Axis max: next multiple of 20 at or above the largest share, at least 20, at most 100.
export const axisMax = (maxPct) => Math.min(100, Math.max(20, Math.ceil((maxPct || 0) / 20) * 20));

export const GERMAN_FILTERS = { any: "Any", not_required: "Not required", none: "Not mentioned", required: "Required" };
// "Not required" holds the jobs that never mention production experience and those that
// call it a plus, so it includes "Not mentioned at all"; the menu says so (HIR-833: "Not
// required 12 / Not asked for 10 / Required 2" of 14 read as two names for one thing).
export const PRODUCTION_FILTERS = { any: "Any", not_required: "Not required", none: "Not mentioned at all", required: "Required" };
export const PRODUCTION_NOTE = "“Not required” includes the jobs that call it a plus and every job under “Not mentioned at all”.";
// "Open without one" holds the jobs that never mention a degree and those that accept
// equivalent experience or call it a plus, so it includes "Not mentioned"; the menu says so
// (HIR-875, the same overlap HIR-833 fixed for production experience).
export const DEGREE_FILTERS = { any: "Any", open: "Open without one", none: "Not mentioned", required: "Degree required" };
export const DEGREE_NOTE = "“Open without one” includes the jobs that accept equivalent experience or call a degree a plus, and every job under “Not mentioned”.";
// The names of the three filters under "More filters", as their labels above the chart and
// the chips in the jobs card both read them (HIR-415).
export const EXTRA_FILTER_NAMES = { production: "Production experience", degree: "Degree", window: "Time window" };
export const DEGREE_NAMES = { bachelor: "Bachelor's", master: "Master's", phd: "PhD" };
export const DEGREE_RANK = { "": 0, bachelor: 1, master: 2, phd: 3 };

// One line describing a job's degree ask, e.g. "Master's or equivalent experience".
export function degreeLine(j) {
  if (!j.degree) return null;
  const name = DEGREE_NAMES[j.degree] || j.degree;
  if (j.degree_requirement === "nice_to_have") return `${name} preferred`;
  return j.degree_or_equivalent ? `${name} or equivalent experience` : `${name} required`;
}
export function germanLine(j) {
  if (!j.german) return null;
  return j.german === "required" ? (j.german_basis === "inferred" ? "German (posting written in German)" : "German required") : "German a plus";
}
// One line describing a job's production-experience ask. Unlike German there is no
// inferred basis, so the value alone decides the wording.
export function productionLine(j) {
  if (!j.production) return null;
  return j.production === "required" ? "Production experience required" : "Production experience a plus";
}
