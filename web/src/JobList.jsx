// The city page's job list and job pane (HIR-604, docs/city-page-ux-spec.md §1–6, §8a).
//
// Two panes under the toolbar: the list on the left, 400 px wide, and the opened job on
// the right, which stays in view while the list scrolls. A row makes you curious and the
// opened job gives the facts (HIR-694): the title (New pill first), company · age with the
// match pill at its end (a US job's stated pay between the two, HIR-695), and one line of
// the job's summary. No tags and no "Not
// specified" on a row; a visitor with no profile gets one card at the top of the list
// asking for a CV instead of a pill on every row. The opened job leads with the match box, then Apply and Save, four fact boxes,
// the summary, what you'll do, the skills box (Required / Nice to have) and the posting
// text. An open job has its own address (/berlin/jobs/42), `j` / `k` move a cursor down
// and up the list and Enter opens the cursor's row. On a phone the list and the pane are
// two screens: the pane replaces the list while a job is open.
//
// Two region views, same layout: the pane's fourth fact box is Salary on a US job and
// Language on an EU one. Which one a job gets is read from its city (jobFacts.isUS).
//
// The list queries the selected window as-is (HIR-1316, revisiting HIR-788): at "Currently
// open" it shows open jobs only, matching the Skill demand chart. Older postings stay
// available under More → Time window (Last 30 days / Last 90 days / All).
// The visitor can still clear open jobs out by archiving them.
//
// Archive (HIR-740, HIR-788): any visitor can archive a job from its row or from the opened
// job, next to Save. It leaves their list in every city and sort, and the count above the
// list drops with it. From the row a short message offers Undo; in the opened job the
// button turns into "Archived" and the job stays open until another is picked, so tapping
// it again brings the job back. "Archived · N" beside "Saved · N" lists the archived jobs
// with a way to restore each. Like saved jobs they live in this browser, and in the account
// when signed in. The server still sends every job: the list hides the archived ones itself
// and asks the server which of them its filters cover, so the count stays exact on pages
// not loaded yet.
//
// Does NOT: fetch the profile from anywhere but this browser (profile.js), or rank on the
// server; Best match asks for the newest FIT_MAX jobs and orders them here (HIR-51).
import { forwardRef, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, withRetry } from "./api.js";
import { listAsk } from "./format.js";
import { startTiming } from "./errorReports.js";
import { Archive, Down, Search, Star, Up, X } from "./icons.jsx";
import { NOT_READ, cap, dateShort, isNew, notRead, searchedWords, sourceCode, timeAgo } from "./format.js";
import { NOT_SPECIFIED, activePayBands, factBoxes, groupPayBands, isUS, rowSalary, rowSalaryTitle } from "./jobFacts.js";
import { EMPTY, fit, haveSkills, matchPct, matchShare, orderByMatch, skillSides, skillsGiving, speaksGerman } from "./profile.js";
import { applyHost, copyLines, jobUrl, sortJobs, useArchived, useSaved } from "./saved.js";
import { clearChips, filterChips, requirementChip, textChip as postingTextChip } from "./filterChips.js";
import AddSkillChip from "./AddSkillChip.jsx";
import { FlagNote, FlagToggle, useFlag } from "./FlagButton.jsx";
import { flagView } from "./flagView.js";
import { MarkedPosting, hasMarks } from "./postingText.jsx";
import { OLDER_STARTS_OPEN, completeSections, jobCount, splitByAge } from "./ageSections.js";
import { consumePageSlice, pageLeft, pageReach, requestLimit, startLoadMore } from "./jobListPaging.js";
import { ABOUT_PATH, goAbout } from "./routes.js";

// The sorts the server does, with the plain names the spec gives them (§8a: no window in
// a label). Best match is the one sort the server cannot do: it never learns the profile.
export const SORTS = { newest: "Newest", oldest: "Oldest", reposts: "Most reposted", company: "Company A–Z" };
export const MATCH = "match";
const PAGE = 20;
// Best match asks for the whole filtered set in one request, orders it here, and pages
// through the result locally. FIT_MAX is the largest page /api/jobs will serve, and the
// honest limit of the trick: past it the ordering only covers the newest FIT_MAX jobs, so
// the foot says so rather than quietly ordering a slice.
const FIT_MAX = 200;
const EMPTY_PAGE = { jobs: [], total: 0 };
// How long the "Archived … Undo" message stays (HIR-740).
const UNDO_MS = 8000;

// The list's count. With several cities (compare) a job posted for two of them is one row
// but counts in each city's column, so the count says how many such jobs there are, and
// the cities carry their own numbers: "25 open jobs (2 listed in both cities)" over
// "Berlin 20 + Munich 7" adds up (HIR-663). `split` is /api/jobs's city_split.
// `filtered`: the query row's menus narrow the list, so the count is "98 jobs" — the list's
// own number, with "of 143" in the query row — never a plain "143 open jobs" (HIR-671).
// One job is "1 job", "1 open job" (HIR-791).
export function countLine(total, window, cities, split, filtered = false) {
  const count = `${total} ${window === "open" && !filtered ? "open " : ""}${total === 1 ? "job" : "jobs"}`;
  const several = split?.in_several || 0;
  const both = cities.length === 2 ? "listed in both cities" : "listed in more than one of these cities";
  const scope = !cities.length ? "all cities"
    : split && cities.length > 1 ? cities.map((c) => `${c} ${split.by_city?.[c] || 0}`).join(" + ")
      : cities.join(" + ");
  return { count: several ? `${count} (${several} ${both})` : count, scope };
}

// The city split without this visitor's archived jobs (HIR-766), so in compare mode
// "Berlin 20 + Munich 7" drops with the count above it. Per city, an archived job is in the
// split when the server named it for that city (`byCity`, from /api/jobs/matching) or it is
// a row in hand posted there (archived since the server answered). One in two or more of the
// cities also comes off "N listed in both cities".
export function withoutArchived(split, cities, archivedIds, byCity, rows) {
  if (!split || !archivedIds.length || !cities.length) return split;
  const archived = new Set(archivedIds);
  const seen = new Map();   // archived job id -> how many of the cities it is counted in
  const by_city = { ...split.by_city };
  for (const c of cities) {
    const here = new Set([...(byCity?.[c] || []), ...rows.filter((j) => (j.places || [j.city]).includes(c)).map((j) => j.id)]);
    let n = 0;
    for (const id of here) {
      if (!archived.has(id)) continue;
      n += 1;
      seen.set(id, (seen.get(id) || 0) + 1);
    }
    if (n && c in by_city) by_city[c] = Math.max(0, by_city[c] - n);
  }
  const several = [...seen.values()].filter((n) => n > 1).length;
  return { ...split, by_city, in_several: Math.max(0, (split.in_several || 0) - several) };
}

