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
// Does NOT: fetch the profile from anywhere but this browser (profile.js), or rank on the
// server; Best match asks for the newest FIT_MAX jobs and orders them here (HIR-51).
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, withRetry } from "./api.js";
import { Ext, Search, Star, X } from "./icons.jsx";
import { NOT_READ, cap, dateShort, isNew, notRead, sourceCode, timeAgo } from "./format.js";
import { NOT_SPECIFIED, factBoxes, isUS, rowSalary } from "./jobFacts.js";
import { SEEN_DAYS, fit, haveSkills, matchBand, matchPct, matchShare, orderByMatch, seenLately, skillSides, speaksGerman } from "./profile.js";
import { copyLines, sortJobs, useSaved } from "./saved.js";
import { clearChips, filterChips, requirementChip } from "./filterChips.js";
import AddSkillChip from "./AddSkillChip.jsx";
import { FlagNote, FlagToggle, useFlag } from "./FlagButton.jsx";
import { flagView } from "./flagView.js";
import { MarkedPosting, hasMarks } from "./postingText.jsx";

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

// The list's count. With several cities (compare) a job posted for two of them is one row
// but counts in each city's column, so the count says how many such jobs there are, and
// the cities carry their own numbers: "25 open jobs (2 listed in both cities)" over
// "Berlin 20 + Munich 7" adds up (HIR-663). `split` is /api/jobs's city_split.
export function countLine(total, window, cities, split) {
  const count = `${total} ${window === "open" ? "open " : ""}jobs`;
  const several = split?.in_several || 0;
  const both = cities.length === 2 ? "listed in both cities" : "listed in more than one of these cities";
  const scope = !cities.length ? "all cities"
    : split && cities.length > 1 ? cities.map((c) => `${c} ${split.by_city?.[c] || 0}`).join(" + ")
      : cities.join(" + ");
  return { count: several ? `${count} (${several} ${both})` : count, scope };
}

