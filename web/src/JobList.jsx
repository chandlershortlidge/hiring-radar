import { useEffect, useMemo, useState } from "react";
import { api } from "./api.js";
import { Down, Ext, Repost, Search, Star, Up, X } from "./icons.jsx";
import { NOT_READ, cap, dateShort, familyLabel, isNew, notRead, sourceCode, timeAgo } from "./format.js";
import { factBoxes } from "./jobFacts.js";
import { FIT_DAYS, SEEN_DAYS, fit, gates, jobSeniority, rankJobs, recentJobs, seenLately, skillSides } from "./profile.js";
import { copyLines, sortJobs, useSaved } from "./saved.js";
import { clearChips, filterChips, requirementChip } from "./filterChips.js";
import AddSkillChip from "./AddSkillChip.jsx";
import { FlagNote, FlagToggle, useFlag } from "./FlagButton.jsx";
import { ConnectStrip } from "./ConnectClaude.jsx";
import { flagView } from "./flagView.js";

const SORTS = { newest: "Newest first", oldest: "Oldest first", reposts: "Most reposted", company: "Company A–Z" };
const FIT = "fit";                   // best fit first; only offered once a profile exists
const PAGE = 20;
// "Best fit" is the one sort the server cannot do: it never learns the profile (HIR-51).
// So that sort asks for the whole filtered set in one request, ranks it here, and pages
// through the result locally. FIT_MAX is the largest page /api/jobs will serve, and the
// honest limit of the trick: past it the ranking only covers the newest FIT_MAX jobs, so
// the foot says so rather than quietly ranking a slice. Of those, only the jobs first seen
// in the last FIT_DAYS days are ranked and shown (HIR-391); the foot says that too.
const FIT_MAX = 200;

