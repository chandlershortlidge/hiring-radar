// The city page's tabs, the skills line above the job list, and the pieces of the Skill
// demand tab around the chart (HIR-605, HIR-627, docs/city-page-ux-spec.md §0 and §9).
//
// Everything is counted in the browser from rows the page already loaded, so the numbers
// follow the filters. A skill counts as "in the profile" by the test the chart's bars use.
//
// Does NOT: fetch anything, keep any state, or judge single jobs.
import { pctInt } from "./format.js";
import { haveSkills } from "./profile.js";
import { X } from "./icons.jsx";

export const FIT_TOP = 15;     // the "top 15 skills"
export const FIT_TAGS = 3;     // missing skills the line above the job list names
export const PANEL_GAPS = 5;   // gaps the Market tab's panel lists

// Why this tab's job count can be lower than the Jobs tab's for the same place and filters
// (HIR-614, HIR-1312): the chart leaves out four kinds of job the list shows — postings the
// model has not read yet (HIR-914), postings too short to read skills from, sales roles, and
// jobs carried over from the first tracker, whose skills were never read by today's model
// (app/queries.py job_set_clause, include_legacy).
export const CHART_LEAVES_OUT = "The Jobs tab can list more: this chart leaves out postings not yet read, very short postings, sales roles and jobs carried over from the first version of the tracker.";

// `skills` are the chart's rows, most asked for first; `total` is the job count behind them.
// `gaps` is every charted skill not in the profile; `topGaps` only those in the top 15.
export function cityFit(profile, skills, total) {
  const top = (skills || []).slice(0, FIT_TOP);
  const have = haveSkills(profile); // AWS counts as Cloud (HIR-660)
  const gap = (s) => ({ id: s.skill_id, name: s.display, count: s.count, pct: pctInt(s.count, total) });
  const missing = (rows) => rows.filter((s) => !have.has(s.skill_id)).map(gap);
  const topGaps = missing(top);
  return { have: top.length - topGaps.length, of: top.length, gaps: missing(skills || []), topGaps };
}

const hasSkills = (profile) => Boolean(profile?.skills?.length);
// With "Required only" off, a job may list the skill as nice-to-have.
export const listVerb = (requirement) => (requirement === "all" ? "listing" : "requiring");
// A plain click moves inside the app; a new-tab click is left to the browser.
const plainClick = (go) => (e) => {
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
  e.preventDefault();
  go();
};

// `tabs` is [{ key, label, href, go }]. They are links, so one can be opened in a new window.
// `toolsRef`, on the Jobs tab, receives the empty box on the right of the tabs that the job
// list fills with its search box and Saved button (HIR-627: one row, not two).
export function Tabs({ tabs, active, toolsRef = null }) {
  return (
    <nav className="tabs" aria-label="Views"><div className="tabs-in">
      <div className="tabs-list">
        {tabs.map((t) => (
          <a key={t.key} href={t.href} aria-current={t.key === active ? "page" : undefined}
            onClick={plainClick(() => { if (t.key !== active) t.go(); })}>{t.label}</a>
        ))}
      </div>
      {toolsRef && <div className="tabs-tools" ref={toolsRef} />}
    </div></nav>
  );
}

function SkillChips({ ids, names, onRemove, joiner = null }) {
  return ids.map((id, i) => (
    <span key={id} className="sel-skill">{i > 0 && joiner}
      <span className="chip-filter">{names[id] || id}
        <button type="button" aria-label={`Remove ${names[id] || id} from the selected skills`} onClick={() => onRemove(id)}><X size={12} /></button>
      </span>
    </span>
  ));
}