export default function JobList({ filters, setFilters, profile, taxonomy, demand = null, refreshKey, onOpenPage,
  taxonomyRows = [], aliases = {}, suggestions = [], onAddSkill, onAddToProfile, onOpenProfile, market = null, cityHead = null,
  defaults = {}, windows = {}, requirements = {}, openId = null, onOpen, onClose, skillChips = true, sortPick = null, onSortPick }) {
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
  // search boxes side by side confused people and pushed the toolbar onto two rows
  // (HIR-187). It lives in the "Advanced filters" panel beside the search box (HIR-189).
  // Saved jobs (HIR-99): ids live only in this browser. The Saved view fetches each saved
  // job by its id — the one request no filter touches — so a job that has since closed, or
  // left the current window, still shows with its status instead of silently vanishing.
  const [savedIds, toggleSaved] = useSaved();
  const [savedOn, setSavedOn] = useState(false);
  const [savedJobs, setSavedJobs] = useState(null);   // null until the first fetch answers
  const [copied, setCopied] = useState(false);
  // The job the pane shows when the address names none: the row the visitor last clicked
  // in this view, else the first row. Only an address (openId) is "open" on a phone.
  const [picked, setPicked] = useState(null);
  const [cursor, setCursor] = useState(null);   // the row j / k has reached, by job id

  useEffect(() => { const t = setTimeout(() => setFilters((f) => (f.query === q ? f : { ...f, query: q })), 250); return () => clearTimeout(t); }, [q, setFilters]);

  const byMatch = sort === MATCH && Boolean(profile);

  // The last answer's rows go as soon as a new one is asked for (HIR-663): they were
  // fetched under the old filters, and left in place they sat under the new chips, a
  // "German required" job under "German: not required", until the new answer arrived.
  //
  // A failed request is retried twice (a deploy restarts the server for a few seconds),
  // then the list says so with a "Try again" button. It never stays on "Loading jobs…"
  // with nothing under it (7 Dec: the request failed and nothing caught it).
  useEffect(() => {
    let live = true;
    setLoading(true);
    setFailed(false);
    setShown(PAGE);
    setPage(EMPTY_PAGE);
    withRetry(() => api.jobs(filters, { sort: byMatch ? "newest" : sort, limit: byMatch ? FIT_MAX : PAGE, offset: 0 }))
      .then((r) => { if (live) { setPage(r); setLoading(false); } })
      .catch(() => { if (live) { setLoading(false); setFailed(true); } });
    return () => { live = false; };
  }, [filters, sort, byMatch, refreshKey, attempt]);

  // A saved id whose job the server no longer has (deleted by hand) is dropped from the
  // view rather than crashing it; un-starring filters below without waiting for a refetch.
  useEffect(() => {
    if (!savedOn) return;
    let live = true;
    Promise.all(savedIds.map((id) => api.job(id).catch(() => null)))
      .then((js) => { if (live) setSavedJobs(js.filter(Boolean)); });
    return () => { live = false; };
  }, [savedOn, savedIds, refreshKey]);

  // Ordered once per fetch, not once per row: every row's pill reads its own match, but the
  // order is one pass over the set.
  const matchSet = useMemo(() => (byMatch ? bestMatchList(profile, page.jobs, demand) : null), [byMatch, profile, page.jobs, demand]);
  const ordered = matchSet ? matchSet.ranked : page.jobs;
  // True when the server had more jobs than one request can carry: there may be more it
  // did not send, so the foot names the cap.
  const matchCapped = byMatch && page.total > FIT_MAX;
  // The Saved view sorts locally (saved.js mirrors the server's sorts) because the ids
  // never leave the browser; the whole set is in hand, so there is nothing to page.
  const savedRows = useMemo(
    () => sortJobs((savedJobs || []).filter((j) => savedIds.includes(j.id)), byMatch ? "fit" : sort, profile, demand),
    [savedJobs, savedIds, sort, byMatch, profile, demand],
  );
  const rows = savedOn ? savedRows : byMatch ? ordered.slice(0, shown) : ordered;
  const more = byMatch
    ? () => setShown((n) => n + PAGE)
    : () => withRetry(() => api.jobs(filters, { sort, limit: PAGE, offset: page.jobs.length }))
      .then((r) => setPage((p) => ({ ...r, jobs: [...p.jobs, ...r.jobs] })), () => {});
  const left = byMatch ? Math.min(ordered.length, page.total) - rows.length : page.total - rows.length;

  // A sort or filter change moves the pane to the first job of the new list (HIR-625): the
  // last click is forgotten and the address drops the job it named. City, family and
  // compare mode are left out of the key: the address owns those, and a new address brings
  // its own job (or none), so landing on /berlin/jobs/42 keeps job 42.
  const { cities: _c, compare: _m, families: _f, ...own } = filters;
  const viewKey = JSON.stringify([own, sort, savedOn]);
  const lastView = useRef(viewKey);
  useEffect(() => {
    if (lastView.current === viewKey) return;
    lastView.current = viewKey;
    setPicked(null);
    if (openId) onClose?.();
  }, [viewKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const shownId = paneJobId(rows, openId, picked);
  const shownJob = rows.find((j) => j.id === shownId) || null;
  const open = (id) => { setPicked(id); setCursor(id); onOpen?.(id); };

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
  const line = countLine(page.total, filters.window, filters.cities, page.city_split);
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
  const allChips = reqChip ? [...chips, reqChip] : chips;
  const countText = loading ? "Loading jobs…" : line.count;
  const savedButton = (
    <button type="button" className={`pill saved-toggle${savedOn ? " on" : ""}`} aria-pressed={savedOn}
      onClick={() => setSavedOn((v) => !v)} title="Only the jobs you starred. Saved jobs live in this browser; the server never sees them.">
      <Star />Saved · {savedIds.length}
    </button>
  );
  const savedNote = <span className="muted" style={{ fontSize: 13 }}>in the current sort · a saved job that closed stays listed</span>;
  const copyButton = (
    <button type="button" className="btn" disabled={!rows.length}
      title="Puts one “company — title — link” line per saved job on the clipboard"
      onClick={() => navigator.clipboard.writeText(copyLines(rows)).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }).catch(() => {})}>
      {copied ? "Copied" : "Copy as list"}
    </button>
  );
  const searchBox = (<>
    <label htmlFor="q" className="sr">Search company or title</label>
    <div className="search"><Search /><input id="q" type="search" className="inp" placeholder="Search company or title" value={q} onChange={(e) => setQ(e.target.value)} /></div>
    <AdvancedFilters text={filters.text} setFilters={setFilters} />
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
      aliases={aliases} onAdd={onAddSkill} />
    {reqChip && chipFor(reqChip)}
    {allChips.length + filters.skillIds.length >= 2 && (
      <button type="button" className="btn ghost clear-filters" onClick={() => setFilters(clearChips(allChips))}>Clear filters</button>
    )}
  </>);
  // A city page's Jobs tab (HIR-627, spec §0): the search box and Saved sit in the tab row
  // (`cityHead.tools`, the box the tabs leave for them; in place here until it exists), and
  // the list's own head is one row — the count with the sort beside it as one phrase
  // ("21 open jobs · Best match"), and on the right the skills line (`cityHead.fit`), the
  // filter chips and Add skill. The Saved view puts Copy as list there instead.
  const tools = <div className="list-tools">{!savedOn && searchBox}{savedButton}</div>;
  const cityTop = cityHead && (<>
    {cityHead.tools ? createPortal(tools, cityHead.tools) : tools}
    <div className="jobs-head city">
      <div className="l">
        <h2 id="jobs-title">{savedOn ? "Saved jobs" : countText}</h2>
        <label htmlFor="sort" className="sr">Sort</label>
        {sortSelect}
      </div>
      <div className="r">
        {savedOn ? <>{savedNote}{copyButton}</> : <>{cityHead.fit}{filterLine}</>}
      </div>
    </div>
  </>);
  return (
    <section className="card jobs" aria-labelledby="jobs-title">
      {cityHead ? cityTop : (
      <div className="jobs-head">
        <div className="l">
          <h2 id="jobs-title">{savedOn ? "Saved jobs" : <>{countText} <span>· {scope}</span></>}</h2>
          {savedButton}
          {savedOn && savedNote}
        </div>
        {/* The filter chips get a line of their own under the heading (HIR-80): three or four
            of them beside the count and the search box crowded both. */}
        {!savedOn && <div className="jobs-chips">{filterLine}</div>}
        <div className="r">
          {savedOn ? copyButton : searchBox}
          <label htmlFor="sort" className="muted" style={{ fontSize: 12.5 }}>Sort</label>
          {sortSelect}
        </div>
      </div>)}
      <div className={`jobs-body${openId ? " has-open" : ""}`}>
        <div className="list">
          <div className="rows">
            {!profile && <CvNudge onOpenProfile={onOpenProfile} />}
            {rows.map((j) => (
              <Row key={j.id} job={j} open={shownId === j.id} atCursor={cursor === j.id} onOpen={() => open(j.id)}
                profile={profile} taxonomy={taxonomy} demand={demand} />
            ))}
            {savedOn && !savedJobs && savedIds.length > 0 && <div className="empty">Loading your saved jobs…</div>}
            {savedOn && !rows.length && (savedJobs || !savedIds.length) && <div className="empty">Nothing saved yet. Star a job to keep it here.</div>}
            {!savedOn && failed && (
              <div className="empty" role="alert">
                Couldn&apos;t load the jobs.{" "}
                <button type="button" className="link" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
              </div>
            )}
            {!savedOn && !loading && !failed && !rows.length && <div className="empty">{emptyMessage(filters.text)}</div>}
          </div>
          <div className="jobs-foot">
            {!savedOn && left > 0 && <button type="button" className="btn" onClick={more}>Load {Math.min(PAGE, left)} more</button>}
            <span>{savedOn ? `Showing all ${rows.length} saved` : `Showing ${rows.length} of ${page.total}`}</span>
            {!savedOn && byMatch && <span className="dim">{matchCapped
              ? `Best match orders the ${FIT_MAX} newest jobs seen listed in the last ${SEEN_DAYS} days.`
              : `Best match orders the jobs seen listed in the last ${SEEN_DAYS} days.`}</span>}
          </div>
        </div>
        <JobPane job={shownJob} profile={profile} taxonomy={taxonomy} demand={demand} onOpenPage={onOpenPage}
          saved={shownJob ? savedIds.includes(shownJob.id) : false} onSave={() => shownJob && toggleSaved(shownJob.id)}
          onAddToProfile={onAddToProfile} onOpenProfile={onOpenProfile} getView={getView} onBack={openId ? onClose : null} refreshKey={refreshKey} />
      </div>
    </section>
  );
}