export default function JobList({ filters, setFilters, profile, taxonomy, demand = null, refreshKey, onOpenPage,
  taxonomyRows = [], aliases = {}, suggestions = [], onAddSkill, market = null, connect = null,
  defaults = {}, windows = {}, requirements = {} }) {
  // Newest first is the default for everyone, profile or not (HIR-391). Best fit is a
  // choice in the menu, not where the list opens.
  const [sort, setSort] = useState("newest");
  const [page, setPage] = useState({ jobs: [], total: 0 });
  const [shown, setShown] = useState(PAGE);   // only "Best fit" pages locally; see FIT_MAX
  const [open, setOpen] = useState(null);
  const [loading, setLoading] = useState(false);
  const [q, setQ] = useState(filters.query);
  // The posting-text search (HIR-67) had a second box here, next to this one. It is off the
  // MVP page (HIR-187): two unexplained search boxes side by side, and the pair is what made
  // the toolbar wrap to two rows. `filters.text` still exists and `/api/jobs` still accepts
  // it — it is simply always "" from the UI until an advanced-filters drawer offers it again.
  // Saved jobs (HIR-99): ids live only in this browser. The Saved view fetches each saved
  // job by its id — the one request no filter touches — so a job that has since closed, or
  // left the current window, still shows with its status instead of silently vanishing.
  const [savedIds, toggleSaved] = useSaved();
  const [savedOn, setSavedOn] = useState(false);
  const [savedJobs, setSavedJobs] = useState(null);   // null until the first fetch answers
  const [copied, setCopied] = useState(false);

  useEffect(() => { const t = setTimeout(() => setFilters((f) => ({ ...f, query: q })), 250); return () => clearTimeout(t); }, [q, setFilters]);

  // Clearing the profile has to take its sort with it, or the list would sit on an
  // ordering there is nothing left to compute.
  const byFit = sort === FIT && Boolean(profile);
  useEffect(() => { if (sort === FIT && !profile) setSort("newest"); }, [sort, profile]);

  useEffect(() => {
    let live = true;
    setLoading(true);
    setShown(PAGE);
    api.jobs(filters, { sort: byFit ? "newest" : sort, limit: byFit ? FIT_MAX : PAGE, offset: 0 })
      .then((r) => { if (live) { setPage(r); setLoading(false); } });
    return () => { live = false; };
  }, [filters, sort, byFit, refreshKey]);

  // A saved id whose job the server no longer has (deleted by hand) is dropped from the
  // view rather than crashing it; un-starring filters below without waiting for a refetch.
  useEffect(() => {
    if (!savedOn) return;
    let live = true;
    Promise.all(savedIds.map((id) => api.job(id).catch(() => null)))
      .then((js) => { if (live) setSavedJobs(js.filter(Boolean)); });
    return () => { live = false; };
  }, [savedOn, savedIds, refreshKey]);

  // Ranked once per fetch, not once per row: every row's badge reads its own fit, but the
  // order is one pass over the set. Ties keep the server's newest-first order. The age
  // check comes before the ranking: an old job is dropped without being scored, and the
  // ranking is handed a shorter list and otherwise left alone.
  const fitSet = useMemo(() => (byFit ? bestFitList(profile, page.jobs, demand) : null), [byFit, profile, page.jobs, demand]);
  const ordered = fitSet ? fitSet.ranked : page.jobs;
  // True when the server had more jobs than one request can carry and every one it sent
  // is recent: there may be more recent jobs it did not send, so the foot names the cap.
  const fitCapped = byFit && page.total > FIT_MAX && fitSet.recent === page.jobs.length;
  // The Saved view sorts locally (saved.js mirrors the server's sorts) because the ids
  // never leave the browser; the whole set is in hand, so there is nothing to page.
  const savedRows = useMemo(
    () => sortJobs((savedJobs || []).filter((j) => savedIds.includes(j.id)), byFit ? "fit" : sort, profile, demand),
    [savedJobs, savedIds, sort, byFit, profile, demand],
  );
  const rows = savedOn ? savedRows : byFit ? ordered.slice(0, shown) : ordered;
  const more = byFit
    ? () => setShown((n) => n + PAGE)
    : () => api.jobs(filters, { sort, limit: PAGE, offset: page.jobs.length })
      .then((r) => setPage((p) => ({ ...r, jobs: [...p.jobs, ...r.jobs] })));
  const left = byFit ? Math.min(ordered.length, page.total) - rows.length : page.total - rows.length;

  // The cities in the filter name the list's scope in every mode — compare mode passes the
  // compared cities in (HIR-196), so there is no compare special case here.
  const scope = filters.cities.length ? filters.cities.join(" + ") : "all cities";
  // What a "doesn't belong here" flag records about this screen (HIR-226): read at the
  // click, so it is the state the row was showing under, not the state at first render.
  const getView = () => flagView({ filters, sort: byFit ? FIT : sort, saved: savedOn, market });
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
  return (
    <section className="card jobs" aria-labelledby="jobs-title">
      {/* On a city page the Connect-Claude strip sits on top of the list (HIR-285).
          `connect` is what opens the connect page, or nothing where there is no strip. */}
      {connect && <ConnectStrip onOpen={connect} />}
      <div className="jobs-head">
        <div className="l">
          <h2 id="jobs-title">{savedOn ? "Saved jobs" : <>{page.total} {filters.window === "open" ? "open " : ""}jobs <span>· {scope}</span></>}</h2>
          <button type="button" className={`pill saved-toggle${savedOn ? " on" : ""}`} aria-pressed={savedOn}
            onClick={() => setSavedOn((v) => !v)} title="Only the jobs you starred. Saved jobs live in this browser; the server never sees them.">
            <Star />Saved · {savedIds.length}
          </button>
          {!savedOn && chips.map(chipFor)}
          {!savedOn && filters.skillIds.length > 0 && <span className="muted" style={{ fontSize: 12.5 }}>Requires</span>}
          {savedOn && <span className="muted" style={{ fontSize: 13 }}>in the current sort · a saved job that closed stays listed</span>}
          {!savedOn && <>
            {filters.skillIds.map((id) => (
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
          </>}
        </div>
        <div className="r">
          {savedOn ? (
            <button type="button" className="btn" disabled={!rows.length}
              title="Puts one “company — title — link” line per saved job on the clipboard"
              onClick={() => navigator.clipboard.writeText(copyLines(rows)).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }).catch(() => {})}>
              {copied ? "Copied" : "Copy as list"}
            </button>
          ) : (<>
            <label htmlFor="q" className="sr">Search company or title</label>
            <div className="search"><Search /><input id="q" type="search" className="inp" placeholder="Search company or title" value={q} onChange={(e) => setQ(e.target.value)} /></div>
          </>)}
          <label htmlFor="sort" className="muted" style={{ fontSize: 12.5 }}>Sort</label>
          <select id="sort" className="sel" value={sort} onChange={(e) => setSort(e.target.value)}>
            {/* The Saved view ranks every saved job whatever its age, so its label makes no age claim. */}
            {profile && <option value={FIT}>{savedOn ? "Best fit" : `Best fit (last ${FIT_DAYS} days)`}</option>}
            {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
      </div>
      <div className="rows">
        {rows.map((j) => (
          <Row key={j.id} job={j} open={open === j.id} onToggle={() => setOpen(open === j.id ? null : j.id)}
            profile={profile} taxonomy={taxonomy} demand={demand} onOpenPage={onOpenPage}
            saved={savedIds.includes(j.id)} onSave={() => toggleSaved(j.id)} getView={getView} />
        ))}
        {savedOn && !savedJobs && savedIds.length > 0 && <div className="empty">Loading your saved jobs…</div>}
        {savedOn && !rows.length && (savedJobs || !savedIds.length) && <div className="empty">Nothing saved yet. Star a job to keep it here.</div>}
        {/* The "no posting contains those words" variant of this message went with the
            posting-text box (HIR-187): nothing in the UI can set `filters.text` any more. */}
        {!savedOn && !loading && !rows.length && <div className="empty">No jobs match. Widen the time window or clear the skill filter.</div>}
      </div>
      <div className="jobs-foot">
        {!savedOn && left > 0 && <button type="button" className="btn" onClick={more}>Load {Math.min(PAGE, left)} more</button>}
        <span>{savedOn ? `Showing all ${rows.length} saved` : `Showing ${rows.length} of ${page.total}`}</span>
        {!savedOn && byFit && <span className="dim">{fitCapped
          ? `Best fit ranks the ${FIT_MAX} newest jobs first seen in the last ${FIT_DAYS} days and seen listed in the last ${SEEN_DAYS} days.`
          : `Best fit ranks jobs first seen in the last ${FIT_DAYS} days and seen listed in the last ${SEEN_DAYS} days.`}{waitingLine(fitSet.waiting)}</span>}
      </div>
    </section>
  );
}

// What the list shows under Best fit: the recent jobs (HIR-391) we still saw listed in the
// last SEEN_DAYS days (HIR-569), less the ones the model
// has not read yet, ranked (HIR-486). An unread posting has no skills or hard asks to
// score, so ranked it would sit among the jobs nothing rules out; it is left out, as the
// assistant connection leaves it out (HIR-484), and the foot says how many wait. The
// shared ranking in profile.js is untouched. `recent` and `waiting` are counts.
export function bestFitList(profile, jobs, demand = null, now = Date.now()) {
  const recent = seenLately(recentJobs(jobs, now), now);
  const read = recent.filter((j) => !notRead(j));
  return { ranked: rankJobs(profile, read, demand), recent: recent.length, waiting: recent.length - read.length };
}

export const waitingLine = (n) => (!n ? ""
  : n === 1 ? ` 1 new job is ${NOT_READ} and left out until it is.`
    : ` ${n} new jobs are ${NOT_READ} and left out until they are.`);

export function Row({ job: j, open, onToggle, profile, taxonomy, demand, onOpenPage, saved, onSave, getView }) {
  const [detail, setDetail] = useState(null);
  // HIR-542: a failed detail request (the API was briefly down and answered 502) must not
  // leave the row on "Loading…" for good. The failure is kept so the row can say so and
  // offer a retry; clearing it reruns the effect.
  const [failed, setFailed] = useState(false);
  const flag = useFlag(j.id, j.flagged, getView);
  useEffect(() => {
    if (!open || detail || failed) return;
    let live = true;
    api.job(j.id).then((d) => { if (live) setDetail(d); }, () => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [open, detail, failed, j.id]);
  const cov = profile ? fit(profile, j, demand) : null;
  const miss = gates(profile, j);
  return (
    <>
      <div className={`row${open ? " open-row" : ""}${j.legacy || j.too_short ? " legacy" : ""}${cov?.gated_by ? " gated" : ""}`} onClick={onToggle} role="button" tabIndex={0} aria-expanded={open}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onToggle(); } }}>
        {/* Two lines, as in the chosen picture: the title, then company, place and when.
            Whether it is open is said only when it is not, and where it was found is in
            the opened row: both were columns of their own in the old wide table. */}
        <span className="ti">
          {isNew(j.first_seen) && <span className="new-tag" title="Arrived on the board in the last 24 hours">New</span>}{j.title}{j.seniority && <span className="dim">{cap(j.seniority)}</span>}{j.family && <span className="dim" title="Job family, from the title">{familyLabel(j.family)}</span>}
        </span>
        <span className="by">
          {j.company} · <span title={placeLabel(j).title}>{placeLabel(j).text}</span> · {timeAgo(j.first_seen)}{j.status !== "open" && ` · ${cap(j.status)}`}
          {j.repost_count > 0 && <span className="repost" title={`Reposted ${j.repost_count}×`}><Repost />×{j.repost_count}</span>}
          {j.legacy && <span className="src" title="Imported from the old project with its skills; not in the chart">legacy</span>}
          {j.too_short && <span className="src" title="Only a fragment of the posting was stored; not in the chart">short</span>}
          {notRead(j) && <span className="src unread" title={UNREAD_TITLE}>{NOT_READ}</span>}
        </span>
        <span className="badges">
          {flag.on && <span className="fit flagged" title="You flagged this job as not belonging here. It stays listed until the cause is fixed.">flagged</span>}
          {miss.length > 0 && <span className="fit miss" title={miss.map((w) => MISS_LABELS[w]).join(" · ")}>!</span>}
          {cov?.gated_by && <span className="fit gate" title={MISS_LABELS[cov.gated_by]}>{gateWord(cov.gated_by, j)}</span>}
          {cov && cov.score !== null && <span className={`fit${isBestFit(cov) ? " best" : ""}`} title={fitTitle(cov, taxonomy)}>{fitBadge(cov)}</span>}
        </span>
        <span className="acts">
          <button type="button" className={`star${saved ? " on" : ""}`} aria-pressed={saved}
            aria-label={saved ? `Remove ${j.company} — ${j.title} from saved` : `Save ${j.company} — ${j.title}`}
            title={saved ? "Saved — click to remove" : "Save this job (stays in this browser)"}
            onClick={(e) => { e.stopPropagation(); onSave(); }} onKeyDown={(e) => e.stopPropagation()}>
            <Star />
          </button>
          <FlagToggle flag={flag} name={`${j.company} — ${j.title}`} />
          <button type="button" className="exp" aria-label={`${open ? "Hide" : "Show"} skills for ${j.company}`} onClick={(e) => { e.stopPropagation(); onToggle(); }}>{open ? <Up /> : <Down />}</button>
        </span>
      </div>
      <FlagNote flag={flag} id={`flag-note-${j.id}`} />
      {open && <Detail job={j} d={detail} failed={failed} onRetry={() => setFailed(false)} profile={profile} taxonomy={taxonomy} cov={cov} onOpenPage={onOpenPage} />}
    </>
  );
}

// How the row's "!" tooltip names each hard ask the profile fails.
const MISS_LABELS = {
  german: "needs German",
  production: "needs production experience you don't claim",
  degree: "needs a degree you don't list",
  seniority: "wants a level you are not targeting",
};

// The one word the badge uses for a gated-out row. Seniority says which level, because
// "senior" is the useful word there and "seniority" is not — and it asks profile.js for
// that level rather than reading the row, so a job gated on its title alone still names
// one instead of showing a blank (HIR-113).
const GATE_WORDS = { german: "German", production: "production", degree: "degree" };
const gateWord = (gate, j) => (gate === "seniority" ? jobSeniority(j) : GATE_WORDS[gate]);

const pct = (score) => Math.round(score * 100);

// What a job below the floor says instead of a percentage, in the badge and in the two
// sentences below. A posting naming two required skills has told us too little for a
// percentage to mean anything, so the row shows the count and says why (HIR-154).
const FEW_SKILLS = "few skills listed";

// The badge: a percentage and the count, except on a thinly listed job, where the
// percentage is exactly the misleading part and the count stands alone.
// A job posted for several cities (HIR-289) shows its first one and how many more; the
// tooltip names them all. Older API responses carry only `city`.
export function placeLabel(j) {
  const places = j.places && j.places.length ? j.places : (j.city ? [j.city] : []);
  if (!places.length) return { text: "—", title: undefined };
  return { text: places.length > 1 ? `${places[0]} +${places.length - 1}` : places[0], title: places.join(", ") };
}

// The butter badge (docs/style.md): a fit of 90% and up, on a job that listed enough
// skills for a percentage to mean something.
export const BEST_FIT = 0.9;
export const isBestFit = (cov) => cov.score !== null && cov.score >= BEST_FIT && !cov.thin;

export function fitBadge(cov) {
  if (cov.thin) return `${cov.covered}/${cov.total} · ${FEW_SKILLS}`;
  return `${pct(cov.score)}% · ${cov.covered}/${cov.total}`;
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

// The gap, in the badge's tooltip: the required skills the profile lacks, most-asked-for
// first, so the first name in the list is the one worth learning next. "A full match" is
// only ever said of a job that listed a normal number of asks; covering both asks of a
// two-ask posting is not a match, it is a posting we know little about.
export function fitTitle(cov, taxonomy) {
  const head = `You cover ${cov.covered} of ${cov.total} required skills`;
  if (cov.missing.length) return `${head}. Missing, most asked for first: ${missingNames(cov.missing, taxonomy)}`;
  if (cov.thin) return `${head} — but ${FEW_SKILLS}, so this is not a full match`;
  return `${head} — a full match`;
}

// Also rendered by JobPage, which passes no onOpenPage: it is already the page, and its header
// carries the original-posting link, so neither link is repeated here.
// How many of the posting's other skills show before "+N more".
const ALSO_SHOWN = 6;

// The opened job (HIR-545): what the job is first, then how the visitor fits. A summary,
// four fact boxes that are the same on every job in a region, what the person will do,
// then the skills. Nothing here tells the visitor what they lack (Chandler's rule: copy
// never goes negative); a hard ask is a plain fact in its box.
export function Detail({ job, d, failed, onRetry, profile, taxonomy, cov, onOpenPage }) {
  const [quote, setQuote] = useState(null);
  const [allAlso, setAllAlso] = useState(false);
  if (failed) {
    return (
      <div className="detail">
        <span className="dim">Couldn't load this job. </span>
        <button type="button" className="link" onClick={(e) => { e.stopPropagation(); onRetry?.(); }}>Try again</button>
      </div>
    );
  }
  if (!d) return <div className="detail"><span className="dim">Loading…</span></div>;
  const url = d.sources.find((s) => s.url)?.url;
  if (notRead(d)) {
    return (
      <div className="detail">
        <div className="cover unread"><b>Not read yet.</b> {UNREAD_TITLE}</div>
        <DetailMeta d={d} url={url} onOpenPage={onOpenPage} />
      </div>
    );
  }
  const f = d.facts;
  const have = new Set(profile?.skills || []);
  const { groups } = skillSides(d);
  // The must-haves always lead, exactly as the posting asks them: a group of alternatives is
  // one item ("Go, Python or TypeScript"), as the match counts it, so the count beside the
  // heading matches what is shown (HIR-603). Everything else is "Also mentioned", ticked
  // where the visitor has it.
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
  const also = d.skills.filter((s) => s.requirement !== "required");
  const alsoShown = allAlso ? also : also.slice(0, ALSO_SHOWN);
  const names = (ms) => ms.length === 1 ? ms[0].display
    : `${ms.slice(0, -1).map((m) => m.display).join(", ")} or ${ms[ms.length - 1].display}`;
  const chip = (ms, filled) => {
    const shown = (profile && ms.find((m) => have.has(m.skill_id))) || ms[0];
    const on = ms.some((m) => quote?.skill_id === m.skill_id);
    const kind = filled ? "Must-have" : "Nice to have";
    const title = ms.length > 1 ? `${kind}. Any one of these meets the ask` : `${kind}. Show the quote`;
    return (
      <button key={ms.map((m) => m.skill_id).join("|")} type="button" className={`chip${filled ? "" : " nice"}${on ? " on" : ""}`}
        title={title} onClick={() => setQuote(on ? null : shown)}>
        {profile && ms.some((m) => have.has(m.skill_id)) && <span className="tick">✓</span>}{names(ms)}
      </button>
    );
  };
  return (
    <div className="detail">
      {f?.summary && <p className="summary">{f.summary}</p>}
      <div className="facts">
        {factBoxes(d).map((b) => (
          <div key={b.label} className="fact">
            <span className="k">{b.label}</span>
            <span className={`v${b.value === "Not specified" ? " none" : ""}`}>{b.value}</span>
            {b.sub && <span className="s">{b.sub}</span>}
          </div>
        ))}
      </div>
      {f?.duties?.length > 0 && (
        <div className="sec">
          <h4>What you'll do</h4>
          <ul className="duties">{f.duties.map((x) => <li key={x}>{x}</li>)}</ul>
        </div>
      )}
      {d.skills.length > 0 && (
        <div className="sec skills">
          {lead.length > 0 && (
            <>
              <div className="sec-head">
                <h4>Must-haves</h4>
                {profile && cov?.total > 0 && <span className="count">{cov.covered} of {cov.total} must-haves</span>}
              </div>
              <div className="chips">{lead.map((ms) => chip(ms, true))}</div>
            </>
          )}
          {also.length > 0 && (
            <>
              <span className="also">{lead.length ? "Also mentioned" : "Skills mentioned"}</span>
              <div className="chips">
                {alsoShown.map((s) => chip([s], false))}
                {also.length > alsoShown.length && (
                  <button type="button" className="chip more" onClick={() => setAllAlso(true)}>+{also.length - alsoShown.length} more</button>
                )}
              </div>
            </>
          )}
        </div>
      )}
      {quote && (
        <div className="quote" role="note">
          <span className="k">{quote.display} · {quote.requirement === "required" ? "must-have" : "nice to have"} · quote from posting</span>
          <span>“{quote.raw_text}”</span>
        </div>
      )}
      {d.too_short && (
        <div className="cover">Only a fragment of this posting was stored (a cut-off screenshot or a teaser), so it is <b>left out of the chart</b>. Add the full posting via a link or pasted text to replace it.</div>
      )}
      {d.legacy && (
        <div className="cover">Imported from the old project with the old extractor's skills and no posting text, so it is <b>left out of the chart</b> and never re-extracted. Add the posting via a link or screenshot to replace it.</div>
      )}
      <DetailMeta d={d} url={url} onOpenPage={onOpenPage} />
    </div>
  );
}

// Said wherever a posting is not read yet (HIR-486): what the mark means, in one sentence.
const UNREAD_TITLE = "The model has not read this posting yet, so its skills and its German, degree and production asks are unknown, not missing. New postings are read a little after they are stored.";

// The way out to the posting, then one quiet line of where it came from (HIR-545). The
// buttons only show in the job list (`onOpenPage`): the job's own page has its own.
function DetailMeta({ d, url, onOpenPage }) {
  const via = [...new Set(d.sources.map((s) => sourceCode(s.source)[1]))].join(", ");
  return (
    <div className="meta">
      {onOpenPage && (
        <span className="links">
          {url && <a className="btn primary" href={url} target="_blank" rel="noopener">Read the full posting<Ext /></a>}
          <a href={`/jobs/${d.id}`} target="_blank" rel="noopener" title="Our stored copy of the posting; keeps working after the original is taken down">Saved copy</a>
        </span>
      )}
      <span className="m">First seen {dateShort(d.first_seen)}{via ? ` · via ${via}` : ""}</span>
    </div>
  );
}