// The quiet line on the right of the job list's count and sort (HIR-627; it replaced the
// plum strip and its "Explore the market" link). Selected skills show as removable chips;
// otherwise how the profile covers the place's top skills, with the most-asked missing ones
// as small tags, names only. No profile: nothing — the opened job's match box is the Jobs
// tab's one invitation to add one (HIR-710). Nothing while the numbers load.
export function FitLine({ place, profile, data, requirement, selected, names, onRemove }) {
  if (selected.length) {
    return (
      <span className="fit-line has-x"><span>Showing jobs {listVerb(requirement)}</span>{" "}
        <SkillChips ids={selected} names={names} onRemove={onRemove} joiner="+" />
      </span>
    );
  }
  if (!hasSkills(profile) || !data?.total) return null;
  const f = cityFit(profile, data.skills, data.total);
  const tags = f.topGaps.slice(0, FIT_TAGS);
  return (
    <span className="fit-line">
      <span>{`You have ${f.have} of ${place ? `${place}'s` : "the"} top ${f.of} skills`}{tags.length > 0 && " · missing"}</span>
      {tags.map((g) => <span key={g.id} className="fit-tag">{g.name}</span>)}
    </span>
  );
}

// "Berlin · AI Engineer · you have 10 of the top 15 skills", or "Berlin · AI Engineer"
// without a profile (HIR-1312: no competing job count beside the query bar's total; the
// chart's own sample size stays in the footer note and bar tooltips).
export function marketHeading({ place, role, profile, data }) {
  const head = `${place} · ${role}`;
  if (!data || !hasSkills(profile) || !data.total) return head;
  const f = cityFit(profile, data.skills, data.total);
  return `${head} · you have ${f.have} of the top ${f.of} skills`;
}

// Above the chart while any bar is selected. `count` is empty until the answer for this
// exact selection is in, so the band never shows another selection's number. It is the job
// list's own count (HIR-833), the number of jobs "Show N jobs" opens: the band read "2 of 9"
// from the chart's open jobs while the query row and the Jobs tab both said 4.
export function SelectionBand({ selected, names, requirement, count, onRemove, onShow }) {
  if (!selected.length) return null;
  const known = count != null;
  return (
    <div className="sel-band">
      <span>Jobs {listVerb(requirement)}</span>{" "}
      <SkillChips ids={selected} names={names} onRemove={onRemove} />
      {known && <span>{`· ${count} ${count === 1 ? "job" : "jobs"}`}</span>}
      <button type="button" className="sel-go" onClick={onShow}>{known ? `Show ${count} ${count === 1 ? "job" : "jobs"} →` : "Show jobs →"}</button>
    </div>
  );
}

// The Jobs tab's company-or-title search stays on when the visitor opens Skill demand
// (HIR-883), where there is no search box. It narrows the job counts in the filter row and
// the selected-skill band, never the chart, so the tab says so and offers to clear it. The
// chart still follows the other filters, so the note says only that the search doesn't
// narrow it (HIR-1059).
export const searchNote = (query) => `Searching “${query}”: the job counts cover only matching jobs; the search doesn't narrow this chart.`;

export function SearchNote({ query, onClear }) {
  const q = (query || "").trim();
  if (!q) return null;
  return (
    <div className="search-note" role="status">
      <span>{searchNote(q)}</span>{" "}
      <button type="button" className="link-btn" onClick={onClear}>Clear search</button>
    </div>
  );
}

export function GapsPanel({ profile, data, onEditProfile, onSelect }) {
  if (!hasSkills(profile) || !data?.total) return null;
  const gaps = cityFit(profile, data.skills, data.total).gaps.slice(0, PANEL_GAPS);
  if (!gaps.length) return null;
  return (
    <section className="card related" aria-labelledby="gaps-title">
      <div className="related-head">
        <div className="related-head-row">
          <h2 id="gaps-title">Your top gaps</h2>
          {onSelect && <span className="field-note">Click to filter</span>}
        </div>
      </div>
      <ul className="related-list">
        {gaps.map((g) => (
          <li key={g.id}>
            {onSelect ? (
              <button type="button" className="related-row" onClick={() => onSelect(g.id)}
                aria-label={`Filter jobs by ${g.name}`} title={`Filter jobs requiring ${g.name}`}>
                <span className="name">{g.name}</span>
                <span className="share">{g.pct}% <span className="dim">· {g.count} {g.count === 1 ? "job" : "jobs"}</span>
                  <span className="chev" aria-hidden="true">›</span></span>
              </button>
            ) : (
              <div className="rising-row"><span className="name">{g.name}</span>
                <span className="share">{g.pct}% <span className="dim">· {g.count} {g.count === 1 ? "job" : "jobs"}</span></span></div>
            )}
          </li>
        ))}
      </ul>
      <button type="button" className="link-btn" onClick={onEditProfile}>Have one of these? Add it to your profile ›</button>
    </section>
  );
}