// The job in the pane: the address, else the last click, else the first row. Each only
// while it is in the list, so the pane is never blank while the list has rows (HIR-625).
// What the empty list says. With words in the posting-text search it names them as the
// likely cause (HIR-67, back with the box in HIR-189): every word has to be in the posting.
export function emptyMessage(text = "") {
  const words = (text || "").trim();
  if (!words) return "No jobs match. Widen the time window or clear the skill filter.";
  return `No posting contains ${words.split(/\s+/).length > 1 ? "all of those words" : "that word"}. Every word you type has to appear somewhere in the posting.`;
}

// The "Advanced filters" button beside the company-and-title search, and the small panel it
// opens: the posting-text search (HIR-189). The button says when a filter is set in it
// ("Advanced filters · 1"), because a filter you cannot see is one you forget you set. The
// box writes `filters.text` a quarter-second after the last key, as the search box does;
// Clear empties it at once. Closes on a click elsewhere or Escape, as the seniority menu does.
export function AdvancedFilters({ text = "", setFilters }) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(text);
  const box = useRef(null);
  // A reset from outside (the filters going back to their defaults) empties the box too.
  useEffect(() => { if (!text) setDraft(""); }, [text]);
  useEffect(() => {
    const t = setTimeout(() => setFilters((f) => (f.text === draft ? f : { ...f, text: draft })), 250);
    return () => clearTimeout(t);
  }, [draft, setFilters]);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const on = (text || "").trim() ? 1 : 0;
  const clear = () => { setDraft(""); setFilters((f) => ({ ...f, text: "" })); };
  return (
    <div className="adv" ref={box}>
      <button type="button" className={`pill adv-toggle${on ? " on" : ""}`} aria-expanded={open} aria-controls="adv-panel"
        onClick={() => setOpen((v) => !v)}>Advanced filters{on ? ` · ${on}` : ""}</button>
      {open && (
        <div id="adv-panel" className="adv-pop" role="group" aria-label="Advanced filters">
          <label htmlFor="jd">Search the posting text</label>
          <div className="search"><Search /><input id="jd" type="search" className="inp" placeholder="e.g. kubernetes terraform"
            value={draft} onChange={(e) => setDraft(e.target.value)} autoFocus /></div>
          <p className="adv-note">Matches every word you type anywhere in the whole posting. The other box matches only the company and the title.</p>
          {draft && <button type="button" className="btn ghost" onClick={clear}>Clear</button>}
        </div>
      )}
    </div>
  );
}

