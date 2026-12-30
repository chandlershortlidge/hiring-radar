import ThemeButton from "./ThemeButton.jsx";
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, fetchSkills, listQuery, relatedUrl, skillsUrl, withRetry } from "./api.js";
import { ALL_FAMILIES_LABEL, ALL_GERMANY, COMPARE_DEFAULT, DEGREE_FILTERS, GERMAN_FILTERS, PLACE_NAMES, PRODUCTION_FILTERS, cap, compareAdd, compareOther, compareRemove, familyLabel, listFilters as deriveListFilters, listAsk, placeByName, placeBySlug, placeCities, pctInt, roleJobs, searchedWords, timeAgo } from "./format.js";
import { ABOUT_PATH, HOME, goAbout, parsePath, pathFor, referrerRoute, withFamily } from "./routes.js";
import { AboutPage } from "./AboutData.jsx";
import { bugReportUrl } from "./bugReport.js";
import { pushRecent, readLast, readRecent, writeLast } from "./lastPlace.js";
import { dropSkill, loadProfile, roleFamily, useProfile, withParents } from "./profile.js";
import { followProfile, menusOf, profileFilters, readVisit, sameMenus, writeVisit } from "./visitFilters.js";
import { LAST_SEARCH, SEARCH_CLEARED, bareHome, readSearch, rememberSearch, restore, sameSearch, searchOf, searchable } from "./lastSearch.js";
import { CHART_LEAVES_OUT, FitLine, GapsPanel, SearchNote, SelectionBand, Tabs, marketHeading } from "./MarketTab.jsx";
import { Person, Radar } from "./icons.jsx";
import QueryBar, { CompareCities } from "./QueryBar.jsx";
import QueryFilters, { JobCount } from "./QueryFilters.jsx";
import { HeroSubhead, Tagline, heroPlace } from "./HomeHero.jsx";
import { ConnectPage, ConnectPill } from "./ConnectClaude.jsx";
import SkillChart, { ChartStatus } from "./SkillChart.jsx";
import CityFit from "./CityFit.jsx";
import JobList, { MATCH, SORTS } from "./JobList.jsx";
import RelatedSkills from "./RelatedSkills.jsx";
import RisingSkills from "./RisingSkills.jsx";
import JobPage from "./JobPage.jsx";
import Panel from "./Panel.jsx";
import { useAccount } from "./account.js";
import { AccountButton, AccountNote, AccountPage, SignInDrawer } from "./Account.jsx";

const ProfileDrawer = lazy(() => import("./ProfileDrawer.jsx"));
const CompareChart = lazy(() => import("./CompareChart.jsx"));

// The time windows the server accepts, with the wording a person reads. Keys here and on
// the server have to match; tests/test_frontend_lists.py fails if they drift (HIR-203).
const WINDOWS = { open: "Currently open", "30d": "Last 30 days", "90d": "Last 90 days", all: "All" };
const REQUIREMENTS = { required: "Required only", all: "Required + nice-to-have" };
// The job list's sorts a remembered search may bring back (HIR-793).
const SORT_KEYS = [...Object.keys(SORTS), MATCH];
// The second tab's name (Chandler, 4 Dec: "Market" told a job seeker nothing). Its address stays /market.
export const SKILL_DEMAND = "Skill demand";
// Every key here is recorded by a "doesn't belong here" flag and must be known to its
// diagnosis (app/flags.py VIEW_FILTERS); tests/test_flags.py fails when one is not (HIR-226).
// Said under the chart while words are typed in "Words in the posting" (HIR-833).
export const TEXT_NOT_IN_CHART = "The “Words in the posting” search narrows the job list, not this chart.";
export const DEFAULT = { cities: [], compare: false, seniorities: [], families: [], requirement: "required", window: "open", german: "any", degree: "any", production: "any", skillIds: [], query: "", text: "" };

// What the one /api/skills request asks for (HIR-271). The home page always shows every
// market at the defaults: a seniority or time window set on a city's page stays in
// `filters` for when that city is opened again, but it must not quietly reach home. Only
// the family picked from home itself is kept.
export const skillsQuery = (view, filters) => (view === "home" ? { ...DEFAULT, families: filters.families } : filters);

// Where a request to add a city goes. There is no form for it, so it opens the repo's
// issue tracker, which is where every other request already lands.
const REQUEST_CITY_URL = "https://github.com/chandlershortlidge/hiring-radar/issues/new?title=City%20request";

// The market a job's page or the connect page closes back to when the visit started on
// that page (a shared link): what the browser remembered, as long as that place is still
// one we collect. The main address opens the last search instead (lastSearch.js, HIR-793).
function rememberedMarket() {
  const last = readLast();
  return last && placeBySlug(last.place) ? { ...HOME, view: "city", place: last.place, family: last.family } : HOME;
}

// A job's page and the connect page open over a market without being one: closing them
// returns to the market you came from.
const overMarket = (r) => r.view === "job" || r.view === "connect" || r.view === "account" || r.view === "about";