export default function JobList({ filters, setFilters, profile, taxonomy, demand = null, refreshKey, onOpenPage,
  taxonomyRows = [], aliases = {}, suggestions = [], onAddSkill, onAddToProfile, onRemoveFromProfile, onOpenProfile, market = null, cityHead = null,
  defaults = {}, windows = {}, requirements = {}, openId = null, onOpen, onClose, onReplace = null, skillChips = true, sortPick = null, onSortPick, filtered = false }) {
  // Best match is where the list opens with a profile, Newest without one (spec §8). A sort
  // the visitor picked is kept; only the default follows the profile.
  const [sort, setSortState] = useState(() => sortPick || (profile ? MATCH : "newest"));
  // The page remembers the pick, so it survives a visit to the Market tab (HIR-605).
  const chosen = useRef(Boolean(sortPick));
  const setSort = (s) => { chosen.current = true; setSortState(s); onSortPick?.(s); };
  // A sort set from outside the list: the profile drawer's "Show my jobs" asks for Best
  // match (HIR-669), also over a sort picked earlier.
  useEffect(() => { if (sortPick) { chosen.current = true; setSortState(sortPick); } }, [sortPick]);
  useEffect(() => {
    if (sort === MATCH && !profile) setSortState("newest");
    else if (profile && (!chosen.current || sortPick === MATCH)) setSortState(MATCH);
  }, [sort, profile, sortPick]);
  const [page, setPage] = useState(EMPTY_PAGE);
  const [shown, setShown] = useState(PAGE);   // only Best match pages locally; see FIT_MAX
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);   // the list could not be fetched (7 Dec)
  const [attempt, setAttempt] = useState(0);     // "Try again" bumps it
  const [q, setQ] = useState(filters.query);
  // The posting-text search (HIR-67) is not a second box beside this one: two unexplained
  // search boxes side by side confused people (HIR-187). It is in the query row's More menu
  // (HIR-671; before that, an "Advanced filters" panel here).
  // Saved jobs (HIR-99): ids live only in this browser. The Saved view fetches each saved
  // job by its id — the one request no filter touches — so a job that has since closed, or
  // left the current window, still shows with its status instead of silently vanishing.
  const [savedIds, toggleSaved] = useSaved();
  // Archived jobs (HIR-740, HIR-788): hidden from the list, listed in their own view.
  const [archivedIds, archive, restore] = useArchived();
  // Which list of kept jobs is showing instead of the feed: "saved", "archived" or none.
  const [pinView, setPinView] = useState(null);
  const savedOn = pinView === "saved";
  const archivedOn = pinView === "archived";
  const pinned = savedOn || archivedOn;
  const pinIds = archivedOn ? archivedIds : savedIds;
  // The Saved and Archived views' jobs, by id, as the server answered: null for an id it
  // does not have (deleted by hand). Emptied each time a view opens, so it is fresh.
  const [pinJobs, setPinJobs] = useState(() => new Map());
  const pinAsked = useRef({ ids: new Set(), round: 0 });
  // The ids whose request failed after its retries (HIR-1162): the view says so, with "Try
  // again" (bumps pinRetry). Before, the failed jobs were dropped and the view read "Nothing
  // archived", though the kept ids were safe in this browser. Kept per id, not as one flag,
  // so a failure for an id that has since left the list is never shown later.
  const [pinFailed, setPinFailed] = useState(() => new Set());
  const [pinRetry, setPinRetry] = useState(0);
  // The archived jobs inside this list's filters, from the server: the count leaves them out.
  const [archivedIn, setArchivedIn] = useState([]);
  // The same, per compared city (HIR-766): each city's number beside the count leaves them out.
  const [archivedByCity, setArchivedByCity] = useState({});
  const [undo, setUndo] = useState(null);   // the last archive, while Undo is offered
  // A job archived from the opened job's own button: it stays in the pane, its button
  // reading "Archived", until another job is opened (HIR-788). { job, wasSaved }.
  const [held, setHeld] = useState(null);
  // What the list asks the server for: every job at "Currently open" (HIR-788).
  const ask = useMemo(() => listAsk(filters), [filters]);
  const [copied, setCopied] = useState(false);
  // The job the pane shows when the address names none: the row the visitor last clicked
  // in this view, else the first row. Only an address (openId) is "open" on a phone.
  const [picked, setPicked] = useState(null);
  const [phone, setPhone] = useState(onPhone);
  useEffect(() => {
    const media = window.matchMedia?.(PHONE);
    if (!media) return;
    const resize = () => setPhone(media.matches);
    resize();
    media.addEventListener?.("change", resize);
    return () => media.removeEventListener?.("change", resize);
  }, []);
  const [cursor, setCursor] = useState(null);   // the row j / k has reached, by job id
  // On a phone the opened job replaces the list (HIR-798). Tapping a row far down the list
  // left the page scrolled to where that row was, so the visitor landed under the filters
  // or at the bottom of the page instead of on the job. Opening a job there scrolls the
  // pane's top (its "Back to the list" and title) to the top of the screen, and closing
  // it returns to where the list was. A job opened from an address on landing, and any
  // job on a wide screen, leaves the scroll alone.
  //
  // Where the list was is read when the row is tapped, before the list is hidden (HIR-1159):
  // read after, the page had already shrunk to the job's height and the browser had cut the
  // scroll down to fit, so a job tapped after "Load more" came back 2,000 px too high. And
  // it is only returned to when the same list comes back: a job closed by picking another
  // city, or by a search, filter or sort change, leaves the scroll where that change put it
  // (the top of the new city's page; no jump while typing).
  const body = useRef(null);
  const listY = useRef(null);       // { y, list }: the scroll when the list was left, and which list
  const lastOpen = useRef(openId);
  const listKey = JSON.stringify([filters, sort, pinView]);
  const leaveList = () => { if (!openId && onPhone()) listY.current = { y: window.scrollY, list: listKey }; };
  useLayoutEffect(() => {
    const was = lastOpen.current;
    lastOpen.current = openId;
    if (was === openId || !onPhone()) return;
    if (openId) {
      if (!was && !listY.current) listY.current = { y: window.scrollY, list: listKey };
      const top = body.current?.querySelector(".pane")?.getBoundingClientRect().top;
      if (top !== undefined) window.scrollTo(0, Math.max(0, top + window.scrollY));
    } else if (listY.current) {
      if (listY.current.list === listKey) window.scrollTo(0, listY.current.y);
      listY.current = null;
    }
  }, [openId]); // eslint-disable-line react-hooks/exhaustive-deps

  // The search the list was last given, by this box or from outside it.
  const queryWas = useRef(filters.query);
  useEffect(() => { const t = setTimeout(() => { queryWas.current = q; setFilters((f) => (f.query === q ? f : { ...f, query: q })); }, 250); return () => clearTimeout(t); }, [q, setFilters]); // guardrail: allow HR003: search input debounce timer
  // The search changed from outside the box (an ended sign-in cleared it, HIR-1056; "Clear
  // search"): the box shows what the list is searching for, never words it ignores. The
  // box's own search coming back is skipped, so typing on is never undone.
  useEffect(() => {
    if (queryWas.current === filters.query) return;
    queryWas.current = filters.query;
    setQ(filters.query);
  }, [filters.query]);

  const byMatch = sort === MATCH && Boolean(profile);

  // The last answer's rows go as soon as a new one is asked for (HIR-663): they were
  // fetched under the old filters, and left in place they sat under the new chips, a
  // "German required" job under "German: not required", until the new answer arrived.
  //
  // A failed request is retried twice (a deploy restarts the server for a few seconds),
  // then the list says so with a "Try again" button. It never stays on "Loading jobs…"
  // with nothing under it (7 Dec: the request failed and nothing caught it).
  // Each new first page starts a new generation; a "Load more" answer from an older one is
  // dropped (HIR-852): it was fetched under the old filters or sort, and added to the new
  // list it put the old search's jobs and totals under the new chips.
  const generation = useRef(0);
  // One "Load more" request at a time (HIR-868): each asks for the page after the jobs in
  // hand, so a second click before the answer asked for the same page again and both
  // answers were added, every job of that page listed twice. The ref stops a click in the
  // same tick, before the disabled button has rendered. A new first page frees the button at
  // once: a request still on its way belongs to the old search and is dropped.
  const fetchingMore = useRef(false);
  const [moreBusy, setMoreBusy] = useState(false);
  // The last "Load more" failed after its retries (HIR-1162): the foot says so, with "Try
  // again". Before, the button simply came back and nothing said the page never arrived.
  const [moreFailed, setMoreFailed] = useState(false);
  useEffect(() => {
    let live = true;
    generation.current += 1;
    fetchingMore.current = false;
    setMoreBusy(false);
    setMoreFailed(false);
    setLoading(true);
    setFailed(false);
    setShown(PAGE);
    setPage(EMPTY_PAGE);
    const done = startTiming("jobs.load");
    // Best match is sorted here, never by the server: for the one render between the profile
    // going (signing out, clearing it) and the sort falling back to Newest, `sort` is still
    // MATCH with `byMatch` false, and the server answers sort=match with 422 (HIR-565).
    const serverSort = sort === MATCH ? "newest" : sort;
    withRetry(() => api.jobs(ask, { sort: serverSort, limit: byMatch ? FIT_MAX : PAGE, offset: 0 }))
      .then((r) => { if (live) { setPage(r); setLoading(false); done(); } })
      .catch(() => { if (live) { setLoading(false); setFailed(true); done(false); } });
    return () => { live = false; };
  }, [ask, sort, byMatch, refreshKey, attempt]);

  // The Saved and Archived views ask for their jobs in one request, in the list's short
  // form (HIR-869): one full request per job, sent again after every unsave, archive or
  // restore, was a request per kept job per click. Only ids not yet asked for this time
  // the view is open are sent, so taking a job out sends nothing (the rows filter below)
  // and one coming back (Undo, another tab) sends one id. A saved id whose job the server
  // no longer has (deleted by hand) is dropped from the view rather than crashing it; a
  // failed request drops its jobs too, as before, and they are asked again on the next
  // change. Opening a view or a refresh starts from nothing.
  useEffect(() => {
    pinAsked.current = { ids: new Set(), round: pinAsked.current.round + 1 };
    setPinJobs(new Map());
    setPinFailed(new Set());
  }, [pinView, refreshKey]);
  useEffect(() => {
    if (!pinned) return;
    const asked = pinAsked.current;
    const missing = pinIds.filter((id) => !asked.ids.has(id));
    if (!missing.length) return;
    missing.forEach((id) => asked.ids.add(id));
    // Asked again: these ids read "Loading" until this answer, not their old failure.
    setPinFailed((f) => (missing.some((id) => f.has(id)) ? new Set([...f].filter((id) => !missing.includes(id))) : f));
    const answer = (jobs) => {
      if (pinAsked.current !== asked) return;   // the view was opened afresh meanwhile
      const found = new Map(jobs.map((j) => [j.id, j]));
      setPinJobs((m) => { const n = new Map(m); missing.forEach((id) => n.set(id, found.get(id) || null)); return n; });
    };
    withRetry(() => api.jobsByIds(missing)).then((r) => answer(r.jobs || []), () => {
      missing.forEach((id) => asked.ids.delete(id));
      if (pinAsked.current === asked) setPinFailed((f) => new Set([...f, ...missing]));
    });
  }, [pinned, pinIds, pinView, refreshKey, pinRetry]);
  const retryPin = () => setPinRetry((n) => n + 1);
  // Every kept id has its answer (a job, or null for one the server does not have).
  const pinReady = pinIds.every((id) => pinJobs.has(id));
  // The view is down while some id still kept has failed and has no answer: a later request
  // that fills it (the list changed after the server came back) clears it, and an id that
  // failed and then left the list counts for nothing.
  const pinDown = pinIds.some((id) => pinFailed.has(id) && !pinJobs.has(id));

  // Which archived jobs these filters cover, so the count can leave them out even before
  // their page is loaded. Asked again when the filters or the archived list change (an
  // account's list can arrive after the page). Nothing archived, nothing asked.
  useEffect(() => { setArchivedIn([]); setArchivedByCity({}); }, [ask]);
  useEffect(() => {
    if (!archivedIds.length) return undefined;
    let live = true;
    api.jobsMatching(ask, archivedIds).then((r) => {
      if (live) { setArchivedIn(r.job_ids || []); setArchivedByCity(r.by_city || {}); }
    }, () => {});
    return () => { live = false; };
  }, [ask, archivedIds, refreshKey]);
  useEffect(() => {
    if (!undo) return undefined;
    const t = setTimeout(() => setUndo(null), UNDO_MS); // guardrail: allow HR003: undo toast dismiss timer
    return () => clearTimeout(t);
  }, [undo]);

  // The feed without this visitor's archived jobs.
  const hidden = useMemo(() => new Set(archivedIds), [archivedIds]);
  const feed = useMemo(() => (hidden.size ? page.jobs.filter((j) => !hidden.has(j.id)) : page.jobs), [hidden, page.jobs]);

  // Ordered once per fetch, not once per row: every row's pill reads its own match, but the
  // order is one pass over the set.
  const matchSet = useMemo(() => (byMatch ? bestMatchList(profile, feed, demand) : null), [byMatch, profile, feed, demand]);
  const ordered = matchSet ? matchSet.ranked : feed;
  // True when the server had more jobs than one request can carry: there may be more it
  // did not send, so the foot names the cap.
  const matchCapped = byMatch && page.total > FIT_MAX;
  // The Saved view sorts locally (saved.js mirrors the server's sorts) because the ids
  // never leave the browser; the whole set is in hand, so there is nothing to page.
  const savedRows = useMemo(
    () => sortJobs(pinIds.map((id) => pinJobs.get(id)).filter(Boolean), byMatch ? "fit" : sort, profile, demand),
    [pinJobs, pinIds, sort, byMatch, profile, demand],
  );
  // Newest splits the list into This week · This month · Older (HIR-741, spec §8a), newest
  // first inside each. Best match is one list in match order across all ages (HIR-662): the
  // sections split the ranking in three and visitors read the numbers as unsorted. Older
  // starts open and folds only when the visitor clicks Hide (HIR-756); a Show / Hide click
  // is kept while the list stays on screen.
  const sectioned = !pinned && sort === "newest";
  const sections = useMemo(() => (sectioned ? splitByAge(ordered) : []), [sectioned, ordered]);
  // This visitor's archived jobs on pages not loaded yet (HIR-1071): the button leaves them
  // out, as the count and the foot do, so "Load 5 more" never offers a job that will not
  // appear. Until the server has said which archived jobs these filters cover, none are known.
  const aheadIds = useMemo(() => {
    const loaded = new Set(page.jobs.map((j) => j.id));
    return new Set(archivedIn.filter((id) => hidden.has(id) && !loaded.has(id)));
  }, [archivedIn, hidden, page.jobs]);
  const archivedAhead = aheadIds.size;
  // A section's count shows only once all its jobs are loaded (HIR-885): before that it
  // would count the first page, "This week · 20 jobs" over a week of 60. Archived jobs not
  // loaded yet never show, so with only those left the list is complete (HIR-1071).
  const reach = pageReach(page.total, page.repeats);   // see fetchMore (HIR-1162)
  const allIn = page.jobs.length + archivedAhead >= reach;
  const whole = useMemo(() => (sectioned ? completeSections(page.jobs, allIn) : new Set()),
    [sectioned, page.jobs, allIn]);
  const sectionCount = (x) => (whole.has(x.key) ? <span className="age-count">· {jobCount(x.jobs.length)}</span> : null);
  const [olderPick, setOlderPick] = useState(null);
  const olderOpen = olderPick ?? OLDER_STARTS_OPEN;
  const olderHidden = sectioned && !olderOpen && sections.some((x) => x.key === "older");
  const listed = sectioned ? sections.flatMap((x) => (x.key === "older" && !olderOpen ? [] : x.jobs)) : ordered;
  const rows = pinned ? savedRows : byMatch ? listed.slice(0, shown) : listed;
  // Newest pages from the server, so a folded Older stops the paging: what it would load
  // lands under the fold. Show opens it and "Load more" comes back.
  const left = byMatch ? listed.length - rows.length
    : olderHidden ? 0 : pageLeft(page.total, page.jobs.length, archivedAhead, page.repeats);
  // A click adds exactly the number on the button (HIR-1071). The server pages by its own
  // count, archived jobs included, so each request also covers the archived jobs known to be
  // ahead (at least a page, at most what one request carries): a long run of them costs one
  // request, not one per job. The answer is kept up to the last job the button promised, and
  // the next offset starts after it. Archived since the server answered, a job can still leave
  // the answer short: the list then asks again from where it ended, until the number is
  // reached or the server has no more. Offsets stay the server's raw count.
  //
  // A job that arrived above the loaded rows since the first page pushes every later job one
  // place down (HIR-1162): the next page then starts with a job already listed. It is skipped,
  // not added twice, and still counted in the server's offset (`page.nextOffset`, which runs ahead
  // of the rows by every repeat skipped). If that earlier job later closes before the next
  // "Load more" (HIR-1247), the server list shifts back up, so each Load more starts with an
  // overlap of `page.repeats` (sized into `limit` so still-present repeats cost no extra request)
  // and recomputes `repeats` from `nextOffset - have.size`. The job that caused a still-present
  // repeat sits above the rows, out of "Load more"'s reach until the list is loaded afresh, so
  // what the list can still load and the foot's "Showing X of Y" leave one job out per repeat
  // (`reach`). The heading keeps the server's total: it and the city numbers beside it are one
  // answer and must add up (HIR-663).
  const fetchMore = async (asked) => {
    // Track the next server offset under our own key (`nextOffset`): `/api/jobs` echoes the
    // request's start `offset` (`0` on the first page), not where the next page begins.
    let cursor = startLoadMore({
      nextOffset: page.nextOffset,
      loadedCount: page.jobs.length,
      repeats: page.repeats || 0,
      need: Math.min(PAGE, left),
    });
    const have = new Set(page.jobs.map((j) => j.id));
    const ahead = new Set(aheadIds);
    const got = [];
    let r;
    do {
      const limit = requestLimit({
        need: cursor.need,
        aheadCount: ahead.size,
        skipLeft: cursor.skipLeft,
        pageSize: PAGE,
        maxLimit: FIT_MAX,
      });
      r = await withRetry(() => api.jobs(ask, { sort, limit, offset: cursor.offset }));
      if (generation.current !== asked) return null;
      cursor = consumePageSlice({
        jobs: r.jobs,
        total: r.total,
        need: cursor.need,
        offset: cursor.offset,
        skipLeft: cursor.skipLeft,
        have,
        hidden,
        ahead,
        got,
      });
    } while (!cursor.done);
    return { ...r, nextOffset: cursor.offset, repeats: cursor.repeats, jobs: got };
  };
  // Keyboard focus through "Load more" (HIR-1162): the last page removes the button, and
  // focus fell to the page, where the next Enter opened the job at the j/k cursor. When the
  // click came from the foot (the button, or the failure's "Try again"), focus goes, once the
  // page is in, to the first job it added, else to the foot; with more to load, back to the
  // button if it was lost. Focus the visitor moved elsewhere meanwhile is left alone.
  const moreButton = useRef(null);
  const foot = useRef(null);
  const focusAfterMore = useRef(null);   // the row ids before the click, while focus is owed
  const noteFocus = () => {
    focusAfterMore.current = foot.current?.contains(document.activeElement) ? new Set(rows.map((j) => j.id)) : null;
  };
  const more = byMatch
    ? () => { noteFocus(); setShown((n) => n + PAGE); }
    : () => {
      if (fetchingMore.current) return;
      noteFocus();
      fetchingMore.current = true;
      setMoreBusy(true);
      // The failure line stays until the answer (HIR-1162 review): hiding it at the click
      // unmounted the focused "Try again", focus fell to the page, and the next Enter opened
      // the job at the j/k cursor.
      const asked = generation.current;
      // An answer from an older search is dropped whole (HIR-852): not added, and not
      // allowed to free a button the newer search already owns.
      const settle = () => { if (generation.current !== asked) return; fetchingMore.current = false; setMoreBusy(false); };
      fetchMore(asked)
        .then((r) => {
          if (generation.current === asked) { setMoreFailed(false); if (r) setPage((p) => ({ ...r, jobs: [...p.jobs, ...r.jobs] })); }
          settle();
        },
          () => { if (generation.current === asked) setMoreFailed(true); settle(); });
    };

  useLayoutEffect(() => {
    const before = focusAfterMore.current;
    if (!before || (moreBusy && !byMatch)) return;
    focusAfterMore.current = null;
    const now = document.activeElement;
    if (now && now !== document.body && document.contains(now)) return;
    if (moreButton.current) { moreButton.current.focus(); return; }
    const added = rows.find((j) => !before.has(j.id));
    const el = added && body.current?.querySelector(`[data-job="${added.id}"]`);
    (el || foot.current)?.focus();
  });

  // A sort or filter change moves the pane to the first job of the new list (HIR-625): the
  // last click is forgotten and the address drops the job it named. City, family and
  // compare mode are left out of the key: the address owns those, and a new address brings
  // its own job (or none), so landing on /berlin/jobs/42 keeps job 42.
  const { cities: _c, compare: _m, families: _f, ...own } = filters;
  const viewKey = JSON.stringify([own, sort, pinView]);
  const lastView = useRef(viewKey);
  useEffect(() => {
    if (lastView.current === viewKey) return;
    lastView.current = viewKey;
    setPicked(null);
    setHeld(null);
    if (openId) onClose?.();
  }, [viewKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // A job held in the pane after its own Archive button stays there, out of the rows, until
  // it is restored (it is a row again) or another job is opened.
  const holding = held && !rows.some((j) => j.id === held.job.id) ? held.job : null;
  const rowIds = new Set(rows.map((j) => j.id));
  // An address names a job that is not among the rows (HIR-853): an older one, one past the
  // first page, one this visitor archived, one outside their filters. A shared or bookmarked
  // link must open that job, not the first row under its number, so the pane asks the
  // server for it once the list has answered (a job already fetched but not on screen, in a
  // folded Older or past Best match's first page, needs no request). While it comes the
  // pane stays empty. When the server does not have it, the pane falls back to the first
  // row as before (HIR-625) and the address is corrected to that job, in place, so the back
  // button does not return to the dead link. A failed request is treated the same way:
  // the pane never shows one job under another job's address.
  const listAnswered = pinned ? pinReady || pinDown : !loading && (page !== EMPTY_PAGE || failed);
  const offList = openId !== null && openId !== undefined && !rowIds.has(openId) && !(holding && holding.id === openId);
  const fromPage = offList ? page.jobs.find((j) => j.id === openId) || null : null;
  const wantId = offList && !fromPage && listAnswered ? openId : null;
  const [addressJob, setAddressJob] = useState(null);   // { id, job }; job null: the server has none
  useEffect(() => {
    if (wantId === null) return undefined;
    let live = true;
    const answer = (job) => { if (live) setAddressJob({ id: wantId, job }); };
    withRetry(() => api.jobsByIds([wantId])).then((r) => answer((r.jobs || []).find((j) => j.id === wantId) || null), () => answer(null));
    return () => { live = false; };
  }, [wantId, refreshKey]);
  const fetched = wantId !== null && addressJob?.id === wantId ? addressJob : null;
  const addressHit = fromPage || fetched?.job || null;
  const asking = wantId !== null && !fetched;
  const notFound = Boolean(fetched && !fetched.job);
  const shownId = holding ? holding.id : addressHit ? addressHit.id : asking ? null
    : paneJobId(rows, notFound ? null : openId, picked);
  const shownJob = holding || addressHit || rows.find((j) => j.id === shownId) || null;
  // The address says what the pane shows: a job the server does not have is replaced by
  // the one shown in its place (or by none, on an empty list).
  useEffect(() => {
    if (!notFound) return;
    const replace = onReplace || ((id) => (id === null ? onClose?.() : onOpen?.(id)));
    replace(shownId);
  }, [notFound, shownId]); // eslint-disable-line react-hooks/exhaustive-deps
  const open = (id) => { leaveList(); setHeld(null); setPicked(id); setCursor(id); onOpen?.(id); };
  // Archive a job, or restore one in the Archived view: it leaves the rows on screen, so
  // when it was the opened job the next row opens (the one before it at the end). Only a
  // job the address names is "opened" (HIR-1159): with none, the pane's first row is only
  // a stand-in, and archiving that row opened the next one, which on a phone swapped the
  // list for a job the visitor never tapped. The pane moves to the new first row by itself.
  const leaveRows = (id) => {
    if (shownId !== id || openId !== id) return;
    const at = rows.findIndex((j) => j.id === id);
    const next = rows[at + 1] || rows[at - 1];
    if (next) open(next.id);
    else if (openId) onClose?.();
  };
  const archiveJob = (j) => {
    leaveRows(j.id);
    const wasSaved = archive(j.id);
    setUndo({ id: j.id, wasSaved, name: `${j.company} — ${j.title}` });
  };
  const restoreJob = (j) => { leaveRows(j.id); restore(j.id); };
  const undoArchive = () => { if (undo) restore(undo.id, undo.wasSaved); setUndo(null); };
  const onArchive = archivedOn ? restoreJob : archiveJob;
  // The opened job's button (HIR-788): Archive turns into Archived and the job stays in the
  // pane; tapping Archived brings it back, with its save if archiving had taken one. In the
  // Archived view it restores the job, as the row's button does.
  const paneArchived = shownJob ? archivedIds.includes(shownJob.id) : false;
  const paneArchive = (j) => {
    if (archivedOn) { restoreJob(j); return; }
    if (archivedIds.includes(j.id)) {
      restore(j.id, held?.job.id === j.id && held.wasSaved);
      setHeld(null);
      return;
    }
    const wasSaved = archive(j.id);
    setPicked(j.id);
    setHeld({ job: j, wasSaved });
  };
  const rowFor = (j) => (
    <Row key={j.id} job={j} open={shownId === j.id} atCursor={cursor === j.id} onOpen={() => open(j.id)}
      profile={profile} taxonomy={taxonomy} demand={demand}
      onArchive={() => onArchive(j)} archived={archivedOn} closedMark={pinned} activeCities={filters.cities} />
  );

  // j / k walk the list, Enter opens the cursor's row (spec §1). Typing in a box is not
  // walking the list, so keys from inputs and selects are left alone.
  useEffect(() => {
    const onKey = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = e.target?.tagName;
      if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || e.target?.isContentEditable) return;
      if (e.key !== "j" && e.key !== "k" && e.key !== "Enter") return;
      if (!rows.length) return;
      if (e.key === "Enter") {
        // a focused row opens itself on Enter (Row's own handler), as do buttons and links
        if (cursor === null || tag === "BUTTON" || tag === "A" || e.target?.closest?.(".row")) return;
        e.preventDefault();
        open(cursor);
        return;
      }
      e.preventDefault();
      const at = rows.findIndex((j) => j.id === (cursor ?? shownId));
      const next = e.key === "j" ? Math.min(rows.length - 1, at + 1) : Math.max(0, at - 1);
      const id = rows[next].id;
      setCursor(id);
      document.querySelector(`[data-job="${id}"]`)?.scrollIntoView({ block: "nearest" });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // The cities in the filter name the list's scope in every mode — compare mode passes the
  // compared cities in (HIR-196), so there is no compare special case here.
  // The count leaves out this visitor's archived jobs in the list's set: those the account
  // named for these filters and those among the rows in hand (archived since it answered).
  const inSet = new Set([...archivedIn, ...page.jobs.map((j) => j.id)]);
  const archivedHere = archivedIds.filter((id) => inSet.has(id)).length;
  const split = useMemo(() => withoutArchived(page.city_split, filters.cities, archivedIds, archivedByCity, page.jobs),
    [page.city_split, filters.cities, archivedIds, archivedByCity, page.jobs]);
  // One total for the heading and the "Showing X of Y" foot (HIR-886): both leave them out.
  const shownTotal = Math.max(0, page.total - archivedHere);
  const line = countLine(shownTotal, ask.window, filters.cities, split, filtered);
  const scope = line.scope;
  // What a "doesn't belong here" flag records about this screen (HIR-226): read at the
  // click, so it is the state the row was showing under, not the state at first render.
  const getView = () => flagView({ filters, sort: byMatch ? MATCH : sort, saved: savedOn, market });
  // The chart's filters that are switched on, as removable chips (HIR-415): the list is
  // narrowed by them too, so the card says so. `defaults` is the page's own starting
  // filters; with none handed in, or every filter at its default, there are no chips and
  // the header is as it was.
  const chips = filterChips(filters, defaults, windows);
  const reqChip = requirementChip(filters, defaults, requirements);
  const chipFor = (c) => (
    <span key={c.key} className="chip-filter">{c.label}
      <button type="button" aria-label={`Remove the ${c.label} filter`} onClick={() => setFilters(c.reset)}><X size={12} /></button>
    </span>
  );
  const textChip = postingTextChip(filters);
  const allChips = [...chips, ...(reqChip ? [reqChip] : []), ...(textChip ? [textChip] : [])];
  // A failed load has no count (HIR-870): the empty page left behind would read "0 jobs"
  // above "Couldn't load the jobs", a false fact about the city.
  const countText = loading ? "Loading jobs…" : failed ? "Jobs" : line.count;
  const headingNode = loading
    ? <><span className="skel skel-inline" style={{ width: 96, height: 15 }} aria-hidden="true" /><span className="sr">Loading jobs…</span></>
    : countText;
  // "13 jobs [Best match] based on your filters" (Chandler's wording, HIR-741), only while a
  // filter is on: the query row's menus, a chip, the posting text or a selected skill.
  const anyFilter = filtered || allChips.length > 0 || filters.skillIds.length > 0;
  const savedButton = (
    <button type="button" className={`pill saved-toggle${savedOn ? " on" : ""}`} aria-pressed={savedOn}
      onClick={() => setPinView((v) => (v === "saved" ? null : "saved"))} title="Only the jobs you starred. Saved jobs live in this browser; the server never sees them.">
      <Star />Saved · {savedIds.length}
    </button>
  );
  const archivedButton = (
    <button type="button" className={`pill saved-toggle archived-toggle${archivedOn ? " on" : ""}`} aria-pressed={archivedOn}
      onClick={() => setPinView((v) => (v === "archived" ? null : "archived"))} title="The jobs you archived. Restore one to put it back in your list.">
      <Archive />Archived · {archivedIds.length}
    </button>
  );
  const archivedNote = <span className="muted" style={{ fontSize: 13 }}>hidden from your list in every city · restore one to put it back</span>;
  const pinTitle = savedOn ? "Saved jobs" : "Archived jobs";
  const savedNote = <span className="muted" style={{ fontSize: 13 }}>in the current sort · a saved job that closed stays listed</span>;
  const copyButton = (
    <button type="button" className="btn" disabled={!rows.length}
      title="Puts one “company — title — link” line per saved job on the clipboard"
      onClick={() => navigator.clipboard.writeText(copyLines(rows)).then(() => { setCopied(true); /* guardrail: allow HR003: clipboard copied flash timer */ setTimeout(() => setCopied(false), 1500); }).catch(() => {})}>
      {copied ? "Copied" : "Copy as list"}
    </button>
  );
  const searchBox = (<>
    <label htmlFor="q" className="sr">Search company or title</label>
    <div className="search"><Search /><input id="q" type="search" className="inp" placeholder="Search company or title" value={q} onChange={(e) => setQ(e.target.value)} /></div>
  </>);
  const sortSelect = (
    <select id="sort" className="sel" value={sort} onChange={(e) => setSort(e.target.value)}>
      {profile && <option value={MATCH}>Best match</option>}
      {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
    </select>
  );
  const filterLine = (<>
    {chips.map(chipFor)}
    {/* with "Required only" off the list also holds jobs that only name the skill as
        nice-to-have, so the word must not claim they require it (HIR-440) */}
    {skillChips && filters.skillIds.length > 0 && <span className="muted" style={{ fontSize: 12.5 }}>{filters.requirement === "all" ? "Lists" : "Requires"}</span>}
    {/* on a city page the line beside the count holds these chips (HIR-605, HIR-627) */}
    {skillChips && filters.skillIds.map((id) => (
      <span key={id} className="chip-filter">{taxonomy[id] || id}
        <button type="button" aria-label={`Remove ${taxonomy[id] || id} from the skill filter`}
          onClick={() => setFilters((f) => ({ ...f, skillIds: f.skillIds.filter((x) => x !== id) }))}><X size={12} /></button>
      </span>
    ))}
    <AddSkillChip selected={filters.skillIds} suggestions={suggestions} taxonomy={taxonomyRows}
      aliases={aliases} onAdd={onAddSkill} requirement={filters.requirement} />
    {reqChip && chipFor(reqChip)}
    {textChip && chipFor(textChip)}
    {allChips.length + filters.skillIds.length >= 2 && (
      <button type="button" className="btn ghost clear-filters" onClick={() => setFilters(clearChips(allChips))}>Clear filters</button>
    )}
  </>);
  // A city page's Jobs tab (HIR-627, spec §0): the search box and Saved sit in the tab row
  // (`cityHead.tools`, the box the tabs leave for them; in place here until it exists), and
  // the list's own head is one row — the count with the sort beside it as one phrase
  // ("21 open jobs · Best match"), and on the right the skills line (`cityHead.fit`), the
  // filter chips and Add skill. The Saved view puts Copy as list there instead.
  const tools = <div className="list-tools">{!pinned && searchBox}{savedButton}{archivedButton}</div>;
  const cityTop = cityHead && (<>
    {cityHead.tools ? createPortal(tools, cityHead.tools) : tools}
    <div className="jobs-head city">
      <div className="l">
        <h2 id="jobs-title">{pinned ? pinTitle : headingNode}</h2>
        <label htmlFor="sort" className="sr">Sort</label>
        {sortSelect}
        {!pinned && anyFilter && <span className="based-on">based on your filters</span>}
      </div>
      <div className="r">
        {savedOn ? <>{savedNote}{copyButton}</> : archivedOn ? archivedNote : <>{cityHead.fit}{filterLine}</>}
      </div>
    </div>
  </>);
  return (
    <section className="card jobs" aria-labelledby="jobs-title">
      {cityHead ? cityTop : (
      <div className="jobs-head">
        <div className="l">
          <h2 id="jobs-title">{pinned ? pinTitle : <>{headingNode} <span>· {scope}</span></>}</h2>
          {savedButton}
          {archivedButton}
          {savedOn && savedNote}
          {archivedOn && archivedNote}
        </div>
        {/* The filter chips get a line of their own under the heading (HIR-80): three or four
            of them beside the count and the search box crowded both. */}
        {!pinned && <div className="jobs-chips">{filterLine}</div>}
        <div className="r">
          {savedOn ? copyButton : archivedOn ? null : searchBox}
          <label htmlFor="sort" className="muted" style={{ fontSize: 12.5 }}>Sort</label>
          {sortSelect}
        </div>
      </div>)}
      <div ref={body} className={`jobs-body${openId ? " has-open" : ""}`}>
        <div className="list">
          <div className="rows">
            {!pinned && loading && <JobListSkeleton />}
            {sectioned ? sections.map((x) => {
              const shownHere = x.jobs.filter((j) => rowIds.has(j.id));
              if (x.key !== "older" && !shownHere.length) return null;
              return (
                <div key={x.key} className="age-section" role="group" aria-label={x.label}>
                  {x.key === "older" ? (
                    <button type="button" className="age-head older" aria-expanded={olderOpen}
                      onClick={() => setOlderPick(!olderOpen)}>
                      <span>{x.label} {sectionCount(x)}</span>
                      <span className="age-toggle">{olderOpen ? "Hide ▴" : "Show ▾"}</span>
                    </button>
                  ) : (
                    <div className="age-head"><span>{x.label} {sectionCount(x)}</span></div>
                  )}
                  {shownHere.map(rowFor)}
                </div>
              );
            }) : rows.map(rowFor)}
            {pinned && pinDown && (
              <div className="empty" role="alert">
                {savedOn ? "Couldn't load your saved jobs." : "Couldn't load your archived jobs."}{" "}
                <button type="button" className="link" onClick={retryPin}>Try again</button>
              </div>
            )}
            {pinned && !pinDown && !pinReady && !rows.length && <div className="empty">{savedOn ? "Loading your saved jobs…" : "Loading your archived jobs…"}</div>}
            {savedOn && !rows.length && pinReady && <div className="empty">Nothing saved yet. Star a job to keep it here.</div>}
            {archivedOn && !rows.length && pinReady && <div className="empty">Nothing archived. Archive a job to clear it out of your list.</div>}
            {!pinned && failed && (
              <div className="empty" role="alert">
                Couldn&apos;t load the jobs.{" "}
                <button type="button" className="link" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
              </div>
            )}
            {/* Only when no job is in hand at all (HIR-791): a folded Older still lists its jobs
                under its own header, so "No jobs match" there would contradict the count. */}
            {!pinned && !loading && !failed && !ordered.length && !(left > 0) && <div className="empty">{emptyMessage(filters.text, emptyHints(ask, chips.length + (reqChip ? 1 : 0)))}</div>}
          </div>
          <div className="jobs-foot" ref={foot} tabIndex={-1}>
            {!pinned && moreFailed && left > 0 && (
              <span role="alert">
                Couldn&apos;t load more jobs.{" "}
                <button type="button" className="link" onClick={more} aria-disabled={moreBusy}>Try again</button>
              </span>
            )}
            {/* Busy is aria-disabled, not disabled (HIR-1070): a button that disables itself
                drops keyboard focus to the page, and the next Enter then opens the job at the
                j/k cursor. The one-request-at-a-time guard inside more() stops the double click. */}
            {!pinned && left > 0 && <button type="button" className="btn" ref={moreButton} onClick={more} aria-disabled={moreBusy && !byMatch}>Load {Math.min(PAGE, left)} more</button>}
            {/* No count for a list that is loading or failed to load (HIR-1162): the empty page
                left behind read "Showing 0 of 0" under "Couldn't load the jobs". */}
            {pinned ? !pinDown && <span>{`Showing all ${rows.length} ${savedOn ? "saved" : "archived"}`}</span>
              : !sectioned && !byMatch && !loading && !failed ? <span>{`Showing ${rows.length} of ${Math.max(0, reach - archivedHere)}`}</span> : null}
            {!pinned && matchCapped && <span className="dim">{`Best match covers the ${FIT_MAX} newest jobs.`}</span>}
          </div>
        </div>
        <JobPane job={phone && !openId ? null : shownJob} listLoading={!pinned && loading && !shownJob} profile={profile} taxonomy={taxonomy} demand={demand} onOpenPage={onOpenPage}
          saved={shownJob ? savedIds.includes(shownJob.id) : false} onSave={() => shownJob && toggleSaved(shownJob.id)}
          archived={paneArchived} onArchive={shownJob ? () => paneArchive(shownJob) : null}
          onAddToProfile={onAddToProfile} onRemoveFromProfile={onRemoveFromProfile} onOpenProfile={onOpenProfile} getView={getView} onBack={openId ? onClose : null} refreshKey={refreshKey} activeCities={filters.cities} />
      </div>
      {undo && (
        <div className="undo-bar" role="status">
          <span>Archived {undo.name}.</span>
          <button type="button" className="link" onClick={undoArchive}>Undo</button>
          <button type="button" className="x" aria-label="Dismiss" onClick={() => setUndo(null)}><X size={14} /></button>
        </div>
      )}
    </section>
  );
}

// The job in the pane: the address, else the last click, else the first row. Each only
// while it is in the list, so the pane is never blank while the list has rows (HIR-625).
// What the empty list says. With words in the posting-text search it names them as the
// likely cause (HIR-67, back with the box in HIR-189): every word has to be in the posting.
// Otherwise it suggests only what the visitor can change from where they are (HIR-664):
// `window` is true only where a time-window control is on screen (not a city's Jobs tab),
// and the skill filter, the search box and the other filter chips are named only when set.
// What the empty list may suggest, from the filters actually on (HIR-664). The time
// window is offered whenever it can still be widened: since HIR-671 its control sits in
// the query row's "More" menu, which is drawn on every page that shows this list.
export function emptyHints(filters, otherChips = 0) {
  return { window: (filters.window || "open") !== "all", skills: (filters.skillIds || []).length > 0,
    query: filters.query || "", others: otherChips > 0 };
}

export function emptyMessage(text = "", { window = false, skills = false, query = "", others = false } = {}) {
  // Only the words the search really used (HIR-1060): "&" alone filters nothing, so the
  // empty list must not blame it.
  const words = searchedWords(text);
  if (!words.length) {
    const tries = [
      (query || "").trim() && "change the company-or-title search",
      skills && "clear the skill filter",
      others && "remove a filter chip",
      window && "widen the time window",
    ].filter(Boolean);
    if (!tries.length) return "No jobs match.";
    const said = tries.length > 1 ? `${tries.slice(0, -1).join(", ")} or ${tries.at(-1)}` : tries[0];
    return `No jobs match. ${said[0].toUpperCase()}${said.slice(1)}.`;
  }
  return `No posting contains ${words.length > 1 ? "all of those words" : "that word"}. Every word you type has to appear somewhere in the posting.`;
}

// The phone layout, where the opened job replaces the list: the same width as the
// stylesheet's "two screens" rule (styles.css, max-width 720px).
export const PHONE = "(max-width: 720px)";
const onPhone = () => Boolean(globalThis.window?.matchMedia?.(PHONE).matches);

export function paneJobId(rows, openId, picked) {
  const inRows = (id) => id !== null && id !== undefined && rows.some((j) => j.id === id);
  return inRows(openId) ? openId : inRows(picked) ? picked : rows[0]?.id ?? null;
}

// What the list shows under Best match: every job in the list, in the spec's order
// (profile.js orderByMatch): match descending, ties newest, the jobs with no pill last. A
// posting the model has not read yet has no pill, so it sits at the end with its "not read
// yet" mark rather than being left out (spec §8a). The 30-day age rule of HIR-391 went with
// the window in the label (spec §8a), and the rule that left out a job not seen listed for a
// week (HIR-569) went with HIR-788: the list hides no job as closed. One list across all
// ages, no age sections (HIR-662): ties go newest first. `recent` is how many jobs were ranked.
export function bestMatchList(profile, jobs, demand = null) {
  return { ranked: orderByMatch(profile, jobs, demand), recent: jobs.length };
}

// The match pill (spec §2, HIR-738): a tiny ring filled in near-black to the share of
// required skills covered, the opened job's ring in miniature, with "NN% match" beside it,
// or "Low match" in quiet grey under LOW_MATCH (HIR-626). No fill colour: the ring does the
// ranking. Always a percentage, never a "1/3" count. Null — no pill at all — when nothing
// is covered, the job lists no required skills, there is no profile, or the posting is not
// read yet. There is never a 0% pill. `share` is what the ring fills to; `low` greys the words.
export function matchPill(cov, job = null) {
  if (job && notRead(job)) return null;
  const key = matchShare(cov);
  if (key === null) return null;
  const pct = matchPct(key);
  return pct === null ? { text: "Low match", share: key, low: true } : { text: `${pct}% match`, share: key, low: false };
}

// The pill's ring: an 18-unit square, a track of radius 7 and an arc from the top,
// clockwise, the same drawing as the opened job's ring (MatchRing) at row size.
const MINI_R = 7;
const MINI_C = 2 * Math.PI * MINI_R;
function MiniRing({ share }) {
  const arc = Math.max(0, Math.min(1, share)) * MINI_C;
  return (
    <svg className="mini-ring" width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" focusable="false">
      <circle className="track" cx="9" cy="9" r={MINI_R} />
      {arc > 0 && <circle className="arc" cx="9" cy="9" r={MINI_R} strokeDasharray={`${arc.toFixed(1)} ${MINI_C.toFixed(1)}`} transform="rotate(-90 9 9)" />}
    </svg>
  );
}

// The missing requirements as words. A group of alternatives is one requirement, so it is
// named as one: "Python, Rust, Go or Java" (HIR-251). Requirements stay comma-separated, so
// a group is set off in parentheses when more than one requirement is listed.
export function missingNames(missing, taxonomy) {
  const name = (id) => taxonomy[id] || id;
  const unit = (u) => {
    if (!Array.isArray(u)) return name(u);
    const names = u.map(name);
    const words = `${names.slice(0, -1).join(", ")} or ${names[names.length - 1]}`;
    return missing.length > 1 ? `(${words})` : words;
  };
  return missing.map(unit).join(", ");
}


// The pill's tooltip: the required skills the profile lacks, most-asked-for first, so the
// first name in the list is the one worth learning next. "A full match" is only ever said
// of a job that listed a normal number of asks; covering both asks of a two-ask posting is
// not a match, it is a posting we know little about.
export function fitTitle(cov, taxonomy) {
  const head = `You cover ${cov.covered} of ${cov.total} required skills`;
  if (cov.missing.length) return `${head}. Missing, most asked for first: ${missingNames(cov.missing, taxonomy)}`;
  if (cov.thin) return `${head} — the posting lists only a few`;
  return `${head} — a full match`;
}

// A job posted for several cities (HIR-289) shows its first one and how many more; the
// tooltip names them all. Older API responses carry only `city`.
export function placeLabel(j) {
  const places = j.places && j.places.length ? j.places : (j.city ? [j.city] : []);
  if (!places.length) return { text: "—", title: undefined };
  return { text: places.length > 1 ? `${places[0]} +${places.length - 1}` : places[0], title: places.join(", ") };
}

// One list row (spec §2): the title (New pill first, two lines at most), company · age
// with the match pill at the end of that line, and one line of the job's summary, the
// same text the opened job leads with. A job not summarised yet has no third line and no
// placeholder. No tags: seniority, work mode and German are in the opened job's fact
// boxes, where "Not specified" sits under a heading. A US job whose posting states pay
// shows it between company and age, as the Salary box words it (HIR-695); no pay, or an
// EU job, shows nothing there. "Not read yet" follows the age, and "Closed" too, but only
// where `closedMark` asks for it: the Saved and Archived views. The main list says nothing
// about a job that may have closed (HIR-788).
// On a narrow line only the company name shortens ("…"); pay, age and the pill stay whole.
// The row carries an Archive button (Restore in the Archived view, HIR-740) in its top right
// corner; the title stops short of it.
export function Row({ job: j, open, atCursor = false, onOpen, profile, taxonomy, demand, onArchive = null, archived = false, closedMark = true, activeCities = [] }) {
  const cov = profile ? fit(profile, j, demand) : null;
  const pill = matchPill(cov, j);
  const extra = [closedMark && j.status && j.status !== "open" ? cap(j.status) : null, notRead(j) ? NOT_READ : null].filter(Boolean);
  const pay = rowSalary(j, activeCities);
  const hasBandPay = Boolean(pay && activePayBands(j?.pay_bands, activeCities).length > 0);
  const payTitle = rowSalaryTitle(j, activeCities);
  const tail = hasBandPay
    ? [timeAgo(j.first_seen), ...extra].filter(Boolean)
    : [pay, timeAgo(j.first_seen), ...extra].filter(Boolean);
  const summary = (j.summary || "").trim();
  return (
    <div className={`row${open ? " open" : ""}${atCursor ? " cursor" : ""}${onArchive ? " can-archive" : ""}`} data-job={j.id} onClick={onOpen} role="button" tabIndex={0} aria-pressed={open}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpen(); } }}>
      {onArchive && (
        <button type="button" className="row-archive" aria-label={`${archived ? "Restore" : "Archive"} ${j.company} — ${j.title}`}
          title={archived ? "Put this job back in your list" : "Hide this job from your list"}
          onClick={(e) => { e.stopPropagation(); onArchive(); }} onKeyDown={(e) => e.stopPropagation()}>
          <Archive size={13} />{archived ? "Restore" : "Archive"}
        </button>
      )}
      <span className="ti">
        {isNew(j.first_seen) && <span className="new-tag" title="Arrived on the board in the last 24 hours">New</span>}{j.title}
      </span>
      <span className="by">
        <span className="by-text">
          <span className="by-co">{j.company}</span>
          {hasBandPay && <span className="by-pay" title={payTitle}>{` · ${pay}`}</span>}
          {tail.length > 0 && <span className="by-rest">{tail.map((x) => ` · ${x}`).join("")}</span>}
        </span>
        {pill && <span className={`fit${pill.low ? " low" : ""}`} title={fitTitle(cov, taxonomy)}><MiniRing share={pill.share} />{pill.text}</span>}
      </span>
      {summary && <span className="sum">{summary}</span>}
    </div>
  );
}

