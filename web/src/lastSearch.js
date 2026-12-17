// The visitor's last search (HIR-793, spec §7): the city page they were last on and its
// filters, so opening the site's main address brings them back to it instead of the home
// page (Chandler, 13 Dec: "The site should 100% go back to what you were searching for").
//
// Does: keep one search in this browser (localStorage) — the page's address (city or
// comparison, role, tab), the query row's menus with the profile's menus they were set over,
// the job list's company-or-title search, its sort once picked, and when it was made — and turn a stored one back into a
// page to open. Signed in, account.js and accountSync.js keep the account's copy in step
// with this one (the newer wins), so it follows the visitor to another device.
// Does NOT: decide when to restore (App.jsx: only the bare main address "/", never a link
// to a page), put filters in an address, or touch the profile. The open job, the skills
// selected on the chart and "Required only" are not part of a search.
//
// Invariants: a stored value the page no longer offers (a city taken off, a filter option
// renamed) is dropped for the profile's own, never sent to the server as a question. A
// browser with storage off remembers nothing and the page works as before.
import { HOME, parsePath, pathFor } from "./routes.js";
import { cleanMenus, menusOf, sameMenus } from "./visitFilters.js";
import { pushLastSearch } from "./accountSync.js";

const KEY = "hiring-radar.lastSearch.v1";
// Fired on window when the account's newer search was written into this browser.
export const LAST_SEARCH = "hiring-radar:last-search";
// Fired on window when an account's copy was cleared from this browser (signed out, a session
// that ended, another account signing in): the page starts its menus and its "last search
// seen" afresh, so the menus moving back off the cleared profile is not taken for a search
// and stored with the current time over the next person's (HIR-956).
export const SEARCH_CLEARED = "hiring-radar:search-cleared";

// The address the site's main page is opened at: "/" with nothing after it. Every other
// address is a page of its own, a shared link included, and opens exactly what it says.
export const bareHome = (loc = window.location) => (loc.pathname || "/") === "/" && !loc.search;

// The markets a search is made on. Home, a job's own page, connect and account are not.
export const searchable = (route) => route.view === "city" || route.view === "compare";

export function readSearch() {
  try {
    const v = JSON.parse(window.localStorage.getItem(KEY));
    return v && typeof v.path === "string" && v.menus && typeof v.at === "number" ? v : null;
  } catch { return null; }
}

export function writeSearch(search) {
  try {
    if (search) window.localStorage.setItem(KEY, JSON.stringify(search));
    else window.localStorage.removeItem(KEY);
  } catch { /* storage off or full */ }
}

// A search the visitor made on this page: kept in this browser and, signed in, sent on to
// the account.
export function rememberSearch(search) {
  writeSearch(search);
  pushLastSearch(search);
}

// The search to store for this market and these filters. `from`: the menus the profile
// sets (visitFilters.js profileFilters). The open job is left out of the address.
export const searchOf = (market, filters, from, sort, at = Date.now()) => ({
  path: pathFor({ ...market, jobId: null }),
  menus: menusOf(filters),
  from: menusOf(from),
  query: filters.query || "",
  sort: sort || null,
  at,
});

// Two searches that would open the same page: the time they were made aside.
export const sameSearch = (a, b) => Boolean(a && b) && a.path === b.path && (a.sort || null) === (b.sort || null)
  && (a.query || "") === (b.query || "")
  && sameMenus(a.menus, b.menus) && sameMenus(a.from || {}, b.from || {});

// What to open for a stored search: { route, menus, query, sort }, or null when there is none or
// its address no longer names a city or comparison we collect. `mine`: the menus the
// current profile sets. Menus set over another profile give way to this one's, as within a
// visit (visitFilters.js readVisit). `sorts`: the job list's sort keys.
export function restore(search, mine, windowKeys = [], sorts = []) {
  if (!search) return null;
  const route = parsePath(search.path);
  if (!searchable(route)) return null;
  const menus = search.from && sameMenus(search.from, mine) ? cleanMenus(search.menus, mine, windowKeys) : mine;
  const query = typeof search.query === "string" ? search.query : "";
  return { route: { ...HOME, ...route, jobId: null }, menus, query, sort: sorts.includes(search.sort) ? search.sort : null };
}