export function paneJobId(rows, openId, picked) {
  const inRows = (id) => id !== null && id !== undefined && rows.some((j) => j.id === id);
  return inRows(openId) ? openId : inRows(picked) ? picked : rows[0]?.id ?? null;
}

// What the list shows under Best match: the jobs we still saw listed in the last SEEN_DAYS
// days (HIR-569), in the spec's order (profile.js orderByMatch): match descending, ties
// newest, the jobs with no pill last. A posting the model has not read yet has no pill,
// so it sits at the end with its "not read yet" mark rather than being left out (spec
// §8a). The 30-day age rule of HIR-391 is gone with the window in the label (spec §8a:
// with a daily poll the feed is the window). `recent` is how many jobs passed the
// listed-lately rule.
export function bestMatchList(profile, jobs, demand = null, now = Date.now()) {
  const recent = seenLately(jobs, now);
  return { ranked: orderByMatch(profile, recent, demand), recent: recent.length };
}

// The match pill (spec §2): "NN% match" in one of four plum bands, or "Low match" under
// LOW_MATCH (HIR-626). Always a percentage, never a "1/3" count: a thinly listed job
// (SKILL_FLOOR) prints the ratio it is ranked by, 2 of 2 read as 2 of 4, so the number and
// the colour agree with where it sorts. Null — no pill at all — when nothing is covered,
// the job lists no required skills, there is no profile, or the posting is not read yet.
// There is never a 0% pill.
export function matchPill(cov, job = null) {
  if (job && notRead(job)) return null;
  const key = matchShare(cov);
  if (key === null) return null;
  const pct = matchPct(key);
  const text = pct === null ? "Low match" : `${pct}% match`;
  return { text, band: matchBand(key) };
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
  if (cov.thin) return `${head} — the posting lists only a few, so it ranks below fuller ones`;
  return `${head} — a full match`;
}