// The pane beside the list: fetches the opened job's detail and draws it with `Detail`.
// A failed request (the API was briefly down and answered 502, HIR-542) must not leave
// the pane on "Loading…" for good: the failure is kept so the pane can say so and offer a
// retry that asks the server again (HIR-851). `onBack` is the phone's way back to the
// list; null on a wide screen.
// Single shape-matching skeletons (HIR-1294): reserve the list and detail footprint while
// loading so filter switches never collapse and jump surrounding content.
const ROW_SKELS = [78, 66, 84, 72, 62, 76];
function JobListSkeleton() {
  return (
    <div className="list-skel" role="status" aria-busy="true">
      <span className="sr">Loading jobs…</span>
      {ROW_SKELS.map((w, i) => (
        <div key={i} className="row-skel" aria-hidden="true">
          <span className="skel" style={{ height: 15, width: `${w}%` }} />
          <div className="row-skel-meta">
            <span className="skel" style={{ height: 12, width: "44%" }} />
            <span className="skel" style={{ height: 12, width: 52 }} />
          </div>
          <span className="skel" style={{ height: 12, width: "90%" }} />
        </div>
      ))}
    </div>
  );
}

function DetailBodySkeleton() {
  return (
    <>
      <span className="sr" role="status">Loading…</span>
      <div className="facts" aria-hidden="true">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="fact">
            <span className="skel" style={{ height: 10, width: "52%" }} />
            <span className="skel" style={{ height: 15, width: "74%", marginTop: 6 }} />
          </div>
        ))}
      </div>
      <div className="detail-skel-lines" aria-hidden="true">
        <span className="skel" style={{ height: 14, width: "96%" }} />
        <span className="skel" style={{ height: 14, width: "84%" }} />
      </div>
      <div className="sec skills" aria-hidden="true">
        <span className="skel" style={{ height: 11, width: 68 }} />
        <div className="chips">
          {[76, 62, 84, 92, 68].map((w, i) => (
            <span key={i} className="skel" style={{ height: 30, width: w, borderRadius: 15 }} />
          ))}
        </div>
      </div>
    </>
  );
}