export default function App() {
  const [savedProfile, saveProfile] = useProfile();
  // Sign-in (HIR-563). Switched off on the server, every piece of it draws nothing.
  const account = useAccount();
  // The filters the profile sets (HIR-671, spec §7): the page starts from them, and a change
  // on the page lasts for the visit (sessionStorage), never written to the profile. A visit
  // whose changes were made over another profile starts over from this one.
  const mine = useMemo(() => profileFilters(savedProfile, DEFAULT), [savedProfile]);
  // The last search (HIR-793, spec §7): the main address, "/" with nothing after it, opens
  // the page and filters the visitor was last on. Any other address is a page of its own,
  // a shared link included, and never takes on the remembered filters. Nothing remembered
  // (a first visit): the home page.
  const [startedBare] = useState(() => bareHome());
  const [restored] = useState(() => (startedBare ? restore(readSearch(), mine, Object.keys(WINDOWS), SORT_KEYS) : null));
  // The filters the controls set. The city, family and compare mode come from the address
  // instead, below (`filters`, HIR-1114).
  const [ownFilters, setFilters] = useState(() => (restored
    ? { ...DEFAULT, ...restored.menus, query: restored.query }
    : { ...DEFAULT, ...(readVisit(mine, Object.keys(WINDOWS)) || mine) }));
  // Bumped when the account's search replaces the page after it opened: the job list starts
  // over, so its search box shows the search brought in.
  const [restoredN, setRestoredN] = useState(0);
  const [stats, setStats] = useState(null);
  const [skills, setSkills] = useState(null);
  const [skillsFailed, setSkillsFailed] = useState(false);
  const [tax, setTax] = useState({ version: 0, skills: [] });
  const [related, setRelated] = useState(null);
  const [sortPick, setSortPick] = useState(() => restored?.sort || null); // the job list's sort, once the visitor picked one
  const [drawer, setDrawer] = useState(null); // 'profile'
  const [refresh, setRefresh] = useState(0);
  // What every match reads: the saved profile plus the skill list's hierarchy, so AWS meets
  // a job asking for Cloud (HIR-660). Only the saved one is ever written back.
  const profile = useMemo(() => withParents(savedProfile, tax.skills), [savedProfile, tax.skills]);
  const [recent, setRecent] = useState(readRecent);

  // Two pieces of address-bar state (HIR-188). `route` is what the URL says right now;
  // `market` is the last city, comparison or home view it showed — so closing a job's own
  // page returns to the market you came from rather than to the home grid.
  // The address is the page; "/" opens the last search when there is one (HIR-793, above),
  // and the address bar is then set to that search's own address.
  // The home page's job family starts on the profile's role (spec §7); an address that names
  // a family keeps it.
  const home = useMemo(() => ({ ...HOME, family: roleFamily(savedProfile?.role) || HOME.family }), [savedProfile?.role]);
  const [route, setRoute] = useState(() => { if (restored) return restored.route; const r = parsePath(); return r.view === "home" ? home : r; });
  const [market, setMarket] = useState(() => (overMarket(route) ? rememberedMarket() : route));
  // Where "← Back" on About the data returns (HIR-1161): the exact page the visitor came
  // from (including /jobs/:id, direct-opened cities, comparisons, and Skill demand), falling
  // back to a same-origin referrer on a full load or the remembered market.
  const [aboutBack, setAboutBack] = useState(() => {
    if (route.view !== "about") return route;
    return referrerRoute(document.referrer, window.location.origin) || rememberedMarket();
  });
  const routeRef = useRef(route);
  routeRef.current = route;
  useEffect(() => { if (restored) window.history.replaceState(null, "", pathFor(restored.route)); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  // Whether the visitor has done anything yet. A search the account brings in from another
  // device after the page opened (account.js) replaces the page only until then.
  const touched = useRef(false);
  const pageJob = route.view === "job" ? route.jobId : null;
  const pageConnect = route.view === "connect";
  const pageAccount = route.view === "account";
  const pageAbout = route.view === "about";

  useEffect(() => {
    const onPop = () => {
      const prev = routeRef.current;
      const r = parsePath();
      if (r.view === "about" && prev.view !== "about") setAboutBack(prev);
      setRoute(r);
      if (!overMarket(r)) setMarket(r);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  // The footer lives outside #root (index.html) so crawlers read it without JS; intercept
  // its "About the data" link so it stays inside the app and "← Back" keeps the page the
  // visitor came from (HIR-1161).
  useEffect(() => {
    const onFooterAbout = (e) => {
      if (e.target?.closest?.(`footer.for-agents a[href="${ABOUT_PATH}"]`)) goAbout(e);
    };
    document.addEventListener("click", onFooterAbout);
    return () => document.removeEventListener("click", onFooterAbout);
  }, []);

  // Keep the footer "Report a bug" link pre-filled with the current clean page path (HIR-1263).
  useEffect(() => {
    const link = document.querySelector("footer.for-agents a[data-report-bug]");
    if (link) link.href = bugReportUrl(window.location.pathname);
  }, [route]);

  // Going to a market is the one place the remembered city and the recent list are written.
  const goMarket = (r) => {
    touched.current = true;
    window.history.pushState(null, "", pathFor(r));
    setRoute(r); setMarket(r);
    if (r.view === "city") { writeLast(r.place, r.family); setRecent(pushRecent(r.place)); }
    window.scrollTo(0, 0);
  };
  const openPage = (id) => { const r = { ...HOME, view: "job", jobId: id }; window.history.pushState(null, "", pathFor(r)); setRoute(r); window.scrollTo(0, 0); };
  const openConnect = () => { const r = { ...HOME, view: "connect" }; window.history.pushState(null, "", pathFor(r)); setRoute(r); window.scrollTo(0, 0); };
  const openAccount = () => { const r = { ...HOME, view: "account" }; window.history.pushState(null, "", pathFor(r)); setRoute(r); window.scrollTo(0, 0); };
  const closePage = () => { window.history.pushState(null, "", pathFor(market)); setRoute(market); };
  const closeAbout = () => { window.history.pushState(null, "", pathFor(aboutBack)); setRoute(aboutBack); if (!overMarket(aboutBack)) setMarket(aboutBack); };
  // The job open in the city page's pane is part of the address (HIR-604: /berlin/jobs/42),
  // so it can be shared and the back button closes it. Opening one changes nothing else:
  // the market, its filters and the page's scroll stay where they are, except on a phone,
  // where the list scrolls the opened job into view and back again (JobList, HIR-798).
  const openJob = (id) => { const r = { ...market, jobId: id }; window.history.pushState(null, "", pathFor(r)); setRoute(r); setMarket(r); };
  const closeJob = () => { const r = { ...market, jobId: null }; window.history.pushState(null, "", pathFor(r)); setRoute(r); setMarket(r); };
  // An address whose job the server does not have is corrected in place to the job the
  // pane shows instead (HIR-853): no new history entry, so Back does not return to it.
  const replaceJob = (id) => { const r = { ...market, jobId: id }; window.history.replaceState(null, "", pathFor(r)); setRoute(r); setMarket(r); };
  // One click on a skill chip in the opened job adds that skill to the profile (spec §5,
  // the chip's "+"); a click on a ticked chip takes it out again (removeFromProfile).
  // The page's half of the drawer's "Show my jobs" (spec §7a, HIR-669): the job list of the
  // city you were on, sorted by Best match. From the Skill demand tab that is the Jobs tab;
  // from a job's own page or the connect page, the market behind it.
  const showMyJobs = () => {
    setSortPick(MATCH);
    if (overMarket(route)) closePage();
    else if (market.view === "city" && market.tab === "market") goMarket({ ...market, tab: null, jobId: null });
  };
  const addToProfile = (id) => { if (savedProfile && !savedProfile.skills.includes(id)) saveProfile({ ...savedProfile, skills: [...savedProfile.skills, id] }); };
  // A second tap on a ticked chip takes the skill back off (HIR-784): the skill, and any of
  // the profile's skills that fall under it, so the chip goes back to "+".
  const removeFromProfile = (id) => {
    const next = savedProfile && dropSkill(savedProfile, profile, id);
    if (next && next !== savedProfile) saveProfile(next);
  };

  // The address bar owns city, family and compare mode; the rest of the filters are the
  // controls' own state. Keeping it one-way — route in, filters out — means the back
  // button, a shared link and a picker click all land in exactly the same place. Keyed on
  // the market's own parts, not the whole route, so opening a job refetches nothing.
  const marketKey = [market.view, market.place, market.family, (market.cities || []).join("+")].join("|");
  // Worked out from the address on every draw, never copied into state (HIR-1114), so the
  // first requests already carry the city and family (HIR-856). They used to be copied into
  // the filters' state while drawing, and React drops such a copy when a less urgent change
  // to the same state is still waiting: the job list passes its search box on to the
  // filters a quarter second after it draws, and a Compare cities click in that moment put
  // the filters back to the city page's (one city, compare off) with the address still on
  // the comparison. The chart said "Loading the chart…" for good; the robot visitor failed
  // on it about 1 visit in 10.
  const filters = useMemo(() => (market.view === "job" ? ownFilters : {
    ...ownFilters,
    cities: market.view === "city" ? placeCities(market.place) : [],
    compare: market.view === "compare",
    families: market.family ? [market.family] : [],
  }), [ownFilters, marketKey]); // eslint-disable-line react-hooks/exhaustive-deps
  // Set while rendering, not in an effect (HIR-856): the chart's numbers are cleared before
  // its first request for the new market goes out.
  const [marketAt, setMarketAt] = useState(null);
  // Bumped with every wipe of the chart below, so the chart is asked for again even when
  // its request is unchanged (HIR-954): in compare mode the chart covers every city, so
  // adding or removing a compared city wiped it without changing what it asks.
  const [skillsWiped, setSkillsWiped] = useState(0);
  if (marketAt !== marketKey) {
    setMarketAt(marketKey);
    if (market.view !== "job") {
      setSkills(null); // the last market's numbers are not this one's
      setSkillsWiped((n) => n + 1);
    }
  }
  // A profile saved or cleared during the visit (the drawer, another tab) moves the menus
  // the visitor has not set by hand to what it sets (seniority). A menu set by hand stays
  // (HIR-790), and the German filter is never moved by a profile (HIR-1143). When the
  // profile does move one, the query row says so (beside the job count) until the visitor
  // next changes a filter.
  const mineKey = JSON.stringify(mine);
  const mineAt = useRef(mineKey);
  const mineWas = useRef(mine);
  const [setByProfile, setSetByProfile] = useState(false);
  useEffect(() => {
    if (mineAt.current === mineKey) return;
    mineAt.current = mineKey;
    const patch = followProfile(filters, mineWas.current, mine);
    mineWas.current = mine;
    if (!Object.keys(patch).length) return;
    setFilters((f) => ({ ...f, ...patch }));
    setSetByProfile(true);
  }, [mineKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const menusKey = JSON.stringify(menusOf(filters));
  useEffect(() => { writeVisit(mine, filters); }, [menusKey, mineKey]); // eslint-disable-line react-hooks/exhaustive-deps
  // The last search, kept whenever the city or comparison, its tab, the menus or the sort
  // change (HIR-793). The home page and a job's own page keep the one before. Kept only when
  // something changed. The page as it opened, and menus put back by a profile saved since
  // (the drawer, or the account's profile arriving), are not a search the visitor made: they
  // never start one where none is kept (a link opened, a sign-out that cleared it), and they
  // keep the old one's time, so they never outrank a newer one from another device.
  const marketPath = searchable(market) ? pathFor({ ...market, jobId: null }) : null;
  // The page at the last run. Null while the page is still as it opened on a city or
  // comparison; a page that opened on home (or a job) starts with no page at all.
  const searchWas = useRef(searchable(market) ? null : { path: null });
  // The page and sort as they are now, for the copy being cleared below (HIR-1055).
  const pageNow = useRef();
  pageNow.current = { path: marketPath, sort: sortPick };
  useEffect(() => {
    if (!marketPath) {
      // Leaving a city/comparison for the home page resets the last-seen path so picking that
      // same city again from home ("View jobs") is remembered as a search (HIR-1167).
      searchWas.current = { path: null, mine: mineKey, sort: sortPick, query: filters.query };
      return;
    }
    const was = searchWas.current;
    searchWas.current = { path: marketPath, mine: mineKey, sort: sortPick, query: filters.query };
    // Same page, sort and search box, and the menus either followed a new profile or are
    // back on the profile's own (the reset lands a moment after the profile does).
    const passive = !was || (was.path === marketPath && was.sort === sortPick && was.query === filters.query
      && (was.mine !== mineKey || sameMenus(filters, mine)));
    const before = readSearch();
    if (passive && !before) return;
    const next = searchOf(market, filters, mine, sortPick, passive && before ? before.at : Date.now());
    if (sameSearch(next, before)) return;
    if (!passive) touched.current = true;
    rememberSearch(next);
  }, [marketPath, menusKey, mineKey, sortPick, filters.query]); // eslint-disable-line react-hooks/exhaustive-deps
  // An account's copy cleared from this browser (HIR-956): its profile is gone, so the menus
  // start again on what no profile sets and the search box empties, and the page forgets the
  // search it last saw. Without this the menus moving off the cleared profile read as a
  // search the visitor made, and the last person's city and filters were stored again with
  // the current time, outranking the next person's own. City, role and tab stay: they are
  // the address, which the visitor is still on. The page it last saw is the one it is on,
  // with the cleared menus and an empty box, not none at all (HIR-1055): with none, the
  // visitor's next change (View jobs from home, or a menu when signing out moved none) read
  // as the page settling and was never stored. The job list starts over, so its own copy of
  // the search box empties too and agrees with the list.
  useEffect(() => {
    const onCleared = () => {
      const now = profileFilters(loadProfile(), DEFAULT);
      const mineNow = JSON.stringify(now);
      mineAt.current = mineNow;
      mineWas.current = now;
      // The page the visitor is on now; none on the home page, so going back from there to
      // the page they had just left is still a search (a job's own page over a city has that
      // city as its page).
      searchWas.current = { ...pageNow.current, mine: mineNow, query: "" };
      setSetByProfile(false);
      setFilters((f) => ({ ...f, ...now, query: "" }));
      setRestoredN((n) => n + 1);
    };
    window.addEventListener(SEARCH_CLEARED, onCleared);
    return () => window.removeEventListener(SEARCH_CLEARED, onCleared);
  }, []);
  // The account's newer search, written in after the page opened at "/": shown, unless the
  // visitor has already moved on or opened a link to a page.
  useEffect(() => {
    if (!startedBare) return undefined;
    const onSearch = () => {
      if (touched.current) return;
      // The profile as stored now: the account's may have been written a moment ago, before
      // this page drew it, and the search's menus are set over that one.
      const now = profileFilters(loadProfile(), DEFAULT);
      const r = restore(readSearch(), now, Object.keys(WINDOWS), SORT_KEYS);
      if (!r) return;
      mineAt.current = JSON.stringify(now); // the menus below already follow this profile
      mineWas.current = now;
      window.history.replaceState(null, "", pathFor(r.route));
      setRoute(r.route); setMarket(r.route);
      setFilters((f) => ({ ...f, ...r.menus, query: r.query }));
      setSortPick(r.sort);
      setRestoredN((n) => n + 1);
    };
    window.addEventListener(LAST_SEARCH, onSearch);
    return () => window.removeEventListener(LAST_SEARCH, onSearch);
  }, [startedBare, mineKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const compareCities = market.view === "compare" ? market.cities : COMPARE_DEFAULT;
  // What the job-scoped consumers (the job list, the related-skills panel) filter by: in
  // compare mode the compared cities, otherwise `filters` untouched. `filters` itself keeps
  // cities empty in compare so the chart still covers every city in one request (HIR-196).
  const listFilters = useMemo(() => deriveListFilters(filters, compareCities), [filters, compareCities]);
  // Open jobs per city, from /api/stats: which city a new comparison starts beside. With a
  // family chosen they are that family's (HIR-663).
  const cityCounts = (market.family ? stats?.open_by_family_city?.[market.family] : stats?.open_by_city) || {};
  // The home page leads with one market: its chart and the city its pickers start on
  // (HomeHero.jsx). Fixed while the page is open, so visiting a city and coming back does
  // not change the chart under the reader.
  const [lead] = useState(() => heroPlace(recent));
  // The city picked in the home page's search box (HIR-474): a choice, not a move, until
  // "View jobs" is pressed. Until then the box shows the market the page leads with.
  const [heroPick, setHeroPick] = useState(null);
  const heroSlug = heroPick || lead.slug;

  // Every request here is retried through a deploy's restart and never left unhandled
  // (Sentry, 8 Dec: "Failed to fetch" on the skill list request, unhandled). If the skill
  // list or the counts cannot be had, the page keeps its empty defaults.
  const loadStats = useCallback(() => { withRetry(() => api.stats()).then(setStats, () => {}); }, []);
  const reload = useCallback(() => { loadStats(); setRefresh((n) => n + 1); }, [loadStats]);
  // The landing page only needs the picker counts. A restored search or a direct
  // job link needs the taxonomy and market data immediately.
  const landing = route.view === "home";
  const started = useRef(false);
  useEffect(() => {
    if (landing || started.current) return;
    started.current = true;
    withRetry(() => api.taxonomy()).then(setTax, () => {});
    loadStats();
  }, [landing, loadStats]);
  // The answer is tagged with the family it was asked for, so the market cards never show a
  // new family's order over the previous family's numbers while a request is in flight.
  // A request that fails clears the old numbers and is remembered (HIR-318), so the chart
  // says it could not load; before, a failure left "No jobs match" on screen for good.
  // Kept the same object until the request it makes changes (HIR-873): a keystroke in the
  // job search or a skill picked changes `filters` but not this request, and re-asking
  // risked a needless failure blanking a working chart.
  const skillsWanted = skillsQuery(market.view, filters);
  const skillsAsk = useMemo(() => skillsWanted, [skillsUrl(skillsWanted)]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (landing) return;
    let live = true;
    setSkillsFailed(false);
    fetchSkills(skillsAsk).then((r) => { if (live) { setSkills(r.data); setSkillsFailed(r.failed); } });
    return () => { live = false; };
  }, [landing, skillsAsk, skillsWiped, refresh]);
  // The related-skills rows, fetched here and not in the panel: the panel draws them and the
  // chip row's add-skill popover suggests them, both from this one request and in its order.
  // On the Market tab with nothing selected they are the top skill's, as an example (HIR-605).
  const onMarket = market.view === "city" && market.tab === "market";
  const exampleId = onMarket && !filters.skillIds.length ? skills?.skills[0]?.skill_id : null;
  // Likewise kept until its request changes (HIR-873): the job search and the posting words
  // are the list's, not this panel's.
  const relatedWanted = exampleId ? { ...listFilters, skillIds: [exampleId] } : listFilters;
  const relatedFilters = useMemo(() => relatedWanted, [relatedUrl(relatedWanted)]); // eslint-disable-line react-hooks/exhaustive-deps
  // The answer carries the filters it was asked with, so a number is never shown beside
  // another selection's names. A request that fails says so on the Market tab.
  useEffect(() => {
    if (landing || !relatedFilters.skillIds.length) { setRelated(null); return; }
    let live = true;
    api.relatedSkills(relatedFilters).then(
      (r) => { if (live) setRelated({ ...r, asked: relatedFilters }); },
      () => { if (live) setRelated({ skills: [], failed: true, asked: relatedFilters }); },
    );
    return () => { live = false; };
  }, [landing, relatedFilters, refresh]);
  // "98 of 143 jobs" and the number beside each menu option (HIR-671): the job list's own
  // jobs, so the count in the query row and the list's count agree. Tagged with the filters
  // it was asked with, so a number is never shown beside another selection.
  const [jobCounts, setJobCounts] = useState(null);
  const countsWanted = market.view === "city" || market.view === "compare";
  useEffect(() => {
    if (!countsWanted) return undefined;
    let live = true;
    // The list queries the selected window as-is (HIR-1316), so "Currently open" and the
    // Skill demand chart count the same open listings.
    withRetry(() => api.jobCounts(listAsk(listFilters))).then((r) => {
      if (!live) return;
      setJobCounts({ ...r, asked: listFilters });
    }, () => {});
    return () => { live = false; };
  }, [listFilters, countsWanted, refresh]);
  const countsNow = jobCounts?.asked === listFilters ? jobCounts : null;
  // Text the posting search ignores (only symbols such as "&", HIR-1060) filters nothing, so
  // it does not count here either: the picker's label and the job count must not say so.
  const filtered = !sameMenus(searchedWords(filters.text).length ? filters : { ...filters, text: DEFAULT.text }, DEFAULT);
  // The city picker's numbers (HIR-833): what the job list holds in each place if picked
  // now, with every filter on the page, closed-or-not jobs and all, as the list asks.
  // "Frankfurt 72" over a list of 82 jobs counted only jobs still open, before any filter. Asked
  // with every German city, so "All of Germany" is the list's own count, each job once:
  // adding the cities up counted a job posted for Berlin and Munich twice.
  const placeWanted = listAsk({ ...listFilters, cities: placeCities(ALL_GERMANY.slug) });
  const placeAsk = useMemo(() => placeWanted, [listQuery(placeWanted)]); // eslint-disable-line react-hooks/exhaustive-deps
  const [placeAnswer, setPlaceAnswer] = useState(null);
  useEffect(() => {
    let live = true;
    withRetry(() => api.placeCounts(placeAsk)).then((r) => {
      if (live && r?.by_place) setPlaceAnswer({ counts: { ...r.by_place, [ALL_GERMANY.name]: r.total }, asked: placeAsk });
    }, () => {});
    return () => { live = false; };
  }, [placeAsk, refresh]);
  const pickerCounts = placeAnswer?.asked === placeAsk ? placeAnswer.counts : null;
  // Above the picker's numbers, what they count: the family's jobs, and "matching your
  // filters" while anything on the page narrows the list.
  const narrowed = filtered || listFilters.skillIds.length > 0 || Boolean(listFilters.query?.trim()) || searchedWords(listFilters.text).length > 0;
  const countsLabel = `${market.family ? `${familyLabel(market.family)} jobs` : narrowed ? "jobs" : "all jobs"}${narrowed ? " matching your filters" : ""}`;
  const relatedAnswer = related?.asked === relatedFilters ? related : null;
  const relatedNow = relatedAnswer && !relatedAnswer.failed ? relatedAnswer : null;

  const taxName = useMemo(() => Object.fromEntries(tax.skills.map((s) => [s.id, s.display])), [tax]);
  // How many jobs ask for each skill, straight off the chart's own rows. It only orders the
  // missing-skill list in a job's fit badge — most asked for first — so the first name there
  // is the one worth learning next. Null until the chart's numbers arrive; the order is
  // deterministic either way (HIR-51).
  const demand = useMemo(() => (skills ? Object.fromEntries(skills.skills.map((s) => [s.skill_id, s.count])) : null), [skills]);
  // For the chart's find box: it matches a skill's aliases as well as its display name.
  const taxAliases = useMemo(() => Object.fromEntries(tax.skills.map((s) => [s.id, s.aliases || []])), [tax]);
  // What the add-skill popover types over, and what it offers before anything is typed: the
  // related rows once a skill is selected, the chart's own rows (document frequency) before.
  const taxRows = useMemo(() => tax.skills.map((s) => ({ skill_id: s.id, display: s.display })), [tax]);
  const skillSuggestions = useMemo(() => (filters.skillIds.length
    ? (related?.skills || []).map((s) => ({ skill_id: s.skill_id, display: s.display, note: `${Math.round(s.pct)}% · vs ${Math.round(s.base_pct)}% of all jobs` }))
    : (skills?.skills || []).map((s) => ({ skill_id: s.skill_id, display: s.display, note: `${pctInt(s.count, skills.total)}% of jobs` }))),
  [filters.skillIds, related, skills]);
  const set = (patch) => { setSetByProfile(false); setFilters((f) => ({ ...f, ...patch })); };

  // Everything the query bar can do, as moves between addresses.
  const goPlace = (slug) => goMarket({ ...HOME, view: "city", place: slug, family: market.family, tab: market.tab });
  const viewJobs = () => goPlace(heroSlug);
  // On the home view a family pick is not a move: the address stays "/", nothing is pushed
  // to the history, and only the market cards follow it (HIR-197).
  const goFamily = (f) => {
    const next = withFamily(market, f);
    if (next.view === "home") { setRoute(next); setMarket(next); } else goMarket(next);
  };
  const addCompare = (slug) => goMarket({ ...market, cities: compareAdd(market.cities, placeCities(slug)[0]) });
  // Down to one city there is nothing left to compare, so removing the second-to-last one
  // leaves compare mode with whichever city is still standing.
  const removeCompare = (name) => {
    const left = compareRemove(market.cities, name);
    goMarket(left.length >= 2
      ? { ...market, cities: left }
      : { ...HOME, view: "city", place: placeByName(left[0])?.slug || null, family: market.family });
  };
  // The three tabs (HIR-605). Compare opens on the last comparison if it holds this city,
  // else on this city and the busiest other in its country (HIR-663). The way back is the place it was opened from:
  // "All of Germany" has no column of its own, so the comparison alone cannot say it.
  const [lastCity, setLastCity] = useState(null);
  const [lastCompare, setLastCompare] = useState(null);
  useEffect(() => {
    if (market.view === "city") setLastCity(market.place);
    if (market.view === "compare") setLastCompare(market.cities);
  }, [market]);
  const backPlace = market.view !== "compare" ? market.place
    : placeCities(lastCity).some((c) => market.cities.includes(c)) ? lastCity
    : placeByName(market.cities[0])?.slug || null;
  const cityTab = (tab) => ({ ...HOME, view: "city", place: backPlace, family: market.family, tab });
  const here = placeCities(backPlace)[0];
  const compareRoute = market.view === "compare" ? market
    : { ...HOME, view: "compare", family: market.family,
      cities: lastCompare?.includes(here) ? lastCompare
        : [here, compareOther(here, cityCounts)] };
  const tabs = [["jobs", "Jobs", cityTab(null)], ["market", SKILL_DEMAND, cityTab("market")], ["compare", "Compare cities", compareRoute]]
    .map(([key, label, to]) => ({ key, label, href: pathFor(to), go: () => goMarket(to) }));
  const requestCity = () => window.open(REQUEST_CITY_URL, "_blank", "noopener");

  // The skill filter is a set, read as AND: the job list shows the jobs requiring every one
  // of them. A bar click replaces the selection — clicking the only selected skill clears it —
  // and a shift- or meta-click adds to it. A related-skills row always adds (that panel exists
  // to be drilled into). Nothing here touches the main chart, which ignores the selection.
  const selectSkill = (id, additive = false) => setFilters((f) => {
    const has = f.skillIds.includes(id);
    if (additive) return { ...f, skillIds: has ? f.skillIds.filter((x) => x !== id) : [...f.skillIds, id] };
    return { ...f, skillIds: has && f.skillIds.length === 1 ? [] : [id] };
  });
  const addSkill = (id) => setFilters((f) => (f.skillIds.includes(id) ? f : { ...f, skillIds: [...f.skillIds, id] }));
  const removeSkill = (id) => setFilters((f) => ({ ...f, skillIds: f.skillIds.filter((x) => x !== id) }));
  const skillNames = relatedFilters.skillIds.map((id) => taxName[id] || id);

  const placeName = market.view === "city" ? (placeBySlug(market.place)?.name || "") : "";
  // The Jobs tab of a city page: its tab row carries the list's search box and Saved button,
  // filled by the job list into the box the tabs leave for it (HIR-627).
  const cityJobs = market.view === "city" && !onMarket;
  const [toolsEl, setToolsEl] = useState(null);
  // Keep the browser tab title aligned with server-rendered metadata (HIR-627, HIR-1356).
  useEffect(() => {
    if (route.view === "job") return undefined;
    let next = "Hiring Radar — AI, ML & Data Job Market Skills";
    if (pageAbout) next = "About the data · Hiring Radar";
    else if (pageConnect) next = "Connect MCP · Hiring Radar";
    else if (pageAccount) next = "Account · Hiring Radar";
    else if (onMarket) {
      next = `${SKILL_DEMAND}${placeName ? ` · ${placeName}` : ""} · Hiring Radar`;
    } else if (market.view === "compare") {
      next = `${compareCities.join(" vs ")} AI & Data Skills · Hiring Radar`;
    } else if (market.view === "city" && placeName) {
      next = market.family
        ? `${familyLabel(market.family)} Jobs in ${placeName} · Hiring Radar`
        : `${placeName} AI & Data Jobs · Hiring Radar`;
    }
    const before = document.title;
    document.title = next;
    return () => { document.title = before; };
  }, [route.view, pageAbout, pageConnect, pageAccount, onMarket, market.view, market.family, placeName, compareCities]);
  const cityLabel = filters.compare ? compareCities.join(" + ") : placeName || PLACE_NAMES.join(" + ");
  // What the chart's heading calls the roles: the chosen family, or every role we track.
  const roleLabel = roleJobs(market.family);
  const winLabel = filters.window === "open" ? "currently open" : filters.window === "all" ? "" : `from the last ${filters.window.replace("d", " days")}`;
  const reqLabel = filters.requirement === "required" ? "as required" : "as required or nice-to-have";
  // Family reads next to seniority in every subtitle: both describe the role, where the
  // rest of senLabel describes what the posting demands.
  const famLabel = filters.families.length ? ` · ${filters.families.map(familyLabel).join(" + ")}` : "";
  const senLabel = (filters.seniorities.length ? ` · ${filters.seniorities.map(cap).join("/")} roles` : "")
    + (filters.german !== "any" ? ` · German: ${GERMAN_FILTERS[filters.german].toLowerCase()}` : "")
    + (filters.production !== "any" ? ` · production experience: ${PRODUCTION_FILTERS[filters.production].toLowerCase()}` : "")
    + (filters.degree !== "any" ? ` · degree: ${DEGREE_FILTERS[filters.degree].toLowerCase()}` : "");
  // What the chart is, for screen readers, and what its percentages are, in the line under
  // it (HIR-477: these were the heading and the line above the chart).
  const chartName = filters.compare
    ? `Skills asked for in ${compareCities.join(" vs ")}, ${market.family ? familyLabel(market.family) : "AI & data roles"}`
    : `Skills asked for in ${placeName || "every market"}${market.family ? `, ${familyLabel(market.family)}` : ""}`;
  // The chart's visible heading (Chandler, 30 Nov: "where we had the wording before, we
  // should put the city name"): just the place, where the old question heading stood.
  // Read from the address (market.view), not the chart's filters: on a comparison link the
  // filters only switch to compare after first paint, so the heading would flash wrong.
  // Chandler, 1 Dec: the job pickers scroll away, so the heading names the role too
  // ("Berlin – AI Engineer"), keeping it in view beside the sticky chart.
  const chartPlace = market.view === "compare" ? market.cities.join(" vs ") : placeName || "Every market";
  const roleName = market.family ? familyLabel(market.family) : ALL_FAMILIES_LABEL;
  const chartHeading = `${chartPlace} – ${roleName}`;
  const chartNote = (filters.compare
    ? `Share of each city's ${winLabel || "tracked"} jobs listing the skill ${reqLabel}`
    : ["Share of the", skills?.total ?? "…", winLabel, `jobs in ${cityLabel} that list each skill ${reqLabel}`].filter(Boolean).join(" "))
    + `${famLabel}${senLabel}.`
    // The chart never reads the posting text (HIR-833): typed words narrow the job count in
    // the query row and not the chart, which read as a mismatch while nothing said so.
    + (searchedWords(filters.text).length ? ` ${TEXT_NOT_IN_CHART}` : "");

  // The "[job family] in [city]" pickers. On the home page they sit under the headline in a
  // search box, start on the market the page leads with, and open nothing until "View jobs".
  const queryBar = (
    <QueryBar
      place={market.view === "city" ? market.place : market.view === "home" ? heroSlug : null}
      family={market.family}
      counts={pickerCounts}
      countsLabel={countsLabel}
      recent={recent}
      compare={market.view === "compare"}
      compareCities={market.view === "compare" ? market.cities : []}
      landing={market.view === "home"}
      onPlace={market.view === "home" ? setHeroPick : goPlace} onFamily={goFamily} onViewJobs={viewJobs}
      onRequestCity={requestCity}
      filters={market.view === "home" ? null
        : <QueryFilters filters={filters} set={set} defaults={DEFAULT} windows={WINDOWS} profile={savedProfile} counts={countsNow} />}
      right={market.view === "home" ? null : <>
        <JobCount counts={countsNow} filtered={filtered} profile={savedProfile}
          onShowAll={() => set(menusOf(DEFAULT))} onAddProfile={() => setDrawer("profile")} />
        {/* A profile saved during the visit just moved a filter (HIR-790): said here, in place
            of the update time, until the visitor next changes a filter. */}
        {setByProfile ? <span className="qset dim" role="status">Filters set from your profile</span>
          : stats && <span className="mono dim">updated {timeAgo(stats.last_updated)}</span>}
      </>} />
  );

  // "Required only" decides how the chart counts a skill (listed as required, or listed at
  // all), not which jobs show, so it stays beside the chart (HIR-671) when the filter pills
  // left for the query row.
  const requiredToggle = (
    <button type="button" className="fpill" aria-pressed={filters.requirement === "required"}
      onClick={() => set({ requirement: filters.requirement === "required" ? "all" : "required" })}>{REQUIREMENTS.required}</button>
  );

  return (
    <>
      <header className="hdr"><div className="hdr-in">
        <div className="brand"><a href="/" onClick={(e) => { e.preventDefault(); goMarket(home); }} className="home" aria-label="Hiring Radar home"><Radar /><b>Hiring Radar</b></a></div>
        <div className="hdr-actions">
          {/* The profile is opened from a city page, never the home page (spec §7a, HIR-669). */}
          {route.view !== "home" && <button type="button" className={`pill${profile ? " on" : ""}`} onClick={() => setDrawer("profile")} aria-label="Your profile">
            <Person /><span className="lbl">{profile ? `${profile.skills.length} skills in your profile` : "Add your profile"}</span>
          </button>}
          <ConnectPill onOpen={openConnect} />
          <AccountButton account={account} onSignIn={() => setDrawer("signin")} onOpenAccount={openAccount} onAccountPage={pageAccount} />
          <ThemeButton />
        </div>
      </div><div className="brand-rule" aria-hidden="true" /></header>
      <AccountNote text={account.note} onDismiss={account.dismissNote} />

      {pageAccount ? <AccountPage account={account} onBack={closePage} onSignIn={() => setDrawer("signin")} />
        : pageConnect ? <ConnectPage onBack={closePage} /> : pageAbout ? <AboutPage onBack={closeAbout} backHref={pathFor(aboutBack)} /> : pageJob ? <Panel label="This job's page"><JobPage id={pageJob} onBack={closePage} profile={profile} taxonomy={taxName} demand={demand} onAddToProfile={addToProfile} onRemoveFromProfile={removeFromProfile} onOpenProfile={(at) => setDrawer(at === "cv" ? "cv" : "profile")} /></Panel> : <>

      {/* Home (Chandler, 1 Dec): one thing only, the tagline and the search box, centred on
          a photo. The top-skills chart, the MCP strip, the recent-cities row and the market
          grid are gone from this page ("things nobody will ever look at or use"); their
          components stay in the repo. On a city page the same pickers are a band of their own. */}
      {market.view === "home" ? (
        <section className="hero"><div className="hero-in">
          <div className="hero-head">
            <Tagline />
            <HeroSubhead />
          </div>
          {queryBar}
        </div></section>
      ) : queryBar}

      {market.view !== "home" && <Tabs tabs={tabs} active={market.view === "compare" ? "compare" : onMarket ? "market" : "jobs"} toolsRef={cityJobs ? setToolsEl : null} />}

      {/* The chart is on Skill demand and Compare; on Jobs a line beside the list's count
          stands in its place (HIR-605, HIR-627). */}
      {/* On Jobs the list hangs straight off the tabs row, one block with it (HIR-644). */}
      {market.view === "home" ? null : <main className={`main${onMarket ? " market" : ""}${cityJobs ? " joined" : ""}`}>
        {cityJobs && <h1 className="sr">{chartHeading}</h1>}

        {onMarket && <>
          <div className="market-head">
            <h1 id="chart-title" className="chart-h">{marketHeading({ place: placeName, role: roleName, profile, data: skills })}</h1>
            <div className="market-filters">{requiredToggle}</div>
          </div>
          <SearchNote query={filters.query} onClear={() => set({ query: "" })} />
          <SelectionBand selected={filters.skillIds} names={taxName} requirement={filters.requirement}
            count={countsNow?.total} onRemove={removeSkill}
            onShow={() => goMarket(cityTab(null))} />
          <div className="market-grid">
            <Panel label="The chart"><section className="card chart" aria-label={chartName}>
              {/* No numbers yet is not "no jobs": both charts read missing numbers as zero
                  jobs, so neither is drawn until the answer is in (HIR-318). */}
              {!skills ? <ChartStatus failed={skillsFailed} onRetry={reload} />
                : <SkillChart data={skills} selected={filters.skillIds} onSelect={(id) => selectSkill(id, true)}
                    profile={profile?.skills.length ? profile : null} note={chartNote} caveat={CHART_LEAVES_OUT}
                    jobsLabel={filters.window === "open" ? `open ${roleLabel}` : winLabel ? `${roleLabel} ${winLabel}` : roleLabel}
                    aliases={taxAliases} />}
            </section></Panel>
            <div className="stack market-side">
              <Panel label="Related skills"><RelatedSkills market example={Boolean(exampleId)} filters={relatedFilters} skillNames={skillNames}
                onAdd={addSkill} data={relatedNow} failed={Boolean(relatedAnswer?.failed)} /></Panel>
              <Panel label="Your gaps"><GapsPanel profile={profile} data={skills} onEditProfile={() => setDrawer("profile")} onSelect={addSkill} /></Panel>
            </div>
          </div>
        </>}

        {market.view === "compare" && <>
          <CompareCities cities={market.cities} counts={pickerCounts} countsLabel={countsLabel} recent={recent}
            onAddCity={addCompare} onRemoveCity={removeCompare} onRequestCity={requestCity} />
          <Panel label="The chart"><section className="card chart" aria-label={chartName}>
            <h1 id="chart-title" className="chart-h">{chartHeading}</h1>
            <div className="market-filters">{requiredToggle}</div>
            {/* Where the visitor's skills are wanted, city by city (HIR-16). Draws nothing
                without skills in the profile. */}
            {filters.compare && <CityFit profile={profile} filters={filters} cities={compareCities} refreshKey={refresh} />}
            {!skills || !filters.compare ? <ChartStatus failed={skillsFailed} onRetry={reload} />
              : <Suspense fallback={null}><CompareChart data={skills} selected={filters.skillIds} onSelect={selectSkill} cities={compareCities} note={chartNote}
                  onSelectCity={(id, city) => { set({ skillIds: [id] }); goMarket({ ...HOME, view: "city", place: placeByName(city)?.slug || null, family: market.family }); }} /></Suspense>}
          </section></Panel>
          <Panel label="Related skills"><RelatedSkills filters={relatedFilters} skillNames={skillNames} onAdd={addSkill} data={relatedNow} /></Panel>
        </>}

        {!onMarket && <Panel label="The job list"><JobList key={restoredN} filters={listFilters} setFilters={setFilters}
          cityHead={cityJobs ? { tools: toolsEl, fit: <FitLine place={placeName} profile={profile} data={skills} requirement={filters.requirement}
            selected={filters.skillIds} names={taxName} onRemove={removeSkill} /> } : null}
          defaults={{ requirement: DEFAULT.requirement }} windows={WINDOWS} requirements={REQUIREMENTS} filtered={filtered}
          profile={profile} taxonomy={taxName} demand={demand} refreshKey={refresh} onOpenPage={openPage}
          taxonomyRows={taxRows} aliases={taxAliases} suggestions={skillSuggestions} onAddSkill={addSkill} market={market}
          skillChips={market.view !== "city"} sortPick={sortPick} onSortPick={setSortPick}
          openId={market.jobId || null} onOpen={openJob} onClose={closeJob} onReplace={replaceJob} onAddToProfile={addToProfile} onRemoveFromProfile={removeFromProfile} onOpenProfile={(at) => setDrawer(at === "cv" ? "cv" : "profile")} /></Panel>}

        {/* One place at a time: a comparison of cities has no single market to follow. */}
        {market.view === "city" && !onMarket && (
          <div className="below"><Panel label="What's rising"><RisingSkills cities={placeCities(market.place)} family={market.family}
            place={placeName || "this market"} role={roleLabel} refreshKey={refresh} onSelect={addSkill} /></Panel></div>
        )}

        {/* The skill tree card stood here. Off the MVP page by HIR-187; SkillTree.jsx, api.skillTree
            and /api/skills/tree all still work, and HIR-81 / HIR-89 bring it back per career track. */}
      </main>}</>}

      {/* "cv": the opened job's "Upload your CV" button opens the drawer at its CV upload (HIR-698) */}
      {drawer === "signin" && <Panel label="The sign-in panel"><SignInDrawer providers={account.state?.providers} onClose={() => setDrawer(null)} /></Panel>}
      {drawer && drawer !== "signin" && <Panel label="The profile drawer"><Suspense fallback={null}><ProfileDrawer onClose={() => setDrawer(null)} profile={savedProfile} save={saveProfile} taxonomyList={tax.skills} startAtCv={drawer === "cv"} onShowJobs={showMyJobs}
        cities={market.view === "city" ? placeCities(market.place) : []} account={account} /></Suspense></Panel>}
    </>
  );
}