// A job posted for several cities (HIR-289) shows its first one and how many more; the
// tooltip names them all. Older API responses carry only `city`.
export function placeLabel(j) {
  const places = j.places && j.places.length ? j.places : (j.city ? [j.city] : []);
  if (!places.length) return { text: "—", title: undefined };
  return { text: places.length > 1 ? `${places[0]} +${places.length - 1}` : places[0], title: places.join(", ") };
}

// What the pane's match box says for a visitor with no profile (Chandler's wording).
const ADD_PROFILE = "Add profile to see match";

// The one invitation a visitor with no profile sees in the list (HIR-694, Chandler's exact
// wording): a card above the first row that scrolls away with the list. Not a `.row`, so
// j / k, "the first row" and the robot visitor never land on it. The button opens the
// profile drawer at its CV upload ("cv").
export function CvNudge({ onOpenProfile }) {
  return (
    <div className="cv-nudge">
      <h3>Find your best match</h3>
      <p>Upload your CV to see your best matches.</p>
      <button type="button" className="btn cv-go" onClick={() => onOpenProfile?.("cv")}>Upload your CV</button>
    </div>
  );
}

// One list row (spec §2): the title (New pill first, two lines at most), company · age
// with the match pill at the end of that line, and one line of the job's summary, the
// same text the opened job leads with. A job not summarised yet has no third line and no
// placeholder. No tags: seniority, work mode and German are in the opened job's fact
// boxes, where "Not specified" sits under a heading. A US job whose posting states pay
// shows it between company and age, as the Salary box words it (HIR-695); no pay, or an
// EU job, shows nothing there. "Closed" and "Not read yet" follow the age, as before.
// On a narrow line only the company name shortens ("…"); pay, age and the pill stay whole.
export function Row({ job: j, open, atCursor = false, onOpen, profile, taxonomy, demand }) {
  const cov = profile ? fit(profile, j, demand) : null;
  const pill = matchPill(cov, j);
  const extra = [j.status && j.status !== "open" ? cap(j.status) : null, notRead(j) ? NOT_READ : null].filter(Boolean);
  const after = [rowSalary(j), timeAgo(j.first_seen), ...extra].filter(Boolean);
  const summary = (j.summary || "").trim();
  return (
    <div className={`row${open ? " open" : ""}${atCursor ? " cursor" : ""}`} data-job={j.id} onClick={onOpen} role="button" tabIndex={0} aria-pressed={open}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpen(); } }}>
      <span className="ti">
        {isNew(j.first_seen) && <span className="new-tag" title="Arrived on the board in the last 24 hours">New</span>}{j.title}
      </span>
      <span className="by">
        <span className="by-text"><span className="by-co">{j.company}</span><span className="by-rest">{after.map((x) => ` · ${x}`).join("")}</span></span>
        {pill && <span className={`fit ${pill.band}`} title={fitTitle(cov, taxonomy)}>{pill.text}</span>}
      </span>
      {summary && <span className="sum">{summary}</span>}
    </div>
  );
}