function DetailSkeleton() {
  return (
    <div className="detail" aria-busy="true">
      <div className="pane-head" aria-hidden="true">
        <div className="match-box">
          <span className="skel skel-round" style={{ width: 96, height: 96 }} />
        </div>
        <div className="pane-title" style={{ gap: 8 }}>
          <span className="skel" style={{ height: 12, width: "42%" }} />
          <span className="skel" style={{ height: 24, width: "78%" }} />
          <div className="pane-acts" style={{ marginTop: 4 }}>
            <span className="skel" style={{ height: 40, width: 92, borderRadius: 6 }} />
            <span className="skel" style={{ height: 40, width: 76, borderRadius: 6 }} />
          </div>
        </div>
      </div>
      <DetailBodySkeleton />
    </div>
  );
}

export function JobPane({ job, listLoading = false, profile, taxonomy, demand, onOpenPage, saved, onSave, archived = false, onArchive = null, onAddToProfile, onRemoveFromProfile, onOpenProfile, getView, onBack, refreshKey, activeCities = [] }) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);     // "Try again" bumps it, so the request is sent again
  const id = job?.id ?? null;
  useEffect(() => {
    setD(null); setFailed(false);
    if (id === null) return;
    let live = true;
    const done = startTiming("job.open");
    api.job(id).then((r) => { if (live) { setD(r); done(); } }, () => { if (live) { setFailed(true); done(false); } });
    return () => { live = false; };
  }, [id, refreshKey, attempt]);
  const flag = useFlag(id, job?.flagged, getView);
  const cov = profile && job ? fit(profile, job, demand) : null;
  return (
    <aside className="pane" aria-label="The opened job">
      {onBack && <button type="button" className="btn ghost pane-back" onClick={onBack}>← Back to the list</button>}
      {/* Keyed on the job, so a newly opened job starts with its description, its extra
          nice-to-haves and any skill quote closed (HIR-628). */}
      {job ? <Detail key={job.id} job={job} d={d} failed={failed} onRetry={() => setAttempt((n) => n + 1)} profile={profile} taxonomy={taxonomy}
        cov={cov} onOpenPage={onOpenPage} saved={saved} onSave={onSave} archived={archived} onArchive={onArchive}
        onAddToProfile={onAddToProfile} onRemoveFromProfile={onRemoveFromProfile} onOpenProfile={onOpenProfile} flag={flag} activeCities={activeCities} />
        : listLoading ? <DetailSkeleton /> : null}
    </aside>
  );
}

