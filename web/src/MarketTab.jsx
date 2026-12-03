// The city page's tabs, the one-line strip on Jobs, and the pieces of the Market tab
// around the chart (HIR-605, docs/city-page-ux-spec.md §0 and §9).
//
// Everything is counted in the browser from rows the page already loaded, so the numbers
// follow the filters. A skill counts as "in the profile" by the test the chart's bars use.
//
// Does NOT: fetch anything, keep any state, or judge single jobs.
import { pctInt } from "./format.js";
import { X } from "./icons.jsx";

export const FIT_TOP = 15;     // the "top 15 skills"
export const STRIP_GAPS = 2;   // gaps the strip names
export const PANEL_GAPS = 5;   // gaps the Market tab's panel lists

// `skills` are the chart's rows, most asked for first; `total` is the job count behind them.
// `gaps` is every charted skill not in the profile; `topGaps` only those in the top 15.
export function cityFit(profile, skills, total) {
  const top = (skills || []).slice(0, FIT_TOP);
  const have = new Set(profile?.skills || []);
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
export function Tabs({ tabs, active }) {
  return (
    <nav className="tabs" aria-label="Views"><div className="tabs-in">
      {tabs.map((t) => (
        <a key={t.key} href={t.href} aria-current={t.key === active ? "page" : undefined}
          onClick={plainClick(() => { if (t.key !== active) t.go(); })}>{t.label}</a>
      ))}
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

// The line that stands on Jobs where the chart was.
export function Strip({ place, profile, data, requirement, selected, names, onRemove, href, onExplore }) {
  const explore = <a className="strip-go" href={href} onClick={plainClick(onExplore)}>Explore the market →</a>;
  if (selected.length) {
    return (
      <div className="strip"><span>Showing jobs {listVerb(requirement)}</span>{" "}
        <SkillChips ids={selected} names={names} onRemove={onRemove} joiner="+" />{explore}
      </div>
    );
  }
  const f = hasSkills(profile) && data?.total ? cityFit(profile, data.skills, data.total) : null;
  const gaps = f ? f.topGaps.slice(0, STRIP_GAPS) : [];
  return (
    <div className="strip">
      <span>
        {f ? `You have ${f.have} of the top ${f.of} skills in ${place}.` : `See which skills employers in ${place} ask for most.`}
        {gaps.length > 0 && ` Most-asked you lack: ${gaps.map((g) => `${g.name} (${g.pct}%)`).join(", ")}`}
      </span>
      <span aria-hidden="true">·</span>{explore}
    </div>
  );
}

// "Berlin · AI Engineer · you have 10 of the top 15 skills", or the job count without a profile.
export function marketHeading({ place, role, profile, data }) {
  const head = `${place} · ${role}`;
  if (!data) return head;
  if (!hasSkills(profile) || !data.total) return `${head} · ${data.total} jobs`;
  const f = cityFit(profile, data.skills, data.total);
  return `${head} · you have ${f.have} of the top ${f.of} skills`;
}

// Above the chart while any bar is selected. `count` is empty until the answer for this
// exact selection is in, so the band never shows another selection's number.
export function SelectionBand({ selected, names, requirement, count, total, onRemove, onShow }) {
  if (!selected.length) return null;
  const known = count != null;
  return (
    <div className="sel-band">
      <span>Jobs {listVerb(requirement)}</span>{" "}
      <SkillChips ids={selected} names={names} onRemove={onRemove} />
      {known && <span>{`· ${count} of ${total}`}</span>}
      <button type="button" className="sel-go" onClick={onShow}>{known ? `Show ${count} ${count === 1 ? "job" : "jobs"} →` : "Show jobs →"}</button>
    </div>
  );
}

export function GapsPanel({ profile, data, onEditProfile }) {
  if (!hasSkills(profile) || !data?.total) return null;
  const gaps = cityFit(profile, data.skills, data.total).gaps.slice(0, PANEL_GAPS);
  if (!gaps.length) return null;
  return (
    <section className="card related" aria-labelledby="gaps-title">
      <div className="related-head"><h2 id="gaps-title">Your gaps, ranked by demand</h2></div>
      <ul className="related-list">
        {gaps.map((g) => (
          <li key={g.id} className="rising-row"><span className="name">{g.name}</span>
            <span className="share">{g.pct}% <span className="dim">· {g.count} {g.count === 1 ? "job" : "jobs"}</span></span></li>
        ))}
      </ul>
      <button type="button" className="link-btn" onClick={onEditProfile}>Have one of these? Add it to your profile ›</button>
    </section>
  );
}