// The pane beside the list: fetches the opened job's detail and draws it with `Detail`.
// A failed request (the API was briefly down and answered 502, HIR-542) must not leave
// the pane on "Loading…" for good: the failure is kept so the pane can say so and offer a
// retry. `onBack` is the phone's way back to the list; null on a wide screen.
export function JobPane({ job, profile, taxonomy, demand, onOpenPage, saved, onSave, onAddToProfile, onOpenProfile, getView, onBack, refreshKey }) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const id = job?.id ?? null;
  useEffect(() => {
    setD(null); setFailed(false);
    if (id === null) return;
    let live = true;
    api.job(id).then((r) => { if (live) setD(r); }, () => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [id, refreshKey]);
  const flag = useFlag(id, job?.flagged, getView);
  const cov = profile && job ? fit(profile, job, demand) : null;
  return (
    <aside className="pane" aria-label="The opened job">
      {onBack && <button type="button" className="btn ghost pane-back" onClick={onBack}>← Back to the list</button>}
      {/* Keyed on the job, so a newly opened job starts with its description, its extra
          nice-to-haves and any skill quote closed (HIR-628). */}
      {job && <Detail key={job.id} job={job} d={d} failed={failed} onRetry={() => setFailed(false)} profile={profile} taxonomy={taxonomy}
        cov={cov} onOpenPage={onOpenPage} saved={saved} onSave={onSave} onAddToProfile={onAddToProfile} onOpenProfile={onOpenProfile} flag={flag} />}
    </aside>
  );
}

// How many nice-to-have skills show before "+N more".
const NICE_SHOWN = 6;
// How many paragraphs of the posting show before "Read the rest".
const PARAS_SHOWN = 2;
// The posting as paragraphs: blank-line separated, blank ones dropped.
export const paragraphs = (text) => (text || "").split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);