// How many nice-to-have skills show before "+N more".
const NICE_SHOWN = 6;
// How many paragraphs of the posting show before "Read more".
const PARAS_SHOWN = 2;
// The posting as paragraphs: blank-line separated, blank ones dropped.
export const paragraphs = (text) => (text || "").split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);

// The opened job (spec §3–5). Also rendered by the job's own page, which passes no
// onOpenPage: it is already the page, so the "Saved copy" link is not repeated there.
// Nothing here tells the visitor what they lack (Chandler's rule: copy never goes
// negative); a hard ask is a plain fact in its box.
export function Detail({ job, d, failed, onRetry, profile, taxonomy, cov, onOpenPage, saved = false, onSave, archived = false, onArchive = null, onAddToProfile, onRemoveFromProfile, onOpenProfile, flag = null, activeCities = [] }) {
  const [quote, setQuote] = useState(null);
  const [allNice, setAllNice] = useState(false);
  const [allText, setAllText] = useState(false);
  const name = `${job.company} — ${job.title}`;
  const url = jobUrl(d || job);
  const host = applyHost(url);
  const head = (
    <div className="pane-head">
      {profile ? <MatchBox cov={cov} job={d || job} /> : <NoProfileBox job={d || job} onOpenProfile={onOpenProfile} />}
      <div className="pane-title">
        <span className="pane-lede">
          {isNew(job.first_seen) && <span className="new-tag" title="Arrived on the board in the last 24 hours">New</span>}
          {job.company} · <span title={placeLabel(job).title}>{placeLabel(job).text}</span> · {timeAgo(job.first_seen)}
        </span>
        {(d?.status || job?.status) === "closed" && (
          <p className="closed-notice" role="status">This job is no longer listed by the employer.</p>
        )}
        <h2 id="job-title">{job.title}</h2>
      </div>
      <div className="pane-acts">
        {url && (
          <a className="btn apply" href={url} target="_blank" rel="noopener"
            title={host ? `Apply on ${host}` : undefined}
            aria-label={host ? `Apply on ${host}` : undefined}>Apply ↗</a>
        )}
        {onSave && (
          <button type="button" className={`btn save${saved ? " on" : ""}`} aria-pressed={saved}
            aria-label={saved ? `Remove ${name} from saved` : `Save ${name}`}
            title={saved ? "Saved — click to remove" : "Save this job (stays in this browser)"} onClick={onSave}>
            <Star /><SaveWord saved={saved} />
          </button>
        )}
        {onArchive && (
          <button type="button" className={`btn save archive${archived ? " on" : ""}`} aria-pressed={archived}
            aria-label={archived ? `Put ${name} back in your list` : `Archive ${name}`}
            title={archived ? "Archived — click to put it back in your list" : "Hide this job from your list in every city"} onClick={onArchive}>
            <Archive /><SaveWord saved={archived} words={["Archive", "Archived"]} />
          </button>
        )}
        {flag && <FlagToggle flag={flag} name={name} />}
        {host && <span className="apply-host">Opens on {host}</span>}
      </div>
    </div>
  );
  if (failed) {
    return (
      <div className="detail">{head}
        <span className="dim">Couldn't load this job. </span>
        <button type="button" className="link" onClick={(e) => { e.stopPropagation(); onRetry?.(); }}>Try again</button>
      </div>
    );
  }
  if (!d) return <div className="detail" aria-busy="true">{head}<DetailBodySkeleton /></div>;
  if (notRead(d)) {
    return (
      <div className="detail">{head}
        {flag && <FlagNote flag={flag} id={`flag-note-${d.id}`} />}
        <div className="cover unread"><b>Not read yet.</b> {UNREAD_TITLE}</div>
        <Posting d={d} all={allText} onAll={setAllText} />
        <DetailMeta d={d} onOpenPage={onOpenPage} />
      </div>
    );
  }
  const f = d.facts;
  const have = haveSkills(profile); // its own skills and those they fall under (HIR-660)
  const { groups } = skillSides(d);
  // Required leads, exactly as the posting asks it: a group of alternatives is one item
  // ("Go, Python or TypeScript"), as the match counts it (HIR-603). The rest is nice to
  // have, ticked where the visitor has it.
  const required = d.skills.filter((s) => s.requirement === "required");
  const byId = new Map(d.skills.map((s) => [s.skill_id, s]));
  const lead = [];
  const placed = new Set();
  for (const s of required) {
    if (placed.has(s.skill_id)) continue;
    const g = groups.find((ids) => ids.includes(s.skill_id));
    const members = g ? g.map((id) => byId.get(id)).filter(Boolean) : [s];
    members.forEach((m) => placed.add(m.skill_id));
    lead.push(members);
  }
  const nice = d.skills.filter((s) => s.requirement !== "required").map((s) => [s]);
  // "German a plus" is a nice-to-have like any other, ticked when the profile has German
  // (spec §4). Not a taxonomy skill, so it is a chip of its own and never added to the profile.
  const germanPlus = !isUS(d, activeCities) && d.german === "nice_to_have";
  const niceShown = allNice ? nice : nice.slice(0, NICE_SHOWN);
  const chip = (ms) => {
    // A group of alternatives is one requirement, but its members are shown one by one in
    // a labelled box, so a long group stays readable (HIR-603 follow-up: an eight-way group
    // on Lyceum's posting ran together as one unreadable pill).
    if (ms.length > 1) {
      const had = Boolean(profile) && ms.some((m) => have.has(m.skill_id));
      return (
        <span key={ms.map((m) => m.skill_id).join("|")} className={`chip-group${had ? " met" : ""}`}
          title="Any one of these meets the ask">
          <span className="chip-group-label">{had && <span className="tick">✓ </span>}Any one of</span>
          {ms.map((m) => one(m))}
        </span>
      );
    }
    return one(ms[0]);
  };
  // One skill: plum with a tick when it is in the profile, white with a trailing "+" when it
  // is not, plain white with no profile. With a profile a tap only adds or removes the skill
  // (HIR-784); with none it shows the posting's own words for the skill.
  const one = (m) => {
    const had = Boolean(profile) && have.has(m.skill_id);
    const on = quote?.skill_id === m.skill_id;
    const addable = Boolean(profile) && !had && Boolean(onAddToProfile);
    const removable = had && Boolean(onRemoveFromProfile);
    const gives = removable ? skillsGiving(profile, m.skill_id).filter((s) => s !== m.skill_id) : [];
    const title = addable ? `Add ${m.display} to your profile`
      : removable ? `Remove ${[m.display, ...gives.map((s) => taxonomy?.[s] || s)].join(", ")} from your profile`
      : "Show the quote";
    return (
      <button key={m.skill_id} type="button" className={`chip${had ? " have" : ""}${on ? " on" : ""}`}
        title={title}
        onClick={() => (addable ? onAddToProfile(m.skill_id) : removable ? onRemoveFromProfile(m.skill_id) : setQuote(on ? null : m))}>
        {had && <span className="tick">✓</span>}{m.display}{addable && <span className="plus">+</span>}
      </button>
    );
  };
  const bandGroups = groupPayBands(activePayBands(d.pay_bands, activeCities));
  const detailBands = (!isUS(d, activeCities) || bandGroups.length > 1) ? bandGroups : [];
  return (
    <div className="detail">
      {head}
      {flag && <FlagNote flag={flag} id={`flag-note-${d.id}`} />}
      <div className="facts">
        {factBoxes(d, profile, activeCities).map((b) => (
          <div key={b.label} className={`fact${b.warn ? " warn" : ""}`}>
            <span className="k">{b.label}</span>
            <span className={`v${b.value === NOT_SPECIFIED ? " none" : ""}`}>{b.value}</span>
            {b.sub && <span className="s">{b.sub}</span>}
            {b.you && <span className="you">{b.you}</span>}
          </div>
        ))}
      </div>
      {detailBands.length > 0 && (
        <div className="pay-bands" aria-label="Salary bands by location">
          {detailBands.map((g) => (
            <span key={g.key}><strong>{g.zone_label ? `${g.zone_label} (${g.places.join(", ")})` : g.places.join(", ")}:</strong> {g.text}</span>
          ))}
        </div>
      )}
      {f?.summary && <p className="summary">{f.summary}</p>}
      {f?.duties?.length > 0 && (
        <div className="sec">
          <h4>What you'll do</h4>
          <ul className="duties">{f.duties.slice(0, 3).map((x) => <li key={x}>{x}</li>)}</ul>
        </div>
      )}
      {(d.skills.length > 0 || germanPlus) && (
        <div className="sec skills">
          {lead.length > 0 && (<>
            <h4>Required</h4>
            <div className="chips">{lead.map(chip)}</div>
          </>)}
          {(nice.length > 0 || germanPlus) && (<>
            <h4>Nice to have</h4>
            <div className="chips">
              {niceShown.map(chip)}
              {germanPlus && (
                <span className={`chip${speaksGerman(profile) ? " have" : ""}`} title="The posting says German is a plus">
                  {speaksGerman(profile) && <span className="tick">✓</span>}German
                </span>
              )}
              {nice.length > NICE_SHOWN && (
                <button type="button" className="link more" onClick={() => setAllNice((v) => !v)}>
                  {allNice ? "Show less" : `+${nice.length - NICE_SHOWN} more`}
                </button>
              )}
            </div>
          </>)}
          {!profile && (
            <div className="invite">
              <span>Have these skills? Add your profile and every job gets a match score.</span>
              <button type="button" className="btn add-profile" onClick={() => onOpenProfile?.()}>Add your profile</button>
            </div>
          )}
        </div>
      )}
      {quote && (
        <div className="quote" role="note">
          <span className="k">{quote.display} · {quote.requirement === "required" ? "required" : "nice to have"} · quote from posting</span>
          <span>“{quote.raw_text}”</span>
        </div>
      )}
      {d.too_short && (
        <div className="cover">Only a fragment of this posting was stored (a cut-off screenshot or a teaser), so it is <b>left out of the chart</b>. Add the full posting via a link or pasted text to replace it.</div>
      )}
      {d.legacy && (
        <div className="cover">Imported from the old project with the old extractor's skills and no posting text, so it is <b>left out of the chart</b> and never re-extracted. Add the posting via a link or screenshot to replace it.</div>
      )}
      <Posting d={d} all={allText} onAll={setAllText} />
      <DetailMeta d={d} onOpenPage={onOpenPage} />
    </div>
  );
}

