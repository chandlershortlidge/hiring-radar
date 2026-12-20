// The address bar is the app's state for "which market am I looking at" (HIR-188), so a
// city has a link to share and the back button works. There is no router: the server
// returns index.html for every path and these two pure functions are the whole mapping.
//
//   /                                  the home view — pick a market
//   /berlin                            Berlin, every family
//   /berlin/ai-engineer                Berlin, AI Engineer only
//   /berlin/market                     Berlin's Market tab (HIR-605)
//   /berlin/ai-engineer/market         the same, AI Engineer only
//   /berlin/jobs/42                    Berlin with job 42 open in the job pane (HIR-604)
//   /berlin/ai-engineer/jobs/42        the same, AI Engineer only
//   /all-germany/data-scientist        every German place at once
//   /compare/berlin+san-francisco      compare mode, two or three places
//   /jobs/42                           one job's own page (unchanged)
//   /connect                           how to connect an assistant (HIR-339)
//   /account                           the signed-in visitor's Account page (HIR-563)
//   /about-the-data                    where the jobs come from and how the match works (HIR-665)
//
// Anything else reads as the home view rather than erroring: a stale or hand-typed link
// should land somewhere usable, not on a blank page.
import { ALL_GERMANY, COMPARE_MAX, DEFAULT_FAMILY, FAMILIES, placeByName, placeBySlug } from "./format.js";

// The home view starts on AI Engineer, the family with the most jobs (Chandler, 3 Dec);
// a city or comparison address with no family part still means every family.
export const HOME = { view: "home", place: null, family: DEFAULT_FAMILY, cities: [], jobId: null, tab: null };

// The "About the data" page (HIR-665). Its links sit in the footer and under an opened
// job's match ring, far from App's state, so they go there through the address bar: push
// the path and fire popstate, which App already answers by reading the address.
const ABOUT_SLUG = "about-the-data";
export const ABOUT_PATH = `/${ABOUT_SLUG}`;
export function goAbout(e) {
  if (e && (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button > 0)) return;
  e?.preventDefault();
  if (window.location?.pathname !== ABOUT_PATH) {
    window.history.pushState(null, "", ABOUT_PATH);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }
  window.scrollTo(0, 0);
}

// Where "← Back" on /about-the-data returns when the page opened from a full load rather
// than an in-app click (HIR-1161): the same-origin page that linked here, unless it is
// /about-the-data itself or a server-only page (/impressum, /datenschutz, /llms.txt) that
// parsePath falls back to HOME for.
export function referrerRoute(referrer, origin) {
  if (!referrer || !origin) return null;
  try {
    const url = new URL(referrer);
    if (url.origin !== origin) return null;
    const r = parsePath(url.pathname);
    if (r.view === "about") return null;
    if (r.view === "home" && url.pathname !== "/") return null;
    return r;
  } catch {
    return null;
  }
}

export function parsePath(path = window.location.pathname) {
  const parts = path.split("/").filter(Boolean).map((s) => decodeURIComponent(s));
  if (!parts.length) return HOME;

  if (parts[0] === "connect" && parts.length === 1) return { ...HOME, view: "connect" };
  if (parts[0] === "account" && parts.length === 1) return { ...HOME, view: "account" };
  if (parts[0] === ABOUT_SLUG && parts.length === 1) return { ...HOME, view: "about" };

  if (parts[0] === "jobs" && parts.length === 2 && /^\d+$/.test(parts[1])) {
    return { ...HOME, view: "job", jobId: Number(parts[1]) };
  }

  if (parts[0] === "compare") {
    // The places are joined by "+" so one path segment holds the whole comparison.
    // "All of Germany" is not one of them: a group has no column of its own.
    const slugs = (parts[1] || "").split("+").filter(Boolean);
    const names = slugs.map(placeBySlug).filter((p) => p && p.slug !== ALL_GERMANY.slug).map((p) => p.name);
    const cities = [...new Set(names)].slice(0, COMPARE_MAX);
    // Fewer than two real places is not a comparison; fall back to the home view.
    return cities.length >= 2 ? { ...HOME, view: "compare", cities, family: null } : HOME;
  }

  const place = placeBySlug(parts[0]);
  if (!place) return HOME;
  // The open job comes last: "/jobs/<id>" after the place and the optional family (HIR-604).
  // A trailing "/jobs" with no number, or a number that is not one, reads as no job open.
  let jobId = null;
  let rest = parts.slice(1);
  const at = rest.indexOf("jobs");
  if (at !== -1) {
    const tail = rest.slice(at + 1);
    if (tail.length > 1) return HOME;
    if (tail.length === 1 && /^\d+$/.test(tail[0])) jobId = Number(tail[0]);
    rest = rest.slice(0, at);
  }
  // The Market tab is the last part too. A job is only ever open on the Jobs tab.
  const tab = at === -1 && rest[rest.length - 1] === "market" ? "market" : null;
  if (tab) rest = rest.slice(0, -1);
  if (rest.length > 1) return HOME;
  // /berlin/not-a-family is Berlin, not the home view: the city is the part worth keeping.
  const family = rest[0] && FAMILIES.includes(rest[0]) ? rest[0] : null;
  return { ...HOME, view: "city", place: place.slug, family, jobId, tab };
}

export function pathFor(route) {
  if (route.view === "job") return `/jobs/${route.jobId}`;
  if (route.view === "connect") return "/connect";
  if (route.view === "account") return "/account";
  if (route.view === "about") return `/${ABOUT_SLUG}`;
  if (route.view === "compare") {
    const slugs = (route.cities || []).map((n) => placeByName(n)?.slug).filter(Boolean);
    return slugs.length >= 2 ? `/compare/${slugs.join("+")}` : "/";
  }
  if (route.view === "city" && route.place) {
    const market = route.family ? `/${route.place}/${route.family}` : `/${route.place}`;
    if (route.tab === "market") return `${market}/market`;
    return route.jobId ? `${market}/jobs/${route.jobId}` : market;
  }
  return "/";
}

// Where changing the job family leads from the market you are on (HIR-197). On the home
// view it stays the home view: the bar reads "[family] in [city]", so nothing opens until
// the city is picked too. A city view with no city is not a place either — it used to open
// a dashboard for every city at once — so it is treated as the home view.
export function withFamily(market, family) {
  if (market.view === "compare") return { ...market, family };
  if (market.view === "city" && market.place) return { ...HOME, view: "city", place: market.place, family, tab: market.tab || null };
  return { ...HOME, family };
}