// The opened job (spec §3–5). Also rendered by the job's own page, which passes no
// onOpenPage: it is already the page, so the "Saved copy" link is not repeated there.
// Nothing here tells the visitor what they lack (Chandler's rule: copy never goes
// negative); a hard ask is a plain fact in its box.
export function Detail({ job, d, failed, onRetry, profile, taxonomy, cov, onOpenPage, saved = false, onSave, onAddToProfile, onOpenProfile, flag = null }) {
  const [quote, setQuote] = useState(null);
  const [allNice, setAllNice] = useState(false);
  const [allText, setAllText] = useState(false);
  const name = `${job.company} — ${job.title}`;
  const url = (d || job).sources?.find((s) => s.url)?.url;
  const head = (
    <div className="pane-head">
      {profile ? <MatchBox cov={cov} job={d || job} /> : <NoProfileBox onOpenProfile={onOpenProfile} />}
      <div className="pane-title">
        <span className="pane-lede">
          {isNew(job.first_seen) && <span className="new-tag" title="Arrived on the board in the last 24 hours">New</span>}
          {job.company} · <span title={placeLabel(job).title}>{placeLabel(job).text}</span> · {timeAgo(job.first_seen)}
        </span>
        <h2 id="job-title">{job.title}</h2>
      </div>
      <div className="pane-acts">
        {url && <a className="btn apply" href={url} target="_blank" rel="noopener">Apply on company site<Ext /></a>}
        {onSave && (
          <button type="button" className={`btn save${saved ? " on" : ""}`} aria-pressed={saved}
            aria-label={saved ? `Remove ${name} from saved` : `Save ${name}`}
            title={saved ? "Saved — click to remove" : "Save this job (stays in this browser)"} onClick={onSave}>
            <Star />{saved ? "Saved" : "Save"}
          </button>
        )}
        {flag && <FlagToggle flag={flag} name={name} />}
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
  if (!d) return <div className="detail">{head}<span className="dim">Loading…</span></div>;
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
  const germanPlus = !isUS(d) && d.german === "nice_to_have";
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
  // is not (one click adds it to the profile), plain white with no profile. A ticked or plain
  // chip shows the posting's own words for the skill.
  const one = (m) => {
    const had = Boolean(profile) && have.has(m.skill_id);
    const on = quote?.skill_id === m.skill_id;
    const addable = Boolean(profile) && !had && Boolean(onAddToProfile);
    return (
      <button key={m.skill_id} type="button" className={`chip${had ? " have" : ""}${on ? " on" : ""}`}
        title={addable ? `Add ${m.display} to your profile` : "Show the quote"}
        onClick={() => (addable ? onAddToProfile(m.skill_id) : setQuote(on ? null : m))}>
        {had && <span className="tick">✓</span>}{m.display}{addable && <span className="plus">+</span>}
      </button>
    );
  };
  return (
    <div className="detail">
      {head}
      {flag && <FlagNote flag={flag} id={`flag-note-${d.id}`} />}
      <div className="facts">
        {factBoxes(d).map((b) => (
          <div key={b.label} className={`fact${b.warn ? " warn" : ""}`}>
            <span className="k">{b.label}</span>
            <span className={`v${b.value === NOT_SPECIFIED ? " none" : ""}`}>{b.value}</span>
            {b.sub && <span className="s">{b.sub}</span>}
          </div>
        ))}
      </div>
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

// The match box (spec §3): the big number, "MATCH", a hairline and the basis. First in
// reading order on purpose. A job with nothing to score — no required skills read, or
// not read yet — gets the pale box: "Low" when the posting names no required skills (Chandler,
// 4 Dec: no "?%"), and "…" while the posting waits to be read. Never a made-up number.
export function MatchBox({ cov, job }) {
  const key = job && notRead(job) ? null : matchShare(cov);
  const scored = Boolean(cov && cov.total) && !(job && notRead(job));
  if (!scored) {
    return (
      <div className="match-box none" aria-label={job && notRead(job) ? "Match: not read yet" : "Low match: the posting lists no required skills"}>
        <span className="n">{job && notRead(job) ? "…" : "Low"}</span><span className="l">Match</span><span className="b">{job && notRead(job) ? "Not read yet" : "No required skills listed"}</span>
      </div>
    );
  }
  // The same number as the row's pill, or "Low" under LOW_MATCH (HIR-626); nothing covered
  // is low too. The basis line below keeps the plain count.
  const pct = matchPct(key);
  const big = pct === null ? "Low" : `${pct}%`;
  return (
    <div className={`match-box ${matchBand(key ?? 0)}`} aria-label={`Match: ${cov.covered} of ${cov.total} required skills`}>
      <span className="n">{big}</span><span className="l">Match</span>
      <span className="b">{cov.covered} of {cov.total} required</span>
    </div>
  );
}

// The match box for a visitor with no profile (spec §3): the same size as the scored one,
// and all of it opens the profile drawer.
function NoProfileBox({ onOpenProfile }) {
  return (
    <button type="button" className="match-box none add" onClick={() => onOpenProfile?.()}>
      <span className="n sm">Your match</span><span className="b">{ADD_PROFILE}</span>
    </button>
  );
}

// The posting text as scraped (spec §5): two paragraphs, then "Read the rest". Expanded,
// it ends in "Show less", which collapses it and, if the visitor had scrolled past the
// heading, brings the heading back into view rather than leaving them lower down (HIR-628).
// `onAll(open)` sets the state, which `Detail` keeps.
function Posting({ d, all, onAll }) {
  const heading = useRef(null);
  const paras = paragraphs(d.description_text);
  if (!paras.length) return null;
  const long = paras.length > PARAS_SHOWN;
  const shown = all ? paras : paras.slice(0, PARAS_SHOWN);
  // Judged on the whole posting, so opening "Read the rest" never switches how it is drawn.
  const marked = hasMarks(paras);
  const less = () => {
    onAll(false);
    heading.current?.scrollIntoView?.({ block: "nearest" });
  };
  return (
    <div className="sec posting-wrap">
      <h4 ref={heading}>Description</h4>
      {marked ? <MarkedPosting paras={shown} /> : <pre className="posting">{shown.join("\n\n")}</pre>}
      {long && !all && <button type="button" className="link more" onClick={() => onAll(true)}>Read the rest ▾</button>}
      {long && all && <button type="button" className="link more" onClick={less}>Show less ▴</button>}
    </div>
  );
}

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