// "Save" or "Saved" in a box as wide as "Saved" (HIR-783): both words are laid in the same
// grid cell and the one not shown is hidden, so tapping Save never widens the button and
// never squeezes Apply beside it. The button's aria-label already says which it is.
// Archive / Archived use it the same way (HIR-788).
function SaveWord({ saved, words = ["Save", "Saved"] }) {
  return (
    <span className="save-word">
      <span className={saved ? "off" : undefined}>{words[0]}</span>
      <span className={saved ? undefined : "off"}>{words[1]}</span>
    </span>
  );
}

// The match box (spec §3, HIR-737): a ring, the same size and place with or without a
// profile, so the header does not move when someone makes one. With a profile the
// near-black arc fills to the share of required skills covered, at every score (no red
// for low, no green for high); inside it the percentage over "MATCH", under it "N of M
// skills". First in reading order on purpose. A job with nothing to score — no required
// skills read, or not read yet — gets an empty ring: "Low" when the posting names no
// required skills (Chandler, 4 Dec: no "?%"), "…" while it waits to be read. Never a
// made-up number.
export function MatchBox({ cov, job }) {
  const unread = Boolean(job && notRead(job));
  const scored = Boolean(cov && cov.total) && !unread;
  if (!scored) {
    return (
      <div className="match-box none" aria-label={unread ? "Match: not read yet" : "Low match: the posting lists no required skills"}>
        <MatchRing share={0} big={unread ? "…" : "Low"} />
        <MatchSide line={unread ? "Not read yet" : "No required skills listed"} how={!unread} />
      </div>
    );
  }
  // The same number as the row's pill, or "Low" under LOW_MATCH (HIR-626); nothing covered
  // is low too. The arc still shows the real share, and the line under it the plain count.
  const key = matchShare(cov);
  const pct = matchPct(key);
  return (
    <div className="match-box scored" aria-label={`Match: ${cov.covered} of ${cov.total} required skills`}>
      <MatchRing share={key ?? 0} big={pct === null ? "Low" : `${pct}%`} />
      <MatchSide line={`${cov.covered} of ${cov.total} ${cov.total === 1 ? "skill" : "skills"}`} how />
    </div>
  );
}

// The match box for a visitor with no profile (spec §3, HIR-737): the same ring, greyed
// out — a fixed grey arc that is decoration, the same on every job, not a score — with "?"
// over "MATCH", the job's real count of required skills under it, and a plum "See how you
// match" button (Chandler's words). The button and the ring both open the profile drawer
// at its top. The ring is a second, mouse-only way in: the button is the one keyboard stop.
export function NoProfileBox({ job, onOpenProfile }) {
  const open = () => onOpenProfile?.();
  const unread = Boolean(job && notRead(job));
  const total = job && !unread ? fit(EMPTY, job).total : 0;
  const line = unread ? "Not read yet"
    : total ? `This job asks for ${total} ${total === 1 ? "skill" : "skills"}` : "No required skills listed";
  return (
    <div className="match-box add">
      <MatchRing blank big="?" onClick={open} />
      <MatchSide line={line} />
      <button type="button" className="btn primary match-go" onClick={open}>See how you match</button>
    </div>
  );
}

// The ring itself: a 96-unit square, a track of radius 42 and an arc drawn from the top,
// clockwise. `share` 0–1 fills it; `blank` draws the fixed grey decoration arc instead.
// "MATCH" sits inside on a wide screen and beside the ring on a phone (MatchSide); the
// stylesheet shows one of the two.
const RING_R = 42;
const RING_C = 2 * Math.PI * RING_R;
const BLANK_ARC = 150; // of ~264: a little over half, fixed, never a score
function MatchRing({ share = 0, blank = false, big, onClick }) {
  const arc = blank ? BLANK_ARC : Math.max(0, Math.min(1, share)) * RING_C;
  const body = (
    <>
      <svg viewBox="0 0 96 96" aria-hidden="true" focusable="false">
        <circle className="track" cx="48" cy="48" r={RING_R} />
        {arc > 0 && <circle className="arc" cx="48" cy="48" r={RING_R} strokeDasharray={`${arc.toFixed(1)} ${RING_C.toFixed(1)}`} transform="rotate(-90 48 48)" />}
      </svg>
      <span className="ring-in"><span className="n">{big}</span><span className="l">Match</span></span>
    </>
  );
  return onClick
    ? <button type="button" className="ring" tabIndex={-1} aria-hidden="true" onClick={onClick}>{body}</button>
    : <span className="ring">{body}</span>;
}

// The line under the ring (beside it on a phone, after "MATCH").
// `how` adds the link to the page that says what the number is (HIR-665): only beside a
// profile's match, where there is a number or a "Low" to explain.
function MatchSide({ line, how = false }) {
  return (
    <span className="match-side"><span className="l">Match</span><span className="b">{line}</span>
      {how && <a className="how" href={ABOUT_PATH} onClick={goAbout}>How the match works</a>}
    </span>
  );
}

// The posting text as scraped (spec §5): two paragraphs, then a "Read more" button
// (HIR-785). Opened, that button stays where it was and reads "Read less", the rest of the
// text opens below it, and a second "Read less" ends the text, so folding never needs a
// long scroll. Either "Read less" folds the text and brings the first button back into
// view (HIR-628 kept the visitor from being left lower down). `onAll(open)` sets the
// state, which `Detail` keeps.
function Posting({ d, all, onAll }) {
  const top = useRef(null);
  // Set by "Read less"; the scroll waits until the text has folded, so it is measured on
  // the page the visitor will see, not on the long one that is about to go.
  const folding = useRef(false);
  useLayoutEffect(() => {
    if (all || !folding.current) return;
    folding.current = false;
    top.current?.scrollIntoView?.({ block: "nearest" });
  }, [all]);
  const paras = paragraphs(d.description_text);
  if (!paras.length) return null;
  const long = paras.length > PARAS_SHOWN;
  // Judged on the whole posting, so opening "Read more" never switches how it is drawn.
  const marked = hasMarks(paras);
  const block = (ps) => marked ? <MarkedPosting paras={ps} /> : <pre className="posting">{ps.join("\n\n")}</pre>;
  const less = () => {
    folding.current = true;
    onAll(false);
  };
  return (
    <div className="sec posting-wrap">
      <h4>Description</h4>
      {block(long ? paras.slice(0, PARAS_SHOWN) : paras)}
      {long && <ReadMore ref={top} open={all} onClick={all ? less : () => onAll(true)} />}
      {long && all && block(paras.slice(PARAS_SHOWN))}
      {long && all && <ReadMore open onClick={less} />}
    </div>
  );
}

// The posting's "Read more" / "Read less": a secondary button (white, plum text and edge)
// with a chevron pointing the way the text will move. Wording is Chandler's (HIR-785).
const ReadMore = forwardRef(function ReadMore({ open, onClick }, ref) {
  return (
    <button type="button" ref={ref} className="btn read-more" aria-expanded={open} onClick={onClick}>
      {open ? "Read less" : "Read more"}
      {open ? <Up /> : <Down />}
    </button>
  );
});

// Said wherever a posting is not read yet (HIR-486): what the mark means, in one sentence.
const UNREAD_TITLE = "The model has not read this posting yet, so its skills and its German, degree and production asks are unknown, not missing. New postings are read a little after they are stored.";

// One quiet right-aligned line of where the posting came from (spec §5), and in the job
// list the link to our stored copy; the job's own page is that copy.
function DetailMeta({ d, onOpenPage }) {
  const via = [...new Set(d.sources.map((s) => sourceCode(s.source)[1]))].join(", ");
  return (
    <div className="meta">
      <span className="m">Saved {dateShort(d.first_seen)}{via ? ` · via ${via}` : ""}{d.repost_count > 0 ? ` · reposted ${d.repost_count}×` : ""}</span>
      {onOpenPage && <a href={`/jobs/${d.id}`} target="_blank" rel="noopener" title="Our stored copy of the posting; keeps working after the original is taken down">Saved copy</a>}
    </div>
  );
}
